"""Where a clicked ship or plane has come from and is going.

- Ships: the path saved while collecting (shipstore.py), and the destination its crew typed into
  its AIS set, matched to a port in the World Port Index by UN/LOCODE ("NZ AKL", "NZAKL") or name.
- Planes: the path of its flight so far from OpenSky's tracks endpoint (one request per click),
  and the route its callsign flies from adsbdb's route database (airline flights only).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Callable

import httpx

log = logging.getLogger(__name__)

Q = Callable[[str, list], list[dict]]
OPENSKY_TRACK = "https://opensky-network.org/api/tracks/all"
ROUTES_URL = "https://api.adsbdb.com/v0/callsign/{}"  # adsb.lol's routeset now answers only its own map page
ADSB_HEX = "https://api.adsb.lol/v2/hex/{}"
ROUTE_KEEP = 3 * 86400  # a callsign flies the same route for days: looked up again after this
ROUTE_HISTORY = 60 * 86400  # ... but kept this long on disk, for the routes of past flights
ROUTE_MISS = 6 * 3600  # a callsign adsbdb had no route for is asked again after this
TRACK_KEEP = 30 * 60      # a plane's path is asked of OpenSky at most once in this time
AIRCRAFT_KEEP = 90 * 86400  # registration and type change rarely
_lock = threading.Lock()
_index: dict[str, tuple[float, dict]] = {}
_routes: dict[str, tuple[float, dict | None]] = {}
_tracks: dict[str, tuple[float, dict]] = {}
_aircraft_kept: dict[str, tuple[float, dict | None]] = {}
_photos_kept: dict[str, tuple[float, dict]] = {}


def _layer(q: Q, layer_id: str) -> list[dict]:
    try:
        got = q("SELECT geojson FROM layers WHERE layer_id = ?", [layer_id])
    except Exception:  # noqa: BLE001 - no layers table yet
        return []
    if not got:
        return []
    data = got[0]["geojson"]
    return (json.loads(data) if isinstance(data, str) else data).get("features") or []


def _cached(name: str, build: Callable[[], dict]) -> dict:
    with _lock:
        hit = _index.get(name)
        if hit and time.time() - hit[0] < 3600:
            return hit[1]
    value = build()
    with _lock:
        _index[name] = (time.time(), value)
    return value


def _key(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())


# ----------------------------------------------------------------------------- ships
def ports(q: Q) -> dict:
    def build() -> dict:
        by_code, by_name = {}, {}
        for f in _layer(q, "ports_all"):
            p, (lon, lat) = f.get("properties") or {}, f["geometry"]["coordinates"]
            port = {"name": p.get("name"), "country": p.get("country"), "locode": p.get("locode"), "lon": lon, "lat": lat,
                    **{k: p[k] for k in ("max_len", "max_beam", "max_draft", "depth", "pier_depth", "containers") if p.get(k)}}
            if p.get("locode"):
                by_code[_key(p["locode"])] = port
            if p.get("name"):
                by_name.setdefault(_key(p["name"]), port)
        return {"code": by_code, "name": by_name}
    return _cached("ports", build)


def chokepoints(q: Q) -> list[dict]:
    """Shipping chokepoints (IMF PortWatch) with where they are and ships through them a day over the
    last 30 days, for the Ships layer's check of how well this app hears ships there."""
    def build() -> dict:
        from worldmodel_api import transport

        try:
            recent = {c["id"]: c for c in transport.chokepoints(q)}
        except Exception:  # noqa: BLE001 - no traffic table yet: the layer's yearly figure
            recent = {}
        out = []
        for f in _layer(q, "chokepoints"):
            p, (lon, lat) = f.get("properties") or {}, f["geometry"]["coordinates"]
            r = recent.get(p.get("id")) or {}
            daily = r.get("now") or p.get("daily")
            if daily:
                out.append({"id": p.get("id"), "name": p.get("name"), "lon": lon, "lat": lat, "daily": daily, "as_of": r.get("as_of")})
        return {"list": out}
    return _cached("chokepoints", build)["list"]


