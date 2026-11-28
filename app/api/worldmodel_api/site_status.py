"""How far the power plant grounds (source osm_power_sites) have got: the squares of the world
read so far (progress.json, written by the download after each square), the outlines in the
live build by kind of plant, and what the last refreshes did with the source. For the status
box beside the Places in view table and on the Power plants Details page."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from worldmodel_contract import local

SOURCE = "osm_power_sites"
LAYER = "power_sites"


def _progress(home: Path) -> dict | None:
    root = home / "raw" / SOURCE
    dirs = [p for p in root.glob("*/*") if p.is_dir() and p.parent.name != "_incoming" and (p / "progress.json").exists()]
    if not dirs:
        return None
    newest = max(dirs, key=lambda p: (p.name, p.parent.name))
    try:
        return json.loads((newest / "progress.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _tries(home: Path, n: int = 5) -> list[dict]:
    """The last n refreshes that touched the source, newest first."""
    out = []
    for run in reversed(local.read_refresh_log(home)):
        for s in run.get("sources") or []:
            if s.get("source_id") == SOURCE:
                out.append({"at": run.get("started_at"), "status": s.get("status"),
                            "note": s.get("error") or s.get("note") or "", "seconds": s.get("seconds")})
        if len(out) >= n:
            break
    return out


def status(q: Callable, has: Callable[[str], bool]) -> dict:
    home = local.home()
    on = bool(local.load_settings().get("power_sites_fetch", True))
    progress = _progress(home)
    tries = _tries(home)
    outlines, by_fuel = 0, []
    if has("geo_features"):
        by_fuel = q("""SELECT coalesce(json_extract_string(props, '$.fuel'), 'Other') AS fuel, count(*) AS n
                       FROM geo_features WHERE layer_id = ? GROUP BY 1 ORDER BY n DESC""", [LAYER])
        outlines = sum(r["n"] for r in by_fuel)
    stored = q("SELECT max(retrieved_at) AS at FROM vintages WHERE source_id = ?", [SOURCE]) if has("vintages") else []
    last = tries[0] if tries else None
    if not on:
        state, say = "off", "Switched off in Settings (Power plant grounds), so refreshes leave it alone."
    elif progress and progress.get("read", 0) >= progress.get("squares", 1):
        state, say = "done", "Every square of the world has been read; refreshes read each one again after a year."
    elif last and last["status"] == "error":
        state, say = "stuck", "The last refresh could not read any more: " + last["note"]
    elif progress:
        state, say = "working", "Part read. Each refresh reads more (up to 20 minutes), until the whole world is in."
    else:
        state, say = "not_started", ("Nothing read yet: run update.bat, then refresh.bat (or refresh.bat --only osm_power_sites)."
                                     if not tries else "Nothing read yet.")
    if progress and outlines == 0 and progress.get("read"):
        say += " Squares are read but the map has no outlines yet: the build after the refresh puts them in."
    return {"state": state, "say": say, "switched_on": on, "progress": progress, "outlines": outlines,
            "by_fuel": by_fuel, "stored_at": (stored[0]["at"] if stored else None), "tries": tries}
