"""Picture tiles under the map's colours: shaded relief, satellite and night lights,
with copies saved on this PC so the maps draw quickly and work offline where saved.

    relief     AWS Terrain Tiles (Terrarium heights: SRTM, GMTED and ETOPO1/GEBCO sea depths),
               free on the Registry of Open Data on AWS. The browser shades and colours them.
    satellite  Sentinel-2 cloudless by EOX (contains modified Copernicus Sentinel data, CC BY-NC-SA 4.0,
               fine for a personal tool).
    night      NASA Black Marble (2012 and 2016 composites) and last night's VIIRS picture, from NASA GIBS.
    landcover  ESA WorldCover 10 m land cover for 2020 and 2021 (CC BY 4.0), from VITO's Terrascope map service.
               The same pictures are read back into shares of tree cover, crops and built-up land for a city
               (land.py), by each pixel's colour.
    lcyears    ESA Climate Change Initiative / Copernicus land cover, 300 m, every year 1992-2020, drawn by
               Microsoft Planetary Computer from its copies (one picture per 45-degree square, put together here).
    lc10       Esri Land Cover 10 m (Impact Observatory, Microsoft and Esri; CC BY 4.0), every year from 2017,
               drawn by Esri's ArcGIS image service.
    water      EC JRC Global Surface Water "transitions" (1984-1999 against 2000-2021, 30 m), the JRC's own
               tiles; the Satellite page and map layer 9 recolour them (spotting.py).
    aerial     LINZ aerial photos of New Zealand (CC BY 4.0) from LINZ Basemaps, with your free key: the best
               picture everywhere ("aerial"), or one survey by its name (?t=christchurch-2023-0.075m) for
               Then and now. Outside the photos the tiles are see-through.
    satyears   Sentinel-2 cloudless by EOX for one year (2016, 2018-2024), for Then and now.

Tiles are kept as files under <data folder>/basemap/tiles/<set>/<time>/<z>/<x>/<y>.<ext>, so
they count toward the map files limit. A saved area is a box and a zoom range; areas.json
lists them with their size. The tile route serves a saved tile when there is one and
fetches the rest online (Settings > Maps > "Saved copies first"); nothing is saved while
browsing, only by "Save this area" and the starter copies.
"""

from __future__ import annotations

import io
import re
import json
import logging
import math
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

from worldmodel_contract import local
from worldmodel_contract.spotting import WATER_ATTRIBUTION, WATER_LOOK_TILES, WATER_LOOKS, WATER_MAXZOOM, WATER_TILES
from worldmodel_contract.thennow import (PC_S2_TILE, S2_ATTRIBUTION, S2_ITEM, EOX_ATTRIBUTION, EOX_TILES, EOX_YEARS, LINZ_ATTRIBUTION, LINZ_KEY_ENV,
                                         LINZ_MAXZOOM, LINZ_TILES, layer_ok)

log = logging.getLogger(__name__)

