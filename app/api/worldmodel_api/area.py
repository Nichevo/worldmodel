"""Draw an area on the map and see what is inside it, and the map's People as dots layer.

An area is a GeoJSON polygon (the corners clicked on the map) or a circle (centre and km). Inside it:

* people: the GHSL population grid (geo_features layer pop_grid). The 0.1° squares (about 10 km, only those
  with 1,000 people or more) whose centre is inside are counted, and the rest of each 0.25° square whose
  centre is inside is added, so country people are not lost. Squares are coarse, so the figure is "about";
* places: every dot layer's items (layer_items) inside, counted, with the biggest named and their size total;
* farming: the crops and animals grids for the box round the area (farm.view), marked as for the box;
* countries: which countries the people live in, from the map's own country shapes.

People as dots: for the squares in view, one dot per 10,000 people (1,000 from zoom 6), scattered inside each
square at places fixed by the square (so the dots stay put as the map moves), at most MAX_DOTS dots a view.
"""

from __future__ import annotations

import json
import math
import random
from collections.abc import Callable

from worldmodel_contract import layer_details

from worldmodel_api import inside as inside_mod

Rows = Callable[..., list[dict]]
EARTH_KM = 6371.0
MAX_KM2 = 5_000_000  # a shape bigger than this (about Australia's area x 0.65) is refused: use the country pages
MAX_DOTS = 40_000
GRID_SIZE = {1: 1.0, 2: 0.25, 3: 0.1}


# ----------------------------------------------------------------------------- the shape
def circle(lon: float, lat: float, km: float, n: int = 64) -> list[list[float]]:
    """A circle on the ground as a ring of (lon, lat) points."""
    out = []
    d = km / EARTH_KM
    p1, l1 = math.radians(lat), math.radians(lon)
    for i in range(n + 1):
        b = 2 * math.pi * i / n
        p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
        l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
        out.append([round(math.degrees(l2), 5), round(math.degrees(p2), 5)])
    return out


def shape_of(d: dict):
    """A shapely polygon from {"polygon": [[lon, lat], ...]} or {"lon", "lat", "km"}. Longitudes are kept
    continuous (a shape across 180° keeps going past it) and the shape is checked for size."""
    from shapely.geometry import Polygon

    if d.get("polygon"):
        pts = [[float(x), float(y)] for x, y in d["polygon"]]
        if len(pts) < 3:
            raise ValueError("A shape needs at least three corners")
        # keep longitudes continuous from the first corner
        for i in range(1, len(pts)):
            while pts[i][0] - pts[i - 1][0] > 180:
                pts[i][0] -= 360
            while pts[i][0] - pts[i - 1][0] < -180:
                pts[i][0] += 360
    elif d.get("lon") is not None and d.get("lat") is not None:
        km = float(d.get("km") or 50)
        if not 0.1 <= km <= 2000:
            raise ValueError("A circle is 0.1 to 2,000 km across")
        pts = circle(float(d["lon"]), float(d["lat"]), km)
    else:
        raise ValueError("Send polygon (corners as [lon, lat]) or lon, lat and km")
    if any(not -90 <= y <= 90 for _, y in pts):
        raise ValueError("Latitudes are -90 to 90")
    poly = Polygon(pts)
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty:
        raise ValueError("The shape has no area: its sides cross")
    if km2(poly) > MAX_KM2:
        raise ValueError("The shape is too big: draw an area smaller than about 5 million km², or use the country pages")
    return poly


def km2(poly) -> float:
    """A lon/lat polygon's area on the ground (equal-area, by latitude strips)."""
    tot = 0.0
    for p in getattr(poly, "geoms", [poly]):
        ring = list(p.exterior.coords)
        a = 0.0
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            a += math.radians(x2 - x1) * (2 + math.sin(math.radians(y1)) + math.sin(math.radians(y2)))
        tot += abs(a) * EARTH_KM ** 2 / 2
        for h in p.interiors:
            ring = list(h.coords)
            a = 0.0
            for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
                a += math.radians(x2 - x1) * (2 + math.sin(math.radians(y1)) + math.sin(math.radians(y2)))
            tot -= abs(a) * EARTH_KM ** 2 / 2
    return tot


