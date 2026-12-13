"""Land use in view: the map page's "Land use in view" panel.

    Now        Each of the 15 land use kinds the map draws (contract landuse.KINDS) in the area the map
               shows: its area, its share of the land, how many separate areas, the biggest named ones and
               the map tags behind it. Read from the same OpenStreetMap map detail the map draws
               (OpenFreeMap's OpenMapTiles pieces), at a closer zoom than the map shows when it can, so
               small places (houses, schools) are not dropped when zoomed out. Where kinds overlap (a
               forest inside a reserve) the place is counted once, under the more exact kind, and also in
               full for each kind. Water (sea, lakes) is taken off to give the land.
    Satellite  What Esri's 10 m land cover (the pictures Spotting uses) says for the same land, for the
               whole view and inside each kind's areas.
    Compare    The same figures for the region and the country the view is in, worked out in the
               background once a month (the whole country's map pieces at a wider zoom).
    Over time  How the land changed: New Zealand's Land Cover Database surveys (table land_grids),
               Esri's yearly 10 m maps 2017-2025, ESA's 300 m maps 1992-2020, and how much land use people
               had drawn in OpenStreetMap over the years (ohsome API: mapping, not real change).

Everything slow is worked out in a background thread and kept on disk, and each call answers at once with
how far it has got ("working", done, of) or the finished figures ("done")."""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import math
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable

import httpx
from worldmodel_contract import local
from worldmodel_contract import landuse as lu
from worldmodel_contract.spotting import KINDS as SAT_KINDS

from worldmodel_api import spotting, tiles

log = logging.getLogger(__name__)
Q = Callable[[str, list], list[dict]]

ONLINE = "https://tiles.openfreemap.org/planet"
USER_AGENT = "worldmodel/0.1 (personal local tool) httpx"
OHSOME = "https://api.ohsome.org/v1/elements/area/groupBy/tag"
MAX_TILES = 160        # map pieces read for one view (a wide view uses the next zoom out)
MIN_ZOOM, MAX_ZOOM = 8, 14
WIDE_TILES = 1500      # map pieces read for a whole country's totals
SAT_TILES = 24         # satellite pictures for one view and year
KEEP_DAYS = 30
WORKERS = 16           # map pieces asked for at once
EXTENT_DEFAULT = 4096
R = 6378137.0
HALF = math.pi * R
SAT_LABELS = {"trees": ("Trees", "#2c7d32"), "crops": ("Crops", "#f0d25a"), "grass": ("Grass and pasture", "#b9de8b"),
              "shrub": ("Wetland plants", "#3fb1a6"), "bare": ("Bare ground", "#bbbbbb"), "snow": ("Snow and ice", "#a8ebff"),
              "built": ("Built-up", "#e8433a"), "water": ("Water", "#2f6fc4")}
TIME_SOURCES = {
    "lcdb": "NZ Land Cover Database (Manaaki Whenua, CC BY 4.0): surveys 1996 to 2023 on 200 m squares; classes grouped to the nearest kinds.",
    "lc10": "Esri Land Cover 10 m (Impact Observatory, Microsoft, Esri; CC BY 4.0): one map a year, read at the zoom that fits the view.",
    "lcyears": "ESA Climate Change Initiative and Copernicus C3S land cover, 300 m (via Microsoft Planetary Computer), every four years.",
    "osm": "OpenStreetMap history (ohsome API, HeiGIT): how much land use people had drawn each year. This is mapping, not real change.",
}
CCI_YEARS = [1992, 1996, 2000, 2004, 2008, 2012, 2016, 2020]
OSM_YEARS = list(range(2008, 2027, 2))


# ----------------------------------------------------------------------------- Web Mercator
def merc(lon: float, lat: float) -> tuple[float, float]:
    lat = max(-85.0, min(85.0, lat))
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def unmerc(x: float, y: float) -> tuple[float, float]:
    return math.degrees(x / R), math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)


def true_km2(geom) -> float:
    """A Web Mercator geometry's area on the ground in km² (each part scaled at its own latitude)."""
    if geom is None or geom.is_empty:
        return 0.0
    parts = getattr(geom, "geoms", [geom])
    tot = 0.0
    for p in parts:
        if p.is_empty or p.area <= 0:
            continue
        lat = unmerc(0, p.centroid.y)[1]
        tot += p.area * math.cos(math.radians(lat)) ** 2
    return tot / 1e6


