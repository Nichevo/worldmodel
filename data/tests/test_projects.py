"""Projects being built: the list readers (GEM, EIA-860M, UK REPD, Te Waihanga, Wikidata, OpenStreetMap)
and the merge into the one 'projects_building' layer."""

from __future__ import annotations

import json

import duckdb
import pytest
from openpyxl import Workbook
from worldmodel_contract import local
from worldmodel_contract import projects as spec

from worldmodel_data import manual
from worldmodel_data import projects as merge_step
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors import projects as cp


def _xlsx(path, sheets: dict[str, list[list]]):
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for r in rows:
            ws.append(r)
    wb.save(path)
    return path


def test_contract_is_valid():
    assert spec.validate() == []
    assert spec.status_of("construction") == "building"
    assert spec.status_of("Under Construction") == "building"
    for word in ("pre-construction", "Awaiting Construction", "announced", "decommissioning", "retired", "mothballed"):
        assert spec.status_of(word) is None, word
    assert spec.status_of("operating") == "finished"
    assert spec.status_of("cancelled") == "cancelled"


def test_size_rules():
    assert spec.passes("power", 25, "NZL") and not spec.passes("power", 25, "IND")
    assert spec.passes("power", 600, "IND") and spec.passes("power", 250, "AUS")
    assert not spec.passes("tower", None, "USA")  # a tower must say its height
    assert spec.passes("factory", None, "USA")  # lists of factories hold only big ones
    assert spec.rule("tower", "GBR", {"tower": 300}) == 150  # your own rule keeps the key countries' ratio
    assert spec.bigness("power", 1000, "IND") == 2.0
    assert spec.box_km("power", 500, "solar") > spec.box_km("power", 500, "gas")


def test_settings_are_checked():
    got = local.clean_settings({"projects_kinds": {"road": 0, "BAD KIND": 1}, "projects_rules": {"tower": "150", "x": -1},
                                "projects_first": "NZL,AUS", "projects_every": "yearly", "projects_per_month": 5000})
    assert got["projects_kinds"] == {"road": False}
    assert got["projects_rules"] == {"tower": 150.0}
    assert got["projects_first"] == "NZL,AUS"
    assert got["projects_every"] == "monthly"
    assert got["projects_per_month"] == 1000
    for k in spec.DEFAULTS:
        assert k in local.SETTINGS, k


def test_sources_are_registered():
    for sid in ("gem_power", "gem_chemicals", "eia_860m", "uk_repd", "nz_infra_pipeline", "wikidata_projects", "osm_construction"):
        assert sid in CONNECTORS, sid
    assert manual.BUNDLED["gem_power"][1].search("Global Integrated Power September 2026 V2.xlsx")
    assert manual.BUNDLED["gem_chemicals"][1].search("Global-Chemicals-Tracker-June-2026.xlsx")


GIPT_HEAD = ["Type", "Country/area", "Plant / Project name", "Unit / Phase name", "Capacity (MW)", "Status", "Start year",
             "Owner(s)", "Parent(s)", "Latitude", "Longitude", "Location accuracy", "GEM location ID", "GEM unit/phase ID", "GEM.Wiki URL"]


def test_read_gem_power(tmp_path):
    rows = [
        ["solar", "India", "Big Sun", "Phase 1", 400, "construction", 2027, "A Co", "", 24.1, 71.2, "exact", "L1", "U1", "https://gem.wiki/Big_Sun"],
        ["solar", "India", "Big Sun", "Phase 2", 300, "pre-construction", 2028, "A Co", "", 24.1, 71.2, "exact", "L1", "U2", ""],
        ["wind", "New Zealand", "Kiwi Wind", "1", 30, "construction", 2027, "B Ltd", "", -41.2, 175.4, "approximate", "L2", "U3", ""],
        ["coal", "India", "Old Coal", "1", 900, "operating", 1990, "C", "", 22.0, 80.0, "exact", "L3", "U4", ""],
        ["gas", "Japan", "New Gas", "1", 600, "operating", 2026, "D", "", 35.0, 139.0, "exact", "L4", "U5", ""],
        ["hydro", "Peru", "Tiny", "1", 5, "construction", 2027, "E", "", -12.0, -77.0, "exact", "L5", "U6", ""],
    ]
    p = _xlsx(tmp_path / "Global Integrated Power September 2026 V2.xlsx",
              {"About": [["read me"]], "Power facilities": [GIPT_HEAD, *rows]})
    got = {x["name"]: x for x in cp.read_gem_power(p, this_year=2026)}
    assert set(got) == {"Big Sun", "Kiwi Wind", "New Gas"}
    assert got["Big Sun"]["status"] == "building" and got["Big Sun"]["size"] == 400  # pre-construction not counted
    assert got["Big Sun"]["country"] == "IND" and got["Big Sun"]["expected"] == 2027
    assert got["Kiwi Wind"]["country"] == "NZL" and got["Kiwi Wind"]["approx"] is True
    assert got["New Gas"]["status"] == "finished" and got["New Gas"]["opened"] == 2026


