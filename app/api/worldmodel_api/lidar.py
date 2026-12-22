"""New Zealand laser (LiDAR) surveys read for zones, ready-made city places and map layers.

LINZ keeps every publicly funded survey as 1 m bare-ground (DEM) and top-surface (DSM) grids, cloud-optimised GeoTIFFs
in 10 km squares on its public AWS store (worldmodel_contract.lidar). This module:

  index      reads LINZ's catalogue (about 230 survey grids) once a month into <data folder>/basemap/lidar/index.json;
             each survey's list of squares is read the first time it is needed (items/, kept).
  work_out   for a zone or a ready-made place: reads every survey that covers it at the finest grid that stays under
             about 9 million cells (1 m for a small zone, 4 m for 150 km²), and keeps per survey the heights (heights.npz),
             figures and pictures (tree height, shaded ground, steepness, low ground, buildings); then between each survey
             and the next (and first to last): trees cut and grown, ground that fell or rose with the patches listed, new
             buildings, and the whole area moving. Kept in <zone folder>/lidar/ or <data folder>/lidar/places/<id>/,
             answered as lidar.json.
  tiles      map tiles cut from the same files as you look (tree height, shaded ground, tree change, ground change),
             kept in <data folder>/basemap/lidar/tiles.
  coverage   every survey's outline (LINZ's capture areas) for the "what's available" map layer and list.

Findings say "possible": a laser survey sees heights, not causes.
"""

from __future__ import annotations

import io
import itertools
import json
import logging
import math
import os
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from worldmodel_api import procs
from worldmodel_contract import lidar as L
from worldmodel_contract import local

log = logging.getLogger(__name__)

UA = {"User-Agent": "worldmodel (personal research tool)"}
INDEX_DAYS = 30
WORKERS = 16
PICTURE_SIDE = 1600       # pictures kept at most this many pixels a side
TILE_MINZOOM, TILE_MAXZOOM = 12, 18
Get = Callable[[str], object]

_lock = threading.Lock()
_state: dict = {"index": None, "state": "idle", "error": None, "tried": 0.0}
_jobs: dict[str, dict] = {}      # "<kind>:<id>" -> {"state", "step", "done", "total", "error", "started"}
_queue: list[tuple[str, str]] = []
_worker: threading.Thread | None = None


# ============================================================================= where things are kept
def folder() -> Path:
    return local.home() / "basemap" / "lidar"


def _index_file() -> Path:
    return folder() / "index.json"


def places_dir() -> Path:
    return local.home() / "lidar" / "places"


def _read(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


_client = None


def _get(url: str):
    """One connection pool for all of LINZ's small files: a survey's list alone is one file per square, up to
    hundreds, and a client each would set up its own secure connection every time."""
    global _client
    import httpx

    with _lock:
        if _client is None:
            _client = httpx.Client(timeout=40, headers=UA, follow_redirects=True)
    return _client.get(url)


def _json(url: str, get: Get) -> dict:
    r = get(url)
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"LINZ's elevation store answered {getattr(r, 'status_code', '?')} for {url.removeprefix(L.ROOT)}")
    return r.json()


