"""Port watch and Sea lane watch (Transport > Port pressure and Sea): each port and chokepoint as it
stands now, a rough chance of a disrupted week in the next 30 days, and what one would cost.

Where it stands: the last four full weeks against normal (traffic_weekly: the same weeks of up to
three years before, scaled by the eight weeks before). Disrupted is 25% or more below, below normal
10% or more. A long fall slowly becomes its own normal, so a place is also disrupted when it is far
below "usual years" (the same weeks in the busiest three of the six years before): a lane shut for a
year must not look normal. The busiest three are above an ordinary year by their nature, so only a
fall of a quarter counts for a lane and of a half for a port (LONG_FALL). Ports and lanes are each
judged to their own last week, which can be a week apart; places with under MIN_WEEKLY ships a week
get no status, being too noisy to call.

The chance is for at least one disrupted week (ships 25% or more under normal) in the next 30
days, or, for a place already disrupted, for it still to be disrupted in four weeks. Each part
below is its own chance, joined as independent risks, 1 - (1 - a)(1 - b)..., at most 95%:

    base        how often this place had a disrupted week start in the same months since 2019
                (traffic_weekly), as a 30-day chance; half an event added so "never" is not 0%
    weather     days in the next 7 with gusts of 60 km/h+, waves of 4 m+ or rain of 50 mm+
                (Open-Meteo forecast) at ports with weather history: how much likelier a
                disrupted week was in past weeks with such a day than in ordinary weeks
                (port_cause_weeks), this port's own record when it has 4 such weeks, else all ports'
    storm       a GDACS orange or red cyclone (within 500 km) or flood (150 km) alert now: the
                share of past PortWatch disruptions that close that cut a port's calls 25%
    strike      the Strike watch chance for the agreement covering the port, cut to the share of
                its risky months (three either side of the end) that fall in the next 30 days;
                all of it after a strike notice
    conflict    fighting (UCDP, ACLED: battles, explosions, attacks) within 50 km of a port or
                300 km of a lane in the last 90 days, in steps, more if rising on the year
                before; CrisisWatch rating of the shore countries this month
    falling     already below normal: how often past dips this deep became a disrupted week
                within four; already disrupted: how often past ones this old lasted four more
                weeks (all places of the kind together)

Crowd questions that match a lane (lane_watch in transport.yaml) are shown beside, not mixed in.

What one would cost: this place's own past events (traffic_impacts: the middle calls lost and
days back), or the middle hit for its kind of place scaled to its size; tonnes from its usual
tonnes a week, goods value a year where goods-by-port data has it, the ports most tied to it
(port_links), and for lanes the way round and New Zealand's and the world's trade through it
(whatif.yaml). Small under 5% of a normal month lost, moderate under 15%, large under 35%.
"""

from __future__ import annotations

import math
import statistics
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Callable

from worldmodel_contract import catalogue
from worldmodel_contract.geo import km

from worldmodel_api import busy
from worldmodel_api.ports import _has, _layer_props, _r, falls

Q = Callable[[str, list], list[dict]]
Get = Callable[[str, dict], object]

DISRUPTED = 0.75
BELOW = 0.90
MIN_WEEKLY = 20.0          # as port_pressure: smaller places are too noisy to call
LONG_FALL = {"chokepoint": 0.75, "port": 0.5}  # against usual years, at or under this is disrupted
WINDOW_DAYS = 30
CAP = 0.95
GUST_KMH, WAVE_M, RAIN_MM = 60.0, 4.0, 50.0
STORM_KM = {"TC": 500.0, "FL": 150.0}
FIGHT_KM = {"port": 50.0, "chokepoint": 300.0}
FIGHT_KINDS = ("state", "nonstate", "onesided", "battle", "explosion", "civilians")
LEVELS = ((0.2, "low"), (0.4, "medium"), (2.0, "high"))
IMPACT_LEVELS = ((5.0, "Small"), (15.0, "Moderate"), (35.0, "Large"), (1e9, "Severe"))
REGIONS = (("oceania", "Oceania", ("oceania",)),
           ("east_asia", "East and South-East Asia", ("eastern-asia", "south-eastern-asia")),
           ("south_asia", "South and Central Asia", ("southern-asia", "central-asia")),
           ("mideast_africa", "Middle East and Africa", ("western-asia", "africa")),
           ("europe", "Europe", ("europe",)),
           ("americas", "Americas", ("americas",)))
KEY_DEFAULT = ["NZL", "AUS", "GBR", "USA"]
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
MARINE = "https://marine-api.open-meteo.com/v1/marine"
FORECAST_KEEP = 3 * 3600
WATCH_KEEP = 30 * 60
CHUNK = 50


def _today() -> date:
    return date.today()


def level(p: float) -> str:
    return next(name for top, name in LEVELS if p < top)


def impact_level(share_pct: float | None) -> str | None:
    if share_pct is None:
        return None
    return next(name for top, name in IMPACT_LEVELS if share_pct < top)


def join(parts: list[float]) -> float:
    left = 1.0
    for p in parts:
        left *= 1 - max(0.0, min(1.0, p))
    return min(CAP, 1 - left)


def per_window(rate_per_week: float, days: int = WINDOW_DAYS) -> float:
    """A rate of starts a week as the chance of at least one in `days` (Poisson)."""
    return 1 - math.exp(-rate_per_week * days / 7.0)


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _pct(p: float) -> str:
    return f"{round(100 * p)}%"


# ----------------------------------------------------------------------------- where it stands
def standing(q: Q, end: date | None = None, only: tuple[str, str] | None = None) -> dict[tuple[str, str], dict]:
    """Each place's four weeks to `end` (default the last its kind has stored) against normal and against
    usual years, its usual ships a week and tonnes, and its status."""
    if not _has(q, "traffic_weekly"):
        return {}
    out: dict[tuple[str, str], dict] = {}
    for r in q("SELECT place_kind AS k, max(week) AS w FROM traffic_weekly GROUP BY 1", []):
        if r["w"] and (only is None or only[0] == r["k"]):
            out.update(_standing(q, r["k"], min(r["w"], _monday(end)) if end is not None else r["w"], only[1] if only else None))
    return out