def test_read_gem_chemicals(tmp_path):
    p = _xlsx(tmp_path / "Global-Chemicals-Tracker.xlsx", {
        "Plant Data": [["GEM Plant ID", "Plant Name (English)", "ISO3 Code", "Coordinates", "Coordinates | Accuracy", "Operating Status",
                        "Construction Date | Year", "Start Date | Year", "Primary Products", "Owner (English)", "GEM Wiki Page"],
                       ["P1", "Big Cracker", "CHN", "30.5, 120.1", "exact", "construction", 2024, 2027, "ethylene", "X", ""],
                       ["P2", "Old Works", "DEU", "50.0, 8.0", "exact", "operating", "", 1970, "ammonia", "Y", ""]],
        "Chemical Capacities": [["GEM Plant ID", "Capacity Status", "Capacity (ttpa)"], ["P1", "construction", 1200], ["P1", "operating", 50]],
    })
    got = cp.read_gem_chemicals(p, this_year=2026)
    assert [x["name"] for x in got] == ["Big Cracker"]
    assert got[0]["size"] == 1200 and got[0]["lat"] == 30.5 and got[0]["lon"] == 120.1 and got[0]["begun"] == 2024


def test_read_eia(tmp_path):
    head = ["Entity ID", "Entity Name", "Plant ID", "Plant Name", "Plant State", "Nameplate Capacity (MW)", "Technology",
            "Planned Operation Month", "Planned Operation Year", "Status", "Latitude", "Longitude"]
    op_head = ["Entity ID", "Entity Name", "Plant ID", "Plant Name", "Plant State", "Nameplate Capacity (MW)", "Technology",
               "Operating Month", "Operating Year", "Status", "Latitude", "Longitude"]
    p = _xlsx(tmp_path / "october_generator2026.xlsx", {
        "Planned": [["notes"], ["more notes"], head,
                    [1, "Sun LLC", 100, "Desert Sun", "AZ", 300, "Solar Photovoltaic", 6, 2027, "(V) Under construction, more than 50 percent complete", 33.1, -112.2],
                    [1, "Sun LLC", 100, "Desert Sun", "AZ", 200, "Batteries", 6, 2027, "(U) Under construction, less than or equal to 50 percent complete", 33.1, -112.2],
                    [2, "Wind Inc", 200, "Paper Wind", "TX", 500, "Onshore Wind Turbine", 1, 2029, "(P) Planned for installation", 31.0, -100.0]],
        "Operating": [["notes"], ["notes"], op_head,
                      [3, "Gas Co", 300, "New Gas", "OH", 800, "Natural Gas Fired Combined Cycle", 5, 2026, "(OP) Operating", 40.0, -82.0],
                      [4, "Old Co", 400, "Old Coal", "WV", 900, "Conventional Steam Coal", 1, 1975, "(OP) Operating", 39.0, -81.0]],
        "Retired": [["notes"], ["notes"], op_head, [5, "R", 500, "Gone", "CA", 100, "x", 1, 2026, "(RE)", 36.0, -120.0]],
    })
    got = {x["name"]: x for x in cp.read_eia(p, this_year=2026)}
    assert set(got) == {"Desert Sun", "New Gas"}
    assert got["Desert Sun"]["size"] == 500 and got["Desert Sun"]["status"] == "building" and got["Desert Sun"]["sub"]
    assert got["New Gas"]["status"] == "finished"
    page = '<a href="/electricity/data/eia860m/xls/october_generator2026.xlsx">October</a> <a href="xls/september_generator2026.xlsx">'
    assert cp.eia_link(page) == "https://www.eia.gov/electricity/data/eia860m/xls/october_generator2026.xlsx"


