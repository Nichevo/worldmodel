"""Worldmodel API, on localhost. Serves the web app and any other local tool.

All endpoints are under /api/v1 and read the warehouse only. The only things
written are the user's own files (layouts, settings, indicator switches, history)
in a user folder beside the data (see layouts.py and userdata.py), Wikipedia pages
fetched on demand within the daily limits in Settings (media/wikipedia, see
wiki.py), and, when asked on the Data status page, old raw downloads deleted to
free space.
Interactive docs are at /api/docs when the server runs (also through the web app, port 3030).
The public API for scripts, the Python client and MCP is in public.py, under /api/public/v1.

This file sets up the app; the calls themselves are in routes/, one module per area of the
app (routes/__init__.py lists them), and what they share is in core.py.
"""

from __future__ import annotations

import importlib
import os
import sys
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from worldmodel_contract import local
from worldmodel_api import __version__, busy, core, prebuilt, procs, speed, spotting, tiles, warmup, wiki
from worldmodel_api import public as public_api
from worldmodel_api.core import api, rows, split  # noqa: F401 - also used as main.rows by tools and tests
from worldmodel_api.routes import AREAS
from worldmodel_api.warehouse import WarehouseError

# Background work (forecast scores, land use pieces) runs long pure-Python loops while calls that read
# files wait for the GIL after every file they open or list: at Python's usual 5 ms hand-over that made
# the Storage call (one listing per folder) take 15 s or more. 0.5 ms keeps file-reading calls quick.
sys.setswitchinterval(0.0005)

# Each area module adds its calls to core.api as it is imported; the order is the order
# FastAPI tries them in, so it follows the order they had when they were all in this file.
for _area in AREAS:
    importlib.import_module(f"worldmodel_api.routes.{_area}")

# Calls public.py reuses (it reaches them as main.<name>).
from worldmodel_api.routes.basics import search, wiki_targets  # noqa: E402,F401
from worldmodel_api.routes.data import _series, _stat_forecast  # noqa: E402,F401
from worldmodel_api.routes.disease import events  # noqa: E402,F401
from worldmodel_api.routes.forecasts import crowd_list, predictions_add, predictions_list  # noqa: E402,F401
from worldmodel_api.routes.world import alike, synthetic_view  # noqa: E402,F401


def _tiles_starter() -> None:
    try:
        s = local.load_settings()
        if s["map_tiles_starter"] and not tiles.status()["starter_done"]:
            tiles.start_starter()
    except Exception:  # noqa: BLE001 - shown on Settings > Maps when it runs
        pass


API_THREADS = 120


def background_on() -> bool:
    """Whether this process does the background work: the collectors of live ships and planes, the watches, the
    warm-up after a build and the rest. WORLDMODEL_BACKGROUND=0 starts one that only answers calls."""
    return os.environ.get("WORLDMODEL_BACKGROUND", "1") != "0"


