"""The Details page behind every map layer: by country, by group, sizes and categories, items
and a country's own counts, against a copy of the sample warehouse with a few hospitals and a
cable added. The live layers are tested with their fetch replaced."""

import json
import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import layer_details, main
from worldmodel_api.warehouse import SAMPLE, Warehouse
from worldmodel_api import core
from worldmodel_api.routes import maps as maps_routes


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    hospitals = [("Q1", "Auckland City Hospital", "NZL", 1100), ("Q2", "Christchurch Hospital", "NZL", 650),
                 ("Q3", "Small Clinic", "NZL", None), ("Q4", "Royal Brisbane", "AUS", 929)]
    con.executemany("INSERT INTO layer_items VALUES ('hospitals', ?, ?, ?, -37, 175, ?, NULL, NULL, '{}', false, 'wikidata_places', 'v1')",
                    hospitals)
    quakes = [("q1", "M 7.8 - Kaikoura", 7.8, "2016-11-13"), ("q2", "M 3.4 - Wellington", 3.4, "2024-06-02"),
              ("q3", "M 5.1 - Taupo", 5.1, "2025-03-01")]
    con.executemany("INSERT INTO layer_items VALUES ('earthquakes', ?, ?, 'NZL', -41, 174, ?, NULL, NULL, ?, true, 'usgs_earthquakes', 'v1')",
                    [(i, n, m, json.dumps({"date": d})) for i, n, m, d in quakes])
    plants = [("p1", "Manapouri", "NZL", -45.5, 167.3, 850, "Hydro"), ("p2", "Huntly", "NZL", -37.5, 175.1, 953, "Coal"),
              ("p3", "Wairakei", "NZL", -38.6, 176.1, 161, "Geothermal"), ("p4", "Taveuni", "FJI", -16.8, -179.9, 1, "Solar"),
              ("p5", "Eraring", "AUS", -33.1, 151.5, 2880, "Coal")]
    con.executemany("INSERT INTO layer_items VALUES ('power_plants', ?, ?, ?, ?, ?, ?, ?, NULL, '{}', false, 'wri_gppd', 'v1')", plants)
    con.execute("""INSERT INTO geo_features VALUES ('cables', 'scn', 'Southern Cross NEXT', 1, ?, 'AUS,NZL,USA',
                   151.2, -33.9, 178.4, -18.1, '{"type":"LineString","coordinates":[[151.2,-33.9],[178.4,-18.1]]}', 'x', 'v1')""",
                [json.dumps({"length": "15,840 km", "owners": ["Spark", "Telstra"], "rfs": 2022})])
    con.execute("""INSERT INTO geo_features VALUES ('power_sites', 'w11', 'Huntly', 2, '{"fuel": "Coal", "mw": 953}', 'NZL',
                   175.1, -37.6, 175.2, -37.5, '{"type":"Polygon","coordinates":[]}', 'osm_power_sites', 'v1')""")
    con.execute("""INSERT INTO geo_features VALUES ('pop_grid', '3:174.0:-41.0', '', 3, '{"people": 12000}', '',
                   174.0, -41.0, 174.0, -41.0, '{"type":"Point","coordinates":[174.0,-41.0]}', 'ghsl_pop', 'v1')""")
    con.execute("""INSERT INTO history_events (event_id, kind, title, year, lat, lon, deaths, size, source_id, vintage)
                   VALUES ('h1', 'earthquake', 'Wairarapa earthquake', 1855, -41.3, 175.2, 9, 8.2, 'noaa_hazel', 'v1')""")
    con.close()
    layer_details._cache.clear()
    core.warehouse = Warehouse(str(db))
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    layer_details._cache.clear()


