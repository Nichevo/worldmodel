"""Height along a path (the ruler's Height card on every map).

The browser reads the ground height itself from the same height tiles the relief map uses (AWS
Terrain Tiles); this module adds what it cannot get on its own:

  features   named peaks, volcanoes, passes and saddles near the path (OpenStreetMap through
             Overpass, one question per path, kept on disk; Natural Earth's big peaks when that is
             switched off or Overpass cannot be reached), undersea mountains and trenches (GEBCO
             gazetteer, already held) and towns (the cities table), each with how far along the
             path it is and how far off it.
  lidar      heights from LINZ's 1 m laser surveys for short paths in New Zealand (newest survey
             with a ground model at each point), sharper than the tiles.
  paths      paths you saved (user folder, paths.json).

Settings: elevation_peaks_fetch (Overpass on/off), elevation_lidar (laser heights on/off).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import time
from pathlib import Path
from typing import Callable

from worldmodel_contract import local

log = logging.getLogger(__name__)

Q = Callable[[str, list], list[dict]]
UA = {"User-Agent": "worldmodel (personal research tool)"}
R_KM = 6371.0088

# The public Overpass servers, asked in turn (the main one turns some home addresses away; see the
# power plant connector's notes). A refusal (403/406/429...) leaves that server alone for an hour.
OVERPASS_URLS = ["https://overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
                 "https://overpass.kumi.systems/api/interpreter"]
REFUSED_CODES = (401, 403, 406, 429, 451)
REST_S = 3600
MAX_PATH_POINTS = 2000          # points sent by the browser
MAX_QUERY_POINTS = 120          # points in the Overpass "around" line
MAX_FEATURES = 400
LIDAR_MAX_KM = 60               # laser heights only for paths up to this long
LIDAR_MAX_POINTS = 1500

_overpass_lock = threading.Lock()
_rested: dict[str, float] = {}  # server -> time it may be asked again


def peaks_on() -> bool:
    return bool(local.load_settings().get("elevation_peaks_fetch", True))


def lidar_on() -> bool:
    s = local.load_settings()
    return bool(s.get("elevation_lidar", True)) and bool(s.get("lidar_on", True))


def folder() -> Path:
    return local.home() / "basemap" / "elevation"


# ============================================================================= geometry
def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * R_KM * math.asin(min(1.0, math.sqrt(h)))


def clean_path(path: list) -> list[tuple[float, float]]:
    """[[lon, lat], ...] checked and thinned to MAX_PATH_POINTS; longitudes may run past ±180 (a path over the date line)."""
    pts: list[tuple[float, float]] = []
    for p in path or []:
        try:
            lon, lat = float(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(lon) and math.isfinite(lat) and -90 <= lat <= 90 and -540 <= lon <= 540:
            pts.append((lon, lat))
    if len(pts) > MAX_PATH_POINTS:
        step = len(pts) / MAX_PATH_POINTS
        pts = [pts[int(i * step)] for i in range(MAX_PATH_POINTS - 1)] + [pts[-1]]
    return pts


def cumulative(pts: list[tuple[float, float]]) -> list[float]:
    out = [0.0]
    for i in range(1, len(pts)):
        out.append(out[-1] + _km(pts[i - 1], pts[i]))
    return out


def corridor_km(length_km: float) -> float:
    """How far either side of the path a peak still counts: 1 km for a walk of 20 km or less, 5 km for 100 km, 10 km from 200 km."""
    return round(max(1.0, min(10.0, length_km / 20)), 1)


def locate(pts: list[tuple[float, float]], cum: list[float], lon: float, lat: float) -> tuple[float, float]:
    """(km along the path, km off it) of a place: the nearest point of the nearest segment, on a flat
    map local to each segment (good to a few metres at these distances)."""
    best = (math.inf, 0.0)
    for i in range(1, len(pts)):
        (x1, y1), (x2, y2) = pts[i - 1], pts[i]
        k = math.cos(math.radians((y1 + y2) / 2)) * 111.32
        lo = lon + round((x1 - lon) / 360) * 360  # the same side of the date line as the segment
        ax, ay, bx, by, px, py = x1 * k, y1 * 110.57, x2 * k, y2 * 110.57, lo * k, lat * 110.57
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
        off = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
        if off < best[0]:
            best = (off, cum[i - 1] + t * (cum[i] - cum[i - 1]))
    return round(best[1], 3), round(best[0], 3)


def _bbox(pts: list[tuple[float, float]], pad_km: float) -> tuple[float, float, float, float]:
    lats = [p[1] for p in pts]
    lons = [p[0] for p in pts]
    dlat = pad_km / 110.57
    dlon = pad_km / (111.32 * max(0.05, math.cos(math.radians(max(abs(min(lats)), abs(max(lats)))))))
    return min(lons) - dlon, max(-90, min(lats) - dlat), max(lons) + dlon, min(90, max(lats) + dlat)


def lon_spans(w: float, e: float) -> list[tuple[float, float]]:
    if e - w >= 360:
        return [(-180.0, 180.0)]
    ww = ((w + 180) % 360) - 180
    ee = ww + (e - w)
    if ee <= 180:
        return [(ww, ee)]
    return [(ww, 180.0), (-180.0, ee - 360)]


def thin(pts: list[tuple[float, float]], n: int) -> list[tuple[float, float]]:
    if len(pts) <= n:
        return pts
    step = (len(pts) - 1) / (n - 1)
    return [pts[round(i * step)] for i in range(n)]


# ============================================================================= features near the path
KIND_WORD = {"peak": "peak", "volcano": "volcano", "saddle": "saddle", "pass": "pass", "mountain": "peak",
             "spot elevation": "spot height", "depression": "depression", "plateau": "plateau", "pass ": "pass"}


def _height(v) -> float | None:
    if v is None:
        return None
    try:
        s = str(v).strip().lower().replace(",", ".").replace("m", "").strip()
        f = float(s.split(";")[0].split()[0])
        return round(f) if -11000 < f < 9000 else None
    except (ValueError, IndexError):
        return None


def overpass_query(pts: list[tuple[float, float]], radius_m: int) -> str:
    line = ",".join(f"{lat:.5f},{((lon + 180) % 360) - 180:.5f}" for lon, lat in thin(pts, MAX_QUERY_POINTS))
    near = f"(around:{radius_m},{line})"
    return (f'[out:json][timeout:90];(node["natural"~"^(peak|volcano|saddle)$"]["name"]{near};'
            f'node["mountain_pass"="yes"]["name"]{near};);out body {MAX_FEATURES * 3};')


def parse_overpass(data: dict) -> list[dict]:
    out = []
    for el in data.get("elements") or []:
        t = el.get("tags") or {}
        name = t.get("name:en") or t.get("name")
        if not name or el.get("lat") is None:
            continue
        nat = t.get("natural", "")
        kind = "pass" if t.get("mountain_pass") == "yes" or nat == "saddle" else ("volcano" if nat == "volcano" else "peak")
        out.append({"name": name, "kind": kind, "elevation": _height(t.get("ele")), "lon": el["lon"], "lat": el["lat"],
                    "source": "OpenStreetMap", "id": f"osm:n{el.get('id')}"})
    return out


def _ask_overpass(query: str, post=None) -> tuple[dict | None, str | None]:
    """Overpass's answer, or None and why not. One question at a time; servers that refuse are rested."""
    if post is None:
        import httpx

        def post(url: str, data: dict):  # noqa: ANN001
            with httpx.Client(timeout=120, headers=UA, follow_redirects=True) as c:
                return c.post(url, data=data)
    why = "no Overpass server could be asked"
    with _overpass_lock:
        for url in OVERPASS_URLS:
            if _rested.get(url, 0) > time.time():
                continue
            try:
                r = post(url, {"data": query})
            except Exception as exc:  # noqa: BLE001 - the next server
                why = f"Overpass could not be reached ({type(exc).__name__})"
                _rested[url] = time.time() + REST_S
                continue
            code = getattr(r, "status_code", 200)
            if code in REFUSED_CODES or code >= 500:
                why = f"Overpass answered {code}"
                _rested[url] = time.time() + REST_S
                continue
            try:
                return r.json(), None
            except ValueError:
                why = "Overpass sent something that was not JSON"
                _rested[url] = time.time() + REST_S
    return None, why


