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


def db_threads() -> int:
    """The setting db_threads (Settings > How the web app runs > Speed): CPU threads DuckDB may use for
    the API's reads, 0 for every core. WORLDMODEL_DB_THREADS overrides it (tests, trying values)."""
    env = os.environ.get("WORLDMODEL_DB_THREADS")
    if env:
        return max(0, int(env))
    from worldmodel_contract import local
    try:
        return max(0, int(local.load_settings().get("db_threads", 4)))
    except (TypeError, ValueError, OSError):
        return 4


def _set_threads(o: "Opened") -> None:
    """Keep the connection's thread count at the setting. On a 32-thread PC (Dec 2026) DuckDB's default of
    every core made each small read of series take about 0.6 s inside the API, mostly waiting on the other
    threads and on Windows' memory lock; with 4 the same read took 17 ms outside the API, against 85 ms."""
    want = db_threads()
    if o.meta.get("_threads") == str(want):
        return
    cur = o.con.cursor()
    try:
        cur.execute("RESET threads" if want == 0 else f"SET threads = {int(want)}")
    except duckdb.Error:
        pass  # keep DuckDB's own number rather than fail every call
    finally:
        cur.close()
    o.meta["_threads"] = str(want)


MEMORY_LIMIT: str | None = None  # DuckDB's memory_limit for the API's reads; None = DuckDB's own (most of the RAM)


def _set_memory(o: "Opened") -> None:
    """Keep the connection's memory_limit at MEMORY_LIMIT. Lowered while another program has the GPU paused
    (slim.py): DuckDB then drops the parts of the file it kept read, and reads them again when asked."""
    want = MEMORY_LIMIT or ""
    if o.meta.get("_memory") == want:  # None at first: set once on each new connection
        return
    cur = o.con.cursor()
    try:
        cur.execute(f"SET memory_limit = '{want}'" if want else "RESET memory_limit")
    except duckdb.Error:
        pass
    finally:
        cur.close()
    o.meta["_memory"] = want


_room_lock = threading.Lock()
_room_users = 0


class more_room:
    """For one query that ran out of the lowered memory_limit (slim.py): DuckDB's usual room while it runs once more.
    The limit is the whole connection's, so it goes back down only when no such query is still running."""

    def __init__(self, o: "Opened"):
        self.o = o

    def __enter__(self) -> "more_room":
        global _room_users
        with _room_lock:
            _room_users += 1
            cur = self.o.con.cursor()
            try:
                cur.execute("RESET memory_limit")
            finally:
                cur.close()
            self.o.meta["_memory"] = ""
        return self

    def __exit__(self, *exc) -> None:
        global _room_users
        with _room_lock:
            _room_users -= 1
            if _room_users == 0:
                self.o.meta.pop("_memory", None)  # set again (to MEMORY_LIMIT, if still lowered) now, not at the next lookup
                try:
                    _set_memory(self.o)
                except duckdb.Error:
                    pass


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
            _set_threads(o)
            _set_memory(o)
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
