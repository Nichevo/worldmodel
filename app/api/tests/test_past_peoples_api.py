"""Peoples and cultures, old trade routes and war campaigns, against a copy of the sample warehouse with
a few states and peoples added."""

import json
import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main, past_peoples
from worldmodel_api.routes import history
from worldmodel_api.warehouse import SAMPLE, Warehouse


def _box(w, s, e, n):
    return json.dumps({"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]})


def _clear():
    core._lh_cache.clear()
    history._peoples_years.clear()
    past_peoples._index.clear()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    con.execute("DELETE FROM geo_features WHERE layer_id = 'past_peoples'")
    con.execute("DELETE FROM polities")

    def add(table, **v):
        con.execute(f"INSERT INTO {table} ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", list(v.values()))

    def people(key, name, frm, to, box, kind="people"):
        add("geo_features", layer_id="past_peoples", feature_id=key, name=name, rank=1, props=json.dumps({"from": frm, "to": to, "map": frm, "kind": kind}),
            geojson=_box(*box), source_id="historical_basemaps", vintage="v1")

    def state(key, name, frm, to, box):
        add("polities", polity_key=key, name=name, from_year=frm, to_year=to, composite=False, west=box[0], south=box[1], east=box[2], north=box[3],
            geojson=_box(*box), source_id="cliopatria", vintage="v1")

    people("p1", "Māori", 1300, 1900, (170, -45, 178, -35))
    people("p2", "Gauls", 1300, 1900, (0, 45, 5, 50))
    people("p3", "Comanche", 1700, 1900, (-103, 31, -97, 37))
    state("s1", "British Empire", 1840, 1900, (165, -48, 179, -34))
    state("s2", "Kingdom of Aquitaine", 1200, 1900, (-2, 43, 7, 51))
    state("k1", "Democratic People's Republic of Korea", 1948, 2024, (124, 38, 130, 42))
    state("k2", "Republic of Korea", 1948, 2024, (126, 34, 130, 38))
    con.close()
    core.warehouse = Warehouse(str(db))
    _clear()
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    _clear()


def test_peoples_only_where_no_state_is(client):
    def names(year):
        return {p["name"]: p["faint"] for p in client.get("/api/v1/long/peoples", params={"year": year}).json()["peoples"]}

    assert names(1500) == {"Māori": False}, "Gaul is inside a state, so the state is drawn"
    assert names(1860)["Māori"] is True, "still there under a colony, but faint"
    assert "Comanche" not in names(1800), "the typed-in nation is drawn instead"
    assert names(1950) == {}


def test_people_shapes(client):
    p = client.get("/api/v1/long/peoples", params={"year": 1500}).json()["peoples"][0]
    assert 170 < p["at"][0] < 178 and p["size"] == 80
    got = client.post("/api/v1/long/peoples/shapes", json={"keys": [p["key"], "nope"]}).json()
    assert list(got) == ["p1"] and got["p1"]["type"] == "Polygon"


def test_trade_routes_and_roads(client):
    r = client.get("/api/v1/long/trade-routes").json()
    assert len(r["routes"]) == 13 and r["loaded"]["roman_roads"] is True  # the sample has a few
    main_only = client.get("/api/v1/geo/roman_roads", params={"zoom": 3}).json()["features"]
    every = client.get("/api/v1/geo/roman_roads", params={"zoom": 7}).json()["features"]
    assert 0 < len(main_only) < len(every)


def test_wars_and_front_lines(client):
    from shapely.geometry import shape

    wars = {w["id"]: w for w in client.get("/api/v1/long/campaigns").json()}
    korea = client.get("/api/v1/long/campaigns/korea/lands").json()
    assert len(korea) == len(wars["korea"]["steps"])
    pusan = next(i for i, s in enumerate(wars["korea"]["steps"]) if "Pusan" in s["title"])
    assert shape(korea[pusan]["a"]).area > 5 * shape(korea[pusan]["b"]).area, "the South is squeezed into a corner"
    nz = client.get("/api/v1/long/campaigns/waikato/lands").json()
    south = [shape(s["a"]).area for s in nz]
    assert south == sorted(south, reverse=True), "the front only moves south"
    assert client.get("/api/v1/long/campaigns/second_punic/lands").json() == [None] * len(wars["second_punic"]["steps"])
    assert client.get("/api/v1/long/campaigns/nope/lands").status_code == 404
