"""Satellite watches: possible dark ships, disasters and events, oil slicks, building and land changes, field watch."""

from __future__ import annotations

import threading
import time

from fastapi import Body, HTTPException, Query
from fastapi.responses import Response

from worldmodel_contract import local

from worldmodel_api import darkships, disasters, fieldwatch, landwatch, regionwatch, worthwatch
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
        return {"type": "FeatureCollection", "features": [], "note": "Dark ship watches are switched off (Settings > Satellite)."}
    from worldmodel_api import live

    hours, port_km = float(s.get("watch_dark_hours", 12) or 12), float(s.get("watch_dark_port_km", 20) or 20)
    # Kept a few minutes per view: each answer scans every saved ship's reports (about 2 s), and the map asks
    # again on every turn back to a view, on page changes and when the layer is ticked again.
    key = (round(west, 1), round(south, 1), round(east, 1), round(north, 1), days, hours, port_km)
    now = time.time()
    with _dark_lock:
        hit = _dark.get(key)
        if hit and now - hit[0] < DARK_KEEP:
            return hit[1]
    got = darkships.went_dark(live._store(), west, south, east, north, days=days, hours=hours, port_km=port_km,
                              port_near=lambda lon, lat, km: live.SHIPS.port_near(lon, lat, within_km=km))
    with _dark_lock:
        _dark[key] = (now, got)
        for k in [k for k, v in _dark.items() if now - v[0] >= DARK_KEEP]:
            del _dark[k]
    return got


DARK_KEEP = 300.0
_dark: dict[tuple, tuple[float, dict]] = {}
_dark_lock = threading.Lock()


MARK_KINDS = ("radar", "dark", "slick", "event", "built", "gone", "bare", "field", "region", "official", "heat", "meet", "lights", "crop", "mine", "zone", "project", "yard")


@api.get("/watch/marks")
def watch_marks():
    """Your marks on the watches' finds, and how often each watch was right."""
    return {"marks": darkships.marks(), "hit_rates": darkships.hit_rates()}


@api.post("/watch/marks")
def watch_mark(body: dict = Body(...)):
    """Mark one find right (yes), wrong (no) or clear it (mark null): {kind, id, mark, confidence?, lon?, lat?, label?}."""
    kind, item = str(body.get("kind") or ""), str(body.get("id") or "")
    if kind not in MARK_KINDS or not item:
        raise HTTPException(422, f"kind ({', '.join(MARK_KINDS)}) and id are needed")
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
        return {"rows": [], "notes": ["Disasters and events are switched off (Settings > Satellite)."]}
    from worldmodel_api import livekeep

    def read() -> dict:
        d = disasters.events(months, wait=60)
        if not d["rows"] and d["notes"]:  # neither site answered: the last copy stays
            raise RuntimeError(" ".join(d["notes"]))
        return d

    # the last list at once, a new one read behind every 15 minutes (each visit waited 8 s for GDACS and EMS)
    d = livekeep.KEEPER.get(f"disaster_list_{months}", read, 900, wait=60)
    if "rows" in d:
        return d
    return {"rows": [], "notes": ["GDACS and Copernicus EMS could not be read; tried again in a few minutes."], "attribution": ""}


@api.get("/watch/events/layer")
def watch_events_layer():
    """The same events as map points (last 3 months)."""
    if not _s().get("watch_disasters", True):
        return disasters.events_layer(False)
    from worldmodel_api import livekeep

    # the last copy at once, a new one read behind every 15 minutes (the first tick waited 8 s for GDACS and EMS)
    return livekeep.KEEPER.get("disaster_events", lambda: disasters.events_layer(True, wait=60), 900)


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
    """The events Maxar has released sharp pictures for, with where and when (from the app's index of Maxar's
    catalogue, read once a day), newest first; while the first read runs, just the names."""
    from worldmodel_api import maxar
    from worldmodel_contract import local

    on = bool(local.load_settings().get("maxar_on", True))
    try:
        rows = maxar.events_list(maxar.index(on))
        st = maxar.status() if on else {"state": "off"}
        if rows:
            return {"rows": rows, "status": st, "attribution": "Maxar and Vantor Open Data Program, Planet disaster data (CC BY-NC 4.0)", "error": st.get("error")}
        return {**disasters.maxar_events(), "status": st}
    except Exception as exc:  # noqa: BLE001
        return {"rows": [], "error": f"Maxar's list could not be read ({exc})"}


