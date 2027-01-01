"""Shared set-up for the API tests."""

import pytest

from worldmodel_api import tiles


@pytest.fixture(autouse=True, scope="session")
def _gpu_files_inside(tmp_path_factory):
    """The GPU pause and state files (gpu.py) in a folder of the run's own, not %LOCALAPPDATA%\\Worldmodel:
    on a PC where another program has paused the AI, the tests would otherwise see that pause."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("WORLDMODEL_GPU_DIR", str(tmp_path_factory.mktemp("gpu")))
        yield


@pytest.fixture(autouse=True, scope="session")
def _aisstream_as_before():
    """aisstream.io closed on 31 December 2026 and the app no longer connects to it (live_ships.aisstream_closed);
    the listener's tests still run it, as WORLDMODEL_AISSTREAM=1 would. test_aisstream_closed checks the closed way."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("WORLDMODEL_AISSTREAM", "1")
        yield


@pytest.fixture(autouse=True, scope="session")
def _no_starter_tiles():
    """The app's start-up queues the starter map copies 30 seconds after any test that runs the
    app's lifespan (`with TestClient(...)`). Left on, that timer can fire in the middle of a later
    test and download through whatever that test put in place of the network (the tile tests
    count downloads), so it is switched off for the whole run."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(tiles, "start_starter", lambda: dict(tiles._job))
        yield


@pytest.fixture(autouse=True, scope="session")
def _no_forecast_scoring_loop():
    """The same for the forecast scoring rounds, which start a minute after the app does."""
    from worldmodel_api import forecast_skill

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(forecast_skill, "start", lambda settings_fn: None)
        from worldmodel_api import forecast_scores

        mp.setattr(forecast_scores, "start", lambda *a, **k: None)  # the back-tests worked out after each new build
        from worldmodel_api import warmup

        # the slow pages asked for a minute after a build appears: left on, that would land in the
        # middle of a later test and write into its folder (test_builds.py checks warm_once itself)
        mp.setattr(warmup, "start", lambda *a, **k: None)
        yield


@pytest.fixture(autouse=True)
def _fresh_live_settings():
    """live.py keeps the settings for a few seconds; each test starts with them read afresh."""
    from worldmodel_api import live

    live.forget_settings()
    yield
    live.forget_settings()


@pytest.fixture(autouse=True, scope="session")
def _work_inside():
    """Heavy background work runs inside the test process, not in the helper program (offload.py):
    tests swap the warehouse and the network in this process only (test_offload.py checks the helper)."""
    from worldmodel_api import offload

    offload.ENABLED = False
    yield


@pytest.fixture(autouse=True)
def _todo_not_kept():
    """The To do list is kept for a few seconds in the app (routes/upkeep.TODO_KEEP); tests change
    files between calls, so each call works it out afresh (test_todo_is_kept checks the keeping)."""
    from worldmodel_api.routes import upkeep

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(upkeep, "TODO_KEEP", -1)
        upkeep._forget_todo()
        yield


@pytest.fixture(autouse=True)
def _warehouse_put_back():
    """Some tests point the app at a warehouse of their own; the next test gets the one before.
    Run in parallel, tests land on workers in a different order each time, so a test left
    pointing at a small warehouse failed whichever test happened to follow it."""
    from worldmodel_api import core

    before = core.warehouse
    yield
    core.warehouse = before


@pytest.fixture(autouse=True, scope="session")
def _no_congestion_collectors():
    """The congestion collectors (airport flights, road counts, trains) start with the app; in tests
    they would wait and then reach for the network, so they are switched off for the whole run."""
    from worldmodel_api import airbusy, flightlists, flightpatterns, roads, trains

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(airbusy.COLLECTOR, "start", lambda *a, **k: None)
        # the routes-flown collector and the route learner too: started by a test that runs the lifespan, the
        # collector's first round left COLLECTOR.busy set while a later flight-patterns test on that worker ran
        mp.setattr(flightlists.COLLECTOR, "start", lambda *a, **k: None)
        mp.setattr(flightpatterns.LEARNER, "start", lambda *a, **k: None)
        mp.setattr(roads.COLLECTOR, "start", lambda *a, **k: None)
        mp.setattr(trains.TRAINS, "start", lambda *a, **k: None)
        yield


@pytest.fixture(autouse=True, scope="session")
def _no_openwaters_thread():
    """Open Waters (a second ship source) is asked from its own thread, started with the app and by the
    map; in tests that thread would reach for the network, so it never starts. Tests call its parts directly."""
    from worldmodel_api import live

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(live.Ships, "ensure_ow", lambda self: None)
        yield


@pytest.fixture(autouse=True, scope="session")
def _no_field_watch_loop():
    """The same for the field watch timer, which reads fields' pictures a few minutes after the app starts."""
    from worldmodel_api import fieldwatch, regionwatch

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(fieldwatch, "start", lambda *a, **k: None)
        from worldmodel_api import bigevents

        mp.setattr(bigevents, "start", lambda *a, **k: None)
        mp.setattr(regionwatch, "start", lambda *a, **k: None)
        yield


@pytest.fixture(autouse=True, scope="session")
def _no_attention_sweep():
    """The Wikipedia attention sweep (every country article, in the background) would reach for the network."""
    from worldmodel_api import attention

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(attention.SWEEP, "start", lambda *a, **k: None)
        yield


@pytest.fixture(autouse=True, scope="session")
def _no_prebuilt():
    """Kept answers per build (prebuilt.py) are off: tests swap warehouses and data under the same build id, and a
    kept answer would carry over (test_prebuilt.py switches it on in a folder of its own)."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("WORLDMODEL_PREBUILT", "0")
        yield


@pytest.fixture(autouse=True)
def _live_layers_fresh():
    """Live map layers keep their last answer (livekeep.KEEPER); each test starts with none kept."""
    from worldmodel_api import livekeep

    def clear():
        with livekeep.KEEPER.lock:
            livekeep.KEEPER.mem.clear()
            livekeep.KEEPER.failed.clear()
    clear()
    yield
    clear()


@pytest.fixture(autouse=True, scope="session")
def _no_camera_list_from_nzta():
    """A city's page also lists the cameras kept for the map, which would be read from NZTA in the background."""
    from worldmodel_api.cameras import CAMERAS

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(CAMERAS, "kept", lambda source: [])
        yield
