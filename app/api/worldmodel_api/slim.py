"""Using less memory while another program (such as Forge) has the local AI paused (gpu.py).

Measured on 28 Dec 2026: about 7.8 GB in all while idle, of which the keeper 4.7 GB, the helper's two idle
workers 1.6 GB and three readers 1.4 GB. While a pause holds (and Settings > Local AI > "Use less memory while
paused", ai_gpu_pause_slim, is on), the keeper:

- stops the helper's workers when no job is running (offload.release_idle; they start again for the next job);
- drops the answers and map layers it kept read from disk (prebuilt, layerwin; read again when asked);
- holds DuckDB to PAUSED_DB (it drops the parts of the database it kept read);
- hands freed memory back to Windows (gc, then the C heap and the working set are trimmed).

The front door parks all but `api_readers_paused` readers (front.py). Nothing else stops: the ship, plane and
camera collectors, refreshes and every page keep working, some pages slower at first. When the pause ends
DuckDB gets its usual room back and the readers start again; the rest fills up again as pages are asked for.
A database rebuild (refresh) is a program of its own and is not held back by this.
"""

from __future__ import annotations

import gc
import logging
import sys
import threading
import time

log = logging.getLogger("worldmodel.slim")
PAUSED_DB = "1GB"
_lock = threading.Lock()
state: dict = {"slim": False, "since": None, "last": None}


def wanted() -> bool:
    try:
        from worldmodel_contract import local

        return local.load_settings().get("ai_gpu_pause_slim", True) is not False
    except Exception:  # noqa: BLE001
        return True


def _memory() -> int | None:
    try:
        from worldmodel_api import procs

        return procs.memory()
    except Exception:  # noqa: BLE001
        return None


def _db(limit: str | None) -> None:
    from worldmodel_api import core, warehouse

    warehouse.MEMORY_LIMIT = limit
    try:
        warehouse._set_memory(core.warehouse.current())  # now, not when the build is next looked up
    except Exception:  # noqa: BLE001 - no build yet: applied when one opens
        pass


def _give_back() -> None:
    gc.collect()
    if sys.platform != "win32":
        try:
            import ctypes

            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:  # noqa: BLE001
            pass
        return
    try:
        import ctypes

        ctypes.cdll.ucrtbase._heapmin()
        k32 = ctypes.windll.kernel32
        k32.SetProcessWorkingSetSize(k32.GetCurrentProcess(), ctypes.c_size_t(-1), ctypes.c_size_t(-1))
    except Exception:  # noqa: BLE001 - best effort
        pass


def shrink() -> dict:
    """Let go of what can be had again. Called on each new pause; again while it holds, for the helper."""
    from worldmodel_api import layerwin, offload, prebuilt

    with _lock:
        before = _memory()
        helper = offload.release_idle()
        layers = layerwin.forget()
        prebuilt.forget()
        _db(PAUSED_DB)
        _give_back()
        after = _memory()
        first = not state["slim"]
        state.update(slim=True, since=state["since"] or time.time(),
                     last={"before": before, "after": after, "helper_stopped": helper, "layers_dropped": layers})
    if first:
        mb = (lambda b: f"{b / 1e6:,.0f} MB" if b else "?")
        log.info("GPU paused: using less memory (main process %s -> %s%s)", mb(before), mb(after),
                 ", helper stopped" if helper else "")
    return state["last"]


def helper_again() -> None:
    """While slim: a job may have started the helper meanwhile; stop it again once it is idle."""
    from worldmodel_api import offload

    if state["slim"] and offload.release_idle():
        _give_back()


def restore() -> None:
    with _lock:
        if not state["slim"]:
            return
        _db(None)
        state.update(slim=False, since=None)
    log.info("GPU pause over: memory back to normal")


def status() -> dict:
    return {"slim": state["slim"], "since": state["since"], "last": state["last"], "on": wanted()}
