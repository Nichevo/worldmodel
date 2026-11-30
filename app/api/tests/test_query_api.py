"""The query builder: plain words read into a query, and queries run against a copy of the sample
warehouse with a few power plants, hospitals, cities and a cable added. The local AI is not asked."""

import json
import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, layer_details, main, querywords
from worldmodel_api.warehouse import SAMPLE, Warehouse

PLANTS = [("p1", "Manapouri", "NZL", -45.5, 167.3, 850, "Hydro", 1971), ("p2", "Huntly", "NZL", -37.55, 175.15, 953, "Coal", 1983),
          ("p3", "Wairakei", "NZL", -38.62, 176.1, 161, "Geothermal", 1958), ("p4", "Eraring", "AUS", -33.06, 151.52, 2880, "Coal", 1982),
          ("p5", "Pembroke", "GBR", 51.68, -4.99, 2180, "Gas", 2012), ("p6", "Southdown", "NZL", -36.92, 174.83, 175, "Gas", 1997),
          ("p7", "Taveuni", "FJI", -16.8, -179.9, 1, "Solar", 2019), ("p8", "Drax", "GBR", 53.74, -0.99, 3906, "Coal", 1974)]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    con.executemany("INSERT INTO layer_items VALUES ('power_plants', ?, ?, ?, ?, ?, ?, ?, NULL, ?, false, 'wri_gppd', 'v1')",
                    [(i, n, c, la, lo, mw, f, json.dumps({"year": y, "owner": "Owner " + n})) for i, n, c, la, lo, mw, f, y in PLANTS])
    con.executemany("INSERT INTO layer_items VALUES ('hospitals', ?, ?, 'NZL', ?, ?, ?, NULL, NULL, '{}', false, 'wikidata_places', 'v1')",
                    [("h1", "Waikato Hospital", -37.8, 175.29, 700), ("h2", "Dunedin Hospital", -45.87, 170.5, 400)])
    con.execute("""CREATE TABLE cities (city_id VARCHAR, name VARCHAR, ascii_name VARCHAR, synonyms VARCHAR, country_id VARCHAR,
                   admin1 VARCHAR, lat DOUBLE, lon DOUBLE, population DOUBLE, capital VARCHAR, feature_code VARCHAR, timezone VARCHAR,
                   elevation DOUBLE, source_id VARCHAR, vintage VARCHAR)""")
    con.executemany("INSERT INTO cities VALUES (?, ?, ?, '', ?, '', ?, ?, ?, ?, 'PPL', '', 0, 'geonames', 'v1')",
                    [("2193733", "Auckland", "Auckland", "NZL", -36.85, 174.76, 1.7e6, ""),
                     ("2179537", "Wellington", "Wellington", "NZL", -41.29, 174.78, 4.2e5, "national"),
                     ("2147714", "Sydney", "Sydney", "AUS", -33.87, 151.21, 5.3e6, "regional")])
    con.execute("""INSERT INTO geo_features VALUES ('cables', 'scn', 'Southern Cross NEXT', 1, ?, 'AUS,NZL,USA',
                   151.2, -33.9, 178.4, -18.1, ?, 'x', 'v1')""",
                [json.dumps({"length": "15,840 km", "rfs": 2022}),
                 json.dumps({"type": "LineString", "coordinates": [[151.2, -33.9], [174.7, -36.8], [178.4, -18.1]]})])
    con.close()
    layer_details._cache.clear()
    querywords._cache.clear()
    core.warehouse = Warehouse(str(db))
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    layer_details._cache.clear()
    querywords._cache.clear()


def parse(client, text):
    r = client.post("/api/v1/query/parse", json={"text": text, "ai": False})
    assert r.status_code == 200, r.text
    return r.json()


