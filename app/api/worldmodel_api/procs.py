"""Which of the app's processes this is, and what a reader may not do.

The API can run as several processes behind one address (front.py): the "keeper", which is the whole server
(every change, the live collectors, jobs and background work), and "reader-1", "reader-2"..., which only answer
the calls listed in reader_routes.yaml. Run on its own, the API is the keeper.
"""

from __future__ import annotations

import os
import re
import sys
import time

KEEPER = "keeper"


def name() -> str:
    """This process (WORLDMODEL_PROCESS): "keeper", the only one unless it says otherwise."""
    return re.sub(r"[^a-z0-9-]", "", os.environ.get("WORLDMODEL_PROCESS", "").lower()) or KEEPER


def is_reader() -> bool:
    return name().startswith("reader")


class KeeperOnly(RuntimeError):
    """A reader was about to do the keeper's work (save one of your files). Answered as 421, and the front door
    then asks the keeper instead."""


def keeper_only(what: str) -> None:
    if is_reader():
        raise KeeperOnly(f"{what} is the keeper's work")


FOLLOW_S = 30.0


def follow(state: dict, path) -> None:
    """In a reader: drops state["index"], read from `path`, when the keeper has saved a newer one (looked at every
    FOLLOW_S), so the next use reads it again."""
    now = time.monotonic()
    if now - state.get("looked", -FOLLOW_S) < FOLLOW_S:
        return
    state["looked"] = now
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return
    if state.get("stamp") != stamp:
        state["stamp"], state["index"] = stamp, None


def memory() -> int | None:
    """This process's memory in use, in bytes (None when the system will not say)."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            *((n, ctypes.c_size_t) for n in (
                                "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                                "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage"))]

            c = Counters(cb=ctypes.sizeof(Counters))
            kernel = ctypes.WinDLL("kernel32")
            kernel.GetCurrentProcess.restype = wintypes.HANDLE
            kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
            return c.WorkingSetSize if kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(c), c.cb) else None
        with open("/proc/self/statm", encoding="ascii") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, AttributeError, ValueError):
        return None


def parent_alive(pid: int):
    """A function that waits up to `seconds` and says whether the process `pid` still runs (it started this one)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE: may wait on it, nothing more
        if not handle:
            return lambda seconds: False
        return lambda seconds: kernel.WaitForSingleObject(handle, int(seconds * 1000)) != 0  # 0: it has ended

    def look(seconds: float) -> bool:
        end = time.monotonic() + seconds
        while os.getppid() == pid:
            if time.monotonic() >= end:
                return True
            time.sleep(0.2)
        return False

    return look
