"""The builds the pipeline keeps (warehouse/builds), for the Data page's Builds card: when each was
made, how long each step took, whether it is the live one, and going back to an earlier one.

Going back only rewrites warehouse/CURRENT (the pipeline's pointer to the live build); the app
follows it within a couple of seconds. The next refresh makes a new build as usual.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from worldmodel_contract import SCHEMA_VERSION, is_compatible, local

ID = re.compile(r"^\d{8}T\d{6}Z$")
TIMING_LINE = re.compile(r"\|\s*build:timing\s*\|[^|]*\|[^|]*\|\s*Took [\d.]+ min: ([^|]*)\|")
STEP = re.compile(r"([^,]+?) (\d+(?:\.\d+)?) s(?:,|$)")
_schemas: dict[tuple[str, float], str] = {}  # (path, mtime) -> schema_version, read once per file


def _dirs(root: Path | None = None) -> tuple[Path, Path, Path]:
    wh = (root or local.home()) / "warehouse"
    return wh / "builds", wh / "reports", wh / "CURRENT"


def _when(build_id: str) -> str | None:
    try:
        return datetime.strptime(build_id, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).isoformat()
    except ValueError:
        return None


def timing(reports: Path, build_id: str) -> dict | None:
    """Step times saved by the build (<id>.timing.json), else read from the report's build:timing line
    (builds from 8 Dec 2026 on), else None."""
    p = reports / f"{build_id}.timing.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    try:
        m = TIMING_LINE.search((reports / f"{build_id}.md").read_text(encoding="utf-8"))
    except OSError:
        return None
    if not m:
        return None
    steps = {k.strip(): float(v) for k, v in STEP.findall(m.group(1).strip())}
    return {"build_id": build_id, "seconds": round(sum(steps.values()), 1), "steps": steps, "dbt_slowest": []} if steps else None


def _schema(path: Path, live_path: Path | None) -> str | None:
    key = (str(path), path.stat().st_mtime)
    if key not in _schemas:
        try:
            # same settings as the app's own connection, so DuckDB does not refuse a second one
            con = duckdb.connect(str(path), read_only=True, config={"python_enable_replacements": False})
            try:
                _schemas[key] = dict(con.execute("SELECT key, value FROM meta").fetchall()).get("schema_version", "0.0.0")
            finally:
                con.close()
        except (duckdb.Error, OSError):
            return None
    return _schemas[key]


def listing(root: Path | None = None) -> dict:
    """Every kept build, newest first, and the step times of every build that has them (for the chart)."""
    builds, reports, pointer = _dirs(root)
    try:
        live = pointer.read_text().strip()
    except OSError:
        live = ""
    newest_ok = ""
    out = []
    for f in sorted(builds.glob("*.duckdb"), reverse=True) if builds.is_dir() else []:
        failed = f.name.endswith(".failed.duckdb")
        bid = f.name.split(".")[0]
        if not ID.match(bid):
            continue
        if not failed and not newest_ok:
            newest_ok = bid
        schema = None if failed else _schema(f, None)
        usable = bool(schema) and is_compatible(schema, SCHEMA_VERSION)
        t = timing(reports, bid)
        out.append({"build_id": bid, "file": f.name, "made": _when(bid), "status": "failed" if failed else "live" if f.name == live else "kept",
                    "seconds": t["seconds"] if t else None, "steps": t["steps"] if t else None,
                    "dbt_slowest": t.get("dbt_slowest", []) if t else [],
                    "schema_version": schema, "usable": usable and not failed and f.name != live,
                    "why_not": None if failed or usable else f"made by an older version of the app (schema {schema})",
                    "size": f.stat().st_size, "report": (reports / f"{bid}.md").as_posix() if (reports / f"{bid}.md").exists() else None})
    history = []
    ids = {p.name.split(".")[0] for pat in ("*.md", "*.timing.json") for p in reports.glob(pat)} if reports.is_dir() else set()
    for bid in sorted(ids):
        if ID.match(bid):
            t = timing(reports, bid)
            if t:
                history.append({"build_id": bid, "made": _when(bid), "seconds": t["seconds"], "steps": t["steps"],
                                "status": t.get("status") or ("failed" if (builds / f"{bid}.failed.duckdb").exists() else "ok")})
    return {"live": live.split(".")[0] if live else None, "newest": newest_ok or None,
            "went_back": bool(live and newest_ok and live.split(".")[0] != newest_ok), "builds": out, "history": history[-40:]}


def use(build_id: str, root: Path | None = None) -> dict:
    """Point the app at a kept build. Raises ValueError with a plain reason when it cannot."""
    builds, _, pointer = _dirs(root)
    if not ID.match(build_id or ""):
        raise ValueError("That is not a build name")
    f = builds / f"{build_id}.duckdb"
    if not f.is_file():
        raise ValueError("That build is no longer kept")
    schema = _schema(f, None)
    if not schema or not is_compatible(schema, SCHEMA_VERSION):
        raise ValueError(f"That build was made by an older version of the app (schema {schema}); it can't be read now")
    tmp = pointer.with_suffix(".tmp")
    tmp.write_text(f.name + "\n")
    os.replace(tmp, pointer)
    return listing(root)
