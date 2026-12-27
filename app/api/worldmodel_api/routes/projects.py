"""Projects being built (Satellite > Things I watch > Projects being built): the projects watched,
each one's checks and pictures, the collection log and how the list has grown."""

from __future__ import annotations

from fastapi import Body, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from worldmodel_contract import local

from worldmodel_api import projectwatch
from worldmodel_api.core import api


def _pid(pid: str) -> str:
    if not projectwatch.valid_id(pid):
        raise HTTPException(404, "no such project")
    return pid


@api.get("/watch/projects")
def projects_list():
    """Every project watched (building, in review and history), with what the list needs to filter it."""
    return projectwatch.overview()


@api.get("/watch/projects/log")
def projects_log(days: int = 30):
    """The collection log: checks a day (clear, cloudy, failed), adds a day, what is due and waiting."""
    return projectwatch.collection_log(days=max(1, min(days, 365)))


@api.get("/watch/projects/growth")
def projects_growth():
    """Projects added and finished by month, life counts, storage, and the last 50 added."""
    return projectwatch.growth()


@api.get("/watch/projects/candidates")
def projects_candidates(most: int = 50):
    """The next projects the watch would add, in order (what the growth plan will take next)."""
    from worldmodel_api.core import rows

    s = local.load_settings()
    d = projectwatch.registry()
    have = {p["src"] for p in d["projects"].values()}
    near = [(p["kind"], p["lon"], p["lat"]) for p in d["projects"].values()]
    cands = projectwatch.candidates(rows)
    order = projectwatch.pick_order(cands, s, have, set(d["removed"]), near, projectwatch._live(d))
    return {"listed": len(cands), "would_add": len(order),
            "next": [{k: c.get(k) for k in ("id", "name", "kind", "size", "unit", "country", "sources", "lon", "lat")} for c in order[:max(1, min(most, 500))]]}


@api.get("/watch/projects-geojson")
def projects_geojson():
    """Every watched project as a dot (the map layer "Projects being built")."""
    return projectwatch.geojson()


@api.post("/watch/projects/add")
def projects_add(body: dict = Body(...)):
    """Watch as a project: {name, kind, lon, lat, size?, geometry?}."""
    try:
        return projectwatch.add_by_hand(body)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from None


@api.post("/watch/projects/add-now")
def projects_add_now(body: dict = Body(default={})):
    """Add the next {n} (1-50, default 10) in the queue straight away, outside the slow start, and
    check them at once."""
    from worldmodel_api.core import rows

    try:
        n = int((body or {}).get("n") or 10)
    except (TypeError, ValueError):
        raise HTTPException(400, "n must be a number") from None
    return projectwatch.add_now(rows, local.load_settings(), n)


@api.get("/watch/projects/{pid}")
def projects_detail(pid: str):
    try:
        return projectwatch.detail(_pid(pid))
    except KeyError:
        raise HTTPException(404, "no such project") from None


@api.post("/watch/projects/{pid}/answer")
def projects_answer(pid: str, body: dict = Body(...)):
    """Your answer to the project's question: {said: yes | no | unsure}."""
    try:
        return projectwatch.answer(_pid(pid), str(body.get("said") or ""))
    except KeyError:
        raise HTTPException(404, "no such project") from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@api.post("/watch/projects/{pid}/action")
def projects_action(pid: str, body: dict = Body(...)):
    """{what: stop | again | check | remove}. Remove keeps its pictures in its folder and never adds it again."""
    what = str(body.get("what") or "")
    try:
        p = projectwatch.action(_pid(pid), what)
    except KeyError:
        raise HTTPException(404, "no such project") from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    started = False
    if what == "check" and p:
        from worldmodel_api.core import rows

        started = projectwatch.check_now(pid, rows)
    return {"project": p, "started": started}


@api.get("/watch/projects/{pid}/files/{name}")
def projects_file(pid: str, name: str):
    """start.jpg or end.jpg."""
    try:
        p = projectwatch.file_of(_pid(pid), None, name)
    except KeyError:
        raise HTTPException(404, "no such file") from None
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@api.get("/watch/projects/{pid}/checks/{day}/{name}")
def projects_check_file(pid: str, day: str, name: str):
    """A saved picture or file of one check (report.html opens as a page)."""
    try:
        p = projectwatch.file_of(_pid(pid), day, name)
    except KeyError:
        raise HTTPException(404, "no such file") from None
    if name.endswith(".html"):
        return HTMLResponse(p.read_text(encoding="utf-8"))
    kinds = {".jpg": "image/jpeg", ".png": "image/png", ".geojson": "application/geo+json", ".csv": "text/csv", ".json": "application/json"}
    return FileResponse(p, media_type=kinds.get(p.suffix, "application/octet-stream"), headers={"Cache-Control": "max-age=86400"})
