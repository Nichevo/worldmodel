"""Letting another program (such as Forge) take the graphics card from the app's local AI.

The same deal as Newsdesk and the other local apps: a program writes a pause file and the app
keeps its hands off Ollama until the file is deleted or its `until` time passes; the app writes
a state file saying whether it is using a model right now. The files live in
%LOCALAPPDATA%\\Worldmodel (or WORLDMODEL_GPU_DIR, or <user folder>/state when there is no
LOCALAPPDATA). Spec: docs/gpu-pause.md.

Every model call goes through `GUARD.using(model, url)` (ai.chat and ai.ask do it). While paused,
a new call raises `Paused` at once; a call already running stops at its next streamed piece when
the pause says now=true (the connection closes, so Ollama stops). Satellite scans wait and carry on
after the pause; a question asked by hand says why it could not be answered. Only the AI stops:
pages, maps, refresh and satellite pictures carry on.

Settings > Local AI > "Let other programs pause the local AI" (ai_gpu_pause) off ignores the file.
"""

from __future__ import annotations

import itertools
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from worldmodel_api import __version__

log = logging.getLogger("worldmodel.gpu")
PAUSE = "gpu-pause.json"
STATE = "gpu-state.json"
CHECK_EVERY = 1.0      # seconds between looks at the pause file inside a running call
_ids = itertools.count(1)


def folder() -> Path:
    d = os.environ.get("WORLDMODEL_GPU_DIR")
    if d:
        p = Path(d).expanduser()
    elif os.environ.get("LOCALAPPDATA"):
        p = Path(os.environ["LOCALAPPDATA"]) / "Worldmodel"
    else:
        from worldmodel_contract import local

        p = local.user_dir() / "state"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return p


def _iso(t: float | None) -> str | None:
    if t is None:
        return None
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _when(v) -> float | None:
    """ISO time, or epoch seconds / milliseconds."""
    if v is None or v == "" or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) / 1000 if v > 1e11 else float(v)
    try:
        d = datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def honoured() -> bool:
    """Settings: ai_gpu_pause (on unless switched off)."""
    try:
        from worldmodel_contract import local

        return local.load_settings().get("ai_gpu_pause", True) is not False
    except Exception:  # noqa: BLE001 - a settings problem never turns the pause off
        return True


def pause_info(at: float | None = None) -> dict:
    """What the pause file says now: paused, by, reason, since, until, now, unload, expired, ignored."""
    p = folder() / PAUSE
    try:
        st = p.stat()
    except OSError:
        return {"paused": False, "expired": False}
    data: dict = {}
    try:
        raw = p.read_text(encoding="utf-8-sig").strip()
        data = json.loads(raw) if raw else {}
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}                           # an unreadable file still counts as a pause, with the defaults
    until = _when(data.get("until"))
    expired = until is not None and (at or time.time()) >= until
    ignored = not expired and not honoured()
    return {"paused": not expired and not ignored, "expired": expired, "ignored": ignored,
            "by": str(data.get("by") or "another program")[:40],
            "reason": (str(data["reason"])[:200] if data.get("reason") else None),
            "since": st.st_mtime, "until": until, "mtime": st.st_mtime,
            "now": data.get("now", True) is not False, "unload": data.get("unload", True) is not False}


def paused() -> bool:
    return pause_info()["paused"]


def words(p: dict | None = None) -> str:
    """The pause in a sentence, for the page: who, why and until when (in this PC's time)."""
    p = p or pause_info()
    s = f"The local AI is paused: {p.get('by') or 'another program'} is using the graphics card"
    if p.get("reason"):
        s += f" ({p['reason']})"
    if p.get("until"):
        s += f" until {datetime.fromtimestamp(p['until']).strftime('%H:%M')}"
    return s + "."


class Paused(Exception):
    """Another program has the GPU. Not a RuntimeError, so the app's "a call failed, try the next" catches
    let it through: a pause stops the whole job, not one try."""

    def __init__(self, message: str | None = None):
        super().__init__(message or words())


class _Use:
    def __init__(self, guard: "Guard", model: str, url: str | None):
        self.guard, self.model, self.url = guard, model, url
        self.id = next(_ids)
        self.cut = False
        self._looked = 0.0

    def __enter__(self):
        p = pause_info()
        if p["paused"]:
            raise Paused(words(p))
        self.guard._begin(self)
        return self

    def __exit__(self, et, ev, tb):
        self.guard._end(self)
        if self.cut and et is not None and et is not Paused:
            raise Paused() from ev
        return False

    def stop(self) -> bool:
        """For streamed calls, between pieces: True when a pause asks running calls to stop."""
        if self.cut:
            return True
        t = time.monotonic()
        if t - self._looked >= CHECK_EVERY:
            self._looked = t
            p = pause_info()
            if p["paused"] and p["now"]:
                self.cut = True
        return self.cut

    def check(self) -> None:
        if self.stop():
            raise Paused()


