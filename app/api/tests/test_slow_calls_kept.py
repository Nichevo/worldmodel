"""The slowest calls on the Speed page of 16 Dec 2026: answers kept on disk so a restart does not work them out
again (indicator years, big map layers, Esri's picture dates), the list of forecasts reading its figures at once,
and the Speed page telling calls slowed by a busy app from calls slow on their own."""

import json
import threading
import time
from datetime import date, timedelta

import pytest

from worldmodel_api import core, layerwin, prebuilt, speed, thennow
from worldmodel_api.routes import indicators as indicators_routes
from worldmodel_api.warehouse import SAMPLE, Warehouse


@pytest.fixture()
def kept_home(tmp_path, monkeypatch):
    """A data folder of its own with the per-build copies (prebuilt.py) switched on."""
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    monkeypatch.delenv("WORLDMODEL_PREBUILT", raising=False)
    (tmp_path / "user").mkdir()
    prebuilt.forget()
    yield tmp_path
    prebuilt.forget()


def test_a_big_layer_is_read_once_per_build_even_after_a_restart(kept_home):
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [174.7, -36.8]}, "properties": {"mag": 5.0, "date": "2026-12-01"}}]
    reads = []

    def fake(sql, params=None):
        reads.append(1)
        return [{"geojson": json.dumps({"type": "FeatureCollection", "features": feats})}]

    d = layerwin.load(fake, "b-kept", "earthquakes")
    assert d["total"] == 1 and reads == [1]
    assert list((kept_home / "prebuilt").rglob("layerwin_earthquakes.pickle"))
    layerwin._kept.clear()  # as after a restart
    again = layerwin.load(lambda *a, **k: pytest.fail("read the layer again"), "b-kept", "earthquakes")
    assert again["total"] == 1 and layerwin.count(again)["newest"] == "2026-12-01"
    layerwin._kept.clear()


def test_indicator_years_are_kept_on_disk_per_build(kept_home, monkeypatch):
    core.warehouse = Warehouse(str(SAMPLE))
    indicators_routes._years_kept.clear()
    first = indicators_routes.indicator_years()
    assert first and list((kept_home / "prebuilt").rglob("indicator_years_*.pickle"))
    indicators_routes._years_kept.clear()
    prebuilt.forget()  # memory empty: read back from disk, no scan
    monkeypatch.setattr(indicators_routes, "rows", lambda *a, **k: pytest.fail("scanned again"))
    assert indicators_routes.indicator_years() == first
    indicators_routes._years_kept.clear()


def test_the_years_of_the_build_before_are_given_while_the_new_ones_are_read(kept_home, monkeypatch):
    core.warehouse = Warehouse(str(SAMPLE))
    k = indicators_routes._years_kept
    k.clear()
    name = f"indicator_years_{indicators_routes._mine_tag([])}"
    prebuilt.save("build-before", name, {"old": 1})
    go = threading.Event()
    monkeypatch.setattr(indicators_routes, "_indicator_years_now", lambda: go.wait(10) and {"new": 1})
    assert indicators_routes.indicator_years() == {"old": 1}
    go.set()
    for _ in range(100):
        if not k.working():
            break
        time.sleep(0.05)
    assert indicators_routes.indicator_years() == {"new": 1}
    k.clear()


def test_a_region_is_worked_out_again_only_when_its_files_change(tmp_path, monkeypatch):
    from worldmodel_api import fieldwatch, regionwatch

    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    regionwatch._KEPT.clear()
    today = date(2026, 12, 24)
    rows = {str(i): {"day": (today - timedelta(days=9 * i)).isoformat(), "ndvi": 0.6} for i in range(120)}
    ids = [f"f{i}" for i in range(6)]
    regionwatch._save_samples({"canterbury": {"fields": [{"id": i} for i in ids]}})
    for i in ids:
        fieldwatch._readings_file(i).write_text(json.dumps({"rows": rows}), encoding="utf-8")
    made = []
    real = regionwatch._signal
    monkeypatch.setattr(regionwatch, "_signal", lambda *a: made.append(a[0]) or real(*a))
    first = regionwatch.signal("canterbury", today)
    first["verdict"] = "changed by a caller"  # the kept copy stays as it was
    assert regionwatch.signal("canterbury", today)["verdict"] == "usual" and made == ["canterbury"]
    lower = {k: {**r, "ndvi": 0.3} if int(k) < 10 else r for k, r in rows.items()}
    for i in ids:
        fieldwatch._readings_file(i).write_text(json.dumps({"rows": lower}), encoding="utf-8")
    assert regionwatch.signal("canterbury", today)["verdict"] == "browner" and len(made) == 2
    regionwatch.signal("canterbury", today + timedelta(days=1))
    assert len(made) == 3
    regionwatch._KEPT.clear()