def tile_box(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """A tile's Web Mercator box (minx, miny, maxx, maxy)."""
    size = 2 * HALF / 2 ** z
    return -HALF + x * size, HALF - (y + 1) * size, -HALF + (x + 1) * size, HALF - y * size


def tiles_for(box: tuple[float, float, float, float], z: int) -> list[tuple[int, int]]:
    w, s, e, n = box
    return list(tiles.tiles_in((w, max(s, -85.0), e, min(n, 85.0)), z))


def zoom_for(box, most: int, lo: int = MIN_ZOOM, hi: int = MAX_ZOOM) -> int | None:
    """The closest zoom (at most hi) at which the box takes no more than `most` pieces; None when even lo is too many."""
    w, s, e, n = box
    for z in range(hi, lo - 1, -1):
        # counted, not listed: a wide view at zoom 14 would be millions of pieces
        if tiles.count((w, max(s, -85.0), e, min(n, 85.0)), z, z) <= most:
            return z
    return None


def pieces_for(area, z: int) -> list[tuple[int, int]]:
    """The map pieces at zoom z touching an area, part by part (a country with far islands is not one big box)."""
    seen: dict[tuple[int, int], None] = {}
    for part in getattr(area, "geoms", [area]):
        if part.is_empty:
            continue
        minx, miny, maxx, maxy = part.bounds
        w, s = unmerc(minx, miny)
        e, n = unmerc(maxx, maxy)
        for xy in tiles_for((w, s, e, n), z):
            seen[xy] = None
    return list(seen)


def box_geom(box):
    from shapely.geometry import box as sbox

    w, s, e, n = box
    x0, y0 = merc(w, s)
    x1, y1 = merc(e, n)
    return sbox(x0, y0, x1, y1)


# ----------------------------------------------------------------------------- Mapbox vector tiles
def _varint(b: bytes, i: int) -> tuple[int, int]:
    r = s = 0
    while True:
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        if not c & 0x80:
            return r, i
        s += 7


def _fields(b: bytes):
    """(field number, wire type, value) of each field in a protobuf message; length-delimited values are bytes."""
    i, n = 0, len(b)
    while i < n:
        key, i = _varint(b, i)
        f, w = key >> 3, key & 7
        if w == 0:
            v, i = _varint(b, i)
        elif w == 2:
            ln, i = _varint(b, i)
            v, i = b[i:i + ln], i + ln
        elif w == 5:
            v, i = b[i:i + 4], i + 4
        elif w == 1:
            v, i = b[i:i + 8], i + 8
        else:
            raise ValueError(f"unknown protobuf wire type {w}")
        yield f, w, v


def _packed(b: bytes) -> list[int]:
    out, i = [], 0
    while i < len(b):
        v, i = _varint(b, i)
        out.append(v)
    return out


def _value(b: bytes):
    import struct

    for f, _w, v in _fields(b):
        if f == 1:
            return bytes(v).decode("utf-8", "replace")
        if f == 2:
            return struct.unpack("<f", v)[0]
        if f == 3:
            return struct.unpack("<d", v)[0]
        if f in (4, 5):
            return v
        if f == 6:
            return (v >> 1) ^ -(v & 1)
        if f == 7:
            return bool(v)
    return None


def _rings(cmds: list[int]) -> list[list[tuple[int, int]]]:
    """The rings of a polygon feature's geometry commands, in tile coordinates."""
    rings, cur = [], []
    x = y = 0
    i = 0
    zz = lambda v: (v >> 1) ^ -(v & 1)  # noqa: E731
    while i < len(cmds):
        cmd, count = cmds[i] & 7, cmds[i] >> 3
        i += 1
        if cmd == 1:  # move to
            for _ in range(count):
                if len(cur) >= 3:
                    rings.append(cur)
                x += zz(cmds[i])
                y += zz(cmds[i + 1])
                i += 2
                cur = [(x, y)]
        elif cmd == 2:  # line to
            for _ in range(count):
                x += zz(cmds[i])
                y += zz(cmds[i + 1])
                i += 2
                cur.append((x, y))
        elif cmd == 7:  # close
            if len(cur) >= 3:
                rings.append(cur)
            cur = []
    if len(cur) >= 3:
        rings.append(cur)
    return rings


def _ring_area(r) -> float:
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(r, r[1:] + r[:1])) / 2


def decode(data: bytes, layers: set[str] | None = None) -> dict[str, list[dict]]:
    """A vector tile's polygon features by layer: [{props, rings, extent, id}] (rings in tile coordinates,
    y down). Lines and points are left out."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    out: dict[str, list[dict]] = {}
    for f, _w, layer in _fields(data):
        if f != 3:
            continue
        name, keys, vals, feats, extent = "", [], [], [], EXTENT_DEFAULT
        for lf, _lw, v in _fields(layer):
            if lf == 1:
                name = bytes(v).decode("utf-8", "replace")
            elif lf == 2:
                feats.append(v)
            elif lf == 3:
                keys.append(bytes(v).decode("utf-8", "replace"))
            elif lf == 4:
                vals.append(_value(v))
            elif lf == 5:
                extent = v
        if layers is not None and name not in layers:
            continue
        got = out.setdefault(name, [])
        for fb in feats:
            fid, tags, gtype, geom = None, [], 0, []
            for ff, fw, v in _fields(fb):
                if ff == 1:
                    fid = v
                elif ff == 2:
                    tags = _packed(v) if fw == 2 else [v]
                elif ff == 3:
                    gtype = v
                elif ff == 4:
                    geom = _packed(v)
            if gtype != 3:
                continue
            props = {keys[tags[k]]: vals[tags[k + 1]] for k in range(0, len(tags) - 1, 2)
                     if tags[k] < len(keys) and tags[k + 1] < len(vals)}
            got.append({"id": fid, "props": props, "rings": _rings(geom), "extent": extent})
    return out


def polygons(feature: dict, z: int, x: int, y: int):
    """A decoded polygon feature as a shapely geometry in Web Mercator metres. Exterior rings are those
    with positive area in tile coordinates (y down); the rings after one are its holes."""
    from shapely.geometry import MultiPolygon, Polygon

    minx, _miny, maxx, maxy = tile_box(z, x, y)
    sc = (maxx - minx) / feature["extent"]

    def to_m(r):
        return [(minx + px * sc, maxy - py * sc) for px, py in r]

    polys: list[Polygon] = []
    shell, holes = None, []
    for r in feature["rings"]:
        a = _ring_area(r)
        if a == 0:
            continue
        if a > 0:
            if shell is not None:
                polys.append(Polygon(to_m(shell), [to_m(h) for h in holes]))
            shell, holes = r, []
        elif shell is not None:
            holes.append(r)
    if shell is not None:
        polys.append(Polygon(to_m(shell), [to_m(h) for h in holes]))
    good = [g for p in polys for g in _areas(p)]
    if not good:
        return None
    return good[0] if len(good) == 1 else MultiPolygon(good)


GRID = 0.01  # metres: an overlay that fails is tried again snapped to this grid, which keeps it robust


def _areas(g) -> list:
    """The polygons of a geometry, made valid (map tiles hold self-touching and crossing rings)."""
    import shapely

    if g is None or g.is_empty:
        return []
    if not g.is_valid:
        g = shapely.make_valid(g)
    parts = getattr(g, "geoms", [g])
    out = []
    for p in parts:
        if p.geom_type == "Polygon" and not p.is_empty and p.area > 0:
            out.append(p)
        elif p.geom_type in ("MultiPolygon", "GeometryCollection"):
            out += _areas(p)
    return out


def _clean(g):
    """A geometry as valid polygons only (or None)."""
    from shapely.geometry import MultiPolygon

    parts = _areas(g)
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def _overlay(op: str, a, b):
    """a op b (intersection, difference, union) as valid polygons; on a topology error both are made valid
    and it is tried again snapped to GRID, so one bad shape from the map cannot stop the whole table."""
    import shapely

    fn = getattr(shapely, op)
    try:
        return _clean(fn(a, b))
    except shapely.errors.GEOSException:
        a, b = _clean(a), _clean(b)
        if a is None or b is None:
            return {"intersection": None, "difference": a, "union": a or b}[op]
        return _clean(fn(a, b, grid_size=GRID))


# ----------------------------------------------------------------------------- the map pieces
_url_lock = threading.Lock()
_url: dict = {"t": 0.0, "tiles": None}
_http: httpx.Client | None = None


def _client() -> httpx.Client:
    global _http
    with _url_lock:
        if _http is None:
            _http = httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        return _http


def _tiles_url() -> str:
    """OpenFreeMap's address for the pieces of its current planet build (asked once a day)."""
    with _url_lock:
        if _url["tiles"] and time.time() - _url["t"] < 86400:
            return _url["tiles"]
    r = _client().get(ONLINE)
    r.raise_for_status()
    t = r.json()["tiles"][0]
    with _url_lock:
        _url.update(t=time.time(), tiles=t)
    return t