def _standing(q: Q, kind: str, last: date, ident: str | None) -> dict[tuple[str, str], dict]:
    a = last - timedelta(days=21)
    flt, fp = (" AND place_id = ?", [ident]) if ident else ("", [])
    now = q(f"""SELECT place_id AS id, any_value(entity_id) AS entity_id,
                       sum(value) FILTER (WHERE week >= ? AND normal IS NOT NULL) AS v,
                       sum(normal) FILTER (WHERE week >= ? AND normal IS NOT NULL) AS n,
                       count(*) FILTER (WHERE week >= ? AND normal IS NOT NULL) AS weeks,
                       arg_max(ratio, week) AS last_ratio, avg(normal) AS weekly, avg(tonnes) AS tonnes
                FROM traffic_weekly WHERE place_kind = ? AND week BETWEEN ? AND ?{flt} GROUP BY 1""",
            [a, a, a, kind, last - timedelta(days=49), last, *fp])
    weeks = sorted({(a + timedelta(days=7 * i)).isocalendar()[1] for i in range(4)})
    # the same four weeks in each of the six years before, by whole years back from this window
    yrs = q(f"""SELECT place_id AS id, round(date_diff('day', week, ?) / 364.0) AS y, sum(value) AS v, count(*) AS n
                FROM traffic_weekly WHERE place_kind = ? AND weekofyear(week) IN ({', '.join('?' for _ in weeks)})
                  AND week < ? AND week >= ?{flt}
                GROUP BY 1, 2""", [a, kind, *weeks, a - timedelta(days=150), a - timedelta(days=6 * 366), *fp])
    usual: dict[str, list[float]] = defaultdict(list)
    for r in yrs:
        if r["n"] >= len(weeks):
            usual[r["id"]].append(r["v"] / r["n"])
    out = {}
    for r in now:
        now_w = r["v"] / r["weeks"] if r["v"] is not None and r["weeks"] else None
        normal_w = r["n"] / r["weeks"] if r["n"] and r["weeks"] else None
        top = sorted(usual.get(r["id"], []), reverse=True)[:3]
        usual_w = sum(top) / len(top) if len(top) >= 2 and sum(top) > 0 else None
        short = now_w / normal_w if now_w is not None and normal_w else None
        long_ = now_w / usual_w if now_w is not None and usual_w else None
        # against normal, unless a long fall has become the normal
        shut = long_ is not None and long_ <= LONG_FALL.get(kind, DISRUPTED) and (short is None or long_ < short)
        worst = long_ if shut else short
        status = None if worst is None else "disrupted" if worst <= DISRUPTED else "below" if worst <= BELOW else "normal"
        out[(kind, r["id"])] = {
            "kind": kind, "id": r["id"], "entity_id": r["entity_id"], "short": short, "long": long_, "worst": worst,
            "basis": "usual" if shut else "normal", "status": status, "last_ratio": r["last_ratio"], "weekly": r["weekly"],
            "tonnes": r["tonnes"], "now_weekly": now_w, "normal_weekly": normal_w, "usual_weekly": usual_w,
            "as_of": (last + timedelta(days=6)).isoformat()}
    return out


# ----------------------------------------------------------------------------- history
def base_rates(q: Q, today: date) -> dict[tuple[str, str], dict]:
    """Disrupted weeks starting in the months of the next 30 days since 2019: starts and weeks at risk."""
    months = sorted({today.month, (today + timedelta(days=WINDOW_DAYS)).month})
    got = q(f"""WITH w AS (SELECT place_kind, place_id, week, ratio, normal,
                                  lag(ratio) OVER (PARTITION BY place_kind, place_id ORDER BY week) AS prev
                           FROM traffic_weekly WHERE ratio IS NOT NULL)
                SELECT place_kind AS k, place_id AS id,
                       count(*) FILTER (WHERE ratio <= ? AND coalesce(prev, 1) > ?) AS starts,
                       count(*) FILTER (WHERE coalesce(prev, 1) > ?) AS at_risk
                FROM w WHERE month(week) IN ({', '.join('?' for _ in months)}) AND week < ? AND normal >= ?
                GROUP BY 1, 2""", [DISRUPTED, DISRUPTED, DISRUPTED, *months, today - timedelta(days=35), MIN_WEEKLY])
    return {(r["k"], r["id"]): {"starts": r["starts"], "at_risk": r["at_risk"]} for r in got}


def momentum(q: Q) -> dict:
    """All places of a kind together: the share of weeks 10-25% below normal followed within four
    weeks by a disrupted one, and of disrupted weeks still disrupted four weeks on, by weeks so far."""
    below = q("""WITH w AS (SELECT place_kind, ratio, normal,
                                   lead(ratio, 1) OVER p AS r1, lead(ratio, 2) OVER p AS r2,
                                   lead(ratio, 3) OVER p AS r3, lead(ratio, 4) OVER p AS r4
                            FROM traffic_weekly WINDOW p AS (PARTITION BY place_kind, place_id ORDER BY week))
                 SELECT place_kind AS k, count(*) AS n,
                        count(*) FILTER (WHERE least(coalesce(r1, 9), coalesce(r2, 9), coalesce(r3, 9), coalesce(r4, 9)) <= ?) AS hit
                 FROM w WHERE ratio > ? AND ratio <= ? AND normal >= ? AND r4 IS NOT NULL GROUP BY 1""",
              [DISRUPTED, DISRUPTED, BELOW, MIN_WEEKLY])
    runs = q("""WITH w AS (SELECT place_kind, place_id, week, ratio, normal,
                                  sum(CASE WHEN ratio > ? THEN 1 ELSE 0 END) OVER p AS grp,
                                  lead(ratio, 4) OVER p AS r4
                           FROM traffic_weekly WHERE ratio IS NOT NULL
                           WINDOW p AS (PARTITION BY place_kind, place_id ORDER BY week)),
                     d AS (SELECT place_kind, normal, r4,
                                  row_number() OVER (PARTITION BY place_kind, place_id, grp ORDER BY week) AS age
                           FROM w WHERE ratio <= ?)
                SELECT place_kind AS k, least(age, 8) AS age, count(*) AS n, count(*) FILTER (WHERE r4 <= ?) AS still
                FROM d WHERE normal >= ? AND r4 IS NOT NULL GROUP BY 1, 2""", [DISRUPTED, DISRUPTED, DISRUPTED, MIN_WEEKLY])
    out: dict = {"below": {}, "still": defaultdict(dict)}
    for r in below:
        if r["n"] >= 20:
            out["below"][r["k"]] = (r["hit"] / r["n"], r["n"])
    for r in runs:
        if r["n"] >= 10:
            out["still"][r["k"]][int(r["age"])] = (r["still"] / r["n"], r["n"])
    return out


