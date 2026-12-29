"""The refresh log: one JSON line per refresh or build, for the Data status page.

Each record says, per source, whether a new vintage came in, how much was
downloaded and how long it took, and how many rows the new build added, changed
or removed against the build before it; plus the checks and the disk use by
category afterwards. Kept at warehouse/refresh_log.jsonl and never rewritten,
only appended to.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from worldmodel_contract import local
from worldmodel_data import memwatch
from worldmodel_data.config import Paths

log = logging.getLogger(__name__)

KEY = "source_id, indicator_id, entity_id, period_start, freq, breakdown, variant"  # series holds one vintage per source


def diff_builds(new: Path, previous: Path | None) -> dict[str, dict]:
    """Rows added, changed and removed per source between two builds' series tables."""
    con = duckdb.connect(str(new), read_only=True)
    try:
        if previous is None or not previous.exists() or previous.resolve() == new.resolve():
            found = con.execute("SELECT source_id, count(*) FROM series GROUP BY 1").fetchall()
            return {s: {"rows": n, "added": n, "changed": 0, "removed": 0} for s, n in found}
        con.execute(f"ATTACH '{previous.as_posix()}' AS prev (READ_ONLY)")
        found = con.execute(f"""
            WITH a AS (SELECT {KEY}, value, true AS here FROM series),
                b AS (SELECT {KEY}, value, true AS here FROM prev.series)
            SELECT coalesce(a.source_id, b.source_id) AS source_id,
                count(a.here) AS rows,
                count(*) FILTER (WHERE a.here AND b.here IS NULL) AS added,
                -- aggregates are sums in parallel, so identical inputs can differ in the last bits
                count(*) FILTER (WHERE a.here AND b.here AND (a.value IS DISTINCT FROM b.value) AND
                    coalesce(abs(a.value - b.value) > 1e-9 * greatest(abs(a.value), abs(b.value)), true)) AS changed,
                count(*) FILTER (WHERE a.here IS NULL AND b.here) AS removed
            FROM a FULL JOIN b USING ({KEY}) GROUP BY 1""").fetchall()
        return {s: {"rows": r, "added": ad, "changed": ch, "removed": rm} for s, r, ad, ch, rm in found}
    except duckdb.Error as exc:
        log.warning("could not compare builds: %s", exc)
        return {}
    finally:
        con.close()


def append(paths: Paths, record: dict) -> None:
    path = local.refresh_log_path(paths.home)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, default=str) + "\n")


def storage_lines(paths: Paths) -> list[str]:
    """Plain-text storage summary for the refresh output and build report, with any warning."""
    st = local.storage(paths.home, freeable=False)
    lines = []
    warn, critical = st["warn_at"], st["critical_at"]
    for lim in st["limits"]:
        if lim["key"] == "drive":
            note = ("" if lim["level"] == "ok" else
                    f"WARNING: only {lim['free'] / local.GB:.1f} GB free on the drive; free up space or move the data folder.")
            lines.append(f"{lim['label']}: {lim['free'] / local.GB:.1f} GB free of {lim['limit'] / local.GB:.0f} GB. {note}".rstrip())
            continue
        share = lim["used"] / lim["limit"] if lim["limit"] else 0
        note = {"warn": f"WARNING: over {warn:.0%} of the limit; review the limit or free up space.",
                "critical": f"WARNING: over {critical:.0%} of the limit; free up space or raise the limit in Settings.",
                "full": "LIMIT REACHED: large downloads are skipped until space is freed or the limit is raised."
                }.get(lim["level"], "")
        lines.append(f"{lim['label']}: {lim['used'] / local.GB:.2f} GB of {lim['limit'] / local.GB:.0f} GB "
                     f"({share:.0%}). {note}".rstrip())
    return lines


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


STAGES = {"(slow sites fetched alongside)": "fetch: waiting for the slow sites alongside",
          "(building the warehouse)": "build: getting ready"}


class Progress:
    """How far a refresh has got, for the Data status page: written to
    warehouse/refresh_progress.json as each source starts, and marked finished at the end.
    Sources fetched alongside the others (slow sites, each in a lane of its own) are listed under
    "lanes" while they run, with when they started and a few words on how their wait is going."""

    def __init__(self, paths: Paths, sources: list[str]):
        import os
        import threading

        self._lock = threading.Lock()  # the lanes write from their own threads
        self.path = paths.home / "warehouse" / "refresh_progress.json"
        self.data = {"pid": os.getpid(), "started_at": _now(), "total": len(sources), "done": 0, "current": None,
                     "note": None, "lanes": {}, "sources": sources, "finished_at": None}
        self._write()

    def start(self, what: str) -> None:
        with self._lock:
            if self.data["current"] is not None and not str(self.data["current"]).startswith("("):
                self.data["done"] += 1
            self.data.update(current=what, note=None)
            self._write()
        # the memory record names the stage the same way (worldmodel_data.memwatch)
        memwatch.begin(STAGES.get(what, f"fetch: {what}"))

    def lane_start(self, source_id: str) -> None:
        with self._lock:
            self.data["lanes"][source_id] = {"since": _now(), "note": None}
            self._write()
        memwatch.lane(source_id, True)

    def lane_end(self, source_id: str) -> None:
        with self._lock:
            self.data["lanes"].pop(source_id, None)
            self._write()
        memwatch.lane(source_id, False)

    def note(self, source_id: str, text: str) -> None:
        """A few words on how a slow source's wait is going (its lane's, or the current source's)."""
        with self._lock:
            if source_id in self.data["lanes"]:
                self.data["lanes"][source_id]["note"] = text
            elif self.data["current"] == source_id:
                self.data["note"] = text
            else:
                return
            self._write()

    def lanes(self) -> dict[str, dict]:
        with self._lock:
            return {k: dict(v) for k, v in self.data["lanes"].items()}

    def finish(self) -> None:
        with self._lock:
            self.data.update(current=None, note=None, lanes={}, finished_at=_now(), done=self.data["total"])
            self._write()

    def _write(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data), encoding="utf-8")
        except OSError:
            pass
