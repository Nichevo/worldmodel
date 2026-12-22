"""Height along a path: names near the path (OpenStreetMap through a stand-in Overpass, Natural Earth,
GEBCO, towns), laser heights in New Zealand with made-up files, saved paths and the routes (no internet)."""

from __future__ import annotations

import json

import pytest

from worldmodel_api import elevation as E

# Christchurch to Arthur's Pass, roughly along the road
PATH = [[172.64, -43.53], [172.10, -43.45], [171.75, -43.30], [171.56, -42.94]]


class R:
    def __init__(self, status: int, body=None) -> None:
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


OSM = {"elements": [
    {"type": "node", "id": 1, "lat": -42.90, "lon": 171.60, "tags": {"natural": "peak", "name": "Mount Rolleston", "ele": "2275"}},
    {"type": "node", "id": 2, "lat": -42.940, "lon": 171.565, "tags": {"mountain_pass": "yes", "name": "Arthur's Pass", "ele": "920 m"}},
    {"type": "node", "id": 3, "lat": -43.35, "lon": 171.80, "tags": {"natural": "saddle", "name": "Porters Pass", "ele": "939"}},
    {"type": "node", "id": 4, "lat": -43.0, "lon": 171.5, "tags": {"natural": "peak"}},  # no name: left out
]}


def fake_q(peaks=True, towns=True):
    def q(sql: str, params: list) -> list[dict]:
        if sql.startswith("SELECT 1 FROM geo_features"):
            return [{"1": 1}]
        if sql.startswith("SELECT 1 FROM cities"):
            return [{"1": 1}] if towns else (_ for _ in ()).throw(RuntimeError("no table"))
        if "FROM geo_features" in sql:
            return [
                {"layer_id": "ne_peaks", "feature_id": "peak1", "name": "Mount Rolleston", "props": json.dumps({"kind": "mountain", "elevation": 2271}),
                 "geojson": json.dumps({"type": "Point", "coordinates": [171.60, -42.90]})},
                {"layer_id": "ne_peaks", "feature_id": "peak2", "name": "Aoraki / Mount Cook", "props": json.dumps({"kind": "mountain", "elevation": 3724}),
                 "geojson": json.dumps({"type": "Point", "coordinates": [170.14, -43.59]})},  # 90 km away
            ] if peaks else []
        if "FROM cities" in sql:
            return [{"city_id": "c1", "name": "Christchurch", "lat": -43.531, "lon": 172.636, "population": 380000},
                    {"city_id": "c2", "name": "Darfield", "lat": -43.49, "lon": 172.11, "population": 3000}]
        return []
    return q


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setattr(E, "_rested", {})
    return tmp_path


def test_geometry():
    pts = E.clean_path(PATH)
    cum = E.cumulative(pts)
    assert 100 < cum[-1] < 150
    along, off = E.locate(pts, cum, 172.64, -43.53)
    assert along == 0 and off < 0.01
    along, off = E.locate(pts, cum, 171.60, -42.90)
    assert cum[-1] - 10 < along <= cum[-1] and 3 < off < 6
    assert E.corridor_km(5) == 1.0 and E.corridor_km(10_000) == 10.0
    assert E.lon_spans(170, 190) == [(170, 180.0), (-180.0, -170)]
    assert E.lon_spans(-10, 10) == [(-10, 10)]
    # Over the date line: a place at -179 is close to a path at 179..181
    pts2 = E.clean_path([[179, -20], [181, -20]])
    _, off2 = E.locate(pts2, E.cumulative(pts2), -179.5, -20)
    assert off2 < 0.01
    assert E.clean_path([[1, 2], ["x", 3], [1, 95], [3, 4]]) == [(1.0, 2.0), (3.0, 4.0)]
    assert len(E.clean_path([[i / 1000, 0] for i in range(5000)])) == E.MAX_PATH_POINTS


def test_overpass_parse_and_query():
    got = E.parse_overpass(OSM)
    assert [g["kind"] for g in got] == ["peak", "pass", "pass"]
    assert got[0]["elevation"] == 2275 and got[1]["elevation"] == 920
    q = E.overpass_query(E.clean_path(PATH), 2000)
    assert "around:2000,-43.53000,172.64000" in q and "mountain_pass" in q


def test_features_with_osm(home):
    asked = []

    def post(url, data):
        asked.append(url)
        return R(200, OSM)

    a = E.features(fake_q(), PATH, post=post)
    names = [f["name"] for f in a["features"]]
    assert "Mount Rolleston" in names and names.count("Mount Rolleston") == 1      # OSM and Natural Earth: one
    assert "Aoraki / Mount Cook" not in names                                       # far off the path
    assert "Christchurch" in names and "Darfield" not in names                      # too small for a 120 km path
    roll = next(f for f in a["features"] if f["name"] == "Mount Rolleston")
    assert roll["source"] == "OpenStreetMap" and roll["off_km"] > 1
    assert a["features"][0]["name"] == "Mount Rolleston"                             # highest first
    assert a["corridor_km"] == 6.0 and not a["notes"]
    # The same path again: kept on disk, Overpass not asked
    E.features(fake_q(), PATH, post=post)
    assert len(asked) == 1


