"""How much memory each refresh and build uses, and in which part of it.

A thread looks at this process every few seconds while `refresh`, `build`, `upgrade` (update.bat), `load` or
`inbox` runs, and notes the highest memory in use, per stage: each source fetched, each build step, and the work
done after a build (grades, relationship scan, finds). Where a DuckDB connection is open it also asks DuckDB how
much of that it holds, so a later memory limit can be set from real figures. The free memory left on the PC is
noted too, with what else was using a lot when it ran low.

Each run is one file, var/reports/memory/<started>-<kind>-<pid>.json, saved every SAVE_S seconds while it runs,
so a run that is stopped (update.bat, a closed window, Task Manager) still leaves what it had used by then; such
a file simply stops being updated. Data status > Refreshes reads these files (worldmodel_contract.memory).
Switched off with the setting memory_record. Never stops a refresh: every reading is a best effort.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

GB = 1024 ** 3
SAMPLE_S = 5.0        # how often memory is read
SAVE_S = 30.0         # how often the run's file is saved while it runs (a stopped run shows up to this much less)
POINT_S = 30.0        # one point on the run's memory-over-time line this often
MAX_POINTS = 1500     # points kept per run (halved when reached)
TRIVIAL_S = 120       # a run shorter than this ...
TRIVIAL_BYTES = 2 * GB  # ... that never went above this is not kept (the hourly runs with nothing due)
LOW_FREE_BYTES = 4 * GB  # the PC is short of memory below this free, or below LOW_FREE_SHARE of it
LOW_FREE_SHARE = 0.10
KEEP_DAYS = 90        # run files older than this are removed when a new run starts (each is a few KB)
OTHERS_EVERY_S = 300  # at most this often, list what else was using memory when free memory is low

_lock = threading.Lock()
_watch: "Watch | None" = None


def folder(home: Path) -> Path:
    return home / "reports" / "memory"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---- readings -------------------------------------------------------------------------------------------------

def process_memory() -> dict:
    """This process: memory in use now (working set / resident), the highest it has been since it started,
    and on Windows the memory it has asked for (commit; can be above the working set when paged out)."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            *((n, ctypes.c_size_t) for n in (
                                "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                                "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
                                "PrivateUsage"))]

            c = Counters(cb=ctypes.sizeof(Counters))
            k = ctypes.WinDLL("kernel32")
            k.GetCurrentProcess.restype = wintypes.HANDLE
            k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
            if not k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return {}
            return {"now": int(c.WorkingSetSize), "peak": int(c.PeakWorkingSetSize), "commit": int(c.PrivateUsage)}
        found = {}
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                key, _, rest = line.partition(":")
                if key in ("VmRSS", "VmHWM"):
                    found[key] = int(rest.split()[0]) * 1024
        return {"now": found.get("VmRSS"), "peak": found.get("VmHWM"), "commit": None}
    except (OSError, AttributeError, ValueError):
        return {}


