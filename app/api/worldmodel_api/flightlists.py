"""Every flight OpenSky saw in a day, and the routes flown between airports.

Once a day the previous UTC day's list of all flights is asked of OpenSky's /flights/all in 12
pieces of two hours (one ask each; OpenSky's flights allowance is its own, 4,000 a day with an API
client). Each flight has the airport OpenSky guesses it left and the one it landed at. Kept:

- <home>/live/flights/days/YYYY-MM-DD.json.gz: every flight that day, as
  [hex code, callsign, from, to, first seen, last seen] (a plane card's "Recent flights").
- <home>/live/flights/routes/YYYY-MM-DD.json: per airport pair (both ways together) the flights,
  airlines, plane types and departure hours (UTC), and flights per airport (map, route cards,
  Transport > Routes).

OpenSky's /flights/all only gives flights that began and ended inside the two hours asked, so a
flight longer than two hours (nearly every long international flight) or one that crosses an even
UTC hour is never in it. Those are filled in from each listed airport's departures and arrivals
for the whole day (/flights/departure and /flights/arrival, two asks per airport: the airports of
the busy-hours list, airbusy.airports), kept in <home>/live/flights/days/YYYY-MM-DD.long.json.gz
until every airport is asked, then added to the day (Settings > Transport: "Long flights",
routes_long_flights). Each route is marked domestic or international from its airports' countries.

The same daily list feeds the airport busy-hours counts (airbusy.py), instead of two asks per
airport per day. Settings > Transport: "Routes flown" (routes_flown) and "Keep routes flown for"
(routes_keep_days). A piece OpenSky refuses (its limit, a bad key) is asked again a few hours later.
"""

from __future__ import annotations

import functools
import gzip
import json
import logging
import math
import threading
import time
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
from worldmodel_contract import local

log = logging.getLogger(__name__)

OPENSKY_ALL = "https://opensky-network.org/api/flights/all"
OPENSKY_AIRPORT = "https://opensky-network.org/api/flights/{kind}"
UA = {"User-Agent": "worldmodel (personal research tool)"}
DAY = 86400
WINDOW = 7200             # OpenSky allows at most two hours a request
READY_AFTER = 30 * 3600   # a UTC day's flights are complete about this long after it starts (batch at night)
BACKFILL_DAYS = 14        # days fetched back the first time
ASK_GAP = 2.0             # seconds between asks
ROUND_EVERY = 3 * 3600    # the collector looks for a new day this often
KEEP_DEFAULT = 730
LOW_CREDITS = 300         # older days are not filled in when OpenSky's flights allowance has less than this left

LONG_KINDS = ("departure", "arrival")
SAME_FLIGHT = 600         # seconds: two rows of one plane first seen this close together are one flight
SCOPES = ("all", "domestic", "international")
# Asked first, for every day waiting, before the rest of the list: the main international gateways of
# New Zealand and Australia, so their international routes show after a few dozen asks.
HUBS = ("NZAA", "NZCH", "NZWN", "NZQN", "YSSY", "YMML", "YBBN", "YPPH", "YBCG", "YPAD", "YBCS", "YPDN")
BOTH_WAYS_COUNTRIES = ("NZL", "AUS")  # airports here are asked for arrivals as well as departures

_lock = threading.Lock()
_route_cache: dict[str, tuple[float, dict]] = {}
_day_cache: dict[str, tuple[float, list]] = {}


def root() -> Path:
    p = local.home() / "live" / "flights"
    (p / "days").mkdir(parents=True, exist_ok=True)
    (p / "routes").mkdir(parents=True, exist_ok=True)
    return p


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    tmp = local.spare(path)
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    local.swap(tmp, path)


# ----------------------------------------------------------------------------- one day's list
def compact(flights: list[dict]) -> list[list]:
    """OpenSky's flight objects as [hex, callsign, from, to, first seen, last seen], once each."""
    out, seen = [], set()
    for f in flights or []:
        icao = str(f.get("icao24") or "").lower()
        first, last = f.get("firstSeen"), f.get("lastSeen")
        if not icao or not first or (icao, first) in seen:
            continue
        seen.add((icao, first))
        out.append([icao, (f.get("callsign") or "").strip() or None, f.get("estDepartureAirport") or None,
                    f.get("estArrivalAirport") or None, int(first), int(last or first)])
    return out


def pair_key(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))


def summarise(rows: list[list], type_of=None) -> dict:
    """A day's flights as routes (airport pairs, both ways together) and flights per airport."""
    from worldmodel_api.airlines import airline

    pairs: dict[str, dict] = {}
    ports: dict[str, Counter] = defaultdict(Counter)
    no_airport = 0
    for icao, cs, dep, arr, first, _last in rows:
        if dep:
            ports[dep]["dep"] += 1
        if arr:
            ports[arr]["arr"] += 1
        if not dep or not arr or dep == arr:
            no_airport += 1
            continue
        k = pair_key(dep, arr)
        p = pairs.setdefault(k, {"n": 0, "ab": 0, "airlines": Counter(), "types": Counter(), "hours": [0] * 24})
        p["n"] += 1
        if dep == k.split("|")[0]:
            p["ab"] += 1
        al = airline(cs)
        p["airlines"][al["code"] if al else "-"] += 1
        t = type_of(icao) if type_of else None
        p["types"][t or "-"] += 1
        p["hours"][datetime.fromtimestamp(first, UTC).hour] += 1
    return {"pairs": {k: {**v, "airlines": dict(v["airlines"].most_common(12)), "types": dict(v["types"].most_common(12))}
                      for k, v in pairs.items()},
            "airports": {k: dict(v) for k, v in ports.items()}, "flights": len(rows), "no_airport": no_airport}


