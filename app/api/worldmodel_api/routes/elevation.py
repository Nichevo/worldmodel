"""Height along a path (the ruler's Height card): names near the path, laser heights in New Zealand, saved paths."""

from __future__ import annotations

from fastapi import Body, HTTPException

from worldmodel_api import elevation
from worldmodel_api.core import api, rows


@api.post("/elevation/features")
def elevation_features(path: list = Body(..., embed=True)):
    """Named peaks, volcanoes, passes, undersea features and towns near a path ([[lon, lat], ...]),
    each with how far along it and how far off it (km). Peaks come from OpenStreetMap (one Overpass
    question per path, kept) and Natural Earth."""
    return elevation.features(rows, path)


@api.post("/elevation/lidar")
def elevation_lidar(path: list = Body(..., embed=True)):
    """Ground heights from LINZ's laser surveys at each point of a short New Zealand path (None where none)."""
    return elevation.lidar_heights(path)


@api.get("/elevation/paths")
def elevation_paths():
    """Paths you saved."""
    return {"paths": elevation.saved_paths()}


@api.post("/elevation/paths")
def elevation_save(name: str = Body(""), line: list = Body(...), how: str = Body("")):
    """Saves a path (a same-named one is replaced)."""
    try:
        return elevation.save_path(name, line, how)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@api.delete("/elevation/paths/{pid}")
def elevation_delete(pid: str):
    if not elevation.delete_path(pid):
        raise HTTPException(404, "no such path")
    return {"deleted": pid}


@api.get("/elevation/line/{layer}/{feature_id}")
def elevation_line(layer: str, feature_id: str):
    """A map layer's whole line (rivers, railways, roads, ferry routes, cables, pipelines...), to use as a path."""
    found = elevation.line_of(rows, layer, feature_id)
    if found is None:
        raise HTTPException(404, "no such line")
    return found
