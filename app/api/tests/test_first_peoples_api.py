"""First peoples of North America: the land cessions and Native Land territories as map layers, the
typed-in nations on World in year (outlined by a Native Land territory when one matches, else a circle),
the typed-in events, the Land and treaties part of History here and the /first-peoples summary."""

import json
import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, longhistory, main
from worldmodel_api.warehouse import SAMPLE, Warehouse

SQ = lambda lon, lat, d: {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}  # noqa: E731


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    feats = [
        ("land_cessions", "203", "Cession 203: Cherokee", 1, {"num": "203", "year": 1835, "date": "1835-12-29", "tribes": "Cherokee",
         "states": "Georgia", "km2": 32000, "treaty": "https://example.org/new-echota"}, "USA", SQ(-85.5, 34.0, 1.5), "tribal_cessions"),
        ("land_cessions", "11", "Cession 11: Delaware", 1, {"num": "11", "year": 1795, "km2": 60000}, "USA", SQ(-84.0, 39.5, 2), "tribal_cessions"),
        ("land_cessions", "600", "Cession 600: Sioux", 1, {"num": "600", "year": 1877, "km2": 30000}, "USA", SQ(-104.0, 43.5, 1), "tribal_cessions"),
        ("native_territories", "comanche-1", "Comanche", 1, {"slug": "comanche", "km2": 700000}, "", SQ(-104.0, 30.0, 8), "native_land"),
        ("native_lands", "us-2430R", "Navajo Nation Reservation", 1, {"country": "USA", "kind": "reservation", "people": 165158, "km2": 68000},
         "USA", SQ(-111.0, 35.0, 3), "us_native_lands"),
    ]
    con.executemany("INSERT INTO geo_features VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'v1')", [
        (f[0], f[1], f[2], f[3], json.dumps(f[4]), f[5], *_box(f[6]), json.dumps(f[6]), f[7]) for f in feats])
    con.close()
    core.warehouse = Warehouse(str(db))
    core._lh_cache.clear()
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    core._lh_cache.clear()


def _box(g):
    xs = [p[0] for p in g["coordinates"][0]]
    ys = [p[1] for p in g["coordinates"][0]]
    return min(xs), min(ys), max(xs), max(ys)


def test_layers_come_by_window(client):
    r = client.get("/api/v1/geo/land_cessions", params={"west": -110, "south": 25, "east": -60, "north": 50, "zoom": 4}).json()
    assert {f["properties"]["num"] for f in r["features"]} == {"203", "11", "600"}
    assert next(f for f in r["features"] if f["properties"]["num"] == "203")["properties"]["year"] == 1835
    r = client.get("/api/v1/geo/native_lands", params={"west": -120, "south": 25, "east": -100, "north": 45, "zoom": 5}).json()
    assert r["features"][0]["properties"]["people"] == 165158
    r = client.get("/api/v1/geo/native_languages", params={"west": -120, "south": 25, "east": -100, "north": 45, "zoom": 5}).json()
    assert r["features"] == [] and "NATIVE_LAND_API_KEY" in r.get("note", "")


def test_nations_on_world_in_year(client):
    w = longhistory.world(core.rows, 1800, False, None, True)
    keys = {f["properties"]["key"] for f in w["features"] if f["properties"].get("approx")}
    assert "fp:comanche" in keys and "fp:cherokee" in keys and "fp:cahokia" not in keys
    shapes = client.post("/api/v1/long/shapes", json={"keys": ["fp:comanche", "fp:cherokee"]}).json()
    # The Comanche take the Native Land territory's outline; the Cherokee (none loaded) a circle.
    assert shapes["fp:comanche"]["coordinates"][0][0] == [-104.0, 30.0]
    assert len(shapes["fp:cherokee"]["coordinates"][0]) == 49


def test_typed_events_and_land_here(client):
    ev = longhistory.typed_beginnings(1885, 1895, ["massacre"], None)
    assert [e["title"] for e in ev] == ["Wounded Knee massacre"]
    r = client.get("/api/v1/long/here", params={"bbox": "-110,25,-70,50", "year": 1840, "window": 25}).json()
    land = r["land"]
    assert land["loaded"] and land["in_view"] == 3 and land["signed"] == 2 and land["km2"] == 92000
    assert [x["name"] for x in land["latest"]] == ["Cession 203: Cherokee", "Cession 11: Delaware"]
    ids = {n["id"] for n in land["nations"]}
    assert ids >= {"comanche", "lakota", "ojibwe"} and "cherokee" not in ids  # removed west by 1838
    assert any(e["title"] == "Trail of Tears (Cherokee removal)" for e in r["events"])


def test_first_peoples_summary(client):
    r = client.get("/api/v1/first-peoples").json()
    assert len(r["nations"]) == 20 and r["cessions"] == 3 and r["cession_km2"] == 122000
    assert [d["decade"] for d in r["decades"]] == [1790, 1830, 1870]
    assert r["loaded"]["native_lands"] == 1
    nz = next(s for s in r["shares"] if s["entity"] == "NZL")
    assert 17 < nz["share"] < 18.5
