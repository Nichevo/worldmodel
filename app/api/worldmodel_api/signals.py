"""Early warning signs, saved per country and day so that forecasts can learn from them later.

Fighting jumping or a country's CrisisWatch rating getting worse is often preceded by things the
app already watches live but did not keep: GPS jamming, military planes in the air, internet
outages and a burst of news. None has a history the app could learn from, so this keeps one,
small (a few MB a year), in <home>/forecasts/signals.sqlite:

    gps_jam_share   share of planes over the country (or within about 100 km of it) reporting poor
                    position accuracy, % (gpsjam.py's day files; the last 30 days are filled in at once)
    gps_jam_red     hexagons over it above 10% (gpsjam.org's red)
    mil_planes      military planes in the air over it or near it, the mean of samples taken every
                    six hours (adsb.lol's military list, the same one the map's layer shows)
    outage          the strongest internet outage IODA (Georgia Tech) saw in the country that day,
                    as log10(1 + its score), sensor faults and small dips left out
                    (worldmodel_contract.outages); the last 90 days are filled in at once, read every 6 hours
    news_items      news items naming the country (news.py: Wikipedia's Current events and the news
                    feeds; filled in from every item kept)

A day a signal was read is noted (table covered) so a country with no row that day counts as 0
rather than missing. Settings > Forecasts > Save early warning signs turns it off. Fighting,
ships on the sea lanes, fires and sanctions already have their own history in the warehouse.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from worldmodel_api import quiet
from worldmodel_contract import local, outages

log = logging.getLogger(__name__)

SIGNALS = {
    "gps_jam_share": ("GPS jamming: share of planes with poor accuracy", "%"),
    "gps_jam_red": ("GPS jamming: red hexagons", "hexagons"),
    "mil_planes": ("Military planes in the air (mean of samples)", "planes"),
    "outage": ("Internet outage strength (IODA, log10 of score)", "log score"),
    "news_items": ("News items naming the country", "items"),
}
IODA = "https://api.ioda.inetintel.cc.gatech.edu/v2/outages/events"
IODA_BACKFILL_DAYS = 90
OUTAGE_LAST = "outage_last_2"  # the last day read; 2: days read before sensor faults were left out are read again
EVERY = {"ioda": 6 * 3600, "mil": 6 * 3600, "gps": 3 * 3600, "news": 6 * 3600}
MIN_PLANES = 5  # a hexagon counts with at least this many planes, as on the map
_lock = threading.Lock()


# ----------------------------------------------------------------------------- the store
def path() -> Path:
    return local.home() / "forecasts" / "signals.sqlite"


def connect() -> sqlite3.Connection:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=30)
    con.execute("CREATE TABLE IF NOT EXISTS signals (day TEXT, entity TEXT, signal TEXT, value REAL, PRIMARY KEY (day, entity, signal))")
    con.execute("CREATE TABLE IF NOT EXISTS covered (day TEXT, signal TEXT, PRIMARY KEY (day, signal))")
    con.execute("CREATE TABLE IF NOT EXISTS samples (at TEXT, entity TEXT, signal TEXT, value REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS state (k TEXT PRIMARY KEY, v TEXT)")
    return con


def put_day(con: sqlite3.Connection, day: str, signal: str, values: dict[str, float]) -> None:
    """One signal's values for one day, replacing what was there."""
    con.execute("DELETE FROM signals WHERE day = ? AND signal = ?", [day, signal])
    con.executemany("INSERT INTO signals VALUES (?, ?, ?, ?)", [(day, e, signal, round(v, 4)) for e, v in values.items() if v])
    con.execute("INSERT OR IGNORE INTO covered VALUES (?, ?)", [day, signal])


def _get_state(con, k: str, default=None):
    r = con.execute("SELECT v FROM state WHERE k = ?", [k]).fetchone()
    return json.loads(r[0]) if r else default