def _boxes(poly) -> list[tuple[float, float, float, float]]:
    """The shape's box as one or two boxes within -180..180 (two when it runs past 180°)."""
    w, s, e, n = poly.bounds
    if w >= -180 and e <= 180:
        return [(w, s, e, n)]
    if e > 180:
        return [(w, s, 180.0, n), (-180.0, s, e - 360, n)]
    return [(w + 360, s, 180.0, n), (-180.0, s, e, n)]


def _inside(poly, lon: float, lat: float) -> bool:
    from shapely.geometry import Point
    return any(poly.contains(Point(lon + k, lat)) for k in (0, 360, -360))


def _has(q: Rows, table: str) -> bool:
    return inside_mod._has(q, table)


# ----------------------------------------------------------------------------- people
def people(q: Rows, poly) -> dict | None:
    """{people, by_country: {iso3: people}, squares} or None when no population grid is loaded."""
    if not _has(q, "geo_features"):
        return None
    cells: dict[int, list[tuple[float, float, float]]] = {2: [], 3: []}
    for (w, s, e, n) in _boxes(poly):
        pad = 0.25
        got = q("""SELECT rank, (west + east) / 2 AS lon, (south + north) / 2 AS lat,
                          TRY_CAST(json_extract_string(props, '$.people') AS DOUBLE) AS p
                   FROM geo_features WHERE layer_id = 'pop_grid' AND rank IN (2, 3)
                   AND (west + east) / 2 BETWEEN ? AND ? AND (south + north) / 2 BETWEEN ? AND ?""",
                [w - pad, e + pad, s - pad, n + pad])
        for r in got:
            if r["p"]:
                cells[int(r["rank"])].append((float(r["lon"]), float(r["lat"]), float(r["p"])))
    if not cells[2] and not cells[3]:
        return None
    from worldmodel_api import hazards

    total = 0.0
    by: dict[str, float] = {}
    fine_in_coarse: dict[tuple[int, int], float] = {}
    for lon, lat, p in cells[3]:
        key = (math.floor(lon / 0.25), math.floor(lat / 0.25))
        fine_in_coarse[key] = fine_in_coarse.get(key, 0.0) + p
        if _inside(poly, lon, lat):
            total += p
            c = hazards.country_of(lon, lat) or "sea"
            by[c] = by.get(c, 0.0) + p
    for lon, lat, p in cells[2]:
        if not _inside(poly, lon, lat):
            continue
        rest = max(0.0, p - fine_in_coarse.get((math.floor(lon / 0.25), math.floor(lat / 0.25)), 0.0))
        if rest:
            total += rest
            c = hazards.country_of(lon, lat) or "sea"
            by[c] = by.get(c, 0.0) + rest
    return {"people": int(round(total)), "by_country": {k: int(round(v)) for k, v in sorted(by.items(), key=lambda kv: -kv[1]) if v >= 1}}


# ----------------------------------------------------------------------------- places
def places(q: Rows, poly, biggest: int = 5) -> list[dict]:
    """Every dot layer's items inside: count, size total and the biggest, most first."""
    if not _has(q, "layer_items"):
        return []
    got: list[dict] = []
    for (w, s, e, n) in _boxes(poly):
        got += q("""SELECT layer_id, item_id, any_value(name) AS name, any_value(size) AS size, any_value(lat) AS lat,
                           any_value(lon) AS lon, any_value(category) AS category
                    FROM layer_items WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? GROUP BY layer_id, item_id""",
                 [s, n, w, e])
    out: dict[str, dict] = {}
    for r in got:
        if r["lat"] is None or not _inside(poly, float(r["lon"]), float(r["lat"])):
            continue
        d = layer_details.BY_ID.get(r["layer_id"])
        o = out.setdefault(r["layer_id"], {"layer_id": r["layer_id"], "one": d.one if d else r["layer_id"],
                                           "many": d.many if d else r["layer_id"], "count": 0, "size": 0.0,
                                           "size_label": d.size.label if d and d.size else None,
                                           "size_unit": d.size.unit if d and d.size else None, "items": []})
        o["count"] += 1
        if r["size"]:
            o["size"] += float(r["size"])
        o["items"].append({"id": r["item_id"], "name": r["name"], "size": r["size"], "category": r["category"]})
    for o in out.values():
        o["items"].sort(key=lambda x: -(x["size"] or 0))
        o["items"] = o["items"][:biggest]
        o["size"] = round(o["size"], 1) if o["size_unit"] else None
    return sorted(out.values(), key=lambda o: -o["count"])