def day_path(d: str) -> Path:
    return root() / "days" / f"{d}.json.gz"


def routes_path(d: str) -> Path:
    return root() / "routes" / f"{d}.json"


def save_day(d: str, rows: list[list], type_of=None, long: bool = False) -> None:
    """Saves a day's flights and its routes; long: the long flights from the listed airports are in it."""
    path = day_path(d)
    tmp = local.spare(path)
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(rows, fh, separators=(",", ":"))
    local.swap(tmp, path)
    _write(routes_path(d), {**summarise(rows, type_of), "long": bool(long)})


def load_day(d: str) -> list[list] | None:
    """A saved day's flights (the last few read are kept in memory)."""
    path = day_path(d)
    if not path.exists():
        return None
    with _lock:
        hit = _day_cache.get(d)
        if hit and hit[0] == path.stat().st_mtime:
            return hit[1]
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            rows = json.load(fh)
    except (OSError, ValueError):
        return None
    with _lock:
        _day_cache[d] = (path.stat().st_mtime, rows)
        while len(_day_cache) > 4:
            _day_cache.pop(next(iter(_day_cache)))
    return rows


def days_saved() -> list[str]:
    return sorted(p.name[:10] for p in (root() / "routes").glob("????-??-??.json"))


def has_day(d: str) -> bool:
    return routes_path(d).exists() and day_path(d).exists()


_long_seen: dict[str, tuple[int, bool]] = {}


def _stamp(path: Path) -> int:
    try:
        st = path.stat()
        return st.st_mtime_ns ^ (st.st_size << 1)
    except OSError:
        return 0


def has_long(d: str) -> bool:
    """The day's long flights (from each listed airport's departures and arrivals) are in it. Kept per
    file version: the routes, status and tables pages ask for every day shown, and reading a day's
    routes (megabytes) just for this flag made them take seconds."""
    path = routes_path(d)
    stamp = _stamp(path)
    hit = _long_seen.get(str(path))
    if hit and hit[0] == stamp:
        return hit[1]
    got = bool(_read(path, {}).get("long"))
    _long_seen[str(path)] = (stamp, got)
    return got


def day_ready(d: str, settings: dict | None = None) -> bool:
    """A day is complete for counting: saved, and its long flights added (unless Long flights is off)."""
    if not has_day(d):
        return False
    s = settings or {}
    return has_long(d) or not (s.get("routes_flown", True) and s.get("routes_long_flights", True))


def long_path(d: str) -> Path:
    return root() / "days" / f"{d}.long.json.gz"


def add_long(rows: list[list], got: dict[str, list[list]], day_start: int, listed: set[str]) -> list[list]:
    """The day's list with the long flights from the listed airports' departures and arrivals added.
    got: {"departure": rows, "arrival": rows} (compact). A flight already in the list (same plane,
    first seen within SAME_FLIGHT) is not added twice. Each flight belongs to the UTC day it left:
    an arrival first seen the day before is left to that day's departures, unless it left an
    airport not on the list (so no departure ask would have it)."""
    out = list(rows)
    seen: dict[str, list[int]] = defaultdict(list)
    for r in out:
        seen[r[0]].append(r[4])
    end = day_start + DAY
    for kind in LONG_KINDS:
        for r in got.get(kind) or []:
            first = r[4]
            if first >= end:
                continue
            if first < day_start and (kind == "departure" or (r[2] and r[2] in listed)):
                continue
            if any(abs(first - f) <= SAME_FLIGHT for f in seen[r[0]]):
                continue
            seen[r[0]].append(first)
            out.append(r)
    return out


def day_index(d: str) -> dict[str, tuple[list[dict], list[dict]]] | None:
    """A saved day's arrivals and departures by airport, shaped like OpenSky's (for the busy-hours counts)."""
    rows = load_day(d)
    if rows is None:
        return None
    out: dict[str, tuple[list[dict], list[dict]]] = defaultdict(lambda: ([], []))
    for r in rows:
        if r[3]:
            out[r[3]][0].append({"lastSeen": r[5]})
        if r[2]:
            out[r[2]][1].append({"firstSeen": r[4]})
    return dict(out)


# ----------------------------------------------------------------------------- the collector
class Refused(Exception):
    pass


def _retry_after(r) -> float | None:
    """Seconds OpenSky says to wait after refusing (X-Rate-Limit-Retry-After-Seconds), when it says."""
    h = getattr(r, "headers", None) or {}
    v = h.get("X-Rate-Limit-Retry-After-Seconds") or h.get("Retry-After")
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None