class Guard:
    """Tracks the app's own model calls, writes the state file and lets go of the GPU when asked.

    One per process (`GUARD`); only the keeper (the whole server) watches the file and writes the state."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running: dict[int, _Use] = {}
        self.since: dict[int, float] = {}
        self.used: dict[str, str] = {}      # model -> Ollama address, for unloading
        self._last: tuple | None = None
        self._last_write = 0.0
        self._seen_mtime: float | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def using(self, model: str, url: str | None = None) -> _Use:
        return _Use(self, model, url)

    def _begin(self, use: _Use) -> None:
        with self.lock:
            self.running[use.id] = use
            self.since[use.id] = time.time()
            if use.url:
                self.used[use.model] = use.url
        self.write_state()

    def _end(self, use: _Use) -> None:
        with self.lock:
            self.running.pop(use.id, None)
            self.since.pop(use.id, None)
        self.write_state()

    def busy(self) -> int:
        with self.lock:
            return len(self.running)

    # --- state file --------------------------------------------------------------------
    def state(self) -> dict:
        p = pause_info()
        with self.lock:
            uses = sorted(self.running.values(), key=lambda u: self.since[u.id])
            since = self.since[uses[0].id] if uses else None
            model = uses[-1].model if uses else None
            models = sorted({u.model for u in uses})
        busy = bool(uses)
        return {"v": 1, "helper": __version__, "app": "worldmodel", "pid": os.getpid(), "busy": busy,
                "busySince": _iso(since), "provider": "ollama" if busy else None, "model": model,
                "models": models, "calls": len(uses),
                "paused": p["paused"], "pausedBy": p.get("by") if p["paused"] else None,
                "pausedSince": _iso(p.get("since")) if p["paused"] else None,
                "pausedUntil": _iso(p.get("until")) if p["paused"] else None,
                "pauseFileExpired": p["expired"], "pauseIgnored": bool(p.get("ignored")), "memorySlim": _slim_on(),
                "ts": _iso(time.time())}

    def write_state(self, force: bool = False) -> dict:
        s = self.state()
        if self._thread is None and not force:
            return s                        # not watching (a reader process, or a test): no state file
        key = (s["busy"], tuple(s["models"]), s["paused"], s["pausedBy"], s["pausedUntil"], s["pauseFileExpired"],
               s["pauseIgnored"], s["memorySlim"])
        if force or key != self._last or time.time() - self._last_write >= 60:
            f = folder() / STATE
            tmp = f.with_suffix(f".{os.getpid()}.tmp")
            try:
                tmp.write_text(json.dumps(s, indent=1), encoding="utf-8")
                os.replace(tmp, f)
                self._last, self._last_write = key, time.time()
            except OSError as exc:
                log.warning("Could not write %s: %s", f, exc)
        return s

    # --- watching the pause file ---------------------------------------------------------
    def tick(self) -> None:
        """Look at the pause file once: on a new or changed pause, stop running calls and unload."""
        from worldmodel_api import slim

        p = pause_info()
        if p["paused"] and p["mtime"] != self._seen_mtime:
            self._seen_mtime = p["mtime"]
            log.info("Local AI paused by %s%s", p["by"], f" ({p['reason']})" if p.get("reason") else "")
            if p["now"]:
                with self.lock:
                    for u in self.running.values():
                        u.cut = True
            if p["unload"]:
                self.unload()
        elif not p["paused"]:
            self._seen_mtime = None
        try:  # the rest of the app's memory (slim.py): less while paused, back after
            if p["paused"] and slim.wanted():
                if not slim.state["slim"]:
                    slim.shrink()
                else:
                    slim.helper_again()
            else:
                slim.restore()
        except Exception:  # noqa: BLE001 - the pause itself holds whatever happens here
            log.exception("Using less memory while paused failed")
        self.write_state()

    def unload(self) -> None:
        """Ask Ollama to drop the models this app used (keep_alive 0). Models others loaded are left alone."""
        from worldmodel_api import ai

        with self.lock:
            used = dict(self.used)
        for model, url in used.items():
            try:
                with ai._client(15) as c:
                    c.post(f"{url}/api/generate", json={"model": model, "keep_alive": 0})
            except Exception as exc:  # noqa: BLE001 - logged; the pause holds anyway
                log.info("Could not unload %s: %s", model, exc)

    def start(self, every: float = 2.0) -> None:
        if self._thread:
            return
        self._stop.clear()

        def loop():
            while not self._stop.wait(every):
                try:
                    self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("GPU pause check failed")

        self._thread = threading.Thread(target=loop, name="gpu-pause", daemon=True)
        self.write_state(force=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread = None


def wait(still_wanted=lambda: True, every: float = 2.0) -> bool:
    """For background jobs: wait while paused. False if still_wanted() turned false meanwhile."""
    while paused():
        if not still_wanted():
            return False
        time.sleep(every)
    return True


def status() -> dict:
    """For the pages and GET /api/v1/gpu: the pause as read here, the state, and where the files are."""
    p = pause_info()
    return {"paused": p["paused"], "by": p.get("by") if p["paused"] else None,
            "reason": p.get("reason") if p["paused"] else None,
            "until": _iso(p.get("until")) if p["paused"] else None,
            "words": words(p) if p["paused"] else None,
            "expired": p["expired"], "ignored": bool(p.get("ignored")),
            "folder": str(folder()), "pause_file": str(folder() / PAUSE), "state_file": str(folder() / STATE),
            "state": GUARD.state(), "memory": _slim_status()}


def _slim_on() -> bool:
    from worldmodel_api import slim

    return bool(slim.state["slim"])


def _slim_status() -> dict:
    from worldmodel_api import slim

    return slim.status()


GUARD = Guard()