def system_memory() -> dict:
    """The whole PC: memory installed and memory free (available to programs) now."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            *((n, ctypes.c_ulonglong) for n in (
                                "ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual"))]

            s = Status(dwLength=ctypes.sizeof(Status))
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
                return {}
            return {"total": int(s.ullTotalPhys), "free": int(s.ullAvailPhys)}
        found = {}
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                key, _, rest = line.partition(":")
                if key in ("MemTotal", "MemAvailable"):
                    found[key] = int(rest.split()[0]) * 1024
        return {"total": found.get("MemTotal"), "free": found.get("MemAvailable")}
    except (OSError, AttributeError, ValueError):
        return {}


def big_programs(n: int = 6) -> list[dict]:
    """The programs using the most memory now (name, memory), for a note when the PC runs short."""
    try:
        if sys.platform == "win32":
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=20,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            rows = []
            for line in out.splitlines():
                cells = re.findall(r'"([^"]*)"', line)
                if len(cells) >= 5:
                    digits = re.sub(r"\D", "", cells[4])
                    if digits:
                        rows.append((cells[0], int(cells[1]) if cells[1].isdigit() else None, int(digits) * 1024))
        else:
            rows = []
            for d in Path("/proc").iterdir():
                if not d.name.isdigit():
                    continue
                try:
                    name = (d / "comm").read_text().strip()
                    rss = int((d / "statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
                except (OSError, ValueError, IndexError):
                    continue
                rows.append((name, int(d.name), rss))
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    # one line per program name: several Chrome or Python processes add up
    total: dict[str, list] = {}
    for name, _pid, b in rows:
        t = total.setdefault(name, [0, 0])
        t[0] += b
        t[1] += 1
    best = sorted(total.items(), key=lambda kv: -kv[1][0])[:n]
    return [{"name": k, "bytes": v[0], "count": v[1]} for k, v in best]


# ---- one run --------------------------------------------------------------------------------------------------

def _group(stage: str) -> str:
    return stage.split(":", 1)[0] if ":" in stage else stage


class Watch:
    """The memory of one run: overall and per stage, saved to its file as it goes."""

    def __init__(self, home: Path, kind: str, args: list[str] | None = None):
        self.home = home
        self.kind = kind
        self.started = time.monotonic()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = folder(home) / f"{stamp}-{re.sub(r'[^a-z0-9]+', '-', kind.lower()).strip('-')}-{os.getpid()}.json"
        _prune(folder(home))
        system = system_memory()
        self.data = {
            "kind": kind, "args": args or [], "pid": os.getpid(), "started_at": _now(), "updated_at": _now(),
            "finished_at": None, "status": "running", "seconds": 0, "every_s": SAMPLE_S,
            "pc_total": system.get("total"), "peak": 0, "peak_at": None, "peak_stage": None, "peak_db": None,
            "commit_peak": None, "start_bytes": None, "low_free": None, "low_free_at": None, "low_free_stage": None,
            "others_when_low": [], "models": [], "db_limit": None, "db_threads": None, "stage": "starting", "stages": [], "points": [],
        }
        self.stage = {"name": "starting", "since": 0.0, "peak": 0, "peak_db": None, "low_free": None, "with": []}
        self.lanes: set[str] = set()
        self.models: dict[str, dict] = {}  # dbt models (and tests) running now -> what they used so far
        self.dbs: list[list] = []  # [lock, cursor, last bytes, when] per open DuckDB connection
        self.db_last: tuple[float, int] | None = None
        self._lifetime_peak = 0
        self._stop = threading.Event()
        self._saved = self._point = self._others = -1e9
        self._sample_lock = threading.Lock()
        self._save_lock = threading.Lock()
        self._final = False  # set once the run's last record is written: a late reading must not overwrite it
        self.sample()
        self.data["start_bytes"] = self.data["peak"]
        self._threads = [threading.Thread(target=self._loop, name="memwatch", daemon=True),
                         threading.Thread(target=self._db_loop, name="memwatch-db", daemon=True)]
        for t in self._threads:
            t.start()

    # -- stages
    def begin(self, name: str) -> None:
        """From now on, memory read is put down to this stage."""
        with self._sample_lock:
            self._close_stage()
            self.stage = {"name": name, "since": time.monotonic() - self.started, "peak": 0, "peak_db": None,
                          "low_free": None, "with": []}
            self.data["stage"] = name
        self.sample()

    def ended(self, name: str, then: str | None = None) -> None:
        """The stage running until now was this one (for steps only named when they end, like the build's laps)."""
        self.sample()
        with self._sample_lock:
            was, self.stage["name"] = self.stage["name"], name
            since = round(self.stage["since"], 1)
            for stage, at in (("peak_stage", "peak_at"), ("low_free_stage", "low_free_at")):
                if self.data[stage] == was and (self.data[at] or 0) >= since:
                    self.data[stage] = name  # noted under the name it had while it ran
        self.begin(then or (_group(name) + ": between steps"))

    def _close_stage(self) -> None:
        s = self.stage
        seconds = round(time.monotonic() - self.started - s["since"], 1)
        stages = self.data["stages"]
        # the same stage again (a step run twice, "between steps") adds to the one before
        same = next((x for x in stages if x["name"] == s["name"]), None)
        if same is None:
            if seconds < 1 and s["peak"] < self.data["peak"] and _group(s["name"]) == "fetch":
                return  # a source skipped as not due, and the like: nothing to learn from it
            stages.append({"name": s["name"], "group": _group(s["name"]), "at": round(s["since"], 1), "seconds": seconds,
                           "peak": s["peak"], "peak_db": s["peak_db"], "low_free": s["low_free"],
                           **({"with": s["with"]} if s["with"] else {})})
            return
        same["seconds"] = round(same["seconds"] + seconds, 1)
        if s["peak"] > same["peak"]:
            same.update(peak=s["peak"], **({"with": s["with"]} if s["with"] else {}))
        if s["peak_db"] is not None and (same["peak_db"] or 0) < s["peak_db"]:
            same["peak_db"] = s["peak_db"]
        if s["low_free"] is not None and (same["low_free"] is None or s["low_free"] < same["low_free"]):
            same["low_free"] = s["low_free"]

    def lane(self, source_id: str, on: bool) -> None:
        """A slow site fetched alongside the others started (on) or finished: its memory counts in whatever runs then."""
        with self._sample_lock:
            (self.lanes.add if on else self.lanes.discard)(source_id)

    # -- dbt models: several run at once, so each gets the most memory in use while it ran
    def model(self, name: str, on: bool) -> None:
        t = time.monotonic() - self.started
        now = process_memory().get("now") or 0  # a quick model may start and end between two readings
        with self._sample_lock:
            if on:
                self.models[name] = {"name": name, "at": round(t, 1), "peak": now, "peak_db": None,
                                     "alongside": len(self.models)}
                for m in self.models.values():
                    m["alongside"] = max(m["alongside"], len(self.models) - 1)
                return
            m = self.models.pop(name, None)
            if m is None:
                return
            m["seconds"] = round(t - m["at"], 1)
            m["peak"] = max(m["peak"], now)
            self.data["models"].append(m)
            if len(self.data["models"]) > 400:  # keep the ones that used most
                self.data["models"] = sorted(self.data["models"], key=lambda x: -x["peak"])[:300]

    # -- DuckDB's share
    def add_db(self, con) -> list | None:
        try:
            cur = con.cursor()
            if self.data["db_limit"] is None:
                lim, th = cur.execute("SELECT current_setting('memory_limit'), current_setting('threads')").fetchall()[0]
                self.data.update(db_limit=str(lim), db_threads=int(th))
        except Exception:  # noqa: BLE001
            return None
        token = [threading.Lock(), cur]
        with self._sample_lock:
            self.dbs.append(token)
        return token

    def drop_db(self, token) -> None:
        if not token:
            return
        with self._sample_lock:
            if token in self.dbs:
                self.dbs.remove(token)
        with token[0]:  # wait for a reading in progress, so the file is not held open after the build closes it
            try:
                token[1].close()
            except Exception:  # noqa: BLE001
                pass
            token[1] = None

    def _db_loop(self) -> None:
        while not self._stop.wait(SAMPLE_S):
            total, any_ok = 0, False
            for token in list(self.dbs):
                with token[0]:
                    if token[1] is None:
                        continue
                    try:
                        # fetchall, not fetchone: a result left half-read keeps its transaction open, and a CHECKPOINT then fails
                        total += int(token[1].execute("SELECT coalesce(sum(memory_usage_bytes), 0) FROM duckdb_memory()").fetchall()[0][0])
                        any_ok = True
                    except Exception:  # noqa: BLE001 - an old DuckDB, or the connection closed
                        pass
            self.db_last = (time.monotonic(), total) if any_ok else None

    # -- reading and saving
    def sample(self) -> None:
        proc, system = process_memory(), system_memory()
        t = time.monotonic() - self.started
        low_note = False
        with self._sample_lock:
            now = proc.get("now") or 0
            seen = now
            life = proc.get("peak") or 0
            if life > self._lifetime_peak:  # a new high between two readings: it happened in this stage
                if self._lifetime_peak:
                    seen = max(seen, life)
                self._lifetime_peak = life
            db = self.db_last[1] if self.db_last and time.monotonic() - self.db_last[0] < 4 * SAMPLE_S else None
            d, s = self.data, self.stage
            if seen > s["peak"]:
                s["peak"] = seen
                s["with"] = sorted(self.lanes)
            if db is not None and (s["peak_db"] is None or db > s["peak_db"]):
                s["peak_db"] = db
            for m in self.models.values():
                if seen > m["peak"]:
                    m["peak"] = seen
                if db is not None and (m["peak_db"] is None or db > m["peak_db"]):
                    m["peak_db"] = db
            if seen > d["peak"]:
                d.update(peak=seen, peak_at=round(t, 1), peak_stage=s["name"], peak_db=db)
            if proc.get("commit") and (d["commit_peak"] or 0) < proc["commit"]:
                d["commit_peak"] = proc["commit"]
            free = system.get("free")
            if free is not None:
                if s["low_free"] is None or free < s["low_free"]:
                    s["low_free"] = free
                if d["low_free"] is None or free < d["low_free"]:
                    d.update(low_free=free, low_free_at=round(t, 1), low_free_stage=s["name"])
                    low_note = is_short(free, d["pc_total"]) and t - self._others >= OTHERS_EVERY_S
            if t - self._point >= POINT_S:
                self._point = t
                d["points"].append([round(t), now, db, free])
                if len(d["points"]) > MAX_POINTS:
                    d["points"] = d["points"][::2]
        if low_note:  # outside the lock: tasklist takes a moment
            self._others = t
            found = big_programs()
            if found:
                with self._sample_lock:
                    self.data["others_when_low"] = found
        if t - self._saved >= SAVE_S:
            self.save()

    def _loop(self) -> None:
        while not self._stop.wait(SAMPLE_S):
            try:
                self.sample()
            except Exception:  # noqa: BLE001 - never stop a refresh over a reading
                pass

    def snapshot(self) -> dict:
        with self._sample_lock:
            d = json.loads(json.dumps(self.data))
            s = self.stage
            d["stages"].append({"name": s["name"], "group": _group(s["name"]), "at": round(s["since"], 1),
                                "seconds": round(time.monotonic() - self.started - s["since"], 1), "peak": s["peak"],
                                "peak_db": s["peak_db"], "low_free": s["low_free"], "running": True,
                                **({"with": s["with"]} if s["with"] else {})})
            t = time.monotonic() - self.started
            for m in self.models.values():  # running now: kept if the run is stopped here
                d["models"].append({**m, "seconds": round(t - m["at"], 1), "running": True})
            d["seconds"] = round(t, 1)
            d["updated_at"] = _now()
            return d

    def save(self, d: dict | None = None) -> None:
        self._saved = time.monotonic() - self.started
        final = d is not None
        d = d or self.snapshot()
        with self._save_lock:
            if self._final and not final:
                return
            self._write(d)

    def _write(self, d: dict) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:  # a reader has it open (Windows): saved at the next go
            pass

    def finish(self, status: str) -> dict:
        self._stop.set()
        self.sample()
        with self._sample_lock:
            self._close_stage()
            self.stage = {"name": "finished", "since": time.monotonic() - self.started, "peak": 0, "peak_db": None,
                          "low_free": None, "with": []}
            d = json.loads(json.dumps(self.data))
        d.update(status=status, finished_at=_now(), updated_at=_now(), seconds=round(time.monotonic() - self.started, 1),
                 stage=None)
        with self._save_lock:
            self._final = True
            if d["seconds"] < TRIVIAL_S and d["peak"] < TRIVIAL_BYTES:
                try:  # a quick, small run (most hourly runs): not worth a file
                    self.path.unlink(missing_ok=True)
                except OSError:
                    pass
            else:
                self._write(d)
        return d


def _prune(where: Path) -> None:
    cut = time.time() - KEEP_DAYS * 86400
    try:
        for f in where.glob("*.json"):
            if f.stat().st_mtime < cut:
                f.unlink(missing_ok=True)
        for f in where.glob("*.tmp"):
            if f.stat().st_mtime < time.time() - 86400:
                f.unlink(missing_ok=True)
    except OSError:
        pass


def is_short(free: int | None, total: int | None) -> bool:
    """Whether the PC was short of memory: under 4 GB free, or under a tenth of what it has."""
    if free is None:
        return False
    return free < LOW_FREE_BYTES or bool(total and free < LOW_FREE_SHARE * total)


# ---- the module-level helpers the pipeline calls (all do nothing when no run is watched) ----------------------

def on(home: Path) -> bool:
    try:
        from worldmodel_contract import local

        return bool(local.load_settings(home).get("memory_record", True))
    except Exception:  # noqa: BLE001
        return True


@contextmanager
def watching(home: Path, kind: str, args: list[str] | None = None):
    """Watch the memory of this run, unless an outer command already does (refresh builds; load builds) or
    the setting memory_record is off. Yields the Watch, or None."""
    global _watch
    with _lock:
        outer = _watch is not None
        if not outer and on(home):
            try:
                _watch = Watch(home, kind, args)
            except Exception:  # noqa: BLE001
                _watch = None
        mine = _watch if not outer else None
    if mine is None:
        yield _watch
        return
    status = "ok"
    try:
        yield mine
    except KeyboardInterrupt:
        status = "stopped"
        raise
    except SystemExit as exc:
        status = "ok" if exc.code in (0, 3, None) else "failed"
        raise
    except BaseException as exc:  # typer.Exit is a RuntimeError subclass in click
        code = getattr(exc, "exit_code", None)
        status = "ok" if code in (0, 3) else "failed"
        raise
    finally:
        with _lock:
            _watch = None
        try:
            done = mine.finish(status)
            line = words(done)
            if line:
                print(line, flush=True)
        except Exception:  # noqa: BLE001
            pass


def current() -> Watch | None:
    return _watch


def begin(name: str) -> None:
    w = _watch
    if w is not None:
        try:
            w.begin(name)
        except Exception:  # noqa: BLE001
            pass


def ended(name: str, then: str | None = None) -> None:
    w = _watch
    if w is not None:
        try:
            w.ended(name, then)
        except Exception:  # noqa: BLE001
            pass


def lane(source_id: str, on_: bool) -> None:
    w = _watch
    if w is not None:
        w.lane(source_id, on_)


def summary() -> dict | None:
    """The run so far, short, for the refresh log record."""
    w = _watch
    if w is None:
        return None
    d = w.snapshot()
    return {"file": w.path.name, "peak": d["peak"], "peak_stage": d["peak_stage"], "low_free": d["low_free"],
            "pc_total": d["pc_total"]}


@contextmanager
def duckdb_share(con):
    """While this DuckDB connection is open, also read how much memory DuckDB holds."""
    w = _watch
    token = w.add_db(con) if w is not None else None
    try:
        yield
    finally:
        if token is not None:
            w.drop_db(token)


@contextmanager
def db_quiet():
    """No DuckDB reading while this runs (a CHECKPOINT): it must be the only transaction."""
    w = _watch
    locks = [t[0] for t in list(w.dbs)] if w is not None else []
    for lk in locks:
        lk.acquire()
    try:
        yield
    finally:
        for lk in locks:
            lk.release()


def add_db(con):
    w = _watch
    return (w, w.add_db(con)) if w is not None else None


def drop_db(handle) -> None:
    if handle:
        handle[0].drop_db(handle[1])


@contextmanager
def dbt_models(db_path: Path):
    """A dbt callback noting when each model or test starts and ends; and, once dbt has opened the warehouse, a
    second connection to the same DuckDB database (DuckDB shares one database per file and settings within a
    process), so DuckDB's share is read while dbt runs too. Closed again as soon as dbt is done."""
    w = _watch
    joined: list = []

    def callback(event) -> None:
        if w is None:
            return
        try:
            name = event.info.name
            if name not in ("NodeStart", "NodeFinished"):
                return
            node = event.data.node_info
            label = getattr(node, "node_name", None) or getattr(node, "unique_id", "?")
            w.model(label, name == "NodeStart")
            if name == "NodeFinished" and not joined:
                joined.append(None)  # tried once, whatever happens
                import duckdb

                con = duckdb.connect(str(db_path))  # the same database dbt has open, as dbt opened it
                joined[0] = (con, w.add_db(con))
        except Exception:  # noqa: BLE001 - never stop a build over a reading
            pass

    try:
        yield callback
    finally:
        if joined and joined[0]:
            con, token = joined[0]
            w.drop_db(token)
            try:
                con.close()
            except Exception:  # noqa: BLE001
                pass


def gb(b: int | None) -> str:
    return "?" if b is None else f"{b / GB:.1f} GB"


def words(d: dict) -> str | None:
    """One line for the console at the end of a run."""
    if not d.get("peak"):
        return None
    where = f" during {d['peak_stage']}" if d.get("peak_stage") else ""
    db = f" (DuckDB {gb(d['peak_db'])} of it)" if d.get("peak_db") else ""
    total = f" of the PC's {d['pc_total'] / GB:.0f} GB" if d.get("pc_total") else ""
    free = d.get("low_free")
    low = (f"; lowest free on the PC {gb(free)}" + (" - SHORT OF MEMORY" if is_short(free, d.get("pc_total")) else "")
           if free is not None else "")
    return f"Memory: highest {gb(d['peak'])}{total}{where}{db}{low}. (Data status > Refreshes > Memory)"