def run(client, spec, **kw):
    r = client.post("/api/v1/query/run", json={"spec": spec, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def names(got):
    return [r["name"] for r in got["rows"]]


def test_power_stations_in_three_countries(client):
    p = parse(client, "power stations in NZ, Australia and UK above 500 MW running on gas or coal")
    sp = p["spec"]
    assert sp["list"] == "layer:power_plants" and sp["in"] == ["NZL", "AUS", "GBR"]
    assert {"field": {"f": "category"}, "op": "in", "value": ["Gas", "Coal"]} in sp["where"]
    assert {"field": {"f": "size"}, "op": ">", "value": 500.0} in sp["where"]
    assert p["unused"] == ["running"]
    got = run(client, sp)
    assert names(got) == ["Drax", "Eraring", "Pembroke", "Huntly"]  # biggest first; Fiji and the hydro left out
    assert [c["key"] for c in got["columns"]][:4] == ["name", "country", "category", "size"]
    assert any("2021" in n for n in got["notes"])  # the plant list is old


def test_countries_by_two_figures(client):
    sp = parse(client, "countries with GDP per person above 40k and population over 10 million")["spec"]
    fields = [c["field"]["f"] for c in sp["where"]]
    assert fields == ["ind:gdp_per_capita_usd", "ind:pop_total"]
    assert sp["where"][0]["value"] == 40000 and sp["where"][1]["value"] == 1e7
    got = run(client, sp)
    assert "Australia" in names(got) and "New Zealand" not in names(got)  # NZ has about 5 million people
    assert all(r["ind:pop_total"] > 1e7 and r["ind:gdp_per_capita_usd"] > 40000 for r in got["rows"])
    assert all(r["#y:ind:pop_total"] for r in got["rows"])  # each value carries its year


def test_totals_by_country_and_fuel_with_per_million(client):
    sp = parse(client, "total MW of power plants by country and fuel in NZ, Australia and UK, per million people")["spec"]
    assert sp["group"] == ["country", "category"] and "sum:size" in sp["totals"]
    got = run(client, sp)
    nz_coal = next(r for r in got["rows"] if r["g:country"] == "New Zealand" and r["g:category"] == "Coal")
    assert nz_coal["t:count"] == 1 and nz_coal["t:sum:size"] == 953
    assert nz_coal["w:MW per million people"] == pytest.approx(953 / nz_coal["ind:pop_total"] * 1e6)
    by_country = run(client, {**sp, "group": ["country"]})
    nz = next(r for r in by_country["rows"] if r["g:country"] == "New Zealand")
    assert nz["t:count"] == 4 and nz["t:sum:size"] == 850 + 953 + 161 + 175


def test_circle_around_a_city(client):
    p = parse(client, "power plants within 150 km of Auckland")
    assert p["spec"]["area"]["kind"] == "circle" and p["spec"]["area"]["km"] == 150
    got = run(client, p["spec"])
    assert names(got) == ["Huntly", "Southdown"]
    assert got["rows"][1]["distance"] < 20 and 70 < got["rows"][0]["distance"] < 110
    assert got["area_geojson"]["geometry"]["type"] == "Polygon"


def test_box_across_the_date_line_and_a_drawn_shape(client):
    box = {"list": "layer:power_plants", "area": {"kind": "box", "w": 170, "s": -50, "e": -170, "n": -10}}
    assert names(run(client, box)) == ["Huntly", "Southdown", "Wairakei", "Taveuni"]
    shape = {"list": "layer:power_plants", "area": {"kind": "shape", "points": [[174, -36], [177, -36], [177, -39], [174, -39]]}}
    assert set(names(run(client, shape))) == {"Huntly", "Southdown", "Wairakei"}


def test_lines_crossing_an_area_and_countries_touched(client):
    got = run(client, {"list": "layer:cables", "area": {"kind": "circle", "lon": 174.76, "lat": -36.85, "km": 100}})
    assert names(got) == ["Southern Cross NEXT"] and got["rows"][0]["inside_km"] > 50
    got = run(client, {"list": "countries", "area": {"kind": "box", "w": 165, "s": -48, "e": 179, "n": -34}})
    nz = next(r for r in got["rows"] if r["name"] == "New Zealand")
    assert nz["share_inside"] > 90


def test_near_another_layer(client):
    p = parse(client, "hospitals within 60 km of a coal power plant")
    assert p["spec"]["near"] == {"layer": "power_plants", "category": ["Coal"], "km": 60.0, "label": ""}
    got = run(client, p["spec"])
    assert names(got) == ["Waikato Hospital"] and got["rows"][0]["near"] == "Huntly"


def test_not_and_or(client):
    sp = {"list": "layer:power_plants", "not_in": ["NZL"],
          "where": [{"any": [{"field": {"f": "category"}, "op": "in", "value": ["Coal"]},
                             {"field": {"f": "prop:year"}, "op": ">", "value": 2010}]}]}
    assert set(names(run(client, sp))) == {"Drax", "Eraring", "Pembroke", "Taveuni"}
    sp["where"][0]["any"][0]["not"] = True  # not coal, or built after 2010
    assert set(names(run(client, sp))) == {"Pembroke", "Taveuni"}
    assert names(run(client, parse(client, "power plants not in NZ or Australia")["spec"]))[0] == "Drax"


def test_compare_with_a_group_a_country_and_the_top(client):
    sp = parse(client, "countries not in the EU with GDP per person above the G7 average")["spec"]
    assert sp["not_in"] == ["eu"] and sp["where"][0]["vs"] == {"avg": "g7"}
    got = run(client, sp)
    assert got["rows"] and "Germany" not in names(got) and "Norway" in names(got)
    better = run(client, parse(client, "countries with life expectancy better than Australia")["spec"])
    aus = run(client, {"list": "countries", "in": ["AUS"], "show": [{"f": "ind:life_expectancy"}]})["rows"][0]["ind:life_expectancy"]
    assert better["rows"] and all(r["ind:life_expectancy"] > aus for r in better["rows"])
    top = run(client, parse(client, "top 10% of countries by population")["spec"])
    assert "China" in names(top) and "New Zealand" not in names(top) and 15 < top["total"] < 30


def test_money_in_nz_dollars(client):
    usd = run(client, {"list": "countries", "in": ["USA"], "show": [{"f": "ind:gdp_usd"}]})
    nzd = run(client, {"list": "countries", "in": ["USA"], "show": [{"f": "ind:gdp_usd"}], "money": {"currency": "NZD"}})
    assert nzd["rows"][0]["ind:gdp_usd"] > usd["rows"][0]["ind:gdp_usd"] * 1.1  # the NZ dollar is worth less
    assert "NZ$" in next(c for c in nzd["columns"] if c["key"] == "ind:gdp_usd")["unit"]
    today = run(client, {"list": "countries", "in": ["USA"], "show": [{"f": "ind:gdp_usd"}], "money": {"prices": "today"}})
    assert today["rows"][0]["ind:gdp_usd"] > usd["rows"][0]["ind:gdp_usd"]  # older dollars count for more today


def test_years_and_change(client):
    got = run(client, {"list": "countries", "in": ["NZL"], "show": [{"f": "ind:pop_total", "year": "y:2000"},
                                                                    {"f": "ind:pop_total", "year": "chg:10"}]})
    r = got["rows"][0]
    assert r["#y:ind:pop_total@y:2000"] == 2000 and 3.5e6 < r["ind:pop_total@y:2000"] < 4.2e6
    assert 5 < r["ind:pop_total@chg:10"] < 30  # percent growth over ten years
    assert next(c for c in got["columns"] if c["key"] == "ind:pop_total@chg:10")["unit"] == "%"


def test_former_countries_only_when_asked(client):
    now = run(client, {"list": "countries"})
    past = run(client, {"list": "countries", "former": True})
    assert past["total"] > now["total"]
    assert parse(client, "former countries with population over 1 million")["spec"]["former"] is True


def test_limit_and_csv_have_every_row(client):
    got = run(client, {"list": "countries", "limit": 10})
    assert got["shown"] == 10 and got["total"] > 200
    csv = client.post("/api/v1/query/csv", json={"spec": {"list": "countries", "limit": 10}}).text
    assert len(csv.strip().splitlines()) == got["total"] + 1


def test_saved_query_live_group_and_changes(client):
    sp = parse(client, "countries with population over 100 million")["spec"]
    saved = client.post("/api/v1/queries", json={"name": "Big countries", "text": "countries with population over 100 million",
                                                  "spec": sp, "group": {"live": True}}).json()
    gid = saved["group"]["id"]
    assert gid == "my_big_countries"
    ents = client.get("/api/v1/entities").json()
    assert any(e["entity_id"] == gid and e["type"] == "my_group" for e in ents)
    members = {m["member_id"] for m in client.get("/api/v1/memberships", params={"group": gid}).json()}
    assert {"CHN", "IND", "USA"} <= members and "NZL" not in members
    inside = run(client, {"list": "layer:power_plants", "in": [gid]})
    assert names(inside) == []  # none of the test plants is in a big country
    first = client.post(f"/api/v1/queries/{saved['id']}/look").json()
    assert first["change"]["first"] is True
    second = client.post(f"/api/v1/queries/{saved['id']}/look").json()
    assert second["change"]["added"] == [] and second["change"]["removed"] == []
    changes = client.get("/api/v1/queries/changes").json()
    assert changes[0]["added"] == 0 and changes[0]["rows"] == len(members)
    frozen = client.post("/api/v1/queries", json={"name": "Big then", "spec": sp, "group": {"live": False}}).json()
    assert set(frozen["group"]["members"]) == members
    assert client.post("/api/v1/queries", json={"name": "Plants", "spec": {"list": "layer:power_plants"},
                                                "group": {"live": True}}).status_code == 422


def test_history_keeps_fifty(client):
    for n in range(55):
        run(client, {"list": "countries", "limit": n + 1}, text=f"query {n}")
    h = client.get("/api/v1/query/history").json()
    assert len(h) == 50 and h[0]["text"] == "query 54"


def test_areas_kept(client):
    a = client.post("/api/v1/query/areas", json={"name": "Auckland 150 km",
                                                 "area": {"kind": "circle", "lon": 174.76, "lat": -36.85, "km": 150}}).json()
    assert client.get("/api/v1/query/areas").json()[0]["area"]["label"] == "Auckland 150 km"
    assert client.delete(f"/api/v1/query/areas/{a['id']}").status_code == 200


def test_clear_errors(client):
    r = client.post("/api/v1/query/run", json={"spec": {"list": "layer:power_plants", "where": [{"field": {"f": "drop table"}, "op": ">"}]}})
    assert r.status_code == 422 and "unknown field" in r.json()["detail"]
    r = client.post("/api/v1/query/run", json={"spec": {"list": "countries", "where": [{"field": {"f": "ind:nope"}, "op": ">", "value": 1}]}})
    assert r.status_code == 422 and "no indicator" in r.json()["detail"]
    r = client.post("/api/v1/query/run", json={"spec": {"list": "countries", "group": ["country"]}})
    assert r.status_code == 422


def test_options(client):
    got = client.get("/api/v1/query/options").json()
    plants = next(x for x in got["layers"] if x["id"] == "power_plants")
    assert plants["count"] == 8 and "Coal" in plants["categories"] and plants["size"]["unit"] == "MW"
    assert got["has_cities"] is True


# ----------------------------------------------------------------------------- part 2: years, events, alerts, public API
def test_which_years_did_inflation_pass(client):
    p = parse(client, "which years did NZ inflation pass 5%")
    sp = p["spec"]
    assert sp["list"] == "years" and sp["in"] == ["NZL"] and p["unused"] == []
    assert sp["where"] == [{"field": {"f": "ind:inflation", "year": "latest"}, "op": ">", "value": 5.0}]
    got = run(client, sp)
    assert got["total"] > 0 and all(r["ind:inflation"] > 5 for r in got["rows"])
    assert [c["key"] for c in got["columns"]][:2] == ["name", "year"]
    years = [r["year"] for r in got["rows"]]
    assert years == sorted(years)  # oldest first
    assert got["title"].startswith("Years in New Zealand")


def test_years_with_events_and_against_another_country(client):
    sp = parse(client, "years when NZ and Australia had a recession since 1980")["spec"]
    assert sp["where"] == [{"field": {"f": "event:recession"}, "op": ">", "value": 0.0}] and sp["span"]["from"] == 1980
    got = run(client, sp)
    assert got["rows"] and all(r["event:recession"] >= 1 and r["year"] >= 1980 for r in got["rows"])
    none = run(client, parse(client, "which years did the UK not have a recession between 2000 and 2020")["spec"])
    assert none["rows"] and all(r["event:recession"] == 0 and 2000 <= r["year"] <= 2020 for r in none["rows"])
    assert "no recessions going on" in none["title"]
    vs = parse(client, "years when NZ inflation was above Australia")["spec"]
    assert vs["in"] == ["NZL"] and vs["where"][0]["vs"] == {"entity": "AUS"}
    got = run(client, {**vs, "show": [{"f": "ind:inflation"}]})
    aus = {r["year"]: r["ind:inflation"] for r in run(client, {"list": "years", "in": ["AUS"], "show": [{"f": "ind:inflation"}]})["rows"]}
    assert got["rows"] and all(r["ind:inflation"] > aus[r["year"]] for r in got["rows"])
    assert client.post("/api/v1/query/run", json={"spec": {"list": "years"}}).status_code == 422  # which place?


def test_events_lists(client):
    sp = parse(client, "leaders of the UK and the US")["spec"]
    assert sp["list"] == "events" and sp["in"] == ["GBR", "USA"]
    got = run(client, sp)
    assert got["title"].startswith("Heads of state and government")
    assert {r["category"] for r in got["rows"]} == {"Heads of state and government"}
    assert {"name", "country", "category", "year"} <= {c["key"] for c in got["columns"]}
    sp = parse(client, "coups by country since 2000")["spec"]
    assert sp["group"] == ["country"] and sp["span"] == {"from": 2000, "to": None}
    got = run(client, sp)
    assert got["rows"] and all(r["t:count"] >= 1 for r in got["rows"])
    sp = parse(client, "wars with more than 1000 deaths in the 1990s")["spec"]
    assert {"field": {"f": "prop:deaths"}, "op": ">", "value": 1000.0} in sp["where"] and sp["span"] == {"from": 1990, "to": 1999}
    assert run(client, sp)["total"] >= 0
    bad = client.post("/api/v1/query/run", json={"spec": {"list": "events", "area": {"kind": "circle", "lon": 1, "lat": 1, "km": 5}}})
    assert bad.status_code == 422


def test_alerts_on_the_briefing(client):
    item = client.post("/api/v1/queries", json={"name": "Big coal", "text": "", "spec": {
        "list": "layer:power_plants", "where": [{"field": {"f": "size"}, "op": ">", "value": 2000}]}}).json()
    assert item["alert"] is False
    assert client.post(f"/api/v1/queries/{item['id']}/alert", json={"on": True}).json()["alert"] is True
    cards = client.get("/api/v1/briefing").json()["lanes"]["happening"]
    assert not any(c["key"] == f"query:{item['id']}" for c in cards)  # nothing changed since switching it on
    client.put(f"/api/v1/queries/{item['id']}", json={"name": "Big coal", "text": "", "alert": True, "spec": {
        "list": "layer:power_plants", "where": [{"field": {"f": "size"}, "op": ">", "value": 900}]}})
    card = next(c for c in client.get("/api/v1/briefing").json()["lanes"]["happening"] if c["key"] == f"query:{item['id']}")
    assert "new" in card["title"] and "Huntly" in card["detail"] and card["href"] == f"/query?saved={item['id']}"
    client.post(f"/api/v1/queries/{item['id']}/look")  # looking clears it
    assert not any(c["key"] == f"query:{item['id']}" for c in client.get("/api/v1/briefing").json()["lanes"]["happening"])


def test_public_api_query_and_client(client):
    assert client.get("/api/public/v1/query", params={"q": "power stations in NZ"}).status_code == 403  # off by default
    client.put("/api/v1/settings", json={"api_public_on": True})
    got = client.get("/api/public/v1/query", params={"q": "power stations in NZ above 500 MW"}).json()
    assert [r["name"] for r in got["rows"]] == ["Huntly", "Manapouri"] and got["read_as"] and "_lat" not in got["rows"][0]
    again = client.post("/api/public/v1/query", json={"spec": got["spec"]}, params={"limit": 1}).json()
    assert len(again["rows"]) == 1 and again["total"] == 2
    from worldmodel_client import Client
    wm = Client(http=TestClient(main.app, base_url="http://testserver/api/public/v1"))
    assert wm.query("which years did NZ inflation pass 5%")["total"] > 0
    saved = client.post("/api/v1/queries", json={"name": "NZ plants", "text": "", "spec": got["spec"]}).json()
    assert wm.saved_queries()[0]["id"] == saved["id"] and wm.saved_query(saved["id"])["total"] == 2
    mcp = pytest.importorskip("mcp")
    assert mcp
    import asyncio
    from worldmodel_client.mcp_server import build
    assert {"query", "saved_queries"} <= {t.name for t in asyncio.run(build(wm).list_tools())}


def test_lowest_and_sorted_words_for_countries(client):
    p = parse(client, "lowest countries by life expectancy")
    assert p["spec"]["sort"] == {"by": "ind:life_expectancy", "desc": False} and p["unused"] == []
    got = run(client, p["spec"])
    vals = [r["ind:life_expectancy"] for r in got["rows"] if r.get("ind:life_expectancy") is not None]
    assert vals == sorted(vals)
    assert parse(client, "countries sorted by population")["unused"] == []