def _cache(z: int, x: int, y: int) -> Path:
    return local.home() / "basemap" / "derived" / "landuse-mvt" / str(z) / str(x) / f"{y}.pbf"


def fetch_tile(z: int, x: int, y: int) -> bytes | None:
    """A map detail piece: the copy kept here (up to KEEP_DAYS old), else from OpenFreeMap."""
    p = _cache(z, x, y)
    if p.is_file() and time.time() - p.stat().st_mtime < KEEP_DAYS * 86400:
        return p.read_bytes()
    r = _client().get(_tiles_url().replace("{z}", str(z)).replace("{x}", str(x)).replace("{y}", str(y)))
    if r.status_code in (204, 404):
        data = b""
    else:
        r.raise_for_status()
        data = r.content
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return data


Fetch = Callable[[int, int, int], "bytes | None"]


def read_pieces(area, z: int, fetch: Fetch | None = None, progress: Callable[..., None] | None = None) -> dict:
    """Every land use area and the water in an area (a Web Mercator shapely geometry) from the map pieces
    at zoom z: {"kinds": {kind: [(geom, class, name)]}, "water": [geom], "pieces", "missing"}."""
    from shapely.geometry import box as sbox

    fetch = fetch or fetch_tile
    todo = pieces_for(area, z)
    kinds: dict[str, list] = {k: [] for k in lu.KINDS}
    water: list = []
    missing = 0
    want = set(lu.SOURCE_LAYERS) | {"water"}

    def one(xy):
        x, y = xy
        tb = sbox(*tile_box(z, x, y))
        if not area.intersects(tb):
            return None
        try:
            data = fetch(z, x, y)
        except Exception as exc:  # noqa: BLE001 - counted as missing, said on the page
            log.info("landuse: piece %s/%s/%s: %s", z, x, y, exc)
            return "missing"
        if data is None:
            return "missing"
        if not data:
            return (x, y, {}, tb)
        try:
            return (x, y, decode(data, want), tb)
        except (ValueError, IndexError, OSError) as exc:
            log.info("landuse: piece %s/%s/%s unreadable: %s", z, x, y, exc)
            return "missing"

    done = 0
    with ThreadPoolExecutor(WORKERS) as pool:
        for got in pool.map(one, todo):
            done += 1
            if progress and (done % 5 == 0 or done == len(todo)):
                progress(done, len(todo), "map pieces read")
            if got is None:
                continue
            if got == "missing":
                missing += 1
                continue
            x, y, layers, tb = got
            clip = _overlay("intersection", area, tb)
            if clip is None:
                continue
            for name, feats in layers.items():
                for f in feats:
                    g = polygons(f, z, x, y)
                    if g is None:
                        continue
                    g = _overlay("intersection", g, clip)
                    if g is None or g.area <= 0:
                        continue
                    if name == "water":
                        water.append(g)
                        continue
                    k = lu.kind_of(f["props"])
                    if k:
                        nm = f["props"].get("name:en") or f["props"].get("name_en") or f["props"].get("name")
                        kinds[k].append((g, lu.class_of(f["props"]), nm if isinstance(nm, str) and nm else None))
    return {"kinds": kinds, "water": water, "pieces": len(todo), "missing": missing}