def match_port(dest: str | None, index: dict) -> dict | None:
    """The port a ship's typed destination names, if one can be told: the part after the last
    '>' (some crews type FROM>TO), as a UN/LOCODE or a port name."""
    if not dest:
        return None
    text = str(dest).upper().split(">")[-1].strip()
    if not text:
        return None
    k = _key(text)
    if len(k) == 5 and k in index["code"]:
        return index["code"][k]
    for word in re.split(r"[\s,./\-]+", text):
        w = _key(word)
        if len(w) >= 4 and w in index["name"]:
            return index["name"][w]
    if k in index["name"]:
        return index["name"][k]
    return None


def same_port(a: dict | None, b: dict | None) -> bool:
    if not a or not b:
        return False
    la, lb = _key(a.get("locode") or ""), _key(b.get("locode") or "")
    if la and lb:
        return la == lb
    return bool(a.get("name")) and _key(a.get("name")) == _key(b.get("name"))


LEFT_AFTER = 3 * 3600  # stopped at a port this long ago and moving again: it has left


def going_to(d: dict, index: dict, booking: dict | None = None, now: float | None = None) -> dict:
    """Where a ship is going. The destination its crew typed (the part after the last '>'), unless
    that is the port it has just left (crews often leave the last leg typed in for days after
    leaving), then the next port it is booked into in a port's own list. Returns the port, where it
    came from ('typed' or 'booking') and the typed port when it was set aside as already left."""
    now = now or time.time()
    typed = match_port(d.get("destination"), index) if d.get("destination") and index else None
    out = {"port": typed, "by": "typed" if typed else None, "stale": None}
    left = d.get("last_port")
    moving = isinstance(d.get("speed_kn"), (int, float)) and d["speed_kn"] >= 3
    if typed and left and same_port(typed, left) and (moving or now - (d.get("last_port_at") or now) > LEFT_AFTER):
        out = {"port": None, "by": None, "stale": {k: typed.get(k) for k in ("name", "country", "locode")}}
    if out["port"] is None and booking and booking.get("locode"):
        bp = (index.get("code") or {}).get(_key(booking["locode"])) if index else None
        bp = bp or {"name": booking.get("port"), "locode": booking.get("locode")}
        if not same_port(bp, left) or not out["stale"]:
            out.update(port=bp, by="booking")
    return out


def ship_journey(q: Q, ships, mmsi: int, hours: float = 72, past: bool = False) -> dict:
    track = ships.track(mmsi, hours, past=past)
    detail = ships.detail(mmsi) or {}
    book = None
    try:
        if detail.get("imo") or detail.get("name"):
            book = ships.schedules.booking_for(detail.get("imo"), detail.get("name"), time.time(), mmsi)
    except Exception:  # noqa: BLE001 - no schedules kept: the typed destination only
        book = None
    goes = going_to(detail, ports(q), book)
    port = goes["port"]
    sea = None  # the way by sea to the port, through the lanes and straits (seapath.py)
    if port and port.get("lon") is not None and detail.get("lat") is not None:
        from worldmodel_api.seapath import sea_path
        sea = sea_path(detail["lon"], detail["lat"], port["lon"], port["lat"])
    guess = _guessed_gaps(ships, mmsi, track)
    return {"track": track, "sea_path": sea, "guess": guess, "destination": detail.get("destination"), "eta": detail.get("eta"), "port": port,
            "port_by": goes["by"], "left_typed": goes["stale"], "booked": {"port": book.get("port"), "arrival": book.get("arrival")} if book and goes["by"] == "booking" else None,
            "came_from": detail.get("last_port"), "came_from_at": detail.get("last_port_at"),
            "from_time": track.get("from"), "now": [detail.get("lon"), detail.get("lat")] if detail.get("lat") is not None else None,
            "track_source": track.get("source"), "track_credit": track.get("credit"), "track_error": track.get("error"),
            "note": None if track.get("points") else "No saved path yet: paths are saved while ships are collected (Settings > Transport)."}