USER_AGENT = "worldmodel/0.1 (personal local tool) httpx"
GIBS = "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/{layer}/default/{t}/GoogleMapsCompatible_Level8/{z}/{y}/{x}.png"
# Terrascope's map proxy (the one ESA's WorldCover viewer uses). The older services.terrascope.be/wmts/v2
# address stopped answering in November 2026. Pictures go to zoom 14 (MapLibre enlarges past that).
TERRASCOPE = "https://mapproxy.terrascope.be/mapproxy/wmts/{layer}/webmercator/{z}/{x}/{y}.png"
SETS: dict[str, dict] = {
    "relief": {"url": "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png", "ext": "png", "maxzoom": 15,
               "kb": 70, "label": "Shaded relief",
               "attribution": "Heights: AWS Terrain Tiles (SRTM, GMTED, ETOPO1)"},
    "satellite": {"url": "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg", "ext": "jpg",
                  "maxzoom": 15, "kb": 30, "label": "Satellite",
                  "attribution": "Sentinel-2 cloudless 2020 by EOX (Copernicus Sentinel data 2020)"},
    "night": {"url": GIBS, "ext": "png", "maxzoom": 8, "kb": 45, "label": "Night lights",
              "times": {"2016": ("VIIRS_Black_Marble", "2016-01-01"), "2012": ("VIIRS_Black_Marble", "2012-01-01"),
                        "latest": ("VIIRS_SNPP_DayNightBand_ENCC", None)},
              "attribution": "Night lights: NASA Earth Observatory Black Marble, VIIRS (NASA GIBS)"},
    "landcover": {"url": TERRASCOPE, "ext": "png", "maxzoom": 14, "kb": 12, "label": "Land cover",
                  "times": {"2021": ("esa-worldcover-map-10m-2021-v2_map", "2021"), "2020": ("esa-worldcover-map-10m-2020-v1_map", "2020")},
                  "attribution": "Land cover: ESA WorldCover 2020/2021 (CC BY 4.0), Terrascope"},
    "lcyears": {"url": "cci", "ext": "png", "maxzoom": 9, "kb": 9, "label": "Land cover by year (ESA CCI)",
                "times": {str(y): (str(y), str(y)) for y in range(2020, 1991, -1)},
                "attribution": "Land cover: ESA Climate Change Initiative and Copernicus C3S, 300 m (Microsoft Planetary Computer)"},
    "lc10": {"url": "esri", "ext": "png", "maxzoom": 14, "kb": 12, "label": "Land cover 10 m by year (Esri)",
             "times": {str(y): (str(y), str(y)) for y in range(2025, 2016, -1)},
             "attribution": "Land cover: Esri Land Cover 10 m (Impact Observatory, Microsoft, Esri), CC BY 4.0"},
    "water": {"url": WATER_TILES, "ext": "png", "maxzoom": WATER_MAXZOOM, "kb": 6, "label": "Water gained and lost (JRC)",
              "attribution": WATER_ATTRIBUTION},
    "waterlook": {"url": WATER_LOOK_TILES, "ext": "png", "maxzoom": WATER_MAXZOOM, "kb": 6, "label": "Water: how often wet and more (JRC)",
                  "times": {k: (k, k) for k in WATER_LOOKS}, "attribution": WATER_ATTRIBUTION},
    # Saved copies stop at Settings > Maps > "Sharp pictures saved to zoom" (a city at full detail is tens of GB).
    "aerial": {"url": "linz", "ext": "webp", "maxzoom": LINZ_MAXZOOM, "kb": 25, "label": "Aerial photos (LINZ, New Zealand)",
               "attribution": LINZ_ATTRIBUTION, "save_setting": "sharp_save_maxzoom"},
    "satyears": {"url": EOX_TILES, "ext": "jpg", "maxzoom": 15, "kb": 30, "label": "Satellite by year (EOX)",
                 "times": {y: (layer, y) for y, layer in sorted(EOX_YEARS.items(), reverse=True)},
                 "attribution": EOX_ATTRIBUTION},
    # One Sentinel-2 scene in true colour (t = the scene's id): the newest pictures of a place (Then and now).
    "s2scene": {"url": "s2", "ext": "png", "maxzoom": 15, "kb": 80, "label": "Sentinel-2 scene (Planetary Computer)",
                "attribution": S2_ATTRIBUTION},
    # One Landsat 8/9 scene in true colour and one Sentinel-1 radar scene in grey (t = the scene's id): the
    # pictures matched to satellite passes on the Satellite page's "Who watched here" tab.
    "lsscene": {"url": "pcscene", "ext": "png", "maxzoom": 13, "kb": 80, "label": "Landsat scene (Planetary Computer)",
                "attribution": "Landsat 8 and 9 (USGS / NASA), via Microsoft Planetary Computer"},
    "s1scene": {"url": "pcscene", "ext": "png", "maxzoom": 13, "kb": 60, "label": "Sentinel-1 radar scene (Planetary Computer)",
                "attribution": "Contains modified Copernicus Sentinel data (Sentinel-1 radar), via Microsoft Planetary Computer"},
    # National aerial photos (t = "<country>:<layer>", e.g. nl:2023_ortho25), NAIP (t = the picture's id) and
    # Maxar Open Data (t = "<event>/<picture id>"): Then and now's sharper pictures (worldmodel_contract.aerials).
    "airphoto": {"url": "air", "ext": "jpg", "maxzoom": 20, "kb": 30, "label": "National aerial photos",
                 "attribution": "National mapping agencies (see Then and now)"},
    "naip": {"url": "naip", "ext": "png", "maxzoom": 18, "kb": 90, "label": "NAIP aerial photos (USA)",
             "attribution": "NAIP aerial photos: USDA (public domain), via Microsoft Planetary Computer"},
    "maxar": {"url": "maxar", "ext": "png", "maxzoom": 20, "kb": 90, "label": "Maxar/Vantor and Planet disaster pictures, ICEYE radar",
              "attribution": "Maxar and Vantor Open Data Program (CC BY-NC 4.0); Planet Labs PBC (CC BY-NC 4.0); ICEYE Open SAR Data (CC BY 4.0)"},
}
# ESA CCI on Microsoft Planetary Computer: one item per year and 45-degree square (S90W180 ... N45E135).
PC_TILE = ("https://planetarycomputer.microsoft.com/api/data/v1/item/tiles/WebMercatorQuad/{z}/{x}/{y}@1x"
           "?collection=esa-cci-lc&item={item}&assets=lccs_class&colormap_name=esa-cci-lc&format=png")
