"""Inside a city: its suburbs with their census figures, how busy its counting places are through the day, its main
roads' live speeds (New Zealand), and the vehicles counted in its traffic cameras."""

from __future__ import annotations

import httpx
from fastapi import HTTPException, Query
from fastapi.responses import FileResponse

from worldmodel_api import camcounts, camtrial, cityactivity, roadbusy, roadspeeds, skyline, suburbs
from worldmodel_api.cameras import CAMERAS
from worldmodel_api.routes.cities import DIST_KM, _city
from worldmodel_contract import local, nzdays
from worldmodel_contract import suburbs as S
from worldmodel_api.core import _has_cities, api, rows


ROADS_REACH_ON = 15.0   # km: a stretch that starts in the city can run on past it, with counters out there


def _people(c: dict) -> float | None:
    return c.get("population") or c.get("geonames_population")


def _with_people(c: dict) -> dict:
    return dict(c, population=_people(c))


def _kept_suburbs(c: dict) -> dict | None:
    return suburbs.kept(c["city_id"])


def _trial_public(st: dict) -> dict:
    if not st:
        return {"state": "none"}
    keep = ("city_id", "city", "started", "ends", "every_min", "way", "dark", "state", "error", "last_round", "finished", "stopped", "used", "running")
    out = {k: st.get(k) for k in keep if k in st}
    out["cameras"] = [{k: c.get(k) for k in ("id", "name", "about", "lat", "lon")} for c in st.get("cameras") or []]
    return out


def _week(week: str) -> str | None:
    if week and week not in nzdays.WEEKS:
        raise HTTPException(422, f"week must be one of: {', '.join(nzdays.WEEKS)}")
    return week or None


@api.get("/cities/{city_id}/inside")
def city_inside(city_id: str, week: str = ""):
    """What the city view needs first: the city, how far its suburbs reach, its counting places with their
    average weekday and weekend, the whole city's day, and the camera trial's state. week picks the kind of week
    New Zealand's road speeds are for (term, holidays or christmas; else this week's kind)."""
    c = _with_people(_city(city_id))
    km = S.radius_km(c["population"])
    kept = _kept_suburbs(c)
    act = cityactivity.city(float(c["lat"]), float(c["lon"]), km, (kept or {}).get("features"), _week(week))
    s = local.load_settings()
    return {"city": c, "radius_km": km, "activity": act, "trial": _trial_public(camtrial.TRIAL.state()), "counting": camcounts.of(str(c["city_id"])).on(),
            "suburbs_covered": S.covered(c["country_id"]), "suburbs_on": bool(s.get("city_suburbs_fetch", True)),
            "trial_settings": {k: s.get(k) for k in ("cam_trial_cameras", "cam_trial_hours", "cam_trial_every_min", "cam_trial_close")}}


@api.get("/cities/{city_id}/roads")
def city_roads(city_id: str):
    """The city's motorway and highway stretches with NZTA's live speed (New Zealand cities): their lines, speed now
    and full speed. NZTA's file is read again in the background when the last read is over four minutes old, so ask
    again after a few minutes; when nothing kept is recent enough to call now, this waits for that read. With it: what
    the app is learning or checking today, how much of each kind of week it has learned, and for each stretch the
    vehicles it carries on an average day (NZTA's counters) and the cameras along it (roadbusy.py)."""
    c = _with_people(_city(city_id))
    if c["country_id"] != "NZL":
        return {"state": "none", "features": []}
    s = local.load_settings()
    on = bool(s.get("road_speeds", True))
    reach = (float(c["lat"]), float(c["lon"]), S.radius_km(c["population"]) * 1.25)
    sites = cityactivity.speed_sites(reach)
    if on and not any(x["now"] for x in sites):
        roadspeeds.SPEEDS.fresh()
        sites = cityactivity.speed_sites(reach)
    elif on:
        roadspeeds.SPEEDS.fresh_soon()
    counters = cityactivity.road_counters((*reach[:2], reach[2] + ROADS_REACH_ON))
    busy = roadbusy.along(sites, counters, camcounts.sites())
    return {"state": "on" if on else "off", "at": sites[0]["now_at"] if sites else None, "source": roadspeeds.SOURCE,
            "link": roadspeeds.LINK, "every_min": s.get("road_speeds_every_min"), "used": roadspeeds.SPEEDS.status(),
            "today": roadspeeds.SPEEDS.today(s), "weeks": roadspeeds.SPEEDS.progress(s),
            "features": [{"type": "Feature", "geometry": {"type": "MultiLineString", "coordinates": x["line"]},
                          "properties": {k: x[k] for k in ("id", "name", "km", "full", "now")} | busy[x["id"]]} for x in sites]}


