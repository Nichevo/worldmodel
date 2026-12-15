"""Big oil and gas fields (Sodir, NSTA, MBIE, GEM, Wikidata and the typed list), the build's merge
of them, GEM steel and cement plants, OpenStreetMap industry grounds and mine outlines."""

import json
import re
import struct

import duckdb
import openpyxl
from worldmodel_contract import fields as spec
from worldmodel_data import fields as merge_step
from worldmodel_data.connectors import extractive
from worldmodel_data.connectors import fields as fc
from worldmodel_data.connectors import plants as pc

SQUARE = {"type": "Polygon", "coordinates": [[[2.0, 60.0], [2.2, 60.0], [2.2, 60.2], [2.0, 60.2], [2.0, 60.0]]]}


def _write_csv(path, head, rows):
    path.write_text("\n".join([",".join(head)] + [",".join(str(c) for c in r) for r in rows]), encoding="utf-8")


def test_contract_is_valid():
    assert spec.validate() == []
    assert spec.kind_of("Oil and gas") == "both" and spec.kind_of("GAS/CONDENSATE") == "gas" and spec.kind_of("oil") == "oil"
    assert spec.status_of("Producing") == "producing" and spec.status_of("Shut down") == "shut"
    nz = spec.typed_by_name("NZL")
    assert "maui" in nz and "maari & manaia" in nz


