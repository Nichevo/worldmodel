"""Every flight OpenSky saw in a day, and the routes flown between airports.

Once a day the previous UTC day's list of all flights is asked of OpenSky's /flights/all in 12
pieces of two hours (one ask each; OpenSky's flights allowance is its own, 4,000 a day with an API
client). Each flight has the airport OpenSky guesses it left and the one it landed at. Kept:

- <home>/live/flights/days/YYYY-MM-DD.json.gz: every flight that day, as
  [hex code, callsign, from, to, first seen, last seen] (a plane card's "Recent flights").
- <home>/live/flights/routes/YYYY-MM-DD.json: per airport pair (both ways together) the flights,
  airlines, plane types and departure hours (UTC), and flights per airport (map, route cards,
  Transport > Routes).

The same daily list feeds the airport busy-hours counts (airbusy.py), instead of two asks per
airport per day. Settings > Transport: "Routes flown" (routes_flown) and "Keep routes flown for"
(routes_keep_days). A piece OpenSky refuses (its limit, a bad key) is asked again a few hours later.
"""

from __future__ import annotations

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
UA = {"User-Agent": "worldmodel (personal research tool)"}
DAY = 86400
WINDOW = 7200             # OpenSky allows at most two hours a request
READY_AFTER = 30 * 3600   # a UTC day's flights are complete about this long after it starts (batch at night)
BACKFILL_DAYS = 14        # days fetched back the first time
ASK_GAP = 2.0             # seconds between asks
ROUND_EVERY = 3 * 3600    # the collector looks for a new day this often
KEEP_DEFAULT = 730
LOW_CREDITS = 300         # older days are not filled in when OpenSky's flights allowance has less than this left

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
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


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


def save_day(d: str, rows: list[list], type_of=None) -> None:
    path = day_path(d)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(rows, fh, separators=(",", ":"))
    tmp.replace(path)
    _write(routes_path(d), summarise(rows, type_of))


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


class Collector:
    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.busy = False
        self.state: dict = {}
        self.remaining: int | None = None

    def status(self) -> dict:
        st = _read(root() / "status.json", {})
        days = days_saved()
        return {**st, "busy": self.busy, "days": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
                "credits_left": self.remaining}

    def _save_state(self, **kw) -> None:
        st = _read(root() / "status.json", {})
        st.update(kw)
        _write(root() / "status.json", st)

    def start(self, settings_fn) -> None:
        if self.thread and self.thread.is_alive():
            return

        def run():
            time.sleep(90)
            while True:
                s = settings_fn() or {}
                try:
                    if s.get("routes_flown", True):
                        self.round(s)
                except Exception as exc:  # noqa: BLE001 - tried again next round
                    log.warning("routes flown: %s", exc)
                    self._save_state(error=str(exc)[:300])
                time.sleep(ROUND_EVERY)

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
                                               "city": p.get("city"), "country": p.get("country"), "lon": lon, "lat": lat}
        return out
    return _cached("airports_by_icao", build)


def period(days: int, end: str | None = None) -> list[str]:
    """The last `days` saved days (up to `end`)."""
    have = [d for d in days_saved() if not end or d <= end]
    return have[-days:]


def merged(days: list[str]) -> dict:
    """Routes over several days added together (kept in memory a few minutes)."""
    key = ",".join(days)
    with _lock:
        hit = _route_cache.get(key)
        if hit and time.time() - hit[0] < 300:
            return hit[1]
    pairs: dict[str, dict] = {}
    ports: dict[str, Counter] = defaultdict(Counter)
    flights = no_airport = 0
    for d in days:
        got = _read(routes_path(d), {})
        flights += got.get("flights") or 0
        no_airport += got.get("no_airport") or 0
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
    return out


def _name(ap: dict | None, code: str) -> str:
    return (ap or {}).get("city") or (ap or {}).get("name") or code