def _guessed_gaps(ships, mmsi: int, track: dict) -> list[dict]:
    """The likely way across gaps in a ship's track (shipservices.gap_paths), through calls it
    probably made where we didn't hear it. Estimates; empty when there is nothing to fill."""
    try:
        from worldmodel_api import shipservices
        from worldmodel_api.seapath import sea_path

        if not track.get("points") or not ships.settings().get("ship_services", True):
            return []
        start = track.get("from") or 0
        pts = ships.store.track(mmsi, start, (track.get("to") or time.time()) + 1)  # Open Waters' points are saved there too
        if len(pts) < 2:
            return []
        book = ships.services
        return shipservices.gap_paths(pts, book.missed_calls(mmsi, since=start - 86400), book.ports, sea_path)[-20:]
    except Exception as exc:  # noqa: BLE001 - the track without guesses
        log.info("ship gaps %s: %s", mmsi, exc)
        return []


# ----------------------------------------------------------------------------- planes
def airports(q: Q) -> dict:
    def build() -> dict:
        out = {}
        for f in _layer(q, "airports"):
            p, (lon, lat) = f.get("properties") or {}, f["geometry"]["coordinates"]
            a = {"name": p.get("name"), "iata": p.get("iata"), "icao": p.get("icao"), "city": p.get("city"), "lon": lon, "lat": lat}
            for c in (p.get("iata"), p.get("icao")):
                if c:
                    out[_key(c)] = a
        return out
    return _cached("airports", build)


def _parse_route(body) -> dict | None:
    """adsbdb's answer for a callsign: {"response": {"flightroute": {origin, midpoint?, destination}}}."""
    resp = body.get("response") if isinstance(body, dict) else None
    fr = resp.get("flightroute") if isinstance(resp, dict) else None
    if not isinstance(fr, dict):
        return None
    stops = [a for a in (fr.get("origin"), fr.get("midpoint"), fr.get("destination")) if isinstance(a, dict)]
    if len(stops) < 2:
        return None
    return {"codes": "-".join(a.get("icao_code") or a.get("iata_code") or "?" for a in stops), "plausible": True,
            "airports": [{"name": a.get("name"), "iata": a.get("iata_code"), "icao": a.get("icao_code"), "city": a.get("municipality"),
                          "country": a.get("country_iso_name"), "lon": a.get("longitude"), "lat": a.get("latitude")} for a in stops]}


ROUTE_ERRORS: list[str] = []  # the last few failed route requests, for the planes status
ROUTE_GAP = 0.3  # seconds between adsbdb requests: one callsign per request, asked politely


class RouteError(Exception):
    """adsbdb did not give a usable answer (busy, down, or something other than JSON)."""


def _ask_route(client: httpx.Client, cs: str) -> dict | None:
    r = client.get(ROUTES_URL.format(cs))
    if r.status_code == 404:
        return None  # adsbdb answers 404 {"response": "unknown callsign"}: no route known
    if r.status_code == 429:
        raise RouteError("adsbdb says too many requests (HTTP 429)")
    if r.status_code != 200:
        raise RouteError(f"HTTP {r.status_code}, {len(r.content)} bytes")
    try:
        body = r.json()
    except ValueError:
        raise RouteError(f"HTTP {r.status_code} but not JSON ({len(r.content)} bytes: {r.text[:60]!r})") from None
    return _parse_route(body)


def routes(planes: list[tuple[str, float | None, float | None]]) -> dict[str, dict | None]:
    """Routes for many callsigns from adsbdb, one request each with a short gap. Callsigns it has
    no route for map to None; callsigns not reached (it stopped answering part way) are left out,
    so they are asked again later. Raises when not even the first could be asked."""
    out: dict[str, dict | None] = {}
    with httpx.Client(timeout=20, headers={"User-Agent": "worldmodel (personal research tool)", "Accept": "application/json"}) as client:
        for i, (cs, _lat, _lon) in enumerate(planes):
            k = _key(cs)
            if not k or k in out:
                continue
            if i:
                time.sleep(ROUTE_GAP)
            try:
                out[k] = _ask_route(client, k)
            except (httpx.HTTPError, RouteError):
                if not out:
                    raise
                break
    return out


