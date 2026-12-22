"""Crops and farm animals on the map (the main map's Crops and animals layer): map tiles drawn from the
farm_grids table (MapSPAM 2020 crop land and FAO GLW 4 2020 animals in 5 arc-minute squares), the list of
what can be picked, and everything grown and kept in one clicked square.

Three ways to colour the land:
  pick     up to eight crops or animals, coloured by pick order (crops.PICK_COLOURS); each square takes the colour of whichever is strongest there,
           each measured against its own busiest squares (amount per km² over the 95th centile of its
           squares), so hectares of coffee and head of cattle can be set side by side
  crops    the crop with the most land in each square, stronger where more of the square is farmed
  animals  the animal with the most livestock units in each square, stronger where there are more

shade "share" fades thin squares; "flat" draws every square that passes at one strength. Squares under a
twentieth of the busiest are left clear, so grassland and desert stay plain."""

from __future__ import annotations

import io
import math
import threading
import zlib
from collections import OrderedDict, defaultdict
from typing import Callable

import numpy as np
from worldmodel_contract.crops import ANIMALS, CROPS, GRID_CROPS, MAX_PICK, PICK_COLOURS, YEAR_SEP, grid_value

Q = Callable[[str, list], list[dict]]
TILE = 256
MODES = ("pick", "crops", "animals")
LUT = np.array([0.0] + [grid_value(c) for c in range(1, 256)])
LEAST = 0.05  # strength under which a square is left clear
FULL_SHARE = 0.4  # crops mode: a square two-fifths farmed is at full strength

_lock = threading.Lock()
_meta: dict[str, dict] = {}
_older: dict[str, dict] = {}
_bands: OrderedDict = OrderedDict()
_tiles: OrderedDict = OrderedDict()
BANDS_KEPT = 600  # bands of 60 x 4,320 bytes (~0.26 MB each): enough for every item across a few views


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def colour(item: str) -> str:
    if item in ANIMALS:
        return ANIMALS[item][1]
    return CROPS.get(item, ("", "#868e96"))[1]


def name(item: str) -> str:
    if item in ANIMALS:
        return ANIMALS[item][0]
    return CROPS.get(item, (item.replace("_", " ").capitalize(), ""))[0]


def meta(q: Q, build: str) -> dict[str, dict]:
    """item -> kind, unit, scale, total and the grid's shape, kept for the build."""
    with _lock:
        if build in _meta:
            return _meta[build]
    try:
        got = q("""SELECT item, any_value(kind) AS kind, any_value(unit) AS unit, any_value(scale) AS scale,
                          any_value(total) AS total, any_value(width) AS width, any_value(height) AS height,
                          any_value(band_rows) AS band_rows, any_value(vintage) AS vintage
                   FROM farm_grids GROUP BY item""", [])
    except Exception:  # noqa: BLE001 - warehouses before 1.21.0
        got = []
    out = {r["item"]: r for r in got if YEAR_SEP not in r["item"]}
    older: dict[int, dict[str, dict]] = {}
    for r in got:
        if YEAR_SEP in r["item"]:
            it, _, y = r["item"].partition(YEAR_SEP)
            if y.isdigit():
                older.setdefault(int(y), {})[it] = r
    with _lock:
        _meta.clear()
        _meta[build] = out
        _older.clear()
        _older[build] = older
    return out


def older(q: Q, build: str) -> dict[int, dict[str, dict]]:
    """year -> item -> its meta, for the grids of years before the newest (kept as "<item>@<year>")."""
    meta(q, build)
    with _lock:
        return _older.get(build, {})


def band(q: Q, build: str, item: str, b: int, info: dict) -> np.ndarray | None:
    """One band of an item's grid as bytes (rows x width), the last BANDS_KEPT kept; None for an empty band."""
    k = (build, item, b)
    with _lock:
        if k in _bands:
            _bands.move_to_end(k)
            return _bands[k]
    got = q("SELECT grid FROM farm_grids WHERE item = ? AND band = ?", [item, b])
    arr = (np.frombuffer(zlib.decompress(bytes(got[0]["grid"])), dtype=np.uint8).reshape(info["band_rows"], info["width"])
           if got else None)
    with _lock:
        _bands[k] = arr
        while len(_bands) > BANDS_KEPT:
            _bands.popitem(last=False)
    return arr


