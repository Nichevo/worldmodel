"""Memory used by refreshes and builds, for Data status > Refreshes > Memory.

Reads the files the pipeline writes as each run goes (var/reports/memory, see worldmodel_data.memwatch): the most
memory in use, per stage (each source fetched, each build step, the work after a build), DuckDB's share where it
could be read, and the lowest free memory on the PC. A run whose file stopped being updated before it finished was
stopped partway (update.bat, a closed window, Task Manager); what it had used until then is shown.

A note is only given when it matters: a run that went well over what that kind of run usually takes, or that left
the PC short of memory.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from worldmodel_contract import local

GB = 1024 ** 3
STALE_S = 180          # the pipeline saves every 30 s: a file this old without "finished" is a stopped run
OVER_TIMES = 1.5       # "well over usual": this many times the usual highest ...
OVER_BYTES = 2 * GB    # ... and at least this much more
USUAL_OF = 10          # the usual: the median of up to this many earlier runs of the same kind that finished ...
USUAL_MIN = 3          # ... once there are this many
LOW_FREE_BYTES = 4 * GB
LOW_FREE_SHARE = 0.10
NAME = re.compile(r"^\d{8}T\d{6}Z-[a-z0-9-]+-\d+\.json$")
KINDS = {"refresh": "Refresh (refresh.bat, nightly)", "refresh --due": "Hourly timetables (refresh --due)",
         "refresh --only": "Refresh of chosen sources", "build": "Build", "upgrade": "Update (update.bat rebuild)",
         "load": "Load files", "inbox": "Inbox"}
_cache: dict[str, tuple[float, dict]] = {}  # file name -> (mtime, record), read once per change


def folder(root: Path | None = None) -> Path:
    return (root or local.home()) / "reports" / "memory"


def is_short(free, total) -> bool:
    if free is None:
        return False
    return free < LOW_FREE_BYTES or bool(total and free < LOW_FREE_SHARE * total)


def _read(p: Path) -> dict | None:
    try:
        mtime = p.stat().st_mtime
        hit = _cache.get(p.name)
        if hit and hit[0] == mtime:
            return hit[1]
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    d["file"] = p.name
    _cache[p.name] = (mtime, d)
    return d


def _age_s(iso: str | None, now: datetime) -> float | None:
    try:
        return (now - datetime.fromisoformat(iso)).total_seconds()
    except (TypeError, ValueError):
        return None


def _state(d: dict, now: datetime) -> str:
    if d.get("finished_at"):
        return {"ok": "finished", "failed": "failed", "stopped": "stopped"}.get(d.get("status"), "finished")
    age = _age_s(d.get("updated_at"), now)
    return "running" if age is not None and age < STALE_S else "stopped partway"


def _short_run(d: dict, now: datetime) -> dict:
    stages = [s for s in d.get("stages") or [] if isinstance(s, dict)]
    groups: dict[str, dict] = {}
    for s in stages:
        g = groups.setdefault(s.get("group") or "other", {"group": s.get("group") or "other", "peak": 0, "seconds": 0.0})
        g["peak"] = max(g["peak"], s.get("peak") or 0)
        g["seconds"] = round(g["seconds"] + (s.get("seconds") or 0), 1)
    # runs before 30 Dec 2026 noted these as "between steps"; the stages themselves are named right
    peak_stage, low_stage = d.get("peak_stage"), d.get("low_free_stage")
    if str(peak_stage).endswith("between steps") and stages:
        peak_stage = max(stages, key=lambda s: s.get("peak") or 0).get("name")
    low = [s for s in stages if s.get("low_free") is not None]
    if str(low_stage).endswith("between steps") and low:
        low_stage = min(low, key=lambda s: s["low_free"]).get("name")
    return {
        "file": d["file"], "kind": d.get("kind"), "label": KINDS.get(d.get("kind"), d.get("kind")),
        "started_at": d.get("started_at"), "finished_at": d.get("finished_at"), "state": _state(d, now),
        "seconds": d.get("seconds"), "peak": d.get("peak") or 0, "peak_stage": peak_stage,
        "peak_db": d.get("peak_db"), "commit_peak": d.get("commit_peak"), "start_bytes": d.get("start_bytes"),
        "pc_total": d.get("pc_total"), "low_free": d.get("low_free"), "low_free_stage": low_stage,
        "short": is_short(d.get("low_free"), d.get("pc_total")), "stage_now": d.get("stage") if not d.get("finished_at") else None,
        "db_limit": d.get("db_limit"), "db_threads": d.get("db_threads"),
        "groups": sorted(groups.values(), key=lambda g: -g["peak"]),
    }


def _notes(runs: list[dict]) -> None:
    """The usual highest for each run's kind (from the runs before it) and whether this one was well over it."""
    by_kind: dict[str, list[int]] = {}
    for r in reversed(runs):  # oldest first
        before = by_kind.setdefault(r["kind"] or "", [])
        usual = median(before[-USUAL_OF:]) if len(before) >= USUAL_MIN else None
        r["usual"] = usual
        r["over"] = bool(usual and r["peak"] > OVER_TIMES * usual and r["peak"] - usual >= OVER_BYTES)
        if r["state"] == "finished":
            before.append(r["peak"])