def map_routes(q, days: int = 7, airport: str | None = None, min_per_day: float = 0.5, limit: int = 2500) -> dict:
    """Routes as map lines (thicker for more flights a day) and airports as points."""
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
        rows.append((per, a, b, v))
    rows.sort(key=lambda r: -r[0])
    if focus:
        rows = [r for r in rows if focus in (r[1], r[2])] + [r for r in rows if focus not in (r[1], r[2])][:limit]
    else:
        rows = rows[:limit]
    feats, used = [], Counter()
    for per, a, b, v in rows:
        pa, pb = aps[a], aps[b]
        start, end = (a, b) if not focus or a == focus else (b, a)
        ps, pe = aps[start], aps[end]
        feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": great_circle((ps["lon"], ps["lat"]), (pe["lon"], pe["lat"]))},
                      "properties": {"id": k_of(a, b), "kind": "route", "a": a, "b": b, "a_name": _name(pa, a), "b_name": _name(pb, b),
                                     "per_day": round(per, 1), "flights": v["n"], "focus": bool(focus and focus in (a, b))}})
        used[a] += v["n"]
        used[b] += v["n"]
    for code, n in used.items():
        ap = aps[code]
        props = {"id": code, "kind": "airport", "icao": code, "iata": ap.get("iata"), "name": _name(ap, code),
                 "per_day": round(n / n_days, 1), "focus": code == focus}
        if focus and code != focus and pair_key(code, focus) in got["pairs"]:
            props["to_focus"] = round(got["pairs"][pair_key(code, focus)]["n"] / n_days, 1)
            props["label"] = f"{_name(ap, code)} {props['to_focus']:g}"
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [ap["lon"], ap["lat"]]}, "properties": props})
    return {"type": "FeatureCollection", "features": feats, "days": n_days, "from": span[0], "to": span[-1],
            "flights": got["flights"], "no_airport": got["no_airport"], "airport": focus,
            "note": f"{len(rows):,} routes, {got['flights'] / n_days:,.0f} flights a day ({span[0]} to {span[-1]}, UTC days)"}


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


def airport(q, code: str, days: int = 7) -> dict:
    """Where flights from one airport go: flights a day to each airport and to each country."""
    code = code.upper()
    aps = _airports(q)
    if code not in aps:  # an IATA code
        code = next((k for k, v in aps.items() if (v.get("iata") or "").upper() == code), code)
    span = period(days)
    got = merged(span) if span else {"pairs": {}, "airports": {}}
    rows, by_country = [], Counter()
    for k, v in got["pairs"].items():
        a, b = k.split("|")
        if code not in (a, b):
            continue
        other = b if a == code else a
        ap = aps.get(other) or {}
        per = v["n"] / max(1, len(span))
        rows.append({"icao": other, "iata": ap.get("iata"), "name": _name(ap, other), "country": ap.get("country"), "per_day": round(per, 1)})
        by_country[ap.get("country") or "?"] += per
    rows.sort(key=lambda r: -r["per_day"])
    total = sum(by_country.values()) or 1
    counts = got["airports"].get(code) or {}
    return {"icao": code, "name": _name(aps.get(code), code), "days": len(span), "destinations": rows[:60],
            "countries": [{"country": c, "per_day": round(n, 1), "share": round(n / total, 3)} for c, n in by_country.most_common(12)],
            "departures_per_day": round((counts.get("dep") or 0) / max(1, len(span)), 1),
            "arrivals_per_day": round((counts.get("arr") or 0) / max(1, len(span)), 1)}


def table(q, country: str | None = None, days: int = 7, compare: str = "4w", limit: int = 200, by: str = "route") -> dict:
    """Busiest routes (or country pairs), flights a day now against before: the 4 weeks before, or a year ago."""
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
    now_m, old_m = merged(span), merged(old) if old else {"pairs": {}}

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
        if want:
            ca = a if by == "country" else (aps.get(a) or {}).get("country")
            cb = b if by == "country" else (aps.get(b) or {}).get("country")
            if want not in (ca, cb):
                continue
        v = now_m["pairs"].get(k) if by == "route" else None
        top = Counter(v["airlines"]).most_common(1)[0][0] if v and v["airlines"] else None
        rows.append({"a": a, "b": b, "a_name": a if by == "country" else _name(aps.get(a), a), "b_name": b if by == "country" else _name(aps.get(b), b),
                     "per_day": round(per, 1), "before": round(old_k.get(k, 0), 1) if old else None,
                     "change_pct": _pct(per, old_k.get(k, 0)) if old else None, "top_airline": top})
    rows.sort(key=lambda r: -r["per_day"])
    return {"rows": rows[:limit], "days": len(span), "from": span[0], "to": span[-1], "compare": compare,
            "compare_days": len(old), "by": by}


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


def airport_choices(q, days: int = 7, limit: int = 800) -> list[dict]:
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
