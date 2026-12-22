"""The self check, run by the app itself once a week, and a log of every check kept.

The Self check page runs the full check in the browser (it can open pages and check map layer
styles). Once a week, after a new build has been warmed (warmup.py), the app runs the parts it can
do on its own: every API call that needs no inputs, the background collectors and the sources.
Each result (and each check run on the page) is kept in <user>/selfcheck/<day>.json, so slow
decline shows up on the page's Past checks card. Settings > Looking after the data:
"Check the app each week" (selfcheck_weekly).
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import logging
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from worldmodel_contract import local

log = logging.getLogger(__name__)

SKIP_API = re.compile(r"stream|events$|export|download|tiles|backup|cover-change|selfcheck|problem-report|\.md$|\.csv$")
SLOW_S = 5.0
WAIT_S = 60.0
EVERY = timedelta(days=6, hours=12)
KEEP = 60  # checks kept


def folder() -> Path:
    return local.user_dir() / "selfcheck"


def _paths(app) -> list[str]:
    spec = app.openapi()
    out = []
    for p, v in spec.get("paths", {}).items():
        g = v.get("get")
        if not g or not p.startswith("/api/v1/") or "{" in p or SKIP_API.search(p):
            continue
        if any(x.get("required") for x in g.get("parameters") or []):
            continue
        out.append(p)
    return sorted(out)


def _ask(app, path: str) -> tuple[int, float, str]:
    from fastapi.testclient import TestClient

    t = time.monotonic()
    try:
        r = TestClient(app, raise_server_exceptions=False).get(path, headers={"x-speed-sweep": "1"})  # one each: asked from several threads; not counted as your own use (Speed page)
        return r.status_code, time.monotonic() - t, r.text[:400]
    except Exception as exc:  # noqa: BLE001 - a call that breaks is what the check looks for
        return 500, time.monotonic() - t, f"{type(exc).__name__}: {exc}"[:400]


def run(app) -> dict:
    """Every API call, the collectors and the sources; returns the saved check."""
    rows: list[dict] = []  # asked in-process with no lifespan: the collectors are not started again
    paths = _paths(app)
    pool = cf.ThreadPoolExecutor(max_workers=4, thread_name_prefix="selfcheck")
    futures = {p: pool.submit(_ask, app, p) for p in paths}
    ok = 0
    for p, f in futures.items():
        try:
            status, took, text = f.result(timeout=WAIT_S)
        except cf.TimeoutError:
            rows.append({"part": "API", "what": p, "status": "fail", "detail": f"no answer in {WAIT_S:.0f} s"})
            continue
        if status == 503:
            rows.append({"part": "API", "what": p, "status": "note", "detail": f"not available: {text[:200]}"})
        elif status >= 500:
            rows.append({"part": "API", "what": p, "status": "fail", "detail": f"HTTP {status}: {text[:200]}"})
        elif took > SLOW_S:
            rows.append({"part": "API", "what": p, "status": "slow", "detail": f"{took:.1f} s"})
        else:
            ok += 1
    pool.shutdown(wait=False, cancel_futures=True)
    rows += _processes()
    rows += _collectors(app)
    try:
        from worldmodel_api.routes.upkeep import source_health

        bad = [s for s in source_health()["sources"] if s["state"] == "failing"]
        rows += [{"part": "Sources", "what": s["name"] or s["source_id"], "status": "fail",
                  "detail": str(s.get("failing") or "")[:240]} for s in bad]
    except Exception as exc:  # noqa: BLE001
        rows.append({"part": "Sources", "what": "Every source", "status": "fail", "detail": f"could not read: {exc}"[:240]})
    return save(rows, "weekly", ok=ok)


def _processes() -> list[dict]:
    """The readers behind the front door that are not answering (front.py); nothing when there is no front door."""
    from worldmodel_api import front

    return [{"part": "Processes", "what": p["process"], "status": "fail", "detail": "stopped; the keeper answers its calls until it is back"}
            for p in front.ask_processes() if not p["up"]]


def _collectors(app) -> list[dict]:
    rows = []
    for what, path, on_key in (("Planes", "/api/v1/live/planes/status", "collecting"),
                               ("Ships", "/api/v1/live/ships/status", "collecting"),
                               ("Weather forecast", "/api/v1/weather/status", "on")):
        status, _, text = _ask(app, path)
        try:
            d = json.loads(text) if status < 400 else {}
        except ValueError:
            d = {}
        if status >= 400:
            rows.append({"part": "Collectors", "what": what, "status": "fail", "detail": f"HTTP {status}"})
        elif not d.get(on_key):
            continue  # switched off: nothing to check
        elif d.get("error"):
            rows.append({"part": "Collectors", "what": what, "status": "fail", "detail": str(d["error"])[:200]})
    return rows


def save(rows: list[dict], how: str, ok: int = 0, at: datetime | None = None) -> dict:
    """Keep one check: its rows (problems and notes) and its counts."""
    at = at or datetime.now()
    counts = {k: sum(r.get("status") == k for r in rows) for k in ("slow", "fail", "note")}
    counts["ok"] = ok + sum(r.get("status") == "ok" for r in rows)
    d = {"at": at.isoformat(timespec="seconds"), "how": how, "counts": counts,
         "rows": [{k: str(r.get(k, ""))[:300] for k in ("part", "what", "status", "detail")} for r in rows][:500]}
    f = folder()
    f.mkdir(parents=True, exist_ok=True)
    (f / f"{at.strftime('%Y-%m-%d-%H%M%S')}-{how}.json").write_text(json.dumps(d), encoding="utf-8")
    for old in sorted(f.glob("*.json"))[:-KEEP]:
        old.unlink(missing_ok=True)
    return d


def history() -> list[dict]:
    """Past checks, newest first, each with what newly went wrong since the check before it."""
    f = folder()
    checks = []
    for p in sorted(f.glob("*.json")) if f.is_dir() else []:
        try:
            checks.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    out, before = [], set()
    for c in checks:
        bad = {(r["part"], r["what"]) for r in c.get("rows", []) if r.get("status") in ("fail", "slow")}
        new = [r for r in c.get("rows", []) if r.get("status") in ("fail", "slow") and (r["part"], r["what"]) not in before]
        out.append({"at": c["at"], "how": c.get("how", ""), "counts": c.get("counts", {}), "new": new[:12]})
        before = bad
    return out[::-1]


def due(settings: dict, now: datetime | None = None) -> bool:
    if not settings.get("selfcheck_weekly", True):
        return False
    f = folder()
    weekly = sorted(f.glob("*-weekly.json")) if f.is_dir() else []
    if not weekly:
        return True
    try:
        last = datetime.strptime(weekly[-1].name[:17], "%Y-%m-%d-%H%M%S")
    except ValueError:
        return True
    return (now or datetime.now()) - last >= EVERY