def test_by_country_with_sizes_and_coverage(client):
    got = client.get("/api/v1/layer-details/hospitals").json()
    assert got["totals"]["count"] == 4 and got["totals"]["with_size"] == 3
    assert got["layer"]["size"]["label"] == "Beds"
    nz = next(r for r in got["countries"] if r["entity_id"] == "NZL")
    assert nz["count"] == 3 and nz["size_total"] == 1750 and nz["with_size"] == 2
    assert nz["largest"] == {"name": "Auckland City Hospital", "size": 1100}
    assert nz["per_m"] is None or nz["per_m"] > 0
    assert len(nz["official"]) == 3  # national count, WHO density, World Bank beds (where the sample has them)
    bands = {b["label"]: b["count"] for b in got["sizes"]}
    assert bands["500 to 1,000"] == 2 and bands["no beds given"] == 1


def test_groups_add_up_their_members(client):
    got = client.get("/api/v1/layer-details/hospitals").json()
    oceania = [g for g in got["groups"] if {"NZL", "AUS"} <= set(_members(g["entity_id"]))]
    if oceania:
        assert oceania[0]["count"] >= 4


def _members(group):
    con = core.warehouse.cursor()
    return [r[0] for r in con.execute("SELECT member_id FROM memberships WHERE group_id = ?", [group]).fetchall()]


def test_items_biggest_first_and_by_country(client):
    got = client.get("/api/v1/layer-details/hospitals/items", params={"country": "NZL"}).json()
    assert got["total"] == 3
    assert [r["name"] for r in got["rows"]] == ["Auckland City Hospital", "Christchurch Hospital", "Small Clinic"]
    named = client.get("/api/v1/layer-details/hospitals/items", params={"q": "royal"}).json()
    assert named["rows"][0]["country_names"] == ["Australia"]


def test_lines_count_for_every_country_they_touch(client):
    got = client.get("/api/v1/layer-details/cables").json()
    assert {r["entity_id"] for r in got["countries"]} == {"AUS", "NZL", "USA"}
    assert got["totals"]["count"] == 1 and got["totals"]["size_total"] == 15840
    rows = client.get("/api/v1/layer-details/cables/items").json()["rows"]
    assert rows[0]["countries"] == ["AUS", "NZL", "USA"] and rows[0]["fields"]["owners"] == "Spark, Telstra"


def test_sample_layers_and_the_country_card(client):
    over = {r["id"]: r for r in client.get("/api/v1/layer-details").json()}
    assert over["airports"]["count"] > 1000 and over["hospitals"]["count"] == 4
    # what the map's hexagons can add up: the figure's property and how it adds up
    assert over["major_cities"]["size_of"] == {"prop": "population", "label": "People", "unit": "people", "decimals": 0, "total": "sum"}
    assert over["earthquakes"]["size_of"]["total"] == "max" and over["airports"]["size_of"] is None
    card = {r["layer_id"]: r for r in client.get("/api/v1/layer-details/country/NZL").json()}
    assert card["hospitals"]["count"] == 3 and card["hospitals"]["rank"] == 1
    assert card["hospitals"]["size"]["value"] == 1750
    cats = client.get("/api/v1/layer-details/airports").json()["categories"]
    assert {c["label"] for c in cats} >= {"large", "medium"}


def test_live_layers_are_counted_when_opened(client, monkeypatch):
    fires = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [150, -33]}, "properties": {"frp": 40, "country": "AUS"}},
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [151, -33]}, "properties": {"frp": 10, "country": "AUS"}},
    ]}
    monkeypatch.setattr(maps_routes, "_live_layer", lambda layer_id: fires)
    got = client.get("/api/v1/layer-details/fires_now").json()
    assert got["countries"][0]["entity_id"] == "AUS" and got["countries"][0]["count"] == 2
    assert got["totals"]["size_total"] == 50


def test_layers_that_cannot_be_counted_say_why(client):
    r = client.get("/api/v1/layer-details/live_planes")
    assert r.status_code == 404 and "area in view" in r.json()["detail"]


def test_coverage_grades_every_country(client):
    got = client.get("/api/v1/layer-details/hospitals/coverage").json()
    assert {r["entity_id"] for r in got["countries"]} >= {"NZL", "AUS"}
    for r in got["countries"]:
        assert r["grade"] in ("good", "part", "thin", "unknown")
        if r["coverage"] is not None:
            assert r["official"] and r["basis"]
    assert sum(got["grades"].values()) == len(got["countries"])