class Collector:
    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.busy = False
        self.state: dict = {}
        self.remaining: int | None = None
        self.q = None
        self.progress: dict | None = None
        self.retry_after: float | None = None

    def status(self) -> dict:
        st = _read(root() / "status.json", {})
        days = days_saved()
        recent = days[-BACKFILL_DAYS:]
        return {**st, "busy": self.busy, "days": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
                "credits_left": self.remaining, "long_now": self.progress, "long_days": sum(1 for d in recent if has_long(d)), "long_of": len(recent)}

    def _save_state(self, **kw) -> None:
        st = _read(root() / "status.json", {})
        st.update(kw)
        _write(root() / "status.json", st)

    def start(self, settings_fn, q=None) -> None:
        self.q = q or self.q
        if self.thread and self.thread.is_alive():
            return

        def run():
            time.sleep(90)
            while True:
                s = settings_fn() or {}
                wait = ROUND_EVERY
                self.retry_after = None
                try:
                    if s.get("routes_flown", True):
                        st = self.round(s)
                        err = str(st.get("error") or "")
                        if st.get("long_days", 0) < st.get("long_of", 0) and "refused" not in err and "allowance" not in err:
                            wait = 15 * 60  # long flights still to fill in and OpenSky has not said stop: carry on soon
                        elif self.retry_after:
                            wait = min(ROUND_EVERY, max(300, self.retry_after + 60))  # when OpenSky said the allowance comes back
                except Exception as exc:  # noqa: BLE001 - tried again next round
                    log.warning("routes flown: %s", exc)
                    self._save_state(error=str(exc)[:300])
                time.sleep(wait)

        self.thread = threading.Thread(target=run, daemon=True, name="routes-flown")
        self.thread.start()

    def wanted(self, now: float, keep_days: int) -> list[str]:
        """The UTC days to fetch, newest first: complete days not saved, back BACKFILL_DAYS (and not past keep)."""
        today = datetime.fromtimestamp(now, UTC).date()
        out = []
        for back in range(1, min(BACKFILL_DAYS, keep_days) + 2):
            d = today - timedelta(days=back)
            start = datetime(d.year, d.month, d.day, tzinfo=UTC).timestamp()
            if now - start >= READY_AFTER and not has_day(d.isoformat()):
                out.append(d.isoformat())
        return out

    def round(self, s: dict, client: httpx.Client | None = None, now: float | None = None) -> dict:
        now = now or time.time()
        keep = int(s.get("routes_keep_days") or KEEP_DEFAULT)
        self.busy = True
        own = client is None
        client = client or httpx.Client(timeout=90, headers=UA, follow_redirects=True)
        got, err = 0, None
        try:
            for i, d in enumerate(self.wanted(now, keep)):
                if i > 0 and self.remaining is not None and self.remaining < LOW_CREDITS:
                    err = f"Older days wait: OpenSky's flights allowance is down to {self.remaining} for today."
                    break
                try:
                    self.fetch_day(client, d)
                    got += 1
                except Refused as exc:
                    err = str(exc)
                    break
                except (httpx.HTTPError, ValueError) as exc:  # OpenSky busy or slow: the pieces got are kept
                    err = f"OpenSky did not give the flight list for {d} ({str(exc)[:120]}); asked again in a few hours."
                    break
            if s.get("routes_long_flights", True) and not (err and "refused" in err):
                err = self.fill_long_days(client, s, now, keep) or err
            self.tidy(keep, now)
            self._save_state(round_ended=time.time(), days_fetched=got, error=err)
        finally:
            self.busy = False
            if own:
                client.close()
        return self.status()

    def _headers(self, client: httpx.Client) -> dict:
        try:
            from worldmodel_api import live
            return live.PLANES._auth(client)
        except Exception:  # noqa: BLE001 - asked without an account
            return {}

    def fetch_day(self, client: httpx.Client, d: str) -> int:
        """The 12 two-hour pieces of one UTC day; pieces already fetched (a round cut short) are kept."""
        part_path = root() / "days" / f"{d}.part.json.gz"
        part: dict = {}
        if part_path.exists():
            try:
                with gzip.open(part_path, "rt", encoding="utf-8") as fh:
                    part = json.load(fh)
            except (OSError, ValueError):
                part = {}
        y, m, dd = (int(x) for x in d.split("-"))
        start = int(datetime(y, m, dd, tzinfo=UTC).timestamp())
        for w in range(12):
            if str(w) in part:
                continue
            begin = start + w * WINDOW
            r = client.get(OPENSKY_ALL, headers=self._headers(client), params={"begin": begin, "end": begin + WINDOW})
            left = r.headers.get("X-Rate-Limit-Remaining") if hasattr(r, "headers") else None
            if left is not None and str(left).isdigit():
                self.remaining = int(left)
            if r.status_code == 404:  # OpenSky: no flights in the piece
                part[str(w)] = []
            elif r.status_code in (401, 403, 429):
                why = "its daily limit is used up" if r.status_code == 429 else "the API client was refused"
                raise Refused(f"OpenSky refused the flight list ({r.status_code}: {why}); asked again in a few hours.")
            else:
                r.raise_for_status()
                part[str(w)] = r.json() or []
                # kept after every piece, so a later refusal, error or restart does not ask for it again
                with gzip.open(part_path, "wt", encoding="utf-8") as fh:
                    json.dump(part, fh)
            time.sleep(ASK_GAP)
        rows = compact([f for w in range(12) for f in part.get(str(w)) or []])
        save_day(d, rows, _type_of())
        part_path.unlink(missing_ok=True)
        with _lock:
            _route_cache.clear()
        return len(rows)

    def long_wanted(self, now: float, keep_days: int) -> list[str]:
        """Saved days in the last BACKFILL_DAYS whose long flights are not in yet, newest first."""
        today = datetime.fromtimestamp(now, UTC).date()
        cut = (today - timedelta(days=min(BACKFILL_DAYS, keep_days) + 1)).isoformat()
        return [d for d in reversed(days_saved()) if d >= cut and has_day(d) and not has_long(d)]

    def listed(self, s: dict) -> list[dict]:
        """The airports asked for their long flights: the busy-hours list (NZ, the large airports of
        Australia and the UK, the world's busiest), the NZ and Australian gateways first."""
        if self.q is None:
            return []
        from worldmodel_api import airbusy
        got = list(airbusy.airports(self.q, s))
        rank = {c: i for i, c in enumerate(HUBS)}
        return sorted(got, key=lambda a: rank.get(a["icao"], len(HUBS)))

    @staticmethod
    def asks(airports: list[dict]) -> list[str]:
        """The asks for a day, in order: departures from every airport (a long flight between two listed
        airports is caught where it leaves), and arrivals at NZ and Australian airports too (flights from
        airports not on the list, such as the Pacific islands)."""
        out = []
        for a in airports:
            out.append(f"{a['icao']}:departure")
            if a.get("country") in BOTH_WAYS_COUNTRIES or a["icao"] in HUBS:
                out.append(f"{a['icao']}:arrival")
        return out

    def fill_long_days(self, client: httpx.Client, s: dict, now: float, keep: int) -> str | None:
        if not self.long_wanted(now, keep):
            return None
        try:
            airports = self.listed(s)
        except Exception as exc:  # noqa: BLE001 - said in the status
            return f"Long flights not added: the airport list could not be read ({str(exc)[:120]})."
        if not airports:
            return ("Long flights not added: no airports to ask (the airports map layer is not loaded, or the app's "
                    "data was not ready when the collector started; tried again in 15 minutes).")
        every = self.asks(airports)
        hubs = [k for k in every if k.split(":")[0] in HUBS]
        # first the gateways for every day waiting (newest first), then the rest of the list day by day
        for upto in (len(hubs), len(every)):
            for i, d in enumerate(self.long_wanted(now, keep)):
                if (upto == len(every) and i > 0 and self.remaining is not None and self.remaining < LOW_CREDITS):
                    return f"Long flights for older days wait: OpenSky's flights allowance is down to {self.remaining} for today."
                try:
                    self.fill_long(client, d, every, upto)
                except Refused as exc:
                    return str(exc)
                except (httpx.HTTPError, ValueError) as exc:
                    return f"OpenSky did not give an airport's flights for {d} ({str(exc)[:120]}); asked again in a few hours."
        return None

    def fill_long(self, client: httpx.Client, d: str, every: list[str] | list[dict], upto: int | None = None) -> int:
        """Asks for one UTC day's departures or arrivals at listed airports ("NZAA:departure", the whole
        day in one ask), the first `upto` of `every` (all when None). Answers are kept as they come, so a
        refusal or restart does not ask again, and added to the day after each round (and on a refusal),
        so what is in shows at once; the day is marked complete when every ask is in."""
        if every and isinstance(every[0], dict):
            every = self.asks(every)  # type: ignore[arg-type]
        every = list(every)  # type: ignore[assignment]
        upto = len(every) if upto is None else upto
        path = long_path(d)
        state: dict = {"asked": [], "departure": [], "arrival": []}
        if path.exists():
            try:
                with gzip.open(path, "rt", encoding="utf-8") as fh:
                    state = {**state, **json.load(fh)}
            except (OSError, ValueError):
                pass
        if "base" not in state:  # the day's list before any long flight was added
            state["base"] = load_day(d) or []
        asked = set(state["asked"])

        def keep_state():
            tmp = local.spare(path)
            with gzip.open(tmp, "wt", encoding="utf-8") as fh:
                json.dump(state, fh, separators=(",", ":"))
            local.swap(tmp, path)

        y, m, dd = (int(x) for x in d.split("-"))
        start = int(datetime(y, m, dd, tzinfo=UTC).timestamp())
        listed = {k.split(":")[0] for k in every if k.endswith(":departure")}
        n = 0
        self.progress = {"day": d, "asked": len(asked & set(every)), "of": len(every)}

        def merge():
            done = set(every) <= asked
            rows = add_long(state["base"], state, start, listed)
            save_day(d, rows, _type_of(), long=done)
            state["merged"] = len(state["asked"])
            if done:
                path.unlink(missing_ok=True)
            else:
                keep_state()
            with _lock:
                _route_cache.clear()
                _day_cache.pop(d, None)
            return len(rows)

        try:
            for key in every[:upto]:
                if key in asked:
                    continue
                code, kind = key.split(":")
                r = client.get(OPENSKY_AIRPORT.format(kind=kind), headers=self._headers(client),
                               params={"airport": code, "begin": start, "end": start + DAY - 1})
                left = r.headers.get("X-Rate-Limit-Remaining") if hasattr(r, "headers") else None
                if left is not None and str(left).isdigit():
                    self.remaining = int(left)
                if r.status_code in (401, 403, 429):
                    why = "its daily limit is used up" if r.status_code == 429 else "the API client was refused"
                    wait = _retry_after(r)
                    self.retry_after = wait
                    when = f"in about {max(1, round(wait / 60))} min" if wait and wait < 6 * 3600 else "in a few hours"
                    raise Refused(f"OpenSky refused an airport's flights ({r.status_code}: {why}); the long flights are asked again {when}.")
                if r.status_code != 404:  # 404: no flights
                    r.raise_for_status()
                    state[kind].extend(compact(r.json() or []))
                state["asked"].append(key)
                asked.add(key)
                n += 1
                self.progress["asked"] = len(asked & set(every))
                if n % 20 == 0:
                    keep_state()
                time.sleep(ASK_GAP)
        finally:
            self.progress = None
            if n:
                keep_state()
                merge()  # what came in shows now, even when OpenSky stopped part way
        if not n and state["asked"] and state.get("merged") != len(state["asked"]):
            merge()  # asks kept from before (a refusal, a restart) that were never added to the day
        return n

    def tidy(self, keep_days: int, now: float) -> None:
        cut = (datetime.fromtimestamp(now, UTC).date() - timedelta(days=keep_days)).isoformat()
        for folder in ("days", "routes"):
            for p in (root() / folder).glob("????-??-??*"):
                if p.name[:10] < cut:
                    p.unlink(missing_ok=True)