def run_age(q: Q, kind: str, ident: str) -> int:
    """Weeks in a row up to the last one that were disrupted against normal."""
    got = q("SELECT ratio FROM traffic_weekly WHERE place_kind = ? AND place_id = ? ORDER BY week DESC LIMIT 60", [kind, ident])
    n = 0
    for r in got:
        if r["ratio"] is None or r["ratio"] > DISRUPTED:
            break
        n += 1
    return n


def weather_lifts(q: Q) -> dict:
    """For each port and all ports together: how much likelier a disrupted week was with a day of
    gales, big waves or heavy rain than in a week with nothing going on (port_cause_weeks)."""
    if not _has(q, "port_cause_weeks"):
        return {}
    got = q(f"""SELECT port_id,
                       count(*) FILTER (WHERE cause = 'none') AS n_none,
                       count(*) FILTER (WHERE cause = 'none' AND value <= ? * normal) AS h_none,
                       {', '.join(f"count(*) FILTER (WHERE {k}_days > 0) AS n_{k}, count(*) FILTER (WHERE {k}_days > 0 AND value <= ? * normal) AS h_{k}"
                                  for k in ('wind', 'swell', 'rain'))}
                FROM port_cause_weeks WHERE normal >= ? GROUP BY 1""", [DISRUPTED, DISRUPTED, DISRUPTED, DISRUPTED, MIN_WEEKLY])
    pool = defaultdict(float)
    for r in got:
        for k, v in r.items():
            if k != "port_id":
                pool[k] += v or 0

    def lift(r: dict, k: str, min_n: int) -> tuple[float, int] | None:
        if (r.get(f"n_{k}") or 0) < min_n or not r.get("n_none"):
            return None
        return max(0.0, r[f"h_{k}"] / r[f"n_{k}"] - r["h_none"] / r["n_none"]), int(r[f"n_{k}"])
    out = {"_all": {k: lift(pool, k, 10) for k in ("wind", "swell", "rain")}}
    for r in got:
        out[r["port_id"]] = {k: lift(r, k, 4) for k in ("wind", "swell", "rain")}
    return out


def storm_hits(q: Q) -> dict[str, tuple[float, int]]:
    """Of past PortWatch disruptions within reach of a port, the share whose port had a week 25%
    under normal in the event's first three weeks, by hazard (cyclone, flood)."""
    if not (_has(q, "port_disruptions") and _has(q, "traffic_weekly")):
        return {}
    got = q("""SELECT d.hazard, d.event_id, d.port_id, min(t.ratio) AS worst
               FROM port_disruptions d JOIN traffic_weekly t ON t.place_kind = 'port' AND t.place_id = d.port_id
                    AND t.week BETWEEN d.start_date - INTERVAL 6 DAY AND d.start_date + INTERVAL 20 DAY
               WHERE d.port_id IS NOT NULL AND d.port_id <> '' AND lower(coalesce(d.alert, '')) IN ('orange', 'red')
                     AND coalesce(d.distance_km, 0) <= 500 AND t.normal >= ?
               GROUP BY 1, 2, 3""", [MIN_WEEKLY])
    by: dict[str, list[bool]] = defaultdict(list)
    for r in got:
        h = "TC" if "cyclone" in (r["hazard"] or "").lower() or "storm" in (r["hazard"] or "").lower() else \
            "FL" if "flood" in (r["hazard"] or "").lower() else None
        if h and r["worst"] is not None:
            by[h].append(r["worst"] <= DISRUPTED)
    return {h: (sum(v) / len(v), len(v)) for h, v in by.items() if len(v) >= 5}


# ----------------------------------------------------------------------------- now and soon
_cache: dict[str, tuple[float, object]] = {}
_lock = threading.Lock()


def _kept(key: str, keep: float, make: Callable[[], object]):
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < keep:
        return hit[1]
    val = make()
    with _lock:
        _cache[key] = (time.time(), val)
    return val


def _http_get(url: str, params: dict) -> object:
    import httpx
    r = httpx.get(url, params=params, timeout=40, headers={"User-Agent": "worldmodel (local app)"})
    r.raise_for_status()
    return r.json()


def forecasts(points: list[tuple[str, float, float]], get: Get | None = None) -> dict[str, list[dict]]:
    """Next 7 days at each (id, lat, lon): strongest gust (km/h), rain (mm) and highest waves (m),
    from Open-Meteo, several places a call. Kept three hours."""
    get = get or _http_get
    pts = sorted(points)

    def make() -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for i in range(0, len(pts), CHUNK):
            part = pts[i:i + CHUNK]
            lat = ",".join(f"{p[1]:.3f}" for p in part)
            lon = ",".join(f"{p[2]:.3f}" for p in part)
            w = get(OPEN_METEO, {"latitude": lat, "longitude": lon, "daily": "wind_gusts_10m_max,precipitation_sum",
                                 "forecast_days": 7, "wind_speed_unit": "kmh", "timezone": "UTC"})
            try:
                m = get(MARINE, {"latitude": lat, "longitude": lon, "daily": "wave_height_max", "forecast_days": 7, "timezone": "UTC"})
            except Exception:  # noqa: BLE001 - waves are a bonus; gusts and rain still count
                m = None
            ws = w if isinstance(w, list) else [w]
            ms = m if isinstance(m, list) else [m] * len(part) if m else [None] * len(part)
            for p, a, b in zip(part, ws, ms):
                d = (a or {}).get("daily") or {}
                waves = ((b or {}).get("daily") or {}).get("wave_height_max") or []
                out[p[0]] = [{"day": t, "gust": (d.get("wind_gusts_10m_max") or [None] * 7)[j],
                              "rain": (d.get("precipitation_sum") or [None] * 7)[j],
                              "wave": waves[j] if j < len(waves) else None} for j, t in enumerate(d.get("time") or [])]
        return out
    return _kept("fc:" + "|".join(p[0] for p in pts), FORECAST_KEEP, make)  # type: ignore[return-value]