def _prefetch(q: Q, build: str, items: list[str], b0: int, b1: int) -> None:
    """Bands b0..b1 of these items read in one query (into the kept bands), so a view over every crop and animal
    asks the warehouse once rather than once per item and band (the Satellite home page's event cards read a
    view per event, which was 1,700 queries a call)."""
    want = [it for it in items for b in range(b0, b1 + 1) if (build, it, b) not in _bands]
    if not want:
        return
    need = sorted(set(want))
    try:
        got = q(f"SELECT item, band, grid FROM farm_grids WHERE band BETWEEN ? AND ? AND item IN ({', '.join('?' * len(need))})",
                [b0, b1, *need])
    except Exception:  # noqa: BLE001 - band() reads them one at a time instead
        return
    info = _meta.get(build, {})
    have = {(r["item"], int(r["band"])): r["grid"] for r in got}
    with _lock:
        for it in need:
            m = info.get(it)
            if not m:
                continue
            for b in range(b0, b1 + 1):
                g = have.get((it, b))
                _bands[(build, it, b)] = (np.frombuffer(zlib.decompress(bytes(g)), dtype=np.uint8).reshape(m["band_rows"], m["width"])
                                          if g is not None else None)
        while len(_bands) > BANDS_KEPT:
            _bands.popitem(last=False)


def square_km2(rows: np.ndarray, height: int) -> np.ndarray:
    """km² of the 5 arc-minute squares in these grid rows."""
    lat = 90 - (rows + 0.5) * 180 / height
    side = 2 * math.pi * 6371.0 / 360 * 180 / height
    return side * side * np.cos(np.radians(lat))


def _codes(q: Q, build: str, item: str, rows: np.ndarray, cols: np.ndarray, info: dict) -> np.ndarray:
    """The item's bytes at grid rows x cols (a 2-D pick: rows for the tile's lines, cols for its columns)."""
    out = np.zeros((len(rows), len(cols)), dtype=np.uint8)
    br = info["band_rows"]
    bands = rows // br
    for b in np.unique(bands):
        g = band(q, build, item, int(b), info)
        if g is None:
            continue
        sel = bands == b
        out[sel] = g[rows[sel] - b * br][:, cols]
    return out


def _tile_grid(z: int, x: int, y: int, width: int, height: int, dx: float = 0.5, dy: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """Grid rows and columns under a Web Mercator tile's pixels (at a point dx, dy within each pixel)."""
    n = 2 ** z
    x %= n
    px = (x * TILE + np.arange(TILE) + dx) / (TILE * n)
    cols = np.floor(px * width).astype(int) % width
    py = (y * TILE + np.arange(TILE) + dy) / (TILE * n)
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * py))))
    rows = np.clip(np.floor((90 - lat) / 180 * height).astype(int), 0, height - 1)
    return rows, cols


def _samples(z: int, height: int) -> list[tuple[float, float]]:
    """Points within each pixel to look at: one close in, more when a pixel covers several squares (zoomed out),
    so a pixel shows what its squares hold on average rather than one square picked at random."""
    per_pixel = height / (TILE * 2 ** z) * 2  # squares across a pixel, about, at mid latitudes
    k = int(min(3, max(1, math.ceil(per_pixel))))
    return [((i + 0.5) / k, (j + 0.5) / k) for i in range(k) for j in range(k)]


def strengths(q: Q, build: str, items: list[str], z: int, x: int, y: int, info: dict) -> np.ndarray:
    """(items, 256, 256): each item's amount per km² over its busiest squares', averaged within each pixel."""
    first = info[items[0]]
    out = np.zeros((len(items), TILE, TILE))
    pts = _samples(z, first["height"])
    for dx, dy in pts:
        rows, cols = _tile_grid(z, x, y, first["width"], first["height"], dx, dy)
        km2 = square_km2(rows, first["height"])[:, None]
        for i, it in enumerate(items):
            sc = info[it]["scale"] or 0
            if sc <= 0:
                continue
            out[i] += LUT[_codes(q, build, it, rows, cols, info[it])] / km2 / sc
    return out / len(pts)


