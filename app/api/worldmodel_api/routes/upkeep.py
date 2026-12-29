"""Storage, the refresh log and looking after the sources."""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import date, timedelta
from pathlib import Path

from fastapi import Body, HTTPException, Query, Request

from worldmodel_contract import catalogue, local
from worldmodel_api import busy, numbeo, offload, relationships, userdata, wiki
from worldmodel_api import upkeep as upkeep_jobs
from worldmodel_api import core
from worldmodel_api.core import api, rows
from worldmodel_api.warehouse import WarehouseError


# ----------------------------------------------------------------------------- storage, refresh log
@api.get("/storage")
def storage():
    """Disk use of the data folder by category against the limits in Settings, with warning levels.
    Counted on a thread of its own every 15 minutes at most (each count walks the whole data folder, a minute
    or two with hundreds of GB on Windows, and pages that stay open ask every few minutes, so at two minutes
    the walk never stopped and slowed everything else reading the disk); meanwhile the last count is answered."""
    import time

    key = (str(local.home()), json.dumps(local.load_settings(), sort_keys=True, default=str), int(time.time() // STORAGE_EVERY))
    if not _storage_kept.has_value:
        _storage_from_disk(key[0])
    return _storage_kept.get(key, lambda: offload.run(local.storage, max_age=STORAGE_EVERY))


STORAGE_EVERY = 900  # seconds between counts of the data folder


def _storage_file() -> Path:
    return local.home() / "cache" / "storage_last.json"


def _storage_from_disk(home: str) -> None:
    """The last count, kept on disk, answered after a restart while the first new count is made (it walks the
    whole data folder: a minute and a half on a big one, and every page's storage banner waited for it)."""
    try:
        d = json.loads(_storage_file().read_text(encoding="utf-8"))
        if d.get("home") == home and isinstance(d.get("value"), dict):
            _storage_kept.seed((home, "", 0), d["value"])
    except (OSError, ValueError):
        pass


def _storage_to_disk(key, value) -> None:
    try:
        local.save_json(_storage_file(), {"home": key[0], "value": value}, default=str)
    except (OSError, TypeError, ValueError):
        pass


# The last count is answered while a new one is made, also after a setting changed (it used to be thrown away then,
# and 13 of 23 asks on a busy day answered "still working"). The count runs in the helper program (offload.py).
_storage_kept = busy.Kept("the size of the data folder", stale_ok=lambda old, new: old is not None and old[0] == new[0],
                          on_done=_storage_to_disk)


@api.get("/storage/expiring")
def storage_expiring(all: bool = Query(False)):
    """Saved data close to the age (or count) its Settings keep it for: planes, ships, ship
    schedules, news, the History log and backups. all=true lists every store, warned or not."""
    from worldmodel_api import keeping

    return keeping.expiring(everything=all)


@api.post("/storage/expiring/{key}/keep")
def storage_expiring_keep(key: str):
    """Keep as is: no warning for this store until its setting changes."""
    from worldmodel_api import keeping

    try:
        keeping.keep_as_is(key)
    except KeyError:
        raise HTTPException(404, f"Nothing saved under {key} to warn about")
    return keeping.expiring()


@api.post("/storage/free-up")
def free_up(keep: int = Query(2, ge=1, le=10)):
    """Delete old raw downloads, keeping the newest `keep` per source. Never vintages or builds."""
    return local.free_raw(keep=keep)


@api.get("/refresh-log")
def refresh_log():
    """One record per refresh or build, oldest first (see worldmodel_data.monitor)."""
    return local.read_refresh_log()


@api.get("/memory-runs")
def memory_runs():
    """Memory used by each refresh and build (newest first), per stage, with a note when one used far more than
    usual or left the PC short of memory (worldmodel_api.memory_runs)."""
    from worldmodel_api import memory_runs as mr

    return mr.listing()


@api.get("/memory-runs/{name}")
def memory_run(name: str):
    """One refresh or build's memory in full: every stage and its memory over time."""
    from worldmodel_api import memory_runs as mr

    found = mr.run(name)
    if found is None:
        raise HTTPException(404, "No memory record by that name")
    return found


@api.get("/builds")
def builds_list():
    """The builds kept on disk (newest first) with their step times, and step times of past builds."""
    from worldmodel_api import builds

    return builds.listing()


@api.post("/builds/{build_id}/use")
def builds_use(build_id: str):
    """Go back to a kept build: the app reads it from now until the next build is made."""
    from worldmodel_api import builds

    try:
        return builds.use(build_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@api.get("/manual-files")
def manual_files():
    """Files you save by hand: each source that needs one always (by_hand) or when its site
    refuses a refresh, with where to get it, what is in its var/manual folder, when it was
    last loaded, and whether anything needs doing now."""
    from datetime import datetime, timezone
    folder_root = local.home() / "manual"
    loaded = {r["source_id"]: r["retrieved_at"] for r in rows(
        "SELECT source_id, max(retrieved_at) AS retrieved_at FROM vintages GROUP BY source_id")}
    failing = {p["source_id"]: p for p in local.problems() if p.get("kind") == "fetch" and p.get("open")}
    out = []
    for s in catalogue.sources().values():
        if not s.manual:
            continue
        folder = folder_root / s.id
        files = sorted((f for f in folder.iterdir() if f.is_file() and not f.name.startswith(("_", ".", "~$"))),
                       key=lambda f: f.stat().st_mtime, reverse=True) if folder.is_dir() else []
        last = loaded.get(s.id)
        last_dt = datetime.fromisoformat(str(last)) if last else None
        if last_dt and last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        newest = datetime.fromtimestamp(files[0].stat().st_mtime, timezone.utc) if files else None
        if newest and (last_dt is None or newest > last_dt):
            todo, why = "load", f"{files[0].name} is in the folder but not loaded yet"
        elif s.manual.by_hand and last is None and not s.manual.optional:
            todo, why = "download", "Not loaded yet"
        elif s.id in failing:
            todo, why = "download", f"The last refresh could not download it ({failing[s.id].get('summary') or 'refused'})"
        else:
            todo, why = None, ""
        out.append({"source_id": s.id, "name": s.name, "by_hand": s.manual.by_hand, "optional": s.manual.optional, "get": s.manual.get,
                    "what": s.manual.what, "cadence": s.cadence, "folder": f"var\\manual\\{s.id}",
                    "files": [f.name for f in files[:5]], "last_loaded": str(last) if last else None,
                    "todo": todo, "why": why, "command": f".\\load.bat {s.id}"})
    out.sort(key=lambda r: (r["todo"] is None, not r["by_hand"], r["name"]))
    return out


@api.get("/scrapers")
def scrapers():
    """Sources read from web pages (the scraping tools): how each runs, what it reads, the
    setting that governs it, when it last ran, how far it got and why it stopped, if it did."""
    settings = local.load_settings()
    runs = local.read_scrape_log()
    loaded = {r["source_id"]: r["retrieved_at"] for r in rows(
        "SELECT source_id, max(retrieved_at) AS retrieved_at FROM vintages GROUP BY source_id")}
    failing = {p["source_id"]: p for p in local.problems() if p.get("kind") == "fetch" and p.get("open")}
    out = []
    for s in catalogue.sources().values():
        if not s.scraper:
            continue
        today = None
        if s.id == "numbeo":
            b = numbeo.budget()
            today = f"{b['used']} of {b['limit']} pages today"
        elif s.id == "wikipedia":
            c, t, e = wiki.budget("countries"), wiki.budget("cities"), wiki.budget("empires")
            today = (f"{c['used']} of {c['limit']} countries, {t['used']} of {t['limit']} cities and "
                     f"{e['used']} of {e['limit']} empires today")
        last = loaded.get(s.id)
        prob = failing.get(s.id)
        out.append({"source_id": s.id, "name": s.name, "run": s.scraper.run, "reads": s.scraper.reads,
                    "setting": s.scraper.setting or None,
                    "setting_value": settings.get(s.scraper.setting) if s.scraper.setting else None,
                    "last_run": runs.get(s.id), "last_loaded": str(last) if last else None, "today": today,
                    "problem": (prob.get("summary") or "the last refresh failed") if prob else None})
    out.sort(key=lambda r: (r["problem"] is None and not (r["last_run"] or {}).get("stopped"), r["name"]))
    return {"gap_seconds": settings.get("scrape_gap_seconds"), "sources": out}


@api.get("/fetch-methods")
def fetch_methods_list():
    """How each source is fetched: what it can do (refresh from the site, verify.bat in your
    browser, your own file), what you chose, what Automatic chose and why, and how its last
    refresh went. Written by the data side on every refresh and update.bat."""
    from worldmodel_contract import fetch_methods as fm
    state = fm.read_state()
    choices = fm.read_choices()
    meta = catalogue.sources()
    last: dict[str, dict] = {}
    for run in local.read_refresh_log():
        for s in run.get("sources") or []:
            if s.get("source_id"):
                last[s["source_id"]] = {"at": run.get("started_at"), "status": s.get("status"),
                                        "note": s.get("error") or s.get("note") or ""}
    out = []
    for sid, e in sorted((state.get("sources") or {}).items()):
        can = [m for m in e.get("can") or [] if m in fm.METHODS]
        choice = choices.get(sid) if choices.get(sid) in can else None
        auto = e.get("auto") if e.get("auto") in can else None
        m = meta.get(sid)
        out.append({"source_id": sid, "name": m.name if m else sid, "can": can, "kind": e.get("kind"),
                    "kind_label": fm.SITE_KINDS.get(e.get("kind") or "", ""), "choice": choice or "auto",
                    "auto": auto or fm.effective(None, None, can), "method": fm.effective(choice, auto, can),
                    "since": e.get("since"), "why": e.get("why") if auto and auto != "site" else None,
                    "retry_from": e.get("retry_from") if not choice else None,
                    "last_kind": e.get("last_kind"), "last_error": e.get("last_error"), "last": last.get(sid)})
    return {"written_at": state.get("written_at"), "labels": fm.LABELS, "kinds": fm.SITE_KINDS,
            "blocked_in_a_row": fm.BLOCKED_IN_A_ROW, "sources": out}


@api.put("/fetch-methods/{source_id}")
def fetch_methods_set(source_id: str, change: dict = Body(...)):
    """Choose how one source is fetched: {"method": "auto" | "site" | "verify" | "file"}."""
    from worldmodel_contract import fetch_methods as fm
    e = (fm.read_state().get("sources") or {}).get(source_id)
    if e is None:
        raise HTTPException(404, f"no source {source_id} (run update.bat if it is new)")
    method = change.get("method")
    if method != "auto" and method not in (e.get("can") or []):
        raise HTTPException(422, f"{source_id} can be fetched by: auto, {', '.join(e.get('can') or [])}")
    fm.set_choice(source_id, method)
    return next(r for r in fetch_methods_list()["sources"] if r["source_id"] == source_id)


@api.get("/problems")
def problems():
    """Each distinct failure in the refresh log, with how often it happened and whether it is still open."""
    return local.problems()


@api.post("/problems/accept-shrink/{source_id}")
def problems_accept_shrink(source_id: str):
    """The source really publishes less now: let its newest download through the shrinkage check.
    The next build (a refresh of that source) then goes ahead."""
    try:
        return {"source_id": source_id, **local.accept_shrink(source_id)}
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


# ----------------------------------------------------------------------------- looking after the sources
def _todo_state() -> dict:
    try:
        data = json.loads((local.user_dir() / "todo.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _source_uses() -> dict[str, list[str]]:
    """source -> names of the indicators that read it."""
    out: dict[str, list[str]] = {}
    for i in catalogue.indicators().values():
        for s in i.sources:
            out.setdefault(s.source_id, []).append(i.name)
    return out


def _todo_items() -> list[dict]:
    """Everything that needs you, each once: files waiting for a source, files to save or
    load, sources failing, keys missing and forms to fill in. Things being handled by
    themselves (retrying, not due yet) stay out."""
    from worldmodel_contract import inbox as inbox_mod

    s = userdata.settings()
    off = set(filter(None, (s.get("sources_off") or "").split(",")))
    uses = _source_uses()
    names = {x.id: x.name for x in catalogue.sources().values()}
    items: list[dict] = []

    def add(key: str, kind: str, title: str, why: str, *, source_id: str | None = None, link: str | None = None,
            command: str | None = None, button: str | None = None, what: str | None = None, folder: str | None = None,
            order: int = 5, **extra) -> None:
        n = len(uses.get(source_id or "", []))
        items.append({"key": key, "kind": kind, "title": title, "why": why, "source_id": source_id, "link": link,
                      "command": command, "button": button, "what": what, "folder": folder, "uses": n,
                      "uses_names": uses.get(source_id or "", [])[:6], "order": order, **extra})

    box = inbox_mod.state(local.home(), s)
    for w in box["waiting"]:
        add(f"inbox:{w['name']}", "inbox", f"Which source is {w['name']}?",
            "It is in the inbox, but the app could not tell which source it belongs to." if not w["candidates"]
            else f"It could be {', '.join(w['candidate_names'].values())}.", button="assign", order=0,
            name=w["name"], candidates=w["candidates"])
    handled = set()
    for m in manual_files():
        if not m["todo"] or m["source_id"] in off:
            continue
        handled.add(m["source_id"])
        if m["todo"] == "load":
            add(f"load:{m['source_id']}", "load", f"Load {m['name']}", m["why"], source_id=m["source_id"],
                command=m["command"], button="load", folder=m["folder"], order=1)
        else:
            add(f"file:{m['source_id']}", "download", f"Save the file for {m['name']}", m["why"], source_id=m["source_id"],
                link=m["get"], what=m["what"], folder=m["folder"], button="get", order=3)
    try:
        ways = {r["source_id"]: r["method"] for r in fetch_methods_list()["sources"]}
    except Exception:  # noqa: BLE001 - written by the data side; may be missing
        ways = {}
    for p in local.problems():
        if not p.get("open"):
            continue
        sid = p.get("source_id")
        if sid in handled or sid in off:
            continue
        if p.get("kind") == "fetch" and sid:
            verify = ways.get(sid) == "verify"
            add(f"problem:{p['key']}", "failing", f"{names.get(sid, sid)} did not download",
                (p.get("summary") or "The last refresh could not fetch it.")[:400], source_id=sid,
                command=f".\\verify.bat {sid}" if verify else None, button="refresh", order=2, times=p.get("times"))
        elif p.get("kind") == "warning":
            add(f"problem:{p['key']}", "warning", p.get("title") or "Worth a look",
                (p.get("summary") or p.get("explain") or "")[:400], source_id=sid, order=5, todo_text=p.get("todo"))
        else:
            add(f"problem:{p['key']}", "check", p.get("title") or "A check failed",
                (p.get("summary") or p.get("explain") or "")[:400], source_id=sid, order=2, times=p.get("in_a_row") or p.get("times"),
                todo_text=p.get("todo"), button="accept_shrink" if p.get("shrink") and sid else None)
    from worldmodel_api.routes import source_changes as changes
    for c in changes.changed_lines():
        sid = c["source_id"]
        if c["held"] and sid not in off:
            add(f"held:{sid}", "held", f"New {c['name']} download held back",
                f"{c['why'][0]}{f' (and {c_more} more)' if (c_more := c['why_n'] - 1) > 0 else ''}. The app is still using the download before it.",
                source_id=sid, button="let_through", order=1)
    for q in changes.quiet_lines():
        if not q["new"]:
            continue  # quiet since the first look: a list to work through on Data status, not something to nag about
        key = q["kind"] == "key"
        if q["kind"] != "straggler":
            add(f"quiet:{q['id']}", "quiet" if key else "warning", f"{q['name']} has gone quiet", q["text"], source_id=q["source_id"],
                order=2 if key else 5, button="ended", quiet_id=q["id"],
                todo_text="Its download still works. Either the publisher stopped, or the address or the reader needs a fix.")
    for k in relationships.keys():
        if not k["active"] or k["source"] in off:
            continue
        missing = [e["name"] for e in k["env"] if not e["set"]]
        if missing:
            add(f"key:{k['source']}", "key", f"Add the key for {k['name']}", k.get("unlocks") or "", source_id=k["source"],
                link=k.get("signup"), button="key", order=4, env=missing)
    for sid, info in inbox_mod.source_info(local.home()).items():
        if sid in off:
            continue
        blank = [v for v in info.get("needs_settings") or [] if not s.get(v)]
        if blank:
            add(f"form:{sid}", "form", f"Fill in the form for {names.get(sid, sid)}",
                "Its site asks who is downloading; the refresh fetches it once the form in Settings is filled in.",
                source_id=sid, link="/settings", order=4)
    if s.get("find_data", True):
        from worldmodel_api import dateno
        for w in dateno.wishes():
            where = ", ".join(filter(None, [w.get("publisher"), ", ".join(w.get("countries") or [])]))
            add(f"wish:{w['id']}", "wish", f"Make a source from {w['title']}",
                " · ".join(filter(None, [where, " ".join(w.get("formats") or []), w.get("licence"), w.get("note")])) or "Kept from Find data.",
                link=w.get("url"), order=6, wish_id=w["id"])
    items.sort(key=lambda r: (r["order"], -r["uses"], r["title"]))
    return items


_TODO: dict = {"at": 0.0, "items": None}
_TODO_LOCK = threading.Lock()
TODO_KEEP = 20  # seconds: the menu asks on every page change; each list reads the folders and the refresh log


def _todo_cached() -> list[dict]:
    """_todo_items, reused for TODO_KEEP seconds and worked out by one call at a time (others wait
    and share it). Marking, assigning, loading or accepting something works it out afresh."""
    import time as _t
    asked = _t.monotonic()
    with _TODO_LOCK:
        if _TODO["items"] is None or asked - _TODO["at"] > TODO_KEEP:
            _TODO.update(items=_todo_items(), at=_t.monotonic())
        return [dict(i) for i in _TODO["items"]]


_TODO_GEN = [0]  # moves on after any change, so the menu's kept count (todo_keys) is worked out again


def _forget_todo() -> None:
    _TODO["items"] = None
    _TODO_GEN[0] += 1


core.AFTER_WRITE.append(_forget_todo)


def _sig(item: dict) -> str:
    return f"{item['kind']}|{item['why'][:200]}"


@api.get("/todo")
def todo():
    """The To do list: items that need you, without those you marked done (until they change)
    or snoozed (until the date passes)."""
    st = _todo_state()
    today = date.today().isoformat()
    shown, hidden = [], []
    for it in _todo_cached():
        mark = st.get(it["key"]) or {}
        if mark.get("done") == _sig(it) or (mark.get("snooze_until") or "") > today:
            hidden.append({**it, "mark": mark})
        else:
            shown.append(it)
    # Datasets kept from Find data wait on a source being written, not on you, and warnings stop nothing:
    # listed, not counted on the menu.
    return {"items": shown, "count": sum(1 for i in shown if i["kind"] not in ("wish", "warning")), "hidden": hidden}


_todo_badge = busy.Kept("the To do list", wait=2.0, stale_ok=lambda old, new: old is not None and old[0] == new[0])
TODO_BADGE_EVERY = 300  # seconds: how old the menu's count may be (the To do page itself always reads the list afresh)


@api.get("/todo/keys")
def todo_keys():
    """The keys of the To do items counted on the menu, for its badge. Never makes a page wait: the list is worked
    out on a background thread at most every few minutes (and after any change), and meanwhile the last one is
    answered; keys is null only before the first list is ready."""
    import time as _t

    key = (str(local.home()), _TODO_GEN[0], int(_t.time() // TODO_BADGE_EVERY))
    try:
        items = _todo_badge.get(key, _todo_cached)
    except busy.StillWorking:
        return {"keys": None, "working": True}
    st = _todo_state()
    today = date.today().isoformat()
    keys = []
    for it in items:
        mark = st.get(it["key"]) or {}
        if mark.get("done") == _sig(it) or (mark.get("snooze_until") or "") > today or it["kind"] in ("wish", "warning"):
            continue
        keys.append(it["key"])
    return {"keys": keys}


@api.put("/todo/{key:path}")
def todo_mark(key: str, change: dict = Body(...)):
    """Mark an item: {"action": "done"} (hidden until it changes), {"action": "snooze", "days": 7},
    or {"action": "clear"} (shown again)."""
    st = _todo_state()
    item = next((i for i in _todo_items() if i["key"] == key), None)
    action = change.get("action")
    if action == "clear":
        st.pop(key, None)
    elif item is None:
        raise HTTPException(404, "no such item (it may have been dealt with already)")
    elif action == "done":
        st[key] = {"done": _sig(item), "at": date.today().isoformat()}
    elif action == "snooze":
        days = max(1, min(365, int(change.get("days") or 7)))
        st[key] = {"snooze_until": (date.today() + timedelta(days=days)).isoformat()}
    else:
        raise HTTPException(422, "action is done, snooze or clear")
    path = local.user_dir() / "todo.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(st, indent=1), encoding="utf-8")
    _forget_todo()
    return todo()


@api.post("/activity")
def activity():
    """Someone is using the app (the web app says so at most every 30 seconds while there are clicks, keys or
    scrolling): background work waits for a quiet moment (quiet.py, Settings > How the web app runs)."""
    from worldmodel_api import quiet

    quiet.note_use()
    return {"ok": True}


@api.get("/background")
def background_state():
    """Whether the app counts as idle, whether it is quiet hours, and which background work is waiting for its turn."""
    from worldmodel_api import quiet

    return quiet.state(local.load_settings())


@api.get("/inbox")
def inbox_state():
    """Files waiting in the inbox (with the app's guess), files filed lately, and the folders the app looks in."""
    from worldmodel_contract import inbox as inbox_mod
    return inbox_mod.state(local.home(), userdata.settings())


@api.post("/inbox/assign")
def inbox_assign(change: dict = Body(...)):
    """File one waiting file into the source you chose ({"name", "source_id"}) and load it; the
    app remembers files named like it."""
    from worldmodel_contract import inbox as inbox_mod
    sid = str(change.get("source_id") or "")
    if sid not in catalogue.sources():
        raise HTTPException(422, f"unknown source {sid}")
    try:
        e = inbox_mod.assign(str(change.get("name") or ""), sid, local.home())
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    except OSError as exc:
        raise HTTPException(409, f"could not move it: {exc}")
    try:
        job = upkeep_jobs.start("load", [sid])
    except RuntimeError as exc:
        job = {"note": f"{exc} It loads at the next refresh."}
    return {"filed": e, "job": job}


@api.get("/jobs")
def jobs_status():
    """The refresh, inbox, download or backup job running now (or the last one), with its console lines and progress."""
    return upkeep_jobs.status()


@api.post("/jobs")
def jobs_start(change: dict = Body(...)):
    """Start a job: {"kind": "refresh" | "inbox" | "get" | "backup" | "load", "sources": [...] (optional)}."""
    kind = str(change.get("kind") or "")
    known = set(catalogue.sources())
    sources = [x for x in (change.get("sources") or []) if x in known]
    try:
        return upkeep_jobs.start(kind, sources)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    except OSError as exc:
        raise HTTPException(500, f"could not start it: {exc}")


SIZES_EVERY = 600  # seconds between counts of each source's files


def _source_sizes() -> dict[str, int]:
    """Bytes on disk per source (downloads and stored vintages), counted on a thread of its own every 10 minutes at most.
    The last count is answered meanwhile, also after a restart: a count took 8 s and Every source waited for it."""
    import time

    home = str(local.home())
    if not _sizes_kept.has_value:
        try:
            d = json.loads(_sizes_file().read_text(encoding="utf-8"))
            if d.get("home") == home and isinstance(d.get("sizes"), dict):
                _sizes_kept.seed((home, 0), d["sizes"])
        except (OSError, ValueError):
            pass
    return _sizes_kept.get((home, int(time.time() // SIZES_EVERY)), _walk_source_sizes, wait=120)


def _sizes_file() -> Path:
    return local.home() / "cache" / "source_sizes.json"


def _sizes_to_disk(key, value) -> None:
    try:
        local.save_json(_sizes_file(), {"home": key[0], "sizes": value})
    except (OSError, TypeError, ValueError):
        pass


_sizes_kept = busy.Kept("the size of each source's files", stale_ok=lambda old, new: old is not None and old[0] == new[0],
                        on_done=_sizes_to_disk)


def _folder_bytes(folder: str) -> int:
    """Bytes in a folder and all under it. scandir already knows each file's size on Windows, so no file is opened."""
    total = 0
    try:
        with os.scandir(folder) as found:
            for e in found:
                try:
                    if e.is_dir(follow_symlinks=False):
                        total += _folder_bytes(e.path)
                    else:
                        total += e.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _walk_source_sizes() -> dict[str, int]:
    out: dict[str, int] = {}
    for part in ("raw", "vintages", "manual"):
        base = local.home() / part
        if not base.is_dir():
            continue
        for d in base.iterdir():
            if d.is_dir():
                out[d.name] = out.get(d.name, 0) + _folder_bytes(str(d))
    return out


@api.get("/address-check")
def address_check():
    """The weekly check of download addresses: when it last ran and the sources whose
    remembered addresses did not answer (gone: 404/410; down: no answer or a server error)."""
    try:
        got = json.loads((local.home() / "warehouse" / "addresses.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        got = {}
    every = userdata.settings().get("address_check_days", 7)
    bad = [{"source_id": s, "results": r, "gone": any(x.get("status") == "gone" for x in r)}
           for s, r in sorted((got.get("results") or {}).items())]
    return {"checked_at": got.get("checked_at"), "checked": got.get("checked", 0),
            "remembered": len(got.get("sources") or {}), "every_days": every, "problems": bad}


HISTORY_DAYS = 90   # Every source: tries shown in each source's strip...
HISTORY_TRIES = 60  # ... at most this many, the newest


def _getting_worse(history: list) -> bool:
    """Worked before, but failed its last 3 tries."""
    last = [h[1] for h in history[-3:]]
    return len(last) == 3 and all(x == "e" for x in last) and any(h[1] != "e" for h in history[:-3])


@api.get("/source-health")
def source_health():
    """Every source in one table: how it is doing, when it last worked, when it is next due,
    how it is fetched, its size on disk, rows loaded, what reads it, and whether it is switched off."""
    from datetime import datetime as _dt
    from worldmodel_contract import inbox as inbox_mod
    s = userdata.settings()
    off = set(filter(None, (s.get("sources_off") or "").split(",")))
    info = inbox_mod.source_info(local.home())
    vint = {r["source_id"]: r for r in rows(
        "SELECT source_id, max(retrieved_at) AS loaded, arg_max(row_count, retrieved_at) AS rows_n, "
        "arg_max(release, retrieved_at) AS release FROM vintages GROUP BY source_id")}
    last_ok: dict[str, str] = {}
    last_note: dict[str, str] = {}
    tries: dict[str, list] = {}  # the last 90 days: [day, "n" new | "u" unchanged | "w" waiting | "e" failed, rows]
    since = (_dt.now() - timedelta(days=HISTORY_DAYS)).isoformat()
    for run in local.read_refresh_log():
        for e in run.get("sources") or []:
            sid = e.get("source_id")
            st = e.get("status")
            if st in ("new", "unchanged"):
                last_ok[sid] = run.get("started_at") or ""
            if sid:
                last_note[sid] = e.get("error") or e.get("note") or ""
            if sid and st in ("new", "unchanged", "waiting", "error") and (run.get("started_at") or "") >= since:
                tries.setdefault(sid, []).append([(run.get("started_at") or "")[:10], st[0], e.get("vintage_rows")])
    failing = {p["source_id"]: p for p in local.problems() if p.get("kind") == "fetch" and p.get("open")}
    try:
        ways = {r["source_id"]: r for r in fetch_methods_list()["sources"]}
    except Exception:  # noqa: BLE001
        ways = {}
    sizes = _source_sizes()
    uses = _source_uses()
    about = catalogue.source_subjects()
    now = _dt.now()
    out = []
    for m in catalogue.sources().values():
        if m.status != "active":
            continue
        sid = m.id
        inf = info.get(sid) or {}
        v = vint.get(sid) or {}
        loaded = str(v["loaded"]) if v.get("loaded") else None
        every = inf.get("every_days")
        due = None
        if inf.get("manual"):
            due = "when you save a newer file"
        elif inf.get("frozen"):
            due = "never (an archive)"
        elif loaded and every:
            d = _dt.fromisoformat(loaded[:19]) + timedelta(days=every)
            due = "next refresh" if d <= now else d.date().isoformat()
        elif loaded or sid in info:
            due = "every refresh"
        if sid in off:
            state = "off"
        elif sid in failing:
            state = "failing"
        elif not loaded:
            state = "never"
        elif due == "next refresh":
            state = "due"
        else:
            state = "ok"
        out.append({"source_id": sid, "name": m.name, "publisher": m.publisher, "cadence": m.cadence, "url": m.url,
                    "state": state, "off": sid in off, "by_hand": bool(m.manual and m.manual.by_hand),
                    "method": (ways.get(sid) or {}).get("method"), "last_ok": last_ok.get(sid), "loaded": loaded,
                    "release": v.get("release"), "rows": v.get("rows_n"), "due": due, "bytes": sizes.get(sid, 0),
                    "failing": (failing[sid].get("summary") or "")[:300] if sid in failing else None,
                    "note": last_note.get(sid, "")[:300], "uses": len(uses.get(sid, [])), "uses_names": uses.get(sid, [])[:8],
                    "group": about.get(sid, "Everything else"), "fetched": sid in info,
                    "scraper": bool(m.scraper), "on_demand": sid in ("wikipedia", "numbeo"),
                    "history": tries.get(sid, [])[-HISTORY_TRIES:], "worse": _getting_worse(tries.get(sid, []))})
    order = {"failing": 0, "never": 1, "due": 2, "ok": 3, "off": 4}
    out.sort(key=lambda r: (order[r["state"]], r["name"]))
    return {"sources": out, "off": sorted(off)}


@api.put("/keys/{env}")
def keys_set(env: str, change: dict = Body(...)):
    """Save one key into the .env file on this computer ({"value": "..."}; empty removes it).
    Only names the app knows are accepted; the key is never sent back."""
    from worldmodel_contract import upkeep as upkeep_mod
    known = {v for e in catalogue.api_keys() for v in (e.get("env") or [])}
    if env not in known:
        raise HTTPException(404, f"unknown key {env}")
    value = str(change.get("value") or "").strip()
    if any(c in value for c in "\r\n\"'") or len(value) > 500:
        raise HTTPException(422, "a key is one line, without quotes")
    path = upkeep_mod.env_file()
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [ln for ln in lines if not re.match(rf"\s*{re.escape(env)}\s*=", ln)]
    if value:
        lines.append(f"{env}={value}")
        os.environ[env] = value
    else:
        os.environ.pop(env, None)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"env": env, "set": bool(value), "file": str(path)}


@api.get("/upkeep")
def upkeep_state():
    """The scheduled refresh (as Windows has it) and the backups made so far."""
    from worldmodel_contract import upkeep as upkeep_mod
    s = userdata.settings()
    return {"schedule": upkeep_mod.schedule_state(), "backup_folder": str(upkeep_mod.backup_dir(s)),
            "backups": upkeep_mod.backups(s)[:20], "env_file": str(upkeep_mod.env_file()), "nas": _nas(upkeep_mod, s)}


def _nas(upkeep_mod, s: dict) -> dict:
    """The weekly NAS copy: where it goes, whether it is set and due, the last one that worked and the last failure.
    The copies themselves are not listed (the NAS may be asleep, and listing a share can take seconds)."""
    d = upkeep_mod.nas_dir(s)
    st = upkeep_mod.nas_state()
    return {"folder": str(d) if d else None, "from_env": bool(d) and not str(s.get("nas_backup_folder") or "").strip(),
            "due": upkeep_mod.nas_due(s), "last_ok": st.get("last_ok"), "last_try": st.get("last_try"),
            "last_file": st.get("last_file"), "last_mb": st.get("last_mb"), "error": st.get("error")}


@api.put("/upkeep/schedule")
def upkeep_schedule(change: dict = Body(...)):
    """Turn the scheduled refresh on or off ({"on", "often", "day", "time", "wake"}); saves the settings and tells Windows."""
    from worldmodel_contract import upkeep as upkeep_mod
    s = userdata.settings()
    new = local.clean_settings({"schedule_on": bool(change.get("on")), "schedule_often": change.get("often", s["schedule_often"]),
                                "schedule_day": change.get("day", s["schedule_day"]), "schedule_time": change.get("time", s["schedule_time"]),
                                "schedule_wake": bool(change.get("wake", s.get("schedule_wake", False)))}, s)
    res = upkeep_mod.schedule_from(new)
    if res["ok"]:
        userdata.save_settings(new)
    return {**res, "schedule": upkeep_mod.schedule_state()}


@api.get("/refresh/last-night")
def last_night():
    """The last scheduled refresh, if it ran in the last day: what came in, what failed and whether its build
    went live (the Briefing's morning note). {"run": null} when there is none to tell."""
    from datetime import datetime as _dt
    from datetime import timezone as _tz
    runs = [r for r in local.read_refresh_log() if r.get("kind") == "refresh" and r.get("scheduled")]
    if not runs:
        return {"run": None}
    r = runs[-1]
    try:
        started = _dt.fromisoformat(r["started_at"])
    except (KeyError, ValueError):
        return {"run": None}
    if started.tzinfo is None:
        started = started.replace(tzinfo=_tz.utc)
    if _dt.now(_tz.utc) - started > timedelta(hours=30):
        return {"run": None}
    names = {m.id: m.name for m in catalogue.sources().values()}
    src = r.get("sources") or []
    failed = [{"source_id": e["source_id"], "name": names.get(e["source_id"], e["source_id"]),
               "error": (e.get("error") or "")[:200]} for e in src if e.get("status") == "error"]
    return {"run": {"id": r["started_at"], "started_at": r["started_at"], "finished_at": r.get("finished_at"),
                    "new": sum(e.get("status") == "new" for e in src), "unchanged": sum(e.get("status") == "unchanged" for e in src),
                    "failed": failed, "status": r.get("status"), "build_id": r.get("build_id"),
                    "build_skipped": bool(r.get("build_skipped")), "error": r.get("error")}}


@api.post("/problem-report")
def problem_report(body: dict = Body(default={})):
    """A short text about what is going wrong, with keys, passwords, e-mail addresses and the user name taken
    out, to paste into a message for help. {"what": the error you were looking at (optional)}."""
    from worldmodel_api import problemreport
    return {"text": problemreport.report(str(body.get("what") or "")[:4000])}


@api.get("/selfcheck/history")
def selfcheck_history():
    """Past self checks (weekly ones the app ran, and ones run on the Self check page), newest first."""
    from worldmodel_api import selfcheck
    return {"checks": selfcheck.history(), "weekly": bool(userdata.settings().get("selfcheck_weekly", True))}


@api.post("/selfcheck/save")
def selfcheck_save(body: dict = Body(...)):
    """Keep a check run on the Self check page: {"rows": [{part, what, status, detail}], "ok": n}."""
    from worldmodel_api import selfcheck
    rows = [r for r in body.get("rows") or [] if isinstance(r, dict)]
    d = selfcheck.save(rows, "page", ok=int(body.get("ok") or 0))
    return {"counts": d["counts"]}


# ------------------------------------------------------------------ Speed (speed.py; Data > Speed)
@api.get("/speed")
def speed_summary(days: int = 7):
    """Every API call, page and map layer timed in the last `days` days (1-30), slowest median first,
    each with a guess at why it is slow and its median the days before."""
    from worldmodel_api import speed
    return speed.summary(max(1, min(30, days)))


@api.post("/speed/report")
async def speed_report(request: Request):
    """Pages and map layers the web app timed: {"pages": [{path, ms, calls, bytes, slowest}], "layers": [{id, ms, data_ms, features, ok}]}.
    Read as text too, so the browser can send what is left as it closes (sendBeacon)."""
    from worldmodel_api import speed
    try:
        body = json.loads((await request.body()) or b"{}")
    except ValueError:
        body = {}
    return speed.report(body if isinstance(body, dict) else {})


@api.post("/speed/sweep")
def speed_sweep_start():
    """Start timing every API call that needs no inputs, one after another, in the background."""
    from worldmodel_api import main, speed
    return speed.start_sweep(main.app)


@api.get("/speed/process")
def speed_process():
    """How this one process is doing: memory, CPU seconds, calls being worked on."""
    from worldmodel_api import speed
    try:
        core.warehouse.current()  # an idle process moves on to a new build here, so the old file can be deleted
    except WarehouseError:
        pass
    return speed.process_now()


@api.get("/speed/processes")
def speed_processes():
    """The app's processes (Speed > Processes). With readers on, the front door answers this itself (front.py)."""
    from worldmodel_api import speed
    now = speed.process_now()
    return {"readers": 0, "same_page": True, "door": None,
            "processes": [{"process": now["process"], "up": True, "pid": now["pid"], "port": None, "up_s": now["up_s"], "restarts": 0,
                           "now": now["now"], "calls_minute": None, "calls": now["calls_today"], "busy": None, "memory": now["memory"]}]}


@api.get("/speed/sweep/status")
def speed_sweep_status():
    from worldmodel_api import speed
    return speed.status()


@api.post("/speed/sweep/stop")
def speed_sweep_stop():
    from worldmodel_api import speed
    return speed.stop_sweep()


@api.post("/speed/sweep/{sweep_id}/add")
def speed_sweep_add(sweep_id: str, body: dict = Body(...)):
    """Pages and map layers timed in the browser by the same sweep: {"rows": [{kind, name, ms, ...}]}."""
    from worldmodel_api import speed
    try:
        return speed.add_to_sweep(sweep_id, [r for r in body.get("rows") or [] if isinstance(r, dict)], str(body.get("how") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@api.get("/speed/sweeps")
def speed_sweeps():
    """Sweeps kept (20 newest), newest first, with their slowest rows and what got slower since the one before."""
    from worldmodel_api import speed
    return {"sweeps": speed.sweeps()}


@api.post("/speed/inside")
def speed_inside(body: dict = Body(...)):
    """Run one GET again with its warehouse queries traced and a profiler on: {"path": "/api/v1/..."}.
    Says where the time went and keeps it as var/reports/speed/inside-<time>-<call>.txt."""
    from worldmodel_api import main, speed
    path = str(body.get("path") or "")
    if not path or "{" in path or not (path.startswith("/api/v1/") or path.startswith("/")) or "/speed" in path:
        raise HTTPException(400, "Give a call's address, such as /api/v1/scorecard")
    return speed.look_inside(main.app, path)