def listing(root: Path | None = None, limit: int = 60) -> dict:
    """The newest runs (newest first), each short, with the stages of the newest in full; and the note, if any."""
    f = folder(root)
    files = sorted((p for p in f.glob("*.json") if NAME.match(p.name)), reverse=True)[:400] if f.is_dir() else []
    now = datetime.now(timezone.utc)
    full = [d for d in (_read(p) for p in files) if d]
    runs = [_short_run(d, now) for d in full]
    _notes(runs)
    runs = runs[:limit]
    note = None
    for r in runs[:5]:  # the newest few runs only: an old warning is not repeated
        age = _age_s(r["started_at"], now)
        if age is not None and age > 7 * 86400:
            break
        why = []
        if r["over"]:
            why.append(f"used {r['peak'] / GB:.1f} GB, over its usual {r['usual'] / GB:.1f} GB")
        if r["short"]:
            why.append(f"left only {r['low_free'] / GB:.1f} GB free on the PC" + (f" (during {r['low_free_stage']})" if r["low_free_stage"] else ""))
        if why:
            note = {"file": r["file"], "label": r["label"], "started_at": r["started_at"], "words": " and ".join(why),
                    "over": r["over"], "short": r["short"], "peak_stage": r["peak_stage"]}
            break
    return {"runs": runs, "note": note, "newest": run(runs[0]["file"], root) if runs else None,
            "folder": f.as_posix(), "rules": {"over_times": OVER_TIMES, "over_gb": OVER_BYTES / GB,
                                               "low_free_gb": LOW_FREE_BYTES / GB, "low_free_share": LOW_FREE_SHARE}}


def run(name: str, root: Path | None = None) -> dict | None:
    """One run in full: every stage (largest first) and its memory over time."""
    if not NAME.match(name or ""):
        return None
    d = _read(folder(root) / name)
    if not d:
        return None
    now = datetime.now(timezone.utc)
    out = _short_run(d, now)
    out["stages"] = sorted((s for s in d.get("stages") or [] if isinstance(s, dict)), key=lambda s: -(s.get("peak") or 0))
    # dbt models (and tests), largest first: several run at once, so a model's figure is the whole run's while it ran
    out["models"] = sorted((m for m in d.get("models") or [] if isinstance(m, dict)), key=lambda m: -(m.get("peak") or 0))[:40]
    out["points"] = d.get("points") or []  # [seconds since start, this run's memory, DuckDB's, free on the PC]
    out["others_when_low"] = d.get("others_when_low") or []
    out["args"] = d.get("args") or []
    return out