ESRI_LC = ("https://ic.imagery1.arcgis.com/arcgis/rest/services/Sentinel2_10m_LandCover/ImageServer/exportImage"
           "?bbox={bbox}&bboxSR=3857&imageSR=3857&size=256,256&format=png&transparent=true&time={t0},{t1}"
           "&renderingRule=%7B%22rasterFunction%22%3A%22Cartographic%20Renderer%20for%20Visualization%20and%20Analysis%22%7D&f=image")
LCYEARS_STORED = ("1992", "1995", "2000", "2005", "2010", "2015", "2020")  # Settings > Maps: "every 5 years"
# The starter copies (Settings > Maps): world relief to zoom 6, New Zealand's relief, satellite and
# land cover closer in, and the newest yearly night lights and land cover for the world at overview zoom.
NZ = (165.8, -47.5, 178.9, -34.0)
WORLD = (-180.0, -85.0, 180.0, 85.0)
STARTER = [
    {"id": "starter-relief-world", "set": "relief", "t": "-", "name": "World", "bbox": WORLD, "minzoom": 0, "maxzoom": 6},
    {"id": "starter-relief-nzl", "set": "relief", "t": "-", "name": "New Zealand", "bbox": NZ, "minzoom": 7, "maxzoom": 10},
    {"id": "starter-satellite-world", "set": "satellite", "t": "-", "name": "World", "bbox": WORLD, "minzoom": 0, "maxzoom": 4},
    {"id": "starter-satellite-nzl", "set": "satellite", "t": "-", "name": "New Zealand", "bbox": NZ, "minzoom": 5, "maxzoom": 11},
    {"id": "starter-night-world", "set": "night", "t": "2016", "name": "World", "bbox": WORLD, "minzoom": 0, "maxzoom": 6},
    {"id": "starter-landcover-world", "set": "landcover", "t": "2021", "name": "World", "bbox": WORLD, "minzoom": 0, "maxzoom": 5},
    {"id": "starter-landcover-nzl", "set": "landcover", "t": "2021", "name": "New Zealand", "bbox": NZ, "minzoom": 6, "maxzoom": 11},
]


def starter() -> list[dict]:
    """The starter copies, plus the yearly land cover maps for the world to zoom 6 (about 50 MB a
    year): every 5 years, every year, or none (Settings > Maps > Yearly land cover maps)."""
    keep = local.load_settings().get("land_cover_years_keep", "every5")
    years = [] if keep == "none" else list(SETS["lcyears"]["times"]) if keep == "every" else list(LCYEARS_STORED)
    return STARTER + [{"id": f"starter-lcyears-{y}", "set": "lcyears", "t": y, "name": f"World {y}", "bbox": WORLD,
                       "minzoom": 0, "maxzoom": 6} for y in sorted(years)]


WORKERS = 2          # tiles fetched at once while saving
MAX_TILES = 400_000  # one saved area at most

_lock = threading.Lock()
_job: dict = {"state": "idle"}
_client_lock = threading.Lock()
_client: httpx.Client | None = None


def root() -> Path:
    return local.home() / "basemap" / "tiles"


def _http() -> httpx.Client:
    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        return _client


def _human(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n:.1f} TB"


