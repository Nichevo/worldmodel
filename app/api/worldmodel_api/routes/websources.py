"""Web sources: every source read from web pages (scrape) or saved from your own browser
(verify), in one list, with buttons that run the same tools as scrape.bat and verify.bat as
app jobs, the queue of pages to save, and what the readers found when a page moved.

The lists come from files the data side writes (see worldmodel_contract.webpages); the app
runs no data-side code, it starts `worldmodel-data` jobs (worldmodel_api.upkeep)."""

from __future__ import annotations

import re
import time
from urllib.parse import urlparse

from fastapi import Body, HTTPException, Query, Request

from worldmodel_contract import catalogue, local
from worldmodel_contract import webpages as wp
from worldmodel_api import upkeep as upkeep_jobs
from worldmodel_api.core import api, rows

DROP_LIMIT = 300 * 1024 * 1024


def _state(r: dict) -> tuple[str, str]:
    """(state, short reason) for one source row."""
    if r["find"]:
        good = [f for f in r["find"].get("found") or [] if f.get("usable")]
        return "changed", "The layout changed; the app found a likely new place" if good else "The layout changed"
    run, chk = r["last_run"] or {}, r["check"] or {}
    if chk and not chk.get("ok"):
        return "stopped", chk.get("note") or "The last check found a problem"
    if run.get("stopped") or r["problem"]:
        if r["due_pages"]:
            return "due", f"{r['due_pages']} page{'s' if r['due_pages'] != 1 else ''} to save"
        return "stopped", run.get("stopped") or r["problem"] or ""
    if r["due_pages"] and (r["method"] in ("verify", "file") or not r["app_reads"]):
        return "due", f"{r['due_pages']} page{'s' if r['due_pages'] != 1 else ''} to save"
    if r["pages"] and all(p.get("saved_at") and not p.get("due") for p in r["pages"] if not p.get("only_by_name")) \
            and not r["app_reads"]:
        return "fresh", "Saved recently"
    return "fine", ""


@api.get("/web-sources")
def web_sources():
    """Every source read from web pages or saved from your own browser: how it comes, how its
    last run, check or save went, pages due, what was found when a page moved, and the job running."""
    listed = wp.read_json(wp.web_sources_path())
    meta = catalogue.sources()
    runs = local.read_scrape_log()
    checks = wp.read_json(wp.checks_path())
    finds = wp.finds()
    moves = wp.moves()
    loaded = {r["source_id"]: r["retrieved_at"] for r in rows(
        "SELECT source_id, max(retrieved_at) AS retrieved_at FROM vintages GROUP BY source_id")}
    failing = {p["source_id"]: p for p in local.problems() if p.get("kind") == "fetch" and p.get("open")}
    try:
        from worldmodel_api.routes.upkeep import fetch_methods_list
        ways = {r["source_id"]: r for r in fetch_methods_list()["sources"]}
    except Exception:  # noqa: BLE001 - written by the data side; may be missing
        ways = {}
    scraped = {x["source"]: x for x in listed.get("scrape") or []}
    pages: dict[str, list[dict]] = {}
    for x in listed.get("verify") or []:
        pages.setdefault(x["source"], []).append(x)
    order = list(scraped) + [s for s in pages if s not in scraped]
    order += [s.id for s in meta.values() if s.scraper and s.id not in order]
    out = []
    for sid in order:
        m = meta.get(sid)
        w = ways.get(sid) or {}
        ps = pages.get(sid, [])
        last = loaded.get(sid)
        r = {"source_id": sid, "name": m.name if m else sid, "short": m.short_name if m else sid,
             "site": urlparse((scraped.get(sid) or {}).get("check") or (ps[0]["url"] if ps else (m.url if m else ""))).netloc,
             "app_reads": sid in scraped, "names": (scraped.get(sid) or {}).get("names") or [],
             "on_demand": sid not in scraped and not ps, "run": m.scraper.run if m and m.scraper else "",
             "reads": m.scraper.reads if m and m.scraper else "", "method": w.get("method"), "why": w.get("why"),
             "retry_from": w.get("retry_from"), "pages": ps, "due_pages": sum(1 for p in ps if p.get("due")),
             "last_run": runs.get(sid), "last_loaded": str(last) if last else None, "check": checks.get(sid),
             "find": finds.get(sid), "moves": [{"from": k, **v} for k, v in (moves.get(sid) or {}).items()],
             "problem": (failing[sid].get("summary") or "the last refresh failed") if sid in failing else None}
        r["state"], r["state_note"] = _state(r)
        out.append(r)
    rank = {"changed": 0, "due": 1, "stopped": 2, "fine": 3, "fresh": 4}
    out.sort(key=lambda r: (rank[r["state"]], r["on_demand"], r["name"]))
    queue = wp.read_json(wp.queue_path())
    return {"written_at": listed.get("written_at"), "gap_seconds": local.load_settings().get("scrape_gap_seconds"),
            "sources": out, "queue": _queue_view(queue), "job": _job_brief()}