@api.get("/watch/maxar-layer")
def watch_maxar_layer():
    """Where Maxar, Vantor and Planet have pictures, as boxes (the map layer "New Maxar and Planet pictures"); new = first seen in the
    last 30 days. Read from the app's index (read again in the background once a day)."""
    from worldmodel_api import maxar
    from worldmodel_contract import local

    if not local.load_settings().get("maxar_on", True):
        return {"type": "FeatureCollection", "features": [], "note": "Maxar is switched off in Settings > Satellite"}
    try:
        rows = maxar.events_list(maxar.index())
    except Exception as exc:  # noqa: BLE001
        return {"type": "FeatureCollection", "features": [], "error": f"Maxar's list could not be read ({exc})"}
    feats = []
    for r in rows:
        b = r.get("box")
        if not b or len(b) != 4:
            continue
        w, s_, e, n = (float(x) for x in b)
        feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[w, s_], [e, s_], [e, n], [w, n], [w, s_]]]},
                      "properties": {"id": r["id"], "title": r["title"], "first": r.get("first"), "last": r.get("last"),
                                     "pictures": r.get("pictures"), "who": r.get("who"), "new": bool(r.get("new")), "first_seen": r.get("first_seen"),
                                     "lon": (r.get("centre") or [None, None])[0], "lat": (r.get("centre") or [None, None])[1]}})
    return {"type": "FeatureCollection", "features": feats}


@api.post("/watch/maxar/check")
def watch_maxar_check():
    """Read Maxar's catalogue now (waits up to a minute) instead of at the daily time."""
    from worldmodel_api import maxar

    with maxar._lock:
        maxar._state["tried"] = 0.0
        idx = maxar._state.get("index") or {}
        idx.pop("checked", None)
    maxar.index(True, wait=60)
    return maxar.status()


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


# ----------------------------------------------------------------------------- buildings and land
def _kinds(kinds: str | None) -> set[str] | None:
    k = {x for x in (kinds or "").split(",") if x in landwatch.PATCH_KINDS}
    return k or None


@api.get("/watch/land")
def watch_land(west: float, south: float, east: float, north: float):
    """Possible new buildings, buildings gone and new bare ground in a box (about 30 x 30 km at most), with
    built-up hectares per year; worked out in the background the first time (state working, done of)."""
    if not _s().get("watch_buildings", True):
        return {"state": "off", "error": "Building and land watches are switched off (Settings > Satellite)."}
    return landwatch.look(west, south, east, north)


@api.get("/watch/land/layer")
def watch_land_layer(west: float, south: float, east: float, north: float, kinds: str | None = None):
    """Map points for the patches already worked out in the window."""
    if not _s().get("watch_buildings", True):
        return {"type": "FeatureCollection", "features": [], "note": "Building and land watches are switched off (Settings > Satellite)."}
    return landwatch.layer(west, south, east, north, _kinds(kinds))


@api.get("/watch/linz-buildings")
def watch_linz(start: bool = False):
    """New Zealand: buildings in LINZ's outlines per district, kept each time they are counted (start=true counts now)."""
    if not _s().get("watch_linz_outlines", True):
        return {"rows": [], "error": "LINZ building counts are switched off (Settings > Satellite)."}
    return landwatch.linz_table(start)


# ----------------------------------------------------------------------------- field watch
def _field_id(fid: str) -> str:
    if not fieldwatch.valid_id(fid):
        raise HTTPException(404, "no such field")
    return fid