def test_osgb_to_wgs84():
    # Ordnance Survey's worked example (Caister water tower): OSGB36 52.65757 N 1.71792 E, which in WGS84
    # sits about 100 m west and 45 m north (the Greenwich meridian shift)
    lon, lat = cp.osgb_to_wgs84(651409.903, 313177.270)
    assert lat == pytest.approx(52.6580, abs=0.0002) and lon == pytest.approx(1.7161, abs=0.0003)
    lon, lat = cp.osgb_to_wgs84(446222, 1143036)  # Shetland
    assert lat == pytest.approx(60.15, abs=0.05) and lon == pytest.approx(-1.15, abs=0.1)


def test_read_repd(tmp_path):
    p = tmp_path / "REPD_Publication_Q3_2026.csv"
    p.write_text("Ref ID,Operator (or Applicant),Site Name,Technology Type,Installed Capacity (MWelec),Development Status (short),Country,"
                 "X-coordinate,Y-coordinate,Under Construction,Operational\n"
                 "1,Isle Power,Shetland BESS,Battery,100,Under Construction,Scotland,446222,1143036,01/03/2025,\n"
                 "2,Old,Old Wind,Wind Onshore,50,Operational,Wales,300000,300000,,01/01/2010\n"
                 "3,New,New Solar,Solar Photovoltaics,60,Operational,England,500000,200000,,01/06/2026\n"
                 "4,Plan,Paper,Wind Onshore,60,Awaiting Construction,England,500000,200000,,\n", encoding="utf-8")
    got = {x["name"]: x for x in cp.read_repd(p, this_year=2026)}
    assert set(got) == {"Shetland BESS", "New Solar"}
    assert got["Shetland BESS"]["begun"] == 2025 and got["Shetland BESS"]["country"] == "GBR"
    assert got["New Solar"]["status"] == "finished"
    assert cp.repd_link('<a href="https://assets.publishing.service.gov.uk/media/abc/REPD_Publication_Q3_2026.csv">') .endswith(".csv")


def test_read_nz_pipeline(tmp_path):
    p = tmp_path / "pipeline.csv"
    p.write_text("Project ID,Project Name,Sector,Phase,Latitude,Longitude,Owner,Value\n"
                 "A1,Northern Motorway Extension,Transport - roads,Construction,-36.6,174.7,NZTA,900000000\n"
                 "A2,Some Hospital,Health,Delivery,,,Te Whatu Ora,200000000\n"
                 "A3,Future Rail,Rail,Pre-construction,-41.2,174.8,KiwiRail,1\n", encoding="utf-8")
    got, placeless = cp.read_nz_pipeline(p)
    assert placeless == 1
    assert [(x["name"], x["kind"], x["country"]) for x in got] == [("Northern Motorway Extension", "road", "NZL")]


def test_read_wikidata():
    def b(q, label, cls, lon, lat, **kw):
        d = {"item": {"value": f"http://www.wikidata.org/entity/{q}"}, "itemLabel": {"value": label}, "classLabel": {"value": cls},
             "coord": {"value": f"Point({lon} {lat})"}}
        d.update({k: {"value": str(v)} for k, v in kw.items()})
        return d
    body = {"results": {"bindings": [
        b("Q1", "Sky Tower Two", "skyscraper", 55.3, 25.2, height=410, country="ARE", open=2028),
        b("Q2", "Low Block", "skyscraper", 55.3, 25.2),
        b("Q3", "Central Station", "railway station", 10.0, 50.0),
        b("Q4", "Big Bowl", "stadium", 46.7, 24.7, seats=92000),
        b("Q5", "Q5", "bridge", 1.0, 1.0),
    ]}}
    got = {x["name"]: x for x in cp.read_wikidata(body)}
    assert set(got) == {"Sky Tower Two", "Big Bowl"}
    assert got["Sky Tower Two"]["kind"] == "tower" and got["Sky Tower Two"]["size"] == 410 and got["Sky Tower Two"]["country"] == "ARE"
    assert got["Big Bowl"]["kind"] == "stadium" and got["Big Bowl"]["size"] == 92000