def _type_of():
    try:
        from worldmodel_api import live
        db = live.PLANES.aircraft
        return lambda icao: db.find(icao).get("type")
    except Exception:  # noqa: BLE001 - routes still counted, types left out
        return None


COLLECTOR = Collector()


# ----------------------------------------------------------------------------- reading
def _airports(q) -> dict[str, dict]:
    """Airports by ICAO code: name, IATA, city, country, place."""
    from worldmodel_api.journeys import _cached, _layer

    def build() -> dict:
        out = {}
        for f in _layer(q, "airports"):
            p, (lon, lat) = f.get("properties") or {}, f["geometry"]["coordinates"]
            if p.get("icao"):
                out[str(p["icao"]).upper()] = {"icao": str(p["icao"]).upper(), "iata": p.get("iata"), "name": p.get("name"),
                                               "city": p.get("city"), "country": p.get("country"), "size": p.get("size"),
                                               "lon": lon, "lat": lat}
        return out
    return _cached("airports_by_icao", build)


def period(days: int, end: str | None = None) -> list[str]:
    """The last `days` saved days (up to `end`)."""
    have = [d for d in days_saved() if not end or d <= end]
    return have[-days:]


def merged(days: list[str], counts_only: bool = False) -> dict:
    """Routes over several days added together (kept in memory a few minutes). counts_only adds up
    flights per route alone (no airlines, planes or hours), much quicker for the "before" side of a table."""
    # Kept until one of the days' files changes (a new day or long flights added), not a few minutes:
    # adding up 4 weeks of routes reads ~70 MB of JSON.
    key = ("n:" if counts_only else "") + str(root()) + ",".join(f"{d}@{_stamp(routes_path(d))}" for d in days)
    with _lock:
        hit = _route_cache.get(key)
        if hit:
            return hit[1]
        one = _merging.setdefault(key, threading.Lock())
    # One adding-up at a time per period: the routes map and its airport list asked at once and each added up
    # the same 7 days (about 15 s each, side by side) the first time after a start.
    with one:
        with _lock:
            hit = _route_cache.get(key)
            if hit:
                return hit[1]
        try:
            return _merge(days, counts_only, key)
        finally:
            with _lock:
                _merging.pop(key, None)


