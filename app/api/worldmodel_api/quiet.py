"""When background work may run: after the app has gone unused for a while, and the biggest rounds in quiet hours.

The API answers the pages and does its background work (the watches' look, satellite rounds, scores, sweeps) in one
Python program, and Python runs one thread's Python code at a time. While a round worked, pages took minutes. Now:

- "idle" work waits until nobody has clicked, typed or scrolled in the app for background_idle_minutes. The web app
  says when someone does (POST /activity, at most every 30 seconds); a page left open on its own says nothing, so its
  own timers (live ships, the menu) do not keep the work waiting.
- "night" work (the field, region, zone and project rounds, worked-out timetables) waits for quiet hours
  (quiet_hours_from to quiet_hours_to, this PC's clock), and for the app to be idle then too.
- Neither waits for ever: idle work runs after IDLE_CAP even in a busy day, night work once its last run is NIGHT_CAP
  old (a PC that is off every night still gets its rounds, at the next idle moment). When each night job last started
  is kept on disk (live/quiet-runs.json), so a restart does not start the count again: before that, an app started
  each morning and closed each night never reached the cap, and its night rounds never ran. Once night work has run
  late like that, it keeps running at idle moments for CATCH_UP, as it would through quiet hours. Work already running checks pause_if_busy()
  between steps, so it steps aside when someone starts using the app.

Settings > How the web app runs switches both off (background_wait_idle, quiet_hours_on): the work then runs on its
own timetable again, as before.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime

log = logging.getLogger(__name__)

POLL_S = 15.0
IDLE_CAP = 3 * 3600  # idle work runs after this long even if the app never goes quiet
NIGHT_CAP = 24 * 3600  # night work runs (when idle) after this long without quiet hours
CATCH_UP = 5 * 3600  # after night work ran late (its cap), it keeps running at idle moments for this long, as in quiet hours
PAUSE_CAP = 30 * 60  # work already running steps aside for at most this long at a time

_last_used: float | None = None  # monotonic time of the last click, key or scroll the web app told us about
_lock = threading.Lock()
_waiting: dict[str, dict] = {}  # what is waiting for its turn, for the Speed page and Settings
_catch_up: dict[str, float] = {}  # name -> wall-clock time its catching up ends
_ran: dict[str, float] | None = None  # name -> wall-clock time its work last started (live/quiet-runs.json)


def _runs_file():
    from worldmodel_contract import local

    return local.home() / "live" / "quiet-runs.json"


def last_ran(name: str) -> float | None:
    """When this work last started (seconds since 1970), kept across restarts; None if never since this was added."""
    global _ran
    with _lock:
        if _ran is None:
            try:
                _ran = {k: float(v) for k, v in json.loads(_runs_file().read_text(encoding="utf-8")).items()}
            except Exception:  # noqa: BLE001 - no file yet or unreadable: nothing known
                _ran = {}
        return _ran.get(name)


def mark_ran(name: str, at: float | None = None) -> None:
    global _ran
    last_ran(name)  # loads the file once
    with _lock:
        _ran[name] = time.time() if at is None else at
        try:
            f = _runs_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(_ran, indent=1), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            log.warning("quiet: could not save %s: %s", name, exc)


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
    if kind == "night" and time.time() < _catch_up.get(name, 0):  # catching up after a missed night: idle moments will do
        kind, cap = "idle", IDLE_CAP
        name_kind = "night"
    else:
        name_kind = kind
    if kind == "night":  # the count runs from the last run, across restarts; never run (or not since this was kept): due now
        last = last_ran(name)
        behind = cap if last is None else max(0.0, time.time() - last)
        start -= min(behind, cap)
    try:
        while True:
            try:
                s = settings()
            except Exception:  # noqa: BLE001 - settings unreadable: do not hold the work up
                return _went(name, name_kind, "now")
            if may_run(s, kind, now(), clock):
                return _went(name, name_kind, "turn" if waited else "now")
            gone = now() - start
            if gone >= cap and (kind != "night" or is_idle(s, now()) or gone >= cap + IDLE_CAP):
                log.info("%s: ran without waiting for %s any longer (%.0f h)", name, "quiet hours" if kind == "night" else "a quiet moment", gone / 3600)
                if kind == "night":
                    _catch_up[name] = time.time() + CATCH_UP
                return _went(name, name_kind, "cap")
            if not waited:
                waited = True
                with _lock:
                    _waiting[name] = {"kind": kind, "since": time.time()}
            sleep(POLL_S)
    finally:
        with _lock:
            _waiting.pop(name, None)


def _went(name: str, kind: str, how: str) -> str:
    if kind == "night":
        mark_ran(name)
    return how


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


def round_words(s: dict, name: str) -> dict:
    """For a page: when a night job last started, whether it is waiting now, and the quiet hours it waits for."""
    with _lock:
        waiting = name in _waiting
    last = last_ran(name)
    return {"last": None if last is None else datetime.fromtimestamp(last).isoformat(timespec="minutes"), "waiting": waiting,
            "quiet_on": bool(s.get("quiet_hours_on", True)), "quiet_from": int(s.get("quiet_hours_from", 1)) % 24,
            "quiet_to": int(s.get("quiet_hours_to", 6)) % 24, "cap_hours": NIGHT_CAP // 3600}


def state(s: dict) -> dict:
    """For the Speed page and Settings: idle or not, quiet hours or not, and what is waiting."""
    with _lock:
        waiting = [{"name": k, **v} for k, v in sorted(_waiting.items())]
    idle = idle_for()
    return {"idle": is_idle(s), "idle_for_s": None if idle == float("inf") else round(idle),
            "quiet_hours": in_quiet_hours(s), "waiting": waiting}