def what_inside(q: Rows, build: str, d: dict) -> dict:
    """Everything the app holds inside a drawn shape."""
    poly = shape_of(d)
    ppl = people(q, poly)
    pl = places(q, poly)
    w, s, e, n = poly.bounds
    fm = inside_mod.farming(q, build, [w, s, e, n])
    names = {}
    if ppl and ppl["by_country"]:
        ids = list(ppl["by_country"])
        try:
            names = {r["entity_id"]: r["n"] for r in q("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
                WHERE entity_id IN (SELECT unnest(?))""", [ids])}
        except Exception:  # noqa: BLE001
            names = {}
    notes = []
    if ppl is None:
        notes.append("The population grid is not loaded yet (a refresh downloads it; Settings > Land: population grid).")
    else:
        notes.append("People are counted in squares of about 10 to 25 km whose middle is inside, so the figure is about right "
                     "for a big shape and rough for a small one.")
    if fm is not None:
        notes.append("Crops and farm animals are for the box round the shape, so they can include some land outside it.")
    return {"km2": round(km2(poly), 1), "box": [round(w, 4), round(s, 4), round(e, 4), round(n, 4)],
            "outline": [[round(x, 5), round(y, 5)] for x, y in poly.exterior.coords] if hasattr(poly, "exterior") else None,
            "people": ppl["people"] if ppl else None,
            "countries": [{"entity_id": k, "name": names.get(k, "At sea" if k == "sea" else k), "people": v}
                          for k, v in (ppl or {}).get("by_country", {}).items()][:8],
            "places": pl, "farming": fm, "notes": notes}


# ----------------------------------------------------------------------------- people as dots
def people_dots(q: Rows, west: float, south: float, east: float, north: float, zoom: float) -> dict:
    """GeoJSON points: one per `per` people in each population square in view (see the module notes)."""
    empty = {"type": "FeatureCollection", "features": [], "per": None}
    if not _has(q, "geo_features"):
        return {**empty, "note": "The population grid is not loaded yet"}
    rank = 1 if zoom < 3.5 else 2 if zoom < 6 else 3
    per = 10_000 if zoom < 6 else 1_000
    size = GRID_SIZE[rank]
    boxes = [(west, south, east, north)] if west <= east else [(west, south, 180.0, north), (-180.0, south, east, north)]
    cells = []
    for (w, s, e, n) in boxes:
        cells += q("""SELECT (west + east) / 2 AS lon, (south + north) / 2 AS lat,
                             TRY_CAST(json_extract_string(props, '$.people') AS DOUBLE) AS p
                      FROM geo_features WHERE layer_id = 'pop_grid' AND rank = ?
                      AND (west + east) / 2 BETWEEN ? AND ? AND (south + north) / 2 BETWEEN ? AND ?""",
                   [rank, w - size, e + size, s - size, n + size])
    want = sum(max(0, int((c["p"] or 0) / per)) for c in cells)
    while want > MAX_DOTS:  # too many in view: fewer dots, each standing for more people
        per *= 2
        want = sum(max(0, int((c["p"] or 0) / per)) for c in cells)
    feats = []
    for c in cells:
        p = c["p"] or 0
        k = int(p / per)
        frac = p / per - k
        lon0, lat0 = float(c["lon"]), float(c["lat"])
        rnd = random.Random(f"{rank}:{lon0:.4f}:{lat0:.4f}")
        if rnd.random() < frac:
            k += 1
        for _ in range(k):
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [
                round(lon0 + (rnd.random() - 0.5) * size, 4), round(lat0 + (rnd.random() - 0.5) * size, 4)]}, "properties": {}})
    return {"type": "FeatureCollection", "features": feats, "per": per}


def dumps(d: dict) -> str:
    return json.dumps(d, separators=(",", ":"))
