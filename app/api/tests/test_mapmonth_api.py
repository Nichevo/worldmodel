"""Layers that follow a month: borders of the time, alliances and blocs, sea ice and the Arctic
routes, against a copy of the sample warehouse with a few outlines added."""

import json
import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main, mapmonth
from worldmodel_api.warehouse import SAMPLE, Warehouse


def _sq(x, y, w=5.0, h=5.0):
    return {"type": "Polygon", "coordinates": [[[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]]]}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    geo = [
        ("borders_then", "365-1945-08-27", "Russia (Soviet Union)", 1, {"gw": 365, "entity": "SUN", "from": "1945-08-27", "to": "1991-12-20", "cap": "Moscow"}, "SUN", _sq(30, 50)),
        ("borders_then", "365-1991-12-21", "Russia (Soviet Union)", 1, {"gw": 365, "entity": "RUS", "from": "1991-12-21", "to": "", "cap": "Moscow"}, "RUS", _sq(40, 50)),
        ("borders_then", "681-1945-01-01", "Aden", 1, {"gw": 681, "entity": "", "from": "1945-01-01", "to": "1962-12-31", "cap": ""}, "", _sq(44, 12, 2, 2)),
        ("sea_ice", "N-202408", "Sea ice Aug 2024", 1, {"hemi": "N", "month": "2024-08"}, "", _sq(0, 75)),
        ("sea_ice", "N-202409", "Sea ice Sep 2024", 1, {"hemi": "N", "month": "2024-09"}, "", _sq(0, 80)),
        ("sea_ice", "S-202407", "Sea ice Jul 2024", 1, {"hemi": "S", "month": "2024-07"}, "", _sq(0, -70)),
        ("sea_ice_median", "N-09", "Middle ice edge Sep 1981-2010", 1, {"hemi": "N", "mm": 9}, "",
         {"type": "MultiLineString", "coordinates": [[[0, 75], [90, 75]]]}),
    ]
    con.executemany("INSERT INTO geo_features VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?, 'x', 'v1')",
                    [(*g[:4], json.dumps(g[4]), g[5], json.dumps(g[6])) for g in geo])
    con.close()
    core.warehouse = Warehouse(str(db))
    mapmonth._BORDERS.clear()
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    mapmonth._BORDERS.clear()


def test_borders_of_the_month(client):
    got = client.get("/api/v1/map/borders", params={"month": "1960-06"}).json()
    shapes = [f for f in got["features"] if f["properties"].get("kind") != "label"]
    assert {f["properties"]["id"] for f in shapes} == {"365-1945-08-27", "681-1945-01-01"}
    assert {f["properties"]["entity"] for f in shapes} == {"SUN", ""}
    labels = [f for f in got["features"] if f["properties"].get("kind") == "label"]
    assert len(labels) == len(shapes) and all(f["geometry"]["type"] == "Point" for f in labels)
    later = client.get("/api/v1/map/borders", params={"month": "2024-03"}).json()
    assert [f["properties"]["entity"] for f in later["features"] if f["properties"].get("kind") != "label"] == ["RUS"]  # open-ended after 2019
    assert "2019" in later["note"]


def test_blocs_on_the_month(client):
    b = client.get("/api/v1/map/blocs", params={"groups": "anzus,warsaw-pact,csto", "month": "1990-01"}).json()
    by = {x["id"]: x for x in b["blocs"]}
    anzus = {m["id"]: m for m in by["anzus"]["members"]}
    assert set(anzus) == {"AUS", "NZL", "USA"} and anzus["NZL"]["status"] == "suspended" and "1986" in anzus["NZL"]["note"]
    assert {m["id"] for m in by["warsaw-pact"]["members"]} >= {"SUN", "POL", "DDR"} and by["warsaw-pact"]["exists"]
    assert by["csto"]["members"] == [] and not by["csto"]["exists"]  # not founded yet
    later = client.get("/api/v1/map/blocs", params={"groups": "csto,antarctic-treaty", "month": "2025-01"}).json()
    by = {x["id"]: x for x in later["blocs"]}
    csto = {m["id"]: m["status"] for m in by["csto"]["members"]}
    assert csto["ARM"] == "suspended" and csto["RUS"] == "in" and "UZB" not in csto
    at = {m["id"]: m["status"] for m in by["antarctic-treaty"]["members"]}
    assert at["NZL"] == "stronger" and "in" in at.values()
    assert any(o["id"] == "nato" for o in later["offered"])


def test_sea_ice_month_with_fallback(client):
    got = client.get("/api/v1/map/sea-ice", params={"month": "2024-09"}).json()
    ids = {f["properties"]["id"] for f in got["features"]}
    assert ids == {"N-202409", "S-202407", "N-09"}  # the south's newest within three months
    assert got["shown"] == {"N": "2024-09", "S": "2024-07"} and got["newest"] == "2024-09"
    none = client.get("/api/v1/map/sea-ice", params={"month": "2020-01"}).json()
    assert none["features"] == []


def test_arctic_routes(client):
    got = client.get("/api/v1/map/arctic-routes").json()
    assert {f["properties"]["id"] for f in got["features"]} == {"nsr", "nwp", "transpolar"}
    assert all(f["properties"]["open"] for f in got["features"])