@api.get("/watch/fields")
def watch_fields():
    """Your fields with their latest greenness and flags."""
    if not _s().get("watch_fields", True):
        return {"fields": [], "working": None, "note": "Field watch is switched off (Settings > Satellite)."}
    return fieldwatch.overview()


@api.post("/watch/fields")
def watch_field_add(body: dict = Body(...)):
    """Add a field: {name, lon, lat, metres} for a square, or {name, geometry} for an outline. It is read at once."""
    s = _s()
    if not s.get("watch_fields", True):
        raise HTTPException(409, "Field watch is switched off (Settings > Satellite)")
    try:
        f = fieldwatch.add_field(str(body.get("name") or ""), body.get("geometry"), body.get("lon"), body.get("lat"),
                                 float(body.get("metres") or 200), limit=int(s.get("watch_fields_max", 50) or 50))
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    fieldwatch.check_due(force_id=f["id"])
    return f


@api.get("/watch/fields/{fid}")
def watch_field(fid: str):
    """One field: this year's greenness line against the past years', flags, and how many pictures were cloudy."""
    try:
        return fieldwatch.detail(_field_id(fid))
    except KeyError:
        raise HTTPException(404, "no such field")


@api.post("/watch/fields/{fid}/check")
def watch_field_check(fid: str):
    """Read the field's new pictures now (in the background)."""
    _field_id(fid)
    return {"started": fieldwatch.check_due(force_id=fid)}


@api.patch("/watch/fields/{fid}")
def watch_field_rename(fid: str, body: dict = Body(...)):
    try:
        return fieldwatch.rename_field(_field_id(fid), str(body.get("name") or ""))
    except KeyError:
        raise HTTPException(404, "no such field")


@api.delete("/watch/fields/{fid}")
def watch_field_remove(fid: str):
    if not fieldwatch.remove_field(_field_id(fid)):
        raise HTTPException(404, "no such field")
    return {"removed": fid}


@api.get("/watch/fields-layer")
def watch_fields_layer():
    """Your fields as map outlines, coloured by their flag."""
    if not _s().get("watch_fields", True):
        return {"type": "FeatureCollection", "features": []}
    feats = []
    for f in fieldwatch.overview()["fields"]:
        fl = f["flags"][0] if f["flags"] else None
        feats.append({"type": "Feature", "geometry": f["geometry"], "properties": {
            "id": f["id"], "name": f["name"], "ha": f["ha"], "ndvi": (f["latest"] or {}).get("ndvi"), "last": f["last"],
            "flag": fl["label"] if fl else None, "confidence": fl["confidence"] if fl else None,
            "colour": "#e8590c" if fl and fl["flag"] in ("bare", "drop") else "#2b8a3e" if fl else "#868e96"}})
    return {"type": "FeatureCollection", "features": feats}


# ----------------------------------------------------------------------------- worth a look
@api.get("/watch/worth-a-look")
def watch_worth_a_look(visit: bool = False, count: int | None = Query(None, ge=0, le=50)):
    """The best few new finds from every watch (Briefing card), with the quiet rules behind them.
    visit=true records a Briefing visit (finds older than the last visit and a week stop counting as new)."""
    return worthwatch.worth_a_look(count=count, visit=visit)


@api.post("/watch/worth-a-look/not-now")
def watch_not_now(body: dict = Body(...)):
    """Hides one find for a month: {id, size?}. It comes back sooner only if it grows by half."""
    fid = str(body.get("id") or "")
    if not fid or len(fid) > 300:
        raise HTTPException(422, "id is needed")
    size = body.get("size")
    return worthwatch.not_now(fid, float(size) if isinstance(size, (int, float)) else None)


@api.get("/watch/rules")
def watch_rules():
    """How loud each watch is: your checks, hit rates and what comes through to Worth a look."""
    return {"rules": worthwatch.rules(), "levels": list(worthwatch.LEVELS)}