# ============================================================================= the catalogue
def _clean_title(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\s*1m\s*D[ES]M", "", t or "")).strip()


def read_index(get: Get | None = None, today: datetime | None = None) -> dict:
    """Every survey in LINZ's catalogue: {"checked", "surveys": {key: {...}}}."""
    get = get or _get
    cat = _json(L.CATALOG, get)
    wanted = []
    for ln in cat.get("links") or []:
        if ln.get("rel") != "child":
            continue
        m = L.COLLECTION_RE.match(ln.get("href", ""))
        if m and m["region"] not in L.LEFT_OUT_REGIONS:
            wanted.append((m["region"], m["survey"], m["kind"], ln["href"][2:]))

    def one(w):
        try:
            return w, _json(L.ROOT + w[3], get)
        except Exception as exc:  # noqa: BLE001 - one unreadable survey is left out
            log.info("lidar: %s: %s", w[3], exc)
            return w, None

    with ThreadPoolExecutor(WORKERS) as ex:
        got = list(ex.map(one, wanted))
    surveys: dict[str, dict] = {}
    for (region, survey, kind, href), c in got:
        if not c:
            continue
        key = L.survey_key(region, survey)
        iv = ((c.get("extent") or {}).get("temporal") or {}).get("interval") or [[None, None]]
        start, end = (iv[0] + [None, None])[:2]
        bb = (((c.get("extent") or {}).get("spatial") or {}).get("bbox") or [[None]])[0]
        sv = surveys.setdefault(key, {"key": key, "region": region, "survey": survey, "title": _clean_title(c.get("title", key)),
                                      "start": (start or "")[:10], "end": (end or start or "")[:10], "bbox": bb, "kinds": {},
                                      "who": [p["name"] for p in c.get("providers") or [] if "licensor" in (p.get("roles") or [])],
                                      "made_by": [p["name"] for p in c.get("providers") or [] if "producer" in (p.get("roles") or [])]})
        sv["kinds"][kind] = {"href": href, "updated": c.get("updated") or c.get("created")}
        if bb and len(bb) == 4 and sv.get("bbox"):
            sv["bbox"] = [min(sv["bbox"][0], bb[0]), min(sv["bbox"][1], bb[1]), max(sv["bbox"][2], bb[2]), max(sv["bbox"][3], bb[3])]
    for sv in surveys.values():
        sv["years"] = L.years_of(sv["start"], sv["end"])
        sv["mid"] = L.mid_year(sv["start"], sv["end"])
        sv["trees"] = "dsm" in sv["kinds"] and "dem" in sv["kinds"]
    return {"checked": (today or datetime.now(UTC)).isoformat(timespec="seconds"), "surveys": surveys}


def _save(p: Path, data) -> None:
    local.save_json(p, data)


def _work_index() -> None:
    try:
        idx = read_index()
        _save(_index_file(), idx)
        with _lock:
            _state.update(index=idx, state="done", error=None)
    except Exception as exc:  # noqa: BLE001 - shown on the page
        log.warning("lidar: could not read LINZ's catalogue: %s", exc)
        with _lock:
            _state.update(state="error", error=f"LINZ's list of laser surveys could not be read ({exc})")


def on() -> bool:
    return bool(local.load_settings().get("lidar_on", True))


def index(wait: float = 0) -> dict:
    """The catalogue as kept (empty at first), read again in the background once a month while lidar_on is on."""
    reader = procs.is_reader()  # the keeper reads the catalogue; a reader follows the kept file
    if reader:
        procs.follow(_state, _index_file())
    with _lock:
        if _state["index"] is None:
            _state["index"] = _read(_index_file()) or {}
        idx = _state["index"]
        checked = idx.get("checked")
        stale = not checked or datetime.now(UTC) - datetime.fromisoformat(checked) > timedelta(days=INDEX_DAYS)
        t = None
        if stale and not reader and _state["state"] != "running" and time.time() - _state["tried"] > 1800 and on():
            _state.update(state="running", tried=time.time())
            t = threading.Thread(target=_work_index, daemon=True, name="lidar-index")
            t.start()
    if t is not None and wait:
        t.join(wait)
    return _state["index"] or {}


def _hits(b, w: float, s: float, e: float, n: float) -> bool:
    return bool(b) and not (b[2] < w or b[0] > e or b[3] < s or b[1] > n)


def surveys_over(b, idx: dict | None = None) -> list[dict]:
    """Surveys whose box touches b (west, south, east, north), oldest first."""
    idx = index() if idx is None else idx
    rows = [sv for sv in (idx.get("surveys") or {}).values() if _hits(sv.get("bbox"), *b)]
    return sorted(rows, key=lambda r: (r["mid"], r["key"]))


def _items_file(sv: dict, kind: str) -> Path:
    return folder() / "items" / f"{sv['region']}__{sv['survey']}__{kind}.json"


_items: dict[str, tuple[str | None, list[list]]] = {}  # list file -> (LINZ's date for it, its squares), as last read
_item_locks: dict[str, threading.Lock] = {}


def items(sv: dict, kind: str, get: Get | None = None) -> list[list]:
    """[[file address, [west, south, east, north]], ...] of one survey grid's 10 km squares (read once, then kept).
    Every tile of a first look at a survey needs its list at the same moment: one reads it, the others wait. Each
    used to read the whole list itself, and those first tiles took up to three minutes."""
    k = sv["kinds"].get(kind)
    if not k:
        return []
    p = _items_file(sv, kind)
    with _lock:
        one_at_a_time = _item_locks.setdefault(str(p), threading.Lock())
    with one_at_a_time:
        kept = _items.get(str(p))
        if not kept or kept[0] != k.get("updated"):
            d = _read(p)
            if not d or d.get("updated") != k.get("updated"):
                d = _read_items(k, get or _get)
                _save(p, d)
            kept = _items[str(p)] = (d.get("updated"), d["items"])
        return kept[1]


def _read_items(k: dict, get: Get) -> dict:
    base = L.ROOT + k["href"].rsplit("/", 1)[0] + "/"
    col = _json(L.ROOT + k["href"], get)
    hrefs = [ln["href"][2:] for ln in col.get("links") or [] if ln.get("rel") == "item" and ln.get("href", "").startswith("./")]

    def one(h: str):
        try:
            it = _json(base + h, get)
            asset = next(iter((it.get("assets") or {}).values()), {}).get("href", "")
            return [base + asset.removeprefix("./"), it.get("bbox")] if asset and it.get("bbox") else None
        except Exception as exc:  # noqa: BLE001
            log.info("lidar: item %s: %s", h, exc)
            return None

    with ThreadPoolExecutor(WORKERS) as ex:
        rows = [r for r in ex.map(one, hrefs) if r]
    return {"updated": k.get("updated"), "items": rows}


def files_over(sv: dict, kind: str, b, get: Get | None = None) -> list[str]:
    return [u for u, bb in items(sv, kind, get) if _hits(bb, *b) and u.startswith(L.ROOT)]


# ============================================================================= reading heights
def gdal_env() -> dict:
    if not os.environ.get("CURL_CA_BUNDLE") and not os.environ.get("GDAL_CURL_CA_BUNDLE"):
        try:
            import certifi
            os.environ["GDAL_CURL_CA_BUNDLE"] = certifi.where()
        except ImportError:
            pass
    return {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.tiff", "GDAL_HTTP_MAX_RETRY": 3,
            "GDAL_HTTP_RETRY_DELAY": 1, "VSI_CACHE": True, "GDAL_CACHEMAX": 256, "GDAL_HTTP_MULTIRANGE": "YES",
            "CPL_VSIL_CURL_CACHE_SIZE": 128 * 2 ** 20, "AWS_NO_SIGN_REQUEST": "YES", "GDAL_HTTP_USERAGENT": UA["User-Agent"]}


class _Handles:
    """LINZ files left open between tiles. Opening one reads its header over the network, several round trips to
    Sydney, and the tiles of one view come from the same few files. An open file serves one thread at a time, so each
    is lent out and given back; two tiles reading the same file at once hold two."""

    def __init__(self, most: int = 48):
        self.most = most
        self.lock = threading.Lock()
        self.idle: list[tuple[str, object]] = []  # oldest first

    def take(self, url: str):
        import rasterio

        with self.lock:
            for i in range(len(self.idle) - 1, -1, -1):
                if self.idle[i][0] == url:
                    return self.idle.pop(i)[1]
        return rasterio.open("/vsicurl/" + url)

    def give(self, url: str, src) -> None:
        with self.lock:
            self.idle.append((url, src))
            old = [self.idle.pop(0) for _ in range(len(self.idle) - self.most)]
        for _, o in old:
            o.close()


HANDLES = _Handles()


def read_heights(urls: list[str], bounds, cell: float):
    """One grid (float32, NaN where nothing) over bounds (NZTM metres) at cell metres from the files, and how many failed."""
    import numpy as np
    import rasterio
    from rasterio.merge import merge
    from rasterio.enums import Resampling

    w = max(1, int(round((bounds[2] - bounds[0]) / cell)))
    h = max(1, int(round((bounds[3] - bounds[1]) / cell)))
    out = np.full((h, w), np.nan, np.float32)
    failed = 0
    with rasterio.Env(**gdal_env()):
        srcs, broken = [], False
        for u in urls:
            try:
                srcs.append((u, HANDLES.take(u)))
            except Exception as exc:  # noqa: BLE001 - that square stays empty
                log.info("lidar: could not open %s: %s", u.rsplit("/", 1)[-1], exc)
                failed += 1
        try:
            if srcs:
                a, _ = merge([s for _, s in srcs], bounds=bounds, res=cell, nodata=-9999.0, dtype="float32", resampling=Resampling.average)
                a = a[0][:h, :w]
                a = np.where((a <= -1000) | (a > 9000), np.nan, a).astype(np.float32)
                out[: a.shape[0], : a.shape[1]] = a
        except Exception as exc:  # noqa: BLE001
            log.info("lidar: could not read heights: %s", exc)
            failed += len(srcs)
            broken = True
        finally:
            for u, s in srcs:
                if broken:
                    s.close()  # opened afresh next time
                else:
                    HANDLES.give(u, s)
    return out, failed


def nztm_bounds(b, cell: float):
    from rasterio.warp import transform_bounds

    x0, y0, x1, y1 = transform_bounds("EPSG:4326", L.NZTM, *b, densify_pts=11)
    return (math.floor(x0 / cell) * cell, math.floor(y0 / cell) * cell, math.ceil(x1 / cell) * cell, math.ceil(y1 / cell) * cell)


def shape_mask(geom: dict, bounds, cell: float, shape):
    """True inside the place's outline, on the grid."""
    from rasterio.features import geometry_mask
    from rasterio.transform import from_origin
    from rasterio.warp import transform_geom

    g = transform_geom("EPSG:4326", L.NZTM, geom)
    return geometry_mask([g], out_shape=shape, transform=from_origin(bounds[0], bounds[3], cell, cell), invert=True)


# ============================================================================= sums on the grids (plain numpy, tested)
def slope_deg(dem, cell: float):
    import numpy as np

    gy, gx = np.gradient(dem, cell)
    return np.degrees(np.arctan(np.hypot(gx, gy))).astype(np.float32)


def aspect_deg(dsm, cell: float):
    """Which way the ground (or a roof) faces, degrees clockwise from north (0 north, 90 east)."""
    import numpy as np

    gy, gx = np.gradient(dsm, cell)   # rows run south, so -gy is the rise northwards
    return ((np.degrees(np.arctan2(-gx, gy)) + 360) % 360).astype(np.float32)


def hillshade(dem, cell: float):
    """Shading from four sun directions (so earthworks show whichever way they face), 0-255; NaN stays 0."""
    import numpy as np

    d = np.where(np.isnan(dem), np.nanmean(dem) if np.isfinite(dem).any() else 0, dem)
    gy, gx = np.gradient(d, cell)
    slope = np.arctan(np.hypot(gx, gy) * 1.5)
    asp = np.arctan2(-gx, gy)
    alt = math.radians(40)
    out = np.zeros(d.shape, np.float32)
    for az in (315, 45, 135, 225):
        a = math.radians(az)
        out += np.clip(np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(a - asp), 0, 1)
    out = out / 4
    return (np.clip(out * 1.25, 0, 1) * 255).astype(np.uint8)


def box_mean(a, r: int):
    """Mean over a (2r+1) square around each cell (edges use what is there), from running sums."""
    import numpy as np

    k = 2 * r + 1
    p = np.pad(a, r, mode="edge").astype(np.float64)
    c = np.cumsum(np.cumsum(p, 0), 1)
    c = np.pad(c, ((1, 0), (1, 0)))
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return (s / (k * k)).astype(np.float32)


def buildings_mask(chm, cell: float):
    """Likely buildings: 2.5 m or more above the ground with a smooth top (roofs are flat or even slopes, tree tops are
    rough). Only on grids of BUILDINGS_UP_TO_M or finer."""
    import numpy as np

    if cell > L.BUILDINGS_UP_TO_M:
        return np.zeros(chm.shape, bool)
    c = np.nan_to_num(chm, nan=0.0)
    m = box_mean(c, 1)
    sd = np.sqrt(np.maximum(box_mean(c * c, 1) - m * m, 0))
    lim = 0.5 + 0.25 * cell      # coarser cells mix roof edges in
    return (c >= 2.5) & (c <= 120) & (sd <= lim)


def components(mask, cell: float, min_m2: float, max_m2: float | None = None, most: int = 5000):
    """Joined areas of a True mask (8 neighbours): [(geometry in grid cells (shapely), area m²), ...], biggest first."""
    import numpy as np
    from rasterio import features
    from shapely.geometry import shape

    if not mask.any():
        return []
    m = mask.astype(np.uint8)
    out = []
    for g, v in features.shapes(m, mask=m.astype(bool), connectivity=8):
        if v != 1:
            continue
        sh = shape(g)
        a = sh.area * cell * cell
        if a >= min_m2 and (max_m2 is None or a <= max_m2):
            out.append((sh, a))
    out.sort(key=lambda t: -t[1])
    return out[:most]


def label(shapes_: list, shape):
    """A grid numbering each area 1..n (0 elsewhere)."""
    import numpy as np
    from rasterio import features

    if not shapes_:
        return np.zeros(shape, np.int32)
    return features.rasterize([(s, i + 1) for i, (s, _) in enumerate(shapes_)], out_shape=shape, fill=0, dtype="int32")


def hedges(trees, cell: float) -> dict:
    """Lines of trees: at most HEDGE_WIDE_M wide and HEDGE_LONG_M long or more."""
    km, n = 0.0, 0
    for sh, a in components(trees, cell, min_m2=L.HEDGE_LONG_M * 2, max_m2=200_000):
        r = sh.minimum_rotated_rectangle
        xs, ys = r.exterior.coords.xy
        sides = sorted({round(math.hypot(xs[i + 1] - xs[i], ys[i + 1] - ys[i]) * cell, 1) for i in range(4)})
        length = max(sides)
        width = a / max(length, 1e-6)
        if length >= L.HEDGE_LONG_M and width <= L.HEDGE_WIDE_M:
            km += length / 1000
            n += 1
    return {"count": n, "km": round(km, 2)}


def survey_figures(dem, chm, mask, cell: float, bld=None) -> dict:
    """What one survey shows inside the outline."""
    import numpy as np

    px_ha = cell * cell / 10_000
    ground = mask & np.isfinite(dem)
    n = int(ground.sum())
    out: dict = {"cover": round(n / max(int(mask.sum()), 1), 4), "ha": round(n * px_ha, 1)}
    if not n:
        return out
    d = dem[ground]
    out["ground"] = {"low_m": round(float(np.percentile(d, 1)), 1), "high_m": round(float(np.percentile(d, 99)), 1),
                     "middle_m": round(float(np.median(d)), 1)}
    sl = slope_deg(dem, cell)[ground]
    edges = [b[0] for b in L.SLOPE_BANDS] + [91]
    out["slope"] = {L.SLOPE_BANDS[i][1]: round(float(((sl >= edges[i]) & (sl < edges[i + 1])).mean()), 4) for i in range(len(L.SLOPE_BANDS))}
    out["slope_middle_deg"] = round(float(np.median(sl)), 1)
    out["low"] = {f"{x:g}": round(float((d <= x).mean()), 4) for x in L.LOW_BANDS}
    if chm is None:
        return out
    ok = ground & np.isfinite(chm)
    if not ok.any():
        return out
    c = chm[ok]
    b = bld[ok] if bld is not None else np.zeros(c.shape, bool)
    veg = c[~b]
    edges = [x[2] for x in L.BANDS] + [1e9]
    out["bands"] = {L.BANDS[i][0]: round(float(((c >= edges[i]) & (c < edges[i + 1]) & ~b).sum() / c.size), 4) for i in range(len(L.BANDS))}
    tall = veg[veg >= L.TREE_M]
    out["trees_share"] = round(float(tall.size / c.size), 4)
    out["trees_ha"] = round(tall.size * px_ha, 1)
    if tall.size:
        out["tree_height_m"] = round(float(tall.mean()), 1)
        out["tree_top_m"] = round(float(np.percentile(tall, 95)), 1)
    out["canopy_share"] = round(float((veg >= 2).sum() / c.size), 4)
    if bld is not None and cell <= L.BUILDINGS_UP_TO_M:
        bs = components(bld & ok, cell, min_m2=30, max_m2=50_000)
        if bs:
            lab = label(bs, bld.shape)
            hsum = np.bincount(lab.ravel(), weights=np.nan_to_num(chm).ravel(), minlength=len(bs) + 1)[1:]
            cnt = np.bincount(lab.ravel(), minlength=len(bs) + 1)[1:]
            hh = hsum / np.maximum(cnt, 1)
            out["buildings"] = {"count": len(bs), "ha": round(sum(a for _, a in bs) / 10_000, 2),
                                "volume_m3": round(float(hsum.sum() * cell * cell)), "middle_height_m": round(float(np.median(hh)), 1),
                                "over_10m": int((hh >= 10).sum()), "over_25m": int((hh >= 25).sum())}
        else:
            out["buildings"] = {"count": 0, "ha": 0.0, "volume_m3": 0, "middle_height_m": None, "over_10m": 0, "over_25m": 0}
        if cell <= L.ROOFS_UP_TO_M and bs:
            dsm = dem + np.nan_to_num(chm)
            asp, rs = aspect_deg(dsm, cell), slope_deg(dsm, cell)
            roof = bld & ok & (rs >= 10) & (rs <= 45)
            if roof.any():
                a = asp[roof]
                out["roofs"] = {"sloped_ha": round(float(roof.sum() * px_ha), 2),
                                "north": round(float(((a >= 315) | (a < 45)).mean()), 3), "east": round(float(((a >= 45) & (a < 135)).mean()), 3),
                                "south": round(float(((a >= 135) & (a < 225)).mean()), 3), "west": round(float(((a >= 225) & (a < 315)).mean()), 3)}
    trees = ok & (np.nan_to_num(chm) >= 3) & ~(bld if bld is not None else False)
    out["hedges"] = hedges(trees, cell)
    return out


def pair_figures(a: dict, b: dict, mask, cell: float, years: float) -> tuple[dict, list[dict], dict]:
    """Between two surveys (each {"dem", "chm" or None, "bld" or None}): figures, changed patches (grid shapes) and the
    grids the pictures need."""
    import numpy as np

    px_ha = cell * cell / 10_000
    both = mask & np.isfinite(a["dem"]) & np.isfinite(b["dem"])
    n = int(both.sum())
    out: dict = {"cover": round(n / max(int(mask.sum()), 1), 4), "years": round(years, 1)}
    grids: dict = {"both": both}
    if n < 100:
        return out, [], grids
    dz = (b["dem"] - a["dem"]).astype(np.float32)
    slope_a = slope_deg(a["dem"], cell)
    trees_ok = a.get("chm") is not None and b.get("chm") is not None
    ca = np.nan_to_num(a["chm"]) if trees_ok else None
    cb = np.nan_to_num(b["chm"]) if trees_ok else None
    stable = both & (slope_a < 20) & (np.abs(dz) < 2)
    if trees_ok:
        stable &= (ca < 0.5) & (cb < 0.5)
    offset = float(np.median(dz[stable])) if stable.sum() > 500 else 0.0
    out["offset_m"] = round(offset, 2)
    if abs(offset) >= 0.3:
        out["moved"] = (f"The whole area reads {abs(offset):.1f} m {'higher' if offset > 0 else 'lower'} in the later survey: an "
                        "earthquake moving the land, or the two surveys measured from different heights. Changes below are after "
                        "taking that off.")
    dz = dz - offset
    fell = both & (dz <= -L.CHANGE_M)
    rose = both & (dz >= L.CHANGE_M)
    out["fell_ha"] = round(float(fell.sum() * px_ha), 1)
    out["rose_ha"] = round(float(rose.sum() * px_ha), 1)
    out["fell_m3"] = round(float(-dz[fell].sum() * cell * cell))
    out["rose_m3"] = round(float(dz[rose].sum() * cell * cell))
    grids["dz"] = np.where(both, dz, np.nan)
    patches: list[dict] = []
    min_m2 = L.MIN_PATCH_HA * 10_000
    lost_any = None
    if trees_ok:  # where trees were cut the ground model under them changes too (logging tracks, landings, slash)
        lost_any = both & (ca >= L.TREE_M) & (cb < L.CLEARED_BELOW_M)
    for m, did_fall in ((fell, True), (rose, False)):
        shp = components(m, cell, min_m2=min_m2, most=L.MOST_PATCHES)
        if shp:
            lab = label(shp, m.shape)
            sl = np.bincount(lab.ravel(), weights=np.nan_to_num(slope_a).ravel(), minlength=len(shp) + 1)[1:]
            vol = np.bincount(lab.ravel(), weights=np.nan_to_num(dz).ravel(), minlength=len(shp) + 1)[1:]
            cnt = np.bincount(lab.ravel(), minlength=len(shp) + 1)[1:]
            cut = (np.bincount(lab.ravel(), weights=lost_any.ravel().astype(np.float64), minlength=len(shp) + 1)[1:]
                   if lost_any is not None else np.zeros(len(shp)))
            for i, (sh, area) in enumerate(shp):
                s_mean = float(sl[i] / max(cnt[i], 1))
                kind = "cut_ground" if cut[i] / max(cnt[i], 1) > 0.5 else L.patch_kind(did_fall, s_mean)
                patches.append({"kind": kind, "shape": sh, "ha": round(area / 10_000, 2),
                                "m3": round(abs(float(vol[i])) * cell * cell), "slope_deg": round(s_mean, 1),
                                "depth_m": round(abs(float(vol[i] / max(cnt[i], 1))), 1)})
    if trees_ok:
        okt = both & np.isfinite(a["chm"]) & np.isfinite(b["chm"])
        ba = a["bld"] if a.get("bld") is not None else np.zeros(okt.shape, bool)
        bb = b["bld"] if b.get("bld") is not None else np.zeros(okt.shape, bool)
        lost = okt & (ca >= L.TREE_M) & (cb < L.CLEARED_BELOW_M) & ~ba
        new = okt & (ca < L.CLEARED_BELOW_M) & (cb >= L.TREE_M) & ~bb
        stay = okt & (ca >= L.TREE_M) & (cb >= L.TREE_M) & ~ba & ~bb
        out["trees_lost_ha"] = round(float(lost.sum() * px_ha), 1)
        out["trees_new_ha"] = round(float(new.sum() * px_ha), 1)
        if stay.sum() > 50:
            g = float(np.median((cb - ca)[stay]))
            out["growth_m"] = round(g, 1)
            if years > 0.5:
                out["growth_m_year"] = round(g / years, 2)
        grids.update(lost=lost, new=new, stay=stay)
        for m, kind in ((lost & (np.abs(dz) < L.CHANGE_M), "trees_cut"), (new, "trees_new")):
            for sh, area in components(m, cell, min_m2=min_m2, most=L.MOST_PATCHES):
                patches.append({"kind": kind, "shape": sh, "ha": round(area / 10_000, 2)})
        if cell <= L.BUILDINGS_UP_TO_M:
            appear = okt & bb & ~ba & (cb - ca >= 2.5)
            gone = okt & ba & ~bb & (ca - cb >= 2.5)
            nb = components(appear, cell, min_m2=60, max_m2=50_000, most=400)
            gb = components(gone, cell, min_m2=60, max_m2=50_000, most=400)
            out["buildings_new"] = len(nb)
            out["buildings_gone"] = len(gb)
            patches += [{"kind": "building_new", "shape": sh, "ha": round(a_ / 10_000, 3)} for sh, a_ in nb[:150]]
            patches += [{"kind": "building_gone", "shape": sh, "ha": round(a_ / 10_000, 3)} for sh, a_ in gb[:150]]
            grids.update(bnew=appear, bgone=gone)
    return out, patches, grids


# ============================================================================= pictures
def _rgba(shape, colour=(0, 0, 0, 0)):
    import numpy as np

    a = np.zeros(shape + (4,), np.uint8)
    a[:] = colour
    return a


def _hex(c: str):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def _grey(hs, mask, light: float = 0.55):
    """Shaded ground as a pale grey picture, see-through outside the outline."""
    import numpy as np

    g = (255 - (255 - hs.astype(np.float32)) * light).astype(np.uint8)
    out = np.dstack([g, g, g, np.where(mask, 255, 0).astype(np.uint8)])
    return out


def _thin(a, step: int):
    return a[::step, ::step] if step > 1 else a


def _png(a) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(a, "RGBA" if a.shape[-1] == 4 else "RGB").save(buf, "PNG")
    return buf.getvalue()


def trees_picture(chm, hs, mask, bld=None):
    import numpy as np

    out = _grey(hs, mask)
    c = np.nan_to_num(chm)
    for k, _, lo, col in L.BANDS[1:]:
        m = mask & (c >= lo)
        out[m, :3] = _hex(col)
    if bld is not None:
        out[mask & bld, :3] = (120, 110, 150)
    out[~mask | np.isnan(chm), 3] = np.where(mask[~mask | np.isnan(chm)], 90, 0)
    return out


def relief_picture(hs, dem, mask):
    import numpy as np

    out = _grey(hs, mask, light=1.0)
    out[np.isnan(dem) & mask, 3] = 60
    return out


def slope_picture(dem, hs, mask, cell):
    import numpy as np

    sl = slope_deg(dem, cell)
    out = _grey(hs, mask, 0.4)
    edges = [b[0] for b in L.SLOPE_BANDS]
    for i, lo in enumerate(edges):
        if i == 0:
            continue
        m = mask & (sl >= lo)
        mix = np.array(_hex(L.SLOPE_COLOURS[i]), np.float32)
        out[m, :3] = (out[m, :3] * 0.35 + mix * 0.65).astype(np.uint8)
    out[np.isnan(dem) & mask, 3] = 60
    return out


def low_picture(dem, hs, mask):
    import numpy as np

    out = _grey(hs, mask, 0.4)
    for x, col in sorted(zip(L.LOW_BANDS, L.LOW_COLOURS), reverse=True):
        m = mask & (dem <= x)
        out[m, :3] = _hex(col)
    out[np.isnan(dem) & mask, 3] = 60
    return out


def buildings_picture(chm, hs, mask, bld):
    import numpy as np

    out = _grey(hs, mask, 0.35)
    c = np.nan_to_num(chm)
    for lo, col in ((0, "#b197fc"), (10, "#7048e8"), (25, "#4c1d95"), (60, "#1e0b4b")):
        m = mask & bld & (c >= lo)
        out[m, :3] = _hex(col)
    return out


def trees_change_picture(grids, hs, mask):
    out = _grey(hs, mask, 0.3)
    if "stay" in grids:
        out[grids["stay"], :3] = (170, 205, 160)
        out[grids["lost"], :3] = (205, 40, 40)
        out[grids["new"], :3] = (40, 120, 220)
    out[mask & ~grids["both"], 3] = 60
    return out


def ground_change_picture(grids, hs, mask):
    import numpy as np

    out = _grey(hs, mask, 0.3)
    if "dz" in grids:
        dz = np.nan_to_num(grids["dz"])
        t = np.clip((np.abs(dz) - L.CHANGE_M) / 4.5, 0, 1)
        fell = mask & (dz <= -L.CHANGE_M)
        rose = mask & (dz >= L.CHANGE_M)
        for m, col in ((fell, (201, 42, 42)), (rose, (25, 113, 194))):
            k = t[m][:, None]
            out[m, :3] = (out[m, :3] * (1 - (0.45 + 0.55 * k)) + np.array(col) * (0.45 + 0.55 * k)).astype(np.uint8)
        if "bnew" in grids:
            out[grids["bnew"], :3] = (95, 61, 196)
    out[mask & ~grids["both"], 3] = 60
    return out


# ============================================================================= working out a place
def _job_key(kind: str, pid: str) -> str:
    return f"{kind}:{pid}"


def job(kind: str, pid: str) -> dict | None:
    with _lock:
        j = _jobs.get(_job_key(kind, pid))
        return dict(j) if j else None


def _step(kind: str, pid: str, step: str, done: int | None = None, total: int | None = None) -> None:
    with _lock:
        j = _jobs.setdefault(_job_key(kind, pid), {"state": "running", "started": datetime.now(UTC).isoformat(timespec="seconds")})
        j["step"] = step
        if done is not None:
            j["done"] = done
        if total is not None:
            j["total"] = total


def _corners(bounds) -> list[list[float]]:
    from rasterio.warp import transform

    xs = [bounds[0], bounds[2], bounds[2], bounds[0]]
    ys = [bounds[3], bounds[3], bounds[1], bounds[1]]
    lo, la = transform(L.NZTM, "EPSG:4326", xs, ys)
    return [[round(x, 6), round(y, 6)] for x, y in zip(lo, la)]


def _to_lonlat(sh, bounds, cell, simplify: bool = True):
    """A shape in grid cells as GeoJSON in degrees."""
    from rasterio.warp import transform_geom
    from shapely import affinity
    from shapely.geometry import mapping

    g = affinity.affine_transform(sh, [cell, 0, 0, -cell, bounds[0], bounds[3]])
    if simplify:
        g = g.simplify(cell, preserve_topology=True)
    return transform_geom(L.NZTM, "EPSG:4326", mapping(g), precision=6)


def _letters(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _save_heights(p: Path, dem, chm) -> None:
    import numpy as np

    p.parent.mkdir(parents=True, exist_ok=True)
    d = np.where(np.isnan(dem), -2_000_000_000, np.round(dem * 100)).astype(np.int32)
    out = {"dem_cm": d}
    if chm is not None:
        out["chm_cm"] = np.where(np.isnan(chm), 65535, np.clip(np.round(chm * 100), 0, 65000)).astype(np.uint16)
    np.savez_compressed(p, **out)


def _load_heights(p: Path):
    import numpy as np

    with np.load(p) as f:
        d = f["dem_cm"]
        dem = np.where(d == -2_000_000_000, np.nan, d / 100).astype(np.float32)
        chm = None
        if "chm_cm" in f.files:
            c = f["chm_cm"]
            chm = np.where(c == 65535, np.nan, c / 100).astype(np.float32)
    return dem, chm


def work_out(place: dict, out_dir: Path, kind: str = "zone", get: Get | None = None, read=None, idx: dict | None = None) -> dict:
    """Reads every survey over a place ({id, name, bbox, geometry}) and keeps the figures, pictures and changes.
    read(urls, bounds, cell) stands in for the internet in tests."""
    import numpy as np

    read = read or read_heights
    pid = place["id"]
    b = place["bbox"]
    geom = place.get("geometry") or {"type": "Polygon", "coordinates": [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]], [b[0], b[1]]]]}
    svs = surveys_over(b, idx)
    _step(kind, pid, "Finding the surveys", 0, max(len(svs), 1))
    area = (nztm_bounds(b, 1)[2] - nztm_bounds(b, 1)[0]) * (nztm_bounds(b, 1)[3] - nztm_bounds(b, 1)[1])
    cell = L.cell_m(area)
    bounds = nztm_bounds(b, cell)
    shape = (int(round((bounds[3] - bounds[1]) / cell)), int(round((bounds[2] - bounds[0]) / cell)))
    mask = shape_mask(geom, bounds, cell, shape)
    step = max(1, math.ceil(max(shape) / PICTURE_SIDE))
    out: dict = {"place": {k: place.get(k) for k in ("id", "name", "bbox")}, "kind": kind,
                 "worked_out": datetime.now(UTC).isoformat(timespec="seconds"), "cell_m": cell, "grid": [shape[1], shape[0]],
                 "picture_step": step, "corners": _corners(bounds), "attribution": L.ATTRIBUTION, "surveys": [], "pairs": [], "notes": [], "skipped": []}
    if cell > 1:
        out["notes"].append(f"Read at {cell} m (the place is big); buildings need {L.BUILDINGS_UP_TO_M} m or finer, which roofs need "
                            f"{L.ROOFS_UP_TO_M} m: draw a smaller zone for those.")
    kept: list[dict] = []
    for i, sv in enumerate(svs):
        _step(kind, pid, f"Reading {sv['title']}", i, len(svs))
        sdir = out_dir / sv["key"].replace("/", "__")
        hp = sdir / "heights.npz"
        failed = 0
        old = _read(sdir / "survey.json")
        if hp.is_file() and old and old.get("cell_m") == cell and old.get("updated") == {k: v.get("updated") for k, v in sv["kinds"].items()} \
                and old.get("grid") == out["grid"]:
            dem, chm = _load_heights(hp)
        else:
            dem_urls = files_over(sv, "dem", b, get)
            if not dem_urls:
                out["skipped"].append(sv["key"])
                continue
            dem, f1 = read(dem_urls, bounds, cell)
            chm = None
            if "dsm" in sv["kinds"]:
                dsm, f2 = read(files_over(sv, "dsm", b, get), bounds, cell)
                chm = np.clip(dsm - dem, 0, 150).astype(np.float32)
                failed += f2
            failed += f1
            if not np.isfinite(dem[mask]).any():
                out["skipped"].append(sv["key"])
                continue
            _save_heights(hp, dem, chm)
        bld = buildings_mask(chm, cell) if chm is not None else None
        figs = survey_figures(dem, chm, mask, cell, bld)
        if figs.get("cover", 0) < 0.05:
            out["skipped"].append(sv["key"])
            continue
        hs = hillshade(dem, cell)
        files = {"relief": relief_picture(hs, dem, mask), "slope": slope_picture(dem, hs, mask, cell), "low": low_picture(dem, hs, mask)}
        if chm is not None:
            files["trees"] = trees_picture(chm, hs, mask, bld)
            if cell <= L.BUILDINGS_UP_TO_M:
                files["buildings"] = buildings_picture(chm, hs, mask, bld)
        for name, pic in files.items():
            (sdir / f"{name}.png").write_bytes(_png(_thin(pic, step)))
        row = {"key": sv["key"], "title": sv["title"], "years": sv["years"], "start": sv["start"], "end": sv["end"], "mid": sv["mid"],
               "who": sv.get("who") or [], "made_by": sv.get("made_by") or [], "trees": chm is not None, "figures": figs,
               "files": {k: f"{sv['key'].replace('/', '__')}/{k}.png" for k in files}, "failed": failed}
        local.save_json(sdir / "survey.json", {"cell_m": cell, "grid": out["grid"], "updated": {k: v.get("updated") for k, v in sv["kinds"].items()}})
        out["surveys"].append(row)
        kept.append({"row": row, "dem": dem, "chm": chm, "bld": bld, "hs": hs})
    # Between surveys: each and the next, and first to last when there are three or more.
    pairs = [(kept[i], kept[i + 1]) for i in range(len(kept) - 1)]
    if len(kept) >= 3:
        pairs.append((kept[0], kept[-1]))
    feats = []
    for j, (a, bb) in enumerate(pairs):
        _step(kind, pid, f"Comparing {a['row']['years']} with {bb['row']['years']}", j, len(pairs))
        yrs = bb["row"]["mid"] - a["row"]["mid"]
        figs, patches, grids = pair_figures(a, bb, mask, cell, yrs)
        if figs.get("cover", 0) < 0.05:
            continue
        pid_ = f"{a['row']['key'].replace('/', '__')}~{bb['row']['key'].replace('/', '__')}"
        pdir = out_dir / "pairs" / pid_
        pdir.mkdir(parents=True, exist_ok=True)
        hs = bb["hs"]
        files = {"ground_change": ground_change_picture(grids, hs, mask)}
        if "stay" in grids:
            files["trees_change"] = trees_change_picture(grids, hs, mask)
        for name, pic in files.items():
            (pdir / f"{name}.png").write_bytes(_png(_thin(pic, step)))
        rows = []
        order = {k: i for i, k in enumerate(L.PATCH_KINDS)}
        patches.sort(key=lambda p: (order.get(p["kind"], 99), -p["ha"]))
        for i, p in enumerate(patches):
            g = _to_lonlat(p["shape"], bounds, cell)
            c = p["shape"].centroid
            lon_lat = _to_lonlat(c, bounds, cell, simplify=False)["coordinates"]
            r = {k: v for k, v in p.items() if k != "shape"}
            r.update(letter=_letters(i), label=L.PATCH_KINDS[p["kind"]][0], lon=round(lon_lat[0], 5), lat=round(lon_lat[1], 5))
            rows.append(r)
            feats.append({"type": "Feature", "properties": {**r, "pair": pid_, "colour": L.PATCH_KINDS[p["kind"]][1]}, "geometry": g})
        counts: dict[str, int] = {}
        for r in rows:
            counts[r["kind"]] = counts.get(r["kind"], 0) + 1
        figs["patch_counts"] = counts
        out["pairs"].append({"id": pid_, "a": a["row"]["key"], "b": bb["row"]["key"], "a_years": a["row"]["years"], "b_years": bb["row"]["years"],
                             "whole_span": j == len(pairs) - 1 and len(kept) >= 3, "figures": figs,
                             "patches": [r for r in rows if not r["kind"].startswith("building")][:L.MOST_PATCHES],
                             "buildings": [r for r in rows if r["kind"].startswith("building")][:150],
                             "files": {k: f"pairs/{pid_}/{k}.png" for k in files}})
    local.save_json(out_dir / "patches.geojson", {"type": "FeatureCollection", "features": feats})
    if not out["surveys"]:
        out["notes"].append("No laser survey covers this place yet." if not svs else "The surveys here could not be read: try again later.")
    local.save_json(out_dir / "lidar.json", out, indent=1)
    with _lock:
        (_jobs.get(_job_key(kind, pid)) or {}).update(state="done", step="Done", finished=datetime.now(UTC).isoformat(timespec="seconds"))
    return out