def rough_days(days: list[dict]) -> dict[str, list[str]]:
    """The forecast days over each line: gusts, waves, rain."""
    out: dict[str, list[str]] = {"wind": [], "swell": [], "rain": []}
    for d in days:
        if (d.get("gust") or 0) >= GUST_KMH:
            out["wind"].append(d["day"])
        if (d.get("wave") or 0) >= WAVE_M:
            out["swell"].append(d["day"])
        if (d.get("rain") or 0) >= RAIN_MM:
            out["rain"].append(d["day"])
    return out


def strike_parts(q: Q, today: date) -> dict[str, dict]:
    """Each port's strike risk in the next 30 days from Strike watch (the biggest if several)."""
    from worldmodel_api import port_causes
    try:
        sw = port_causes.strike_watch(q, today)
    except Exception:  # noqa: BLE001 - warehouses before 1.19.0
        return {}
    out: dict[str, dict] = {}
    win_a, win_b = today, today + timedelta(days=WINDOW_DAYS)
    for a in sw["agreements"]:
        if a["status"] == "notice":
            share, how = 1.0, "strike notice given"
        elif a["end"]:
            end = date.fromisoformat(a["end"])
            ra, rb = end - timedelta(days=90), end + timedelta(days=90)
            if a["status"] not in ("settled",) and end < today:
                ra, rb = today - timedelta(days=90), today + timedelta(days=90)
            overlap = max(0, (min(rb, win_b) - max(ra, win_a)).days)
            share, how = overlap / 180.0, f"ends {a['end']}"
        else:
            share, how = 0.0, "end date not found"
        p = a["chance"] * share
        if p <= 0:
            continue
        for pid in a["port_ids"]:
            if p > out.get(pid, {}).get("p", 0):
                out[pid] = {"p": p, "label": f"Strike watch: {a['level']} {_pct(a['chance'])} for the {a['name']} ({how}), "
                                              f"{_pct(share)} of it in the next 30 days", "tag": f"Agreement {how}"}
    return out


def fighting(q: Q, today: date) -> dict:
    """Fighting events of the last 455 days in 1-degree cells: (lat, lon, day)."""
    if not _has(q, "conflict_events"):
        return {}
    got = q(f"""SELECT lat, lon, day FROM conflict_events WHERE day >= ? AND lat IS NOT NULL AND lon IS NOT NULL
                AND kind IN ({', '.join('?' for _ in FIGHT_KINDS)})""", [today - timedelta(days=455), *FIGHT_KINDS])
    cells: dict[tuple[int, int], list[tuple[float, float, date]]] = defaultdict(list)
    for r in got:
        cells[(math.floor(r["lat"]), math.floor(r["lon"]))].append((r["lat"], r["lon"], r["day"]))
    return cells


def fights_near(cells: dict, lat: float, lon: float, radius: float, today: date) -> tuple[int, int]:
    """Events within `radius` km: in the last 90 days, and in the same 90 days a year before."""
    dlat = int(radius / 111) + 1
    dlon = int(radius / (111 * max(0.2, math.cos(math.radians(lat))))) + 1
    now = before = 0
    a, b0, b1 = today - timedelta(days=90), today - timedelta(days=455), today - timedelta(days=365)
    for i in range(math.floor(lat) - dlat, math.floor(lat) + dlat + 1):
        for j in range(math.floor(lon) - dlon, math.floor(lon) + dlon + 1):
            for (la, lo, d) in cells.get((i, ((j + 180) % 360) - 180), ()):
                if km(lat, lon, la, lo) > radius:
                    continue
                if d >= a:
                    now += 1
                elif b0 <= d < b1:
                    before += 1
    return now, before


def conflict_part(now: int, before: int, radius: float) -> tuple[float, str] | None:
    if not now:
        return None
    p = 0.05 if now < 5 else 0.10 if now < 20 else 0.20
    rising = now >= 3 and now > 2 * before
    if rising:
        p += 0.10
    return p, (f"{now} fighting event{'s' if now > 1 else ''} within {round(radius)} km in 90 days"
               f"{f', up from {before} a year before' if rising else ''}")


def crisiswatch(q: Q) -> tuple[str | None, dict[str, str]]:
    if not _has(q, "events"):
        return None, {}
    got = q("""SELECT entity_id, subkind, start_date FROM events WHERE kind = 'crisiswatch'
               AND start_date = (SELECT max(start_date) FROM events WHERE kind = 'crisiswatch')""", [])
    if not got:
        return None, {}
    return str(got[0]["start_date"])[:7], {r["entity_id"]: r["subkind"] for r in got}


def crowd_for(q: Q, words: list[str]) -> list[dict]:
    if not words or not _has(q, "crowd_questions"):
        return []
    like = " OR ".join("lower(title) LIKE ?" for _ in words)
    got = q(f"""SELECT question_key, site, title, url, chance, closes FROM crowd_questions
                WHERE status = 'open' AND (closes IS NULL OR closes >= current_date) AND kind = 'binary' AND chance IS NOT NULL AND ({like})
                ORDER BY volume DESC NULLS LAST, forecasters DESC NULLS LAST LIMIT 3""", [f"%{w.lower()}%" for w in words])
    return [{"key": g["question_key"], "site": g["site"], "title": g["title"], "url": g["url"], "chance": _r(g["chance"], 3),
             "closes": str(g["closes"])[:10] if g["closes"] else None} for g in got]