def test_construction_rows():
    def way(i, tags, pts):
        return {"type": "way", "id": i, "tags": tags, "geometry": [{"lon": x, "lat": y} for x, y in pts]}
    body = {"elements": [
        way(1, {"highway": "construction", "construction": "motorway", "name": "Northern Link"}, [(174.70, -36.70), (174.72, -36.65)]),
        way(2, {"highway": "construction", "construction": "motorway", "name": "Northern Link", "bridge": "yes"},
            [(174.72, -36.65), (174.722, -36.643)]),
        way(3, {"highway": "construction", "construction": "trunk"}, [(170.0, -45.0), (170.001, -45.0)]),  # 80 m: too short
        way(4, {"landuse": "construction", "construction": "residential", "name": "New Town"},
            [(174.80, -36.90), (174.82, -36.90), (174.82, -36.88), (174.80, -36.88), (174.80, -36.90)]),
        way(5, {"building": "construction", "height": "250 m", "name": "Tall One"},
            [(151.20, -33.86), (151.2005, -33.86), (151.2005, -33.8605), (151.20, -33.8605), (151.20, -33.86)]),
        way(6, {"building": "construction", "building:levels": "5"},
            [(151.21, -33.86), (151.2105, -33.86), (151.2105, -33.8605), (151.21, -33.8605), (151.21, -33.86)]),
    ]}
    rows = cp.construction_rows(body)
    kinds = {r[4]["kind"]: r for r in rows}
    assert set(kinds) == {"road", "bridge", "suburb", "tower"}
    assert kinds["road"][4]["size"] > 5 and kinds["road"][4]["pieces"] == 2 and kinds["road"][6]["type"] == "MultiLineString"
    assert kinds["bridge"][4]["size"] >= 100
    assert kinds["suburb"][4]["size"] > 300  # hectares
    assert kinds["tower"][4]["size"] == 250
    assert all(r[0] == spec.SITES for r in rows)
    q = cp.construction_query(170, -50, 10)
    assert "(-50,170,-40,180)" in q and "landuse" in q


def _feat(lon, lat, **props):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": props}


def test_merge_keeps_one_project():
    a = [merge_step.row_of("proj_gem_power", "GEM power", "power", "size", 1.0,
                           _feat(71.2, 24.1, id="gem:L1", name="Big Sun Solar Park", status="building", size=400, country="IND"), 2026)]
    b = [merge_step.row_of("proj_wikidata_projects", "Wikidata", None, "size", 1.0,
                           _feat(71.21, 24.11, id="wd:Q9", name="Big Sun solar project", kind="power", status="building", url="https://w"), 2026)]
    c = [merge_step.row_of("proj_wikidata_projects", "Wikidata", None, "size", 1.0,
                           _feat(71.3, 24.5, id="wd:Q10", name="Something Else", kind="stadium", status="building", size=40000), 2026)]
    got = merge_step.merge([("GEM power", a), ("Wikidata", b + c)])
    assert len(got) == 2
    sun = next(p for p in got if p["kind"] == "power")
    assert sun["sources"] == ["GEM power", "Wikidata"] and sun["url"] == "https://w" and sun["size"] == 400
    old = merge_step.row_of("steel_plants", "GEM steel", "steel", "capacity", 0.001,
                            _feat(1, 1, id="S1", name="Old Steel", status="operating", start=1980, capacity=3000), 2026)
    assert old is None
    new = merge_step.row_of("steel_plants", "GEM steel", "steel", "capacity", 0.001,
                            _feat(1, 1, id="S2", name="New Steel", status="construction", capacity=3000), 2026)
    assert new["size"] == 3.0 and new["status"] == "building"


