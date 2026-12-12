"""Warm the slowest pages after each new build, so the first visit is quick.

Many answers are worked out once per build and kept (see core._lh, the Briefing's finds, port
watch). A thread watches for a new live build and asks for those answers itself, in the app's own
process, one at a time, a minute after the build appears. Settings > Looking after the data:
"Warm slow pages after a build" (warm_after_build) switches it off.
"""

from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger(__name__)

# The calls behind the slowest pages, in the order people usually open them.
PATHS = [
    "/api/v1/briefing",
    "/api/v1/discover",
    "/api/v1/scorecard",
    "/api/v1/calls/coming",
    "/api/v1/transport/watch",
    "/api/v1/stress",
    "/api/v1/connections",
    "/api/v1/sectors",
    "/api/v1/economy/grid",
]
DELAY = 60  # seconds after a new build appears (lets the app settle first)
STATE: dict[str, object] = {"build": None, "at": None, "took": {}}


def warm_once(app, paths=PATHS) -> dict[str, float]:
    """Ask for each path in-process; returns seconds per path (failures are skipped and logged)."""
    from fastapi.testclient import TestClient

    took: dict[str, float] = {}
    client = TestClient(app, raise_server_exceptions=False)  # no lifespan: the collectors are not started again
    for p in paths:
        t = time.monotonic()
        try:
            r = client.get(p, headers={"x-speed-sweep": "1"})  # not counted as your own use on the Speed page
            if r.status_code < 400:
                took[p] = round(time.monotonic() - t, 2)
        except Exception as exc:  # noqa: BLE001 - warming is a nicety
            log.debug("warm %s: %s", p, exc)
    return took


def start(app, build_id, settings) -> threading.Thread:
    def loop() -> None:
        seen = None
        while True:
            try:
                bid = build_id()
                if bid != seen and settings().get("warm_after_build", True):
                    time.sleep(DELAY)
                    if build_id() == bid:  # not replaced again meanwhile
                        took = warm_once(app)
                        STATE.update(build=bid, at=time.time(), took=took)
                        log.info("warmed %d slow pages for build %s in %.0f s", len(took), bid, sum(took.values()))
                        from worldmodel_api import selfcheck

                        if selfcheck.due(settings()):  # once a week, while the build is fresh
                            d = selfcheck.run(app)
                            log.info("weekly self check: %s", d["counts"])
                            from worldmodel_api import speed

                            if speed.recording():  # and every call timed, kept on the Speed page's Sweeps tab
                                speed.run_sweep(app, how="weekly")
                    seen = bid
            except Exception as exc:  # noqa: BLE001 - try again on the next look
                log.debug("warm-up: %s", exc)
            time.sleep(30)

    t = threading.Thread(target=loop, daemon=True, name="warm-after-build")
    t.start()
    return t
