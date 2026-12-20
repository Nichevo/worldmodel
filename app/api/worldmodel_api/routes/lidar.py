"""Laser surveys (LiDAR) of New Zealand: what is available, what was worked out for zones and ready-made places, map tiles."""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException
from fastapi.responses import FileResponse, Response

from worldmodel_api import lidar
from worldmodel_api.core import api
from worldmodel_api.routes.events import _BLANK_PNG
from worldmodel_contract import lidar as L
from worldmodel_contract import local

Kind = Literal["zone", "place"]
OFF = "Laser surveys are switched off in Settings > Satellite > Laser surveys (LiDAR)"


def _place(kind: str, pid: str) -> None:
    try:
        lidar.place_of(kind, pid)
    except KeyError:
        raise HTTPException(404, "no such place") from None


@api.get("/lidar/status")
def lidar_status():
    """LINZ's catalogue as kept (when read, how many surveys) and what is being worked out now."""
    return {**lidar.status(), "on": lidar.on(), "kept_bytes": lidar.kept_bytes(), "attribution": L.ATTRIBUTION}


@api.get("/lidar/regions")
def lidar_regions():
    """Every survey, by region, oldest first (the "what's available" list)."""
    if not lidar.on():
        return {"regions": [], "note": OFF}
    return {"regions": lidar.regions(), "checked": lidar.index().get("checked")}


@api.get("/lidar/coverage")
def lidar_coverage():
    """Each survey's outline (GeoJSON) for the map layer; overlapping outlines show places surveyed more than once."""
    if not lidar.on():
        return {"type": "FeatureCollection", "features": [], "note": OFF}
    return lidar.coverage()


@api.get("/lidar/here")
def lidar_here(lon: float, lat: float):
    """The surveys covering a point and the zones or ready-made places that hold it."""
    if not lidar.on():
        return {"lon": lon, "lat": lat, "surveys": [], "ready": [], "note": OFF}
    return lidar.here(lon, lat)


@api.get("/lidar/places")
def lidar_places():
    """The ready-made city places with their newest figures."""
    return {"places": lidar.places(), "on": local.load_settings().get("lidar_places", True)}


@api.get("/lidar/tiles/{look}/{z}/{x}/{y}.png")
def lidar_tile(look: Literal["trees", "relief", "trees_change", "ground_change"], z: int, x: int, y: int, t: str = "newest"):
    """A map tile cut from LINZ's height files (zoom 12-18, New Zealand): tree height, shaded ground, trees cut and grown
    or ground that fell and rose between the survey picked (t: newest, a year, or a survey) and the one before it."""
    data = lidar.tile(look, t, z, x, y) if lidar.on() else None
    if data is None:
        return Response(_BLANK_PNG, media_type="image/png", headers={"Cache-Control": "max-age=3600", "X-Tile-Missing": "1"})
    return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@api.get("/lidar/{kind}/{pid}")
def lidar_result(kind: Kind, pid: str):
    """What the laser surveys show for a zone or place: every survey's figures and pictures, and the changes between them."""
    _place(kind, pid)
    return lidar.result(kind, pid)


@api.post("/lidar/{kind}/{pid}/work")
def lidar_work(kind: Kind, pid: str):
    """Works the place out again now (in the background; one place at a time)."""
    _place(kind, pid)
    if not lidar.on():
        raise HTTPException(409, OFF)
    return {"started": lidar.queue(kind, pid), "job": lidar.job(kind, pid)}


@api.get("/lidar/{kind}/{pid}/file")
def lidar_file(kind: Kind, pid: str, name: str):
    """A picture (PNG) or the changed patches (GeoJSON) kept for a place."""
    _place(kind, pid)
    p = lidar.file_path(kind, pid, name)
    if p is None:
        raise HTTPException(404, "no such file")
    return FileResponse(p, media_type="application/geo+json" if p.suffix == ".geojson" else "image/png",
                        headers={"Cache-Control": "max-age=300"})