def test_source_sizes_are_given_from_the_last_count_after_a_restart(tmp_path, monkeypatch):
    from worldmodel_api.routes import upkeep as upkeep_routes

    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    k = upkeep_routes._sizes_kept
    k.clear()
    for part, sub in (("raw", "a/2026"), ("vintages", "a")):
        d = tmp_path / part / sub
        d.mkdir(parents=True)
        (d / "x.bin").write_bytes(b"0" * 100)
    assert upkeep_routes._source_sizes() == {"a": 200}
    for _ in range(100):
        if upkeep_routes._sizes_file().exists():
            break
        time.sleep(0.05)
    k.clear()  # as after a restart
    go = threading.Event()
    monkeypatch.setattr(upkeep_routes, "_walk_source_sizes", lambda: go.wait(10) and {"a": 300})
    assert upkeep_routes._source_sizes() == {"a": 200}
    go.set()
    for _ in range(100):
        if not k.working():
            break
        time.sleep(0.05)
    assert upkeep_routes._source_sizes() == {"a": 300}
    k.clear()


def test_the_indicator_list_scans_are_kept_and_its_rows_left_as_read(kept_home):
    core.warehouse = Warehouse(str(SAMPLE))
    indicators_routes.forget()
    got = indicators_routes._indicator_rows()
    assert got and "sources" in got[0] and list((kept_home / "prebuilt").rglob("indicator_list_*.pickle"))
    build = core.warehouse.current().meta.get("build_id")
    kept_rows = prebuilt.load(build, f"indicator_list_{indicators_routes._mine_tag([])}")[0]
    assert "sources" not in kept_rows[0]  # filled in on a copy
    indicators_routes.forget()


def test_esri_dates_are_kept_on_disk_and_failures_are_not(tmp_path, monkeypatch):
    monkeypatch.setattr(thennow, "_taken", {})
    monkeypatch.setattr(thennow, "_dates", None)
    monkeypatch.setattr(thennow, "_dates_file", lambda: tmp_path / "esri_dates.json")
    asked = []

    def taken(lon, lat, rel, zoom, get=None):
        asked.append(rel)
        if rel == 3:
            return {"taken": None, "source": None, "metres": None, "version": "x", "error": "Esri did not answer"}
        return {"taken": f"20{rel:02d}-01-01", "source": "x", "metres": 0.3, "version": None}

    monkeypatch.setattr(thennow, "esri_taken", taken)
    got = thennow.esri_taken_many(174.7, -36.8, [11, 12, 3])
    assert got[11]["taken"] == "2011-01-01" and got[3].get("error")
    saved = json.loads((tmp_path / "esri_dates.json").read_text())
    assert len(saved["taken"]) == 2  # the failed one is asked again next time
    monkeypatch.setattr(thennow, "_taken", {})  # as after a restart
    monkeypatch.setattr(thennow, "_dates", None)
    asked.clear()
    again = thennow.esri_taken_many(174.7, -36.8, [11, 12, 3])
    assert asked == [3] and again[12]["taken"] == "2012-01-01"


def test_wayback_changes_are_kept_until_esri_adds_a_version(tmp_path, monkeypatch):
    monkeypatch.setattr(thennow, "_dates", None)
    monkeypatch.setattr(thennow, "_dates_file", lambda: tmp_path / "esri_dates.json")
    rel = [{"release": 30, "date": "2026-11-01"}, {"release": 20, "date": "2024-01-01"}, {"release": 10, "date": "2020-01-01"}]
    monkeypatch.setattr(thennow, "wayback_releases", lambda get=None: rel)
    asked = []

    class R:
        status_code = 200

        def __init__(self, sel):
            self.sel = sel

        def json(self):
            return {"data": [1], "select": [self.sel]}

    def fake_get(url):
        asked.append(url)
        return R(30 if "/30/" in url or len(asked) == 1 else 10)

    monkeypatch.setattr(thennow, "_get", fake_get)
    first = thennow.wayback_changes(174.7, -36.8)
    assert [v["release"] for v in first] == [30, 10] and asked
    asked.clear()
    assert thennow.wayback_changes(174.7, -36.8) == first and asked == []  # kept
    rel.insert(0, {"release": 40, "date": "2026-12-10"})
    thennow.wayback_changes(174.7, -36.8)
    assert asked  # a new version: asked again


def test_speed_page_tells_busy_moments_from_slow_calls():
    st = speed._Stat()
    for _ in range(6):
        st.add(9000, extra=speed.crowd_extra(True, 9000))
    for _ in range(2):
        st.add(120, extra=speed.crowd_extra(False, 120))
    why = speed.why("api", "/api/v1/todo", st, 9000)
    assert why.startswith("Slow mostly when the app is busy (6 of 8") and "about 120 ms" in why
    only_busy = speed._Stat()
    only_busy.add(8000, extra=speed.crowd_extra(True, 8000))
    assert speed.why("api", "/api/v1/x", only_busy, 8000).startswith("Timed only when the app was busy")
    slow_alone = speed._Stat()
    for _ in range(3):
        slow_alone.add(9000, extra=speed.crowd_extra(False, 9000))
    assert "busy" not in speed.why("api", "/api/v1/x", slow_alone, 9000)
