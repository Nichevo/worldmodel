"""A city's taller buildings for its 3D view from far out (city view, Inside the city).

Map tiles only carry buildings and their heights close in (zoom 14), so a whole city centre seen at once shows
none. Once per city this reads the map detail's zoom-14 tiles (OpenFreeMap, OpenStreetMap's buildings) within a few
kilometres of the centre and keeps the buildings 8 m or taller (its tallest 60,000 at most) as one small GeoJSON file, kept 90 days in
<data folder>/cities/skyline. The page draws them until the tiles' own buildings take over.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from worldmodel_contract import local
from worldmodel_contract import suburbs as S

log = logging.getLogger(__name__)
UA = {"User-Agent": "worldmodel (personal research tool)"}
TILEJSON = "https://tiles.openfreemap.org/planet"
ZOOM = 14
MIN_HEIGHT = 8.0       # two storeys and up: about 4,000 buildings and 1 MB for Auckland
MOST = 60_000          # a bigger city keeps its tallest this many
MAX_KM = 10.0         # the centre this far out (all of a city centre and its inner suburbs)
KEEP_DAYS = 90
WORKERS = 4

_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def folder() -> Path:
    p = local.home() / "cities" / "skyline"
    p.mkdir(parents=True, exist_ok=True)
    return p


def path_for(city_id) -> Path:
    return folder() / f"{re.sub(r'[^A-Za-z0-9_-]', '_', str(city_id))}.json"


def tile_of(lat: float, lon: float, z: int = ZOOM) -> tuple[int, int]:
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


def tiles_round(lat: float, lon: float, km: float, z: int = ZOOM) -> list[tuple[int, int]]:
    """The zoom-z tiles touching a circle of km round a point."""
    w, s, e, n = S.box(lat, lon, km)
    x0, y0 = tile_of(n, w, z)
    x1, y1 = tile_of(s, e, z)
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def to_lonlat(z: int, x: int, y: int, px: float, py: float, extent: int) -> list[float]:
    n = 2 ** z
    lon = (x + px / extent) / n * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + py / extent) / n))))
    return [round(lon, 5), round(lat, 5)]


def buildings_in(data: bytes, z: int, x: int, y: int, min_height: float = MIN_HEIGHT) -> list[dict]:
    """The tile's buildings at least min_height tall, as GeoJSON polygons with h (height) and b (base)."""
    import mapbox_vector_tile

    tile = mapbox_vector_tile.decode(data, default_options={"y_coord_down": True})
    layer = tile.get("building") or {}
    extent = layer.get("extent", 4096)
    out = []
    for f in layer.get("features") or []:
        p = f.get("properties") or {}
        h = p.get("render_height")
        if not isinstance(h, (int, float)) or h < min_height:
            continue
        g = f.get("geometry") or {}
        polys = [g["coordinates"]] if g.get("type") == "Polygon" else g.get("coordinates") or [] if g.get("type") == "MultiPolygon" else []
        for poly in polys:
            rings = [[to_lonlat(z, x, y, px, py, extent) for px, py in ring] for ring in poly]
            if rings and len(rings[0]) >= 4:
                out.append({"type": "Feature", "properties": {"h": h, "b": p.get("render_min_height") or 0},
                            "geometry": {"type": "Polygon", "coordinates": rings}})
    return out


def build(city: dict, client: httpx.Client) -> dict:
    km = min(MAX_KM, S.radius_km(city.get("population")))
    tj = client.get(TILEJSON)
    tj.raise_for_status()
    template = (tj.json().get("tiles") or [None])[0]
    if not template:
        raise ValueError("the map detail gave no tile address")
    tiles = tiles_round(float(city["lat"]), float(city["lon"]), km)
    feats: list[dict] = []
    got_bytes = 0
    seen: set = set()

    def one(xy: tuple[int, int]) -> tuple[int, list[dict]]:
        x, y = xy
        r = client.get(template.replace("{z}", str(ZOOM)).replace("{x}", str(x)).replace("{y}", str(y)))
        if r.status_code != 200:
            return 0, []
        return len(r.content), buildings_in(r.content, ZOOM, x, y)

    with ThreadPoolExecutor(WORKERS) as pool:
        for n, fs in pool.map(one, tiles):
            got_bytes += n
            for f in fs:
                key = (f["properties"]["h"], tuple(f["geometry"]["coordinates"][0][0]))
                if key not in seen:  # a building cut by a tile edge comes in each tile: both halves are kept, true copies not
                    seen.add(key)
                    feats.append(f)
    if len(feats) > MOST:
        feats = sorted(feats, key=lambda f: -f["properties"]["h"])[:MOST]
    return {"city_id": str(city["city_id"]), "fetched_at": time.time(), "km": km, "tiles": len(tiles), "bytes_read": got_bytes,
            "min_height": MIN_HEIGHT, "type": "FeatureCollection", "features": feats}


def for_city(city: dict, client: httpx.Client | None = None) -> dict:
    """The city's skyline if kept, else starts reading it in the background and says so ({"state": "working"})."""
    cid = str(city["city_id"])
    path = path_for(cid)
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - float(kept.get("fetched_at") or 0) < KEEP_DAYS * 86400:
            return kept
    except (OSError, ValueError):
        pass
    with _lock:
        job = _jobs.get(cid)
        if job and job.get("error") and time.time() - job["at"] > 600:
            job = None
        if not job:
            job = _jobs[cid] = {"at": time.time(), "error": None}

            def run() -> None:
                own = client is None
                c = client or httpx.Client(timeout=30, headers=UA, follow_redirects=True)
                try:
                    out = build(city, c)
                    tmp = local.spare(path)
                    tmp.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
                    local.swap(tmp, path)
                    with _lock:
                        _jobs.pop(cid, None)
                except Exception as exc:  # noqa: BLE001 - shown on the page
                    log.warning("skyline %s: %s", cid, exc)
                    with _lock:
                        job["error"] = f"{exc.__class__.__name__}: {str(exc)[:160]}"
                finally:
                    if own:
                        c.close()

            threading.Thread(target=run, daemon=True, name=f"skyline-{cid}").start()
    return {"state": "failed" if job.get("error") else "working", "error": job.get("error"), "retry_in": 5}