def _union(geoms):
    import shapely

    if not geoms:
        return None
    try:
        u = shapely.union_all(geoms)
    except shapely.errors.GEOSException:
        u = shapely.union_all([c for g in geoms if (c := _clean(g)) is not None], grid_size=GRID)
    return _clean(u)


def tally(area, got: dict, biggest: int = 5) -> dict:
    """Areas per kind (each in full, and once where kinds overlap), counts, biggest named areas and the tags behind."""
    from shapely.strtree import STRtree

    area_km2 = true_km2(area)
    water = _union(got["water"])
    water_km2 = true_km2(water)
    land_km2 = max(area_km2 - water_km2, 0.0)
    claimed = None
    out = []
    unions = {}
    for k, (label, colour, _) in lu.KINDS.items():
        pieces = got["kinds"][k]
        u = _union([g for g, _, _ in pieces])
        unions[k] = u
        full = true_km2(u)
        if u is None:
            once = 0.0
        else:
            rest = u if claimed is None else _overlay("difference", u, claimed)
            once = true_km2(rest)
            claimed = u if claimed is None else _overlay("union", claimed, u)
        made: dict[str, float] = {}
        for g, c, _ in pieces:
            made[c or "other"] = made.get(c or "other", 0.0) + true_km2(g)
        parts = [] if u is None else list(getattr(u, "geoms", [u]))
        named = [(g, nm) for g, _, nm in pieces if nm]
        tree = STRtree([g for g, _ in named]) if named else None
        top = []
        for p in sorted(parts, key=lambda p: -p.area)[:biggest]:
            nm = None
            if tree is not None:
                best = 0.0
                for i in tree.query(p):
                    ov = true_km2(_overlay("intersection", named[i][0], p))
                    if ov > best:
                        best, nm = ov, named[i][1]
            lon, lat = unmerc(p.representative_point().x, p.representative_point().y)
            top.append({"name": nm, "km2": round(true_km2(p), 4), "lon": round(lon, 5), "lat": round(lat, 5)})
        out.append({"id": k, "label": label, "colour": colour, "km2": round(full, 4), "once_km2": round(once, 4),
                    "count": len(parts), "made_of": {c: round(v, 4) for c, v in sorted(made.items(), key=lambda kv: -kv[1])},
                    "biggest": top})
    mapped = true_km2(claimed)
    return {"area_km2": round(area_km2, 3), "water_km2": round(water_km2, 3), "land_km2": round(land_km2, 3),
            "mapped_km2": round(mapped, 3), "kinds": out, "_unions": unions}


# ----------------------------------------------------------------------------- satellite (Esri 10 m, ESA 300 m)
def sat_grid(box, year: int, src: str = "lc10", most: int = SAT_TILES, progress=None):
    """The land cover kinds over a box for one year: (kinds array H x W of index into SAT_KINDS or -1,
    (minx, maxy, px) Web Mercator origin and pixel size, mask inside the box), or None when no picture could be had."""
    import numpy as np

    top = 13 if src == "lc10" else 9
    z = zoom_for(box, most, 2, top) or 2
    sq = tiles_for(box, z)
    xs = sorted({x for x, _ in sq})
    ys = sorted({y for _, y in sq})
    if not xs:
        return None
    if max(xs) - min(xs) + 1 != len(xs):  # across the date line: left half only
        xs = [x for x in xs if x >= xs[0]]
    H, W = len(ys) * 256, len(xs) * 256
    grid = np.full((H, W), -1, dtype=np.int16)
    got = 0
    n = 0
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            if progress:
                progress(n, len(xs) * len(ys), f"satellite pieces read ({year})")
            n += 1
            t = tiles.tile(src, z, x, y, str(year))
            if not t:
                continue
            try:
                k = spotting.kinds_of(src, t[0])
            except (spotting.Unreadable, OSError, ValueError):
                continue
            if k.shape != (256, 256):
                from PIL import Image

                k = np.asarray(Image.fromarray((k + 1).astype(np.uint8)).resize((256, 256), Image.NEAREST), dtype=np.int16) - 1
            grid[j * 256:(j + 1) * 256, i * 256:(i + 1) * 256] = k
            got += 1
    if not got:
        return None
    minx, _, _, maxy = tile_box(z, xs[0], ys[0])
    px = 2 * HALF / 2 ** z / 256
    mask = _mask(box_geom(box), (minx, maxy, px), (H, W))
    return grid, (minx, maxy, px), mask


def _mask(geom, origin, shape, fine: int = 1):
    """A boolean array of the pixels inside a Web Mercator geometry (holes left out). With fine > 1 each
    pixel is drawn as fine x fine smaller ones and counts when at least half of them are inside, which
    keeps areas true (drawn straight, a pixel on the outline counts whole)."""
    import numpy as np
    from PIL import Image, ImageDraw

    minx, maxy, px = origin
    H, W = shape
    if fine > 1:
        m = _mask(geom, (minx, maxy, px / fine), (H * fine, W * fine))
        return m.reshape(H, fine, W, fine).mean(axis=(1, 3)) >= 0.5
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    if geom is not None and not geom.is_empty:
        for p in getattr(geom, "geoms", [geom]):
            if p.is_empty or not hasattr(p, "exterior"):
                continue
            to = lambda cs: [((cx - minx) / px, (maxy - cy) / px) for cx, cy in cs]  # noqa: E731
            if len(p.exterior.coords) >= 3:
                d.polygon(to(p.exterior.coords), fill=1)
                for h in p.interiors:
                    d.polygon(to(h.coords), fill=0)
    return np.asarray(img, dtype=bool)