def osm_features(pts: list[tuple[float, float]], radius_km: float, post=None) -> tuple[list[dict], str | None]:
    """Named peaks and passes from OpenStreetMap within radius_km of the path, kept on disk by path."""
    key = hashlib.sha1(json.dumps([[round(x, 4), round(y, 4)] for x, y in thin(pts, MAX_QUERY_POINTS)] + [radius_km]).encode()).hexdigest()[:20]
    p = folder() / "peaks" / f"{key}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")), None
    except (OSError, ValueError):
        pass
    data, why = _ask_overpass(overpass_query(pts, int(radius_km * 1000)), post)
    if data is None:
        return [], why
    got = parse_overpass(data)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(got), encoding="utf-8")
    except OSError:
        pass
    return got, None


def _has(q: Q, table: str) -> bool:
    try:
        q(f"SELECT 1 FROM {table} LIMIT 1", [])
        return True
    except Exception:  # noqa: BLE001
        return False


def held_features(q: Q, pts: list[tuple[float, float]], radius_km: float, length_km: float) -> list[dict]:
    """Natural Earth peaks, GEBCO undersea features and towns held in the warehouse near the path."""
    w, s, e, n = _bbox(pts, radius_km)
    spans = lon_spans(w, e)
    out: list[dict] = []
    if _has(q, "geo_features"):
        where = " OR ".join("(east >= ? AND west <= ?)" for _ in spans)
        got = q(f"""SELECT layer_id, feature_id, name, props, geojson FROM geo_features
                    WHERE layer_id IN ('ne_peaks', 'undersea_features') AND ({where}) AND north >= ? AND south <= ?
                    LIMIT 5000""", [v for sp in spans for v in sp] + [s, n])
        for r in got:
            try:
                g = json.loads(r["geojson"] or "{}")
                props = json.loads(r["props"] or "{}")
            except ValueError:
                continue
            if g.get("type") != "Point" or props.get("outline") or not r["name"]:
                continue
            lon, lat = g["coordinates"][:2]
            if r["layer_id"] == "ne_peaks":
                k = str(props.get("kind") or "mountain").lower()
                kind = "pass" if "pass" in k else "volcano" if "volcan" in k else "depression" if "depress" in k else "peak"
                out.append({"name": r["name"], "kind": kind, "elevation": _height(props.get("elevation")), "lon": lon, "lat": lat,
                            "source": "Natural Earth", "id": f"ne:{r['feature_id']}"})
            else:
                out.append({"name": r["name"], "kind": "undersea", "what": props.get("kind"), "elevation": None, "lon": lon, "lat": lat,
                            "source": "GEBCO gazetteer", "id": f"gebco:{r['feature_id']}"})
    if _has(q, "cities"):
        least = 500_000 if length_km > 1500 else 100_000 if length_km > 400 else 20_000 if length_km > 60 else 1_000
        where = " OR ".join("(lon BETWEEN ? AND ?)" for _ in spans)
        got = q(f"""SELECT city_id, name, lat, lon, population FROM cities WHERE ({where}) AND lat BETWEEN ? AND ?
                    AND population >= ? ORDER BY population DESC LIMIT 3000""", [v for sp in spans for v in sp] + [s, n, least])
        for r in got:
            out.append({"name": r["name"], "kind": "town", "elevation": None, "lon": r["lon"], "lat": r["lat"],
                        "population": round(r["population"] or 0), "source": "GeoNames", "id": f"city:{r['city_id']}"})
    return out


