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
from datetime import date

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
# Pages kept per build (prebuilt.py): made after each build (and each new day, for the few that count days), so a
# visit, or a restart, reads them back instead of working them out.
PREBUILD = [
    "/api/v1/stress/past", "/api/v1/outlook/trouble/past", "/api/v1/pressures/meta", "/api/v1/pressures/map",
    "/api/v1/pressures/check",
    "/api/v1/sectors/overview", "/api/v1/sectors/prices", "/api/v1/sectors/mines", "/api/v1/sectors/mine-lead-times",
    "/api/v1/sectors/leaders", "/api/v1/sectors/by-country",
    "/api/v1/cities/largest", "/api/v1/cities/scores", "/api/v1/land/cities", "/api/v1/crops/levels", "/api/v1/crops/top",
    "/api/v1/food/podium", "/api/v1/food/leaders",
    "/api/v1/climate", "/api/v1/climate/enso", "/api/v1/climate/headlines", "/api/v1/climate/sea-ice",
    "/api/v1/climate/storms", "/api/v1/climate/policy",
    "/api/v1/economy/currencies", "/api/v1/economy/markets", "/api/v1/crises", "/api/v1/tourism",
    "/api/v1/energy/electricity-mix", "/api/v1/disease/now", "/api/v1/disease/forecast-map", "/api/v1/datasets",
    "/api/v1/alike/move", "/api/v1/track-record",
    "/api/v1/long", "/api/v1/long/sizes", "/api/v1/long/weapons", "/api/v1/long/ruled", "/api/v1/long/regions",
    "/api/v1/long/thenandnow", "/api/v1/long/factors", "/api/v1/long/cycle", "/api/v1/long/arcs", "/api/v1/long/stages",
    "/api/v1/layer-details",
]
# Map layers whose first tick after a start was slow (speed test of 14 Dec 2026): outside websites read (heatwaves 7 s,
# coral 31 s; livekeep then keeps a copy), routes flown's 7-day adding-up (18 s), the land names list, and each big
# dot layer read once (hospitals 40 MB). Asked after the pages above; {start}/{end} is the map's default week.
MAP_PATHS = [
    "/api/v1/layers/heat_now", "/api/v1/layers/air_now", "/api/v1/layers/fires_now", "/api/v1/layers/fires_week",
    "/api/v1/layers/storms_active", "/api/v1/layers/coral_alerts", "/api/v1/watch/events/layer",
    "/api/v1/routes/airports?days=7", "/api/v1/routes/map?days=7&min_per_day=0.5&scope=all",
    "/api/v1/map-events?start={start}&end={end}", "/api/v1/geo/ne_land_names?zoom=1.6",
]


def map_paths() -> list[str]:
    """MAP_PATHS for today, plus a world view of each big dot layer (which reads it into memory once)."""
    from datetime import timedelta

    today = date.today()
    out = [p.format(start=(today - timedelta(days=7)).isoformat(), end=today.isoformat()) for p in MAP_PATHS]
    try:
        from worldmodel_api import layerwin
        from worldmodel_api.core import rows

        out += [f"/api/v1/layers/{b}/window?zoom=1.6" for b in layerwin.big(rows)]
    except Exception as exc:  # noqa: BLE001 - read on the first tick instead
        log.debug("big layers: %s", exc)
    return out


DELAY = 60  # seconds after a new build appears (lets the app settle first)
STATE: dict[str, object] = {"build": None, "at": None, "took": {}}


def prebuild_paths() -> list[str]:
    """PREBUILD plus each counted map layer's Details (not the live ones)."""
    out = list(PREBUILD)
    try:
        from worldmodel_contract import layer_details as spec

        out += [f"/api/v1/layer-details/{d.id}" for d in spec.LAYERS if d.kind not in ("live", "events")]
    except Exception as exc:  # noqa: BLE001
        log.debug("layer details list: %s", exc)
    return out


def warm_once(app, paths=None) -> dict[str, float]:
    """Ask for each path in-process; returns seconds per path (failures are skipped and logged). Kept pages are
    asked with x-prebuild: 1, so each waits for this build's copy instead of answering with the last one."""
    from fastapi.testclient import TestClient

    from worldmodel_api import prebuilt

    if paths is None:
        paths = PATHS + (prebuild_paths() if prebuilt.on() else []) + map_paths()
    took: dict[str, float] = {}
    client = TestClient(app, raise_server_exceptions=False)  # no lifespan: the collectors are not started again
    for p in paths:
        t = time.monotonic()
        try:
            prebuilt.wait_idle(600)  # one thing at a time: a page a visit started first
            # not counted as your own use on the Speed page
            r = client.get(p, headers={"x-speed-sweep": "1", "x-prebuild": "1"})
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
                # a new build, or a new day (a few kept pages count days, and each month starts new copies)
                if (bid, date.today()) != seen and settings().get("warm_after_build", True):
                    time.sleep(DELAY)
                    if build_id() == bid:  # not replaced again meanwhile
                        from worldmodel_api import prebuilt

                        prebuilt.prune(bid)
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
                    seen = (bid, date.today())
            except Exception as exc:  # noqa: BLE001 - try again on the next look
                log.debug("warm-up: %s", exc)
            time.sleep(30)

    t = threading.Thread(target=loop, daemon=True, name="warm-after-build")
    t.start()
    return t