# ============================================================================= zones, ready-made places and the queue
def place_of(kind: str, pid: str) -> tuple[dict, Path]:
    """(place, folder) for a zone or a ready-made place; KeyError when there is none."""
    if kind == "zone":
        from worldmodel_api import zonewatch

        z = zonewatch.get_zone(pid)
        return {"id": z["id"], "name": z["name"], "bbox": z["bbox"], "geometry": z.get("geometry")}, zonewatch.zone_dir(z) / "lidar"
    if kind == "place":
        for p in L.PLACES:
            if p[0] == pid:
                return {"id": p[0], "name": p[1], "bbox": list(p[2:6])}, places_dir() / p[0]
    raise KeyError(pid)


def result(kind: str, pid: str) -> dict:
    """What has been worked out for a place, with its job's progress; {"state": "none"} before the first time."""
    place, d = place_of(kind, pid)
    got = _read(d / "lidar.json") or {}
    j = job(kind, pid)
    b = place["bbox"]
    out = {**got, "place": got.get("place") or place, "in_nz": L.box_in_nz(b), "job": j}
    idx = index()
    if idx.get("surveys"):
        now = [sv["key"] for sv in surveys_over(b, idx)]
        out["available"] = [{"key": sv["key"], "title": sv["title"], "years": sv["years"], "trees": sv["trees"]} for sv in surveys_over(b, idx)]
        done = {s["key"] for s in got.get("surveys") or []}
        out["new_surveys"] = [k for k in now if k not in done and k not in set(got.get("skipped") or [])] if got else []
    out["state"] = (j or {}).get("state") or ("done" if got else "none")
    return out


