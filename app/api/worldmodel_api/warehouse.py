"""Find and open the warehouse, read-only, and follow it when the pipeline swaps in a new build.

WORLDMODEL_WAREHOUSE may name
  * a .duckdb file, or
  * a data folder (the pipeline's WORLDMODEL_HOME) holding warehouse/CURRENT.
If unset: the pipeline's data folder (WORLDMODEL_HOME, else ./var) when it has a live
build, else the sample shipped in app/sample/.
The app never writes to the warehouse.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb

from worldmodel_contract import SCHEMA_VERSION, is_compatible

SAMPLE = Path(__file__).resolve().parents[2] / "sample" / "worldmodel-sample.duckdb"


class WarehouseError(RuntimeError):
    pass


@dataclass
class Opened:
    path: Path
    mtime: float
    con: duckdb.DuckDBPyConnection
    meta: dict[str, str]


def resolve(setting: str | None = None) -> Path:
    setting = setting if setting is not None else os.environ.get("WORLDMODEL_WAREHOUSE", "")
    home = os.environ.get("WORLDMODEL_HOME")
    candidates = [Path(setting).expanduser()] if setting else [Path(home).expanduser() if home else Path.cwd() / "var", SAMPLE]
    for c in candidates:
        if c.is_file():
            return c.resolve()
        pointer = c / "warehouse" / "CURRENT"
        if not pointer.exists():
            pointer = c / "CURRENT"
        if pointer.exists():
            target = pointer.parent / "builds" / pointer.read_text().strip()
            if target.exists():
                return target.resolve()
        if setting:
            raise WarehouseError(f"WORLDMODEL_WAREHOUSE={setting} is neither a .duckdb file nor a folder "
                                 f"with a live build (warehouse/CURRENT)")
    raise WarehouseError(f"no warehouse found: set WORLDMODEL_WAREHOUSE, run the pipeline, or restore {SAMPLE}")


class Warehouse:
    """One read-only connection, reopened when the live build changes."""

    def __init__(self, setting: str | None = None):
        self.setting = setting
        self._opened: Opened | None = None
        self._checked = 0.0
        self._lock = threading.Lock()

    def _open(self, path: Path) -> Opened:
        # No replacement scans: a missing table must be an error, not a Python variable of the
        # same name picked up from the calling function (a "cities" function, say).
        con = duckdb.connect(str(path), read_only=True, config={"python_enable_replacements": False})
        try:
            meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
        except duckdb.Error as exc:
            con.close()
            raise WarehouseError(f"{path} has no meta table; is it a worldmodel warehouse? ({exc})")
        found = meta.get("schema_version", "0.0.0")
        if not is_compatible(found, SCHEMA_VERSION):
            con.close()
            raise WarehouseError(f"{path} has schema {found}; this app reads {SCHEMA_VERSION}. "
                                 "Close the app and run update.bat, which rebuilds it from the data already downloaded.")
        return Opened(path, path.stat().st_mtime, con, meta)

    RECHECK = 2.0  # seconds: how often the live build is looked up again (every query asks)

    def current(self) -> Opened:
        o = self._opened
        if o is not None and time.monotonic() - self._checked < self.RECHECK:
            return o  # looked up a moment ago: a new build shows within RECHECK seconds
        with self._lock:
            path = resolve(self.setting)
            o = self._opened
            self._checked = time.monotonic()
            if o is None or o.path != path or o.mtime != path.stat().st_mtime:
                # The old connection is not closed here: requests still running on its cursors
                # (another thread) would fail with "connection closed". It closes itself once
                # nothing uses it any more.
                self._opened = o = self._open(path)
            return o

    def has_filled(self) -> bool:
        """Whether the live build has series_filled (our estimates; schema 1.24.0 and later)."""
        o = self.current()
        if "has_filled" not in o.meta:
            # on a cursor of its own: the shared connection refuses a second call while another
            # thread's request is using it
            cur = o.con.cursor()
            try:
                o.meta["has_filled"] = "1" if cur.execute(
                    "SELECT count(*) FROM information_schema.tables WHERE table_name = 'series_filled'").fetchone()[0] else ""
            finally:
                cur.close()
        return bool(o.meta["has_filled"])

    def cursor(self) -> duckdb.DuckDBPyConnection:
        """A cursor per request: DuckDB connections are not safe to share across threads."""
        return self.current().con.cursor()

    @property
    def is_sample(self) -> bool:
        return self.current().path == SAMPLE.resolve()