def features(q: Q, path: list, post=None) -> dict:
    """Everything named near the path, each with km along and km off, nearest first within its kind."""
    pts = clean_path(path)
    if len(pts) < 2:
        return {"features": [], "corridor_km": 0, "length_km": 0, "notes": ["Draw a path of two points or more first."]}
    cum = cumulative(pts)
    length = cum[-1]
    radius = corridor_km(length)
    notes: list[str] = []
    found = held_features(q, pts, radius, length)
    if peaks_on():
        got, why = osm_features(pts, radius, post)
        if why:
            notes.append(f"Peak names from OpenStreetMap could not be read ({why}); only Natural Earth's big peaks are shown.")
        found = got + found
    else:
        notes.append("Peak names from OpenStreetMap are switched off (Settings > Maps > Height along a path); only Natural Earth's big peaks are shown.")
    keep: list[dict] = []
    seen: set[tuple[str, int, int]] = set()
    for f in found:
        town_r = min(radius, 3.0) if f["kind"] == "town" else radius * (3 if f["kind"] == "undersea" else 1)
        along, off = locate(pts, cum, f["lon"], f["lat"])
        if off > town_r:
            continue
        k = (f["name"].lower(), round(f["lat"] * 50), round(f["lon"] * 50))  # the same peak from two sources: OSM first
        if k in seen:
            continue
        seen.add(k)
        keep.append({**f, "along_km": along, "off_km": off})
    # The highest peaks and the biggest towns first, so a long path keeps the ones worth labelling.
    keep.sort(key=lambda f: (f["kind"] == "town", -(f.get("elevation") or f.get("population") or 0)))
    return {"features": keep[:MAX_FEATURES], "corridor_km": radius, "length_km": round(length, 3), "notes": notes,
            "peaks_from": "OpenStreetMap and Natural Earth" if peaks_on() else "Natural Earth"}