def _job_brief() -> dict:
    j = upkeep_jobs.status()
    return {k: j.get(k) for k in ("running", "kind", "label", "exit_code", "sources", "started_at", "finished_at")}


def _queue_view(q: dict) -> dict:
    opened = wp.opened()
    items = [{**i, "opened_at": opened.get(i["id"])} for i in q.get("items") or []]
    job = upkeep_jobs.status()
    running = bool(q.get("running")) and job.get("running") and job.get("kind") == "watch"
    return {"running": bool(running), "until": q.get("until"), "updated_at": q.get("updated_at"),
            "watching": q.get("watching") or [], "drop": q.get("drop"), "items": items, "notes": q.get("notes") or []}


@api.get("/web-sources/queue")
def web_queue():
    """The pages waiting to be saved and how each is doing (asked every few seconds by Pages to save)."""
    return {"queue": _queue_view(wp.read_json(wp.queue_path())), "job": _job_brief(),
            "due": [p for p in wp.read_json(wp.web_sources_path()).get("verify") or [] if p.get("due")]}


def _start(kind: str, sources: list[str]) -> dict:
    try:
        return upkeep_jobs.start(kind, sources)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    except OSError as exc:
        raise HTTPException(500, f"could not start it: {exc}")


def _known_pages() -> set[str]:
    return {p["id"] for p in wp.read_json(wp.web_sources_path()).get("verify") or []}


@api.post("/web-sources/run")
def web_run(change: dict = Body(...)):
    """Run a tool: {"kind": "scrape" | "check" | "watch" | "weblist", "sources": [...]}: read pages now
    (then build), check one page per site, wait for pages to save (page ids), or list them again."""
    kind = str(change.get("kind") or "")
    if kind not in ("scrape", "check", "watch", "weblist"):
        raise HTTPException(422, "kind is scrape, check, watch or weblist")
    raw = [str(x) for x in change.get("sources") or []]
    if kind == "watch":
        known = _known_pages()
        sources = [x for x in raw if x in known]
    elif kind == "weblist":
        sources = []
    else:
        listed = {x["source"] for x in wp.read_json(wp.web_sources_path()).get("scrape") or []}
        sources = [x for x in raw if x in listed]
        if raw and not sources:
            raise HTTPException(422, "none of those is read by the scraping tools")
    return _start(kind, sources)


def _ensure_watch(extra: list[str] | None = None) -> dict:
    """Start waiting for the due pages (and these) unless that is already going; another job running: say so."""
    job = upkeep_jobs.status()
    if job.get("running"):
        if job.get("kind") == "watch":
            if extra and not set(extra) <= set(job.get("sources") or []) and job.get("sources"):
                return {"note": "Already waiting for other pages; this one is added when you open the list again."}
            return {"note": "Watching"}
        return {"note": f"{job.get('label')} is running; the page will be picked up once you choose Start watching."}
    due = [p["id"] for p in wp.read_json(wp.web_sources_path()).get("verify") or [] if p.get("due")]
    ids = list(dict.fromkeys(due + (extra or [])))
    try:
        upkeep_jobs.start("watch", ids)
    except (RuntimeError, OSError) as exc:
        return {"note": str(exc)}
    return {"note": "Watching"}


@api.post("/web-sources/opened")
def web_opened(change: dict = Body(...)):
    """You opened a page from Pages to save ({"id"}): noted (a check page saved next is put against
    it), and the app starts waiting for the pages if it was not already."""
    pid = str(change.get("id") or "")
    if pid not in _known_pages():
        raise HTTPException(404, "no such page (open Web sources again)")
    wp.mark_opened(pid)
    return _ensure_watch([pid])


