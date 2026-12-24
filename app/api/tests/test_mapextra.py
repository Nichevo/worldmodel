"""Part 6 map tools: drawn areas, flight times on routes flown, flows and their endpoints."""

import shutil

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import airtime, area, core, main
from worldmodel_api.warehouse import SAMPLE, Warehouse


# ----------------------------------------------------------------------------- shapes
def test_circle_area_close_to_pi_r_squared():
    poly = area.shape_of({"lon": 174.76, "lat": -36.85, "km": 100})
    assert abs(area.km2(poly) - 3.14159 * 100 ** 2) / (3.14159 * 100 ** 2) < 0.02


def test_box_across_180_kept_continuous():
    poly = area.shape_of({"polygon": [[179, -10], [-179, -10], [-179, -8], [179, -8]]})
    w, _, e, _ = poly.bounds
    assert e - w == pytest.approx(2)
    boxes = area._boxes(poly)
    assert len(boxes) == 2 and boxes[0][2] == 180.0


@pytest.mark.parametrize("bad", [{}, {"polygon": [[0, 0], [1, 1]]}, {"lon": 0, "lat": 0, "km": 5000},
                                 {"polygon": [[0, 0], [100, 0], [100, 60], [0, 60]]}])
def test_bad_shapes_refused(bad):
    with pytest.raises(ValueError):
        area.shape_of(bad)


# ----------------------------------------------------------------------------- flight times
APS = {
    "AKL": {"lat": -37.0, "lon": 174.8}, "SYD": {"lat": -33.9, "lon": 151.2},
    "SIN": {"lat": 1.36, "lon": 103.99}, "LHR": {"lat": 51.47, "lon": -0.45}, "LAX": {"lat": 33.94, "lon": -118.4},
}


def test_quickest_counts_changes_and_adds_time_per_change():
    g = airtime.graph({"AKL|SYD": {"n": 30}, "SYD|SIN": {"n": 20}, "SIN|LHR": {"n": 20}, "AKL|LAX": {"n": 0}}, APS)
    assert "LAX" not in g  # no flights, no route
    best = airtime.quickest(g, "AKL", change_h=1.5)
    assert airtime.path_of(best, "LHR") == ["AKL", "SYD", "SIN", "LHR"]
    h, _, changes = best["LHR"]
    assert changes == 2
    flying = sum(airtime.leg_hours(APS[a], APS[b]) for a, b in (("AKL", "SYD"), ("SYD", "SIN"), ("SIN", "LHR")))
    assert h == pytest.approx(flying + 2 * 1.5)
    assert best["SYD"][2] == 0


def test_bearing_points_the_right_way():
    assert 80 < airtime.bearing({"lat": 0, "lon": 0}, {"lat": 0, "lon": 10}) < 100
    assert airtime.bearing({"lat": 0, "lon": 0}, {"lat": 10, "lon": 0}) == pytest.approx(0, abs=1e-6)


# ----------------------------------------------------------------------------- endpoints
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)  # its own copy: other tests hold SAMPLE open
    core.warehouse = Warehouse(str(db))
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))


def test_endpoints_answer(client):
    kinds = client.get("/api/v1/flows/kinds").json()["kinds"]
    assert {k["id"] for k in kinds} >= {"migrants", "refugees", "tourists", "arms"}
    for k in kinds:
        r = client.get("/api/v1/flows", params={"kind": k["id"], "entity": "NZL"})
        assert r.status_code in (200, 422), (k["id"], r.text)
        if r.status_code == 200:
            assert {"items", "total", "years"} <= set(r.json())
    assert client.get("/api/v1/flows", params={"kind": "nonsense"}).status_code == 422
    assert client.get("/api/v1/flows/card/NZL").status_code == 200
    got = client.post("/api/v1/area/inside", json={"lon": 174.76, "lat": -36.85, "km": 50})
    assert got.status_code == 200 and got.json()["km2"] > 7000
    assert client.post("/api/v1/area/inside", json={"polygon": [[0, 0], [1, 1]]}).status_code == 422
    far = client.get("/api/v1/air/far").json()
    assert far.get("note") or far.get("airports") is not None
    dots = client.get("/api/v1/map/people-dots", params={"west": 160, "south": -50, "east": 180, "north": -30, "zoom": 5})
    assert dots.status_code == 200 and dots.json()["type"] == "FeatureCollection"
    sizes = client.get("/api/v1/map/layer-sizes").json()
    assert sizes["tile_from_mb"] == 5.0 and isinstance(sizes["layers"], list)
    assert client.get("/api/v1/map/big-layers").json()["layers"] == ["active_faults"]  # lines over 1 MB go by window too
    nz = client.get("/api/v1/layers/active_faults/window", params={"west": 165, "east": 180, "south": -48, "north": -34}).json()
    world = client.get("/api/v1/layers/active_faults/window").json()
    assert 0 < nz["total"] < world["total"] and all(f["geometry"]["type"] != "Point" for f in nz["features"][:5])
    pts = core.rows("SELECT layer_id FROM layers WHERE kind = 'point'")
    win = client.get(f"/api/v1/layers/{pts[0]['layer_id']}/window", params={"west": -180, "east": 180, "south": -90, "north": 90}).json()
    assert win["type"] == "FeatureCollection" and win["total"] == len(win["features"])
    assert client.get("/api/v1/layers/nope/window").status_code == 404


