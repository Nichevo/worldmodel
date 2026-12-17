"""Castles and historic places: map points and outlines by window, zoom and fame, one place's
card with both years and whether it can be visited, and photos from Commons (network replaced)."""

import json
import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, heritage, main
from worldmodel_api.warehouse import SAMPLE, Warehouse

SQ = lambda lon, lat, d: {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}  # noqa: E731
PT = lambda lon, lat: {"type": "Point", "coordinates": [lon, lat]}  # noqa: E731


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    rows = [
        ("historic_places", "Q1759455", "Larnach Castle", 2,
         {"kind": "castle", "built": 1874, "built_how": "inception", "state": "standing", "nz": "2190", "links": 13,
          "img": "Larnach Castle and fountain.jpg", "cat": "Larnach Castle", "site": "https://www.larnachcastle.co.nz/",
          "osm": "w288613442", "wiki": "https://en.wikipedia.org/wiki/Larnach_Castle", "desig": ["Heritage New Zealand Category 1"]},
         "NZL", PT(170.62721, -45.86166)),
        ("historic_places", "Q71279", "Malbork Castle", 1, {"kind": "castle", "built": 1270, "state": "standing", "links": 58}, "POL",
         PT(19.03, 54.04)),
        ("historic_places", "Q900001", "Old Ruin Castle", 3, {"kind": "castle", "built": 1150, "state": "ruin", "ruin_y": 1648, "links": 4},
         "DEU", PT(8.5, 49.4)),
        ("historic_places", "Q900005", "Undated Fort", 3, {"kind": "fort", "state": "standing", "links": 3, "osm": "w5"}, "NZL", PT(174.8, -41.3)),
        ("historic_places", "Q900006", "Little Known", 3, {"kind": "castle", "state": "standing", "links": 1}, "FRA", PT(2.0, 48.0)),
        ("historic_places", "Q900101", "Liangxiang Duobao Pagoda", 3,
         {"kind": "temple", "built": 916, "built_how": "start of the era it is listed under", "state": "standing", "links": 0,
          "list": "cn_national", "code": "7-0703-3-001", "zh": "良乡多宝佛塔", "era": "辽", "era_en": "Liao",
          "list_kind": "ancient building"}, "CHN", PT(116.14, 39.73)),
        ("historic_outlines", "w288613442", "Larnach Castle", 2,
         {"kind": "house", "wd": "Q1759455", "start": 1871, "start_text": "1871", "hours": "Mo-Su 09:00-17:00", "charge": "37 USD/adult",
          "tourism": "attraction", "osm": "way/288613442", "nz": "2190"}, "", SQ(170.6268, -45.8620, 0.0004)),
        ("historic_outlines", "w5", "Undated Fort", 2, {"kind": "fort", "wd": "Q900005", "start": 1846, "osm": "way/5"}, "", SQ(174.8, -41.3, 0.001)),
        ("historic_outlines", "w111", "Ōtātara Pā", 1, {"kind": "pa", "access": "yes", "fee": "no", "osm": "way/111"}, "",
         SQ(176.85, -39.54, 0.004)),
        ("historic_outlines", "n5", "Old St Paul's", 9, {"kind": "building", "wd": "Q404", "hours": "Mo-Su 09:30-17:00"}, "", PT(174.78, -41.28)),
    ]

    def box(g):
        c = g["coordinates"]
        pts = [c] if g["type"] == "Point" else c[0]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    con.executemany("INSERT INTO geo_features VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'historic_places', 'v1')",
                    [(r[0], r[1], r[2], r[3], json.dumps(r[4]), r[5], *box(r[6]), json.dumps(r[6])) for r in rows])
    con.close()
    core.warehouse = Warehouse(str(db))
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))