def tile(q: Q, build: str, z: int, x: int, y: int, mode: str = "pick", items: list[str] | None = None,
         shade: str = "share") -> bytes | None:
    """A 256-pixel PNG tile (see the module's notes), the last 1,500 kept. None when nothing is loaded."""
    info = meta(q, build)
    if not info:
        return None
    if mode == "pick":
        want = [i for i in dict.fromkeys(items or []) if i in info and not i.startswith("_")][:MAX_PICK]
    else:
        want = []
    k = (build, z, x % (2 ** z), y, mode, tuple(want), shade)
    with _lock:
        if k in _tiles:
            _tiles.move_to_end(k)
            return _tiles[k]
    rgba = np.zeros((TILE, TILE, 4), dtype=np.uint8)
    if mode == "pick" and want:
        s = strengths(q, build, want, z, x, y, info)
        win = s.argmax(axis=0)
        st = s.max(axis=0)
        pal = np.array([_hex(PICK_COLOURS[n]) for n in range(len(want))], dtype=np.uint8)
        rgba[..., :3] = pal[win]
    elif mode in ("crops", "animals"):
        top, total = ("_top_crop", "_all_crops") if mode == "crops" else ("_top_animal", "_all_animals")
        names = GRID_CROPS if mode == "crops" else list(ANIMALS)
        if top not in info or total not in info:
            return _png(rgba, k)
        g = info[top]
        rows, cols = _tile_grid(z, x, y, g["width"], g["height"])
        idx = _codes(q, build, top, rows, cols, g)
        if mode == "crops":  # how much of the square is farmed
            amount = strengths(q, build, [total], z, x, y, info)[0] * info[total]["scale"]
            st = amount / 100 / FULL_SHARE
        else:
            st = strengths(q, build, [total], z, x, y, info)[0]
        pal = np.array([(0, 0, 0)] + [_hex(colour(n)) for n in names] + [(134, 142, 150)] * (255 - len(names)), dtype=np.uint8)
        rgba[..., :3] = pal[idx]
        st = np.where(idx > 0, st, 0)
    else:
        return _png(rgba, k)
    alpha = np.where(st >= LEAST, 0.85 if shade == "flat" else 0.25 + 0.7 * np.clip(st, 0, 1), 0)
    rgba[..., 3] = (alpha * 255).astype(np.uint8)
    return _png(rgba, k)


def _png(rgba: np.ndarray, key: tuple) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG", compress_level=6)
    png = buf.getvalue()
    with _lock:
        _tiles[key] = png
        while len(_tiles) > 1500:
            _tiles.popitem(last=False)
    return png


def choices(q: Q, build: str) -> dict:
    """What can be picked: the crops (biggest world area first) and the animals, with colours and world totals."""
    info = meta(q, build)
    crops = [{"id": c, "name": name(c), "colour": colour(c), "total": round(info[c]["total"])}
             for c in GRID_CROPS if c in info]
    crops.sort(key=lambda r: -r["total"])
    animals = [{"id": a, "name": name(a), "colour": colour(a), "total": round(info[a]["total"]),
                "livestock_units": ANIMALS[a][2]} for a in ANIMALS if a in info]
    vintage = next((r["vintage"] for r in info.values()), None)
    out = {"loaded": bool(info), "crops": crops, "animals": animals, "vintage": vintage,
           "sources": {"crops": "MapSPAM 2020 (IFPRI), land each crop takes, 2019-21 average",
                       "animals": "Gridded Livestock of the World 4 (FAO), 2020"}}
    if not info:
        out["note"] = "Not loaded yet: a refresh downloads the crop and livestock grids (Settings > Land: Crops and animals grid)."
    elif not crops:
        out["note"] = ("The crop grids are not loaded (the MapSPAM download failed): save the MapSPAM 2020 physical area "
                       "GeoTIFF zip into var\\manual\\farm_grid and run load.bat farm_grid (see Data status).")
    elif not animals:
        out["note"] = "The livestock grids are not loaded: the FAO download failed; the next refresh tries again."
    return out


