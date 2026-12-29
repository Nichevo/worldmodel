"""Heavy background work done in a helper program beside the API, so it never slows the pages.

Python runs one thread's Python code at a time. The background jobs that work through a lot of
figures (forecast scores, worked-out flight timetables, New Zealand's ready-made land use) held
that turn for long stretches, and every page call waited for its share. run() does such work in a
second Python process (started on first use, kept for the next job), while the API's own thread
only waits, which costs the pages nothing.

The job's state stays in the API (what is queued, what is busy, what failed): only the work itself
moves. A job given progress=callback can report how far it has got; the helper writes it to a small
file the API reads every second. The setting background_process (Settings > How the web app runs)
switches it off: the work then runs inside the API again, as before. If the helper cannot start or
stops, the job runs inside the API that time, and the helper is started afresh for the next.
"""

from __future__ import annotations

import concurrent.futures as cf
import inspect
import json
import logging
import multiprocessing
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

_pool: cf.ProcessPoolExecutor | None = None
_pool_lock = threading.Lock()
_progress_file: str | None = None  # in the helper: where the running job reports how far it has got
_failed_at = 0.0  # when the helper last could not start or stopped: work inside the API for a while
_running = 0  # jobs sent to the helper and not yet answered (release_idle stops it only when there are none)
RETRY_AFTER = 3600
ENABLED = True  # tests switch it off; the setting background_process does it in the app
WORKERS = 2


def _on() -> bool:
    if not ENABLED:
        return False
    try:
        from worldmodel_contract import local

        return bool(local.load_settings().get("background_process", True))
    except Exception:  # noqa: BLE001 - settings unreadable: the default
        return True


def _get_pool() -> cf.ProcessPoolExecutor:
    global _pool
    with _pool_lock:
        if _pool is None:
            # spawn everywhere (Windows has nothing else): a fresh Python, no copy of the API's threads
            # two workers: a long job (the watches' look, forecast scores) does not hold a short one (the folder count) up
            _pool = cf.ProcessPoolExecutor(max_workers=WORKERS, mp_context=multiprocessing.get_context("spawn"))
        return _pool


def _drop_pool(failed: bool = True) -> None:
    global _pool, _failed_at
    with _pool_lock:
        if failed:
            _failed_at = time.monotonic()
        if _pool is not None:
            _pool.shutdown(wait=False, cancel_futures=True)
            _pool = None


def release_idle() -> bool:
    """Stop the helper's workers when no job is running, giving back the memory their biggest job left them
    (about 1.6 GB on 28 Dec 2026). The next job starts them again. False when a job is running or none were up."""
    global _pool
    with _pool_lock:
        if _pool is None or _running:
            return False
        _pool.shutdown(wait=False)
        _pool = None
    return True


def shutdown() -> None:
    """Stop the helper (the API is closing)."""
    _drop_pool(failed=False)


def report(done: int, of: int, step: str = "") -> None:
    """In the helper: how far the job has got (written for the API, at most a few times a second)."""
    if not _progress_file:
        return
    try:
        tmp = _progress_file + ".tmp"
        Path(tmp).write_text(json.dumps([done, of, step]), encoding="utf-8")
        os.replace(tmp, _progress_file)
    except OSError:
        pass


def _call(fn: Callable, args: tuple, kwargs: dict, progress_file: str | None):
    """Runs in the helper."""
    global _progress_file
    _progress_file = progress_file
    if progress_file:
        last = [0.0]

        def prog(done: int, of: int, step: str = "") -> None:
            now = time.monotonic()
            if now - last[0] >= 0.5 or done >= of:
                last[0] = now
                report(done, of, step)

        kwargs = {**kwargs, "progress": prog}
    try:
        return fn(*args, **kwargs)
    finally:
        _progress_file = None


def _plain(fn: Callable) -> bool:
    """Only a function a fresh Python can find by its module and name can be sent to the helper."""
    return (inspect.isfunction(fn) and fn.__qualname__ == fn.__name__ and "<" not in fn.__qualname__
            and fn.__module__ not in ("__main__", "__mp_main__"))


def run(fn: Callable, *args, progress: Callable[..., None] | None = None, **kwargs):
    """fn(*args, **kwargs) in the helper program, waiting for its answer (exceptions come back as
    themselves); inside the API when the setting is off or the helper cannot be used."""
    if not _on() or not _plain(fn) or (_failed_at and time.monotonic() - _failed_at < RETRY_AFTER):
        return fn(*args, **({**kwargs, "progress": progress} if progress else kwargs))
    pfile = None
    if progress:
        fd, pfile = tempfile.mkstemp(prefix="worldmodel-progress-", suffix=".json")
        os.close(fd)
    global _running
    with _pool_lock:
        _running += 1
    try:
        try:
            fut = _get_pool().submit(_call, fn, args, kwargs, pfile)
        except Exception as exc:  # noqa: BLE001 - the helper could not start: work here this time
            log.warning("background helper not started (%s); working inside the API", exc)
            _drop_pool()
            return fn(*args, **({**kwargs, "progress": progress} if progress else kwargs))
        seen = None
        while True:
            try:
                return fut.result(timeout=1.0)
            except cf.TimeoutError:
                pass
            except cf.BrokenExecutor as exc:
                log.warning("background helper stopped (%s); working inside the API", exc)
                _drop_pool()
                return fn(*args, **({**kwargs, "progress": progress} if progress else kwargs))
            if progress and pfile:
                try:
                    got = Path(pfile).read_text(encoding="utf-8")
                except OSError:
                    got = None
                if got and got != seen:
                    seen = got
                    try:
                        progress(*json.loads(got))
                    except (ValueError, TypeError):
                        pass
    finally:
        with _pool_lock:
            _running -= 1
        if pfile:
            for p in (pfile, pfile + ".tmp"):
                try:
                    os.unlink(p)
                except OSError:
                    pass