# ----------------------------------------------------------------------------- tile maths
def tile_of(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2 ** z
    lat = max(-85.0511, min(85.0511, lat))
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def tiles_in(bbox: tuple[float, float, float, float], z: int):
    """Every tile (x, y) at zoom z touching the box (west may be more than east across the date line)."""
    w, s, e, n = bbox
    spans = [(w, e)] if w <= e else [(w, 180.0), (-180.0, e)]
    for a, b in spans:
        x0, y0 = tile_of(a, n, z)
        x1, y1 = tile_of(b, s, z)
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                yield x, y


def count(bbox, minzoom: int, maxzoom: int) -> int:
    total = 0
    for z in range(minzoom, maxzoom + 1):
        w, s, e, n = bbox
        spans = [(w, e)] if w <= e else [(w, 180.0), (-180.0, e)]
        for a, b in spans:
            x0, y0 = tile_of(a, n, z)
            x1, y1 = tile_of(b, s, z)
            total += (x1 - x0 + 1) * (y1 - y0 + 1)
    return total


# ----------------------------------------------------------------------------- where tiles come from
def _time(set_id: str, t: str | None) -> tuple[str, str]:
    """(folder name, url time) for a set: relief and satellite have one picture, night lights several."""
    st = SETS[set_id]
    if st["url"] == "linz":
        return (t if t and layer_ok(t) else "aerial"), ""
    if st["url"] == "s2":
        return (t if t and re.match(S2_ITEM, t) else "-"), ""
    if st["url"] == "pcscene":
        return (t if t and _scene_ok(set_id, t) else "-"), ""
    if st["url"] in ("air", "naip", "maxar"):
        return (re.sub(r"[^A-Za-z0-9_.\-]", "__", t) if t and re.fullmatch(r"[A-Za-z0-9_.:/\-]{3,160}", t) and ".." not in t else "-"), ""
    if "times" not in st:
        return "-", ""
    key = t if t in st["times"] else next(iter(st["times"]))
    layer, when = st["times"][key]
    if when is None:  # last night: yesterday's picture (today's is still being made)
        when = (date.today() - timedelta(days=1)).isoformat()
        return f"latest-{when}", when
    return key, when


def _scene_ok(set_id: str, t: str) -> bool:
    from worldmodel_contract import watched as W
    return bool(re.match(W.LANDSAT_ITEM if set_id == "lsscene" else W.S1_ITEM, t))


def merc_box(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """A tile's box in Web Mercator metres (xmin, ymin, xmax, ymax)."""
    half = 20037508.342789244
    size = 2 * half / 2 ** z
    return (-half + x * size, half - (y + 1) * size, -half + (x + 1) * size, half - y * size)


def lonlat_box(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """A tile's box in degrees (west, south, east, north)."""
    n = 2 ** z
    lat = lambda yy: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yy / n))))  # noqa: E731
    return (x / n * 360 - 180, lat(y + 1), (x + 1) / n * 360 - 180, lat(y))


def cci_item(year: str, lon: float, lat: float) -> str:
    """The Planetary Computer item holding a point in a year: ESACCI ... v2.0.7cds up to 2015, C3S ... v2.1.1 after."""
    cell_lat = math.floor(max(-90, min(89.999, lat)) / 45) * 45
    cell_lon = math.floor(max(-180, min(179.999, lon)) / 45) * 45
    cell = f"{'S' if cell_lat < 0 else 'N'}{abs(cell_lat):02d}{'W' if cell_lon < 0 else 'E'}{abs(cell_lon):03d}"
    if int(year) <= 2015:
        return f"ESACCI-LC-L4-LCCS-Map-300m-P1Y-{year}-v2.0.7cds-{cell}"
    return f"C3S-LC-L4-LCCS-Map-300m-P1Y-{year}-v2.1.1-{cell}"


def cci_items(year: str, z: int, x: int, y: int) -> list[str]:
    """The 45-degree squares a tile touches (one at zoom 3 and up, up to 32 at zoom 0)."""
    w, s_, e, n = lonlat_box(z, x, y)
    out = []
    for la in range(math.floor(max(-90, s_) / 45) * 45, math.ceil(min(90, n) / 45) * 45, 45):
        for lo in range(math.floor(w / 45) * 45, math.ceil(e / 45) * 45, 45):
            out.append(cci_item(year, lo + 1, la + 1))
    return out