def _pixel_km2(origin, H: int):
    """Each row's pixel area on the ground (km²)."""
    import numpy as np

    minx, maxy, px = origin
    ys = maxy - (np.arange(H) + 0.5) * px
    lat = np.degrees(2 * np.arctan(np.exp(ys / R)) - np.pi / 2)
    return (px ** 2) * np.cos(np.radians(lat)) ** 2 / 1e6


def sat_counts(grid, origin, mask) -> dict[str, float]:
    import numpy as np

    rows = _pixel_km2(origin, grid.shape[0])[:, None] * np.ones((1, grid.shape[1]))
    out = {}
    for i, k in enumerate(SAT_KINDS):
        sel = mask & (grid == i)
        if sel.any():
            out[k] = float(rows[sel].sum())
    return out


# ----------------------------------------------------------------------------- background work
class _Jobs:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state: dict[str, dict] = {}


_JOBS = _Jobs()


def _folder() -> Path:
    return local.home() / "live" / "landuse"


def _key(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:20]


def _run(key: str, path: Path, work: Callable[..., dict], max_age_days: float = KEEP_DAYS) -> dict:
    """The kept answer at path if fresh; else starts work in the background (once) and says how far it has got.
    A work that takes `early` may hand over a first answer (the table) while it goes on (the satellite step):
    that answer is served as done, with "more": true, until the whole one is kept."""
    if path.is_file() and time.time() - path.stat().st_mtime < max_age_days * 86400:
        try:
            return {"state": "done", **json.loads(path.read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            pass
    with _JOBS.lock:
        st = _JOBS.state.get(key)
        if st and st.get("early") is not None:
            step = st.get("step") or ""
            if st.get("of"):
                step = f"{st['done']} of {st['of']} {step}"
            return {"state": "done", **st["early"], "more": True, "step": step}
        if st and (st["state"] == "working" or time.time() - st.get("at", 0) < 60):
            return {**st}
        _JOBS.state[key] = {"state": "working", "done": 0, "of": 0, "at": time.time()}

    def go() -> None:
        def prog(i: int, of: int, step: str = "map pieces read") -> None:
            with _JOBS.lock:
                early = (_JOBS.state.get(key) or {}).get("early")
                _JOBS.state[key] = {"state": "working", "done": i, "of": of, "step": step, "at": time.time(), "early": early}

        def early(out: dict) -> None:
            with _JOBS.lock:
                _JOBS.state[key] = {**(_JOBS.state.get(key) or {}), "early": out, "at": time.time()}
        try:
            out = work(prog, early) if _takes_early(work) else work(prog)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(out), encoding="utf-8")
            with _JOBS.lock:
                _JOBS.state.pop(key, None)
        except Exception as exc:  # noqa: BLE001 - said on the page
            log.warning("landuse: %s", exc)
            with _JOBS.lock:
                _JOBS.state[key] = {"state": "failed", "error": str(exc), "at": time.time()}

    threading.Thread(target=go, daemon=True, name="landuse").start()
    with _JOBS.lock:
        return {**_JOBS.state.get(key, {"state": "working", "done": 0, "of": 0})}


def _takes_early(work) -> bool:
    import inspect

    try:
        return len(inspect.signature(work).parameters) >= 2
    except (TypeError, ValueError):
        return False


def parse_box(box: str) -> tuple[float, float, float, float]:
    w, s, e, n = (float(v) for v in box.split(","))
    if not (-540 <= w <= 540 and -540 <= e <= 540 and -90 <= s < n <= 90):
        raise ValueError("box is west,south,east,north")
    w, e = ((w + 180) % 360) - 180, ((e + 180) % 360) - 180
    if e <= w:  # across the date line: the larger side
        e = 180.0 if 180 - w >= e + 180 else e
        w = w if e == 180.0 else -180.0
    return round(w, 4), round(max(s, -85.0), 4), round(e, 4), round(min(n, 85.0), 4)


# ----------------------------------------------------------------------------- Now
def work_view(box, fetch: Fetch | None = None, progress=None, sat: bool = True, early=None) -> dict:
    z = zoom_for(box, MAX_TILES)
    if z is None:
        raise ValueError("too_big")
    area = box_geom(box)
    got = read_pieces(area, z, fetch, progress)
    if got["missing"] == got["pieces"] and got["pieces"]:
        raise RuntimeError("the map detail (tiles.openfreemap.org) could not be reached")
    if progress:
        progress(0, 0, "adding up the areas")
    t = tally(area, got)
    unions = t.pop("_unions")
    out = {"box": list(box), "zoom": z, "pieces": got["pieces"], "missing": got["missing"], **t,
           "worked_out": datetime.now(UTC).isoformat(timespec="seconds"),
           "attribution": "Land use: OpenStreetMap contributors (ODbL), via OpenFreeMap's map detail; worked out here"}
    if sat and early:
        early({**out, "satellite": None})
    if sat:
        try:
            out["satellite"] = satellite_now(box, unions, progress=progress)
        except Exception as exc:  # noqa: BLE001 - the table stands without the satellite bar
            log.info("landuse: satellite: %s", exc)
            out["satellite"] = None
    return out


def satellite_now(box, unions: dict, year: int = 2025, progress=None, masks=None) -> dict | None:
    """Esri's newest land cover over the view, and inside each kind's areas (`masks(origin, shape)` gives
    each kind's pixels instead of drawing `unions`, for the ready-made squares)."""
    got = sat_grid(box, year, progress=progress)
    if got is None:
        got = sat_grid(box, year - 1, progress=progress)
        year -= 1
    if got is None:
        return None
    grid, origin, mask = got
    whole = sat_counts(grid, origin, mask)
    inside = {}
    drawn = masks(origin, grid.shape) if masks else {k: _mask(u, origin, grid.shape) for k, u in unions.items() if u is not None}
    for k, m in drawn.items():
        m = m & mask
        if m.sum() < 4:
            continue
        inside[k] = {c: round(v, 4) for c, v in sat_counts(grid, origin, m).items()}
    return {"year": year, "whole": {c: round(v, 4) for c, v in whole.items()}, "inside": inside,
            "labels": SAT_LABELS, "attribution": TIME_SOURCES["lc10"]}


def view(box: tuple[float, float, float, float]) -> dict:
    z = zoom_for(box, MAX_TILES)
    if z is None:
        return {"state": "too_big", "error": "The map shows too wide an area to count piece by piece. Zoom in, or pick "
                "'Selected places' to see a region's or country's totals."}
    from worldmodel_api import landuse_ready as ready

    if z <= ready.ZOOM and ready.covers(box) and ready.ready():
        built = ready.status().get("built") or ""
        key = _key("ready", built, *box)
        return _run(key, _folder() / "view" / f"{key}.json", lambda prog, early: work_ready(box, progress=prog, early=early))
    key = _key("view", *box)
    return _run(key, _folder() / "view" / f"{key}.json", lambda prog, early: work_view(box, progress=prog, early=early))


def work_ready(box, progress=None, early=None) -> dict:
    """A New Zealand view from the ready-made squares; the satellite bar follows as for a live view."""
    from worldmodel_api import landuse_ready as ready

    if progress:
        progress(0, 0, "adding up the ready-made squares")
    out = ready.view(box)
    bits = out.pop("_bits")
    if early:
        early({**out, "satellite": None})
    try:
        out["satellite"] = satellite_now(box, {}, progress=progress, masks=lambda o, sh: ready.masks_on(bits, o, sh))
    except Exception as exc:  # noqa: BLE001 - the table stands without the satellite bar
        log.info("landuse: satellite: %s", exc)
        out["satellite"] = None
    return out


# ----------------------------------------------------------------------------- Compare (region and country totals)
_shapes: list = []


def _countries() -> list[tuple[str, str, object]]:
    """(iso3, name, outline in longitude and latitude) for every country, read once."""
    from shapely.geometry import shape

    from worldmodel_api.basemap import SHAPES

    if not _shapes:
        for f in json.loads(SHAPES.read_text(encoding="utf-8"))["features"]:
            if f.get("geometry"):
                g = shape(f["geometry"])
                _shapes.append((f["properties"]["iso3"], f["properties"]["name"], g if g.is_valid else g.buffer(0)))
    return _shapes


def _country_shape(iso3: str):
    import shapely

    for code, _name, g in _countries():
        if code == iso3:
            return shapely.transform(g, _to_merc)
    return None


def _to_merc(xy):
    import numpy as np

    xy = np.asarray(xy, dtype=float)
    lon = xy[:, 0]
    lat = np.clip(xy[:, 1], -85.0, 85.0)
    return np.column_stack([R * np.radians(lon), R * np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))])