def test_read_sodir(tmp_path):
    feat = {"type": "Feature", "geometry": SQUARE,
            "properties": {"fldName": "JOHAN SVERDRUP", "fldNpdidField": 26376286, "fldCurrentActivitySatus": "Producing",
                           "fldHcType": "OIL", "cmpLongName": "Equinor Energy AS", "fldDiscoveryYear": 2010,
                           "fldFactPageUrl": "https://factpages.sodir.no/x"}}
    (tmp_path / "sodir_fields.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [feat]}), encoding="utf-8")
    _write_csv(tmp_path / "field_production_yearly.csv",
               ["prfInformationCarrier", "prfYear", "prfPrdOilNetMillSm3", "prfPrdGasNetBillSm3", "prfPrdNGLNetMillSm3", "prfPrdCondensateNetMillSm3"],
               [["JOHAN SVERDRUP", 2020, 20, 0.5, 0, 0], ["JOHAN SVERDRUP", 2025, 40, 1.0, 0, 0], ["JOHAN SVERDRUP", 2026, 10, 0.2, 0, 0]])
    _write_csv(tmp_path / "field_reserves.csv", ["fldName", "fldVersion", "fldRemainingOE", "fldRecoverableOE"],
               [["JOHAN SVERDRUP", 2024, 300, 500], ["JOHAN SVERDRUP", 2025, 280, 500]])
    fields, rows = fc.read_sodir(tmp_path, 2026)
    f = fields[0]
    assert f["name"] == "Johan Sverdrup" and f["status"] == "producing" and f["found_year"] == 2010 and f["first"] == 2020
    assert f["year"] == 2025 and round(f["oil_kbd"]) == 689  # 40 million m³ a year
    assert round(f["gas_mcmd"], 2) == 2.74 and f["reserves_year"] == 2025 and round(f["reserves_mboe"]) == 1761
    assert f["series"][0][0] == 2020 and len(f["series"]) == 2  # the part year 2026 left out
    assert rows[0][0] == spec.OUTLINES and rows[0][3] == 1
    props = fc.field_feature(f, "sodir")["properties"]
    assert props["found"] == 2010 and props["boe_kbd"] > 689


def test_read_nsta(tmp_path):
    feat = {"type": "Feature", "geometry": SQUARE,
            "properties": {"FIELDNAME": "CLAIR", "FIELDTYPE": "OIL", "STATUS": "PRODUCING", "DISC_DATE": "1977/03",
                           "PROD_DATE": "2005/02", "CURR_OPER": "BP EXPLORATION", "CURRLIC": "BP EXPLORATION", "EQUITY": 45.1,
                           "CURRLIC2": "SHELL UK", "EQUITY2": 28}}
    (tmp_path / "nsta_fields.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [feat]}), encoding="utf-8")
    (tmp_path / "nsta_pprs_years.json").write_text(json.dumps([
        {"FIELDNAME": "CLAIR", "PERIODYR": 2024, "months": 12, "oil_m3": 3e6, "cond_m3": 0, "agas_ksm3": 3.65e5, "dgas_ksm3": 0},
        {"FIELDNAME": "CLAIR", "PERIODYR": 2025, "months": 7, "oil_m3": 2e6, "cond_m3": 0, "agas_ksm3": 1e5, "dgas_ksm3": 0}]), encoding="utf-8")
    fields, rows = fc.read_nsta(tmp_path)
    f = fields[0]
    assert f["name"] == "Clair" and f["found_year"] == 1977 and f["first"] == 2005 and f["year"] == 2024
    assert round(f["oil_kbd"], 1) == 51.7 and round(f["gas_mcmd"], 2) == 1.0
    assert f["owners"].startswith("Bp Exploration 45.1%") or f["owners"].startswith("BP Exploration 45.1%")
    assert rows[0][4]["first"] == "2005-02"


def test_read_nz(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = "Contents"
    oil = wb.create_sheet("Oil and Condensate")
    oil.append(["Oil and condensate reserves as at 1 January 2026"])
    oil.append(["Field", "Remaining 2P", None, "Ultimate recoverable 2P", None])
    oil.append([None, "Mm³", "MMbbl", "Mm³", "MMbbl"])
    oil.append(["Maari & Manaia", 1.0, 6.3, 7.0, 44.0])
    oil.append(["Nowhere field", 1.0, 1.0, 1.0, 1.0])
    oil.append(["Total", 9, 9, 9, 9])
    gas = wb.create_sheet("Gas")
    gas.append(["Field", "Remaining 2P", None, "Ultimate recoverable 2P", None])
    gas.append([None, "Bscf", "PJ", "Bscf", "PJ"])
    gas.append(["Pohokura", 300, 330, 1000, 1100])
    prof = wb.create_sheet("Gas Production Profile (PJ)")
    prof.append(["Field", 2026, 2027, 2028])
    prof.append(["Pohokura", 30, 25, 20])
    oprof = wb.create_sheet("Oil Production Profile (MMbbl)")
    oprof.append(["Field", 2026, 2027])
    oprof.append(["Maari & Manaia", 1.2, 1.0])
    p = tmp_path / "petroleum-reserves-1-jan-2026.xlsx"
    wb.save(p)
    got = {f["name"]: f for f in fc.read_nz(p)}
    assert set(got) == {"Pohokura", "Maari and Manaia"} or set(got) == {"Pohokura", "Maari & Manaia"} or len(got) == 2
    po = got["Pohokura"]
    assert po["reserves_year"] == 2026 and round(po["reserves_mboe"], 1) == round(330 / spec.GJ_PER_BOE, 1)
    assert po["year"] == 2026 and po["forecast"] and round(po["gas_mcmd"], 2) == round(30 * fc.PJ_TO_MCM / 365, 2)
    assert [y for y, _ in po["outlook"]] == [2026, 2027, 2028]
    mm = next(f for n, f in got.items() if n != "Pohokura")
    assert round(mm["oil_kbd"], 2) == round(1.2 * 1000 / 365, 2) and mm["reserves_mboe"] == 6.3


def test_gem_quantities():
    assert round(fc.gem_quantity(10, "million bbl/y", "production", "oil")[1], 1) == 27.4
    assert fc.gem_quantity(3, "bcm/y", "production", "gas")[0] == "gas_mcmd"
    assert round(fc.gem_quantity(500, "mmcf/d", "production", "gas")[1], 2) == 14.16
    assert fc.gem_quantity(100, "million bbl", "reserves", "oil") == ("reserves_mboe", 100)
    assert fc.gem_quantity(1, "furlongs", "production", "oil") is None


def test_read_gem(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = "About"
    main = wb.create_sheet("Main data")
    main.append(["Unit ID", "Unit Name", "Country/Area", "Status", "Fuel type", "Operator", "Owner(s)", "Parent(s)", "Discovery year",
                 "FID Year", "Production start year", "Latitude", "Longitude", "Onshore/Offshore", "Basin", "Wiki URL"])
    main.append(["OG1", "Tupi", "Brazil", "operating", "oil and gas", "Petrobras", "Petrobras 65%", "", 2006, 2008, 2010,
                 -25.4, -42.9, "offshore", "Santos", "https://www.gem.wiki/Tupi"])
    main.append(["OG2", "No place", "Brazil", "discovered", "oil", "", "", "", 2020, None, None, None, None, "", "", ""])
    prod = wb.create_sheet("Production & reserves")
    prod.append(["Unit ID", "Production/reserves", "Fuel description", "Quantity (converted)", "Units (converted)", "Data year"])
    prod.append(["OG1", "production", "oil", 300, "million bbl/y", 2023])
    prod.append(["OG1", "production", "oil", 200, "million bbl/y", 2022])
    prod.append(["OG1", "production", "gas", 10, "bcm/y", 2023])
    prod.append(["OG1", "reserves", "oil", 5000, "million bbl", 2023])
    wb.save(tmp_path / "goget.xlsx")
    got = fc.read_gem(tmp_path / "goget.xlsx")
    assert len(got) == 1
    t = got[0]
    assert t["name"] == "Tupi" and t["country"] == "BRA" and t["kind"] == "both" and t["setting"] == "offshore"
    assert t["found_year"] == 2006 and t["fid"] == 2008 and t["first"] == 2010 and t["year"] == 2023
    assert round(t["oil_kbd"]) == 822 and round(t["gas_mcmd"], 1) == 27.4 and t["reserves_mboe"] == 5000


def test_read_wikidata(tmp_path):
    b = lambda **kw: {k: {"value": v} for k, v in kw.items()}
    data = {"results": {"bindings": [
        b(f="http://www.wikidata.org/entity/Q1", fLabel="Ghawar Field", coord="Point(49.3 25.4)", iso3="SAU",
          k="http://www.wikidata.org/entity/Q211748", operatorLabel="Saudi Aramco", found="1948-01-01T00:00:00Z",
          image="http://commons.wikimedia.org/wiki/Special:FilePath/Ghawar%20field.jpg"),
        b(f="http://www.wikidata.org/entity/Q2", fLabel="Q2", coord="Point(1 1)", iso3="SAU", k="http://www.wikidata.org/entity/Q211748"),
    ]}}
    p = tmp_path / "wikidata_fields.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    got = fc.read_wikidata(p)
    assert len(got) == 1
    g = got[0]
    assert g["kind"] == "oil" and g["found_year"] == 1948 and g["operator"] == "Saudi Aramco" and g["image"] == "Ghawar field.jpg"


def _f(name, lon, lat, **p):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": {"name": name, **p}}


def test_merge_keeps_one_dot_per_field():
    layers = {
        "typed": [_f("Johan Sverdrup", 2.8, 58.85, kind="oil", country="NOR", found=2010, fid=2015, first=2019, status="producing")],
        "sodir": [_f("Johan Sverdrup", 2.79, 58.86, kind="oil", country="NOR", oil_kbd=690.0, gas_mcmd=2.7, boe_kbd=707.0, year=2025,
                     series="[[2020,500],[2025,707]]", reserves_mboe=1700.0, status="producing", operator="Equinor")],
        "gem": [_f("Johan Sverdrup oil field", 2.81, 58.84, kind="oil", country="NOR", oil_kbd=600.0, boe_kbd=600.0, year=2023,
                   operator="Equinor Energy", owners="Equinor 42.6%"),
                _f("Tupi", -42.9, -25.4, kind="both", country="BRA", oil_kbd=822.0, gas_mcmd=27.4, boe_kbd=994.0, year=2023)],
        "wikidata": [_f("Far away field", 10, 10, kind="gas", country="NGA")],
    }
    out = {f["properties"]["name"]: f["properties"] for f in merge_step.merge(layers, this_year=2026)}
    assert set(out) == {"Johan Sverdrup", "Tupi", "Far away field"}
    js = out["Johan Sverdrup"]
    assert js["year"] == 2025 and js["boe_kbd"] == 707.0 and js["operator"] == "Equinor" and js["owners"] == "Equinor 42.6%"
    assert js["fid"] == 2015 and js["series"] == "[[2020,500],[2025,707]]" and "Sodir" in js["found_by"]
    assert out["Tupi"]["rank"] == 1 and out["Johan Sverdrup"]["rank"] == 2 and out["Tupi"]["size"] == 1.0
    assert js["years_left"] == round(1700 * 1000 / (707 * 365), 1)


def test_merge_step_in_build():
    con = duckdb.connect()
    con.execute("ATTACH ':memory:' AS src")
    con.execute("CREATE TABLE src.raw_layers (layer_id VARCHAR, name VARCHAR, description VARCHAR, kind VARCHAR, feature_count INTEGER, "
                "source_id VARCHAR, vintage VARCHAR, geojson VARCHAR)")
    assert merge_step.prepare(con) == 0
    fcoll = json.dumps({"type": "FeatureCollection", "features": [_f("Tupi", -42.9, -25.4, kind="both", country="BRA", boe_kbd=994.0, year=2023)]})
    con.execute("INSERT INTO src.raw_layers VALUES ('fields_gem', 'x', '', 'point', 1, 'gem_oil_gas_fields', '2026', ?)", [fcoll])
    n = merge_step.prepare(con)
    assert n >= len(spec.typed()) + 1 - 5  # basin plays and duplicates may fold together
    got = con.execute("SELECT layer_id, feature_count, source_id FROM src.raw_layers").fetchall()
    assert got == [("big_fields", n, "gem_oil_gas_fields")]


def test_read_plants(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Plant data"
    ws.append(["Plant ID", "Plant name (English)", "Country/Area", "Coordinates", "Owner (English)", "Parent", "Wiki URL"])
    ws.append(["P1", "Glenbrook steel mill", "New Zealand", "-37.20, 174.73", "NZ Steel", "BlueScope", "https://www.gem.wiki/G"])
    ws.append(["P2", "Nowhere", "China", "", "X", "", ""])
    cap = wb.create_sheet("Plant capacities and status")
    cap.append(["Plant ID", "Status", "Start date", "Nominal crude steel capacity (ttpa)", "Nominal BOF steel capacity (ttpa)",
                "Nominal EAF steel capacity (ttpa)", "Nominal DRI capacity (ttpa)", "Nominal BF capacity (ttpa)", "Main production equipment"])
    cap.append(["P1", "operating", 1968, 650, 0, 0, 650, 0, "DRI; BOF"])
    wb.save(tmp_path / "steel.xlsx")
    got = pc.read_plants(tmp_path / "steel.xlsx", "steel")
    assert len(got) == 1
    g = got[0]
    assert g["name"] == "Glenbrook steel mill" and g["country"] == "NZL" and round(g["lat"], 2) == -37.2
    assert g["capacity"] == 650 and g["status"] == "operating" and g["opened"] == 1968 and g["route"] == "dri"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["GEM Plant ID", "Plant name", "Country", "Latitude", "Longitude", "Operating status", "Cement capacity (millions metric tonnes per annum)",
               "Clinker capacity (millions metric tonnes per annum)", "Plant type", "Start year"])
    ws.append(["C1", "Portland", "New Zealand", -35.78, 174.33, "operating", 1.0, 0.8, "integrated", 1916])
    wb.save(tmp_path / "cement.xlsx")
    c = pc.read_plants(tmp_path / "cement.xlsx", "cement")[0]
    assert c["capacity"] == 1.0 and c["clinker"] == 0.8 and c["route"] == "integrated" and c["opened"] == 1916


def test_industry_rows():
    body = {"elements": [
        {"type": "node", "id": 1, "lat": 58.8, "lon": 2.8, "tags": {"man_made": "offshore_platform", "name": "Sverdrup P1"}},
        {"type": "way", "id": 2, "tags": {"man_made": "works", "product": "cement", "name": "Portland works"},
         "geometry": [{"lat": -35.78, "lon": 174.33}, {"lat": -35.78, "lon": 174.34}, {"lat": -35.79, "lon": 174.34},
                      {"lat": -35.79, "lon": 174.33}, {"lat": -35.78, "lon": 174.33}]},
        {"type": "way", "id": 3, "tags": {"man_made": "works", "product": "bread"},
         "geometry": [{"lat": 0, "lon": 0}, {"lat": 0, "lon": 0.01}, {"lat": 0.01, "lon": 0.01}, {"lat": 0, "lon": 0}]},
    ]}
    rows = {r[1]: r for r in pc.industry_rows(body)}
    assert set(rows) == {"n1", "w2"}
    assert rows["n1"][4]["kind"] == "oil and gas" and rows["n1"][4]["platform"] is True
    assert rows["w2"][4]["kind"] == "cement" and rows["w2"][3] in (1, 2) and rows["w2"][0] == spec.SITES


def test_mine_outline_polygons():
    ring = [(0.0, 0.0), (0.01, 0.0), (0.01, 0.01), (0.0, 0.01), (0.0, 0.0)]
    wkb = struct.pack("<BII", 1, 3, 1) + struct.pack("<I", len(ring)) + b"".join(struct.pack("<dd", *p) for p in ring)
    polys = extractive.wkb_polygons(wkb)
    assert polys["type"] in ("Polygon", "MultiPolygon")
    first = polys["coordinates"][0] if polys["type"] == "Polygon" else polys["coordinates"][0][0]
    assert first[0] == [0.0, 0.0] and first[0] == first[-1]


def test_wikidata_asks_one_kind_at_a_time(tmp_path, monkeypatch):
    """Each kind of field asked on its own, as a quick list and then details in batches (the query
    service stops queries at 60 s with HTTP 500; on 13 December 2026 oil fields alone hit that)."""
    import httpx
    from urllib.parse import parse_qs, urlsplit

    monkeypatch.setattr(fc.time, "sleep", lambda s: None)
    monkeypatch.setattr("worldmodel_data.connectors.base.time.sleep", lambda s: None)
    monkeypatch.setattr(fc, "WIKIDATA_BATCH", 2)
    asked, failed_once = [], set()
    ent = "http://www.wikidata.org/entity/"

    def handler(request):
        q = parse_qs(urlsplit(str(request.url)).query)["query"][0]
        if "VALUES ?f" in q:  # details for a batch
            ids = re.findall(r"wd:(\w+)", q)
            assert 1 <= len(ids) <= 2
            asked.append(("detail", tuple(ids)))
            rows = [{"f": {"value": ent + x}, "fLabel": {"value": f"Field {x}"}, "operatorLabel": {"value": "Op"}} for x in ids]
            return httpx.Response(200, json={"results": {"bindings": rows}})
        k = re.search(r"wdt:P31 wd:(\w+)", q).group(1)
        asked.append(("list", k))
        if k == "Q1349255" and k not in failed_once:  # one kind times out once, then answers
            failed_once.add(k)
            return httpx.Response(500)
        rows = [{"f": {"value": f"{ent}X{k}{n}"}, "coord": {"value": "Point(1 2)"}, "iso3": {"value": "NOR"},
                 "links": {"value": "3"}} for n in range(3)]
        return httpx.Response(200, json={"results": {"bindings": rows}})

    c = fc.WikidataFields(client=httpx.Client(transport=httpx.MockTransport(handler)))
    c.download(tmp_path, "2026-12")
    lists = [a for a in asked if a[0] == "list"]
    assert sorted({k for _, k in lists}) == sorted(fc.WIKIDATA_CLASSES) and len(lists) == len(fc.WIKIDATA_CLASSES) + 1
    assert sum(a[0] == "detail" for a in asked) == 2 * len(fc.WIKIDATA_CLASSES)  # 3 fields in batches of 2
    con = duckdb.connect()
    c.stage(con, tmp_path, "2026-12", "2026-12")
    assert c.layers[0]["feature_count"] == 3 * len(fc.WIKIDATA_CLASSES)
    got = fc.read_wikidata(tmp_path / "wikidata_fields_Q211748.json")
    assert got[0]["operator"] == "Op" and got[0]["kind"] == "oil" and got[0]["country"] == "NOR"


def test_read_gem_as_published(tmp_path):
    """The tracker as GEM hands it out: production and reserves on sheets of their own (the sheet
    name says which), project-level sheets beside the field ones, fuels split over several rows."""
    wb = openpyxl.Workbook()
    wb.active.title = "About"
    main = wb.create_sheet("Field-level main data")
    main.append(["Unit ID", "Unit Name", "Fuel type", "Country/Area", "Status", "Discovery year", "FID Year", "Production start year",
                 "Operator", "Owner(s)", "Parent(s)", "Wiki URL (field)", "Latitude", "Longitude", "Onshore/Offshore", "Basin"])
    main.append(["OG1", "Kupe Oil and Gas Field (New Zealand)", "oil and gas", "New Zealand", "operating", 1986, None, 2009,
                 "Beach Energy", "Beach 50%", "", "", -39.86, 174.12, "offshore", "Taranaki"])
    res = wb.create_sheet("Field-level reserves data")
    res.append(["Unit ID", "Unit Name", "Country/Area", "Fuel description", "Reserves classification", "Quantity", "Units",
                "Quantity (converted)", "Units (converted)", "Data Year"])
    res.append(["OG1", "Kupe", "New Zealand", "oil and condensate", "2P reserves", 28, "million bbl", 28, "million bbl", 2022])
    res.append(["OG1", "Kupe", "New Zealand", "gas", "2P reserves", 155.2, "bcf", 4394.8, "million m³", 2022])
    res.append(["OG1", "Kupe", "New Zealand", "oil", "original oil in place", 900, "million bbl", 900, "million bbl", 2022])
    prod = wb.create_sheet("Field-level production data")
    prod.append(["Unit ID", "Unit Name", "Country/Area", "Fuel description", "Quantity (original)", "Units (original)",
                 "Quantity (converted)", "Units (converted)", "Data Year"])
    prod.append(["OG1", "Kupe", "New Zealand", "liquids", 0.54, "million boe/y", 0.54, "million boe/y", 2022])
    prod.append(["OG1", "Kupe", "New Zealand", "gas", 15.24, "bcf/y", 431.6, "million m³/y", 2022])
    prod.append(["OG1", "Kupe", "New Zealand", "sales gas", 14, "bcf/y", 400, "million m³/y", 2022])
    proj = wb.create_sheet("Project-level production data")
    proj.append(["Unit ID", "Project Name", "Fuel description", "Quantity (converted)", "Units (converted)", "Data Year"])
    proj.append(["OG1", "Kupe project", "oil", 999, "million bbl/y", 2023])
    wb.save(tmp_path / "Global-Oil-and-Gas-Extraction-Tracker-March-2026.xlsx")
    k = fc.read_gem(tmp_path / "Global-Oil-and-Gas-Extraction-Tracker-March-2026.xlsx")[0]
    assert k["year"] == 2022 and round(k["oil_kbd"], 2) == 1.48  # liquids in boe count as oil; the project sheet is left out
    assert round(k["gas_mcmd"], 3) == round(431.6 / 365, 3)  # gas and sales gas overlap: the bigger one
    assert round(k["reserves_mboe"]) == 28 + round(4394.8 * spec.BOE_PER_KSM3_GAS / 1000)  # oil in place is not reserves
    assert fc.reserves_rank("Remaining reserves") > fc.reserves_rank("2P reserves") > fc.reserves_rank("EUR")
    assert fc.reserves_rank("volume in place") is None


def test_read_plants_as_published(tmp_path):
    """GEM's steel tracker: a 'SOE status' heading before the real status, a yearly production sheet,
    owners with share marks."""
    wb = openpyxl.Workbook()
    wb.active.title = "About"
    wb.create_sheet("Metadata").append(["GEM plant ID", "Plant name (English)", "Status", "What it means"])
    ws = wb.create_sheet("Plant data")
    ws.append(["GEM plant ID", "Plant name (English)", "Owner", "SOE status", "Parent (English)", "Country/area", "Coordinates",
               "GEM wiki page", "Plant age", "Start date", "Main production equipment"])
    ws.append(["P1", "Glenbrook", "New Zealand Steel Ltd", "n/a", "BlueScope Steel Ltd [100.0%]", "New Zealand", "-37.20688, 174.7281",
               "", 57, "1969", "BF; BOF"])
    cap = wb.create_sheet("Plant capacities and status")
    cap.append(["GEM plant ID", "Plant name (English)", "Country/area", "Main production equipment", "Status", "Start date",
                "Nominal crude steel capacity (ttpa)", "Nominal BOF steel capacity (ttpa)", "Nominal EAF steel capacity (ttpa)",
                "Nominal BF capacity (ttpa)", "Nominal DRI capacity (ttpa)"])
    cap.append(["P1", "Glenbrook", "New Zealand", "BF; BOF", "operating", "1969", 1320, 1320, "N/A", 652, "N/A"])
    prod = wb.create_sheet("Plant production")
    prod.append(["GEM plant ID", "Plant name (English)", "Type of production", 2023, 2024])
    prod.append(["P1", "Glenbrook", "Crude steel", 600, 610])
    wb.save(tmp_path / "steel.xlsx")
    g = pc.read_plants(tmp_path / "steel.xlsx", "steel")[0]
    assert g["status"] == "operating" and g["capacity"] == 1320 and g["iron"] == 652 and g["route"] == "bf"
    assert g["owners"] == "New Zealand Steel Ltd / BlueScope Steel Ltd" and g["opened"] == 1969
    assert pc.owners_text("A Ltd [60.0%]; B Ltd [40.0%]", "A Ltd") == "A Ltd / B Ltd"


def test_gem_sources_say_where_to_get_the_file(tmp_path):
    from pathlib import Path

    import pytest
    from worldmodel_data.connectors import mines as mc
    from worldmodel_data.connectors.base import ConnectorError

    for cls in (fc.GEMOilGasFields, pc.GEMSteelPlants, pc.GEMCementPlants, mc.GEMIronMines, mc.GEMCoalMines):
        with pytest.raises(ConnectorError, match="load.bat"):
            cls().download(tmp_path, "2026-01")
    assert pc.gem_release([Path("Global Iron Ore Mines Tracker - September 2026 - Standard Copy (V1).xlsx")]) == "2026-09"
    assert pc.gem_release([Path("Global-Oil-and-Gas-Extraction-Tracker-March-2026.xlsx")]) == "2026-03"
    assert pc.gem_release([Path("Global Coal Mine Tracker, August 2026.xlsx")]) == "2026-08"
    assert pc.gem_release([Path("GEM-GGIT-Gas-Pipelines-2026-10.xlsx")]) == "2026-10"


def test_wikidata_list_query_keeps_its_written_order():
    """Left to the planner, the oil field list started from every country code and ran past the
    60 s limit (HTTP 500, 15 Dec 2026); in the written order it takes seconds."""
    from worldmodel_data.connectors import fields as fc

    q = fc.WIKIDATA_LIST % "Q211748"
    assert 'hint:Query hint:optimizer "None"' in q
    assert q.index("wdt:P31 wd:Q211748") < q.index("wdt:P625") < q.index("wdt:P298")