def file_path(kind: str, pid: str, name: str) -> Path | None:
    if not re.fullmatch(r"(pairs/)?[a-z0-9_.~-]{3,200}/[a-z_]{3,20}\.png|patches\.geojson", name or "") or ".." in name:
        return None
    _, d = place_of(kind, pid)
    p = d / name
    return p if p.is_file() else None


def _run(kind: str, pid: str) -> None:
    key = _job_key(kind, pid)
    try:
        place, d = place_of(kind, pid)
        index(wait=180)
        _step(kind, pid, "Starting")
        work_out(place, d, kind)
    except Exception as exc:  # noqa: BLE001 - shown on the card
        log.warning("lidar: %s: %s", key, exc)
        with _lock:
            _jobs.setdefault(key, {})
            _jobs[key].update(state="error", error=str(exc)[:300])


def _drain() -> None:
    global _worker
    while True:
        with _lock:
            if not _queue:
                _worker = None
                return
            kind, pid = _queue.pop(0)
        _run(kind, pid)


def queue(kind: str, pid: str) -> bool:
    """Works the place out in the background (one place at a time). False when it is already waiting or running."""
    global _worker
    place_of(kind, pid)  # KeyError for an unknown place
    key = _job_key(kind, pid)
    with _lock:
        if (kind, pid) in _queue or (_jobs.get(key) or {}).get("state") in ("running", "waiting"):
            return False
        _jobs[key] = {"state": "waiting", "step": "Waiting for its turn", "started": datetime.now(UTC).isoformat(timespec="seconds")}
        _queue.append((kind, pid))
        if _worker is None:
            _worker = threading.Thread(target=_drain, daemon=True, name="lidar-work")
            _worker.start()
    return True