def _set_state(con, k: str, v) -> None:
    con.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", [k, json.dumps(v)])


def series(signal: str, entity: str, since: str | None = None, con: sqlite3.Connection | None = None) -> list[tuple[str, float]]:
    """(day, value) for every day the signal was read, 0 where the country had no row."""
    own = con is None
    con = con or connect()
    try:
        days = [r[0] for r in con.execute("SELECT day FROM covered WHERE signal = ? AND day >= ? ORDER BY day", [signal, since or ""])]
        got = dict(con.execute("SELECT day, value FROM signals WHERE signal = ? AND entity = ? AND day >= ?", [signal, entity, since or ""]))
        return [(d, got.get(d, 0.0)) for d in days]
    finally:
        if own:
            con.close()


# ----------------------------------------------------------------------------- where a point is
def places_at(lon: float, lat: float) -> list[str]:
    """The country a point is in, else the countries within about 100 km (at sea)."""
    from worldmodel_api import spotting
    got = spotting.country_at(lon, lat)
    if got and got[0]:
        return [got[0]]
    from worldmodel_api import more_forecasts as MF
    return MF.countries_near(lon, lat)


# ----------------------------------------------------------------------------- GPS jamming
def gps_day(cells: dict, at: Callable[[float, float], list[str]] = places_at) -> tuple[dict[str, float], dict[str, float]]:
    """(share of planes with poor accuracy %, red hexagons) per country from one day's hexagons."""
    from worldmodel_api import gpsjam
    planes: dict[str, float] = defaultdict(float)
    poor: dict[str, float] = defaultdict(float)
    red: dict[str, float] = defaultdict(float)
    for k, c in cells.items():
        n, b = len(c.get("all") or []), len(c.get("bad") or [])
        if n < MIN_PLANES:
            continue
        q, r = (int(x) for x in k.split(","))
        lon, lat = gpsjam.hex_centre(q, r)
        for e in at(lon, lat):
            planes[e] += n
            poor[e] += b
            if b / n > 0.10:
                red[e] += 1
    share = {e: 100 * poor[e] / planes[e] for e in planes if planes[e] >= 20}
    return share, dict(red)


def save_gps(con, folder: Path | None = None, today: date | None = None, at: Callable = places_at) -> int:
    """Every finished day in gpsjam's folder that is not saved yet."""
    from worldmodel_api import gpsjam
    today = today or datetime.now(UTC).date()
    folder = folder or gpsjam.JAM._dir()
    done = {r[0] for r in con.execute("SELECT day FROM covered WHERE signal = 'gps_jam_share'")}
    n = 0
    for f in sorted(folder.glob("*.json")) if folder.exists() else []:
        day = f.stem
        if day >= today.isoformat() or day in done:
            continue
        try:
            cells = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        share, red = gps_day(cells, at)
        put_day(con, day, "gps_jam_share", share)
        put_day(con, day, "gps_jam_red", red)
        n += 1
    return n


# ----------------------------------------------------------------------------- military planes
def mil_sample(con, feats: list[dict], now: datetime | None = None, at: Callable = places_at) -> int:
    """Count one sample of military planes per country, and set each day's mean from its samples."""
    now = now or datetime.now(UTC)
    count: dict[str, int] = defaultdict(int)
    for f in feats:
        c = (f.get("geometry") or {}).get("coordinates") or []
        if len(c) >= 2:
            for e in at(float(c[0]), float(c[1])):
                count[e] += 1
    stamp = now.isoformat(timespec="seconds")
    con.executemany("INSERT INTO samples VALUES (?, ?, 'mil_planes', ?)", [(stamp, e, v) for e, v in count.items()])
    con.execute("INSERT INTO samples VALUES (?, '', 'mil_planes', 0)", [stamp])  # marks the sample, even with no planes
    day = stamp[:10]
    k = con.execute("SELECT count(DISTINCT at) FROM samples WHERE signal = 'mil_planes' AND substr(at, 1, 10) = ?", [day]).fetchone()[0]
    sums = dict(con.execute("""SELECT entity, sum(value) FROM samples WHERE signal = 'mil_planes' AND entity != ''
                               AND substr(at, 1, 10) = ? GROUP BY entity""", [day]))
    put_day(con, day, "mil_planes", {e: v / k for e, v in sums.items()})
    con.execute("DELETE FROM samples WHERE at < ?", [(now - timedelta(days=3)).isoformat(timespec="seconds")])
    return len(feats)