def _route(callsign: str, lat: float | None, lon: float | None) -> tuple[dict | None, bool]:
    """The route a callsign flies (adsbdb), and whether the answer is worth keeping (not an error)."""
    cs = _key(callsign)
    if not cs:
        return None, False
    try:
        got = routes([(cs, lat, lon)]).get(cs)
    except (httpx.HTTPError, RouteError, ValueError, KeyError, TypeError) as exc:
        log.warning("adsbdb route for %s: %s", cs, exc)
        ROUTE_ERRORS.append(f"{time.strftime('%H:%M')} {exc.__class__.__name__}: {str(exc)[:160]}")
        del ROUTE_ERRORS[:-5]
        return None, False  # not kept: try again on the next click
    return got, True


def _nearest_airport(index: dict, lon: float, lat: float, within_km: float = 25) -> dict | None:
    import math

    best, best_d = None, within_km
    seen = set()
    for a in index.values():
        if id(a) in seen:
            continue
        seen.add(id(a))
        dlat, dlon = math.radians(a["lat"] - lat), math.radians(a["lon"] - lon)
        h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat)) * math.cos(math.radians(a["lat"])) * math.sin(dlon / 2) ** 2
        d = 6371 * 2 * math.asin(math.sqrt(h))
        if d < best_d:
            best, best_d = a, d
    return best


def plane_journey(q: Q, auth: Callable[[httpx.Client], dict], icao24: str, callsign: str | None,
                  lat: float | None, lon: float | None, store=None) -> dict:
    """A plane's path, route and details. Each part is kept once asked (path 30 minutes, route
    3 days, aircraft 90 days; on disk when a store is given, else in memory), so clicking the same
    plane again asks no one. With no path from OpenSky, the positions saved locally are drawn."""
    icao24 = icao24.lower()
    hit = _kept(store, _tracks, "track", icao24, TRACK_KEEP)
    if hit:
        out = {**hit[0], "kept_at": int(hit[1])}
    else:
        out = _track(q, auth, icao24)
        if out.get("track") or out.get("kept_ok"):
            _keep(store, _tracks, "track", icao24, out, 2 * 86400)
    out = {k: v for k, v in out.items() if k != "kept_ok"}
    if not out.get("track") and store is not None:
        saved = _saved_track(store, icao24)
        if saved:
            out["track"] = saved
            out["note"] = ((out.get("note") or "") + " The path drawn is from the positions saved here.").strip()
    if store is not None:  # the positions saved here carry the speed the plane reported: used when there are enough
        try:
            since = (out.get("track") or {}).get("from") or time.time() - 6 * 3600
            saved_p = [[t, None if a is None else round(a), None if v is None else round(v)]
                       for t, a, v in store.profile(icao24, since, time.time())]
            if len(saved_p) >= 5:
                out["profile"] = thin(saved_p)
                out["profile_from"] = "saved"
        except Exception as exc:  # noqa: BLE001 - the OpenSky track's profile then
            log.info("saved plane profile %s: %s", icao24, exc)
    if callsign:
        from worldmodel_api.airlines import airline

        out["airline"] = airline(callsign)
        cs = _key(callsign)
        hit = _kept(store, _routes, "route", cs, ROUTE_KEEP)
        if hit and hit[0] is None and time.time() - hit[1] > ROUTE_MISS:
            hit = None  # "no route" answers are asked again sooner
        if hit:
            out["route"] = hit[0]
        else:
            out["route"], ok = _route(callsign, lat, lon)
            if not ok and ROUTE_ERRORS:
                out["note"] = ((out.get("note") or "") + f" The route look-up at adsbdb failed ({ROUTE_ERRORS[-1].split(' ', 1)[1]}).").strip()
            if ok:
                _keep(store, _routes, "route", cs, out["route"], ROUTE_HISTORY if store is not None else ROUTE_KEEP)
    # adsb.lol is asked at each click (free, one request): what the plane reports changes by the second.
    # Its registration and type are also kept 90 days, for when no receiver hears it.
    ac = _adsb(icao24)
    hit = _kept(store, _aircraft_kept, "aircraft", icao24, AIRCRAFT_KEEP)
    if ac:
        fixed = aircraft_from(ac)
        if not hit or hit[0] != fixed:
            _keep(store, _aircraft_kept, "aircraft", icao24, fixed, AIRCRAFT_KEEP)
        old = (hit[0] if hit else None) or {}
        out["now"] = now_from(ac)
        out["aircraft"] = {**fixed, **{k: v for k, v in old.items() if fixed.get(k) is None},
                           "squawk": out["now"]["squawk"], "emergency": out["now"]["emergency"],
                           "target_altitude_m": out["now"]["target_altitude_m"]}
    else:
        out["aircraft"] = hit[0] if hit else None
        out["now"] = None
    return out