def needs_work(kind: str, pid: str, idx: dict | None = None) -> bool:
    """True when the place has never been worked out or LINZ has added a survey over it since."""
    place, d = place_of(kind, pid)
    if not L.box_in_nz(place["bbox"]):
        return False
    idx = index() if idx is None else idx
    if not idx.get("surveys"):
        return False
    got = _read(d / "lidar.json")
    now = {sv["key"] for sv in surveys_over(place["bbox"], idx)}
    if not now:
        return False
    if not got:
        return True
    return bool(now - {s["key"] for s in got.get("surveys") or []} - set(got.get("skipped") or []))


def zone_check(z: dict) -> list[dict]:
    """From a zone's check (zonewatch): queues the laser work when new surveys cover it. Returns the new surveys."""
    s = local.load_settings()
    if not (s.get("lidar_on", True) and s.get("lidar_zones", True)) or not L.box_in_nz(z["bbox"]):
        return []
    try:
        if not needs_work("zone", z["id"]):
            return []
        got = _read(place_of("zone", z["id"])[1] / "lidar.json") or {}
        done = {s_["key"] for s_ in got.get("surveys") or []} | set(got.get("skipped") or [])
        new = [sv for sv in surveys_over(z["bbox"]) if sv["key"] not in done]
        queue("zone", z["id"])
        return [{"title": sv["title"], "years": sv["years"]} for sv in new] if got else []
    except Exception as exc:  # noqa: BLE001
        log.info("lidar: zone %s: %s", z.get("id"), exc)
        return []


