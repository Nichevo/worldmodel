"""When background work may run: after the app has gone unused for a while, and the biggest rounds in quiet hours.

The API answers the pages and does its background work (the watches' look, satellite rounds, scores, sweeps) in one
Python program, and Python runs one thread's Python code at a time. While a round worked, pages took minutes. Now:

- "idle" work waits until nobody has clicked, typed or scrolled in the app for background_idle_minutes. The web app
  says when someone does (POST /activity, at most every 30 seconds); a page left open on its own says nothing, so its
  own timers (live ships, the menu) do not keep the work waiting.
- "night" work (the field, region, zone and project rounds, worked-out timetables) waits for quiet hours
  (quiet_hours_from to quiet_hours_to, this PC's clock), and for the app to be idle then too.
- Neither waits for ever: idle work runs after IDLE_CAP even in a busy day, night work after NIGHT_CAP (a PC that is
  off every night still gets its rounds, at the next idle moment). Work already running checks pause_if_busy()
  between steps, so it steps aside when someone starts using the app.

Settings > How the web app runs switches both off (background_wait_idle, quiet_hours_on): the work then runs on its
own timetable again, as before.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime

log = logging.getLogger(__name__)

POLL_S = 15.0
IDLE_CAP = 3 * 3600  # idle work runs after this long even if the app never goes quiet
NIGHT_CAP = 24 * 3600  # night work runs (when idle) after this long without quiet hours
PAUSE_CAP = 30 * 60  # work already running steps aside for at most this long at a time

_last_used: float | None = None  # monotonic time of the last click, key or scroll the web app told us about
_lock = threading.Lock()
_waiting: dict[str, dict] = {}  # what is waiting for its turn, for the Speed page and Settings


def note_use(now: float | None = None) -> None:
    """Someone is using the app (the web app's POST /activity)."""
    global _last_used
    with _lock:
        _last_used = time.monotonic() if now is None else now


def idle_for(now: float | None = None) -> float:
    """Seconds since someone last used the app (a large number before anyone has)."""
    now = time.monotonic() if now is None else now
    with _lock:
        return float("inf") if _last_used is None else max(0.0, now - _last_used)


def _hour(clock: Callable[[], datetime] | None = None) -> int:
    return (clock or datetime.now)().hour


def in_quiet_hours(s: dict, clock: Callable[[], datetime] | None = None) -> bool:
    a, b, h = int(s.get("quiet_hours_from", 1)) % 24, int(s.get("quiet_hours_to", 6)) % 24, _hour(clock)
    if a == b:
        return True  # the same hour twice: every hour is quiet
    return a <= h < b if a < b else (h >= a or h < b)  # across midnight (22 to 6)


def is_idle(s: dict, now: float | None = None) -> bool:
    if not s.get("background_wait_idle", True):
        return True
    return idle_for(now) >= float(s.get("background_idle_minutes", 2) or 0) * 60


def may_run(s: dict, kind: str = "idle", now: float | None = None, clock: Callable[[], datetime] | None = None) -> bool:
    if kind == "night" and s.get("quiet_hours_on", True) and not in_quiet_hours(s, clock):
        return False
    return is_idle(s, now)


def wait_turn(settings: Callable[[], dict], name: str, kind: str = "idle", cap: float | None = None,
              sleep: Callable[[float], None] = time.sleep, now: Callable[[], float] = time.monotonic,
              clock: Callable[[], datetime] | None = None) -> str:
    """Blocks a background loop until its work may run. Answers "now" (it could at once), "turn" (it waited for its
    turn) or "cap" (it waited as long as it may and runs anyway)."""
    cap = cap if cap is not None else (NIGHT_CAP if kind == "night" else IDLE_CAP)
    start = now()
    waited = False
    try:
        while True:
            try:
                s = settings()
            except Exception:  # noqa: BLE001 - settings unreadable: do not hold the work up
                return "now"
            if may_run(s, kind, now(), clock):
                return "turn" if waited else "now"
            gone = now() - start
            if gone >= cap and (kind != "night" or is_idle(s, now()) or gone >= cap + IDLE_CAP):
                log.info("%s: ran without waiting for %s any longer (%.0f h)", name, "quiet hours" if kind == "night" else "a quiet moment", gone / 3600)
                return "cap"
            if not waited:
                waited = True
                with _lock:
                    _waiting[name] = {"kind": kind, "since": time.time()}
            sleep(POLL_S)
    finally:
        with _lock:
            _waiting.pop(name, None)


def pause_if_busy(settings: Callable[[], dict], name: str, cap: float = PAUSE_CAP,
                  sleep: Callable[[float], None] = time.sleep, now: Callable[[], float] = time.monotonic) -> None:
    """Between the steps of running work: while someone is using the app, waits (up to `cap`) for a quiet moment."""
    try:
        s = settings()
    except Exception:  # noqa: BLE001
        return
    if is_idle(s, now()):
        return
    wait_turn(settings, name, "idle", cap=cap, sleep=sleep, now=now)


def state(s: dict) -> dict:
    """For the Speed page and Settings: idle or not, quiet hours or not, and what is waiting."""
    with _lock:
        waiting = [{"name": k, **v} for k, v in sorted(_waiting.items())]
    idle = idle_for()
    return {"idle": is_idle(s), "idle_for_s": None if idle == float("inf") else round(idle),
            "quiet_hours": in_quiet_hours(s), "waiting": waiting}