_merging: dict[str, threading.Lock] = {}


def _day_counts(d: str) -> dict:
    """A day's flights per route alone, kept in a small file beside the day's routes: those are megabytes a day (airlines,
    planes, hours), and the routes table read 4 weeks of them just for the counts, 11 to 16 s after each start."""
    path = routes_path(d)
    side, stamp = path.with_name(f"{d}.counts.json"), _stamp(path)
    got = _read(side, {})
    if stamp and got.get("stamp") == stamp:
        return got
    full = _read(path, {})
    got = {"stamp": stamp, "flights": full.get("flights") or 0, "no_airport": full.get("no_airport") or 0,
           "pairs": {k: v["n"] for k, v in (full.get("pairs") or {}).items()}}
    if stamp:
        try:
            _write(side, got)
        except OSError:  # counted again next time
            pass
    return got


def _merge(days: list[str], counts_only: bool, key: str) -> dict:
    pairs: dict[str, dict] = {}
    ports: dict[str, Counter] = defaultdict(Counter)
    flights = no_airport = 0
    for d in days:
        got = _day_counts(d) if counts_only else _read(routes_path(d), {})
        flights += got.get("flights") or 0
        no_airport += got.get("no_airport") or 0
        if counts_only:
            for k, v in (got.get("pairs") or {}).items():
                pairs.setdefault(k, {"n": 0})["n"] += v
            continue
        for k, v in (got.get("pairs") or {}).items():
            p = pairs.setdefault(k, {"n": 0, "ab": 0, "airlines": Counter(), "types": Counter(), "hours": [0] * 24})
            p["n"] += v["n"]
            p["ab"] += v.get("ab") or 0
            p["airlines"].update(v.get("airlines") or {})
            p["types"].update(v.get("types") or {})
            p["hours"] = [a + b for a, b in zip(p["hours"], v.get("hours") or [0] * 24)]
        for k, v in (got.get("airports") or {}).items():
            ports[k].update(v)
    out = {"pairs": pairs, "airports": ports, "days": days, "flights": flights, "no_airport": no_airport}
    with _lock:
        _route_cache[key] = (time.time(), out)
        while len(_route_cache) > 12:
            _route_cache.pop(next(iter(_route_cache)))
    return out


def great_circle(a: tuple[float, float], b: tuple[float, float], n: int = 32) -> list[list[float]]:
    """Points along the shortest way between two [lon, lat], longitudes kept continuous (no jump at 180°)."""
    return [list(p) for p in _great_circle(float(a[0]), float(a[1]), float(b[0]), float(b[1]), n)]


@functools.lru_cache(maxsize=20000)
def _great_circle(lon_a: float, lat_a: float, lon_b: float, lat_b: float, n: int) -> tuple[tuple[float, float], ...]:
    """great_circle's points, kept (the routes map draws the same few thousand routes at every ask)."""
    a, b = (lon_a, lat_a), (lon_b, lat_b)
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    p1 = (math.cos(lat1) * math.cos(lon1), math.cos(lat1) * math.sin(lon1), math.sin(lat1))
    p2 = (math.cos(lat2) * math.cos(lon2), math.cos(lat2) * math.sin(lon2), math.sin(lat2))
    w = math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(p1, p2)))))
    out: list[list[float]] = []
    for i in range(n + 1):
        t = i / n
        if w < 1e-9:
            v = p1
        else:
            s1, s2 = math.sin((1 - t) * w) / math.sin(w), math.sin(t * w) / math.sin(w)
            v = tuple(s1 * x + s2 * y for x, y in zip(p1, p2))
        lon, lat = math.degrees(math.atan2(v[1], v[0])), math.degrees(math.atan2(v[2], math.hypot(v[0], v[1])))
        if out:
            while lon - out[-1][0] > 180:
                lon -= 360
            while lon - out[-1][0] < -180:
                lon += 360
        out.append([round(lon, 3), round(lat, 3)])
    return tuple((p[0], p[1]) for p in out)


