"""Spotting: pictures read by the app."""

from __future__ import annotations

from typing import Literal

from fastapi import Body, HTTPException, Query
from fastapi.responses import FileResponse, Response

from worldmodel_api import spotting, thennow
from worldmodel_contract import local
from worldmodel_api.core import api, rows
from worldmodel_api.routes.events import _BLANK_PNG


# ----------------------------------------------------------------------------- spotting (pictures read by the app)
def _spot_png(data: bytes | None) -> Response:
    if data is None:
        # not kept by the browser: a square that could not be had is asked for again next time it is looked at
        return Response(_BLANK_PNG, media_type="image/png", headers={"Cache-Control": "no-store", "X-Tile-Missing": "1"})
    return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@api.get("/spot/terms")
def spot_terms():
    """What the Spotting layers draw: kinds of land change, water classes, things scans look for, places checks can check."""
    from worldmodel_contract import spotting as sp
    from worldmodel_contract import thennow as tn
    return {"changes": [vars(c) for c in sp.CHANGES], "water": [vars(w) for w in sp.WATER_CLASSES],
            "tags": [vars(t) for t in sp.SCAN_TAGS], "checkable": sp.CHECKABLE, "sources": sp.CHANGE_SOURCES,
            "water_attribution": sp.WATER_ATTRIBUTION,
            "water_looks": [{"id": k, "label": v[0], "hint": v[1], "ramp": list(v[2]), "ends": list(v[3])} for k, v in sp.WATER_LOOKS.items()],
            "aerial_tags": [vars(t) for t in tn.AERIAL_TAGS]}


@api.get("/spot/change/{src}/{z}/{x}/{y}")
def spot_change_tile(src: str, z: int, x: int, y: int, y0: int = Query(2017, alias="from"), y1: int = Query(2025, alias="to"),
                     kinds: str | None = None):
    """Map layer 8: land whose cover changed between two years, coloured by kind of change."""
    try:
        return _spot_png(spotting.change_tile(src, z, x, y, y0, y1, kinds))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.get("/spot/change-status/{src}")
def spot_change_status(src: str, y0: int = Query(2017, alias="from"), y1: int = Query(2025, alias="to")):
    """Which places have their land change worked out and kept (for the years asked), other years kept,
    and what the layer is doing now."""
    try:
        return spotting.change_status(src, y0, y1)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.get("/spot/water/{z}/{x}/{y}")
def spot_water_tile(z: int, x: int, y: int, show: Literal["changes", "all"] = "changes", classes: str | None = None):
    """Map layer 9: water gained (blue) and lost (red) since the 1980s (JRC Global Surface Water);
    classes keeps only those JRC class codes ("2,3,5")."""
    if classes is not None and not all(c.isdigit() for c in classes.split(",") if c):
        classes = None
    return _spot_png(spotting.water_tile(z, x, y, show, classes=classes))


@api.get("/spot/summary")
def spot_summaries():
    """Area summaries worked out so far, and the one being worked out now."""
    return spotting.summaries()


@api.post("/spot/summary")
def spot_summary_start(body: dict = Body(...)):
    """Work out how much land changed (or water came and went) in a country or box, in the background."""
    try:
        return spotting.summary_start(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@api.get("/spot/here")
def spot_here(lon: float, lat: float, zoom: int = 15):
    """For Ask the picture: the satellite picture round a point, the land cover there and the map's items nearby."""
    try:
        return spotting.here(rows, lon, lat, zoom)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))


@api.get("/spot/models")
def spot_models():
    """Your Ollama models that can see pictures, and the ones used for asking and for scans."""
    return spotting.vision_models()


@api.get("/spot/scans")
def spot_scans():
    return {**spotting.status(), "hit_rates": spotting.hit_rates()}