# ----------------------------------------------------------------------------- impact
def past_hits(q: Q) -> tuple[dict[tuple[str, str], dict], dict[str, dict]]:
    """Each place's clear past hits (middle calls lost and days back) and, for each kind of place,
    the middle hit as a share of a normal week."""
    if not _has(q, "traffic_impacts"):
        return {}, {}
    got = falls(q("""SELECT impact_id, origin, hazard, place_kind, place_id, worst_week, lost_calls, recover_days, base_weekly,
                            title, start_date
                     FROM traffic_impacts WHERE clear AND lost_calls > 0 ORDER BY start_date""", []))
    by: dict[tuple[str, str], list[dict]] = defaultdict(list)
    share: dict[str, list[float]] = defaultdict(list)
    back: dict[str, list[float]] = defaultdict(list)
    for r in got:
        by[(r["place_kind"], r["place_id"])].append(r)
        if r["base_weekly"]:
            share[r["place_kind"]].append(r["lost_calls"] / r["base_weekly"])
        if r["recover_days"] is not None:
            back[r["place_kind"]].append(r["recover_days"])
    own = {}
    for key, hits in by.items():
        days = [h["recover_days"] for h in hits if h["recover_days"] is not None]
        worst = max(hits, key=lambda h: h["lost_calls"])
        own[key] = {"n": len(hits), "lost": statistics.median(h["lost_calls"] for h in hits),
                    "days": statistics.median(days) if days else None,
                    "worst": f"{worst['title']} ({worst['start_date'].year}): {round(worst['lost_calls']):,} calls lost"
                             + (f", back in {worst['recover_days']} days" if worst["recover_days"] is not None else "")}
    pooled = {k: {"share": statistics.median(v), "days": statistics.median(back[k]) if back[k] else None, "n": len(v)}
              for k, v in share.items() if len(v) >= 5}
    return own, pooled


def goods_values(q: Q) -> dict[str, dict]:
    """Goods value through each PortWatch port in its last year of goods-by-port data."""
    if not _has(q, "port_goods"):
        return {}
    from worldmodel_api.port_goods import GOODS_ROWS, WINDOW
    try:
        got = q(f"""SELECT g.port_id, any_value(g.currency) AS currency, sum(g.value) AS value, max(w.last_p) AS last_p
                    FROM port_goods g JOIN {WINDOW} w USING (port_key)
                    WHERE g.port_id IS NOT NULL AND g.port_id <> '' AND g.kind = 'sea' AND g.period BETWEEN w.first_p AND w.last_p
                          AND {GOODS_ROWS} AND g.value IS NOT NULL
                    GROUP BY g.port_id""", [])
    except Exception:  # noqa: BLE001
        return {}
    return {r["port_id"]: {"value": r["value"], "currency": r["currency"], "to": r["last_p"].isoformat()} for r in got if r["value"]}


def _money(v: float, cur: str | None) -> str:
    sym = {"NZD": "NZ$", "AUD": "A$", "USD": "US$", "GBP": "£", "EUR": "€", "CAD": "C$"}.get(cur or "", f"{cur or ''} ")
    for div, word in ((1e12, "t"), (1e9, "b"), (1e6, "m")):
        if v >= div:
            return f"{sym}{v / div:.1f}{word}".replace(".0", "")
    return f"{sym}{v:,.0f}"


def _tonnes(v: float) -> str:
    return f"{v / 1e6:.1f} million tonnes" if v >= 1e6 else f"{v / 1e3:,.0f} thousand tonnes" if v >= 1e3 else f"{v:,.0f} tonnes"


# ----------------------------------------------------------------------------- the watch
def _regions() -> dict[str, str]:
    groups = {g: key for key, _, gs in REGIONS for g in gs}
    out = {}
    for m in catalogue.memberships():
        if not m.get("valid_to") and m["group_id"] in groups and m["member_id"] not in out:
            out[str(m["member_id"])] = groups[str(m["group_id"])]
    return out