def _name(ap: dict | None, code: str) -> str:
    return (ap or {}).get("city") or (ap or {}).get("name") or code


def is_intl(aps: dict, a: str, b: str) -> bool | None:
    """True when a route's airports are in different countries, False when in the same, None when not known."""
    ca, cb = (aps.get(a) or {}).get("country"), (aps.get(b) or {}).get("country")
    return None if not ca or not cb else ca != cb


def in_scope(intl: bool | None, scope: str) -> bool:
    return scope == "all" or (scope == "international" and intl is True) or (scope == "domestic" and intl is False)


def map_routes(q, days: int = 7, airport: str | None = None, min_per_day: float = 0.5, limit: int = 2500,
               scope: str = "all") -> dict:
    """Routes as map lines (thicker for more flights a day) and airports as points. scope: all,
    domestic or international routes; with all, the busiest `limit` of each are shown, so the many
    short domestic routes do not crowd out the international ones."""
    span = period(days)
    if not span:
        return {"type": "FeatureCollection", "features": [], "days": 0, "status": COLLECTOR.status(),
                "note": "No routes yet: the app asks OpenSky for each day's flights once a day (Settings > Transport > Routes flown)."}
    got, aps = merged(span), _airports(q)
    n_days = len(span)
    focus = resolve(q, airport)
    rows = []
    for k, v in got["pairs"].items():
        a, b = k.split("|")
        per = v["n"] / n_days
        if per < min_per_day and not (focus and focus in (a, b) and per > 0):
            continue
        if a not in aps or b not in aps:
            continue
        intl = is_intl(aps, a, b)
        if not in_scope(intl, scope):
            continue
        rows.append((per, a, b, v, bool(intl)))
    rows.sort(key=lambda r: -r[0])
    mine = [r for r in rows if focus and focus in (r[1], r[2])]
    rest = [r for r in rows if not (focus and focus in (r[1], r[2]))]
    rows = mine + [r for r in rest if not r[4]][:limit] + [r for r in rest if r[4]][:limit]
    feats, used, used_intl = [], Counter(), Counter()
    for per, a, b, v, intl in rows:
        pa, pb = aps[a], aps[b]
        start, end = (a, b) if not focus or a == focus else (b, a)
        ps, pe = aps[start], aps[end]
        feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": great_circle((ps["lon"], ps["lat"]), (pe["lon"], pe["lat"]))},
                      "properties": {"id": k_of(a, b), "kind": "route", "a": a, "b": b, "a_name": _name(pa, a), "b_name": _name(pb, b),
                                     "per_day": round(per, 1), "flights": v["n"], "intl": intl, "focus": bool(focus and focus in (a, b))}})
        used[a] += v["n"]
        used[b] += v["n"]
        if intl:
            used_intl[a] += v["n"]
            used_intl[b] += v["n"]
    for code, n in used.items():
        ap = aps[code]
        props = {"id": code, "kind": "airport", "icao": code, "iata": ap.get("iata"), "name": _name(ap, code),
                 "per_day": round(n / n_days, 1), "intl_per_day": round(used_intl[code] / n_days, 1),
                 "dom_per_day": round((n - used_intl[code]) / n_days, 1), "focus": code == focus}
        if focus and code != focus and pair_key(code, focus) in got["pairs"]:
            props["to_focus"] = round(got["pairs"][pair_key(code, focus)]["n"] / n_days, 1)
            props["label"] = f"{_name(ap, code)} {props['to_focus']:g}"
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [ap["lon"], ap["lat"]]}, "properties": props})
    n_intl = sum(1 for r in rows if r[4])
    what = {"domestic": "domestic routes", "international": "international routes"}.get(scope, "routes")
    return {"type": "FeatureCollection", "features": feats, "days": n_days, "from": span[0], "to": span[-1],
            "flights": got["flights"], "no_airport": got["no_airport"], "airport": focus, "scope": scope,
            "long": sum(1 for d in span if has_long(d)),
            "note": (f"{len(rows):,} {what}" + (f" ({n_intl:,} international)" if scope == "all" else "")
                     + f", {got['flights'] / n_days:,.0f} flights a day ({span[0]} to {span[-1]}, UTC days)")}


def k_of(a: str, b: str) -> str:
    return pair_key(a, b)


def _pct(new: float, old: float) -> float | None:
    return round((new / old - 1) * 100, 1) if old else None


def pair(q, a: str, b: str, days: int = 7, history: int = 90) -> dict:
    """One route: flights a day now and over time, airlines, plane types, departure hours."""
    from worldmodel_api.airlines import AIRLINES

    a, b = a.upper(), b.upper()
    k = pair_key(a, b)
    aps = _airports(q)
    hist = period(history)
    series = []
    for d in hist:
        v = (_read(routes_path(d), {}).get("pairs") or {}).get(k)
        series.append({"day": d, "flights": v["n"] if v else 0})
    span = period(days)
    got = merged(span) if span else {"pairs": {}}
    v = got["pairs"].get(k) or {"n": 0, "ab": 0, "airlines": {}, "types": {}, "hours": [0] * 24}
    before = [s["flights"] for s in series[-(days + 28):-days]] if len(series) > days else []
    per = v["n"] / max(1, len(span))
    total = sum(v["airlines"].values()) or 1
    airlines = [{"code": c, "name": (AIRLINES.get(c) or [None])[0] or ("Not an airline flight number" if c == "-" else c), "flights": n,
                 "share": round(n / total, 3)} for c, n in Counter(v["airlines"]).most_common(8)]
    ttotal = sum(v["types"].values()) or 1
    types = [{"type": t, "flights": n, "share": round(n / ttotal, 3)} for t, n in Counter(v["types"]).most_common(8)]
    first = k.split("|")[0]
    return {"a": a, "b": b, "a_name": _name(aps.get(a), a), "b_name": _name(aps.get(b), b), "days": len(span),
            "per_day": round(per, 1), "change_pct": _pct(per, sum(before) / len(before)) if before else None,
            "from_a": v["ab"] if a == first else v["n"] - v["ab"], "from_b": v["n"] - v["ab"] if a == first else v["ab"],
            "series": series, "airlines": airlines, "types": types, "hours_utc": v["hours"]}