def test_features_overpass_refused(home):
    calls = []

    def post(url, data):
        calls.append(url)
        return R(429)

    a = E.features(fake_q(), PATH, post=post)
    assert len(calls) == len(E.OVERPASS_URLS)
    assert any("could not be read" in n for n in a["notes"])
    assert [f["source"] for f in a["features"] if f["kind"] == "peak"] == ["Natural Earth"]
    # Rested servers are not asked again within the hour
    E.features(fake_q(), PATH[:3], post=post)
    assert len(calls) == len(E.OVERPASS_URLS)


def test_features_switched_off(home, monkeypatch):
    from worldmodel_contract import local

    monkeypatch.setattr(local, "load_settings", lambda: {"elevation_peaks_fetch": False})
    a = E.features(fake_q(), PATH, post=lambda u, d: pytest.fail("asked Overpass"))
    assert any("switched off" in n for n in a["notes"]) and a["peaks_from"] == "Natural Earth"
    assert E.features(fake_q(), [[1, 2]])["features"] == []


def test_saved_paths(home):
    row = E.save_path("Rolleston", PATH, "click")
    assert row["km"] > 100 and E.saved_paths()[0]["name"] == "Rolleston"
    E.save_path("Rolleston", PATH[:2], "free")       # same name replaces
    assert len(E.saved_paths()) == 1 and E.saved_paths()[0]["how"] == "free"
    assert E.delete_path(E.saved_paths()[0]["id"]) and E.saved_paths() == []
    with pytest.raises(ValueError):
        E.save_path("x", [[1, 2]])


def test_line_of():
    geo = {"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]], [[3, 4], [5, 6]], [[9, 9]]]}

    def q(sql, params):
        if sql.startswith("SELECT 1"):
            return [{"1": 1}]
        return [{"name": "Some River", "geojson": json.dumps(geo)}] if params == ["rivers", "r1"] else []
    got = E.line_of(q, "rivers", "r1")
    assert got["name"] == "Some River" and len(got["lines"]) == 2
    assert E.line_of(q, "rivers", "nope") is None


def test_lidar_heights(tmp_path, monkeypatch):
    pytest.importorskip("rasterio")
    from test_lidar import _catalogue_get
    from worldmodel_api import lidar

    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    idx = lidar.read_index(_catalogue_get)
    monkeypatch.setitem(lidar._state, "index", idx)
    monkeypatch.setitem(lidar._state, "state", "done")
    real_items = lidar.items
    monkeypatch.setattr(lidar, "items", lambda sv, kind, get=None: real_items(sv, kind, _catalogue_get))
    files = []

    def read(url, xy):
        files.append(url)
        return [100.0 + i for i in range(len(xy))] if "2025" in url else [1.0] * len(xy)

    a = E.lidar_heights([[176.10, -37.70], [176.12, -37.70], [176.20, -37.75]], read=read)
    assert a["covered"] == 1 and a["heights"] == [100.0, 101.0, 102.0]      # newest survey first
    assert all("2025" in f and "/dem_1m/" in f for f in files)
    assert "LINZ" in a["attribution"]
    assert E.lidar_heights([[150.0, -34.0], [150.1, -34.0]], read=read)["note"] == "Laser heights cover New Zealand only"
    assert "up to" in E.lidar_heights([[172.0, -43.0], [173.0, -43.0]], read=read)["note"]


def test_routes(home, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api.main import app

    monkeypatch.setattr(E, "_ask_overpass", lambda query, post=None: (OSM, None))
    c = TestClient(app)
    r = c.post("/api/v1/elevation/features", json={"path": PATH})
    assert r.status_code == 200 and "features" in r.json()
    s = c.post("/api/v1/elevation/paths", json={"name": "Pass", "line": PATH, "how": "pick"}).json()
    assert c.get("/api/v1/elevation/paths").json()["paths"][0]["id"] == s["id"]
    assert c.post("/api/v1/elevation/paths", json={"name": "x", "line": [[1, 2]]}).status_code == 400
    assert c.delete(f"/api/v1/elevation/paths/{s['id']}").json()["deleted"] == s["id"]
    assert c.delete("/api/v1/elevation/paths/nope").status_code == 404
    assert c.post("/api/v1/elevation/lidar", json={"path": [[150, -34], [150.1, -34]]}).json()["heights"] == []
    assert c.get("/api/v1/elevation/line/rivers/nope").status_code == 404