def _mil_planes() -> list[dict]:
    from worldmodel_api import live
    got = live.MIL_PLANES.get(-180, -90, 180, 90, wait=True)
    if got.get("error"):
        raise RuntimeError(got["error"])
    return got.get("features") or []


# ----------------------------------------------------------------------------- internet outages (IODA)
def outage_days(events: list[dict], iso3: dict[str, str], first: date, last: date) -> dict[str, dict[str, float]]:
    """{day: {country: strongest overlapping outage as log10(1 + score)}} for days first..last. Only the
    outages worldmodel_contract.outages finds real, as in the dated events."""
    out: dict[str, dict[str, float]] = {}
    d = first
    while d <= last:
        out[d.isoformat()] = {}
        d += timedelta(days=1)
    for o in outages.real(events):
        e = iso3.get(o.code)
        if not e:
            continue
        s, t = datetime.fromtimestamp(o.start, UTC).date(), datetime.fromtimestamp(o.end, UTC).date()
        v = math.log10(1 + max(0.0, o.score))
        d = max(s, first)
        while d <= min(t, last):
            k = d.isoformat()
            out[k][e] = max(out[k].get(e, 0.0), v)
            d += timedelta(days=1)
    return out


def _iso3() -> dict[str, str]:
    from worldmodel_api import advisories
    return advisories._iso3_by_iso2()


def _ioda(first: date, last: date) -> list[dict]:
    import httpx
    start = int(datetime(first.year, first.month, first.day, tzinfo=UTC).timestamp())
    end = int(datetime(last.year, last.month, last.day, tzinfo=UTC).timestamp()) + 86400
    with httpx.Client(timeout=60, headers={"User-Agent": "worldmodel (personal research tool)"}) as c:
        r = c.get(IODA, params={"from": start, "until": end, "entityType": "country"})
        r.raise_for_status()
        return r.json().get("data") or []


def save_outages(con, fetch: Callable[[date, date], list[dict]] = _ioda, today: date | None = None,
                 iso3: dict[str, str] | None = None, sleep: Callable[[float], None] = time.sleep) -> int:
    """The days since the last read (the last 90 the first time), and the last three again (outages still open)."""
    today = today or datetime.now(UTC).date()
    iso3 = iso3 if iso3 is not None else _iso3()
    last_done = _get_state(con, OUTAGE_LAST)
    first = today - timedelta(days=IODA_BACKFILL_DAYS) if not last_done else min(date.fromisoformat(last_done), today - timedelta(days=3))
    end = today - timedelta(days=1)
    n = 0
    a = first
    while a <= end:
        b = min(end, a + timedelta(days=13))
        for day, vals in outage_days(fetch(a, b), iso3, a, b).items():
            put_day(con, day, "outage", vals)
            n += 1
        a = b + timedelta(days=1)
        if a <= end:
            sleep(2)
    if n:
        _set_state(con, OUTAGE_LAST, end.isoformat())
    return n


# ----------------------------------------------------------------------------- news items
def save_news(con, items: list[dict] | None = None, today: date | None = None) -> int:
    """News items per country and day, from every kept item (finished days only)."""
    if items is None:
        from worldmodel_api import news
        items = news.items()
    today = (today or datetime.now(UTC).date()).isoformat()
    by: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for it in items:
        d = str(it.get("date") or "")[:10]
        if len(d) == 10 and d < today:
            for e in it.get("entities") or []:
                by[d][e] += 1
            by[d].setdefault("", 0)
    for d, vals in by.items():
        put_day(con, d, "news_items", {e: v for e, v in vals.items() if e})
    return len(by)