def airport(q, code: str, days: int = 7, scope: str = "all") -> dict:
    """Where flights from one airport go: flights a day to each airport and to each country, domestic
    and international apart (top_domestic, top_international) and together (destinations, by scope)."""
    code = code.upper()
    aps = _airports(q)
    if code not in aps:  # an IATA code
        code = next((k for k, v in aps.items() if (v.get("iata") or "").upper() == code), code)
    span = period(days)
    got = merged(span) if span else {"pairs": {}, "airports": {}}
    rows, by_country = [], Counter()
    split = {"domestic": 0.0, "international": 0.0}
    for k, v in got["pairs"].items():
        a, b = k.split("|")
        if code not in (a, b):
            continue
        other = b if a == code else a
        ap = aps.get(other) or {}
        per = v["n"] / max(1, len(span))
        intl = is_intl(aps, code, other)
        if intl is not None:
            split["international" if intl else "domestic"] += per
        if not in_scope(intl, scope):
            continue
        rows.append({"icao": other, "iata": ap.get("iata"), "name": _name(ap, other), "country": ap.get("country"),
                     "per_day": round(per, 1), "intl": intl})
        by_country[ap.get("country") or "?"] += per
    rows.sort(key=lambda r: -r["per_day"])
    total = sum(by_country.values()) or 1
    counts = got["airports"].get(code) or {}
    every = rows if scope == "all" else []
    return {"icao": code, "name": _name(aps.get(code), code), "country": (aps.get(code) or {}).get("country"), "days": len(span),
            "scope": scope, "destinations": rows[:60],
            "top_domestic": [r for r in every if r["intl"] is False][:10], "top_international": [r for r in every if r["intl"]][:10],
            "domestic_per_day": round(split["domestic"], 1), "international_per_day": round(split["international"], 1),
            "domestic_routes": sum(1 for r in every if r["intl"] is False), "international_routes": sum(1 for r in every if r["intl"]),
            "countries": [{"country": c, "per_day": round(n, 1), "share": round(n / total, 3)} for c, n in by_country.most_common(12)],
            "departures_per_day": round((counts.get("dep") or 0) / max(1, len(span)), 1),
            "arrivals_per_day": round((counts.get("arr") or 0) / max(1, len(span)), 1),
            "long": sum(1 for d in span if has_long(d))}


def airport_more(code: str, days: int = 7, weeks: int = 12) -> dict:
    """An airport's airlines (by flight number, over the last `days` saved days) and its flights a day
    week by week (departures plus arrivals in the daily lists, last `weeks` weeks of saved days)."""
    from worldmodel_api.airlines import AIRLINES

    code = code.upper()
    span = period(days)
    got = merged(span) if span else {"pairs": {}}
    al: Counter = Counter()
    for k, v in got["pairs"].items():
        if code in k.split("|"):
            al.update(v.get("airlines") or {})
    total = sum(al.values()) or 1
    n_days = max(1, len(span))
    airlines = [{"code": c, "name": (AIRLINES.get(c) or [None])[0] or ("Private and other flights" if c == "-" else c),
                 "per_day": round(n / n_days, 1), "share": round(n / total, 3)} for c, n in al.most_common(10)]
    daily = []
    for d in period(weeks * 7):
        c = (_read(routes_path(d), {}).get("airports") or {}).get(code) or {}
        daily.append((d, (c.get("dep") or 0) + (c.get("arr") or 0), has_long(d)))
    weekly = []
    for i in range(0, len(daily) - len(daily) % 7 if len(daily) >= 7 else len(daily), 7):
        chunk = daily[len(daily) % 7 + i: len(daily) % 7 + i + 7] if len(daily) >= 7 else daily
        if chunk:
            weekly.append({"from": chunk[0][0], "to": chunk[-1][0], "per_day": round(sum(x[1] for x in chunk) / len(chunk), 1),
                           "complete": all(x[2] for x in chunk)})
    return {"airlines": airlines, "weekly": weekly}