def where(q: Q, lon: float, lat: float) -> dict:
    """The country (and region, where held) at a place: {"country": (iso3, name), "region": (id, name) or None}."""
    from shapely.geometry import Point, shape

    from worldmodel_api import regions

    pt = Point(lon, lat)
    country = None
    for code, name, g in _countries():
        if g.contains(pt):
            country = (code, name)
            break
    region = None
    if country:
        try:
            for f in regions.shapes(q, country[0])["features"]:
                if f.get("geometry") and shape(f["geometry"]).contains(pt):
                    region = (f["properties"]["id"], f["properties"]["name"])
                    break
        except Exception:  # noqa: BLE001 - no regions held
            region = None
    return {"country": country, "region": region}


def work_totals(q: Q | None, iso3: str, fetch: Fetch | None = None, progress=None, regions_fc: dict | None = None) -> dict:
    """A country's land use totals and each of its regions', from its map pieces at the closest zoom that keeps
    to WIDE_TILES pieces (counted once where kinds overlap)."""
    import shapely
    from shapely.geometry import shape

    shp = _country_shape(iso3)
    if shp is None:
        raise ValueError(f"no outline for {iso3}")
    z = next((z for z in range(10, 4, -1) if len(pieces_for(shp, z)) <= WIDE_TILES), 5)
    got = read_pieces(shp, z, fetch, progress)
    t = tally(shp, got, biggest=0)
    t.pop("_unions")
    out = {"iso3": iso3, "zoom": z, "country": _shares(t), "regions": {},
           "worked_out": datetime.now(UTC).isoformat(timespec="seconds")}
    if regions_fc is None and q is not None:
        from worldmodel_api import regions

        try:
            regions_fc = regions.shapes(q, iso3)
        except Exception:  # noqa: BLE001
            regions_fc = None
    for f in (regions_fc or {}).get("features", []):
        if not f.get("geometry"):
            continue
        rg = _clean(shapely.transform(shape(f["geometry"]), _to_merc))
        if rg is None:
            continue
        sub = {"kinds": {k: [(p, c, None) for g, c, _ in v if g.intersects(rg) and (p := _overlay("intersection", g, rg))]
                         for k, v in got["kinds"].items()},
               "water": [p for g in got["water"] if g.intersects(rg) and (p := _overlay("intersection", g, rg))]}
        sub["kinds"] = {k: [p for p in v if not p[0].is_empty] for k, v in sub["kinds"].items()}
        rt = tally(rg, sub, biggest=0)
        rt.pop("_unions")
        out["regions"][f["properties"]["id"]] = {"name": f["properties"]["name"], **_shares(rt)}
    return out


