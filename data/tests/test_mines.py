"""Big mines: the open mine production database (zip of a GeoPackage and CSV tables), GEM tracker
spreadsheets, Wikidata's mines, and the build's merge of them with the typed-in mines."""

import json
import sqlite3
import struct
import zipfile

import duckdb
import openpyxl

from worldmodel_contract import mines as spec
from worldmodel_data import mines as merge_step
from worldmodel_data.connectors import mines as mc


def _gp_point(lon: float, lat: float) -> bytes:
    # GeoPackage header with an xy envelope (flags 3: little endian, envelope type 1), then WKB point
    return b"GP\x00\x03" + struct.pack("<i", 4326) + struct.pack("<4d", lon, lon, lat, lat) + struct.pack("<BIdd", 1, 1, lon, lat)


def _zip(path):
    gp = path.parent / "facilities.gpkg"
    con = sqlite3.connect(gp)
    con.execute("""CREATE TABLE facilities (fid INTEGER PRIMARY KEY, geom BLOB, facility_id TEXT, facility_name TEXT,
                   facility_type TEXT, primary_commodity TEXT, commodities_products TEXT, facility_equipment TEXT,
                   production_start REAL, production_end REAL, activity_status TEXT, surface_area_sq_km REAL, country TEXT, GID_0 TEXT)""")
    rows = [
        ("COM00397.00", "Escondida", "Mine", "Copper", "Copper, Gold, Silver", "Open pit", 1990, None, None, 82.0, "Chile", "CHL", -69.07, -24.27),
        ("COM00397.01", "Escondida Norte", "Mine", "Copper", "Copper", None, None, None, None, None, "Chile", "CHL", -69.06, -24.25),
        ("COM00758.00", "Macraes", "Mine", "Gold", "Gold", "Open pit", 1990, None, None, None, "New Zealand", "NZL", 170.43, -45.38),
        ("COM00003.00", "Absaloka", "Mine", "Coal", "Sub-bituminous coal", None, 1974, None, None, None, "United States of America", "USA", -107.08, 45.8),
        ("COM00002.00", "A Narrain", "Mine", "Iron", "Iron ore", "Open pit", None, None, None, None, "India", "IND", 76.2, 14.1),
        ("COM00145.00", "Bleomhoek", "Mine", "Other mine", "Gold", None, None, None, "Project", None, "South Africa", "ZAF", 29.0, -25.0),
        ("COM00005.00", "Some smelter", "Smelter", "Processing", "Aluminium", None, None, None, None, None, "Russia", "RUS", 90.0, 56.0),
        ("COM00006.00", "Aguablanca", "Mine", "Nickel", "Nickel, Copper", "Open pit", 2005, 2016, None, None, "Spain", "ESP", -6.33, 38.0),
    ]
    for r in rows:
        con.execute("INSERT INTO facilities (geom, facility_id, facility_name, facility_type, primary_commodity, commodities_products, "
                    "facility_equipment, production_start, production_end, activity_status, surface_area_sq_km, country, GID_0) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (_gp_point(r[12], r[13]), *r[:12]))
    con.commit()
    con.close()
    commodities = ("id,facility_id,year,material,commodity,value_tonnes,grade_ppm,recovery_rate,yield_ppm,amount_sold_tonnes,"
                   "metal_payable_tonnes,mine_processing,reporting_period,source_id,comment,id_minerals\n"
                   "1,COM00397.00,2019,O.bulk,Me.Cu,1200000,,,,,,,,d,,1\n2,COM00397.00,2020,O.bulk,Me.Cu,1180000,,,,,,,,d,,1\n"
                   "3,COM00397.00,2020,O.bulk,Me.Au,4.2,,,,,,,,d,,1\n4,COM00758.00,2020,O.bulk,Me.Au,4.5,,,,,,,,d,,1\n"
                   "5,COM00006.00,2015,O.bulk,Me.Ni,6000,,,,,,,,d,,1\n6,COM00006.00,2015,O.bulk,Me.Cu,5000,,,,,,,,d,,1\n")
    minerals = ("id,facility_id,year,type,material,value_tonnes,overall_grade_ppm,amount_sold_tonnes,mine_processing,reporting_period,source_id,comment\n"
                "1,COM00002.00,2019,Ore mined,O.Fe,5000000,,,,,d,\n2,COM00002.00,2019,Concentrate,Con.Fe,3000000,,,,,d,\n"
                "3,COM00002.00,2020,Ore mined,O.Fe,5500000,,,,,d,\n")
    coal = ("id,facility_id,year,type,material,value_tonnes,amount_sold_tonnes,reporting_period,source_id,comment\n"
            "1,COM00003.00,2019,Coal mined,F.sbc,5000000,5000000,,d,\n2,COM00003.00,2019,Clean coal,F.sbc,5000000,5000000,,d,\n"
            "3,COM00003.00,2020,Coal mined,F.sbc,4000000,4000000,,d,\n")
    owners = ('id,facility_id,year,owners,operators,source_id,comment\n'
              '1,COM00397.00,2018,"BHP (57.5%), Rio Tinto (30%)",,d,\n2,COM00397.00,2020,"BHP (57.5%), Rio Tinto (30%), JECO (12.5%)",,d,\n')
    with zipfile.ZipFile(path, "w") as z:
        z.write(gp, "data/facilities.gpkg")
        for name, text in (("commodities.csv", commodities), ("minerals.csv", minerals), ("coal.csv", coal), ("ownership.csv", owners)):
            z.writestr(f"data/{name}", text)
    gp.unlink()


def test_read_production(tmp_path):
    _zip(tmp_path / "open_database_mine_production.zip")
    mines = {m["name"]: m for m in mc.read_production(tmp_path / "open_database_mine_production.zip")}
    assert set(mines) == {"Escondida", "Macraes", "Absaloka", "A Narrain", "Bleomhoek", "Aguablanca"}  # no parts, no smelters
    e = mines["Escondida"]
    assert e["metal"] == "copper" and e["output"] == 1180000 and e["year"] == 2020 and e["country"] == "CHL"
    assert e["series"] == [(2019, 1200000.0), (2020, 1180000.0)] and e["also"] == ["gold"]
    assert e["owners"].endswith("JECO (12.5%)") and e["opened"] == 1990 and abs(e["lon"] + 69.07) < 1e-6
    assert mines["Absaloka"]["metal"] == "coal" and mines["Absaloka"]["output"] == 4000000
    assert mines["A Narrain"]["metal"] == "iron" and mines["A Narrain"]["output"] == 3000000  # the concentrate shipped
    assert mines["Bleomhoek"]["metal"] == "gold" and mines["Bleomhoek"]["status"] == "project" and mines["Bleomhoek"]["output"] is None
    a = mines["Aguablanca"]
    assert a["metal"] == "nickel" and a["closed"] == 2016 and a["status"] == "closed"


def test_gem_reader(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "About"
    ws.append(["Global Coal Mine Tracker, read me"])
    ws2 = wb.create_sheet("Global Coal Mine Tracker")
    ws2.append(["Mine IDs", "Mine Name", "Country / Area", "Status", "Owners", "Parent Company", "Coal Output (Annual, Mttpa)",
                "Production Year", "Opening Year", "Latitude", "Longitude", "Mine Type"])
    ws2.append(["M1", "Stockton", "New Zealand", "Operating", "BT Mining", "Bathurst Resources", 1.1, 2024, 1944, -41.68, 171.88, "Surface"])
    ws2.append(["M2", "Haerwusu", "China", "Operating", "Shenhua", "China Energy", 30, 2023, 2008, 39.7, 111.2, "Surface"])
    ws2.append(["M3", "No place", "China", "Proposed", "X", None, None, None, None, None, None, None])
    wb.save(tmp_path / "coal.xlsx")
    got = {m["name"]: m for m in mc.read_gem(tmp_path / "coal.xlsx", "coal", 1e6)}
    assert set(got) == {"Stockton", "Haerwusu"}
    s = got["Stockton"]
    assert s["output"] == 1100000 and s["year"] == 2024 and s["opened"] == 1944 and s["status"] == "operating"
    assert s["owners"] == "BT Mining / Bathurst Resources" and s["country"] == "NZL"


def test_wikidata_reader(tmp_path):
    b = lambda **kw: {k: {"value": v} for k, v in kw.items()}  # noqa: E731
    data = {"results": {"bindings": [
        b(m="http://www.wikidata.org/entity/Q1", mLabel="Grasberg mine", coord="Point(137.11 -4.05)", iso3="IDN", productLabel="copper",
          operatorLabel="Freeport-McMoRan", inception="1972-01-01T00:00:00Z", links="12", article="https://en.wikipedia.org/wiki/Grasberg_mine"),
        b(m="http://www.wikidata.org/entity/Q1", mLabel="Grasberg mine", coord="Point(137.11 -4.05)", iso3="IDN", productLabel="gold", links="12"),
        b(m="http://www.wikidata.org/entity/Q2", mLabel="Q2", coord="Point(1 1)", iso3="IDN", productLabel="copper", links="2"),
        b(m="http://www.wikidata.org/entity/Q3", mLabel="Sand pit", coord="Point(1 1)", iso3="NZL", productLabel="sand", links="2"),
    ]}}
    p = tmp_path / "wikidata_mines.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    got = mc.read_wikidata(p)
    assert len(got) == 1
    g = got[0]
    assert g["metal"] == "copper" and g["also"] == ["gold"] and g["opened"] == 1972 and g["operator"] == "Freeport-McMoRan"


def _f(name, lon, lat, **p):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": {"name": name, **p}}


def test_merge_keeps_one_dot_per_mine():
    layers = {
        "typed": [_f("Macraes", 170.430, -45.385, metal="gold", output=4.0, year=2024, owners="OceanaGold (100%)", opened=1990)],
        "production": [_f("Macraes", 170.43, -45.38, metal="gold", output=4.5, year=2020, series='[[2019,4.1],[2020,4.5]]', area_km2=12.0),
                       _f("Escondida", -69.07, -24.27, metal="copper", output=1180000, year=2020, opened=1990),
                       _f("Spence", -69.3, -22.8, metal="copper", output=200000, year=2020)],
        "wikidata": [_f("Escondida mine", -69.10, -24.25, metal="copper", operator="BHP", wiki="https://en.wikipedia.org/wiki/Escondida"),
                     _f("Far away", 10, 10, metal="gold")],
    }
    out = {f["properties"]["name"]: f["properties"] for f in merge_step.merge(layers, this_year=2026)}
    assert set(out) == {"Macraes", "Escondida", "Spence", "Far away"}
    m = out["Macraes"]
    assert m["output"] == 4.0 and m["year"] == 2024 and m["area_km2"] == 12.0 and m["series"] == '[[2019,4.1],[2020,4.5]]'
    assert m["found"] == "Typed in + Open mine production database" and m["years"] == 36 and m["size"] == 1.0
    e = out["Escondida"]
    assert e["operator"] == "BHP" and e["wiki"].endswith("Escondida") and e["rank"] == 1 and "Wikidata" in e["found"]
    assert out["Spence"]["rank"] == 2 and 0 < out["Spence"]["size"] < 1
    assert "size" not in out["Far away"]


def test_merge_step_in_build():
    con = duckdb.connect()
    con.execute("ATTACH ':memory:' AS src")
    con.execute("CREATE TABLE src.raw_layers (layer_id VARCHAR, name VARCHAR, description VARCHAR, kind VARCHAR, feature_count INTEGER, "
                "source_id VARCHAR, vintage VARCHAR, geojson VARCHAR)")
    fc = json.dumps({"type": "FeatureCollection", "features": [_f("Escondida", -69.07, -24.27, metal="copper", output=1180000, year=2020)]})
    con.execute("INSERT INTO src.raw_layers VALUES ('mines_production', 'x', '', 'point', 1, 'mine_production', '2026', ?)", [fc])
    n = merge_step.prepare(con)
    assert n == len(spec.typed()) + 1
    got = con.execute("SELECT layer_id, feature_count FROM src.raw_layers").fetchall()
    assert got == [("big_mines", n)]


def test_typed_and_lead_times_are_valid():
    assert spec.validate() == []
    assert spec.metal_of("Sub-bituminous coal") == "coal" and spec.metal_of("PGM") == "pgm" and spec.metal_of("sand") is None


def test_gem_readers_as_published(tmp_path):
    """GEM's iron ore tracker gives a 'Coordinates' cell and one production column per year; the
    coal tracker lists a mine once per part, with production in Mtpa beside output in short tons."""
    wb = openpyxl.Workbook()
    wb.active.title = "About"
    ws = wb.create_sheet("Main Data")
    ws.append(["GEM asset ID", "Asset name (English)", "Coordinates", "Country/area", "Production 2025 (ttpa)", "Production 2024 (ttpa)",
               "Design capacity (ttpa)", "Operating status", "Start date", "Stop date", "Owner (English)", "Parent (English)"])
    ws.append(["A1", "Taharoa Mine", "-38.17328, 174.70796", "New Zealand", None, 2100, 3000, "operating", 1972, None,
               "Taharoa Ironsands Ltd", "Taharoa Ironsands Ltd [100%]"])
    wb.save(tmp_path / "iron.xlsx")
    t = mc.read_gem(tmp_path / "iron.xlsx", "iron", 1e3)[0]
    assert round(t["lat"], 2) == -38.17 and t["output"] == 2_100_000 and t["year"] == 2024 and t["capacity"] == 3_000_000
    assert t["owners"] == "Taharoa Ironsands Ltd" and t["opened"] == 1972

    wb = openpyxl.Workbook()
    wb.active.title = "README"
    ws = wb.create_sheet("Non-closed mines")
    ws.append(["GEM Mine ID", "Country / Area", "Mine Name", "Status", "Status Detail", "Owners", "Parent Company", "Capacity (Mtpa)",
               "Production (Mtpa)", "Year of Production", "Coal Output (Annual, Mst)", "Mine Type", "Opening Year", "Latitude", "Longitude"])
    ws.append(["M1", "New Zealand", "Awaroa Coal Mine", "Proposed", "Permitted", "BT Mining", "Bathurst", None, None, None, None,
               "Surface", None, -37.59, 175.07])
    ws.append(["M1", "New Zealand", "Awaroa Coal Mine", "Operating", None, "BT Mining", "Bathurst", None, 0.49, 2024, 0.54,
               "Surface", 1958, -37.59, 175.07])
    wb.save(tmp_path / "coal.xlsx")
    a = mc.read_gem(tmp_path / "coal.xlsx", "coal", 1e6)[0]
    assert a["output"] == 490_000 and a["year"] == 2024 and a["status"] == "operating" and a["opened"] == 1958