def test_places_by_zoom_and_fame(client):
    world = client.get("/api/v1/geo/historic_places", params={"zoom": 2}).json()
    assert [f["properties"]["id"] for f in world["features"]] == ["Q71279"]  # zoomed out: the best known only
    near = client.get("/api/v1/geo/historic_places", params={"zoom": 6}).json()
    ids = [f["properties"]["id"] for f in near["features"]]
    assert "Q900006" not in ids  # one Wikipedia: under the 3 asked for in Settings
    assert set(ids) == {"Q71279", "Q1759455", "Q900001", "Q900005", "Q900101"}  # China's list: shown whatever its Wikipedias
    by = {f["properties"]["id"]: f["properties"] for f in near["features"]}
    assert by["Q900005"]["built"] == 1846 and by["Q900005"]["built_from"] == "osm"  # Wikidata has no year: OpenStreetMap's
    assert by["Q1759455"]["built"] == 1874 and "built_from" not in by["Q1759455"]
    assert by["Q900001"]["ruin_y"] == 1648 and by["Q900001"]["state"] == "ruin"
    assert by["Q900101"]["built"] == 916 and by["Q900101"]["built_from"] == "era" and by["Q900101"]["kind"] == "temple"
    nz = client.get("/api/v1/geo/historic_places", params={"west": 176, "south": -40, "east": 177, "north": -39, "zoom": 12}).json()
    otatara = [f for f in nz["features"] if f["properties"].get("osm_only")]
    assert [f["properties"]["name"] for f in otatara] == ["Ōtātara Pā"] and otatara[0]["properties"]["kind"] == "pa"


def test_dated_places_kept_first_when_capped(monkeypatch):
    # A past year's map shows only places with a known building year, so with more in view than LIMIT
    # those must not be the ones cut: within a rank, dated (Wikidata or OpenStreetMap year) come first.
    con = duckdb.connect()
    con.execute("CREATE TABLE geo_features (layer_id TEXT, feature_id TEXT, name TEXT, rank INTEGER, props TEXT, geojson TEXT, "
                "west DOUBLE, south DOUBLE, east DOUBLE, north DOUBLE)")
    places = [("Q1", {"kind": "building", "state": "standing", "links": 50, "nz": "1"}),  # famous but no year anywhere
              ("Q2", {"kind": "fort", "state": "standing", "links": 3, "built": 1840}),
              ("Q3", {"kind": "pa", "state": "standing", "links": 3, "nz": "3"})]  # year only from OpenStreetMap
    for fid, p in places:
        con.execute("INSERT INTO geo_features VALUES ('historic_places', ?, ?, 3, ?, ?, 174, -41, 174, -41)",
                    [fid, fid, json.dumps(p), json.dumps(PT(174, -41))])
    con.execute("INSERT INTO geo_features VALUES ('historic_outlines', 'w3', 'Q3', 2, ?, ?, 174, -41, 174, -41)",
                [json.dumps({"wd": "Q3", "start": 1820}), json.dumps(PT(174, -41))])

    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    monkeypatch.setattr(heritage, "LIMIT", 2)
    got = heritage.places(q, 170, -45, 178, -38, zoom=6, min_links=3)
    assert {f["properties"]["id"] for f in got["features"]} == {"Q2", "Q3"}
    monkeypatch.setattr(heritage, "LIMIT", 5)
    got = heritage.places(q, 170, -45, 178, -38, zoom=6, min_links=3)
    assert [f["properties"]["id"] for f in got["features"]][-1] == "Q1"  # the undated still come, last


def test_outlines(client):
    assert client.get("/api/v1/geo/historic_outlines", params={"zoom": 8}).json()["features"] == []  # not until zoomed in
    got = client.get("/api/v1/geo/historic_outlines", params={"west": 170, "south": -46, "east": 171, "north": -45, "zoom": 14}).json()
    assert len(got["features"]) == 1
    p = got["features"][0]["properties"]
    assert p["id"] == "Q1759455" and p["outline"] == "w288613442" and p["built"] == 1874 and p["kind"] == "castle"


def test_card(client):
    c = client.get("/api/v1/heritage/place/Q1759455").json()
    assert c["name"] == "Larnach Castle" and c["kind_word"] == "Castle" and c["state"] == "standing"
    assert [(b["year"], b["source"]) for b in c["built"]] == [(1874, "Wikidata"), (1871, "OpenStreetMap")]
    assert c["visit"]["label"] == "Open to visit" and ("Opening hours", "Mo-Su 09:00-17:00") in [tuple(d) for d in c["visit"]["details"]]
    labels = [l["label"] for l in c["links"]]
    assert "Heritage NZ list entry" in labels and "Directions" in labels and c["has_outline"]
    pa = client.get("/api/v1/heritage/place/w111").json()
    assert pa["name"] == "Ōtātara Pā" and pa["visit"]["label"] == "Free to walk round"
    assert client.get("/api/v1/heritage/place/Q404404").status_code == 404


