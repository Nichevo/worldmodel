"""History here (the main map's history mode): states, weapons, castles standing and to visit,
faith, people and events for a map view and a year, against a copy of the sample warehouse
(which has the borders) with places, events and long-run figures added."""

import json
import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, history_here, main
from worldmodel_api.warehouse import SAMPLE, Warehouse

PT = lambda lon, lat: {"type": "Point", "coordinates": [lon, lat]}  # noqa: E731
SQ = lambda lon, lat, d: {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}  # noqa: E731


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    places = [
        ("historic_places", "Q71279", "Malbork Castle", 1,
         {"kind": "castle", "built": 1274, "state": "standing", "links": 58, "img": "Malbork castle.jpg",
          "wiki": "https://en.wikipedia.org/wiki/Malbork_Castle"}, "POL", PT(19.03, 54.04)),
        ("historic_places", "Q900001", "Old Ruin Castle", 3, {"kind": "castle", "built": 1150, "state": "ruin", "ruin_y": 1648, "links": 9},
         "DEU", PT(8.5, 49.4)),
        ("historic_places", "Q900002", "Gone Fort", 3, {"kind": "fort", "built": 1300, "state": "gone", "gone_y": 1800, "links": 9},
         "DEU", PT(9.5, 50.4)),
        ("historic_places", "Q900003", "Later Palace", 2, {"kind": "palace", "built": 1700, "state": "standing", "links": 30}, "FRA", PT(2.1, 48.8)),
        ("historic_places", "Q900004", "Ōtātara Pā", 2, {"kind": "pa", "built": 1400, "state": "ruin", "ruin_y": 9998, "links": 2, "nz": "7000"},
         "NZL", PT(176.87, -39.53)),
        ("historic_outlines", "w1", "Malbork Castle", 1,
         {"kind": "castle", "wd": "Q71279", "hours": "Tu-Su 09:00-17:00", "charge": "60 PLN", "tourism": "attraction"}, "", SQ(19.02, 54.03, 0.01)),
    ]

    def box(g):
        c = g["coordinates"]
        pts = [c] if g["type"] == "Point" else c[0]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    con.executemany("INSERT INTO geo_features VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'historic_places', 'v1')",
                    [(r[0], r[1], r[2], r[3], json.dumps(r[4]), r[5], *box(r[6]), json.dumps(r[6])) for r in places])
    con.execute("DELETE FROM history_events")
    con.executemany("INSERT INTO history_events VALUES (?, ?, ?, ?, NULL, NULL, NULL, ?, ?, NULL, ?, ?, ?, NULL, NULL, ?, ?, ?, 'v1')", [
        ("wd:Q1", "battle", "Battle of Grunwald", 1410, 53.49, 20.09, "POL", "europe", None, 60, "u", "wikidata_history"),
        ("wd:Q2", "battle", "Far battle", 1700, 53.0, 20.0, None, "europe", None, 60, "u", "wikidata_history"),
        ("wd:Q3", "war", "Imjin War", 1592, 37.5, 127.0, "KOR", "east_asia", None, 40, "u", "wikidata_history"),
    ])
    con.executemany("INSERT INTO long_series VALUES (?, ?, ?, ?, 'owid_longrun', 'v1')", [
        ("POL", "population", 1000, 1.2e6), ("POL", "population", 1500, 4e6), ("POL", "population", 2020, 3.8e7),
        ("DEU", "population", 1000, 3.5e6), ("DEU", "population", 2020, 8.3e7),
    ])
    con.close()
    core.warehouse = Warehouse(str(db))
    core._lh_cache.clear()
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    core._lh_cache.clear()


def test_central_europe_in_1410(client):
    r = client.get("/api/v1/long/here", params={"bbox": "0,40,30,60", "year": 1410, "window": 25}).json()
    assert r["region"] == "europe" and r["era"]["name"] == "High and late Middle Ages"
    assert r["states"] and r["states"][0]["area_km2"] >= r["states"][-1]["area_km2"]
    assert all(s["from"] is None or s["from"] <= 1410 for s in r["states"])
    p = r["places"]
    assert p["loaded"] and p["standing"] == 3 and p["ruins"] == 0  # not the later palace
    assert [b["name"] for b in p["best"]][0] == "Malbork Castle" and p["best"][0]["img"].startswith("https://commons.wikimedia.org/")
    # Still there today: Malbork (open, with hours) and the old castle (a ruin now), not the demolished fort.
    names = [v["name"] for v in p["visit"]]
    assert names[0] == "Malbork Castle" and p["visit"][0]["visit"]["tone"] == "ok" and "Gone Fort" not in names
    assert "Old Ruin Castle" in names
    assert [e["title"] for e in r["events"]] == ["Battle of Grunwald"]
    assert r["weapons"]["newest"] and all(w["year"] <= 1410 or w["here"] for w in r["weapons"]["newest"])
    assert r["faith"]["shares"] is None and r["faith"]["from"] == 1945


def test_places_over_the_centuries_and_ruins(client):
    r = client.get("/api/v1/long/here", params={"bbox": "0,40,30,60", "year": 1750}).json()
    p = r["places"]
    assert p["ruins"] == 1 and p["kinds"]["ruin"] == 1 and p["kinds"]["palace"] == 1  # the fort went in 1800, still up
    assert p["centuries"] and p["centuries"][-1]["from"] <= 2000


def test_aotearoa_region_and_story(client):
    r = client.get("/api/v1/long/here", params={"bbox": "166,-47,179,-34", "year": 1830}).json()
    assert r["region"] == "aotearoa" and r["era"]["name"] == "Contact and the Musket Wars"
    assert r["more"]["aotearoa"] and r["more"]["aotearoa"]["events"]
    assert r["weapons"]["estimate"]["level"] == 5  # muskets from 1815 (Pacific estimate)
    # A ruin today with no year is still standing then, and still there to visit.
    assert r["places"]["standing"] == 1 and r["places"]["visit"][0]["nz"].endswith("/7000/")


def test_wide_view_and_bad_box(client):
    r = client.get("/api/v1/long/here", params={"bbox": "-180,-80,180,80", "year": 1500}).json()
    assert r["wide"] and r["region"] == "world"
    assert client.get("/api/v1/long/here", params={"bbox": "x", "year": 1500}).status_code == 422


def test_region_lookup():
    assert history_here.region_at(174.8, -41.3) == "aotearoa"
    assert history_here.region_at(116.4, 39.9) == "east_asia"
    assert history_here.region_at(0, 0, wide=True) == "world"
