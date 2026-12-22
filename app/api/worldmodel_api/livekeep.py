"""Map layers read from outside websites, answered at once from the last copy.

Coral reef alerts, heatwaves, air quality, wildfires, storms now and disasters are read from NOAA, Open-Meteo, NASA
and GDACS when the layer is ticked. Before, the tick waited for them: 7 s for heatwaves, 31 s for coral alerts
(every time, as NOAA was failing and a failure was not remembered). Now:

- the last good answer is kept in memory and on disk (user folder, live_kept/), so it survives a restart;
- an answer older than its keep time is still sent at once, and a new one is fetched behind (one at a time);
- a failure is remembered for FAIL_S, so ticking again does not wait for the same dead site;
- only the very first answer ever waits, and at most WAIT_S (then the map is told to ask again shortly).

warm() fetches them all in the background a few minutes after the API starts (see warmup.py).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable

from worldmodel_contract import local

log = logging.getLogger(__name__)

FAIL_S = 600.0   # a failed fetch is not tried again for this long (the last copy, or the failure, is answered)
WAIT_S = 45.0    # the first ever answer waits at most this long
FOLDER = "live_kept"

Make = Callable[[], dict]


def _failed(data: dict) -> bool:
    """An answer with nothing in it and a note saying why (the site did not answer) is a failure."""
    return bool(data.get("note") or data.get("error")) and not data.get("features")


class Keeper:
    def __init__(self, folder: str = FOLDER, disk: bool = True):
        self.folder = folder
        self.disk = disk
        self.lock = threading.Lock()
        self.mem: dict[str, dict] = {}            # key -> {"at": epoch, "data": answer}
        self.failed: dict[str, tuple[float, dict]] = {}
        self.running: dict[str, threading.Event] = {}

    # ------------------------------------------------------------------ disk
    def _path(self, key: str):
        from worldmodel_contract import local

        return local.user_dir() / self.folder / (re.sub(r"[^A-Za-z0-9_.-]+", "_", key) + ".json")

    def _load(self, key: str) -> dict | None:
        if not self.disk:
            return None
        try:
            got = json.loads(self._path(key).read_text(encoding="utf-8"))
            if isinstance(got, dict) and isinstance(got.get("data"), dict):
                return {"at": float(got.get("at") or 0), "data": got["data"]}
        except (OSError, ValueError, TypeError):
            return None
        return None

    def _save(self, key: str, hit: dict) -> None:
        if not self.disk:
            return
        try:
            p = self._path(key)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = local.spare(p)
            tmp.write_text(json.dumps(hit, separators=(",", ":")), encoding="utf-8")
            local.swap(tmp, p)
        except OSError as exc:  # keeping a copy never breaks the answer
            log.warning("live layer %s not kept on disk: %s", key, exc)

    # ------------------------------------------------------------------ answers
    def get(self, key: str, make: Make, keep_s: float, wait: float = WAIT_S) -> dict:
        now = time.time()
        with self.lock:
            hit = self.mem.get(key)
            if hit is None:
                hit = self._load(key)
                if hit is not None:
                    self.mem[key] = hit
            fail = self.failed.get(key)
            fresh_fail = fail is not None and now - fail[0] < FAIL_S
            if hit is not None and 0 <= now - hit["at"] < keep_s:
                return hit["data"]
            if hit is not None:
                if not fresh_fail:
                    self._start(key, make)
                return hit["data"]  # the last copy now; the new one is on its way
            if fresh_fail:
                return fail[1]
            ev = self._start(key, make)
        ev.wait(wait)
        with self.lock:
            hit = self.mem.get(key)
            if hit is not None:
                return hit["data"]
            fail = self.failed.get(key)
            if fail is not None:
                return fail[1]
        return {"type": "FeatureCollection", "features": [], "updating": True, "retry_in": 15,
                "note": "Still being read from its website; the map asks again in a moment."}

    def _start(self, key: str, make: Make) -> threading.Event:
        """Fetches a new copy on a thread of its own, once however many ask (call with the lock held)."""
        ev = self.running.get(key)
        if ev is not None:
            return ev
        ev = threading.Event()
        self.running[key] = ev
        threading.Thread(target=self._run, args=(key, make, ev), daemon=True, name=f"live-{key[:20]}").start()
        return ev

    def _run(self, key: str, make: Make, ev: threading.Event) -> None:
        try:
            data = make()
            with self.lock:
                if _failed(data):
                    self.failed[key] = (time.time(), data)
                else:
                    hit = {"at": time.time(), "data": data}
                    self.mem[key] = hit
                    self.failed.pop(key, None)
                    self._save(key, hit)
        except Exception as exc:  # noqa: BLE001 - said on the map, tried again after FAIL_S
            log.warning("live layer %s: %s", key, exc)
            with self.lock:
                self.failed[key] = (time.time(), {"type": "FeatureCollection", "features": [],
                                                  "note": f"Could not be read ({type(exc).__name__}); tried again in a few minutes."})
        finally:
            with self.lock:
                self.running.pop(key, None)
            ev.set()

    def busy(self) -> list[str]:
        with self.lock:
            return sorted(self.running)


KEEPER = Keeper()
