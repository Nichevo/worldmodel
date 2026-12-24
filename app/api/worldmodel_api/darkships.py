"""Ships that may have gone dark: radar and optical satellite spots with no AIS, and ships that
fell silent at sea.

- Radar spots: Global Fishing Watch finds vessels in Sentinel-1 radar pictures (and, optionally,
  Sentinel-2 optical pictures) and says whether each matched a ship's AIS. It needs the free
  GFW_API_TOKEN (non-commercial use) that ship owners already use. Spots arrive some days late,
  cover mostly coastal waters, leave out the first kilometre from shore, and miss most boats under
  about 15 m. Each spot GFW could not match is checked again against every ship this app has
  saved (aisstream + Open Waters): a saved ship within MATCH_KM and MATCH_MIN of the spot counts
  as a match.
- Went dark at sea: from the app's own saved positions, ships that were moving, more than
  `km` from any port, and then heard nothing for `hours` or more. Whether other ships were still
  heard nearby at the time decides how much it means: if nobody was heard there, the ship most
  likely just sailed out of receiver range.

Every find is "possible", never a verdict: each carries a confidence (high, medium, low) and the
reasons in words. No ship is named as having gone dark on the strength of a radar spot alone.

Answers are kept in <home>/live/darkships; your marks (looks right / wrong) in
<user>/spotting/watch_marks.json (shared with the other satellite watches).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Callable

from worldmodel_contract import local
from worldmodel_contract.geo import km

UA = {"User-Agent": "worldmodel (personal research tool)"}
GFW_REPORT = "https://gateway.api.globalfishingwatch.org/v3/4wings/report"
SAR = "public-global-sar-presence:latest"
OPTICAL = "public-global-sentinel2-presence:latest"
GFW_LAG_DAYS = 3          # GFW's spots reach the API a few days after the picture
MAX_DEG2 = 400            # a window at most this big (about 20 x 20 degrees) is asked for
KEEP_SECONDS = 6 * 3600   # answers for a window are kept this long
MATCH_KM = 5.0            # a saved ship this close ...
MATCH_MIN = 30            # ... and this many minutes from the spot counts as its AIS
NEAR_KM = 100             # other ships heard within this distance show receivers were working
ATTRIBUTION = "Vessel detections: Global Fishing Watch (Sentinel-1 / Sentinel-2, Copernicus); non-commercial use"

Post = Callable[[str, dict, dict], object]


def _dir() -> Path:
    d = local.home() / "live" / "darkships"
    d.mkdir(parents=True, exist_ok=True)
    return d


def token() -> str:
    return (os.environ.get("GFW_API_TOKEN") or "").strip()


def _ts(v) -> float | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).replace(tzinfo=UTC).timestamp() if "T" in str(v) \
            else datetime.fromisoformat(str(v)[:10]).replace(tzinfo=UTC).timestamp()
    except ValueError:
        return None


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v)) else None


# ----------------------------------------------------------------------------- reading GFW's answer
def parse_report(body: object, dataset: str) -> list[dict]:
    """GFW's report rows as spots: one per detection when grouped by detection (lat/lon, time,
    length, matched ship), else one per grid cell with a count."""
    rows: list[dict] = []
    for entry in (body or {}).get("entries") or [] if isinstance(body, dict) else []:
        for _name, items in (entry or {}).items():
            rows.extend(items or [])
    kind = "optical" if "sentinel2" in dataset else "radar"
    out = []
    for r in rows:
        lat = _num(r.get("detectLat")) if r.get("detectLat") is not None else _num(r.get("lat"))
        lon = _num(r.get("detectLon")) if r.get("detectLon") is not None else _num(r.get("lon"))
        if lat is None or lon is None:
            continue
        if r.get("likelyInfrastructure") or r.get("potentialIce"):
            continue
        mmsi = str(r.get("mmsi") or "").strip()
        vessel = str(r.get("vesselId") or r.get("vessel_id") or "").strip()
        when = r.get("detectTimestamp") or r.get("timestamp") or r.get("date")
        spot = {
            "id": str(r.get("detectId") or f"{kind}:{lat:.4f}:{lon:.4f}:{when}"),
            "kind": kind, "lat": round(lat, 5), "lon": round(lon, 5),
            "when": str(when or "")[:19], "ts": _ts(when),
            "length_m": _num(r.get("lengthMInferred")) or _num(r.get("length_m")),
            "speed_kn": _num(r.get("speedKnInferred")), "heading": _num(r.get("headingDegInferred")),
            "score": _num(r.get("presenceScore")), "cloud": _num(r.get("cloudScore")),
            "scene": r.get("sceneId") or None,
            "count": int(_num(r.get("detections")) or 1),
            "gfw_matched": bool(mmsi or vessel) if ("mmsi" in r or "vesselId" in r) else r.get("matched"),
            "mmsi": mmsi or None, "name": (r.get("shipName") or "").strip() or None, "flag": r.get("flag") or None,
            "vessel_type": r.get("vesselType") or r.get("vessel_type") or None,
            "match_confidence": _num(r.get("matchingConfidence")),
        }
        out.append(spot)
    return out


def _geojson_box(west: float, south: float, east: float, north: float) -> dict:
    return {"type": "Polygon", "coordinates": [[[west, south], [east, south], [east, north], [west, north], [west, south]]]}


def _post(url: str, params: dict, body: dict):
    import httpx

    with httpx.Client(timeout=110, headers={**UA, "Authorization": f"Bearer {token()}"}) as client:
        return client.post(url, params=params, json=body)


def report(dataset: str, west: float, south: float, east: float, north: float, start: str, end: str,
           post: Post | None = None, matched: bool | None = None) -> list[dict]:
    """GFW's spots in a box between two dates (YYYY-MM-DD), one row per detection; if GFW won't
    group that dataset by detection, grid cells (0.01 degree) with counts instead, asked for twice
    (matched and not) so each cell still says which it is."""
    post = post or _post
    base = {"spatial-resolution": "HIGH", "temporal-resolution": "ENTIRE", "datasets[0]": dataset,
            "date-range": f"{start},{end}", "format": "JSON"}
    body = {"geojson": _geojson_box(west, south, east, north)}
    r = post(GFW_REPORT, {**base, "group-by": "DETECT_ID"}, body)
    status = getattr(r, "status_code", 0)
    if status in (401, 403):
        raise PermissionError("Global Fishing Watch refused the token (check GFW_API_TOKEN under Data status > Keys).")
    if status == 429:
        raise RuntimeError("Global Fishing Watch is busy with another report for this key; try again in a minute.")
    if status in (200, 201):
        return parse_report(r.json(), dataset)
    if status not in (400, 422):
        raise RuntimeError(f"Global Fishing Watch answered {status}")
    out = []
    for m in (False, True):  # cells instead
        rr = post(GFW_REPORT, {**base, "filters[0]": f"matched='{str(m).lower()}'"}, body)
        if getattr(rr, "status_code", 0) not in (200, 201):
            raise RuntimeError(f"Global Fishing Watch answered {getattr(rr, 'status_code', '?')}")
        for s in parse_report(rr.json(), dataset):
            s["gfw_matched"], s["cell"] = m, True
            out.append(s)
    return out


# ----------------------------------------------------------------------------- our own check
def saved_positions(store, west: float, south: float, east: float, north: float, start: float, end: float) -> list[tuple]:
    """(ts, mmsi, lon, lat, name) of every saved ship position in the box (a little wider) between two times."""
    pad = 1.0
    try:
        return store._query(start, end, "SELECT ts, mmsi, lon, lat, name FROM p WHERE ts BETWEEN ? AND ? "
                            "AND lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?",
                            [start, end, west - pad, east + pad, south - pad, north + pad])
    except Exception:  # noqa: BLE001 - nothing saved, or a file being written: no second check
        return []


def judge(spot: dict, positions: list[tuple], have_store: bool) -> dict:
    """Our own check of one spot against saved ships, and how sure to be that it had no AIS.
    Adds matched (bool), our_match (a saved ship close by), others_near, confidence, reasons."""
    reasons: list[str] = []
    t = spot.get("ts")
    near_ship, others = None, set()
    if t is not None and positions:
        best = MATCH_KM
        for ts, mmsi, lon, lat, name in positions:
            if abs(ts - t) > 3600:
                continue
            d = km(spot["lat"], spot["lon"], lat, lon)
            if d <= NEAR_KM:
                others.add(mmsi)
            if abs(ts - t) <= MATCH_MIN * 60 and d <= best:
                best, near_ship = d, {"mmsi": mmsi, "name": name or None, "km": round(d, 1), "minutes": round(abs(ts - t) / 60)}
    out = dict(spot)
    out["others_near"] = len(others)
    if spot.get("gfw_matched"):
        out.update(matched=True, our_match=None, confidence=None,
                   reasons=["Global Fishing Watch matched it to a ship's AIS" + (f" ({spot['name']})" if spot.get("name") else "")])
        return out
    if near_ship:
        out.update(matched=True, our_match=near_ship, confidence=None,
                   reasons=[f"Global Fishing Watch found no AIS, but a ship this app saved ({near_ship['name'] or near_ship['mmsi']}) was "
                            f"{near_ship['km']} km away {near_ship['minutes']} minutes from the picture, so probably that ship"])
        return out
    score = 1
    reasons.append("Global Fishing Watch found no AIS signal matching this spot")
    if spot.get("cell"):
        reasons.append(f"{spot.get('count', 1)} spot(s) in this 1 km square (exact places not given)")
    L = spot.get("length_m")
    if L is not None:
        if L >= 40:
            score += 1
            reasons.append(f"about {round(L)} m long, big enough that AIS is required for most ships this size")
        elif L < 25:
            score -= 1
            reasons.append(f"about {round(L)} m long; small boats often don't need AIS, and small spots are more often noise")
    sc = spot.get("score")
    if sc is not None and sc < 0.6:
        score -= 1
        reasons.append(f"the picture model was only {round(sc * 100)}% sure it is a vessel")
    if not have_store:
        reasons.append("this app has no saved ships for then, so it could not double-check")
    elif others:
        score += 1 if len(others) >= 3 else 0
        reasons.append(f"this app heard {len(others)} other ship(s) within {NEAR_KM} km in the same hour, so AIS was being received nearby")
    else:
        reasons.append(f"this app heard no ships within {NEAR_KM} km then, so it cannot tell whether AIS was being received there")
    out.update(matched=False, our_match=None, confidence="high" if score >= 3 else "medium" if score >= 1 else "low", reasons=reasons)
    return out


# ----------------------------------------------------------------------------- the radar spots layer
class RadarSpots:
    """Radar (and optical) spots for a map window, asked of GFW at most once per window every
    KEEP_SECONDS, one report at a time (GFW allows one at once per key)."""

    def __init__(self, post: Post | None = None, store_fn=None) -> None:
        self.post = post
        self.store_fn = store_fn
        self.lock = threading.Lock()
        self.busy = False
        self.mem: dict[str, tuple[float, dict]] = {}

    def _store(self):
        if self.store_fn is not None:
            return self.store_fn()
        from worldmodel_api import live

        return live._store()

    def get(self, west: float, south: float, east: float, north: float, days: int = 14, optical: bool = False,
            on: bool = True, now: float | None = None) -> dict:
        empty = {"type": "FeatureCollection", "features": [], "attribution": ATTRIBUTION}
        if not on:
            return {**empty, "note": "Radar ship spots are switched off (Settings > Satellite)."}
        if not token():
            return {**empty, "error": "Radar ship spots need a free Global Fishing Watch key: add GFW_API_TOKEN under Data status > Keys you can add."}
        west, east = max(-180.0, west), min(180.0, east)
        south, north = max(-85.0, south), min(85.0, north)
        if (east - west) * (north - south) > MAX_DEG2:
            return {**empty, "note": "Zoom in to about a region (20 x 20 degrees or less) to see radar ship spots."}
        step = 0.5
        bx = [math.floor(west / step) * step, math.floor(south / step) * step, math.ceil(east / step) * step, math.ceil(north / step) * step]
        now = now or time.time()
        end_day = datetime.fromtimestamp(now, UTC).date() - timedelta(days=GFW_LAG_DAYS)
        start_day = end_day - timedelta(days=max(1, min(60, days)))
        key = hashlib.sha1(json.dumps([bx, str(start_day), str(end_day), optical]).encode()).hexdigest()[:16]
        hit = self.mem.get(key)
        if hit and now - hit[0] < KEEP_SECONDS:
            return hit[1]
        f = _dir() / f"spots-{key}.json"
        if f.exists() and now - f.stat().st_mtime < KEEP_SECONDS:
            try:
                got = json.loads(f.read_text(encoding="utf-8"))
                self.mem[key] = (now, got)
                return got
            except (OSError, ValueError):
                pass
        with self.lock:
            if self.busy:
                return {**empty, "note": "Asking Global Fishing Watch for another area; this one follows in a minute."}
            self.busy = True
        try:
            spots = report(SAR, *bx, str(start_day), str(end_day), post=self.post)
            if optical:
                spots += report(OPTICAL, *bx, str(start_day), str(end_day), post=self.post)
        except PermissionError as exc:
            return {**empty, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - network or GFW trouble: say so, keep the map working
            return {**empty, "error": f"Global Fishing Watch could not be read ({exc})."}
        finally:
            with self.lock:
                self.busy = False
        store = self._store()
        t0 = start_day.isoformat()
        start_ts = datetime.fromisoformat(t0).replace(tzinfo=UTC).timestamp()
        positions = saved_positions(store, *bx, start_ts - 3600, now)
        have = bool(positions)
        feats = []
        for s in spots:
            j = judge(s, positions, have)
            props = {k: v for k, v in j.items() if k not in ("lat", "lon")}
            props["reasons"] = " · ".join(j["reasons"])
            props["colour"] = "#868e96" if j["matched"] else {"high": "#e8590c", "medium": "#f08c00", "low": "#fcc419"}[j["confidence"]]
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [j["lon"], j["lat"]]}, "properties": props})
        unmatched = sum(1 for x in feats if not x["properties"]["matched"])
        out = {**empty, "features": feats, "from": str(start_day), "to": str(end_day), "count": len(feats), "unmatched": unmatched,
               "note": f"{len(feats):,} spots from {start_day:%d %b} to {end_day:%d %b %Y}; {unmatched:,} with no AIS found (possible dark ships)."
                       + ("" if have else " This app has no saved ships here for those days, so only Global Fishing Watch's own matching was used.")}
        self.mem[key] = (now, out)
        try:
            f.write_text(json.dumps(out), encoding="utf-8")
        except OSError:
            pass
        return out


SPOTS = RadarSpots()


# ----------------------------------------------------------------------------- went dark at sea
def gaps(store, west: float, south: float, east: float, north: float, start: float, end: float, hours: float) -> list[dict]:
    """Silences of `hours` or more in ships' saved positions that began inside the box while the
    ship was moving (1 knot or more): where and when it was last heard, and where and when it was
    next heard (None while still silent)."""
    sql = """
        , q AS (
          SELECT mmsi, ts, lat, lon, sog, nullif(name, '') AS name, kind,
                 lead(ts) OVER w AS nts, lead(lat) OVER w AS nlat, lead(lon) OVER w AS nlon
          FROM p WHERE ts BETWEEN ? AND ? WINDOW w AS (PARTITION BY mmsi ORDER BY ts))
        SELECT mmsi, ts, lat, lon, sog, name, kind, nts, nlat, nlon FROM q
        WHERE lon BETWEEN ? AND ? AND lat BETWEEN ? AND ? AND coalesce(sog, 0) >= 1
          AND (coalesce(nts, ?) - ts) >= ?
        ORDER BY ts DESC LIMIT 2000"""
    try:
        rows = store._query(start, end, sql, [start, end, west, east, south, north, end, hours * 3600])
    except Exception:  # noqa: BLE001 - nothing saved yet
        return []
    return [{"mmsi": r[0], "ts": r[1], "lat": r[2], "lon": r[3], "speed_kn": r[4], "name": r[5], "kind": r[6],
             "next_ts": r[7], "next_lat": r[8], "next_lon": r[9]} for r in rows]


def heard_grid(store, west: float, south: float, east: float, north: float, start: float, end: float) -> dict:
    """Different ships heard per half-degree square and hour: {(row, col, hour): ships}."""
    try:
        rows = store._query(start, end, "SELECT floor(lat * 2)::INT, floor(lon * 2)::INT, (ts // 3600)::BIGINT, count(DISTINCT mmsi) "
                            "FROM p WHERE ts BETWEEN ? AND ? AND lon BETWEEN ? AND ? AND lat BETWEEN ? AND ? GROUP BY 1, 2, 3",
                            [start, end, west - 1, east + 1, south - 1, north + 1])
    except Exception:  # noqa: BLE001
        return {}
    return {(r[0], r[1], r[2]): r[3] for r in rows}


def heard_near(grid: dict, lon: float, lat: float, t0: float, t1: float) -> int:
    """Most ships heard in one hour, between two times, in the half-degree squares round a point
    (the silent ship itself is not among them: it was not heard)."""
    r0, c0 = math.floor(lat * 2), math.floor(lon * 2)
    best = 0
    for h in range(int(t0 // 3600), int(t1 // 3600) + 1):
        n = sum(grid.get((r0 + dr, c0 + dc, h), 0) for dr in (-1, 0, 1) for dc in (-1, 0, 1))
        best = max(best, n)
    return max(0, best)


# Strict rules for the Satellite page's list (the map layer shows every silence): kinds of ship that go
# quiet all the time for dull reasons are left out, a ship that is heard again close to where it stopped
# just sat still, and a ship near a port is at most medium (coastal reception comes and goes).
QUIET_KINDS = {"passenger", "tug", "leisure", "fast", "official"}
STILL_KM = 5.0
COAST_PORT_KM = 50.0
OPEN_HOURS = 24  # a ship not heard again yet counts only after this long


def went_dark(store, west: float, south: float, east: float, north: float, days: int = 7, hours: float = 12, port_km: float = 20,
              port_near=None, now: float | None = None, strict: bool = False) -> dict:
    """Ships that went silent at sea. With `strict` (the Satellite page): one silence per ship (its
    longest), none from ferries, tugs, pleasure boats, fast craft or official ships, none heard again
    within STILL_KM of where they stopped, none still silent for under OPEN_HOURS, and at most medium
    within COAST_PORT_KM of a port."""
    from worldmodel_api.live_ships import ship_group

    now = now or time.time()
    start = now - max(1, min(30, days)) * 86400
    found = gaps(store, west, south, east, north, start, now, hours)
    grid = heard_grid(store, west, south, east, north, start, now) if found else {}
    feats = []
    seen = set()
    for g in found:
        key = (g["mmsi"], int(g["ts"]))
        if key in seen:
            continue
        seen.add(key)
        if port_near is not None:
            try:
                if port_near(g["lon"], g["lat"], port_km):
                    continue
            except Exception:  # noqa: BLE001 - no port list: keep it
                pass
        if strict:
            g["kind"] = g.get("kind") or getattr(store, "kinds", {}).get(g["mmsi"])
            if ship_group(g.get("kind")) in QUIET_KINDS:
                continue
            if g["next_ts"] and km(g["lat"], g["lon"], g["next_lat"], g["next_lon"]) < STILL_KM:
                continue
            if not g["next_ts"] and now - g["ts"] < OPEN_HOURS * 3600:
                continue  # not heard for under a day: most likely just sailed out of range
        silent_h = ((g["next_ts"] or now) - g["ts"]) / 3600
        others = heard_near(grid, g["lon"], g["lat"], g["ts"] + 3600, min(now, g["ts"] + min(silent_h, 6) * 3600))
        reasons = [f"moving at {g['speed_kn']:.0f} knots more than {port_km:g} km from any port, then nothing for {silent_h:.0f} hours"]
        score = 0
        if others >= 3:
            score += 2
            reasons.append(f"this app kept hearing {others} other ships nearby, so AIS was being received there")
        elif others >= 1:
            score += 1
            reasons.append(f"only {others} other ship(s) heard nearby, so reception there was patchy")
        else:
            reasons.append("no other ships heard nearby either: most likely it sailed out of receiver range")
        if silent_h >= 24:
            score += 1
        jump = None
        if g["next_ts"]:
            jump = km(g["lat"], g["lon"], g["next_lat"], g["next_lon"])
            need = jump / max(1.0, (g["next_ts"] - g["ts"]) / 3600) / 1.852
            reasons.append(f"heard again {jump:.0f} km away (average {need:.0f} knots while silent)")
        else:
            reasons.append("not heard again yet")
        conf = "high" if score >= 3 else "medium" if score >= 2 else "low"
        if strict and conf == "high":
            coastal = False
            if port_near is not None:
                try:
                    coastal = bool(port_near(g["lon"], g["lat"], COAST_PORT_KM))
                except Exception:  # noqa: BLE001
                    coastal = False
            if coastal or ship_group(g.get("kind")) == "unknown":
                conf = "medium"
                reasons.append(f"within {COAST_PORT_KM:g} km of a port, where reception comes and goes" if coastal
                               else "its kind of ship is not known (often a small boat)")
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(g["lon"], 4), round(g["lat"], 4)]},
                      "properties": {"id": f"gap:{g['mmsi']}:{int(g['ts'])}", "mmsi": g["mmsi"], "name": g["name"], "kind": g["kind"],
                                     "last_heard": datetime.fromtimestamp(g["ts"], UTC).strftime("%Y-%m-%dT%H:%M"),
                                     "heard_again": datetime.fromtimestamp(g["next_ts"], UTC).strftime("%Y-%m-%dT%H:%M") if g["next_ts"] else None,
                                     "again_lon": g["next_lon"], "again_lat": g["next_lat"], "jump_km": round(jump) if jump is not None else None,
                                     "silent_hours": round(silent_h, 1), "others_near": others, "confidence": conf,
                                     "reasons": " · ".join(reasons),
                                     "colour": {"high": "#c92a2a", "medium": "#e8590c", "low": "#adb5bd"}[conf]}})
    if strict:  # one silence per ship: its longest
        best: dict = {}
        for f in feats:
            p = f["properties"]
            if p["mmsi"] not in best or p["silent_hours"] > best[p["mmsi"]]["properties"]["silent_hours"]:
                best[p["mmsi"]] = f
        feats = list(best.values())
    return {"type": "FeatureCollection", "features": feats, "count": len(feats),
            "note": f"{len(feats):,} silences of {hours:g} hours or more at sea in the last {days} days, from the ships this app saved."
                    " Grey ones most likely just left receiver range."}


# ----------------------------------------------------------------------------- marks (looks right / wrong)
def _marks_file() -> Path:
    d = local.user_dir() / "spotting"
    d.mkdir(parents=True, exist_ok=True)
    return d / "watch_marks.json"


def marks() -> dict:
    try:
        return json.loads(_marks_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def set_mark(kind: str, item: str, mark: str | None, about: dict | None = None) -> dict:
    """Keep (or clear, mark None) your mark on one find: kind is the watch (radar, dark, slick, event)."""
    if mark not in (None, "yes", "no"):
        raise ValueError("mark must be yes, no or empty")
    all_ = marks()
    k = f"{kind}|{item}"
    if mark is None:
        all_.pop(k, None)
    else:
        all_[k] = {"kind": kind, "mark": mark, "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M"), **(about or {})}
    local.save_json(_marks_file(), all_, indent=1)
    return all_.get(k) or {}


def hit_rates() -> list[dict]:
    """How often your marks agreed with each watch: per watch and confidence."""
    out: dict[tuple, dict] = {}
    for m in marks().values():
        key = (m.get("kind"), m.get("confidence") or "")
        row = out.setdefault(key, {"kind": key[0], "confidence": key[1] or None, "yes": 0, "no": 0})
        row["yes" if m.get("mark") == "yes" else "no"] += 1
    for r in out.values():
        n = r["yes"] + r["no"]
        r["right_pct"] = round(r["yes"] / n * 100) if n else None
    return sorted(out.values(), key=lambda r: (r["kind"] or "", r["confidence"] or ""))
