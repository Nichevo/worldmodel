"""Who watched here (Satellite > Look at a place): the satellites that passed over a place, the pictures they
left, one pass's track for the replay, and small pictures of the place from each archive."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException, Query
from fastapi.responses import Response

from worldmodel_api import watched
from worldmodel_api.core import api

_SETS = ("s2scene", "lsscene", "s1scene")


def _on() -> None:
    if not watched.enabled():
        raise HTTPException(409, "Who watched here is switched off in Settings > Live (Satellites now and passes, or Who watched here).")


@api.get("/watch/watched")
def who_watched(lat: float = Query(..., ge=-85, le=85), lon: float = Query(..., ge=-180, le=180),
                when: Literal["past", "next"] = "past"):
    """Every imaging, weather and radar satellite (and the space stations) that passed over a place in the last
    7 days (or will in the next 3), each pass marked picture / on / could / passed, the public pictures matched
    to the passes, and the geostationary weather satellites that watch the place all week."""
    _on()
    return watched.WATCHED.get(lon, lat, when)


@api.get("/watch/watched/track")
def who_watched_track(id: int, at: str, lat: float = Query(..., ge=-85, le=85), lon: float = Query(..., ge=-180, le=180)):
    """One pass's ground track (4 minutes either side of its closest approach), the strip it can see, and its heading."""
    _on()
    try:
        t = datetime.fromisoformat(at.strip().replace(" ", "+").replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(400, "at must be a time like 2026-12-24T10:52:00+00:00") from exc
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    try:
        return watched.track(id, t, lon, lat)
    except KeyError as exc:
        raise HTTPException(404, "that satellite is not in the orbit lists now") from exc


@api.get("/watch/watched/picture")
def who_watched_picture(set: str, t: str, lat: float = Query(..., ge=-85, le=85), lon: float = Query(..., ge=-180, le=180),
                        zoom: int = Query(13, ge=8, le=15), size: int = Query(320, ge=128, le=768)):
    """A square picture of the place cut from one archive scene (Sentinel-2, Landsat or Sentinel-1), as JPEG."""
    from worldmodel_api import spotting, tiles

    if set not in _SETS:
        raise HTTPException(404, "unknown picture set")
    if tiles._time(set, t)[0] == "-":
        raise HTTPException(404, "not a scene id")
    got = spotting.picture(lon, lat, zoom, size, set_id=set, t=t)
    if not got:
        raise HTTPException(404, "no picture could be had for that scene here")
    return Response(got[0], media_type="image/jpeg", headers={"Cache-Control": "max-age=86400", "X-Km": str(got[1]["km"])})
