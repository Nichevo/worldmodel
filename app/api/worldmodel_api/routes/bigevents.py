"""Big events (Events > Big events and the event screen): the list, one event with its checks, pictures and report,
opening one from the news, the map or the older list, and checking again now."""

from __future__ import annotations

from fastapi import Body, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse

from worldmodel_contract import local

from worldmodel_api import bigevents
from worldmodel_api.core import api


def _ev(eid: str) -> dict:
    try:
        return bigevents.get_event(eid)
    except KeyError:
        raise HTTPException(404, "no such event") from None


def _ctx():
    from worldmodel_api.core import _build_id, rows

    return rows, _build_id()


@api.get("/bigevents")
def bigevents_list():
    """Events being checked, past events with their saved checks, and news that might be an event."""
    out = bigevents.overview()
    out["on"] = bool(local.load_settings().get("bigevents_on", True))
    return out


@api.get("/bigevents/new")
def bigevents_new():
    """How many events are open and how many changes you have not looked at (Briefing card, pop-ups)."""
    return bigevents.new_count()


@api.get("/bigevents/layer")
def bigevents_layer(days: int = Query(90, ge=1, le=3650)):
    """The events being followed and those of the last `days` days as map points (the map layer "Big events")."""
    from datetime import UTC, datetime, timedelta

    since = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    feats = []
    for r in bigevents.index():
        if r.get("lon") is None or r.get("lat") is None:
            continue
        live = r.get("status") in ("open", "waiting")
        if not live and (r.get("time") or r.get("opened") or "") < since:
            continue
        size = r.get("size") or {}
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [float(r["lon"]), float(r["lat"])]}, "properties": {
            "id": r.get("id"), "name": r.get("name") or r.get("kind_name") or "Event", "kind": r.get("kind") or "OT",
            "kind_name": r.get("kind_name") or "Event", "time": r.get("time"), "status": r.get("status"), "live": live,
            "mag": size.get("mag"), "alert": r.get("alert"), "deaths_likely": r.get("deaths_likely"), "new": int(r.get("new") or 0),
            "news": r.get("news") or 0, "pictures": r.get("pictures") or 0, "country": r.get("country")}})
    return {"type": "FeatureCollection", "features": feats}


@api.post("/bigevents/look")
def bigevents_look():
    """Look at USGS, GeoNet and GDACS for new events now (then each new one is checked)."""
    rows, build = _ctx()
    return {"started": bigevents.look_now(rows, build)}


@api.get("/bigevents/older")
def bigevents_older(kind: str = Query("EQ", pattern=r"^(EQ|VO|TS)$"), country: str | None = Query(None, pattern=r"^[A-Z]{3}$"),
                    since: int = Query(1900, ge=1, le=2100), min_deaths: int = Query(100, ge=0, le=1_000_000)):
    """Older big quakes and eruptions the app holds (NOAA), to collect as events."""
    from worldmodel_api.core import rows

    return {"rows": bigevents.older(rows, kind, country, since, min_deaths)}


@api.post("/bigevents/open")
def bigevents_open(body: dict = Body(...), check: bool = True):
    """Open an event: {usgs: id} or {kind, lon, lat, day, title, size} (from the map or the older list)."""
    try:
        ev = bigevents.open_from(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"The event could not be opened ({exc})") from None
    if check and not ev.get("checks"):
        rows, build = _ctx()
        bigevents.check_now(ev["id"], rows, build)
    return ev


@api.post("/bigevents/from-news")
def bigevents_from_news(body: dict = Body(...), check: bool = True):
    """Open an event from a news item ({key}, or {headline, detail, date, entities} for one not kept):
    the official record within 2 days, or an event waiting for it."""
    key = str(body.get("key") or "")
    try:
        ev = bigevents.from_news(key, given=body)
    except KeyError:
        raise HTTPException(404, "no such news item (the news may have been fetched again)") from None
    if check:
        rows, build = _ctx()
        bigevents.check_now(ev["id"], rows, build)
    return ev