@api.get("/cities/{city_id}/suburbs")
def city_suburbs(city_id: str, fresh: bool = False):
    """The city's suburbs (New Zealand SA2s, England and Wales MSOAs) as map outlines with their census
    figures, read from Stats NZ or the ONS the first time (a few seconds) and kept 90 days."""
    c = _with_people(_city(city_id))
    if not local.load_settings().get("city_suburbs_fetch", True) and not _kept_suburbs(c):
        raise HTTPException(409, "Suburbs are switched off in Settings > Cities > Suburbs in the city view.")
    try:
        return suburbs.for_city(c, fresh=fresh)
    except suburbs.NotCovered as exc:
        raise HTTPException(404, str(exc))
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, f"Could not read the suburbs ({exc.__class__.__name__}: {str(exc)[:160]}). Try again later.")


@api.get("/cities/{city_id}/skyline")
def city_skyline(city_id: str):
    """The city's buildings 8 m or taller within 10 km of its centre (from the map detail's close-in tiles), for
    the 3D view from far out. Read once (a minute or so, in the background: the answer says working until then),
    kept 90 days."""
    if not local.load_settings().get("city_skyline", True):
        return {"state": "off", "features": []}
    try:
        return skyline.for_city(_with_people(_city(city_id)))
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Could not read the map tiles ({exc.__class__.__name__}).")


@api.get("/cities/inside/buildings")
def city_buildings():
    """Where the browser reads what each building is from: the newest Overture Maps buildings tiles (PMTiles),
    found the first time and checked again weekly. Off in Settings: none."""
    if not local.load_settings().get("city_building_kinds", True):
        return {"url": None, "note": "Building kinds are switched off in Settings > Inside a city."}
    return suburbs.overture_buildings()


@api.get("/cities/inside/near")
def city_near(lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-180, le=180), km: float = Query(25, gt=0, le=100)):
    """The city whose Inside the city view fits a map centred here: the biggest city (50,000 people or more)
    within km, else none. The main map offers it once you zoom in."""
    if not _has_cities():
        return {"city": None}
    got = rows(f"""SELECT * FROM (SELECT c.city_id, c.name, c.country_id, c.lat, c.lon, coalesce(c.population, 0) AS population,
                       {DIST_KM} AS km FROM cities c WHERE coalesce(c.population, 0) >= 50000 AND c.lat IS NOT NULL
                       AND c.lat BETWEEN ? AND ?)
                   WHERE km <= ? ORDER BY population DESC LIMIT 1""", [lat, lat, lon, lat - km / 100, lat + km / 100, km])
    if not got:
        return {"city": None}
    c = got[0]
    return {"city": {**c, "km": round(c["km"], 1), "suburbs": S.covered(c["country_id"])}}


@api.get("/cities/inside/place/{place_id:path}")
def city_place(place_id: str, need: int = Query(2, ge=1, le=8), start: int = Query(7, ge=0, le=23),
               end: int = Query(18, ge=1, le=24), weekend: bool = False, week: str = ""):
    """One counting place: its last seven days (a road's usual week) hour by hour against its own average (unusual hours marked),
    its average weekday and weekend, and its quietest stretches of `need` hours between `start` and `end`."""
    site = cityactivity.site(place_id, _week(week))
    if not site:
        raise HTTPException(404, "No such counting place")
    out = cityactivity.squares(site) if site.get("hourly") else cityactivity.summary(site)
    out["quiet"] = cityactivity.quiet(site, need, start, end, weekend) if site.get("hourly") else []
    return out