def places() -> list[dict]:
    """The ready-made places with their headline figures (newest survey) and state."""
    out = []
    idx = index()
    for p in L.PLACES:
        pid, name, *b = p
        got = _read(places_dir() / pid / "lidar.json") or {}
        sv = (got.get("surveys") or [None])[-1]
        j = job("place", pid)
        out.append({"id": pid, "name": name, "bbox": b, "state": (j or {}).get("state") or ("done" if got else "none"),
                    "surveys": len(got.get("surveys") or []), "available": len(surveys_over(b, idx)) if idx.get("surveys") else None,
                    "newest": {"years": sv["years"], "trees_share": sv["figures"].get("trees_share"), "canopy_share": sv["figures"].get("canopy_share"),
                               "buildings": (sv["figures"].get("buildings") or {}).get("count")} if sv else None,
                    "years": [s["years"] for s in got.get("surveys") or []]})
    return out


def start(settings: Callable[[], dict], first_wait: float = 300, every: float = 6 * 3600) -> None:
    """Reads the catalogue monthly and works out the ready-made places (and new surveys over them) in quiet moments."""
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            try:
                s = settings()
                if s.get("lidar_on", True):
                    from worldmodel_api import quiet

                    idx = index(wait=600)
                    if s.get("lidar_places", True) and idx.get("surveys"):
                        for p in L.PLACES:
                            if needs_work("place", p[0], idx):
                                quiet.wait_turn(settings, "Laser surveys (ready-made places)", "idle")
                                queue("place", p[0])
                                while (job("place", p[0]) or {}).get("state") in ("waiting", "running"):
                                    time.sleep(10)
            except Exception as exc:  # noqa: BLE001
                log.warning("lidar: %s", exc)
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="lidar-timer").start()