def test_merge_step_in_build():
    con = duckdb.connect()
    con.execute("CREATE SCHEMA src")
    con.execute("CREATE TABLE src.raw_layers (layer_id VARCHAR, name VARCHAR, description VARCHAR, kind VARCHAR, feature_count INTEGER, "
                "source_id VARCHAR, vintage VARCHAR, geojson VARCHAR)")
    con.execute("CREATE TABLE src.raw_geo_features (layer_id VARCHAR, feature_id VARCHAR, name VARCHAR, props VARCHAR, countries VARCHAR, "
                "geojson VARCHAR, vintage VARCHAR)")
    typed = len(spec.typed_factories())
    assert merge_step.prepare(con, this_year=2026) == typed  # the hand-typed plants are always there
    con.execute("DELETE FROM src.raw_layers")
    fc = json.dumps({"type": "FeatureCollection", "features": [_feat(175.4, -41.2, id="gem:L2", name="Kiwi Wind", status="building",
                                                                     size=30, country="NZL")]})
    con.execute("INSERT INTO src.raw_layers VALUES ('proj_gem_power', 'x', '', 'point', 1, 'gem_power', '2026-09', ?)", [fc])
    road = {"type": "LineString", "coordinates": [[174.70, -36.70], [174.71, -36.68], [174.72, -36.65]]}
    con.execute("INSERT INTO src.raw_geo_features VALUES ('construction_sites', 'r1', 'Northern Link', ?, 'NZL', ?, '2026-12-01')",
                [json.dumps({"kind": "road", "size": 6.0, "status": "building", "osm": "way/1"}), json.dumps(road)])
    n = merge_step.prepare(con, this_year=2026)
    assert n == 2 + typed
    got = con.execute("SELECT layer_id, feature_count FROM src.raw_layers").fetchall()
    assert got == [("projects_building", 2 + typed)]  # the proj_ list went, the one layer stayed
    feats = json.loads(con.execute("SELECT geojson FROM src.raw_layers").fetchone()[0])["features"]
    road_f = next(f for f in feats if f["properties"]["kind"] == "road")
    assert json.loads(road_f["properties"]["shape"])["type"] == "LineString"
    assert road_f["properties"]["id"] == "osm:way/1" and road_f["properties"]["country"] == "NZL"


def test_typed_factories():
    feats = spec.typed_factories()
    assert len(feats) >= 10
    ids = [f["properties"]["id"] for f in feats]
    assert len(ids) == len(set(ids))
    for f in feats:
        p, (lon, lat) = f["properties"], f["geometry"]["coordinates"]
        assert p["kind"] == "factory" and p["status"] == "building" and p["first"] and p["approx"]
        assert p["sub"] in ("chips", "batteries", "cars") and len(p["country"]) == 3
        assert -180 <= lon <= 180 and -60 <= lat <= 75 and 1 <= p["box_km"] <= 8
    clay = next(f for f in feats if f["properties"]["id"] == "typed:micron_clay")
    lon, lat = clay["geometry"]["coordinates"]
    assert abs(lat - 43.2) < 0.05 and abs(lon + 76.16) < 0.05  # Clay, New York
    rows = [merge_step.row_of("proj_typed", spec.TYPED, "factory", None, 1.0, f, 2026) for f in feats]
    assert all(r and r["first"] and r["source"] == spec.TYPED for r in rows)


def test_mine_tonnes_sea_fields_and_factory_units():
    row = next(s for s in merge_step.SOURCES if s[0] == "big_mines")
    m = merge_step.row_of(*row, _feat(-81.4, 37.6, id="M1", name="Itmann No. 5 Mine", status="being built", capacity=16_000_000), 2026)
    assert m["size"] == 16.0 and m["unit"] == "Mt a year"
    row = next(s for s in merge_step.SOURCES if s[0] == "big_fields")
    assert merge_step.row_of(*row, _feat(-90.5, 26, id="F1", name="Tiber", status="being built", setting="offshore", reserves_mboe=372), 2026) is None
    assert merge_step.row_of(*row, _feat(50, 30, id="F2", name="Land Field", status="being built", setting="onshore", reserves_mboe=372), 2026)["size"] == 372
    f = merge_step.row_of(spec.SITES, "OpenStreetMap", None, "size", 1.0, _feat(-76, 43, osm="way/9", name="Fab", kind="factory", status="building", size=549.1, unit="ha"), 2026)
    assert f["unit"] == "ha"
