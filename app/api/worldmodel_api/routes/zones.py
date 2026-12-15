"""My zones (Satellite page): zones you draw, their checks, pictures and reports; and the refresh timetables."""

from __future__ import annotations

import os
import sys
from datetime import date

from fastapi import Body, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from worldmodel_contract import local

from worldmodel_api import zonewatch
from worldmodel_api.core import api


def _zone(zid: str) -> dict:
    if not zonewatch.valid_id(zid):
        raise HTTPException(404, "no such zone")
    try:
        return zonewatch.get_zone(zid)
    except KeyError:
        raise HTTPException(404, "no such zone") from None


@api.get("/watch/zones")
def zones_list():
    """Every zone with its last check, next check and folder; and whether checks are running now."""
    return zonewatch.overview()


@api.post("/watch/zones")
def zones_add(body: dict = Body(...), check: bool = True):
    """A new zone ({name, geometry | circle {lon, lat, km} | bbox, kind, group, colour, every, day, checks, alert, source});
    its first check starts at once unless check=false."""
    try:
        z = zonewatch.add(body)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from None
    if check and local.load_settings().get("zones_on", True):
        from worldmodel_api.core import rows

        zonewatch.check_now(z["id"], rows=rows)
    return z


@api.put("/watch/zones/{zid}")
def zones_update(zid: str, body: dict = Body(...)):
    _zone(zid)
    try:
        return zonewatch.update(zid, body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@api.delete("/watch/zones/{zid}")
def zones_remove(zid: str):
    z = _zone(zid)
    folder = str(zonewatch.zone_dir(z))
    zonewatch.remove(zid)
    return {"removed": True, "folder": folder, "note": f"Its saved checks are still in {folder}."}


@api.post("/watch/zones/{zid}/check")
def zones_check(zid: str):
    _zone(zid)
    from worldmodel_api.core import rows

    return {"started": zonewatch.check_now(zid, rows=rows)}


@api.post("/watch/zones/check-all")
def zones_check_all():
    from worldmodel_api.core import rows

    return {"started": zonewatch.check_all_now(rows=rows)}


@api.get("/watch/zones/{zid}/checks")
def zones_checks(zid: str):
    z = _zone(zid)
    return {"zone": z, "checks": zonewatch.checks(z), "state": zonewatch.state(z), "folder": str(zonewatch.zone_dir(z))}


@api.get("/watch/zones/{zid}/checks/{day}")
def zones_check_detail(zid: str, day: str):
    z = _zone(zid)
    try:
        return zonewatch.check_detail(z, day)
    except KeyError:
        raise HTTPException(404, "no check that day") from None


@api.get("/watch/zones/{zid}/checks/{day}/{name}")
def zones_check_file(zid: str, day: str, name: str):
    """A saved picture or file of one check (report.html opens as a page)."""
    z = _zone(zid)
    try:
        p = zonewatch.check_file(z, day, name)
    except KeyError:
        raise HTTPException(404, "no such file") from None
    if name.endswith(".html"):  # its pictures are beside it, so they load from this same folder of calls
        return HTMLResponse(p.read_text(encoding="utf-8"))
    kinds = {".jpg": "image/jpeg", ".png": "image/png", ".geojson": "application/geo+json", ".csv": "text/csv", ".json": "application/json"}
    return FileResponse(p, media_type=kinds.get(p.suffix, "application/octet-stream"), headers={"Cache-Control": "max-age=86400"})


@api.post("/watch/zones/{zid}/open-folder")
def zones_open_folder(zid: str, request: Request, day: str | None = None):
    """Opens the zone's folder (or one check's) in Explorer, on the PC the app runs on (asked from that PC only)."""
    from worldmodel_api import public_api

    z = _zone(zid)
    folder = zonewatch.zone_dir(z) / day if day and zonewatch._DAY.match(day) else zonewatch.zone_dir(z)
    if not public_api.is_local(request) or sys.platform != "win32":
        return {"opened": False, "folder": str(folder)}
    try:
        os.startfile(str(folder))  # noqa: S606 - the user's own folder, from the user's own PC
        return {"opened": True, "folder": str(folder)}
    except OSError as exc:
        return {"opened": False, "folder": str(folder), "error": str(exc)}


@api.get("/watch/zones-geojson")
def zones_geojson():
    """Every zone's outline, with its last result (the map layer "My zones")."""
    out = zonewatch.overview()
    feats = []
    for z in out["zones"]:
        last = z.get("last") or {}
        feats.append({"type": "Feature", "geometry": z["geometry"], "properties": {
            "id": z["id"], "name": z["name"], "group": z.get("group") or "", "colour": z.get("colour"), "km2": z["km2"],
            "summary": last.get("summary") or ("Not checked yet" if not z.get("checked") else ""), "day": last.get("day"),
            "confidence": last.get("confidence") or "", "cloudy": bool(last.get("cloudy")),
            "state": "new" if not last.get("day") else "cloudy" if last.get("cloudy") else "changed" if last.get("confidence") else "same",
            "picture": f"/api/v1/watch/zones/{z['id']}/checks/{last['day']}/after.jpg" if last.get("day") and not last.get("cloudy") else None}})
    return {"type": "FeatureCollection", "features": feats}


@api.get("/watch/zones-export")
def zones_export(format: str = "geojson"):  # noqa: A002
    if format == "kml":
        return Response(zonewatch.export_kml(), media_type="application/vnd.google-earth.kml+xml",
                        headers={"Content-Disposition": "attachment; filename=my-zones.kml"})
    return Response(__import__("json").dumps(zonewatch.export_geojson()), media_type="application/geo+json",
                    headers={"Content-Disposition": "attachment; filename=my-zones.geojson"})


@api.post("/watch/zones-import")
def zones_import(body: dict = Body(...)):
    """Outlines from a KML or GeoJSON file's text ({text, group, preview}): preview lists them; otherwise each becomes a zone."""
    try:
        found = zonewatch.parse_import(str(body.get("text") or ""))
    except Exception as exc:  # noqa: BLE001 - a file that is not GeoJSON or KML
        raise HTTPException(400, f"could not read that file as GeoJSON or KML: {str(exc)[:200]}") from None
    if body.get("preview"):
        return {"found": [{"name": f["name"], "km2": round(zonewatch.area_km2(f["geometry"]), 2)} for f in found]}
    added, problems = [], []
    for f in found:
        try:
            added.append(zonewatch.add({"name": f["name"], "geometry": f["geometry"], "kind": "file", "group": body.get("group") or "Imported"}))
        except ValueError as exc:
            problems.append(f"{f['name']}: {exc}")
    return {"added": added, "problems": problems}


@api.get("/watch/zones-month")
def zones_month(month: str | None = None, page: bool = False):
    """Every zone's checks in a month (YYYY-MM, default this month); page=true answers the summary page (also saved in the zones folder)."""
    month = month or date.today().isoformat()[:7]
    try:
        if page:
            zonewatch.month_html(month)  # kept in the zones folder too
            return HTMLResponse(zonewatch.month_html(month, prefix="zones-month/file/"))
        return zonewatch.month_summary(month)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@api.get("/watch/zones-month/file/{folder}/{day}/{name}")
def zones_month_file(folder: str, day: str, name: str):
    """Pictures the month's summary page links to (by the zone's folder name)."""
    z = next((z for z in zonewatch.zones() if zonewatch.zone_dir(z).name == folder), None)
    if not z:
        raise HTTPException(404, "no such zone")
    return zones_check_file(z["id"], day, name)


# ============================================================================= timetables
def _timetables() -> dict:
    from worldmodel_contract import timetables as tt

    s = local.load_settings()
    d = tt.load()
    now = tt.local_now()
    schedule = {"on": s.get("schedule_on", True), "often": s.get("schedule_often", "daily"), "day": s.get("schedule_day", "sun"),
                "time": s.get("schedule_time", "03:00")}
    seen = d.get("seen") or {}
    names = {}
    try:
        names = {k: (getattr(v, "name", None) or k) for k, v in catalogue_sources().items()}
    except Exception:  # noqa: BLE001
        pass
    out = []
    for g, info in tt.GROUPS.items():
        st = tt.group_setting(d, g)
        run = (d.get("runs") or {}).get(g) or {}
        nxt = None
        if st["every"] == "zones":
            zs = zonewatch.overview(s)["zones"]
            nxt = min((z["next"] for z in zs), default=None)
        elif st["every"] != "release":
            n = tt.next_run(st, run.get("at"), now, schedule)
            nxt = n.isoformat(timespec="minutes") if n else None
        members = sorted(k for k, v in seen.items() if v == g)
        out.append({"id": g, "label": info["label"], "what": info["what"], **st, "every_label": tt.EVERY_LABEL.get(st["every"], st["every"]),
                    "last": run.get("at"), "result": run.get("result"), "next": nxt, "sources": members,
                    "source_names": [names.get(k, k) for k in members], "movable": g in tt.SOURCE_GROUPS})
    return {"on": bool(s.get("timetables_on", True)), "hidden": bool(s.get("timetables_hidden", True)), "schedule_on": bool(s.get("schedule_on", True)),
            "groups": out, "moved": d.get("moved") or {}, "every": [{"id": e, "label": tt.EVERY_LABEL[e]} for e in tt.EVERY
                                                                     if e not in ("zones", "schedule", "release")],
            "known": bool(seen), "source_groups": list(tt.SOURCE_GROUPS)}


def catalogue_sources() -> dict:
    from worldmodel_contract import catalogue

    return catalogue.sources()


@api.get("/timetables")
def timetables_get():
    """Each timetable: what it runs, how often, its last and next run; and the sources moved by hand."""
    return _timetables()


@api.put("/timetables")
def timetables_put(body: dict = Body(...)):
    """Change a timetable ({group, every, at, day}) or move a source ({source, to}; to null puts it back)."""
    from worldmodel_contract import timetables as tt

    d = tt.load()
    try:
        if body.get("source"):
            if str(body["source"]) not in catalogue_sources():
                raise ValueError("no such source")
            tt.move(d, str(body["source"]), body.get("to"))
            seen = d.get("seen") or {}
            if body.get("to"):
                seen[str(body["source"])] = body["to"]
            d["seen"] = seen
        else:
            g = str(body.get("group") or "")
            if g in ("everything", "zones"):
                raise ValueError("that timetable is set elsewhere (Scheduled refresh, or each zone)")
            tt.set_group(d, g, body.get("every"), body.get("at"), body.get("day"))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    tt.save(d)
    return _timetables()


@api.post("/timetables/{group}/run")
def timetables_run(group: str):
    """Runs one timetable now: its sources as a refresh job, or the zones and fields that are due."""
    from worldmodel_contract import timetables as tt

    from worldmodel_api import upkeep as upkeep_jobs
    from worldmodel_api.core import rows

    if group not in tt.GROUPS:
        raise HTTPException(404, "no such timetable")
    if group == "zones":
        return {"started": zonewatch.check_now(None, rows=rows), "what": "zones that are due"}
    if group == "fields":
        from worldmodel_api import fieldwatch

        return {"started": fieldwatch.check_due(), "what": "fields that are due"}
    srcs = sorted(k for k, v in (tt.load().get("seen") or {}).items() if v == group)
    if group == "everything":
        srcs = []  # the plain refresh: every source that is due by its own wait (not all of them at once)
    elif not srcs:
        raise HTTPException(409, "the sources in that timetable are known after the next refresh")
    try:
        job = upkeep_jobs.start("refresh", srcs)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None
    d = tt.load()
    tt.note_run(d, group, tt.local_now(), "started by hand")
    tt.save(d)
    return {"started": True, "job": job}