def table(q, country: str | None = None, days: int = 7, compare: str = "4w", limit: int = 200, by: str = "route",
          scope: str = "all") -> dict:
    """Busiest routes (or country pairs), flights a day now against before: the 4 weeks before, or a year ago.
    scope: all, domestic (both ends in one country) or international."""
    aps = _airports(q)
    span = period(days)
    if not span:
        return {"rows": [], "days": 0, "status": COLLECTOR.status()}
    end = date.fromisoformat(span[-1])
    if compare == "1y":
        old_end = (end - timedelta(days=365)).isoformat()
        old = [d for d in days_saved() if d <= old_end][-days:]
    else:
        old = [d for d in days_saved() if d < span[0]][-28:]
    now_m, old_m = merged(span), merged(old, counts_only=True) if old else {"pairs": {}}

    def keyed(m: dict) -> dict[str, float]:
        out: dict[str, float] = defaultdict(float)
        n = max(1, len(m.get("days") or []))
        for k, v in m["pairs"].items():
            a, b = k.split("|")
            if by == "country":
                ca, cb = (aps.get(a) or {}).get("country"), (aps.get(b) or {}).get("country")
                if not ca or not cb:
                    continue
                kk = "|".join(sorted((ca, cb)))
            else:
                kk = k
            out[kk] += v["n"] / n
        return out

    now_k, old_k = keyed(now_m), keyed(old_m) if old else {}
    want = (country or "").upper() or None
    rows = []
    for k, per in now_k.items():
        a, b = k.split("|")
        ca = a if by == "country" else (aps.get(a) or {}).get("country")
        cb = b if by == "country" else (aps.get(b) or {}).get("country")
        intl = None if not ca or not cb else ca != cb
        if not in_scope(intl, scope):
            continue
        if want and want not in (ca, cb):
            continue
        rows.append({"a": a, "b": b, "a_name": a if by == "country" else _name(aps.get(a), a), "b_name": b if by == "country" else _name(aps.get(b), b),
                     "per_day": round(per, 1), "before": round(old_k.get(k, 0), 1) if old else None,
                     "change_pct": _pct(per, old_k.get(k, 0)) if old else None, "top_airline": None, "intl": intl})
    rows.sort(key=lambda r: -r["per_day"])
    rows = rows[:limit]
    for r in rows:  # the top airline only for the rows shown (thousands of routes otherwise)
        v = now_m["pairs"].get(pair_key(r["a"], r["b"])) if by == "route" else None
        al = v["airlines"] if v else None
        r["top_airline"] = max(al.items(), key=lambda kv: kv[1])[0] if al else None
    return {"rows": rows, "days": len(span), "from": span[0], "to": span[-1], "compare": compare,
            "compare_days": len(old), "by": by, "scope": scope, "long": sum(1 for d in span if has_long(d))}


def airport_day(q, code: str, day: str | None = None) -> dict:
    """Every flight that left or landed at an airport on one saved UTC day (the latest when none is given),
    in time order: take-off time for departures, landing time for arrivals, callsign, airline, plane
    (its hex code, so one plane's flights can be followed) and the airport at the other end."""
    from worldmodel_api.airlines import airline

    code = resolve(q, code) or code.upper()
    aps = _airports(q)
    saved = days_saved()
    day = day if day in saved else (saved[-1] if saved else None)
    tz = None
    try:
        from worldmodel_api import airbusy
        tz = next((a.get("tz") for a in airbusy.airports(q) if a["icao"] == code), None)
    except Exception:  # noqa: BLE001 - shown in the browser's own time then
        tz = None
    rows = []
    for r in (load_day(day) or []) if day else []:
        for kind, here, other, t in (("departure", r[2], r[3], r[4]), ("arrival", r[3], r[2], r[5])):
            if here != code or (kind == "arrival" and r[2] == code and r[3] == code and t == r[4]):
                continue
            al = airline(r[1])
            ap = aps.get(other or "") or {}
            rows.append({"time": t, "kind": kind, "callsign": r[1], "airline": al["name"] if al else None, "plane": r[0],
                         "other": other, "other_name": _name(ap, other) if other else None,
                         "other_iata": ap.get("iata"), "intl": is_intl(aps, code, other) if other else None})
    rows.sort(key=lambda x: x["time"])
    return {"icao": code, "name": _name(aps.get(code), code), "day": day, "days": saved[-60:][::-1], "tz": tz,
            "departures": sum(1 for x in rows if x["kind"] == "departure"), "arrivals": sum(1 for x in rows if x["kind"] == "arrival"),
            "flights": rows, "complete": has_long(day) if day else False}


def plane_flights(q, icao24: str, days: int = 14) -> dict:
    """One plane's flights on the saved days, newest first, with the airports' names."""
    icao24 = icao24.lower()
    aps = _airports(q)
    out = []
    for d in reversed(period(days)):
        for r in load_day(d) or []:
            if r[0] == icao24:
                dep, arr = aps.get(r[2] or ""), aps.get(r[3] or "")
                out.append({"callsign": r[1], "from": r[2], "to": r[3], "from_name": _name(dep, r[2]) if r[2] else None,
                            "to_name": _name(arr, r[3]) if r[3] else None, "first_seen": r[4], "last_seen": r[5]})
    out.sort(key=lambda f: -f["first_seen"])
    return {"icao24": icao24, "flights": out[:80], "days": len(period(days)),
            "note": None if out else "No flights for this plane in OpenSky's daily lists saved here."}


def airport_choices(q, days: int = 7, limit: int = 5000) -> list[dict]:
    """The airports with routes in the period, busiest first (for the map's airport picker)."""
    span = period(days)
    if not span:
        return []
    got, aps = merged(span), _airports(q)
    rows = []
    for code, c in got["airports"].items():
        ap = aps.get(code)
        if ap:
            rows.append({"icao": code, "iata": ap.get("iata"), "name": _name(ap, code), "airport": ap.get("name"),
                         "country": ap.get("country"), "per_day": round(((c.get("dep") or 0) + (c.get("arr") or 0)) / len(span), 1)})
    rows.sort(key=lambda r: -r["per_day"])
    return rows[:limit]


def resolve(q, code: str | None) -> str | None:
    """An airport's ICAO code from its ICAO or IATA code."""
    if not code:
        return None
    code = code.upper()
    aps = _airports(q)
    if code in aps:
        return code
    return next((k for k, v in aps.items() if (v.get("iata") or "").upper() == code), code)