def fetch_upstream(set_id: str, z: int, x: int, y: int, t: str | None = None) -> tuple[int, bytes, str]:
    """(status, bytes, media type) of a tile from its map service. ESA CCI tiles touching several
    45-degree squares are put together from each square's picture."""
    st = SETS[set_id]
    if st["url"] == "cci":
        from PIL import Image
        key = t if t in st["times"] else next(iter(st["times"]))
        out, got, status = None, 0, 404
        for item in cci_items(key, z, x, y):
            r = _http().get(PC_TILE.format(z=z, x=x, y=y, item=item))
            if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
                if r.status_code not in (404, 424):  # 424: the tile is outside that square
                    status = r.status_code
                continue
            im = Image.open(io.BytesIO(r.content)).convert("RGBA")
            out = im if out is None else Image.alpha_composite(out, im)
            got += 1
        if out is None:
            return status, b"", "text/plain"
        buf = io.BytesIO()
        out.save(buf, "PNG", optimize=True)
        return 200, buf.getvalue(), "image/png"
    if st["url"] == "linz":
        key = os.environ.get(LINZ_KEY_ENV, "").strip()
        if not key:
            return 401, b"", "text/plain"
        folder, _ = _time(set_id, t)
        r = _http().get(LINZ_TILES.format(layer=folder, z=z, x=x, y=y, key=key))
        return r.status_code, r.content, r.headers.get("content-type", "")
    if st["url"] == "s2":
        if not (t and re.match(S2_ITEM, t)):
            return 404, b"", "text/plain"
        r = _http().get(PC_S2_TILE.format(z=z, x=x, y=y, item=t))
        return r.status_code, r.content, r.headers.get("content-type", "")
    if st["url"] == "pcscene":
        if not (t and _scene_ok(set_id, t)):
            return 404, b"", "text/plain"
        from worldmodel_contract import watched as W
        coll, query = ("landsat-c2-l2", W.LS_SCENE_QUERY) if set_id == "lsscene" else ("sentinel-1-grd", W.S1_SCENE_QUERY)
        r = _http().get(W.PC_ITEM.format(z=z, x=x, y=y, collection=coll, item=t, query=query))
        return r.status_code, r.content, r.headers.get("content-type", "")
    if st["url"] in ("air", "naip"):
        from worldmodel_api import aerials
        aid, _, layer = (t or "").partition(":")
        url = aerials.upstream(aid, layer, z, x, y) if st["url"] == "air" else aerials.naip_upstream(t or "", z, x, y)
        if not url:
            return 404, b"", "text/plain"
        r = _http().get(url)
        return r.status_code, r.content, r.headers.get("content-type", "")
    if st["url"] == "maxar":
        from worldmodel_api import maxar
        got = maxar.tile(t or "", z, x, y)
        return (200, got[0], got[1]) if got else (404, b"", "text/plain")
    if st["url"] == "esri":
        key = t if t in st["times"] else next(iter(st["times"]))
        t0 = int(datetime(int(key), 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
        t1 = int(datetime(int(key) + 1, 1, 1, tzinfo=timezone.utc).timestamp() * 1000) - 1000
        url = ESRI_LC.format(bbox=",".join(f"{v:.2f}" for v in merc_box(z, x, y)), t0=t0, t1=t1)
    else:
        url = upstream(set_id, z, x, y, t)
    r = _http().get(url)
    return r.status_code, r.content, r.headers.get("content-type", "")


def upstream(set_id: str, z: int, x: int, y: int, t: str | None = None) -> str:
    st = SETS[set_id]
    if "times" in st:
        key = t if t in st["times"] else next(iter(st["times"]))
        layer = st["times"][key][0]
        _, when = _time(set_id, key)
        return st["url"].format(layer=layer, t=when, z=z, x=x, y=y)
    return st["url"].format(z=z, x=x, y=y)


def path_of(set_id: str, folder: str, z: int, x: int, y: int) -> Path:
    return root() / set_id / folder / str(z) / str(x) / f"{y}.{SETS[set_id]['ext']}"


def tile(set_id: str, z: int, x: int, y: int, t: str | None = None, online: bool = True) -> tuple[bytes, str] | None:
    """A tile's bytes and media type: the saved copy if there is one, else online (not saved)."""
    if set_id not in SETS or z < 0 or z > SETS[set_id]["maxzoom"] or not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
        return None
    media = {"jpg": "image/jpeg", "webp": "image/webp"}.get(SETS[set_id]["ext"], "image/png")
    folder, _ = _time(set_id, t)
    p = path_of(set_id, folder, z, x, y)
    if p.is_file():
        return p.read_bytes(), media
    if not online:
        return None
    try:
        status, content, kind = fetch_upstream(set_id, z, x, y, t)
    except httpx.HTTPError as exc:
        _warn_once(set_id, f"could not reach the {SETS[set_id]['label']} map service ({type(exc).__name__})")
        return None
    kind = kind or media
    # Map services can answer 200 with an XML or HTML error page: only pass on pictures.
    if status != 200 or not content or not kind.startswith("image/"):
        if status == 401 and SETS[set_id]["url"] == "linz":
            _warn_once(set_id, f"LINZ aerial photos need a free key: add {LINZ_KEY_ENV} in Data status > Keys you can add")
        elif status not in (404, 204):
            _warn_once(set_id, f"{SETS[set_id]['label']} map service answered {status} {kind.split(';')[0]}")
        return None
    return content, kind


_warned: set[str] = set()


def _warn_once(set_id: str, msg: str) -> None:
    """One console line per tile set, not one per tile."""
    if set_id not in _warned:
        _warned.add(set_id)
        log.warning("tiles: %s; tiles without a saved copy are left blank", msg)


# ----------------------------------------------------------------------------- saved areas
def _areas_file() -> Path:
    return root() / "areas.json"


def areas() -> list[dict]:
    try:
        return json.loads(_areas_file().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _write_areas(rows: list[dict]) -> None:
    local.save_json(_areas_file(), rows, indent=1)


def status() -> dict:
    s = local.load_settings()
    with _lock:
        job = dict(_job)
    rows = areas()
    have = {a["id"] for a in rows}
    return {"sets": [{"id": k, "label": v["label"], "maxzoom": v["maxzoom"], "attribution": v["attribution"],
                      "times": list(v.get("times", {}))} for k, v in SETS.items()],
            "areas": rows, "bytes": sum(a.get("bytes", 0) for a in rows), "size": _human(sum(a.get("bytes", 0) for a in rows)),
            "job": job, "mode": s["map_tiles"], "starter": s["map_tiles_starter"],
            "starter_done": all(a["id"] in have for a in starter()), "starter_size": _human(sum(estimate_bytes(a) for a in starter()))}


def estimate_bytes(area: dict) -> float:
    return count(tuple(area["bbox"]), area["minzoom"], area["maxzoom"]) * SETS[area["set"]]["kb"] * 1000


def check(area: dict) -> dict:
    """How many tiles and roughly how big; whether it fits the map files limit and the disk."""
    st = SETS.get(area.get("set", ""))
    if not st:
        raise ValueError("unknown picture set")
    maxzoom = min(int(area["maxzoom"]), st["maxzoom"])
    if st.get("save_setting"):
        maxzoom = min(maxzoom, int(local.load_settings().get(st["save_setting"], maxzoom)))
    minzoom = max(0, min(int(area.get("minzoom", 0)), maxzoom))
    n = count(tuple(area["bbox"]), minzoom, maxzoom)
    need = n * st["kb"] * 1000
    s = local.load_settings()
    used = local._size(local.home() / "basemap")
    limit = s["basemap_limit_gb"] * local.GB
    free = shutil.disk_usage(local.home() if local.home().exists() else Path.cwd()).free
    why = None
    if n > MAX_TILES:
        why = f"{n:,} tiles is more than one area may hold ({MAX_TILES:,}); pick a smaller area or zoom"
    elif used + need > limit:
        why = f"needs about {_human(need)} but the map files limit leaves {_human(max(0, limit - used))} (Settings > Storage)"
    elif need > free:
        why = f"needs about {_human(need)} but the disk has {_human(free)} free"
    return {"tiles": n, "bytes": need, "size": _human(need), "fits": why is None, "why": why,
            "minzoom": minzoom, "maxzoom": maxzoom}


def save(area: dict) -> dict:
    """Start saving an area in the background (one job at a time; more wait their turn)."""
    if SETS.get(area.get("set", ""), {}).get("url") == "linz" and not os.environ.get(LINZ_KEY_ENV, "").strip():
        raise ValueError(f"LINZ aerial photos need a free key first: add {LINZ_KEY_ENV} in Data status > Keys you can add")
    c = check(area)
    if not c["fits"]:
        raise ValueError(c["why"])
    area = {**area, "minzoom": c["minzoom"], "maxzoom": c["maxzoom"], "bbox": [float(v) for v in area["bbox"]]}
    area.setdefault("t", "-")
    area.setdefault("id", f"{area['set']}-{area.get('t', '-')}-{int(time.time())}")
    return _queue([area])


def start_starter() -> dict:
    have = {a["id"] for a in areas()}
    todo = [dict(a) for a in starter() if a["id"] not in have]
    return _queue(todo) if todo else status()["job"]


_waiting: list[dict] = []


def _queue(items: list[dict]) -> dict:
    with _lock:
        _waiting.extend(items)
        if _job.get("state") == "running":
            return dict(_job)
        _job.clear()
        _job.update(state="running", step="Getting ready", done=0, total=0,
                    started=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    threading.Thread(target=_work, daemon=True, name="tiles").start()
    with _lock:
        return dict(_job)


def _work() -> None:
    while True:
        with _lock:
            if not _waiting:
                _job.update(state="done", step="Saved", finished=datetime.now(timezone.utc).isoformat(timespec="seconds"))
                return
            area = _waiting.pop(0)
        try:
            _save_one(area)
        except Exception as exc:  # noqa: BLE001 - shown on the Settings page
            log.warning("tiles: %s", exc)
            with _lock:
                _job.update(state="failed", error=f"{area.get('name', 'area')}: {exc}")
                _waiting.clear()
            return


def _save_one(area: dict) -> None:
    set_id, t = area["set"], area.get("t", "-")
    folder, _ = _time(set_id, None if t == "-" else t)
    todo = [(z, x, y) for z in range(area["minzoom"], area["maxzoom"] + 1) for x, y in tiles_in(tuple(area["bbox"]), z)]
    label = f"{SETS[set_id]['label']}, {area.get('name', 'area')}"
    with _lock:
        _job.update(step=f"Saving {label}", done=0, total=len(todo))
    written = 0
    failed = 0

    def one(zxy):
        z, x, y = zxy
        p = path_of(set_id, folder, z, x, y)
        if p.is_file():
            return p.stat().st_size, False
        try:
            status, content, kind = fetch_upstream(set_id, z, x, y, None if t == "-" else t)
        except httpx.HTTPError:
            return 0, True
        if status == 404:  # nothing there (open sea at depth on some sets): fine
            return 0, False
        if status != 200 or (kind and not kind.startswith("image/")):
            return 0, True
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        return len(content), False

    with ThreadPoolExecutor(WORKERS) as pool:
        for i, (n, bad) in enumerate(pool.map(one, todo), 1):
            written += n
            failed += bad
            if failed > 50 and failed > i // 10:
                raise RuntimeError(f"the picture site stopped answering ({failed} tiles failed); try again later")
            if i % 200 == 0:
                with _lock:
                    _job["done"] = i
    rows = [a for a in areas() if a["id"] != area["id"]]
    rows.append({**area, "t": t, "folder": folder, "tiles": len(todo), "bytes": written, "missing": failed,
                 "saved": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    _write_areas(rows)
    with _lock:
        _job["done"] = len(todo)


def remove(area_id: str) -> bool:
    """Delete a saved area's tiles (those no other saved area of the same set also holds)."""
    rows = areas()
    area = next((a for a in rows if a["id"] == area_id), None)
    if not area:
        return False
    rest = [a for a in rows if a["id"] != area_id]
    others = [a for a in rest if a["set"] == area["set"] and a.get("folder") == area.get("folder")]

    folder = area.get("folder", "-")
    for z in range(area["minzoom"], area["maxzoom"] + 1):
        cover = {xy for o in others if o["minzoom"] <= z <= o["maxzoom"] for xy in tiles_in(tuple(o["bbox"]), z)}
        for x, y in tiles_in(tuple(area["bbox"]), z):
            if (x, y) in cover:
                continue
            p = path_of(area["set"], folder, z, x, y)
            if p.is_file():
                p.unlink()
    _write_areas(rest)
    return True


def country_box(iso3: str) -> tuple[float, float, float, float] | None:
    """A country's bounding box from the app's country shapes (the main part when it crosses the date line)."""
    shapes = Path(__file__).resolve().parents[2] / "web" / "public" / "geo" / "countries.json"
    try:
        geo = json.loads(shapes.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    for f in geo.get("features", []):
        if (f.get("properties") or {}).get("iso3") != iso3.upper():
            continue
        pts = []
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            for ring in poly:
                pts.extend(ring)
        lons = [p[0] for p in pts]
        lats = [p[1] for p in pts]
        w, e = min(lons), max(lons)
        if e - w > 300:  # across the date line (Fiji, Russia, New Zealand's islands): shift west longitudes
            shifted = [lon + 360 if lon < 0 else lon for lon in lons]
            w, e = min(shifted), max(shifted)
            w, e = (w + 180) % 360 - 180, (e + 180) % 360 - 180
        return (round(w, 3), round(min(lats), 3), round(e, 3), round(max(lats), 3))
    return None
