"""Part 6 map tools: flows between countries, what is inside a drawn area, and how far by air."""

from __future__ import annotations

import json

from fastapi import Body, HTTPException, Query
from fastapi.responses import Response

from worldmodel_api import airtime, area, cities3d, core, flows
from worldmodel_api.core import _build_id, api, rows


@api.get("/flows")
def flows_get(kind: str = "migrants", entity: str = "NZL", direction: str = Query("in", pattern="^(in|out)$"),
              year: int | None = None, top: int = Query(15, ge=1, le=flows.TOP_MAX)):
    """One country's flows of one kind (migrants, refugees, tourists, arms, power, nz_trade, sanctions): the
    top partners, each with a point to draw an arc to, the total and the years there are."""
    try:
        return flows.flows(rows, kind, entity.upper(), direction, year, top)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.get("/flows/kinds")
def flows_kinds():
    return {"kinds": [{"id": k, **v} for k, v in flows.KINDS.items()]}


@api.get("/flows/card/{entity}")
def flows_card(entity: str):
    """The country page's Flows card: the top 5 in and out for each kind with figures."""
    return {"entity": entity.upper(), "kinds": flows.card(rows, entity.upper())}


@api.post("/area/inside")
def area_inside(body: dict = Body(...)):
    """What the app holds inside a drawn shape ({"polygon": [[lon, lat], ...]} or {"lon", "lat", "km"}):
    people (and which countries), every dot layer's places, and crops and animals for the box round it."""
    try:
        return area.what_inside(rows, _build_id(), body)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.get("/air/far")
def air_far(start: str = "NZAA", days: int = Query(7, ge=1, le=60), change_h: float = Query(airtime.CHANGE_H, ge=0, le=12)):
    """How far by air: hours from one airport to every airport reached over the routes flown lately."""
    return airtime.far(rows, start, days, change_h)


@api.get("/map/people-dots")
def people_dots(west: float = -180, south: float = -90, east: float = 180, north: float = 90, zoom: float = 2):
    """The People as dots layer: one dot per 10,000 people (1,000 from zoom 6) in the squares in view."""
    return Response(area.dumps(area.people_dots(rows, west, south, east, north, zoom)), media_type="application/geo+json")


@api.get("/map/cities-3d")
def map_cities_3d(west: float = -180, south: float = -90, east: float = 180, north: float = 90, zoom: float = 2,
                  least: int = Query(cities3d.LEAST, ge=0, le=50_000_000)):
    """The Cities you can open in 3D layer: each city's built-up edge in view, with the city page it opens."""
    now = core.warehouse.current()
    data = cities3d.layer(rows, (str(now.path), id(now.con)), west, south, east, north, zoom, least)
    return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json")


TILE_FROM_MB = 5.0


@api.get("/map/layer-sizes")
def map_layer_sizes():
    """How big each stored map layer is when sent whole (GeoJSON), biggest first. Layers over 5 MB are the ones
    worth cutting into map tiles; the rest load quickly enough whole."""
    got = rows("SELECT layer_id, length(geojson) AS bytes FROM layers ORDER BY bytes DESC")
    out = [{"layer_id": r["layer_id"], "mb": round((r["bytes"] or 0) / 1e6, 2), "tiles_worth_it": (r["bytes"] or 0) / 1e6 > TILE_FROM_MB}
           for r in got]
    return {"build": _build_id(), "tile_from_mb": TILE_FROM_MB, "total_mb": round(sum(r["mb"] for r in out), 1),
            "over": sum(1 for r in out if r["tiles_worth_it"]), "layers": out}