def compute(q: Q, today: date | None = None, settings: dict | None = None, get: Get | None = None,
            alerts_fn: Callable[[], list[dict]] | None = None) -> dict:
    """Every port and chokepoint with weekly figures, each with where it stands, the parts of its
    chance, the chance, and its likely impact. Not filtered: see watch()."""
    from worldmodel_api import disasters, transport

    today = today or _today()
    settings = settings or {}
    notes: list[str] = []
    stand = standing(q)
    if not stand:
        return {"places": [], "notes": ["No weekly port and chokepoint figures yet: a refresh and rebuild makes them (Settings > Transport > Ports)."],
                "as_of": None, "today": today.isoformat()}
    base = base_rates(q, today)
    mom = momentum(q)
    lifts = weather_lifts(q)
    storms = storm_hits(q)
    strikes = strike_parts(q, today)
    cells = fighting(q, today)
    cw_month, cw = crisiswatch(q)
    own_hits, pooled = past_hits(q)
    goods = goods_values(q)
    ports, chokes = _layer_props(q, "ports"), _layer_props(q, "chokepoints")
    regions = _regions()
    tcfg = catalogue.transport() or {}
    shores = tcfg.get("chokepoints") or {}
    lw = tcfg.get("lane_watch") or {}
    lane_cfg = {transport.shore_key(k): v for k, v in (lw.get("lanes") or {}).items()}
    main_lanes = [transport.shore_key(k) for k in lw.get("main") or []]
    keys = [k for k in str(settings.get("discover_key_countries") or "").split(",") if k] or KEY_DEFAULT

    weather_ids: set[str] = set()
    if _has(q, "port_weather"):
        weather_ids = {r["port_id"] for r in q("SELECT DISTINCT port_id FROM port_weather", [])}
    fc: dict[str, list[dict]] = {}
    # the two live reads (Open-Meteo forecasts, GDACS alerts) go side by side: GDACS alone can take most of a minute
    with ThreadPoolExecutor(2) as pool:
        fc_job = None
        if settings.get("risk_watch_forecast", True) and weather_ids:
            pts = [(pid, ports[pid]["lat"], ports[pid]["lon"]) for pid in weather_ids
                   if pid in ports and ports[pid].get("lat") is not None and stand.get(("port", pid), {}).get("weekly", 0) >= MIN_WEEKLY]
            fc_job = pool.submit(forecasts, pts, get)
        elif not weather_ids:
            notes.append("No port weather history yet (Settings > Transport > Weather at ports), so forecast weather is left out.")
        alerts_job = pool.submit(alerts_fn if alerts_fn else lambda: disasters.gdacs_recent(10)["rows"])
    if fc_job is not None:
        try:
            fc = fc_job.result()
        except Exception as exc:  # noqa: BLE001 - offline: the weather part is left out
            notes.append(f"The weather forecast could not be read ({str(exc)[:120]}), so forecast gales, waves and rain are left out.")
    alerts: list[dict] = []
    try:
        alerts = [a for a in alerts_job.result() if a["kind"] in STORM_KM and a["alert"] in ("orange", "red")
                  and (a.get("to") or a.get("when") or "")[:10] >= (today - timedelta(days=1)).isoformat()]
    except Exception as exc:  # noqa: BLE001
        notes.append(f"GDACS storm alerts could not be read ({str(exc)[:120]}).")

    trade = _lane_trade(q, keys)
    has_links = _has(q, "port_links")
    out = []
    for (kind, ident), s in stand.items():
        props = (ports if kind == "port" else chokes).get(ident, {})
        name = props.get("name") or ident
        weekly = s["weekly"] or 0
        row = {"kind": kind, "id": ident, "name": name, "entity_id": s["entity_id"] or props.get("country"),
               "lat": props.get("lat"), "lon": props.get("lon"), "weekly": _r(weekly), "now_weekly": _r(s["now_weekly"]),
               "normal_weekly": _r(s["normal_weekly"]), "usual_weekly": _r(s["usual_weekly"]), "vs_normal": _r(100 * (s["short"] - 1)) if s["short"] is not None else None,
               "vs_usual": _r(100 * (s["long"] - 1)) if s["long"] is not None else None, "basis": s["basis"],
               "status": s["status"], "as_of": s["as_of"], "parts": [], "tags": []}
        ent = row["entity_id"]
        row["region"] = regions.get(ent or "", "other") if kind == "port" else None
        if kind == "chokepoint":
            sk = transport.shore_key(name)
            row["key"] = sk
            row["main"] = sk in main_lanes
            row["shores"] = next((v for k, v in shores.items() if transport.shore_key(k) == sk), [])
            row["detour"] = (lane_cfg.get(sk) or {}).get("detour")
            row["crowd"] = crowd_for(q, (lane_cfg.get(sk) or {}).get("crowd") or [])
            row["trade"] = trade.get(sk)
        if weekly < MIN_WEEKLY or s["status"] is None:
            row.update(status=None, chance=None, level=None, note="not enough ships a week to call", impact=None, score=0)
            out.append(row)
            continue
        parts = row["parts"]
        disrupted = s["status"] == "disrupted"
        if disrupted:
            age = run_age(q, kind, ident) if s["basis"] == "normal" else 8
            table = mom["still"].get(kind, {})
            got = table.get(min(max(age, 1), 8))
            if got:
                parts.append({"part": "falling", "p": got[0], "label": f"Already disrupted ({'for 8 weeks or more' if age >= 8 else f'{age} week' + ('s' if age > 1 else '')}"
                              f"{', against usual years' if s['basis'] == 'usual' else ''}): {_pct(got[0])} of past disruptions this old "
                              f"lasted four more weeks ({got[1]:,} cases)"})
            else:
                p = age / (age + 4.0)
                parts.append({"part": "falling", "p": p, "label": f"Already disrupted for {age} weeks: about {_pct(p)} chance of four more (rule of thumb)"})
            row["note"] = "chance it is still disrupted in 4 weeks"
            row["tags"].append(f"{round(abs(100 * (s['worst'] - 1)))}% below {s['basis']}")
        else:
            b = base.get((kind, ident))
            if b and b["at_risk"] >= 8:
                rate = (b["starts"] + 0.5) / (b["at_risk"] + 1)
                p = per_window(rate)
                parts.append({"part": "base", "p": p, "label": f"Base rate: {b['starts']} disrupted spell{'s' if b['starts'] != 1 else ''} began in these months "
                              f"since 2019 ({b['at_risk']} weeks)"})
            else:
                parts.append({"part": "base", "p": 0.05, "label": "Base rate: too little history here, 5% assumed"})
            if s["status"] == "below" and kind in mom["below"]:
                p, n = mom["below"][kind]
                parts.append({"part": "falling", "p": p, "label": f"Already {round(abs(100 * (s['worst'] - 1)))}% below {s['basis']}: {_pct(p)} of past dips this deep "
                              f"turned into a disrupted week within four ({n:,} cases)"})
                row["tags"].append(f"{round(abs(100 * (s['worst'] - 1)))}% below {s['basis']}")
        # forecast weather (ports with weather history)
        if kind == "port" and ident in fc:
            rough = rough_days(fc[ident])
            mine, pool = lifts.get(ident) or {}, lifts.get("_all") or {}
            best = None
            for k, days in rough.items():
                if not days:
                    continue
                lift = mine.get(k) or pool.get(k)
                if lift and lift[0] > 0 and (best is None or lift[0] > best[1]):
                    best = (k, lift[0], days, lift[1], bool(mine.get(k)))
            words = {"wind": "gusts of 60 km/h or more", "swell": "waves of 4 m or more", "rain": "rain of 50 mm or more"}
            tags = {"wind": "Gales", "swell": "Big swell", "rain": "Heavy rain"}
            for k, days in rough.items():
                if days:
                    row["tags"].append(f"{tags[k]} forecast {date.fromisoformat(days[0]).strftime('%a %d %b')}")
            if best:
                k, p, days, n, own = best
                p = min(0.6, p * (1.0 if len(days) == 1 else 1.3))
                parts.append({"part": "weather", "p": p, "label": f"{len(days)} day{'s' if len(days) > 1 else ''} of {words[k]} in the 7-day forecast: "
                              f"disrupted weeks were {_pct(p)} likelier with such days ({n:,} weeks{' here' if own else ', all ports'})"})
        # storms on the way
        if row["lat"] is not None:
            for a in alerts:
                d = km(row["lat"], row["lon"], a["lat"], a["lon"])
                if d <= STORM_KM[a["kind"]]:
                    hit = storms.get(a["kind"])
                    p, how = (hit[0], f"{_pct(hit[0])} of {hit[1]} past ones that close cut a port's calls 25%") if hit else (0.3, "30% assumed (too few past ones)")
                    parts.append({"part": "storm", "p": p, "label": f"GDACS {a['alert']} {'cyclone' if a['kind'] == 'TC' else 'flood'} alert "
                                  f"{a.get('name') or ''} {round(d)} km away: {how}"})
                    row["tags"].append(f"{'Cyclone' if a['kind'] == 'TC' else 'Flood'} {round(d)} km away (GDACS {a['alert']})")
                    break
        # strikes
        if kind == "port" and ident in strikes:
            if strikes[ident]["p"] >= 0.01:
                parts.append({"part": "strike", "p": strikes[ident]["p"], "label": strikes[ident]["label"]})
            row["tags"].append(strikes[ident]["tag"])
        # fighting and CrisisWatch
        if row["lat"] is not None and cells:
            rad = FIGHT_KM[kind]
            n, before = fights_near(cells, row["lat"], row["lon"], rad, today)
            got = conflict_part(n, before, rad)
            if got:
                parts.append({"part": "conflict", "p": got[0], "label": got[1]})
                row["tags"].append(f"{n} fighting events nearby in 90 days")
        bad = [c for c in (row.get("shores") or [ent]) if cw.get(c or "") in ("deteriorated", "risk_alert")]
        if bad:
            alert = any(cw[c] == "risk_alert" for c in bad)
            parts.append({"part": "conflict", "p": 0.10 if alert else 0.05,
                          "label": f"CrisisWatch {cw_month}: {', '.join(bad)} {'conflict risk alert' if alert else 'deteriorated'}"})
            row["tags"].append(f"CrisisWatch: {', '.join(bad)} {'risk alert' if alert else 'deteriorated'}")
        for c in row.get("crowd") or []:
            row["tags"].append(f"Crowd: {_pct(c['chance'])} on '{c['title'][:60]}'")
            break
        chance = join([p["p"] for p in parts])
        row["chance"], row["level"] = round(chance, 3), level(chance)
        for p in parts:
            p["p"] = round(p["p"], 3)
        row["impact"] = _impact(row, s, own_hits.get((kind, ident)), pooled.get(kind), goods.get(ident),
                                q if kind == "port" and has_links else None, ports)
        row["score"] = round(chance * ((row["impact"] or {}).get("lost") or 0), 2)
        if not row["tags"]:
            row["tags"].append("Nothing unusual")
        out.append(row)
    out.sort(key=lambda r: -(r["score"] or 0))
    return {"places": out, "notes": notes, "as_of": next(iter(stand.values()))["as_of"], "today": today.isoformat(),
            "alerts": len(alerts), "forecast_ports": len(fc), "crisiswatch_month": cw_month, "key_countries": keys}