def test_blank_spots_are_big_towns_with_nothing_near(client):
    got = client.get("/api/v1/layer-details/hospitals/gaps", params={"country": "NZL"}).json()
    assert got["km"] == 25 and got["people"] == 100_000
    for t in got["towns"]:
        assert t["entity_id"] == "NZL" and t["population"] >= 100_000
        assert t["nearest_km"] is None or t["nearest_km"] > 25
    assert client.get("/api/v1/layer-details/nope/gaps").status_code == 404



def test_hospitals_by_list_and_kind(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    for n, (found, tier) in enumerate([("Wikidata + OpenStreetMap", "hospital"), ("OpenStreetMap", "unsure"), ("Overture", "clinic")]):
        con.execute("INSERT INTO layer_items VALUES ('hospitals', ?, ?, 'NZL', -37, 175, NULL, ?, NULL, ?, false, 'wikidata_places', 'v1')",
                    [f"h{n}", f"H{n}", found, json.dumps({"tier": tier})])
    con.close()
    layer_details._cache.clear()
    core.warehouse = Warehouse(str(db))
    try:
        rows = {r["list"]: r for r in TestClient(main.app).get("/api/v1/layer-details/hospitals").json()["by_list"]}
    finally:
        core.warehouse = Warehouse(str(SAMPLE))
        layer_details._cache.clear()
    assert rows["OpenStreetMap"] == {"list": "OpenStreetMap", "count": 2, "only": 1, "hospital": 1, "unsure": 1, "clinic": 0}
    assert rows["All lists"]["count"] == 3 and rows["All lists"]["clinic"] == 1


def test_items_newest_first_with_a_smallest_size_and_dates(client):
    url = "/api/v1/layer-details/earthquakes/items"
    got = client.get(url, params={"country": "NZL", "sort": "date"}).json()
    assert [r["item_id"] for r in got["rows"]] == ["q3", "q2", "q1"] and got["rows"][0]["fields"]["date"] == "2025-03-01"
    assert [r["item_id"] for r in client.get(url, params={"country": "NZL"}).json()["rows"]] == ["q1", "q3", "q2"]
    assert client.get(url, params={"country": "NZL", "min_size": 5}).json()["total"] == 2
    got = client.get(url, params={"country": "NZL", "date_from": "2024-01-01", "date_to": "2024-12-31"}).json()
    assert [r["item_id"] for r in got["rows"]] == ["q2"]


def test_items_in_a_map_view_by_fuel(client):
    """The map panel's Power plants table: only plants in the view (across the date line too), a fuel
    picked, and the key of fuels in view with their capacity."""
    url = "/api/v1/layer-details/power_plants/items"
    got = client.get(url, params={"box": "165,-48,180,-34"}).json()
    assert [r["name"] for r in got["rows"]] == ["Huntly", "Manapouri", "Wairakei"]
    assert got["categories"][0] == {"category": "Coal", "count": 1, "size": 953}
    over = client.get(url, params={"box": "165,-48,190,-10"}).json()  # past 180: Fiji too
    assert "Taveuni" in [r["name"] for r in over["rows"]]
    coal = client.get(url, params={"box": "165,-48,180,-34", "category": "Coal,Hydro"}).json()
    assert [r["name"] for r in coal["rows"]] == ["Huntly", "Manapouri"] and len(coal["categories"]) == 3


def test_power_sites_status(client, tmp_path):
    """The power plant grounds status: nothing read, then part read, then a busy refresh."""
    got = client.get("/api/v1/power-sites/status").json()
    assert got["state"] == "not_started" and got["outlines"] == 1 and got["switched_on"]
    raw = tmp_path / "raw" / "osm_power_sites" / "2026-11-29" / "20261129T0900Z"
    raw.mkdir(parents=True)
    (raw / "progress.json").write_text(json.dumps({"square_deg": 10, "squares": 504, "read": 51, "last_read": "2026-11-29",
                                                    "areas": {"New Zealand": {"read": 4, "of": 4}}}))
    got = client.get("/api/v1/power-sites/status").json()
    assert got["state"] == "working" and got["progress"]["read"] == 51 and got["outlines"] == 1
    assert got["by_fuel"] == [{"fuel": "Coal", "n": 1}]
    from worldmodel_contract import local
    local.refresh_log_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    local.refresh_log_path(tmp_path).write_text(json.dumps({"started_at": "2026-11-29T08:00:00+00:00", "status": "ok", "sources": [
        {"source_id": "osm_power_sites", "status": "error", "error": "osm_power_sites: nothing read this time (the Overpass servers were all busy)"}]}) + "\n")
    got = client.get("/api/v1/power-sites/status").json()
    assert got["state"] == "stuck" and "busy" in got["say"] and got["tries"][0]["status"] == "error"


def test_dot_card_power_plant_in_its_country(client):
    got = client.get("/api/v1/map/card/power_plants", params={"lat": -37.5, "lon": 175.1, "name": "Huntly"}).json()
    assert got["found"] and got["name"] == "Huntly" and got["country"]["id"] == "NZL"
    c = got["in_country"]
    assert c["count"] == 3 and c["size_rank"] == 1 and c["size_of"] == 3
    assert c["size_share"] == round(100 * 953 / (850 + 953 + 161), 1)
    mix = c["mix"]
    assert mix["by"] == "MW" and mix["rows"][0]["name"] == "Coal" and mix["rows"][0]["mine"]
    assert got["grid_now"] == "NZL"
    assert client.get("/api/v1/map/card/power_plants", params={"lat": 0, "lon": 0}).json()["found"] is False


def test_dot_card_quake_people_history_and_since(client):
    got = client.get("/api/v1/map/card/earthquakes", params={"lat": -41, "lon": 174, "name": "M 7.8 - Kaikoura"}).json()
    h = got["hazard"]
    assert got["name"] == "M 7.8 - Kaikoura"
    assert h["people"]["count"] == [12000, 12000]
    assert h["since"]["count"] == 2 and h["since"]["biggest"]["size"] == 5.1
    assert h["big_near"]["count"] == 1
    assert h["history"]["count"] == 1 and h["history"]["worst"][0]["year"] == 1855
    assert "in_country" not in got


def test_fire_counts_kept_a_day_at_a_time(client):
    from worldmodel_api import hazards
    hazards.keep_fire_counts({"AUS": 10}, "2026-01-01")
    hazards.keep_fire_counts({"AUS": 12, "NZL": 1}, "2026-01-01")
    hazards.keep_fire_counts({"AUS": 3}, "2026-01-02")
    assert hazards.fire_counts() == {"2026-01-01": {"AUS": 12, "NZL": 1}, "2026-01-02": {"AUS": 3}}


def test_cable_card_says_what_is_left_if_cut(client):
    got = client.get("/api/v1/geo/cables/scn").json()
    assert {r["id"] for r in got["cut"]} == {"AUS", "NZL", "USA"} and all(r["left"] == 0 for r in got["cut"])


def test_fire_card_week_against_a_year_before():
    from datetime import date, timedelta

    from worldmodel_api import dot_card
    last = date(2027, 2, 10)
    kept = {(last - timedelta(days=n)).isoformat(): {"AUS": 5} for n in range(7)}
    kept |= {(last - timedelta(days=365 + n)).isoformat(): {"AUS": 2} for n in range(7)}
    me = {"lat": -30.0, "lon": 140.0, "entity_id": "AUS"}
    week = {"countries": {"BRA": 900, "AUS": 300}}
    got = dot_card._fire_extra(lambda sql, p=None: [], me, week, kept)
    assert got["week"] == {"count": 300, "rank": 2, "of": 2}
    assert got["kept"]["this_week"] == 35 and got["kept"]["year_before"] == 14
    assert dot_card._fire_extra(lambda sql, p=None: [], me, None, {"2027-02-10": {"AUS": 5}})["kept"]["year_before"] is None