def _kept(store, memory: dict, kind: str, key: str, max_age: float):
    """(value, when) kept for a look-up, from the store's file if there is one, else memory."""
    if store is not None:
        return store.lookup(kind, key, max_age)
    with _lock:
        hit = memory.get(key)
    return (hit[1], hit[0]) if hit and time.time() - hit[0] < max_age else None


def _keep(store, memory: dict, kind: str, key: str, value, drop_after: float) -> None:
    if store is not None:
        store.keep(kind, key, value, drop_after)
        return
    with _lock:
        memory[key] = (time.time(), value)
        for k in [k for k, v in memory.items() if time.time() - v[0] > drop_after]:
            memory.pop(k, None)


def _saved_track(store, icao24: str, hours: float = 18) -> dict | None:
    """This flight's path from the positions saved here: the last run with no gap over an hour."""
    try:
        pts = store.track(icao24, time.time() - hours * 3600, time.time())
    except Exception as exc:  # noqa: BLE001 - no saved path then
        log.info("saved plane track %s: %s", icao24, exc)
        return None
    run: list = []
    for p in pts:
        if run and p[0] - run[-1][0] > 3600:
            run = []
        run.append(p)
    if len(run) < 2:
        return None
    lines, cur = [], []
    for _, x, y in run:
        if cur and abs(x - cur[-1][0]) > 180:
            lines.append(cur)
            cur = []
        cur.append([round(x, 4), round(y, 4)])
    lines.append(cur)
    lines = [ln for ln in lines if len(ln) >= 2]
    if not lines:
        return None
    geom = {"type": "LineString", "coordinates": lines[0]} if len(lines) == 1 else {"type": "MultiLineString", "coordinates": lines}
    return {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": geom, "properties": {"id": icao24}}],
            "from": run[0][0], "points": len(run)}


PROFILE_POINTS = 150


def thin(rows: list, n: int = PROFILE_POINTS) -> list:
    """At most n rows, evenly spread, the last kept."""
    if len(rows) <= n:
        return rows
    step = len(rows) / n
    out = [rows[int(i * step)] for i in range(n)]
    if out[-1] is not rows[-1]:
        out[-1] = rows[-1]
    return out


def profile_from_path(path: list) -> list[list]:
    """[time, height m, speed km/h] along an OpenSky track ([time, lat, lon, baro altitude, track, on ground]):
    the speed over the ground worked out between points at least a minute apart."""
    out: list[list] = []
    prev = None
    for p in path:
        if not p or p[1] is None or p[2] is None or p[0] is None:
            continue
        alt = round(p[3]) if len(p) > 3 and isinstance(p[3], (int, float)) else None
        spd = None
        if prev and p[0] - prev[0] >= 60:
            spd = round(_km(prev[1], prev[2], p[1], p[2]) / ((p[0] - prev[0]) / 3600))
            if spd > 1300:  # a jump in the track, not a speed
                spd = None
        if prev is None or p[0] - prev[0] >= 60:
            prev = p
        out.append([int(p[0]), alt, spd])
    return thin(out)


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    import math
    a = math.sin(math.radians(lat2 - lat1) / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(a)))