def cell(q: Q, build: str, lat: float, lon: float) -> dict:
    """Everything grown and kept in the square at a place: crops in hectares, animals in head, biggest first."""
    info = meta(q, build)
    any_item = next((v for k, v in info.items() if not k.startswith("_")), None)
    if not any_item:
        return {"loaded": False, "crops": [], "animals": []}
    w, h = any_item["width"], any_item["height"]
    lon = ((lon + 180) % 360) - 180
    r = min(h - 1, max(0, int((90 - lat) / 180 * h)))
    c = int((lon + 180) / 360 * w) % w
    rows, cols = np.array([r]), np.array([c])
    km2 = float(square_km2(rows, h)[0])
    got: dict[str, float] = {}
    for it, m in info.items():
        if it.startswith("_"):
            continue
        v = float(LUT[_codes(q, build, it, rows, cols, m)[0, 0]])
        if v > 0:
            got[it] = v
    def row(it: str) -> dict:
        m = info[it]
        dens = got[it] / km2
        return {"id": it, "name": name(it), "colour": colour(it), "amount": _round(got[it]), "unit": m["unit"],
                "per_km2": round(dens, 2), "of_busiest": round(dens / m["scale"], 2) if m["scale"] else None}
    crops = sorted((row(i) for i in got if info[i]["kind"] == "crop"), key=lambda r: -r["amount"])
    animals = sorted((row(i) for i in got if info[i]["kind"] == "animal"), key=lambda r: -r["amount"] * ANIMALS[r["id"]][2])
    farmed = sum(got[i] for i in got if info[i]["kind"] == "crop")
    size = 180 / h
    out = {"loaded": True, "lat": round(90 - (r + 0.5) * size, 4), "lon": round(-180 + (c + 0.5) * 360 / w, 4),
           "size_deg": round(size, 4), "km2": round(km2, 1), "crops": [c_ for c_ in crops if c_["amount"] >= 1],
           "animals": [a for a in animals if a["amount"] >= 1], "farmed_share": round(min(1.0, farmed / 100 / km2), 3),
           "has_crops": any(m["kind"] == "crop" for m in info.values()),
           "has_animals": any(m["kind"] == "animal" for m in info.values())}
    try:
        from worldmodel_api.spotting import country_at
        at = country_at(lon, lat)
        if at:
            out["country"] = {"id": at[0], "name": at[1]}
    except Exception:  # noqa: BLE001 - the card shows without its country
        pass
    return out


def _round(v: float) -> float:
    """Amounts as the grid keeps them (to about 7%), rounded to two figures."""
    if v < 10:
        return round(v, 1)
    d = 10 ** (int(math.log10(v)) - 1)
    return round(round(v / d) * d)


_views: OrderedDict = OrderedDict()


