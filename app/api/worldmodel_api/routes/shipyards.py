"""Shipyards: Sectors > Shipyards (ships built by country, monthly yard output, China's own figures),
the Shipyards map layer, and Satellite > Things I watch > Shipyards (radar hull counts, possible
launches and deliveries, new ships first seen in a yard)."""

from __future__ import annotations

from fastapi import Body, HTTPException
from fastapi.responses import FileResponse

from worldmodel_api import yardwatch
from worldmodel_api.core import api, rows


def _yid(yid: str) -> str:
    if not yardwatch.valid_id(yid):
        raise HTTPException(404, "no such yard")
    return yid


@api.get("/watch/shipyards")
def shipyards_list():
    """Every yard watched, with its latest hull count, possible launches and deliveries, and new ships."""
    return yardwatch.overview(rows)


@api.get("/watch/shipyards-geojson")
def shipyards_geojson():
    """Every yard as a dot (the map layer "Shipyards")."""
    return yardwatch.geojson(rows)


@api.get("/watch/shipyards/{yid}")
def shipyards_detail(yid: str):
    try:
        return yardwatch.detail(_yid(yid), rows)
    except KeyError:
        raise HTTPException(404, "no such yard") from None


@api.post("/watch/shipyards/{yid}/mark")
def shipyards_mark(yid: str, body: dict = Body(...)):
    """{event, said: right | wrong | ""}: your verdict on a possible launch or delivery."""
    try:
        return yardwatch.mark(_yid(yid), str(body.get("event") or ""), str(body.get("said") or ""))
    except KeyError:
        raise HTTPException(404, "no such event") from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@api.post("/watch/shipyards/{yid}/check")
def shipyards_check(yid: str):
    """Check this yard now (not when another check is running)."""
    return {"started": yardwatch.check_now(_yid(yid), rows)}


@api.get("/watch/shipyards/{yid}/checks/{day}/{name}")
def shipyards_file(yid: str, day: str, name: str):
    """radar.jpg, picture.jpg or hulls.json of one check."""
    try:
        p = yardwatch.file_of(_yid(yid), day, name)
    except KeyError:
        raise HTTPException(404, "no such file") from None
    kind = "application/json" if name.endswith(".json") else "image/jpeg"
    return FileResponse(p, media_type=kind, headers={"Cache-Control": "max-age=86400"})