def _track(q: Q, auth: Callable[[httpx.Client], dict], icao24: str) -> dict:
    """The plane's path this flight from OpenSky; kept_ok marks an answer worth keeping (a path, or no flight)."""
    out: dict = {"track": None, "route": None, "from_airport": None, "note": None}
    try:
        with httpx.Client(timeout=20) as client:
            r = client.get(OPENSKY_TRACK, params={"icao24": icao24.lower(), "time": 0}, headers=auth(client))
            if r.status_code == 404:
                out["note"] = "OpenSky has no path for this flight yet."
                out["kept_ok"] = True
            elif r.status_code == 429:
                out["note"] = "OpenSky's daily limit is used up, so no path for now."
            else:
                r.raise_for_status()
                path = (r.json() or {}).get("path") or []
                lines, cur, heights, hcur = [], [], [], []
                for p in path:
                    if p[1] is None or p[2] is None:
                        continue
                    pt = [round(p[2], 4), round(p[1], 4)]
                    if cur and abs(pt[0] - cur[-1][0]) > 180:
                        lines.append(cur)
                        heights.append(hcur)
                        cur, hcur = [], []
                    cur.append(pt)
                    # [time, lat, lon, baro altitude (m), track, on ground]: the height at each point, for colouring the path
                    hcur.append(round(p[3]) if len(p) > 3 and isinstance(p[3], (int, float)) else None)
                if cur:
                    lines.append(cur)
                    heights.append(hcur)
                keep = [i for i, ln in enumerate(lines) if len(ln) >= 2]
                lines, heights = [lines[i] for i in keep], [heights[i] for i in keep]
                if lines:
                    geom = {"type": "LineString", "coordinates": lines[0]} if len(lines) == 1 else {"type": "MultiLineString", "coordinates": lines}
                    out["track"] = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": geom,
                                                                                "properties": {"id": icao24, "heights_m": heights}}],
                                    "from": path[0][0], "points": len(path)}
                    out["profile"] = profile_from_path(path)
                    start = lines[0][0]
                    out["from_airport"] = _nearest_airport(airports(q), start[0], start[1])
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        out["note"] = f"OpenSky did not answer for the path ({exc.__class__.__name__})."
    return out


def _adsb(icao24: str) -> dict | None:
    """What adsb.lol's receivers hear from the plane now (None when none hears it)."""
    try:
        with httpx.Client(timeout=15, headers={"User-Agent": "worldmodel (personal research tool)"}) as client:
            r = client.get(ADSB_HEX.format(icao24.lower()))
            r.raise_for_status()
            return (r.json().get("ac") or [None])[0]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        return None


def aircraft_from(ac: dict) -> dict:
    """The parts of an adsb.lol answer that stay with the airframe."""
    return {"registration": ac.get("r"), "type": ac.get("t"), "description": ac.get("desc"), "operator": ac.get("ownOp"),
            "year": ac.get("year"), "category": ac.get("category"), "military": bool((ac.get("dbFlags") or 0) & 1)}


SOURCE_NAME = {"adsb_icao": "ADS-B", "adsb_icao_nt": "ADS-B (not a transponder)", "adsr_icao": "ADS-R (passed on by a ground station)",
               "tisb_icao": "TIS-B (radar, passed on)", "tisb_other": "TIS-B (radar, passed on)", "tisb_trackfile": "TIS-B (radar track)",
               "mlat": "MLAT (worked out from several receivers)", "adsc": "ADS-C (by satellite, every few minutes)",
               "mode_s": "Mode S only", "adsb_other": "ADS-B (hidden address)", "other": "other"}