def _shares(t: dict) -> dict:
    land = t["land_km2"] or 1.0
    return {"land_km2": t["land_km2"], "mapped_km2": t["mapped_km2"],
            "share": {k["id"]: round(k["once_km2"] / land * 100, 4) for k in t["kinds"]},
            "share_full": {k["id"]: round(k["km2"] / land * 100, 4) for k in t["kinds"]}}


def compare(q: Q, lon: float, lat: float) -> dict:
    """The region's and country's totals for the place at the view's middle (worked out in the background)."""
    w = where(q, lon, lat)
    if not w["country"]:
        return {"state": "none", "note": "The middle of the view is not in a country (sea)."}
    iso3, cname = w["country"]
    key = _key("totals", iso3)
    st = _run(key, _folder() / "totals" / f"{iso3}.json", lambda prog: work_totals(q, iso3, progress=prog))
    st["country_name"] = cname
    st["region"] = {"id": w["region"][0], "name": w["region"][1]} if w["region"] else None
    if st.get("state") == "done":
        st["region_totals"] = st.get("regions", {}).get(w["region"][0]) if w["region"] else None
        st.pop("regions", None)
    return st


# ----------------------------------------------------------------------------- Over time
def lcdb_box(q: Q, box) -> dict:
    """LCDB groups (km²) in a box for every survey year held, and the biggest swaps between the first and last."""
    import numpy as np
    from PIL import Image, ImageDraw

    rows = q("SELECT DISTINCT year FROM land_grids WHERE grid = ? ORDER BY year", [lu.LCDB_GRID])
    years = [r["year"] for r in rows]
    if not years:
        return {"years": [], "note": "The NZ Land Cover Database is not loaded: save it in var\\manual\\nz_lcdb and run load.bat nz_lcdb."}
    w, s, e, n = box
    ring = []
    for i in range(21):  # the box's edges, densified, in NZTM
        ring.append(lu.lonlat_to_nztm(w + (e - w) * i / 20, n))
    for i in range(21):
        ring.append(lu.lonlat_to_nztm(e, n - (n - s) * i / 20))
    for i in range(21):
        ring.append(lu.lonlat_to_nztm(e - (e - w) * i / 20, s))
    for i in range(21):
        ring.append(lu.lonlat_to_nztm(w, s + (n - s) * i / 20))
    cols = [(x - lu.LCDB_X0) / lu.LCDB_CELL for x, _ in ring]
    rws = [(lu.LCDB_Y1 - y) / lu.LCDB_CELL for _, y in ring]
    c0, c1 = max(0, int(min(cols))), min(lu.LCDB_WIDTH, int(math.ceil(max(cols))) + 1)
    r0, r1 = max(0, int(min(rws))), min(lu.LCDB_HEIGHT, int(math.ceil(max(rws))) + 1)
    if c0 >= c1 or r0 >= r1:
        return {"years": [], "note": "The view is outside New Zealand's Land Cover Database."}
    img = Image.new("L", (c1 - c0, r1 - r0), 0)
    ImageDraw.Draw(img).polygon([(c - c0, r - r0) for c, r in zip(cols, rws)], fill=1)
    inside = np.asarray(img, dtype=bool)
    b0, b1 = r0 // lu.LCDB_BAND_ROWS, (r1 - 1) // lu.LCDB_BAND_ROWS
    cell_km2 = (lu.LCDB_CELL / 1000) ** 2
    groups = list(lu.LCDB_GROUPS)
    lut = np.full(256, -1, dtype=np.int16)
    for c, g in lu.LCDB_GROUP_OF.items():
        lut[c] = groups.index(g)
    per_year: dict[int, np.ndarray] = {}
    for y in years:
        got = q("SELECT band, data FROM land_grids WHERE grid = ? AND year = ? AND band BETWEEN ? AND ?", [lu.LCDB_GRID, y, b0, b1])
        full = np.zeros(((b1 - b0 + 1) * lu.LCDB_BAND_ROWS, lu.LCDB_WIDTH), dtype=np.uint8)
        for r in got:
            part = np.frombuffer(zlib.decompress(r["data"]), dtype=np.uint8).reshape(-1, lu.LCDB_WIDTH)
            off = (r["band"] - b0) * lu.LCDB_BAND_ROWS
            full[off:off + part.shape[0]] = part
        top = r0 - b0 * lu.LCDB_BAND_ROWS
        per_year[y] = full[top:top + (r1 - r0), c0:c1]
    series = {g: [] for g in groups}
    for y in years:
        gi = lut[per_year[y]]
        for i, g in enumerate(groups):
            series[g].append(round(float(((gi == i) & inside).sum()) * cell_km2, 3))
    swaps = []
    if len(years) > 1:
        a, b = lut[per_year[years[0]]], lut[per_year[years[-1]]]
        moved = inside & (a >= 0) & (b >= 0) & (a != b)
        if moved.any():
            pair = a[moved].astype(np.int32) * 64 + b[moved].astype(np.int32)
            rr, cc = np.nonzero(moved)
            vals, counts = np.unique(pair, return_counts=True)
            for v, cnt in sorted(zip(vals.tolist(), counts.tolist()), key=lambda t: -t[1])[:8]:
                sel = pair == v
                ex, ny = lu.LCDB_X0 + (c0 + cc[sel].mean() + 0.5) * lu.LCDB_CELL, lu.LCDB_Y1 - (r0 + rr[sel].mean() + 0.5) * lu.LCDB_CELL
                lon, lat = lu.nztm_to_lonlat(ex, ny)
                swaps.append({"from": groups[v // 64], "to": groups[v % 64], "km2": round(cnt * cell_km2, 2),
                              "lon": round(lon, 4), "lat": round(lat, 4)})
    return {"years": years, "unit": "km2",
            "rows": [{"id": g, "label": lu.LCDB_GROUPS[g][0], "colour": lu.LCDB_GROUPS[g][1], "values": series[g]}
                     for g in groups if any(series[g])],
            "swaps": swaps, "labels": {g: lu.LCDB_GROUPS[g][0] for g in groups}}


def sat_years(box, src: str, progress=None) -> dict:
    years = list(range(2017, 2026)) if src == "lc10" else CCI_YEARS
    series: dict[str, list] = {k: [] for k in SAT_KINDS}
    held = []
    for i, y in enumerate(years):
        if progress:
            progress(i, len(years), "satellite years read")
        got = sat_grid(box, y, src)
        if got is None:
            continue
        held.append(y)
        c = sat_counts(*got)
        for k in SAT_KINDS:
            series[k].append(round(c.get(k, 0.0), 3))
    if not held:
        raise RuntimeError("no land cover pictures could be read for this area (is the map service reachable? Settings > Maps)")
    return {"years": held, "unit": "km2",
            "rows": [{"id": k, "label": SAT_LABELS[k][0], "colour": SAT_LABELS[k][1], "values": v} for k, v in series.items() if any(v)]}


def osm_history(box, post=None) -> dict:
    """How much of each kind people had drawn in OpenStreetMap at the start of every other year (ohsome)."""
    post = post or (lambda data: _client().post(OHSOME, data=data, timeout=120).json())
    w, s, e, n = box
    by_key: dict[str, list[str]] = {}
    for _k, (key, vals) in lu.OSM_HISTORY.items():
        by_key.setdefault(key, []).extend(vals)
    times = ",".join(f"{y}-01-01" for y in OSM_YEARS[:-1]) + f",{datetime.now(UTC).date().isoformat()}"
    tag_kind = {f"{key}={v}": k for k, (key, vals) in lu.OSM_HISTORY.items() for v in vals}
    series: dict[str, list[float]] = {}
    for key, vals in by_key.items():
        body = post({"bboxes": f"{w},{s},{e},{n}", "time": times, "filter": f"{key}=* and geometry:polygon",
                     "groupByKey": key, "groupByValues": ",".join(vals)})
        for grp in body.get("groupByResult") or []:
            k = tag_kind.get(grp.get("groupByObject"))
            if not k:
                continue
            k = "forest" if k == "wood" else k
            vals_ = [float(r.get("value") or 0) / 1e6 for r in grp.get("result") or []]
            cur = series.setdefault(k, [0.0] * len(vals_))
            series[k] = [a + b for a, b in zip(cur, vals_)] if len(cur) == len(vals_) else vals_
    years = OSM_YEARS[:len(next(iter(series.values()), []))] if series else []
    return {"years": years, "unit": "km2",
            "rows": [{"id": k, "label": lu.KINDS[k][0], "colour": lu.KINDS[k][1], "values": [round(v, 3) for v in series[k]]}
                     for k in lu.KINDS if k in series and any(series[k])]}


def over_time(q: Q, box, src: str) -> dict:
    if src == "lcdb":
        try:
            return {"state": "done", "source": src, "about": TIME_SOURCES[src], **lcdb_box(q, box)}
        except Exception as exc:  # noqa: BLE001 - no table before 1.22.0
            return {"state": "done", "source": src, "about": TIME_SOURCES[src], "years": [],
                    "note": f"The NZ Land Cover Database is not loaded ({type(exc).__name__})."}
    if src in ("lc10", "lcyears"):
        if zoom_for(box, SAT_TILES, 2, 13 if src == "lc10" else 9) is None:
            return {"state": "too_big", "error": "Zoom in to see change over time."}
        key = _key("time", src, *box)
        st = _run(key, _folder() / "time" / f"{key}.json", lambda prog: sat_years(box, src, prog), max_age_days=180)
    elif src == "osm":
        key = _key("osm", *box)
        st = _run(key, _folder() / "time" / f"{key}.json", lambda prog: osm_history(box))
    else:
        raise ValueError("src is lcdb, lc10, lcyears or osm")
    st["source"], st["about"] = src, TIME_SOURCES[src]
    return st


def totals(q: Q, entity: str) -> dict:
    """A country's or region's land use shares (for 'Selected places'), worked out with its country's totals."""
    iso3, region = entity, None
    if not (len(entity) == 3 and entity.isalpha() and entity.isupper()):
        try:
            got = q("SELECT parent_id FROM subdivisions WHERE entity_id = ?", [entity])
        except Exception:  # noqa: BLE001 - no regions table
            got = []
        if not got:
            return {"state": "none", "note": f"No land use totals for {entity}: pick a country or one of its regions."}
        iso3, region = got[0]["parent_id"], entity
    if _country_shape(iso3) is None:
        return {"state": "none", "note": f"No outline for {iso3}."}
    key = _key("totals", iso3)
    st = _run(key, _folder() / "totals" / f"{iso3}.json", lambda prog: work_totals(q, iso3, progress=prog))
    if st.get("state") != "done":
        return st
    part = st["country"] if region is None else st.get("regions", {}).get(region)
    if part is None:
        return {"state": "none", "note": f"{entity} is not among {iso3}'s regions held."}
    return {"state": "done", "entity": entity, "iso3": iso3, "zoom": st.get("zoom"), "worked_out": st.get("worked_out"), **part}