def status() -> dict:
    idx = index()
    sv = idx.get("surveys") or {}
    with _lock:
        running = [{"key": k, **v} for k, v in _jobs.items() if v.get("state") in ("running", "waiting")]
    return {"state": _state["state"], "error": _state["error"], "checked": idx.get("checked"), "surveys": len(sv),
            "with_trees": sum(1 for v in sv.values() if v.get("trees")), "jobs": running}


# ============================================================================= what's available
def _area_file() -> Path:
    return folder() / "coverage.json"


def coverage(get: Get | None = None, wait: bool = False) -> dict:
    """Every survey's outline (simplified), newest first: GeoJSON for the map layer. Read once per catalogue."""
    idx = index()
    kept = _read(_area_file())
    if kept and kept.get("checked") == idx.get("checked"):
        return kept
    if not idx.get("surveys"):
        return {"type": "FeatureCollection", "features": [], "checked": None, "note": "LINZ's list of surveys has not been read yet"}
    get = get or _get
    from shapely.geometry import mapping, shape

    def one(sv: dict):
        kind = "dsm" if "dsm" in sv["kinds"] else "dem"
        base = L.ROOT + sv["kinds"][kind]["href"].rsplit("/", 1)[0] + "/"
        try:
            g = _json(base + "capture-area.geojson", get)
            geom = g.get("geometry") or ((g.get("features") or [{}])[0]).get("geometry")
            sh = shape(geom).simplify(0.002, preserve_topology=True)
            return {"type": "Feature", "geometry": mapping(sh),
                    "properties": {"key": sv["key"], "title": sv["title"], "years": sv["years"], "year": int(sv["start"][:4] or 0),
                                   "start": sv["start"], "trees": sv["trees"], "region": sv["region"], "who": ", ".join(sv.get("who") or [])}}
        except Exception as exc:  # noqa: BLE001 - its box instead
            log.info("lidar: capture area %s: %s", sv["key"], exc)
            b = sv.get("bbox")
            if not b:
                return None
            return {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]], [b[0], b[1]]]]},
                    "properties": {"key": sv["key"], "title": sv["title"], "years": sv["years"], "year": int(sv["start"][:4] or 0), "start": sv["start"],
                                   "trees": sv["trees"], "region": sv["region"], "who": ", ".join(sv.get("who") or []), "box_only": True}}

    with ThreadPoolExecutor(WORKERS) as ex:
        feats = [f for f in ex.map(one, list(idx["surveys"].values())) if f]
    feats.sort(key=lambda f: f["properties"]["start"])
    fc = {"type": "FeatureCollection", "features": feats, "checked": idx.get("checked")}
    _save(_area_file(), fc)
    return fc


def here(lon: float, lat: float) -> dict:
    """Every survey that covers a point (by its outline), oldest first, and the places already worked out there."""
    from shapely.geometry import Point, shape

    pt = Point(lon, lat)
    fc = coverage()
    rows = [f["properties"] for f in fc.get("features") or [] if shape(f["geometry"]).covers(pt)]
    rows.sort(key=lambda r: r["start"])
    ready = [{"kind": "place", "id": p[0], "name": p[1]} for p in L.PLACES if p[2] <= lon <= p[4] and p[3] <= lat <= p[5]]
    try:
        from worldmodel_api import zonewatch

        ready += [{"kind": "zone", "id": z["id"], "name": z["name"]} for z in zonewatch.zones()
                  if z["bbox"][0] <= lon <= z["bbox"][2] and z["bbox"][1] <= lat <= z["bbox"][3]]
    except Exception:  # noqa: BLE001
        pass
    return {"lon": lon, "lat": lat, "in_nz": L.in_nz(lon, lat), "surveys": rows, "with_trees": sum(1 for r in rows if r["trees"]), "ready": ready}


def regions() -> list[dict]:
    """Surveys by region: how many, which years, how many with trees."""
    idx = index()
    by: dict[str, dict] = {}
    for sv in (idx.get("surveys") or {}).values():
        r = by.setdefault(sv["region"], {"region": sv["region"], "surveys": []})
        r["surveys"].append({"key": sv["key"], "title": sv["title"], "years": sv["years"], "start": sv["start"], "trees": sv["trees"],
                             "bbox": sv["bbox"], "who": sv.get("who") or []})
    for r in by.values():
        r["surveys"].sort(key=lambda s: s["start"])
        r["count"] = len(r["surveys"])
        r["first"] = r["surveys"][0]["start"][:4] if r["surveys"] else None
        r["last"] = r["surveys"][-1]["start"][:4] if r["surveys"] else None
    return sorted(by.values(), key=lambda r: r["region"])


# ============================================================================= map tiles
LOOKS = ("trees", "relief", "trees_change", "ground_change")


def tiles_dir() -> Path:
    return folder() / "tiles"


def _merc(z: int, x: int, y: int):
    half = 20037508.342789244
    size = 2 * half / 2 ** z
    return (-half + x * size, half - (y + 1) * size, -half + (x + 1) * size, half - y * size)