def now_from(ac: dict) -> dict:
    """What the plane reports now, in the app's units (metres, km/h) with the aviation ones beside them."""
    def num(k):
        v = ac.get(k)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    def m(ft):
        return round(ft * 0.3048) if ft is not None else None

    def kmh(kt):
        return round(kt * 1.852) if kt is not None else None

    baro, geo, target = num("alt_baro"), num("alt_geom"), num("nav_altitude_mcp") or num("nav_altitude_fms")
    rate = num("baro_rate") if num("baro_rate") is not None else num("geom_rate")
    true_hdg, mag_hdg = num("true_heading"), num("mag_heading")
    return {
        "source": SOURCE_NAME.get(str(ac.get("type") or ""), ac.get("type")),
        "on_ground": ac.get("alt_baro") == "ground",
        "altitude_ft": baro, "altitude_m": m(baro), "geo_altitude_ft": geo, "geo_altitude_m": m(geo),
        "climb_ft_min": rate, "climb_ms": round(rate * 0.00508, 1) if rate is not None else None,
        "ground_kt": num("gs"), "ground_kmh": kmh(num("gs")), "air_kt": num("tas"), "air_kmh": kmh(num("tas")),
        "indicated_kt": num("ias"), "mach": num("mach"), "track": num("track"),
        "heading": true_hdg if true_hdg is not None else mag_hdg, "heading_magnetic": true_hdg is None and mag_hdg is not None,
        "roll": num("roll"), "target_altitude_ft": target, "target_altitude_m": m(target), "target_heading": num("nav_heading"),
        "qnh": num("nav_qnh"), "autopilot": [x for x in (ac.get("nav_modes") or []) if isinstance(x, str)] or None,
        "wind_from": num("wd"), "wind_kt": num("ws"), "wind_kmh": kmh(num("ws")), "outside_c": num("oat"), "total_air_c": num("tat"),
        "squawk": ac.get("squawk"), "emergency": None if ac.get("emergency") in (None, "none") else ac["emergency"],
        "signal_db": num("rssi"), "messages": num("messages"), "seen_s": num("seen"), "position_seen_s": num("seen_pos"),
    }


# ----------------------------------------------------------------------------- photos
PLANESPOTTERS = "https://api.planespotters.net/pub/photos/{by}/{key}"
PHOTO_KEEP = 30 * 86400


def parse_planespotters(body: dict) -> list[dict]:
    """planespotters.net's photos of an airframe; their terms ask for the photographer's name and a link to the photo."""
    out = []
    for ph in (body or {}).get("photos") or []:
        big, small = ph.get("thumbnail_large") or {}, ph.get("thumbnail") or {}
        if not (big.get("src") or small.get("src")):
            continue
        out.append({"thumb": big.get("src") or small.get("src"), "page": ph.get("link"), "author": ph.get("photographer"),
                    "source": "planespotters.net", "licence": None})
    return out


def plane_photos(icao24: str, registration: str | None, store=None) -> dict:
    """Photos of a plane: planespotters.net by hex code (then registration), else Wikimedia Commons' category
    for the registration ("ZK-OKP (aircraft)"). Kept 30 days, empty answers too."""
    from worldmodel_api.shipowners import COMMONS_API, parse_commons

    key = icao24.lower()
    hit = _kept(store, _photos_kept, "photos", key, PHOTO_KEEP)
    if hit:
        return {**hit[0], "kept_at": int(hit[1])}
    photos, note = [], None
    reg = (registration or "").strip().upper()
    try:
        with httpx.Client(timeout=15, headers={"User-Agent": "worldmodel (personal research tool)"}) as client:
            for by, k in [("hex", key)] + ([("reg", reg)] if reg else []):
                r = client.get(PLANESPOTTERS.format(by=by, key=k))
                if r.status_code == 200:
                    photos = parse_planespotters(r.json())
                if photos:
                    break
            if not photos and reg:
                r = client.get(COMMONS_API, params={
                    "action": "query", "format": "json", "generator": "categorymembers", "gcmtitle": f"Category:{reg} (aircraft)",
                    "gcmtype": "file", "gcmlimit": "4", "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": "400",
                    "iiextmetadatafilter": "Artist|LicenseShortName|DateTimeOriginal"})
                if r.status_code == 200:
                    photos = [{**p, "source": "Wikimedia Commons"} for p in parse_commons(r.json())]
    except (httpx.HTTPError, ValueError) as exc:
        return {"photos": [], "note": f"Photo sites did not answer ({exc.__class__.__name__})."}
    if not photos:
        note = "No photo of this plane found on planespotters.net or Wikimedia Commons."
    out = {"photos": photos[:4], "note": note}
    _keep(store, _photos_kept, "photos", key, out, PHOTO_KEEP)
    return out