# ----------------------------------------------------------------------------- what is kept
def summary() -> dict:
    """Each signal: days read, first and last, countries seen, and the countries most above their own usual
    in the last 7 days (against the 60 before)."""
    if not path().exists():
        return {"signals": [], "path": str(path())}
    con = connect()
    try:
        out = []
        for s, (label, unit) in SIGNALS.items():
            days = [r[0] for r in con.execute("SELECT day FROM covered WHERE signal = ? ORDER BY day", [s])]
            if not days:
                out.append({"signal": s, "label": label, "unit": unit, "days": 0})
                continue
            last = date.fromisoformat(days[-1])
            recent, before = (last - timedelta(days=6)).isoformat(), (last - timedelta(days=66)).isoformat()
            nd_recent = sum(1 for d in days if d >= recent)
            nd_before = sum(1 for d in days if before <= d < recent)
            rows = con.execute("""SELECT entity, sum(CASE WHEN day >= ? THEN value ELSE 0 END),
                                         sum(CASE WHEN day >= ? AND day < ? THEN value ELSE 0 END)
                                  FROM signals WHERE signal = ? AND day >= ? GROUP BY entity""", [recent, before, recent, s, before]).fetchall()
            rising = []
            for e, a, b in rows:
                now_m = a / max(1, nd_recent)
                was = b / nd_before if nd_before else None
                if now_m > 0:
                    rising.append({"entity": e, "now": round(now_m, 3), "usual": None if was is None else round(was, 3),
                                   "ratio": round(now_m / was, 2) if was else None})
            rising.sort(key=lambda r: (-(r["ratio"] or 0), -r["now"]))
            countries = con.execute("SELECT count(DISTINCT entity) FROM signals WHERE signal = ?", [s]).fetchone()[0]
            out.append({"signal": s, "label": label, "unit": unit, "days": len(days), "first": days[0], "last": days[-1],
                        "countries": countries, "rising": [r for r in rising if r["ratio"] and r["ratio"] >= 2][:8]})
        return {"signals": out, "path": str(path()), "errors": _get_state(con, "errors", {})}
    finally:
        con.close()


# ----------------------------------------------------------------------------- the loop
_last: dict[str, float] = {}


def step(settings: dict, now: float | None = None) -> dict[str, int]:
    """Whatever is due: GPS days, a military plane sample, IODA, news. Errors are noted, not raised."""
    if not settings.get("warning_signals_save", True):
        return {}
    now = now or time.time()
    jobs = {"gps": save_gps, "mil": lambda con: mil_sample(con, _mil_planes()), "ioda": save_outages, "news": save_news}
    done: dict[str, int] = {}
    with _lock:
        con = connect()
        try:
            errors = _get_state(con, "errors", {})
            for k, fn in jobs.items():
                if now - _last.get(k, 0) < EVERY[k]:
                    continue
                _last[k] = now
                try:
                    done[k] = fn(con)
                    errors.pop(k, None)
                except Exception as exc:  # noqa: BLE001 - tried again next time
                    errors[k] = f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC: {exc.__class__.__name__}: {str(exc)[:200]}"
                    log.info("warning signals %s: %s", k, exc)
                con.commit()
            _set_state(con, "errors", errors)
            con.commit()
        finally:
            con.close()
    return done


def start(settings: Callable[[], dict], first_wait: float = 900, every: float = 1800) -> None:
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "warning signs", "idle")  # waits for a quiet moment (quiet.py)
            try:
                step(settings())
            except Exception as exc:  # noqa: BLE001
                log.warning("warning signals: %s", exc)
            time.sleep(every)
    threading.Thread(target=loop, daemon=True, name="warning-signals").start()