def _start_background() -> wiki.Background:
    background = wiki.Background(wiki_targets)
    background.start()
    try:  # ships saved in the background while the app runs (Settings > Transport: Collect ships)
        from worldmodel_api import journeys, live, osint

        live.SHIPS.ports_fn = lambda: journeys.ports(rows)
        live.SHIPS.chokepoints_fn = lambda: journeys.chokepoints(rows)
        live.SHIPS.start()
        live.PLANES.start()

        def warm() -> None:  # the port list and sanctioned ships, read once now so the map's first ships answer is quick
            try:
                journeys.ports(rows)
                osint.sanctioned_ship_ids(rows)
            except Exception:  # noqa: BLE001 - read on the first ask instead
                pass

        threading.Thread(target=warm, daemon=True, name="ships-warm").start()
    except Exception:  # noqa: BLE001 - the map says what is wrong
        pass
    try:  # congestion: airport flights counted daily, road counts weekly, trains while on (Settings > Transport)
        from worldmodel_api import airbusy, roads, trains

        airbusy.COLLECTOR.start(rows, local.load_settings)
        from worldmodel_api import flightlists

        flightlists.COLLECTOR.start(local.load_settings, rows)
        from worldmodel_api import flightpatterns

        flightpatterns.LEARNER.start(local.load_settings, rows)
        roads.COLLECTOR.start(local.load_settings)
        if local.load_settings().get("cam_trial", True):
            from worldmodel_api import camtrial

            threading.Thread(target=camtrial.TRIAL.resume, daemon=True, name="camera-trial-resume").start()
        trains.TRAINS.start(local.load_settings)
        from worldmodel_api import roadspeeds

        roadspeeds.SPEEDS.start(local.load_settings)
        from worldmodel_api import camcounts

        camcounts.RUNNER.start(local.load_settings)
        from worldmodel_api import gpsjam

        gpsjam.JAM.start(local.load_settings)
        from worldmodel_api import emergencies, emergency_outcomes

        emergencies.CHECKER.follow = lambda: emergency_outcomes.follow_up(
            lambda: emergencies.LOG.recent(14), live.PLANES.store, live.PLANES._auth, local.load_settings)
        emergencies.CHECKER.reports = emergency_outcomes.REPORTS.fetch
        emergencies.CHECKER.start(local.load_settings)
    except Exception:  # noqa: BLE001 - the Congestion tab says what is wrong
        pass
    starter = threading.Timer(30, _tiles_starter)  # the starter map copies, once, after the app is up
    starter.daemon = True
    starter.start()
    try:  # forecast accuracy: models' forecasts recorded every 6 hours (Settings > Climate > Weather)
        from worldmodel_api import forecast_skill, userdata

        forecast_skill.start(userdata.settings)
    except Exception:  # noqa: BLE001 - shown on the Forecast accuracy page
        pass
    try:  # forecast scores: back-tests and the running record, worked out after each new build (Forecasts > Track record)
        from worldmodel_api import forecast_scores, userdata
        from worldmodel_api.routes.forecasts import _wh_version

        forecast_scores.start(rows, core._build_id, _wh_version, userdata.settings)
    except Exception:  # noqa: BLE001 - the Scores tab says what is wrong
        pass
    try:  # the slowest pages worked out once after each new build (Settings > Looking after the data)
        from worldmodel_api import userdata, warmup

        warmup.start(app, core._build_id, userdata.settings)
    except Exception:  # noqa: BLE001 - pages are then worked out on their first visit, as before
        pass
    try:  # early warning signs saved per country and day (Settings > Forecasts)
        from worldmodel_api import signals

        signals.start(local.load_settings)
    except Exception:  # noqa: BLE001 - the Scores page says what is wrong
        pass
    try:  # field watch: fields read again every few days while the app runs (Settings > Satellite)
        from worldmodel_api import fieldwatch

        fieldwatch.start(local.load_settings)
    except Exception:  # noqa: BLE001 - the Field watch tab says what is wrong
        pass
    try:  # are the plants running (FIRMS heat at plants, once a day) and ships meeting at sea (GFW, twice a day)
        from worldmodel_api import gfwevents, plantheat

        plantheat.start(local.load_settings, rows)
        gfwevents.start(local.load_settings)
        from worldmodel_api import crophealth, nightlights

        crophealth.start(local.load_settings)
        nightlights.start(local.load_settings)
        from worldmodel_api import minewatch

        minewatch.start(local.load_settings, rows)
    except Exception:  # noqa: BLE001 - the Satellite page says what is wrong
        pass
    try:  # my zones: each zone checked from satellite pictures on its own timetable (Settings > Satellite)
        from worldmodel_api import zonewatch

        zonewatch.start(local.load_settings, rows)
    except Exception:  # noqa: BLE001 - the My zones tab says what is wrong
        pass
    try:  # projects being built: picked a few at a time and checked monthly (Settings > Satellite > Projects being built)
        from worldmodel_api import projectwatch

        projectwatch.start(local.load_settings, rows)
    except Exception:  # noqa: BLE001 - the Projects being built tab says what is wrong
        pass
    try:  # shipyards: each yard's hulls afloat counted from radar monthly (Settings > Shipyards)
        from worldmodel_api import yardwatch

        yardwatch.start(local.load_settings, rows)
    except Exception:  # noqa: BLE001 - the Shipyards tab says what is wrong
        pass
    try:  # Maxar Open Data: its catalogue read once a day for new releases (Settings > Satellite)
        from worldmodel_api import maxar

        maxar.start(local.load_settings)
    except Exception:  # noqa: BLE001 - Then and now says what is wrong
        pass
    try:  # laser surveys of New Zealand: LINZ's list read monthly, ready-made city places worked out (Settings > Satellite)
        from worldmodel_api import lidar

        lidar.start(local.load_settings)
    except Exception:  # noqa: BLE001 - the Laser surveys tab says what is wrong
        pass
    try:  # big events: new quakes, cyclones, floods... gathered and checked on a slowing timetable (Settings > Big events)
        from worldmodel_api import bigevents

        bigevents.start(local.load_settings, rows, core._build_id)
    except Exception:  # noqa: BLE001 - the Big events tab says what is wrong
        pass
    try:  # region signals: sample fields, rain, homes consented, worked through every few hours (Settings > Satellite)
        from worldmodel_api import regionwatch

        regionwatch.start(local.load_settings)
    except Exception:  # noqa: BLE001 - the Regions tab says what is wrong
        pass
    try:  # New Zealand's ready-made land use, worked out once a month (Settings > Maps)
        from worldmodel_api import landuse_ready

        landuse_ready.start(local.load_settings)
    except Exception:  # noqa: BLE001 - the Land use in view panel says what is wrong
        pass
    try:
        local.clear_spares()  # half-written copies left by a stop in the middle of a save
    except Exception:  # noqa: BLE001 - only leftovers
        pass
    try:
        spotting.recover()  # a scan left running when the app stopped waits, paused
    except Exception:  # noqa: BLE001 - shown on the Satellite page
        pass
    try:
        from worldmodel_api import thennow
        thennow.timelapse_recover()  # a timelapse being made when the app stopped carries on
    except Exception:  # noqa: BLE001 - shown on the Satellite page
        pass
    return background


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:  # more threads for page calls: most of a call's time is spent waiting (a lock, a kept answer being worked out,
        # a site), and with the default 40 a few dozen waiting calls left even instant ones (a country's wars, read from
        # a file) queueing for ten seconds and more. Waiting threads cost next to nothing.
        import anyio.to_thread

        anyio.to_thread.current_default_thread_limiter().total_tokens = API_THREADS
    except Exception:  # noqa: BLE001 - the default then
        pass
    background = _start_background() if background_on() else None
    from worldmodel_api import gpu

    if not procs.is_reader():  # the keeper watches the GPU pause file (docs/gpu-pause.md) and writes the state file
        gpu.GUARD.start()
    yield
    gpu.GUARD.stop()
    speed.BOOK.write()  # the day's timings, as far as they go
    if background:
        background.close()
    from worldmodel_api import offload

    offload.shutdown()  # the helper program for heavy background work