def view(q: Q, build: str, west: float, south: float, east: float, north: float) -> dict:
    """The crops and farm animals in a map view (a box in degrees; west may be above east across 180°):
    each crop's hectares and share of the crop land in view, each animal's head and share of the livestock
    units in view, and the share of the world's total that is in view. The last 200 answers kept."""
    info = meta(q, build)
    first = next((v for k, v in info.items() if not k.startswith("_")), None)
    if not first:
        return {"loaded": False, "crops": [], "animals": []}
    w, h = first["width"], first["height"]
    south, north = max(-90.0, min(south, north)), min(90.0, max(south, north))
    if east - west >= 360:
        spans = [(0, w)]
    else:
        c0 = int(math.floor((((west + 180) % 360) / 360) * w))
        c1 = int(math.ceil((((east + 180) % 360) / 360) * w)) or w
        spans = [(c0, c1)] if c0 < c1 else [(c0, w), (0, c1)]
    r0 = max(0, int(math.floor((90 - north) / 180 * h)))
    r1 = min(h, max(r0 + 1, int(math.ceil((90 - south) / 180 * h))))
    k = (build, r0, r1, tuple(spans))
    with _lock:
        if k in _views:
            _views.move_to_end(k)
            return _views[k]
    rows = np.arange(r0, r1)
    br = first["band_rows"]
    _prefetch(q, build, [it for it, m in info.items() if m["unit"] != "code"], r0 // br, (r1 - 1) // br)
    km2 = square_km2(rows, h)
    land_km2 = float(sum(km2.sum() * (b - a) for a, b in spans))
    sums: dict[str, float] = {}
    for it, m in info.items():
        if m["unit"] == "code":
            continue
        total = 0.0
        for a, b in spans:
            cols = np.arange(a, b)
            total += float(LUT[_codes(q, build, it, rows, cols, m)].sum())
        sums[it] = total
    crop_land = sums.get("_all_crops") or 0.0
    lu_all = sums.get("_all_animals") or 0.0

    def row(it: str) -> dict:
        m = info[it]
        v = sums[it]
        r = {"id": it, "name": name(it), "colour": colour(it), "amount": _round(v) if v else 0, "unit": m["unit"],
             "of_world": round(v / m["total"], 4) if m["total"] else None}
        if m["kind"] == "crop":
            r["share"] = round(v / crop_land, 4) if crop_land else None
        else:
            r["livestock_units"] = _round(v * ANIMALS[it][2]) if v else 0
            r["share"] = round(v * ANIMALS[it][2] / lu_all, 4) if lu_all else None
        return r
    crops = sorted((row(i) for i in sums if not i.startswith("_") and info[i]["kind"] == "crop" and sums[i] >= 1), key=lambda r: -r["amount"])
    animals = sorted((row(i) for i in sums if not i.startswith("_") and info[i]["kind"] == "animal" and sums[i] >= 1),
                     key=lambda r: -(r["livestock_units"] or 0))
    out = {"loaded": True, "box": [west, south, east, north], "squares_km2": round(land_km2),
           "crop_land_ha": _round(crop_land) if crop_land else 0, "livestock_units": _round(lu_all) if lu_all else 0,
           "crop_share_of_area": round(crop_land / 100 / land_km2, 4) if land_km2 else None,
           "crops": crops, "animals": animals,
           "has_crops": any(m["kind"] == "crop" for m in info.values()),
           "has_animals": any(m["kind"] == "animal" for m in info.values())}
    with _lock:
        _views[k] = out
        while len(_views) > 200:
            _views.popitem(last=False)
    return out


# ----------------------------------------------------------------------------- over time
# The grids hold one year. For the years before and after, each country's yearly FAOSTAT figures (crop area
# harvested by crop, live animals by kind) are counted for the part of that country's crop or animal that the
# grids put in view: a view holding half of a country's sheep gets half of its sheep every year.
FAO_ANIMALS = {"cattle": "livestock_cattle_head", "buffalo": "livestock_buffalo_head", "sheep": "livestock_sheep_head",
               "goats": "livestock_goats_head", "pigs": "livestock_pigs_head", "chickens": "livestock_chickens_head"}
LEAST_WEIGHT = 0.002  # a country with less of a crop or animal in view than this is left out
_country: dict = {}
_totals: dict = {}
_times: OrderedDict = OrderedDict()


def country_grid(w: int, h: int) -> tuple[np.ndarray, list[tuple[str, str]]]:
    """Which country each grid square is in (0 = none, else 1 + its place in the list), from the map's
    country outlines; bigger countries drawn first, so a country inside another (Lesotho) keeps its squares."""
    k = (w, h)
    with _lock:
        if k in _country:
            return _country[k]
    from PIL import Image, ImageDraw

    from worldmodel_api.spotting import _country_shapes

    rows, _ = _country_shapes()
    img = Image.new("I", (w, h), 0)
    draw = ImageDraw.Draw(img)
    sx, sy = w / 360, h / 180
    pts = lambda ring: [((x + 180) * sx, (90 - y) * sy) for x, y in ring.coords]  # noqa: E731
    order = sorted(range(len(rows)), key=lambda i: -rows[i][2].area)
    for i in order:
        g = rows[i][2]
        for p in getattr(g, "geoms", [g]):
            if p.geom_type != "Polygon" or len(p.exterior.coords) < 3:
                continue
            draw.polygon(pts(p.exterior), fill=i + 1)
            for hole in p.interiors:
                draw.polygon(pts(hole), fill=0)
    grid = np.asarray(img, dtype=np.int32).astype(np.uint16)
    out = (grid, [(r[0], r[1]) for r in rows])
    with _lock:
        _country[k] = out
    return out


def _country_totals(q: Q, build: str, info: dict, cgrid: np.ndarray, n: int) -> dict[str, np.ndarray]:
    """item -> its whole amount in each country (by country number), for the build."""
    with _lock:
        if build in _totals:
            return _totals[build]
    out: dict[str, np.ndarray] = {}
    for it, m in info.items():
        if m["unit"] == "code":
            continue
        tot = np.zeros(n + 1)
        br = m["band_rows"]
        for b in range(m["height"] // br):
            g = band(q, build, it, b, m)
            if g is not None:
                tot += np.bincount(cgrid[b * br:(b + 1) * br].ravel(), weights=LUT[g].ravel(), minlength=n + 1)
        out[it] = tot
    for y, items in older(q, build).items():  # which countries each older grid covers (SPAM 2017 is Africa south of the Sahara only)
        for it in ("_all_crops", "_all_animals"):
            m = items.get(it)
            if not m:
                continue
            tot = np.zeros(n + 1)
            br = m["band_rows"]
            for b in range(m["height"] // br):
                g = band(q, build, f"{it}{YEAR_SEP}{y}", b, m)
                if g is not None:
                    tot += np.bincount(cgrid[b * br:(b + 1) * br].ravel(), weights=LUT[g].ravel(), minlength=n + 1)
            out[f"{it}{YEAR_SEP}{y}"] = tot
    with _lock:
        _totals.clear()
        _totals[build] = out
    return out


def _spans(west: float, east: float, w: int) -> list[tuple[int, int]]:
    if east - west >= 360:
        return [(0, w)]
    c0 = int(math.floor((((west + 180) % 360) / 360) * w))
    c1 = int(math.ceil((((east + 180) % 360) / 360) * w)) or w
    return [(c0, c1)] if c0 < c1 else [(c0, w), (0, c1)]


def over_time(q: Q, build: str, west: float, south: float, east: float, north: float) -> dict:
    """Crops (FAOSTAT hectares harvested) and farm animals (FAOSTAT head) in a map view, year by year, each
    country counted for the part of it in view; with the grids' own figure for their year beside them."""
    info = meta(q, build)
    first = next((v for k, v in info.items() if not k.startswith("_")), None)
    if not first:
        return {"loaded": False, "years": [], "crops": [], "animals": []}
    w, h = first["width"], first["height"]
    south, north = max(-90.0, min(south, north)), min(90.0, max(south, north))
    spans = _spans(west, east, w)
    r0 = max(0, int(math.floor((90 - north) / 180 * h)))
    r1 = min(h, max(r0 + 1, int(math.ceil((90 - south) / 180 * h))))
    k = (build, r0, r1, tuple(spans))
    with _lock:
        if k in _times:
            _times.move_to_end(k)
            return _times[k]
    cgrid, countries = country_grid(w, h)
    n = len(countries)
    totals = _country_totals(q, build, info, cgrid, n)
    rows = np.arange(r0, r1)
    inview: dict[str, np.ndarray] = {}
    for it, m in info.items():
        if m["unit"] == "code":
            continue
        acc = np.zeros(n + 1)
        for a, b in spans:
            vals = LUT[_codes(q, build, it, rows, np.arange(a, b), m)]
            acc += np.bincount(cgrid[r0:r1, a:b].ravel(), weights=vals.ravel(), minlength=n + 1)
        inview[it] = acc

    past: dict[int, dict[str, np.ndarray]] = {}
    for y, items in older(q, build).items():
        for it, m in items.items():
            if m["unit"] == "code":
                continue
            acc = np.zeros(n + 1)
            for a, b in spans:
                vals = LUT[_codes(q, build, f"{it}{YEAR_SEP}{y}", rows, np.arange(a, b), m)]
                acc += np.bincount(cgrid[r0:r1, a:b].ravel(), weights=vals.ravel(), minlength=n + 1)
            past.setdefault(y, {})[it] = acc

    def weights(it: str) -> dict[str, float]:
        """country id -> the part of its `it` that is in view."""
        tot, got = totals.get(it), inview.get(it)
        if tot is None or got is None:
            return {}
        out = {}
        for i in np.nonzero(got)[0]:
            if i and tot[i] > 0 and got[i] / tot[i] >= LEAST_WEIGHT and countries[i - 1][0]:
                out[countries[i - 1][0]] = float(min(1.0, got[i] / tot[i]))
        return out

    base_crops = weights("_all_crops")
    sums: dict[tuple[str, str], dict[int, float]] = {}
    used: dict[str, float] = {}
    from_: dict[str, set[str]] = defaultdict(set)  # item -> the countries its yearly figures came from
    if base_crops:
        want = set(base_crops)
        for it in GRID_CROPS:
            want |= set(weights(it)) if it in info else set()
        per_crop = {it: weights(it) for it in GRID_CROPS if it in info}
        got = q("""SELECT entity_id, year(period_start) AS y, substr(breakdown, 6) AS crop, value FROM series
                   WHERE indicator_id = 'crop_area_ha' AND breakdown LIKE 'crop=%' AND variant = 'central' AND freq = 'A'
                   AND value > 0 AND entity_id IN (SELECT unnest(?))""", [sorted(want)]) if _has_table(q, "series") else []
        for r in got:
            wt = per_crop.get(r["crop"], base_crops).get(r["entity_id"]) if r["crop"] in per_crop else base_crops.get(r["entity_id"])
            if wt:
                d = sums.setdefault(("crop", r["crop"]), {})
                d[int(r["y"])] = d.get(int(r["y"]), 0.0) + r["value"] * wt
                from_[r["crop"]].add(r["entity_id"])
                used[r["entity_id"]] = max(used.get(r["entity_id"], 0.0), base_crops.get(r["entity_id"], 0.0))
    for animal, ind in FAO_ANIMALS.items():
        wts = weights(animal)
        if not wts or not _has_table(q, "series"):
            continue
        got = q("""SELECT entity_id, year(period_start) AS y, value FROM series WHERE indicator_id = ? AND breakdown = ''
                   AND variant = 'central' AND freq = 'A' AND value > 0 AND entity_id IN (SELECT unnest(?))""", [ind, sorted(wts)])
        for r in got:
            d = sums.setdefault(("animal", animal), {})
            d[int(r["y"])] = d.get(int(r["y"]), 0.0) + r["value"] * wts[r["entity_id"]]
            from_[animal].add(r["entity_id"])
            used[r["entity_id"]] = max(used.get(r["entity_id"], 0.0), wts[r["entity_id"]])
    years = sorted({y for d in sums.values() for y in d})
    grid_year = _grid_year(info)
    index = {c[0]: i + 1 for i, c in enumerate(countries) if c[0]}

    def series(kind: str) -> list[dict]:
        out = []
        for (kd, it), d in sums.items():
            if kd != kind:
                continue
            vals = [round(d[y]) if y in d else None for y in years]
            last = next((v for v in reversed(vals) if v is not None), 0)
            row = {"id": it, "name": name(it) if kind == "animal" else _crop_name(it), "colour": colour(it) if kind == "animal" else _crop_colour(it),
                   "unit": "head" if kind == "animal" else "ha", "values": vals, "latest": last}
            dots = {}
            for y, got in [(grid_year, inview), *past.items()]:  # the grids' own figures, for the same countries' parts in view
                if y != grid_year:  # an older grid that leaves out some of these countries would read low: no dot
                    cover = totals.get(f"_all_{'animals' if kind == 'animal' else 'crops'}{YEAR_SEP}{y}")
                    if cover is None or any(c in index and cover[index[c]] <= 0 for c in from_[it]):
                        continue
                if it in got:
                    v = float(sum(got[it][index[c]] for c in from_[it] if c in index))
                    if v >= 1:
                        dots[str(y)] = _round(v)
            if dots:
                row["grid"] = dict(sorted(dots.items()))
            if kind == "animal":
                row["livestock_units"] = round(last * ANIMALS[it][2])
            out.append(row)
        key = (lambda r: -r["livestock_units"]) if kind == "animal" else (lambda r: -r["latest"])
        return sorted(out, key=key)

    names = dict(countries)
    out = {"loaded": True, "years": years, "crops": series("crop"), "animals": series("animal"), "grid_year": grid_year,
           "grid_years": sorted({grid_year, *past}),
           "countries": [{"id": c, "name": names.get(c) or c, "share": round(s, 3)}
                         for c, s in sorted(used.items(), key=lambda x: -x[1])][:40],
           "has_crops": any(m["kind"] == "crop" for m in info.values()),
           "note": "Crops: hectares harvested in the year (FAOSTAT; land cropped twice counts twice), so they run above the "
                   "grid's land in crops. Animals: head counted in the year (FAOSTAT). Each country counts for the part of "
                   "it in view, as the grids place its crops and animals."}
    with _lock:
        _times[k] = out
        while len(_times) > 100:
            _times.popitem(last=False)
    return out


def _crop_colour(crop: str) -> str:
    from worldmodel_contract.crops import colour as crop_colour

    return crop_colour(crop)


def _crop_name(crop: str) -> str:
    from worldmodel_contract.crops import name as crop_name

    return crop_name(crop)


def _grid_year(info: dict) -> int:
    v = next((m.get("vintage") for m in info.values() if m.get("vintage")), "") or ""
    return int(v[:4]) if v[:4].isdigit() else 2020


def _has_table(q: Q, table: str) -> bool:
    try:
        return bool(q("SELECT 1 FROM information_schema.tables WHERE table_name = ?", [table]))
    except Exception:  # noqa: BLE001
        return False