@api.post("/watch/rules")
def watch_rule_set(body: dict = Body(...)):
    """Sets one watch by hand: {watch, level} with level auto, all, medium, high or off."""
    try:
        return worthwatch.set_level(str(body.get("watch") or ""), str(body.get("level") or ""))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.get("/watch/week-count")
def watch_week_count():
    """New finds this week that pass the quiet rules (for the Spotting menu item)."""
    if int(_s().get("worth_a_look_count", 5) or 0) <= 0:
        return {"count": 0}
    return {"count": worthwatch.week_count()}


# ----------------------------------------------------------------------------- regional field signals
@api.get("/watch/regions")
def watch_regions():
    """Every farming region's greenness against usual, with the rain and soil moisture check."""
    if not _s().get("watch_regions", True):
        return {"regions": [], "note": "Region signals are switched off (Settings > Satellite)."}
    return regionwatch.overview(settings=_s())


@api.get("/watch/regions/{rid}")
def watch_region(rid: str):
    if rid not in regionwatch.REGION_IDS:
        raise HTTPException(404, "no such region")
    from worldmodel_api import sathome
    from worldmodel_contract import sectors as sec

    out = regionwatch.detail(rid)
    out["sectors"] = [{"id": sid, "name": x["name"], "href": f"/sectors/{sid}", "prices": sec.price_ids(x)}
                      for sid in sathome.REGION_SECTORS.get(rid, ()) if (x := sec.sector(sid))]
    return out


@api.get("/watch/price-outlook")
def watch_price_outlook():
    """Long-term price forecasts (World Bank CMO, OECD-FAO Outlook) by price id, for the farming regions."""
    from worldmodel_api import priceoutlook

    out = priceoutlook.outlook()
    out["words"] = {pid: priceoutlook.forecast_words(out, pid) for pid in out["series"]}
    return out


@api.delete("/watch/regions/{rid}/samples/{fid}")
def watch_region_drop(rid: str, fid: str):
    """Takes a sample field out; another is picked on the next round."""
    if rid not in regionwatch.REGION_IDS or not fieldwatch.valid_id(fid):
        raise HTTPException(404, "no such sample field")
    try:
        regionwatch.drop_sample(rid, fid)
    except KeyError:
        raise HTTPException(404, "no such sample field")
    regionwatch.run_now(_s)
    return {"ok": True}


@api.post("/watch/regions/run")
def watch_regions_run():
    """Starts a round now: picks missing sample fields, reads due ones, refreshes rain, consents and growth areas."""
    if not _s().get("watch_regions", True):
        raise HTTPException(409, "Region signals are switched off (Settings > Satellite).")
    return {"started": regionwatch.run_now(_s), "working": regionwatch._STATE.get("working")}


@api.get("/watch/official")
def watch_official():
    """Built-up land added in NZ growth areas against homes consented in the district (Stats NZ)."""
    if not _s().get("watch_consents", True):
        return {"rows": [], "note": "The homes consented check is switched off (Settings > Satellite)."}
    return regionwatch.consents_check()


# ----------------------------------------------------------------------------- the Satellite home page
@api.get("/watch/home")
def watch_home(door: str = Query("near", pattern=r"^(near|news|commodity)$"), pick: str | None = Query(None, max_length=60),
               kind: str = Query("all", pattern=r"^[a-z]{1,12}$"), more: bool = False, sure: bool = True):
    """What changed, by where (near places you watch, in the news, for a commodity) and by kind of change."""
    from worldmodel_api import sathome
    from worldmodel_api.core import rows

    return sathome.home(rows, door=door, pick=pick, kind=kind, more=more, sure=sure)