app = FastAPI(title="Worldmodel API", version=__version__, lifespan=lifespan, docs_url="/api/docs", redoc_url=None,
              openapi_url="/api/openapi.json",
              description="The worldmodel app's API. **Public API** (/api/public/v1) is the stable part for scripts, "
                          "the Python client and AI assistants: switch it on in Settings > API access. The rest (/api/v1) "
                          "serves the app's own pages and may change.")
# Posts that change nothing kept: "someone is using the app" (every 30 s while they are) and the page timings.
NOT_WRITES = ("/api/v1/activity", "/api/v1/speed/report")


class _AfterWrite:
    """Lists kept for a few seconds (core.AFTER_WRITE: the To do list) are worked out afresh after any
    change made through the API (a mark, a wish, a setting, a job started), in this process and, through
    core.CHANGES, in any other of the app's processes."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        write = (scope["type"] == "http" and scope.get("method") not in ("GET", "HEAD", "OPTIONS")
                 and not scope.get("path", "").startswith(NOT_WRITES))
        if scope["type"] == "http":
            core.CHANGES.look()
        try:
            await self.inner(scope, receive, send)
        finally:
            if write:
                core.CHANGES.saved()


app.add_middleware(_AfterWrite)
# Posts that only read (they send a question in the body), allowed for view-only visitors.
VIEW_ONLY_READS = ("/api/v1/ratios", "/api/v1/forecast/values", "/api/v1/query/parse", "/api/v1/query/run",
                   "/api/v1/query/csv", "/api/v1/query/areas", "/api/v1/long/shapes", "/api/v1/spot/summary",
                   "/api/v1/space/orbit/approaches", "/api/v1/basemap/estimate", "/api/v1/spot/scans/estimate",
                   "/api/v1/tiles/check", "/api/v1/ai/search", "/api/v1/ai/ask", "/api/v1/my-tables/preview",
                   "/api/v1/activity")
# Pages others never see when view-only is on, even to read.
VIEW_ONLY_HIDDEN = ("/api/v1/keys", "/api/v1/console", "/api/v1/api-access", "/api/v1/problem-report")


class _ViewOnly:
    """Refuses changes (and the key and console pages) from other computers on the network while
    Settings > View only for other computers is on. Requests from this PC pass untouched."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            write = scope.get("method") not in ("GET", "HEAD", "OPTIONS")
            hidden = path.startswith(VIEW_ONLY_HIDDEN)
            if ((write and path not in VIEW_ONLY_READS) or hidden) and path.startswith("/api/v1") \
                    and public_api.view_only_for(Request(scope)):
                resp = JSONResponse(status_code=403, content={
                    "detail": "View only: this app is shared read-only with other computers on the network. "
                              "Changes can be made on the computer it runs on."})
                await resp(scope, receive, send)
                return
        await self.inner(scope, receive, send)