def _impact(row: dict, s: dict, own: dict | None, pooled: dict | None, goods: dict | None, q: Q | None,
            names: dict[str, dict] | None = None) -> dict | None:
    weekly = s["weekly"] or 0
    unit = "calls" if row["kind"] == "port" else "transits"
    if own and own["n"] >= 1:
        lost, days, basis = own["lost"], own["days"], f"the middle of {own['n']} past hit{'s' if own['n'] > 1 else ''} here"
    elif pooled:
        lost, days, basis = pooled["share"] * weekly, pooled["days"], f"the middle hit at {'ports' if row['kind'] == 'port' else 'chokepoints'} scaled to its size"
    else:
        lost, days, basis = 0.25 * weekly * 4.35, None, "no past hits to go by: a month 25% under normal"
    ref = s["usual_weekly"] if s["basis"] == "usual" else s["normal_weekly"]
    if row["status"] == "disrupted" and ref and s["now_weekly"] is not None:
        lost = max(lost, (ref - s["now_weekly"]) * 4.35)
        basis = "what it is losing now, over a month"
    usual = max(weekly, ref or 0)
    share = 100 * lost / (usual * 4.35) if usual else None
    lines = []
    if s.get("tonnes") and weekly:
        lines.append(f"About {_tonnes(s['tonnes'] * lost / weekly)} of cargo held up")
    if goods and share is not None:
        lines.append(f"Goods through it: {_money(goods['value'], goods['currency'])} in the year to {goods['to'][:7]}")
    if own:
        lines.append(f"Worst here: {own['worst']}")
    if q is not None:  # given only when the port_links table is there
        from worldmodel_api.ports import links
        nxt = [r["name"] for r in links(q, row["id"], 3, names) if r["direction"] == "out"][:3]
        if nxt:
            lines.append(f"Knock-on: {', '.join(nxt)}")
    if row.get("detour"):
        lines.append(f"Way round: {row['detour']}")
    if row.get("trade"):
        t = row["trade"]
        lines.append(f"About {_money(t['world_usd'], 'USD')} of goods a year on routes through it ({t['year']})"
                     + "".join(f"; {c['name']} {round(100 * c['share'])}% of its trade" for c in t["keys"]))
    lvl = impact_level(share)
    if row["kind"] == "chokepoint" and row.get("trade") and row["trade"].get("world_usd", 0) >= 1e12:
        lvl = "Severe"
    text = f"~{round(lost):,} {unit} lost" + (f", back in about {round(days)} days" if days is not None else "")
    return {"lost": round(lost, 1), "days": _r(days, 0), "share": _r(share), "level": lvl, "text": text, "basis": basis, "lines": lines}


