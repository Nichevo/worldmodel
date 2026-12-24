"""What is new for you: Since you last looked, the Records board, On this day, your boards and notes,
and the morning note's extra lines (pages that got slower, GitHub's checks on the latest code)."""

from __future__ import annotations

import re
import threading
import time
from datetime import date
from pathlib import Path

import httpx
from fastapi import Body, HTTPException, Query
from fastapi.responses import FileResponse

from worldmodel_contract import catalogue, local
from worldmodel_api import boards, predictions, userdata, whatsnew
from worldmodel_api.core import _build_id, _has_table, api, rows


def _keys() -> list[str]:
    s = userdata.settings()
    return [k for k in (s.get("discover_key_countries") or "").split(",") if k] or whatsnew.KEY_DEFAULT


def _names(ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    return {r["entity_id"]: r["n"] for r in rows("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
                                                    WHERE entity_id IN (SELECT unnest(?))""", [sorted(set(ids))])}


# ----------------------------------------------------------------------------- records (kept per build, day and scope)
_rec: dict[tuple, list[dict]] = {}
_rec_lock = threading.Lock()


def _records(scope: str) -> list[dict]:
    key = (str(local.home()), _build_id(), date.today().isoformat(), scope, tuple(_keys()) if scope == "key" else ())
    with _rec_lock:
        if key not in _rec:
            ents = [*_keys(), "world"] if scope == "key" else None
            got = whatsnew.records(rows, ents)
            _rec.clear()
            _rec[key] = got
        found = _rec[key]
    return whatsnew.records_seen(found, scope)


_of: dict[tuple, list[dict]] = {}


def _records_of(entity: str) -> list[dict]:
    """One place's records, for its page. When each was first seen is left out: looking at a country marks nothing as seen."""
    key = (str(local.home()), _build_id(), date.today().isoformat(), entity)
    if key not in _of:
        got = whatsnew.records(rows, [entity])
        for old in [k for k in _of if k[:3] != key[:3]] or (list(_of)[:1] if len(_of) >= 60 else []):
            _of.pop(old, None)
        _of[key] = got
    return _of[key]


def _with_meta(rs: list[dict]) -> list[dict]:
    inds = sorted({r["indicator_id"] for r in rs})
    meta = {m["indicator_id"]: m for m in rows("""SELECT indicator_id, name, unit, decimals, domain AS topic FROM indicators
                                                   WHERE indicator_id IN (SELECT unnest(?))""", [inds])} if inds else {}
    names = _names([r["entity_id"] for r in rs])
    return [{**r, "indicator_name": meta.get(r["indicator_id"], {}).get("name", r["indicator_id"]),
             "unit": meta.get(r["indicator_id"], {}).get("unit", ""), "decimals": meta.get(r["indicator_id"], {}).get("decimals", 1),
             "topic": meta.get(r["indicator_id"], {}).get("topic"), "name": names.get(r["entity_id"], r["entity_id"])} for r in rs]


@api.get("/records")
def records_board(scope: str = Query("key", pattern="^(key|all)$"),
                  entity: str | None = Query(None, max_length=60, description="One country's or group's records alone, whatever the scope"),
                  kind: str | None = Query(None, pattern="^(high|low|high10|low10)$"),
                  topic: str | None = None, freq: str | None = Query(None, pattern="^[ADBWMQ]$"),
                  limit: int = Query(300, ge=1, le=2000)):
    """Records: series whose latest figure is the highest or lowest ever (ten years or more before it) or in ten
    years, newest first. scope key = your key countries and the world; all = every country and group."""
    rs = _records_of(entity) if entity else _records(scope)
    if kind:
        rs = [r for r in rs if r["kind"] == kind]
    if freq:
        rs = [r for r in rs if r["freq"] == freq]
    out = whatsnew.fold_same(_with_meta(rs[:max(limit, 2000)]))
    if topic:
        out = [r for r in out if r.get("topic") == topic]
    return {"scope": scope if not entity else "entity", "keys": _keys(), "count": len(out), "items": out[:limit],
            "topics": sorted({r["topic"] for r in out if r.get("topic")}), "kinds": whatsnew.RECORD_NAMES}


# ----------------------------------------------------------------------------- since you last looked
@api.post("/whatsnew/visit")
def whatsnew_visit():
    """Note that the Briefing was opened; answers this visit and the one before (30 minutes apart or more)."""
    return whatsnew.visit()


def _broke(since: str) -> list[dict]:
    names = {m.id: m.name for m in catalogue.sources().values()}
    out: dict[str, dict] = {}
    for r in local.read_refresh_log():
        if r.get("kind") != "refresh" or (r.get("started_at") or "") < since[:19]:
            continue
        for e in r.get("sources") or []:
            if e.get("status") == "error":
                out[e["source_id"]] = {"source_id": e["source_id"], "name": names.get(e["source_id"], e["source_id"]),
                                       "error": (e.get("error") or "")[:200], "at": r.get("started_at")}
            elif e.get("status") in ("new", "unchanged"):
                out.pop(e["source_id"], None)  # worked again later
    return list(out.values())


@api.get("/whatsnew")
def whatsnew_view(days: int | None = Query(None, ge=1, le=90, description="look back this many days instead of since your last visit")):
    """Since you last looked: economic figures out for your key countries (each against what the app expected,
    surprises first), records first seen, your watchlist lines crossed, big Stress now moves and sources that broke."""
    since = whatsnew.since_of(days)
    v = whatsnew.visit(note=False)
    keys = _keys()
    out: dict = {"since": since, "previous": v.get("previous"), "days": days, "keys": keys}
    try:
        out["figures"] = whatsnew.figures_out(rows, keys, since)
    except Exception as exc:  # noqa: BLE001 - one part failing never stops the strip
        out["figures"], out["figures_error"] = [], str(exc)[:200]
    try:
        out["records"] = whatsnew.fold_same(_with_meta([r for r in _records("key") if r["seen_at"] > since]))[:50]
    except Exception as exc:  # noqa: BLE001
        out["records"], out["records_error"] = [], str(exc)[:200]
    try:
        s = userdata.settings()
        out["watch"] = [w for w in predictions.check_watch(rows, s.get("crowd_move_points", 10)) if w.get("alert")] \
            if s.get("watchlist_on", True) else []
    except Exception:  # noqa: BLE001
        out["watch"] = []
    moves = whatsnew.stress_moves(since)
    names = _names([m["entity_id"] for m in moves])
    out["moves"] = [{**m, "name": names.get(m["entity_id"], m["entity_id"])} for m in moves]
    out["broke"] = _broke(since)
    out["surprises"] = sum(1 for f in out["figures"] if f.get("surprise"))
    return out


@api.get("/on-this-day")
def on_this_day(day: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    """Events from the events list that started on this day and month in past years."""
    d = date.fromisoformat(day) if day else date.today()
    if not _has_table("events"):
        return {"day": d.isoformat(), "items": []}
    return {"day": d.isoformat(), "items": whatsnew.on_this_day(rows, d, _keys())}


# ----------------------------------------------------------------------------- morning note extras
_gh: dict = {"at": 0.0, "value": None}


def _repo() -> str:
    """owner/name of the app's own GitHub repository, from the code folder's git settings."""
    cfg = Path(__file__).resolve().parents[4] / ".git" / "config"
    try:
        m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?\s*$", cfg.read_text(encoding="utf-8"), re.M)
        if m:
            return m.group(1)
    except OSError:
        pass
    return "Nichevo/worldmodel"


def github_checks(get=None) -> dict | None:
    """GitHub's checks on the newest code (main), asked at most once an hour; None when off or unreachable."""
    if not userdata.settings().get("github_checks", True):
        return None
    if _gh["value"] is not None and time.time() - _gh["at"] < 3600:
        return _gh["value"]
    repo = _repo()
    try:
        r = (get or httpx.get)(f"https://api.github.com/repos/{repo}/commits/main/check-runs?per_page=50",
                               headers={"Accept": "application/vnd.github+json", "User-Agent": "worldmodel"}, timeout=10)
        r.raise_for_status()
        runs = r.json().get("check_runs") or []
    except Exception:  # noqa: BLE001 - offline or rate-limited: say nothing
        return None
    latest: dict[str, dict] = {}
    for c in runs:
        if c.get("name") not in latest or (c.get("started_at") or "") > (latest[c["name"]].get("started_at") or ""):
            latest[c["name"]] = c
    failed = [{"name": n, "url": c.get("html_url")} for n, c in latest.items() if c.get("conclusion") in ("failure", "timed_out")]
    running = [n for n, c in latest.items() if c.get("status") != "completed"]
    val = {"repo": repo, "failed": failed, "running": running, "checks": len(latest),
           "sha": (runs[0].get("head_sha") or "")[:7] if runs else None,
           "url": f"https://github.com/{repo}/actions?query=branch%3Amain"}
    _gh.update(at=time.time(), value=val)
    return val


@api.get("/morning-extras")
def morning_extras():
    """The morning note's extra lines: pages and map layers much slower this week than the week before (the speed
    books), and whether GitHub's checks failed on the newest code."""
    slower = []
    try:
        from worldmodel_api import speed
        sm = speed.summary(7)
        for kind in ("page", "layer", "api"):
            for r in sm["kinds"].get(kind, []):
                b = r.get("median_before_ms")
                if b and r["median_ms"] > 1.5 * b and r["median_ms"] > 500:
                    slower.append({"kind": kind, "name": r["name"], "before_ms": b, "now_ms": r["median_ms"]})
        slower.sort(key=lambda r: -(r["now_ms"] - r["before_ms"]))
    except Exception:  # noqa: BLE001 - no speed books yet
        pass
    return {"slower": slower[:4], "github": github_checks()}


# ----------------------------------------------------------------------------- boards
@api.get("/boards")
def boards_list():
    return {"boards": boards.all_boards(), "start_board": userdata.settings().get("start_board") or ""}


@api.post("/boards")
def boards_add(body: dict = Body(..., examples=[{"name": "NZ watch"}])):
    try:
        return boards.add_board(body.get("name", ""))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.patch("/boards/{board_id}")
def boards_change(board_id: str, body: dict = Body(...)):
    try:
        return boards.change_board(board_id, body)
    except KeyError:
        raise HTTPException(404, "no such board")


@api.delete("/boards/{board_id}")
def boards_delete(board_id: str):
    if not boards.delete_board(board_id):
        raise HTTPException(404, "no such board")
    return {"deleted": board_id}


@api.post("/boards/{board_id}/cards")
def boards_card_add(board_id: str, body: dict = Body(..., examples=[{"kind": "chart", "indicator": "unemployment", "entities": ["NZL", "AUS"]}])):
    try:
        return boards.add_card(board_id, body)
    except KeyError:
        raise HTTPException(404, "no such board")
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.patch("/boards/{board_id}/cards/{card_id}")
def boards_card_change(board_id: str, card_id: str, body: dict = Body(...)):
    try:
        return boards.change_card(board_id, card_id, body)
    except KeyError:
        raise HTTPException(404, "no such card")


@api.delete("/boards/{board_id}/cards/{card_id}")
def boards_card_delete(board_id: str, card_id: str):
    if not boards.delete_card(board_id, card_id):
        raise HTTPException(404, "no such card")
    return {"deleted": card_id}


@api.get("/boards/pictures/{card_id}.png")
def boards_picture(card_id: str):
    p = boards.picture_path(card_id)
    if not p:
        raise HTTPException(404, "no picture")
    return FileResponse(p, media_type="image/png")


@api.get("/figure-now")
def figure_now(indicator: str, entity: str):
    """One figure's latest value, the one before and the change, for a board's figure card."""
    from worldmodel_api import placewatch
    pts = placewatch.latest_points(rows, indicator, entity, 2)
    meta = (rows("SELECT name, unit, decimals FROM indicators WHERE indicator_id = ?", [indicator]) or [{}])[0]
    meta = {"indicator_name": meta.get("name", indicator), "unit": meta.get("unit", ""), "decimals": meta.get("decimals", 1),
            "name": _names([entity]).get(entity, entity)}
    if not pts:
        return {"indicator": indicator, "entity": entity, **meta, "value": None}
    last, prev = pts[-1], (pts[-2] if len(pts) > 1 else None)
    return {"indicator": indicator, "entity": entity, **meta, "value": last["v"], "period": last["p"],
            "before": prev["v"] if prev else None, "before_period": prev["p"] if prev else None}


# ----------------------------------------------------------------------------- notes
@api.get("/notes")
def notes_list(kind: str | None = Query(None, pattern="^(point|date|country|place)$"), entity: str | None = None,
               indicator: str | None = None, q: str | None = None):
    items = boards.notes(kind, entity, indicator, q)
    names = _names([n["entity"] for n in items if n.get("entity")])
    inds = sorted({n["indicator"] for n in items if n.get("indicator")})
    if inds:
        names.update({r["indicator_id"]: r["name"] for r in rows(
            "SELECT indicator_id, name FROM indicators WHERE indicator_id IN (SELECT unnest(?))", [inds])})
    return {"items": items, "names": names}


@api.post("/notes")
def notes_add(body: dict = Body(..., examples=[{"kind": "point", "indicator": "unemployment", "entity": "NZL", "period": "2021-Q4",
                                                 "text": "Peak"}])):
    try:
        return boards.add_note(body)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc))


@api.patch("/notes/{note_id}")
def notes_change(note_id: str, body: dict = Body(...)):
    try:
        return boards.change_note(note_id, body.get("text", ""))
    except KeyError:
        raise HTTPException(404, "no such note")
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.delete("/notes/{note_id}")
def notes_delete(note_id: str):
    if not boards.delete_note(note_id):
        raise HTTPException(404, "no such note")
    return {"deleted": note_id}


@api.get("/notes/places")
def notes_places(west: float = -180, south: float = -90, east: float = 180, north: float = 90):
    """Your place notes in a box, as GeoJSON for the map's "Your notes" layer."""
    return boards.notes_geojson(west, south, east, north)