# ============================================================================= laser heights (New Zealand)
def lidar_heights(path: list, read=None) -> dict:
    """Heights (m) at each point from LINZ's ground models, None where no survey covers it."""
    from worldmodel_contract import lidar as L

    pts = clean_path(path)[:LIDAR_MAX_POINTS]
    if not lidar_on():
        return {"heights": [], "note": "Laser heights are switched off in Settings"}
    if len(pts) < 2:
        return {"heights": [], "note": "Draw a path first"}
    length = cumulative(pts)[-1]
    if length > LIDAR_MAX_KM:
        return {"heights": [], "note": f"Laser heights are read only for paths up to {LIDAR_MAX_KM} km"}
    lons = [((x + 180) % 360) - 180 for x, _ in pts]
    lats = [y for _, y in pts]
    box = (min(lons), min(lats), max(lons), max(lats))
    if not L.box_in_nz(box):
        return {"heights": [], "note": "Laser heights cover New Zealand only"}
    from worldmodel_api import lidar

    svs = [sv for sv in reversed(lidar.surveys_over(box)) if "dem" in (sv.get("kinds") or {})]  # newest first
    heights: list[float | None] = [None] * len(pts)
    used: list[str] = []
    try:
        from rasterio.warp import transform
        xs, ys = transform("EPSG:4326", L.NZTM, lons, lats)
    except Exception as exc:  # noqa: BLE001
        return {"heights": [], "note": f"Laser heights need rasterio ({type(exc).__name__})"}
    for sv in svs:
        todo = [i for i, h in enumerate(heights) if h is None]
        if not todo:
            break
        files = lidar.items(sv, "dem")
        got_any = False
        for url, bb in files:
            inside = [i for i in todo if heights[i] is None and bb and bb[0] <= lons[i] <= bb[2] and bb[1] <= lats[i] <= bb[3]]
            if not inside:
                continue
            vals = (read or _sample)(url, [(xs[i], ys[i]) for i in inside])
            for i, v in zip(inside, vals):
                if v is not None:
                    heights[i] = v
                    got_any = True
        if got_any:
            used.append(sv.get("title") or sv.get("key") or "")
    n = sum(h is not None for h in heights)
    return {"heights": heights, "surveys": used, "covered": round(n / len(pts), 3), "attribution": L.ATTRIBUTION,
            "note": None if n else "No laser survey with a ground model covers this path"}