def test_visit_rules():
    assert heritage.visit({})["label"] == "Not known"
    assert heritage.visit({"access": "private", "hours": "Mo 9-5"})["label"] == "Private, see from outside"
    assert heritage.visit({"tourism": "attraction"}, state="gone")["label"] == "Gone: nothing to visit"
    assert heritage.visit({"fee": "yes"})["details"] == [("Entry", "A fee is charged")]


def test_taken():
    assert heritage.taken("Taken on 2 December 2014, 16:34:39") == (2014, "2014-12-02")
    assert heritage.taken("04.09.2007") == (2007, "2007-09-04")
    assert heritage.taken("2001-04") == (2001, "2001-04")
    assert heritage.taken("2014-12-02 16:34:39") == (2014, "2014-12-02")
    assert heritage.taken("circa 1880s") == (1880, "1880") and heritage.taken("unknown") == (None, None)


def test_photos(client, monkeypatch):
    asked = []

    def fake(params):
        asked.append(params)
        return {"1": {"title": "File:Larnach Castle and fountain.jpg", "imageinfo": [{"thumburl": "https://t/1.jpg", "descriptionurl": "https://c/1",
                      "timestamp": "2010-01-01T00:00:00Z", "extmetadata": {"DateTimeOriginal": {"value": "2009-03-01"},
                      "Artist": {"value": "<a href='x'>Someone</a>"}, "LicenseShortName": {"value": "CC BY-SA 3.0"}}}]},
                "2": {"title": "File:Castle Larnach View West.jpg", "imageinfo": [{"thumburl": "https://t/2.jpg",
                      "extmetadata": {"DateTimeOriginal": {"value": "2001-04"}}}]},
                "3": {"title": "File:Map.svg", "imageinfo": [{"thumburl": "https://t/3.png", "extmetadata": {}}]},
                "4": {"title": "File:Undated.jpg", "imageinfo": [{"thumburl": "https://t/4.jpg", "extmetadata": {}}]}}

    monkeypatch.setattr(heritage, "_ask_commons", fake)
    got = client.get("/api/v1/heritage/photos/Q1759455").json()
    assert [p["file"] for p in got["photos"]] == ["Castle Larnach View West.jpg", "Larnach Castle and fountain.jpg", "Undated.jpg"]
    assert got["then"]["year"] == 2001 and got["now"]["year"] == 2009 and got["main"]["file"] == "Larnach Castle and fountain.jpg"
    assert got["photos"][1]["by"] == "Someone" and len(asked) == 1  # the main photo is in the category: one ask
    again = client.get("/api/v1/heritage/photos/Q1759455").json()
    assert again["count"] == 3 and len(asked) == 1  # kept


def test_osm_full_geometry():
    body = {"elements": [{"type": "node", "id": 1, "lat": 0, "lon": 0}, {"type": "node", "id": 2, "lat": 0, "lon": 1},
                         {"type": "node", "id": 3, "lat": 1, "lon": 1}, {"type": "way", "id": 9, "nodes": [1, 2, 3, 1]}]}
    assert heritage.osm_full_geometry(body, "way", 9) == {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
    assert heritage.osm_full_geometry(body, "way", 8) is None


def test_china_list_card(client):
    p = client.get("/api/v1/heritage/place/Q900101").json()
    assert p["kind_word"] == "Temple, pagoda or shrine" and p["zh"] == "良乡多宝佛塔" and p["list_code"] == "7-0703-3-001"
    assert p["built"] == [{"year": 916, "source": "China's national list, estimated", "how": "start of the era it is listed under",
                           "text": "Liao (辽)"}]
    assert p["desig"] == ["China: Major Historical and Cultural Site Protected at the National Level"] and p["era_en"] == "Liao"