@api.post("/spot/scans/estimate")
def spot_scan_estimate(body: dict = Body(...)):
    try:
        return spotting.estimate(rows, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.post("/spot/scans")
def spot_scan_create(body: dict = Body(...)):
    """Start a scan (squares of an area) or a check (the map's own places) with a local model."""
    try:
        return spotting.scan_create(rows, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.post("/spot/scans/{scan_id}/{action}")
def spot_scan_action(scan_id: str, action: str):
    try:
        return spotting.scan_action(scan_id, action)
    except (ValueError, KeyError) as exc:
        raise HTTPException(404 if isinstance(exc, KeyError) else 422, str(exc))


@api.delete("/spot/scans/{scan_id}")
def spot_scan_delete(scan_id: str):
    try:
        if not spotting.scan_delete(scan_id):
            raise HTTPException(404, f"no scan {scan_id}")
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"ok": True}


@api.get("/spot/scans/{scan_id}/found")
def spot_scan_found(scan_id: str):
    try:
        return spotting.found(scan_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.post("/spot/scans/{scan_id}/found/{item_id}/mark")
def spot_scan_mark(scan_id: str, item_id: str, body: dict = Body(...)):
    """Your yes / no on something a scan reported (mark: "yes", "no" or null)."""
    try:
        return spotting.mark(scan_id, item_id, body.get("mark"))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except KeyError as exc:
        raise HTTPException(404, f"not found: {exc}")


@api.get("/spot/scans/{scan_id}/pictures/{key}.jpg")
def spot_scan_picture(scan_id: str, key: str):
    try:
        p = spotting.picture_path(scan_id, key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if not p:
        raise HTTPException(404, "no picture kept for that")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@api.get("/spot/layer")
def spot_layer(min_sure: float | None = None):
    """Map layer 0, Spotted by AI: what scans reported, and places a check said do not look right."""
    return spotting.layer(min_sure)


@api.get("/spot/scans/{scan_id}/towns")
def spot_scan_towns(scan_id: str):
    """An aerial scan's counts totalled by the nearest town."""
    try:
        return spotting.towns(rows, scan_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


# ----------------------------------------------------------------------------- then and now
@api.get("/thennow/dates")
def thennow_dates(lon: float, lat: float):
    """The pictures of a place there are: LINZ surveys covering it (New Zealand), EOX years, places to try."""
    return thennow.dates(lon, lat)


@api.get("/thennow/find")
def thennow_find(q: str, online: bool = True, lon: float | None = None, lat: float | None = None):
    """Places matching a name (or "lat, lon"), for Then and now's search box: the app's cities, then OpenStreetMap."""
    from worldmodel_api.core import _has_cities
    try:
        have = _has_cities()
    except Exception:  # noqa: BLE001 - no warehouse yet: online search only
        have = False
    return thennow.find_place(q, rows if have else None, online, near=(lon, lat) if lon is not None and lat is not None else None)


@api.get("/thennow/wayback")
def thennow_wayback(lon: float, lat: float):
    """Esri's versions whose picture of this place changed (dates only; the browser shows the pictures)."""
    try:
        return {"versions": thennow.wayback_changes(lon, lat), "error": None}
    except Exception as exc:  # noqa: BLE001 - shown beside the date list
        return {"versions": [], "error": f"Esri's Wayback list could not be read ({type(exc).__name__})"}


@api.get("/thennow/esri-taken")
def thennow_esri_taken(lon: float, lat: float, release: int | None = None, zoom: int = 17):
    """When Esri's picture of this place was really taken (its "now" can be years old), from Esri's own metadata."""
    try:
        return {**thennow.esri_taken(lon, lat, release, max(10, min(zoom, 20))), "error": None}
    except Exception as exc:  # noqa: BLE001 - the label just goes without a date
        return {"taken": None, "source": None, "metres": None, "version": None, "error": f"Esri's picture dates could not be read ({type(exc).__name__})"}


@api.get("/thennow/esri-taken-many")
def thennow_esri_taken_many(lon: float, lat: float, releases: str, zoom: int = 17):
    """When each of several Esri versions of this place was taken ({release: {taken, source, metres}})."""
    rels = [int(r) for r in releases.split(",") if r.strip().isdigit()]
    try:
        return {"taken": {str(k): v for k, v in thennow.esri_taken_many(lon, lat, rels, max(10, min(zoom, 20))).items()}, "error": None}
    except Exception as exc:  # noqa: BLE001 - the dots keep their publish dates
        return {"taken": {}, "error": f"Esri's picture dates could not be read ({type(exc).__name__})"}


@api.get("/thennow/latest")
def thennow_latest(lon: float, lat: float, days: int = 120):
    """The newest Sentinel-2 pictures of this place (last few months), for Then and now's true "now"."""
    try:
        return {"pictures": thennow.latest_s2(lon, lat, max(10, min(days, 400))), "error": None}
    except Exception as exc:  # noqa: BLE001 - shown beside the list
        return {"pictures": [], "error": f"The newest Sentinel-2 pictures could not be found ({type(exc).__name__}: {str(exc)[:120]})"}


@api.get("/thennow/naip")
def thennow_naip(lon: float, lat: float):
    """The US Department of Agriculture's NAIP aerial photos of this place, one per year (Planetary Computer)."""
    from worldmodel_api import aerials

    if not local.load_settings().get("aerials_on", True):
        return {"pictures": [], "error": None}
    try:
        return {"pictures": aerials.naip(lon, lat), "error": None}
    except Exception as exc:  # noqa: BLE001 - shown beside the list
        return {"pictures": [], "error": f"NAIP's pictures could not be listed ({type(exc).__name__}: {str(exc)[:120]})"}


def _pair(lon: float, lat: float, zoom: int, a: str, b: str) -> dict:
    try:
        return thennow.pair(lon, lat, max(8, min(zoom, 20)), a, b)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))


@api.get("/thennow/pair")
def thennow_pair(lon: float, lat: float, a: str, b: str, zoom: int = 16):
    """A place's before and after pictures side by side, for What changed? (Ask AI), with where it is and what is near."""
    got = _pair(lon, lat, zoom, a, b)
    got.pop("jpeg", None)
    got["nearby"] = spotting.nearby(rows, lon, lat, max(0.5, got.get("km", 1)))
    c = spotting.country_at(lon, lat)
    got["country"] = {"id": c[0], "name": c[1]} if c else None
    return got


@api.get("/thennow/pair.jpg")
def thennow_pair_jpg(lon: float, lat: float, a: str, b: str, zoom: int = 16):
    """The same two pictures as one JPEG to save."""
    got = _pair(lon, lat, zoom, a, b)
    return Response(got["jpeg"], media_type="image/jpeg",
                    headers={"Content-Disposition": f'attachment; filename="then-and-now-{lat:.4f}-{lon:.4f}.jpg"'})


@api.get("/thennow/timelapse")
def thennow_timelapses():
    """Timelapses made so far, and the one being made now."""
    return thennow.tl_status()


@api.post("/thennow/timelapse")
def thennow_timelapse_create(body: dict = Body(...)):
    """Make a timelapse of a box ({"bbox": [w, s, e, n], "name", "summers", "source": "landsat" or "s2"}), in the background."""
    try:
        return thennow.timelapse_create(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.delete("/thennow/timelapse/{tid}")
def thennow_timelapse_delete(tid: str):
    try:
        if not thennow.timelapse_delete(tid):
            raise HTTPException(404, "no such timelapse")
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"ok": True}


@api.get("/thennow/timelapse/{tid}/{year}.jpg")
def thennow_frame(tid: str, year: int):
    try:
        p = thennow.frame_path(tid, year)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if not p:
        raise HTTPException(404, "no picture for that year")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})