def _lonlat(z: int, x: int, y: int):
    n = 2 ** z
    lat = lambda yy: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yy / n))))  # noqa: E731
    return (x / n * 360 - 180, lat(y + 1), (x + 1) / n * 360 - 180, lat(y))


def pick(rows: list[dict], when: str, trees: bool) -> list[dict]:
    """Surveys to draw, best first: "newest", a year ("2019": the survey nearest it) or a survey key."""
    rows = [r for r in rows if (r["trees"] if trees else "dem" in r["kinds"])]
    if not rows:
        return []
    if L.key_ok(when):
        return [r for r in rows if r["key"] == when]
    if re.fullmatch(r"\d{4}", when or ""):
        y = int(when)
        return sorted(rows, key=lambda r: (abs(r["mid"] - (y + 0.5)), -r["mid"]))
    return sorted(rows, key=lambda r: -r["mid"])


def _warp(arr, bounds, cell, z, x, y, size=256):
    import numpy as np
    from rasterio.transform import from_bounds, from_origin
    from rasterio.warp import Resampling, reproject

    out = np.full((size, size), np.nan, np.float32)
    reproject(arr, out, src_transform=from_origin(bounds[0], bounds[3], cell, cell), src_crs=L.NZTM, src_nodata=np.nan,
              dst_transform=from_bounds(*_merc(z, x, y), size, size), dst_crs="EPSG:3857", dst_nodata=np.nan, resampling=Resampling.bilinear)
    return out


def _tile_grid(svs: list[dict], kind: str, z: int, x: int, y: int, read=None, get: Get | None = None):
    """Heights of one kind over a tile (Web Mercator, 256 x 256) from the first surveys that cover it."""
    import numpy as np
    from rasterio.warp import transform_bounds

    read = read or read_heights
    lb = _lonlat(z, x, y)
    nb = transform_bounds("EPSG:4326", L.NZTM, *lb, densify_pts=5)
    cell = max(1.0, round((nb[2] - nb[0]) / 256, 1))
    bounds = (math.floor(nb[0] / cell) * cell - 2 * cell, math.floor(nb[1] / cell) * cell - 2 * cell,
              math.ceil(nb[2] / cell) * cell + 2 * cell, math.ceil(nb[3] / cell) * cell + 2 * cell)
    out = np.full((256, 256), np.nan, np.float32)
    used = []

    def grid(sv: dict):
        urls = files_over(sv, kind, lb, get)
        return _warp(read(urls, bounds, cell)[0], bounds, cell, z, x, y) if urls else None

    # The first survey alone usually covers the tile; when it doesn't, the others are read together.
    grids = itertools.chain((grid(sv) for sv in svs[:1]), _later(grid, svs[1:4]))
    for sv, w in zip(svs[:4], grids):
        if w is None:
            continue
        fill = np.isnan(out) & np.isfinite(w)
        if fill.any():
            out[fill] = w[fill]
            used.append(sv["key"])
        if np.isfinite(out).all():
            break
    return out, used


def _together(*jobs):
    """Reads that don't wait for each other, at once: most of a tile's time is spent waiting on LINZ's store."""
    with ThreadPoolExecutor(len(jobs), thread_name_prefix="lidar-read") as ex:
        return [f.result() for f in [ex.submit(j) for j in jobs]]


def _later(grid, svs: list[dict]):
    """grid(sv) of each survey, read together, but not before the first is asked for."""
    if svs:
        yield from _together(*(lambda sv=sv: grid(sv) for sv in svs))


def _ground_cell(z: int, lat: float) -> float:
    return 2 * 20037508.342789244 / 2 ** z / 256 * math.cos(math.radians(lat))


def render_tile(look: str, when: str, z: int, x: int, y: int, idx: dict | None = None, read=None, get: Get | None = None):
    """RGBA picture (256 x 256 x 4) of one map tile, or None where no survey covers it."""
    import numpy as np

    lb = _lonlat(z, x, y)
    rows = surveys_over(lb, idx)
    if not rows:
        return None
    cell = _ground_cell(z, (lb[1] + lb[3]) / 2)
    if look in ("trees", "relief"):
        svs = pick(rows, when, trees=look == "trees")
        if not svs:
            return None
        dem, used = _tile_grid(svs, "dem", z, x, y, read, get)
        if not np.isfinite(dem).any():
            return None
        mask = np.isfinite(dem)
        hs = hillshade(dem, cell)
        if look == "relief":
            return relief_picture(hs, dem, mask)
        dsm, _ = _tile_grid([s for s in svs if s["key"] in used] or svs, "dsm", z, x, y, read, get)
        chm = np.clip(dsm - dem, 0, 150)
        pic = trees_picture(chm, hs, mask, None)
        pic[mask & (np.nan_to_num(chm) < L.BANDS[1][2]), 3] = 0   # bare ground see-through so the map shows
        return pic
    # Changes: the newest survey (or the one picked) against the one before it there.
    trees = look == "trees_change"
    svs = pick(rows, when, trees)
    if len(svs) < 1:
        return None
    later = svs[0]
    earlier = [r for r in rows if r["mid"] < later["mid"] and (r["trees"] if trees else "dem" in r["kinds"])]
    if not earlier:
        return None
    before = sorted(earlier, key=lambda r: -r["mid"])
    (d1, _), (d0, _) = _together(lambda: _tile_grid([later], "dem", z, x, y, read, get),
                                 lambda: _tile_grid(before, "dem", z, x, y, read, get))
    mask = np.isfinite(d1) & np.isfinite(d0)
    if not mask.any():
        return None
    a: dict = {"dem": d0, "chm": None, "bld": None}
    b: dict = {"dem": d1, "chm": None, "bld": None}
    if trees:
        (s1, _), (s0, _) = _together(lambda: _tile_grid([later], "dsm", z, x, y, read, get),
                                     lambda: _tile_grid(before, "dsm", z, x, y, read, get))
        a["chm"], b["chm"] = np.clip(s0 - d0, 0, 150), np.clip(s1 - d1, 0, 150)
    _, _, grids = pair_figures(a, b, mask, cell, later["mid"] - before[0]["mid"]) if mask.sum() >= 100 else ({}, [], {"both": mask})
    hs = hillshade(d1, cell)
    pic = trees_change_picture(grids, hs, mask) if trees else ground_change_picture(grids, hs, mask)
    # Only the changes show on the map.
    keep = np.zeros(mask.shape, bool)
    for k in (("lost", "new") if trees else ()):
        if k in grids:
            keep |= grids[k]
    if not trees and "dz" in grids:
        keep |= np.abs(np.nan_to_num(grids["dz"])) >= L.CHANGE_M
    pic[~keep, 3] = 0
    return pic


def tile(look: str, when: str, z: int, x: int, y: int, idx: dict | None = None, read=None) -> bytes | None:
    """One PNG map tile (kept on disk after the first time); None when nothing is there."""
    if look not in LOOKS or not (TILE_MINZOOM <= z <= TILE_MAXZOOM) or not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
        return None
    when = when or "newest"
    if not (when == "newest" or re.fullmatch(r"\d{4}", when) or L.key_ok(when)):
        return None
    if not L.box_in_nz(_lonlat(z, x, y)):
        return None
    idx = index() if idx is None else idx
    p = tiles_dir() / look / f"{when.replace('/', '__')}-{(idx.get('checked') or '')[:10]}" / str(z) / str(x) / f"{y}.png"
    if p.is_file():
        data = p.read_bytes()
        return data or None
    pic = render_tile(look, when, z, x, y, idx, read)
    if pic is None or not pic[..., 3].any():
        local.save_bytes(p, b"")
        return None
    data = _png(pic)
    local.save_bytes(p, data)
    return data


def kept_bytes() -> int:
    d = folder()
    return sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) if d.is_dir() else 0
