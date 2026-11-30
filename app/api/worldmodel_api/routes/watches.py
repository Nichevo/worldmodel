"""Satellite watches: possible dark ships, disasters and events, oil slicks."""

from __future__ import annotations

from fastapi import Body, HTTPException, Query
from fastapi.responses import Response

from worldmodel_contract import local

from worldmodel_api import darkships, disasters
from worldmodel_api.core import api
from worldmodel_api.routes.events import _BLANK_PNG


def _s() -> dict:
    return local.load_settings()


# ----------------------------------------------------------------------------- dark ships
@api.get("/watch/radar-ships")
def watch_radar_ships(west: float, south: float, east: float, north: float, days: int = Query(14, ge=1, le=60)):
    """Ships seen by radar (and optical) satellites in a map window, each with whether any AIS matched it
    (Global Fishing Watch's matching, then this app's saved ships) and, when none did, how sure to be."""
    s = _s()
    return darkships.SPOTS.get(west, south, east, north, days=days, optical=bool(s.get("watch_optical_ships", False)),
                               on=bool(s.get("watch_dark_ships", True)))


@api.get("/watch/went-dark")
def watch_went_dark(west: float, south: float, east: float, north: float, days: int = Query(7, ge=1, le=30)):
    """Ships this app saved that fell silent at sea, away from ports, for a while."""
    s = _s()
    if not s.get("watch_dark_ships", True):
        return {"type": "FeatureCollection", "features": [], "note": "Dark ship watches are switched off (Settings > Spotting)."}
    from worldmodel_api import live

    return darkships.went_dark(live._store(), west, south, east, north, days=days,
                               hours=float(s.get("watch_dark_hours", 12) or 12), port_km=float(s.get("watch_dark_port_km", 20) or 20),
                               port_near=lambda lon, lat, km: live.SHIPS.port_near(lon, lat, within_km=km))


@api.get("/watch/marks")
def watch_marks():
    """Your marks on the watches' finds, and how often each watch was right."""
    return {"marks": darkships.marks(), "hit_rates": darkships.hit_rates()}


@api.post("/watch/marks")
def watch_mark(body: dict = Body(...)):
    """Mark one find right (yes), wrong (no) or clear it (mark null): {kind, id, mark, confidence?, lon?, lat?, label?}."""
    kind, item = str(body.get("kind") or ""), str(body.get("id") or "")
    if kind not in ("radar", "dark", "slick", "event") or not item:
        raise HTTPException(422, "kind (radar, dark, slick, event) and id are needed")
    about = {k: body[k] for k in ("confidence", "lon", "lat", "label") if body.get(k) is not None}
    try:
        return darkships.set_mark(kind, item, body.get("mark"), about)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


# ----------------------------------------------------------------------------- disasters and events
@api.get("/watch/events")
def watch_events(months: int = Query(6, ge=1, le=24)):
    """GDACS orange and red events and Copernicus EMS activations, newest first."""
    if not _s().get("watch_disasters", True):
        return {"rows": [], "notes": ["Disasters and events are switched off (Settings > Spotting)."]}
    return disasters.events(months)


@api.get("/watch/events/layer")
def watch_events_layer():
    """The same events as map points (last 3 months)."""
    return disasters.events_layer(bool(_s().get("watch_disasters", True)))


@api.get("/watch/ems/{code}")
def watch_ems(code: str):
    """One Copernicus EMS activation: areas, pictures used, outline layers (vector tiles) and counts."""
    try:
        return disasters.ems_one(code)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"Copernicus EMS could not be read ({exc})")


@api.get("/watch/unosat")
def watch_unosat(country: str | None = Query(None, pattern=r"^[A-Za-z]{3}$")):
    """UNOSAT's latest assessments on the Humanitarian Data Exchange (for one country's ISO3, or all)."""
    try:
        return disasters.unosat(country)
    except Exception as exc:  # noqa: BLE001
        return {"rows": [], "error": f"The Humanitarian Data Exchange could not be read ({exc})"}


@api.get("/watch/maxar")
def watch_maxar():
    """The events Maxar has released sharp pictures for."""
    try:
        return disasters.maxar_events()
    except Exception as exc:  # noqa: BLE001
        return {"rows": [], "error": f"Maxar's list could not be read ({exc})"}


@api.get("/watch/pictures")
def watch_pictures(lon: float, lat: float, day: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$")):
    """Pictures of a place before and after a day: Sentinel-2, Sentinel-1 radar, NASA true colour and night lights."""
    return disasters.pictures(lon, lat, day)


@api.get("/watch/pic/{z}/{x}/{y}")
def watch_pic(z: int, x: int, y: int, src: str):
    """One tile of one of those pictures (only those sources are passed through)."""
    try:
        got = disasters.tile(src, z, x, y)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception:  # noqa: BLE001 - a missing tile is drawn see-through
        got = None
    if not got:
        return Response(_BLANK_PNG, media_type="image/png", headers={"Cache-Control": "max-age=300", "X-Tile-Missing": "1"})
    return Response(got[0], media_type=got[1], headers={"Cache-Control": "max-age=86400"})


@api.post("/watch/pair")
def watch_pair(body: dict = Body(...)):
    """Two event pictures side by side for What changed? (Ask AI): {lon, lat, zoom, a: {id, label}, b: {id, label}}."""
    try:
        a, b = body["a"], body["b"]
        disasters.tile_url(a["id"], 0, 0, 0)
        disasters.tile_url(b["id"], 0, 0, 0)
        return disasters.pair(float(body["lon"]), float(body["lat"]), int(body.get("zoom", 13)), a, b)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc))
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))


# ----------------------------------------------------------------------------- oil slicks
@api.get("/watch/slicks")
def watch_slicks(west: float, south: float, east: float, north: float, days: int = Query(60, ge=1, le=365)):
    """Possible oil slicks found in radar pictures by SkyTruth Cerulean, in a map window."""
    return disasters.slicks(west, south, east, north, days=days, on=bool(_s().get("watch_slicks", True)))