@api.get("/bigevents/compare")
def bigevents_compare(ids: str = Query(..., max_length=2000)):
    """Two or more kept events side by side: their latest figures and how the first estimate moved."""
    out = []
    for eid in [i for i in ids.split(",") if i][:6]:
        ev = _ev(eid)
        checks = bigevents.check_list(eid)
        first = next((c for c in reversed(checks) if c.get("deaths_likely")), None)
        out.append({**bigevents.summary(ev), "first_deaths_likely": first.get("deaths_likely") if first else None,
                    "first_picture_after": next((p["when"] for p in (ev.get("now") or {}).get("saved_pics") or [] if p["side"] == "after"), None),
                    "official": {k: ((ev.get("now") or {}).get("official") or {}).get(k) for k in ("mag", "depth_km", "felt", "max_mmi", "alert")},
                    "strong": sum(r["people"] for r in (((ev.get("now") or {}).get("official") or {}).get("pager") or {}).get("exposure") or [] if r["mmi"] >= 6),
                    "cost_likely": ((((ev.get("now") or {}).get("official") or {}).get("pager")) or {}).get("cost_likely"),
                    "aftershocks": len(((ev.get("now") or {}).get("official") or {}).get("aftershocks") or []),
                    "news": len((ev.get("now") or {}).get("news") or [])})
    return {"rows": out}


@api.get("/bigevents/{eid}")
def bigevents_one(eid: str, at: str | None = Query(None, pattern=r"^\d{8}T\d{6}$")):
    """One event as of its latest check, or as of an earlier saved check (at=)."""
    ev = _ev(eid)
    if at:
        try:
            ev = {**ev, "now": bigevents.check_at(eid, at), "at": at}
        except KeyError:
            raise HTTPException(404, "no such check") from None
    ev["working"] = eid in bigevents._working
    ev["kind_name"] = bigevents.KINDS.get(ev.get("kind"), "Event")
    ev["folder"] = str(bigevents.root() / eid)
    return ev


@api.get("/bigevents/{eid}/checks")
def bigevents_checks(eid: str):
    _ev(eid)
    return {"checks": bigevents.check_list(eid)}


@api.post("/bigevents/{eid}/check")
def bigevents_check(eid: str):
    _ev(eid)
    rows, build = _ctx()
    return {"started": bigevents.check_now(eid, rows, build)}


@api.post("/bigevents/{eid}/seen")
def bigevents_seen(eid: str):
    _ev(eid)
    return bigevents.mark_seen(eid)


@api.post("/bigevents/{eid}/status")
def bigevents_status(eid: str, body: dict = Body(...)):
    """Close an event (kept, no more checks) or open it again."""
    _ev(eid)
    try:
        return bigevents.set_status(eid, str(body.get("status") or ""))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@api.post("/bigevents/{eid}/zone")
def bigevents_zone(eid: str, body: dict = Body(default={})):
    """Watch the place as one of My zones (a circle round it), so weekly checks go on after 30 days."""
    from worldmodel_api import zonewatch

    ev = _ev(eid)
    if ev.get("lon") is None:
        raise HTTPException(422, "this event has no place yet")
    km = float(body.get("km") or (20 if ev["kind"] in ("EQ", "WF", "VO", "OT") else 25))
    try:
        z = zonewatch.add({"name": (ev.get("name") or "Event")[:60], "circle": {"lon": ev["lon"], "lat": ev["lat"], "km": km},
                           "kind": "circle", "group": "Events", "every": "weekly", "source": f"event:{eid}"})
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from None
    return z


@api.get("/bigevents/{eid}/pic/{name}")
def bigevents_pic(eid: str, name: str):
    _ev(eid)
    p = bigevents.pic_path(eid, name)
    if not p:
        raise HTTPException(404, "no such picture")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@api.get("/bigevents/{eid}/report", response_class=HTMLResponse)
def bigevents_report(eid: str):
    ev = _ev(eid)
    return HTMLResponse(bigevents.report_html(ev).replace("src='pics/", f"src='/api/v1/bigevents/{eid}/pic/"))