app.add_middleware(_ViewOnly)

# Slow pages that only change with a build answered from their kept copy (prebuilt.py).
app.add_middleware(prebuilt.Middleware)

# Calls being worked on for people, so the warm-up after a build waits for a quiet moment (warmup.py).
app.add_middleware(warmup.Visitors)

# Every call timed for the Speed page (speed.py), outermost but for CORS, so its time includes the others.
app.add_middleware(speed.Stopwatch)

app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3030", "http://127.0.0.1:3030"],
                   allow_methods=["GET", "PUT", "POST", "PATCH", "DELETE"], allow_headers=["*"])


@app.exception_handler(busy.StillWorking)
def _still_working(_, exc: busy.StillWorking):
    # Not an error: the answer is being worked out on its own thread. The web app asks again (lib/api.ts).
    return JSONResponse(status_code=503, content={"detail": str(exc), "working": True}, headers={"Retry-After": "5"})


@app.exception_handler(procs.KeeperOnly)
def _keeper_only(_, exc: procs.KeeperOnly):  # in a reader: the front door asks the keeper instead (front.py)
    return JSONResponse(status_code=421, content={"detail": str(exc)})


@app.exception_handler(WarehouseError)
def _warehouse_error(_, exc: WarehouseError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/health")
async def health():  # on the main thread: answers even while every worker thread is busy
    try:
        o = core.warehouse.current()
        return {"ok": True, "warehouse": o.path.name, "build_id": o.meta.get("build_id")}
    except WarehouseError as exc:
        return JSONResponse(status_code=503, content={"ok": False, "detail": str(exc)})


app.include_router(api)
app.include_router(public_api.router)  # the public API (public.py), which reuses the calls above


def run() -> None:
    from worldmodel_api import front

    front.run()
