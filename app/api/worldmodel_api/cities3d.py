"""The main map's "Cities you can open in 3D" layer: each city's built-up edge, linked to its Inside the city page.

The edges are the GHSL urban centres (the City outlines layer). Each is matched to the biggest GeoNames city whose
point lies inside it, since that city's page is what a click opens. A point just outside its edge (on a wharf, say)
still counts when it lies in the edge's box and no other edge holds it. Edges with no such city are left out.

The match is worked out once for each build of the warehouse and kept in memory.
"""

from __future__ import annotations

import json
import threading
from typing import Callable

from worldmodel_api import transport
from worldmodel_contract import suburbs as S

Q = Callable[..., list[dict]]
LAYER = "cities_3d"
FEWEST = [(2.5, 1_000_000), (4, 300_000), (5.5, 100_000), (99, 0)]  # (zoom below, fewest people drawn)
LIMIT = 1500       # cities sent for one view, biggest first
LEAST = 100_000    # Settings: map_city3d_least

_kept: dict = {"key": None, "by": {}}
_lock = threading.Lock()


def match(q: Q) -> dict[str, dict]:
    """Outline id -> its city {city_id, name, country_id, lat, lon}."""
    got = q("""SELECT g.feature_id, c.city_id, c.name, c.country_id, c.lat, c.lon
               FROM geo_features g JOIN cities c ON c.lon BETWEEN g.west AND g.east AND c.lat BETWEEN g.south AND g.north
               WHERE g.layer_id = 'urban_centres' AND (g.countries IS NULL OR g.countries = c.country_id)
               ORDER BY g.feature_id, c.population DESC NULLS LAST, c.city_id""")
    near: dict[str, list[dict]] = {}
    for r in got:
        near.setdefault(r["feature_id"], []).append(r)
    out: dict[str, dict] = {}
    boxed: dict[str, dict] = {}
    shapes = _shapes(q)
    for fid, cities in near.items():
        inside = shapes(fid)
        hit = next((c for c in cities if inside(c["lon"], c["lat"])), None)
        if hit:
            out[fid] = hit
        else:
            boxed[fid] = cities[0]
    used = {c["city_id"] for c in out.values()}
    for fid, c in boxed.items():
        if c["city_id"] not in used:
            out[fid] = c
            used.add(c["city_id"])
    return out


def _shapes(q: Q):
    from shapely import prepare
    from shapely.geometry import Point, shape

    text = {r["feature_id"]: r["geojson"] for r in q("SELECT feature_id, geojson FROM geo_features WHERE layer_id = 'urban_centres'")}

    def of(fid: str):
        g = shape(json.loads(text[fid]))
        prepare(g)
        return lambda lon, lat: g.covers(Point(lon, lat))
    return of


def matched(q: Q, key) -> dict[str, dict]:
    with _lock:
        if _kept["key"] != key:
            _kept.update(by=match(q), key=key)
        return _kept["by"]


def layer(q: Q, key, west: float, south: float, east: float, north: float, zoom: float = 2, least: int = LEAST) -> dict:
    """The cities in a map window: an outline each, and a point at its centre for the name and the far-out dot.
    least: only cities of this many people or more, except where the city view has suburb figures (those always show)."""
    empty = {"type": "FeatureCollection", "features": []}
    if not transport._has(q, "geo_features") or not transport._has(q, "cities"):
        return {**empty, "loaded": False, "note": "none loaded yet: a refresh fetches the city outlines (GHSL)"}
    by = matched(q, key)
    if not by:
        return {**empty, "loaded": False, "note": "none loaded yet: a refresh fetches the city outlines (GHSL)"}
    floor = next(n for z, n in FEWEST if zoom < z)
    spans = transport._spans(west, east)
    where = " OR ".join("(east >= ? AND west <= ?)" for _ in spans)
    got = q(f"""SELECT feature_id, geojson, TRY_CAST(json_extract_string(props, '$.people') AS DOUBLE) AS people
                FROM geo_features WHERE layer_id = 'urban_centres' AND ({where}) AND north >= ? AND south <= ?
                ORDER BY people DESC NULLS LAST""", [v for sp in spans for v in sp] + [south, north])
    tol = transport._step_tol(zoom) if zoom < 5.5 else 0
    feats: list[dict] = []
    n = 0
    for r in got:
        c = by.get(r["feature_id"])
        people = r["people"] or 0
        if not c or people < floor:
            continue
        figures = S.covered(c["country_id"])
        if people < least and not figures:
            continue
        n += 1
        if n > LIMIT:
            break
        props = {"id": c["city_id"], "name": c["name"], "country": c["country_id"], "people": round(people),
                 "suburbs": figures, "lat": round(c["lat"], 5), "lon": round(c["lon"], 5)}
        feats.append({"type": "Feature", "properties": props,
                      "geometry": transport._kept_shape("urban_centres", r["feature_id"], r["geojson"], tol)})
        feats.append({"type": "Feature", "properties": {**props, "at_label": True},
                      "geometry": {"type": "Point", "coordinates": [props["lon"], props["lat"]]}})
    return {**empty, "features": feats}