def _nzta_cameras() -> list[dict]:
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        cams, err = CAMERAS._source("nzta", client)
    if not cams:
        raise HTTPException(502, err or "Could not read NZTA's camera list.")
    return cams


@api.get("/cities/{city_id}/camcounts")
def camcounts_state(city_id: str):
    """Counting the vehicles in all of a New Zealand city's traffic cameras: whether it is on, what it has learned and
    used, today's checks, the city's day by hour, and what a day of it costs (also before it is started)."""
    c = _with_people(_city(city_id))
    s = local.load_settings()
    if c["country_id"] != "NZL":
        return {"state": "none", "cameras": 0}
    got = camcounts.of(str(c["city_id"])).state(s)
    if got["state"] == "none":
        near = camtrial.pick_cameras(_nzta_cameras(), float(c["lat"]), float(c["lon"]), S.radius_km(c["population"]) * camcounts.REACH, 1000)
        got.update(cameras=len(near), cost=camcounts.cost(len(near), s))
    return dict(got, allowed=bool(s.get("cam_counts", True)))


@api.post("/cities/{city_id}/camcounts")
def camcounts_start(city_id: str):
    """Start counting in all of a New Zealand city's cameras. It goes on, also after a restart, until it is stopped."""
    c = _with_people(_city(city_id))
    if not local.load_settings().get("cam_counts", True):
        raise HTTPException(409, "Counting in all cameras is switched off in Settings > Inside a city.")
    if c["country_id"] != "NZL":
        raise HTTPException(422, "The counting uses NZTA's cameras, so it runs in New Zealand cities only.")
    if camtrial.TRIAL.state().get("state") == "running":
        raise HTTPException(409, "The camera trial is running: stop it first.")
    try:
        camcounts.of(str(c["city_id"])).start(c, _nzta_cameras())
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    camcounts.RUNNER.now.set()
    return camcounts_state(city_id)


@api.post("/cities/{city_id}/camcounts/stop")
def camcounts_stop(city_id: str):
    """Stop counting. What it has learned stays."""
    camcounts.of(str(_city(city_id)["city_id"])).stop()
    return camcounts_state(city_id)


@api.get("/camtrial")
def camtrial_state():
    """The camera counting trial: which cameras, when it ends, and what it has used so far."""
    return _trial_public(camtrial.TRIAL.state())


@api.post("/cities/{city_id}/camtrial")
def camtrial_start(city_id: str):
    """Start the camera counting trial in a city: the number of cameras, hours and minutes between pictures
    come from Settings > Cities. New Zealand cities only (NZTA's cameras)."""
    c = _with_people(_city(city_id))
    if not local.load_settings().get("cam_trial", True):
        raise HTTPException(409, "The camera counting trial is switched off in Settings > Cities.")
    if c["country_id"] != "NZL":
        raise HTTPException(422, "The counting trial uses NZTA's cameras, so it runs in New Zealand cities only.")
    cams = _nzta_cameras()
    if camcounts.any_on():
        raise HTTPException(409, "All the cameras are being counted already: stop that first.")
    try:
        return _trial_public(camtrial.TRIAL.start(c, local.load_settings(), cams))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@api.post("/camtrial/stop")
def camtrial_stop():
    return _trial_public(camtrial.TRIAL.stop())


@api.get("/camtrial/picture")
def camtrial_picture(cam: str, hour: str = ""):
    """A kept picture from the counting or a trial: the camera's picture in that local hour (YYYY-MM-DD-HH, or just HH for the
    latest such), else its latest."""
    p = camcounts.picture(cam, hour) or camtrial.picture(cam, hour)
    if not p:
        raise HTTPException(404, "No picture kept for that camera yet")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=300"})