def _sample(url: str, xy: list[tuple[float, float]]) -> list[float | None]:
    import rasterio
    from worldmodel_api import lidar

    try:
        with rasterio.Env(**lidar.gdal_env()), rasterio.open("/vsicurl/" + url) as src:
            nd = src.nodata
            out = []
            for v in src.sample(xy, indexes=1):
                f = float(v[0])
                out.append(None if (nd is not None and f == nd) or not math.isfinite(f) or f < -1000 or f > 9000 else round(f, 2))
            return out
    except Exception as exc:  # noqa: BLE001 - that square stays empty
        log.info("elevation: could not read %s: %s", url.rsplit("/", 1)[-1], exc)
        return [None] * len(xy)


# ============================================================================= saved paths
PATHS_FILE = "paths.json"


def saved_paths() -> list[dict]:
    from worldmodel_api import userdata

    got = userdata._read_json(PATHS_FILE, [])
    return got if isinstance(got, list) else []


def save_path(name: str, line: list, how: str = "") -> dict:
    from worldmodel_api import userdata

    pts = clean_path(line)
    if len(pts) < 2:
        raise ValueError("a path needs two points or more")
    name = (name or "").strip()[:120] or "Path"
    pid = hashlib.sha1(f"{name}{time.time()}".encode()).hexdigest()[:10]
    row = {"id": pid, "name": name, "how": how[:20], "line": [[round(x, 6), round(y, 6)] for x, y in pts],
           "km": round(cumulative(pts)[-1], 3), "saved": time.strftime("%Y-%m-%dT%H:%M:%S")}
    with userdata._lock:
        got = [p for p in saved_paths() if p.get("name") != name]
        got.append(row)
        userdata._write_json(PATHS_FILE, got[-200:])
    return row


def delete_path(pid: str) -> bool:
    from worldmodel_api import userdata

    with userdata._lock:
        got = saved_paths()
        keep = [p for p in got if p.get("id") != pid]
        userdata._write_json(PATHS_FILE, keep)
    return len(keep) < len(got)


# ============================================================================= a line already on the map
def line_of(q: Q, layer: str, feature_id: str) -> dict | None:
    """A map layer's line (river, railway, road, ferry route, border, cable, pipeline) whole, as
    stored: {name, layer, lines: [[[lon, lat], ...], ...]}. The map's own copy is cut at tile edges."""
    if not _has(q, "geo_features"):
        return None
    got = q("SELECT name, geojson FROM geo_features WHERE layer_id = ? AND feature_id = ? LIMIT 1", [layer, feature_id])
    if not got:
        return None
    try:
        g = json.loads(got[0]["geojson"] or "{}")
    except ValueError:
        return None
    lines: list = []

    def walk(o: dict) -> None:
        t = o.get("type")
        if t == "LineString":
            lines.append(o["coordinates"])
        elif t == "MultiLineString":
            lines.extend(o["coordinates"])
        elif t == "Polygon":
            lines.extend(o["coordinates"][:1])
        elif t == "MultiPolygon":
            lines.extend(p[0] for p in o["coordinates"])
        elif t == "GeometryCollection":
            for x in o.get("geometries") or []:
                walk(x)

    walk(g)
    lines = [[[c[0], c[1]] for c in ln] for ln in lines if len(ln) >= 2]
    return {"name": got[0]["name"], "layer": layer, "lines": lines} if lines else None
