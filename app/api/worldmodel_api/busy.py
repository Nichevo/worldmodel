"""Long work done once, behind the requests that need it.

A list that takes a minute to work out on the full data (Predictions' calls, the watches' finds) used to be worked
out inside the first request, with every other request for it queued on a lock. On a busy morning the queue took
all 40 of the API's worker threads and every page stopped. Here the work runs on one background thread of its own;
a request waits for it a few seconds at most, then gets the last answer (when that will do) or a StillWorking,
which the API answers as 503 {"working": true} and the web app asks again a little later.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Hashable
from typing import Any

log = logging.getLogger(__name__)

WAIT_S = 20.0  # how long a request waits for the work before it is told to come back


class StillWorking(Exception):
    """The answer is being worked out; ask again shortly."""

    def __init__(self, what: str, so_far: float | None = None, step: str | None = None):
        took = f", {_mins(so_far)} so far" if so_far else ""
        at = f" (now: {step})" if step else ""
        super().__init__(f"Still working out {what}{took}{at}. The page asks again by itself.")
        self.what = what


def _mins(s: float) -> str:
    return f"{s:.0f} s" if s < 90 else f"{s / 60:.0f} min"


_here = threading.local()


def step(text: str) -> None:
    """Says which part of the work is running (shown to the pages that wait); a part that took long is logged."""
    k: Kept | None = getattr(_here, "kept", None)
    if k is None:
        tell = getattr(_here, "tell", None)  # in the helper program (offload.py): passed back to the API
        if tell:
            tell(text)
        return
    now = time.monotonic()
    if k.step and k.step_at and now - k.step_at > 10:
        log.warning("%s: %s took %s", k.what, k.step, _mins(now - k.step_at))
    k.step, k.step_at = text, now


class Kept:
    """One value at a time, worked out on a background thread.

    get(key, fn): the kept value when its key matches. Otherwise the work for `key` is started (once, however many ask)
    and the caller waits up to `wait` seconds for it. While it runs, `stale_ok(old_key, key)` says whether the last
    value may be answered meanwhile (only softer parts of the key moved); if not, StillWorking is raised once the
    wait is up. An error in the work is raised to the requests that waited for it, and the next request tries again.
    """

    def __init__(self, what: str, wait: float = WAIT_S,
                 stale_ok: Callable[[Hashable, Hashable], bool] | None = None,
                 on_done: Callable[[Hashable, Any], None] | None = None):
        self.what = what
        self.on_done = on_done
        self.wait = wait
        self.stale_ok = stale_ok
        self.lock = threading.Lock()
        self.key: Hashable = None
        self.value: Any = None
        self.has_value = False
        self._want: tuple[Hashable, Callable[[], Any]] | None = None  # the newest key asked for, and its work
        self._busy = False
        self._done = threading.Condition(self.lock)
        self._error: tuple[Hashable, BaseException] | None = None
        self.started: float | None = None  # when the running work began (monotonic)
        self.step: str | None = None
        self.step_at: float | None = None

    def working(self) -> bool:
        with self.lock:
            return self._busy

    def seed(self, key: Hashable, value: Any) -> None:
        """A value kept from before (read back from disk after a restart), answered while a newer one is made."""
        with self.lock:
            if not self.has_value:
                self.key, self.value, self.has_value = key, value, True

    def clear(self) -> None:
        with self.lock:
            self.key, self.value, self.has_value, self._error = None, None, False, None

    def get(self, key: Hashable, fn: Callable[[], Any], wait: float | None = None) -> Any:
        wait = self.wait if wait is None else wait
        with self.lock:
            if self.has_value and self.key == key:
                return self.value
            self._want = (key, fn)
            if not self._busy:
                self._error = None
                self._busy = True
                threading.Thread(target=self._run, daemon=True, name=f"kept-{self.what[:20]}").start()
            if self.has_value and self.stale_ok and self.stale_ok(self.key, key):
                return self.value
            ok = self._done.wait_for(lambda: (self.has_value and self.key == key) or (self._error is not None and self._error[0] == key),
                                     timeout=wait)
            if ok and self.has_value and self.key == key:
                return self.value
            if ok and self._error is not None:
                err = self._error[1]
                self._error = None  # the next request tries again
                raise err
            raise StillWorking(self.what, time.monotonic() - self.started if self.started else None, self.step)

    def _run(self) -> None:
        while True:
            with self.lock:
                want = self._want
                if want is None or (self.has_value and self.key == want[0]):
                    self._busy = False
                    self._done.notify_all()
                    return
                self._want = None
            key, fn = want
            self.started, self.step, self.step_at = time.monotonic(), None, None
            _here.kept = self
            try:
                v = _timed(self.what, fn)
            except Exception as exc:  # noqa: BLE001 - handed to whoever waits; the kept value stays
                log.exception("%s: working it out failed", self.what)
                with self.lock:
                    self._error = (key, exc)
                    self._done.notify_all()
                continue
            finally:
                step("done")
                _here.kept = None
            took = time.monotonic() - (self.started or time.monotonic())
            if took > 30:
                log.warning("%s worked out in %s", self.what, _mins(took))
            with self.lock:
                self.key, self.value, self.has_value = key, v, True
                self._done.notify_all()
            if self.on_done:
                try:
                    self.on_done(key, v)
                except Exception as exc:  # noqa: BLE001 - keeping a copy never breaks the answer
                    log.warning("%s: not kept on disk: %s", self.what, exc)


def telling(fn: Callable[[str], None] | None) -> None:
    """In work sent to the helper program: where step() reports (the progress offload.run hands back)."""
    _here.tell = fn


def _timed(what: str, fn: Callable[[], Any]) -> Any:
    """The work, timed with its warehouse queries into the Speed page's book as "background: <what>" (the requests
    that asked for it only wait, so their own times no longer say where the time goes)."""
    from worldmodel_api import speed

    if not speed.recording():
        return fn()
    call = speed.Call(count=bool(speed.settings().get("speed_queries", True)))
    token = speed._now.set(call)
    t0 = time.perf_counter()
    crowded = speed.crowded_now()
    error = False
    try:
        return fn()
    except Exception:
        error = True
        raise
    finally:
        speed._now.reset(token)
        ms = (time.perf_counter() - t0) * 1000
        n, sql, _ = call.most_repeated()
        try:
            speed.BOOK.add("api", f"background: {what}", ms, queries=call.queries, q_ms=call.q_ms, rep=n,
                           rep_sql=sql if n > 1 else "", size=0, slow=ms > speed.slow_s("api") * 1000, error=error,
                           extra=speed.crowd_extra(crowded, ms))
        except Exception as exc:  # noqa: BLE001 - timing never breaks the work
            log.debug("busy: %s", exc)
