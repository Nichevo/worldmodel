"""Warm the slowest pages after each new build, so the first visit is quick.

Many answers are worked out once per build and kept (see core._lh, the Briefing's finds, port
watch). A thread watches for a new live build and asks for those answers itself, in the app's own
process, one at a time, a minute after the build appears. Settings > Looking after the data:
"Warm slow pages after a build" (warm_after_build) switches it off. Each page is asked in a quiet moment, when
no call from the web app has been worked on for a few seconds (Visitors), so the warm-up never slows your pages.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date

log = logging.getLogger(__name__)

# The calls behind the slowest pages, in the order people usually open them.
PATHS = [
    "/api/v1/indicators/years", "/api/v1/indicators",  # every indicator drop-down asks for these first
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
    "/api/v1/alike/move", "/api/v1/track-record", "/api/v1/religion/scan", "/api/v1/religion", "/api/v1/religion/links/grid",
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
    "/api/v1/routes/table", "/api/v1/watch/regions", "/api/v1/source-health", "/api/v1/watch/events",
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
QUIET = 3.0  # seconds with no call of yours being worked on before the warm-up asks its next page
LONGEST_WAIT = 180.0  # it waits for a quiet moment at most this long per page, then goes on anyway

# Calls from the web app being worked on now. The warm-up after a start used to ask its pages while the map and
# the first page were loading too, and on 15 Dec 2026 quick calls (an earthquake count, a country's economy links)
# waited over 2 minutes for a share of the CPU, so the web app's proxy gave up on them ("socket hang up").
_busy = 0
_last = 0.0
_busy_lock = threading.Lock()


class Visitors:
    """ASGI middleware: counts the API calls being worked on for people (not the warm-up's own, which come
    from the in-process TestClient, nor the Speed sweep's). A call counts until its answer starts, so a
    stream that stays open does not."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/") \
                or (scope.get("client") or ("",))[0] == "testclient" \
                or dict(scope.get("headers") or []).get(b"x-speed-sweep") == b"1":
            await self.inner(scope, receive, send)
            return
        global _busy
        with _busy_lock:
            _busy += 1
        done = False

        def finish() -> None:
            nonlocal done
            global _busy, _last
            if not done:
                done = True
                with _busy_lock:
                    _busy -= 1
                    _last = time.monotonic()

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                finish()
            await send(msg)

        try:
            await self.inner(scope, receive, wrapped)
        finally:
            finish()


def busy() -> int:
    """How many of your calls are being worked on now."""
    return _busy


def wait_quiet(quiet: float = QUIET, longest: float = LONGEST_WAIT) -> float:
    """Waits until no call of yours has been worked on for `quiet` seconds (at most `longest`); seconds waited."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < longest:
        with _busy_lock:
            if _busy == 0 and time.monotonic() - _last >= quiet:
                break
        time.sleep(0.5)
    return time.monotonic() - t0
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

    from worldmodel_api import front, prebuilt

    if paths is None:
        paths = PATHS + (prebuild_paths() if prebuilt.on() else []) + map_paths()
    took: dict[str, float] = {}
    client = TestClient(app, raise_server_exceptions=False)  # no lifespan: the collectors are not started again
    for p in paths:
        t = time.monotonic()
        try:
            prebuilt.wait_idle(600)  # one thing at a time: a page a visit started first
            wait_quiet()  # and not while you are waiting for a page: yours come first
            # not counted as your own use on the Speed page
            r = client.get(p, headers={"x-speed-sweep": "1", "x-prebuild": "1"})
            if r.status_code < 400:
                took[p] = round(time.monotonic() - t, 2)
                front.warm_readers(p)
        except Exception as exc:  # noqa: BLE001 - warming is a nicety
            log.debug("warm %s: %s", p, exc)
    return took


def start(app, build_id, settings) -> threading.Thread:
    def loop() -> None:
        seen = made = None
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
                if (bid, date.today()) != made and settings().get("marketmonitor_file", True):
                    from worldmodel_api import core, marketmonitor

                    made = (bid, date.today())  # once a build and day, even if it fails
                    n = marketmonitor.write_bundle(core.rows, bid)  # var/out/marketmonitor.json, for other apps
                    log.info("market symbols file: %d symbols for build %s", n, bid)
            except Exception as exc:  # noqa: BLE001 - try again on the next look
                log.debug("warm-up: %s", exc)
            time.sleep(30)

    t = threading.Thread(target=loop, daemon=True, name="warm-after-build")
    t.start()
    return t
