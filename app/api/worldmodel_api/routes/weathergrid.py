"""Weather by month on half-degree squares: the main map's Weather by month layer and the square card."""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException, Query, Response
from worldmodel_contract import weather_grid as WG

from worldmodel_api import weather_grid
from worldmodel_api.core import _build_id, _has_table, api, rows

Measure = Literal["rain", "temp", "snow", "sun", "soil", "wind", "humid", "drought"]


@api.get("/weather-grid/choices")
def weather_grid_choices():
    """The measures the layer can show (rain, temperature, snow, sunshine, soil moisture, wind, humidity, drought index), each
    with the years held and its colour keys, and whether the grids are loaded."""
    if not _has_table("weather_grids"):
        return {**weather_grid.choices(lambda *_: [], "none"), "loaded": False}
    return weather_grid.choices(rows, _build_id())


@api.get("/weather-grid/tiles/{z}/{x}/{y}.png")
def weather_grid_tile(z: int, x: int, y: int, measure: Measure = "rain", month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
                      show: Literal["normal", "value"] = "normal"):
    """A 256-pixel map tile (Web Mercator) of one measure in one month (YYYY-MM), each half-degree square
    coloured against its 1991-2020 normal for that month (show normal) or by its own figure (value)."""
    year, mo = int(month[:4]), int(month[5:7])
    if not (0 <= z <= 12) or not (0 <= y < 2 ** z) or not (1 <= mo <= 12) or not _has_table("weather_grids"):
        raise HTTPException(404, "no such tile")
    png = weather_grid.tile(rows, _build_id(), z, x, y, measure, year, mo, show)
    if png is None:
        raise HTTPException(404, f"{WG.MEASURES[measure]['name']} on squares is not loaded yet; a refresh with the Copernicus key fetches it")
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=3600"})


@api.get("/weather-grid/square")
def weather_grid_square(lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-540, le=540), measure: Measure = "rain"):
    """One half-degree square's every month and year of a measure, with each month's 1991-2020 normal, for
    the round chart. From the grids; while they are not loaded, from Open-Meteo for this square (kept)."""
    if not _has_table("weather_grids"):
        return weather_grid.square(lambda *_: [], "none", lat, lon, measure)
    return weather_grid.square(rows, _build_id(), lat, lon, measure)