# ----------------------------------------------------------------------------- big layers by window
def test_layer_window_biggest_first_and_across_180():
    import json

    from worldmodel_api import layerwin

    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": {"mag": m}}
             for lon, lat, m in [(179.5, -40, 5.0), (-179.5, -40, 7.0), (10, 45, 6.0), (175, -41, 4.5), (0, 0, None)]]
    fake = lambda sql, params=None: [{"geojson": json.dumps({"type": "FeatureCollection", "features": feats})}]  # noqa: E731
    d = layerwin.load(fake, "test-build", "earthquakes")
    got = json.loads(layerwin.window(d, 170, -50, 190, -30))
    assert [f["properties"]["mag"] for f in got["features"]] == [7.0, 5.0, 4.5]  # biggest first, both sides of 180°
    assert got["total"] == 3 and not got["capped"]
    two = json.loads(layerwin.window(d, -180, -90, 180, 90, cap=2))
    assert len(two["features"]) == 2 and two["total"] == 5 and two["thinned"] == 3 and two["capped"]


def test_layer_window_time_window_and_one_read():
    """Dated layers keep the time window's dots (not just the biggest of all time), and many asks at
    once while a layer is first read share one read instead of each reading it again."""
    import json
    import threading
    import time

    from worldmodel_api import layerwin

    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [120, 30]}, "properties": {"mag": m, "date": d}}
             for m, d in [(8.0, "1950-01-01"), (7.0, "2020-05-05"), (4.6, "2026-12-08"), (4.5, "2026-12-14")]]
    reads = []

    def fake(sql, params=None):
        reads.append(1)
        time.sleep(0.2)
        return [{"geojson": json.dumps({"type": "FeatureCollection", "features": feats})}]

    got = []
    ts = [threading.Thread(target=lambda: got.append(layerwin.load(fake, "one-read-build", "earthquakes"))) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(reads) == 1 and len(got) == 8 and all(g is got[0] for g in got)
    d = got[0]
    week = json.loads(layerwin.window(d, 100, 0, 140, 50, start="2026-12-07", end="2026-12-14"))
    assert [f["properties"]["mag"] for f in week["features"]] == [4.6, 4.5] and week["total"] == 2
    capped = json.loads(layerwin.window(d, 100, 0, 140, 50, cap=1))
    assert [f["properties"]["mag"] for f in capped["features"]] == [8.0]  # no window: biggest of all


def test_layer_count_in_time_window_by_size():
    """The Layers panel's count comes from the server (it used to download every earthquake to count them)."""
    import json

    from worldmodel_api import layerwin

    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [120, 30]}, "properties": {"mag": m, "date": d}}
             for m, d in [(8.0, "1950-01-01"), (4.6, "2026-12-08"), (3.2, "2026-12-10"), (4.5, "2026-12-14T03:00")]]
    fake = lambda sql, params=None: [{"geojson": json.dumps({"type": "FeatureCollection", "features": feats})}]  # noqa: E731
    d = layerwin.load(fake, "count-build", "earthquakes")
    got = layerwin.count(d, "2026-12-07", "2026-12-14", 4.5)
    assert got["n"] == 2 and got["all"] == 3 and got["newest"] == "2026-12-14T03:00"
    assert layerwin.count(d)["n"] == 4


def test_flows_goods_trade_adds_up_the_goods_by_partner():
    import duckdb

    from worldmodel_api import flows

    con = duckdb.connect()
    con.execute("CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, breakdown VARCHAR, freq VARCHAR, variant VARCHAR, period_start DATE, value DOUBLE)")
    con.executemany("INSERT INTO series VALUES (?, ?, ?, 'A', 'central', ?, ?)", [
        ("NZL", "tgx_04", "partner=CHN", "2024-01-01", 5e9), ("NZL", "tgx_44", "partner=CHN", "2024-01-01", 2e9), ("NZL", "tgx_04", "partner=AUS", "2024-01-01", 1e9),
        ("NZL", "tgx_04", "partner=CHN", "2023-01-01", 4e9), ("NZL", "tgm_27", "partner=KOR", "2024-01-01", 3e9), ("NZL", "tgx_04", "", "2024-01-01", 9e9)])

    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        names = [c[0] for c in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]

    assert flows.values(q, "goods", "NZL", "out") == ([2023, 2024], 2024, {"CHN": 7e9, "AUS": 1e9})
    assert flows.values(q, "goods", "NZL", "out", 2023)[2] == {"CHN": 4e9}
    assert flows.values(q, "goods", "NZL", "in")[2] == {"KOR": 3e9}