@api.post("/web-sources/open-all")
def web_open_all(change: dict = Body(default={})):
    """Open each due page (or the ids given) in this computer's own browser, a few seconds apart, and start waiting."""
    import threading
    import webbrowser

    listed = {p["id"]: p for p in wp.read_json(wp.web_sources_path()).get("verify") or []}
    ids = [x for x in change.get("ids") or [] if x in listed] or [k for k, p in listed.items() if p.get("due")]
    if not ids:
        return {"opened": 0, "note": "Nothing is due."}
    for pid in ids:
        wp.mark_opened(pid)

    def go():
        for i, pid in enumerate(ids):
            if i:
                time.sleep(3)
            webbrowser.open(listed[pid]["url"])

    threading.Thread(target=go, daemon=True).start()
    return {"opened": len(ids), **_ensure_watch(ids)}


@api.post("/web-sources/stop-watch")
def web_stop_watch():
    """Stop waiting for pages (what arrived stays; the rest stay due)."""
    path = wp.queue_stop_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("stop", encoding="utf-8")
    return {"stopping": True}


@api.post("/web-sources/load-arrived")
def web_load_arrived():
    """Stop waiting, then load the sources whose pages arrived and rebuild."""
    q = wp.read_json(wp.queue_path())
    sources = list(dict.fromkeys(i["source"] for i in q.get("items") or [] if i.get("status") == "arrived"))
    if not sources:
        raise HTTPException(409, "Nothing has arrived yet.")
    job = upkeep_jobs.status()
    if job.get("running") and job.get("kind") == "watch":
        web_stop_watch()
        for _ in range(20):  # the watcher looks every 2 seconds
            time.sleep(0.5)
            if not upkeep_jobs.status().get("running"):
                break
    return _start("load", sources)


@api.post("/web-sources/drop")
async def web_drop(request: Request, name: str = Query(..., max_length=200)):
    """A file you dropped on Pages to save (the request body is the file): put where the watcher
    sorts it by what is in it, and start watching if that was not going."""
    clean = re.sub(r"[^A-Za-z0-9 ._()-]", "_", name).strip(" .") or "dropped"
    if not re.search(r"\.(html?|js|json|xlsx?|csv|zip|pdf)$", clean, re.I):
        raise HTTPException(422, "Drop a saved page (.html or .htm) or the file the site gave you (.xlsx, .csv, .zip, .pdf).")
    body = await request.body()
    if not body:
        raise HTTPException(422, "The file is empty.")
    if len(body) > DROP_LIMIT:
        raise HTTPException(413, "That file is too large to drop here; save it into the source's var\\manual folder instead.")
    folder = wp.drop_dir()
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / clean
    dest.write_bytes(body)
    return {"saved": clean, **_ensure_watch()}


@api.put("/web-sources/moves")
def web_move(change: dict = Body(...)):
    """Use a new place for a page from now on: {"source_id", "url" (the old address), "to"}. Only a
    place the reader found for that page can be chosen."""
    sid, url, to = str(change.get("source_id") or ""), str(change.get("url") or ""), str(change.get("to") or "")
    f = wp.finds().get(sid)
    pick = next((x for x in (f or {}).get("found") or [] if x.get("url") == to), None)
    if not f or f.get("url") != url or not pick:
        raise HTTPException(404, "That find is no longer there (open Web sources again).")
    if not pick.get("usable"):
        raise HTTPException(422, "That place holds the data in another form; the reader needs a fix to read it.")
    wp.set_move(sid, url, to, pick.get("kind") or "")
    wp.drop_find(sid)
    return web_sources()


@api.delete("/web-sources/moves")
def web_unmove(source_id: str = Query(...), url: str = Query(...)):
    """Undo a moved page: read its usual address again."""
    if not wp.undo_move(source_id, url):
        raise HTTPException(404, "No such change.")
    return web_sources()


@api.post("/web-sources/finds/{source_id}/dismiss")
def web_dismiss(source_id: str):
    """None of the places found: keep the page for a code fix, and stop showing the find."""
    wp.drop_find(source_id)
    return web_sources()