def _lane_trade(q: Q, keys: list[str]) -> dict[str, dict]:
    """Trade on routes through each chokepoint in whatif.yaml: the world's and each key country's share."""
    from worldmodel_api import transport, whatif

    cfg = catalogue.whatif()
    if not cfg:
        return {}
    try:
        cache = whatif.trade_pairs(q)
    except Exception:  # noqa: BLE001
        return {}
    if not cache[1]:
        return {}
    out = {}
    for name in cfg:
        got = whatif.chokepoint(q, name, limit=100000, pairs_cache=cache)
        if not got.get("rows"):
            continue
        by = {r["entity_id"]: r for r in got["rows"]}
        out[transport.shore_key(name)] = {"year": got.get("year"), "world_usd": got.get("world_usd") or 0,
                                          "keys": [{"id": k, "name": by[k]["name"], "share": by[k]["share"]} for k in keys if k in by and by[k]["share"] >= 0.01]}
    return out


def _cached(q: Q, settings: dict, today: date, build: str, get: Get | None = None,
            alerts_fn: Callable[[], list[dict]] | None = None) -> dict:
    """compute()'s answer, worked out again every WATCH_KEEP seconds. It takes 12 s on the full data, so the last answer is given
    at once while the new one is made; `refreshing` says so and the page asks again."""
    live = bool(settings.get("risk_watch_forecast", True))
    key = (live, today, build, int(time.time() // WATCH_KEEP))
    d = _WATCH.get(key, lambda: compute(q, today, settings, get, alerts_fn), wait=120)
    return {**d, "refreshing": _WATCH.key != key}


# the last answer will do meanwhile, unless the forecast was switched on or off
_WATCH = busy.Kept("the port and sea lane watch", stale_ok=lambda old, new: old is not None and old[0] == new[0])


def watch(q: Q, kind: str = "port", view: str = "top", region: str | None = None, size: int | None = None,
          limit: int = 10, offset: int = 0, settings: dict | None = None, today: date | None = None, build: str = "",
          get: Get | None = None, alerts_fn: Callable[[], list[dict]] | None = None) -> dict:
    """One table: ports (kind port) or sea lanes (kind chokepoint), picked by view:
    top (highest chance times impact), mine (key countries' ports first / lanes on their routes),
    below (below normal or disrupted now), risky (medium or high chance), main (the main lanes),
    all. region narrows ports to a region; size to the busiest N by ship calls."""
    settings = settings or {}
    today = today or _today()
    d = _cached(q, settings, today, build, get, alerts_fn)
    rows = [r for r in d["places"] if r["kind"] == kind]
    callable_ = [r for r in rows if r.get("chance") is not None]
    tiles = {"total": len(rows), "judged": len(callable_), "disrupted": sum(1 for r in rows if r["status"] == "disrupted"),
             "below": sum(1 for r in rows if r["status"] == "below"),
             "normal": sum(1 for r in rows if r["status"] == "normal"),
             "high": sum(1 for r in callable_ if r["level"] == "high"), "medium": sum(1 for r in callable_ if r["level"] == "medium"),
             "storms": sum(1 for r in callable_ if any(p["part"] in ("weather", "storm") for p in r["parts"]))}
    keys = d.get("key_countries") or KEY_DEFAULT
    if size:
        busiest = sorted(rows, key=lambda r: -(r["weekly"] or 0))[:size]
        ids = {r["id"] for r in busiest}
        rows = [r for r in rows if r["id"] in ids]
    if region and kind == "port":
        rows = [r for r in rows if r.get("region") == region]
    if view == "main":
        rows = [r for r in rows if r.get("main")]
    elif view == "mine":
        if kind == "port":
            rows = [r for r in rows if r.get("entity_id") in keys]
        else:
            rows = [r for r in rows if r.get("trade") and r["trade"]["keys"]]
    elif view == "below":
        rows = [r for r in rows if r["status"] in ("below", "disrupted")]
    elif view == "risky":
        rows = [r for r in rows if r.get("level") in ("medium", "high")]
    elif view == "top":
        rows = [r for r in rows if r.get("chance") is not None]
    rows.sort(key=lambda r: (r.get("chance") is None, -(r["score"] or 0), -(r["chance"] or 0)))
    total = len(rows)
    as_of = next((r["as_of"] for r in d["places"] if r["kind"] == kind), d["as_of"])  # ports and lanes can end a week apart
    return {"rows": rows[offset:offset + limit], "count": total, "tiles": tiles, "notes": d["notes"], "as_of": as_of,
            "today": d["today"], "refreshing": d.get("refreshing", False), "forecast_ports": d.get("forecast_ports", 0), "alerts": d.get("alerts", 0),
            "regions": [{"id": k, "name": n} for k, n, _ in REGIONS], "key_countries": keys}


def disrupted_between(q: Q, kind: str, ident: str, start: str, due: str, mode: str = "hit") -> bool | None:
    """For a logged call: hit — a week 25% under normal between start and due (None while due is
    not yet covered); still — the place stood disrupted in the four weeks to due."""
    if not _has(q, "traffic_weekly"):
        return None
    last = q("SELECT max(week) AS w FROM traffic_weekly WHERE place_kind = ? AND place_id = ?", [kind, ident])[0]["w"]
    if not last:
        return None
    a, b = _monday(date.fromisoformat(start)), date.fromisoformat(due)
    if mode == "still":
        if last < _monday(b):
            return None
        got = standing(q, b, (kind, ident)).get((kind, ident))
        return None if not got or got["status"] is None else got["status"] == "disrupted"
    hit = q("""SELECT count(*) AS n FROM traffic_weekly WHERE place_kind = ? AND place_id = ? AND week BETWEEN ? AND ?
               AND ratio <= ? AND normal >= ?""", [kind, ident, a, b, DISRUPTED, MIN_WEEKLY])[0]["n"]
    if hit:
        return True
    return False if last >= _monday(b) else None