@api.post("/watch/evidence")
def watch_evidence(body: dict = Body(...)):
    """What one card shows you to judge it by (pictures before and after, or a ship's track) and its one question.
    The body is the card's find as the home page gave it (only watch, place, time, size, ship and members are read)."""
    from worldmodel_api import evidence

    try:
        f = {"id": str(body["id"])[:400], "watch": str(body["watch"]), "lon": _f(body.get("lon")), "lat": _f(body.get("lat")),
             "when": str(body.get("when") or "")[:25] or None, "size": _f(body.get("size"))}
        sh = body.get("ship")
        if isinstance(sh, dict):
            f["ship"] = {"mmsi": int(sh["mmsi"]), "hours": _f(sh.get("hours")) or 0, "again_lon": _f(sh.get("again_lon")), "again_lat": _f(sh.get("again_lat"))}
        ms = body.get("members")
        if isinstance(ms, list) and ms:
            f["members"] = [{"lon": float(m["lon"]), "lat": float(m["lat"])} for m in ms[:60]]
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, f"bad find: {exc}")
    return evidence.for_find(f)


def _f(v) -> float | None:
    return None if v is None or v == "" else float(v)


@api.get("/watch/pic.jpg")
def watch_pic_jpg(lon: float = Query(..., ge=-180, le=180), lat: float = Query(..., ge=-85, le=85), zoom: int = Query(12, ge=2, le=17),
                  src: str = Query(..., max_length=120), size: int = Query(320, ge=128, le=640)):
    """One picture for a card (eox:YEAR, s2:ITEM or sat), centred on a point."""
    from worldmodel_api import evidence

    try:
        got = evidence.picture(lon, lat, zoom, src, size)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception as exc:  # noqa: BLE001 - the card says the picture could not be had
        raise HTTPException(503, f"The picture could not be had ({type(exc).__name__}).")
    if not got:
        raise HTTPException(404, "No picture of this place in that set.")
    return Response(got, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


# ----------------------------------------------------------------------------- what is inside a disaster
@api.get("/watch/inside")
def watch_inside(lon: float | None = None, lat: float | None = None, kind: str | None = Query(None, max_length=20),
                 ems: str | None = Query(None, pattern=r"^EMS[RN]\d{2,5}$"), name: str | None = Query(None, max_length=200),
                 west: float | None = None, south: float | None = None, east: float | None = None, north: float | None = None):
    """The people, farming and places inside an event's area (the EMS box when given, else a box round
    the point sized by the kind of event), or inside a box you give, and the commodities it matters to."""
    from worldmodel_api import inside
    from worldmodel_api.core import _build_id, rows

    if None not in (west, south, east, north):
        if not (west < east and south < north) or (east - west) * (north - south) > 400:
            raise HTTPException(422, "the box must run west to east and south to north, at most about 20 x 20 degrees")
        return inside.inside(rows, _build_id(), [west, south, east, north], "the box")
    if lon is None or lat is None:
        raise HTTPException(422, "give lon and lat (and kind), or a box")
    em = None
    if ems:
        try:
            em = disasters.ems_one(ems)
        except Exception:  # noqa: BLE001 - falls back to a box round the point
            em = None
    return inside.for_event(rows, _build_id(), {"id": ems, "name": name, "kind": kind, "lon": lon, "lat": lat}, em)


# ----------------------------------------------------------------------------- ships meeting at sea, fishing
@api.get("/watch/meetings")
def watch_meetings(west: float | None = None, south: float | None = None, east: float | None = None, north: float | None = None,
                   kind: str = Query("encounter", pattern=r"^(encounter|loitering)$"), days: int = Query(30, ge=1, le=90),
                   eez: str | None = Query(None, pattern=r"^\d{1,6}$")):
    """Global Fishing Watch encounters (two ships meeting) or loitering (one ship waiting about) in a
    box or sea zone over the last days, kept 12 hours. With no box: the watched spots."""
    from worldmodel_api import gfwevents

    if eez or None not in (west, south, east, north):
        if not eez and (east - west) * (north - south) > 900:
            raise HTTPException(422, "zoom in: the box can be at most about 30 x 30 degrees")
        got = gfwevents.events_kept(kind, days=days, box=None if eez else [west, south, east, north], eez=eez)
        return {**got, "kind": kind, "days": days}
    s = _s()
    spots = [{"name": "New Zealand's waters", "box": gfwevents.NZ_SEA[0]}]
    spots += [{"name": n, "box": b} for n, b in (s.get("sat_places") or {}).items()]
    spots += [{"name": n, "box": b} for n, b in gfwevents.STS_SPOTS.items()]
    finds = gfwevents.meeting_finds(gfwevents.meeting_boxes(s), fetch=False)
    return {"spots": spots, "finds": finds, "on": bool(s.get("watch_meetings", True)), "has_key": bool(darkships.token()),
            "attribution": gfwevents.ATTRIBUTION}


@api.get("/watch/fishing")
def watch_fishing(country: str = Query("NZL", pattern=r"^[A-Za-z]{3}$"), months: int = Query(12, ge=1, le=36)):
    """Hours of apparent fishing in a country's sea zones, by the boats' flags, month by month."""
    from worldmodel_api import gfwevents

    return {"country": country.upper(), "months": months, **gfwevents.fishing_in(country, months)}


@api.get("/watch/plants")
def watch_plants(sector: str | None = Query(None, pattern=r"^[a-z_]{2,30}$")):
    """Are the plants running: each watched refinery, LNG terminal and big fossil power plant, with
    whether heat was seen at it lately against its usual."""
    from worldmodel_api import plantheat
    from worldmodel_api.core import rows

    d = plantheat.kept()
    return {"rows": plantheat.table(rows, sector), "days_kept": len(d["read"]), "last_read": d["read"][-1] if d["read"] else None,
            "on": bool(_s().get("watch_plant_heat", True)), "attribution": plantheat.ATTRIBUTION}


@api.get("/watch/flares")
def watch_flares(country: str | None = Query(None, pattern=r"^[A-Z]{3}$")):
    """Gas flaring: the biggest flaring countries (World Bank tracker) and the biggest flares, with
    whether each is burning now (the plants-running watch's FIRMS hot spots)."""
    from worldmodel_api import flaring
    from worldmodel_api.core import rows

    return {**flaring.board(rows, country), "on": bool(_s().get("watch_plant_heat", True))}


@api.get("/watch/mines")
def watch_mines(country: str | None = Query(None, pattern=r"^[A-Z]{3}$")):
    """Mine activity: the watched mines' bare ground year by year, growing, steady or shrinking."""
    from worldmodel_api import minewatch
    from worldmodel_api.core import rows

    s = _s()
    places = s.get("sat_places") or {}
    return {"rows": minewatch.table(rows, places, country), **minewatch.progress(rows, places),
            "on": bool(s.get("watch_mines", True)), "attribution": minewatch.ATTRIBUTION}


# ----------------------------------------------------------------------------- night lights, crop health
@api.get("/watch/night-lights")
def watch_night_lights():
    """Night lights: your places this month against a year before, and disasters night by night."""
    from worldmodel_api import nightlights

    d = nightlights.kept()
    s = _s()
    return {"places": nightlights.place_table(s), "events": sorted(d["events"].values(), key=lambda e: e.get("when") or "", reverse=True),
            "latest": d.get("latest"), "has_key": bool(nightlights.token()), "on": bool(s.get("watch_night_lights", True)),
            "attribution": nightlights.ATTRIBUTION}


@api.get("/watch/crop-health")
def watch_crop_health(sector: str | None = Query(None, pattern=r"^[a-z_]{2,30}$")):
    """Crop health (NOAA Vegetation Health Index) for the main growers, latest week, by country with its provinces under stress."""
    from worldmodel_api import crophealth

    return {"rows": crophealth.board(sector), "watch": {k: list(v[1]) for k, v in crophealth.WATCH.items()},
            "on": bool(_s().get("watch_crop_health", True)), "page": crophealth.PAGE, "attribution": crophealth.ATTRIBUTION}
