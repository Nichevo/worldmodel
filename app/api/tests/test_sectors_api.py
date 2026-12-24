"""Sectors endpoints on a copy of the sample warehouse with a few made-up sector rows
added: the list, one sector's rankings, concentration, routes, reliance and prices,
the cars and EV battery extras, and one country's trade by chapter."""

import json
import shutil
from datetime import date

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import main
from worldmodel_api.warehouse import SAMPLE, Warehouse
from worldmodel_api import core


def add_sector_rows(path):
    """Made-up bauxite, alumina, lithium, chip and dairy figures, enough to draw every part of the pages."""
    con = duckdb.connect(str(path))
    rows = []

    def put(e, ind, y, v, bd="", src="baci", freq="A", month=1):
        rows.append((e, ind, date(y, month, 1), freq, bd, "central", src, "t", float(v), "E"))

    for y in (2021, 2022, 2023):
        k = 1 + (y - 2021) / 10
        put("AUS", "sx_bauxite", y, 600e6 * k)
        put("GIN", "sx_bauxite", y, 900e6 * k)
        put("AUS", "sx_bauxite", y, 500e6 * k, "partner=CHN")
        put("GIN", "sx_bauxite", y, 850e6 * k, "partner=CHN")
        put("AUS", "sxq_bauxite", y, 12e6)
        put("GIN", "sxq_bauxite", y, 20e6)
        put("CHN", "sm_bauxite", y, 1400e6 * k)
        put("CHN", "smq_bauxite", y, 30e6)
        put("NZL", "sm_alumina", y, 400e6)
        put("NZL", "smq_alumina", y, 650e3)
        put("AUS", "sp_bauxite", y, 100e6, src="usgs_mcs")
        put("CHN", "sp_bauxite", y, 90e6, src="usgs_mcs")
        put("GIN", "sp_bauxite", y, 97e6, src="wmd")
        put("CHN", "sp_bauxite", y, 1, src="wmd")  # a worse-ranked source does not replace USGS
        put("AUS", "sp_lithium_raw", y, 86e3, src="usgs_mcs")
        put("CHL", "sp_lithium_raw", y, 44e3, src="usgs_mcs")
        put("AUS", "sp_iron_ore", y, 960e6, src="usgs_mcs")  # the ore's weight, two countries; the iron in it, three
        put("BRA", "sp_iron_ore", y, 440e6, src="usgs_mcs")
        for e, v in (("AUS", 591e6), ("BRA", 280e6), ("IND", 160e6)):
            put(e, "sp_iron_ore", y, v, src="wmd")
        put("TWN", "sx_chips", y, 180e9)
        put("KOR", "sx_chips", y, 110e9)
        put("NZL", "sx_chips", y, 0.1e9)
        for cc, xv, mv in (("04", 12e9 * k, 0.3e9), ("44", 3e9, 0.2e9), ("87", 0.2e9, 6e9 * k)):
            put("NZL", f"tgx_{cc}", y, xv)
            put("NZL", f"tgm_{cc}", y, mv)
        put("NZL", "tgx_04", y, 4e9, "partner=CHN")
        put("NZL", "tgm_87", y, 2.5e9, "partner=JPN")
        put("NZL", "ev_sales_share", y, 10 + y - 2021, src="iea_ev")
        put("NOR", "ev_sales_share", y, 80 + y - 2021, src="iea_ev")
        put("world", "ev_sales_share", y, 14 + 2 * (y - 2021), src="iea_ev")
    for m in (1, 2):
        put("world", "price_aluminium", 2024, 2200 + m, src="wb_pinksheet", freq="M", month=m)
    for y in range(2014, 2024):  # ten years of monthly prices: 2000 rising 10 a month
        for m in range(1, 13):
            put("world", "price_aluminium", y, 2000 + 10 * ((y - 2014) * 12 + m - 1), src="wb_pinksheet", freq="M", month=m)
            put("world", "pindex_metals", y, 100 + (y - 2014), src="wb_pinksheet", freq="M", month=m)
            put("world", "ffpi_dairy", y, 120 - (y - 2014), src="fao_ffpi", freq="M", month=m)
            put("NZL", "anz_dairy", y, 300, src="anz_cpi", freq="M", month=m)
            # local prices: world sugar 0.30 then rising, US sugar about twice it, EU a little above it
            put("world", "price_sugar", y, 0.30 + 0.01 * (y - 2014), src="wb_pinksheet", freq="M", month=m)
            put("world", "price_sugar_us", y, 0.62 + 0.01 * (y - 2014), src="wb_pinksheet", freq="M", month=m)
            put("world", "price_sugar_eu", y, 0.35, src="wb_pinksheet", freq="M", month=m)
            put("NZL", "anz_dairy_nzd", y, 300 + (y - 2014) * 5 + m, src="anz_cpi", freq="M", month=m)
    for y, v in ((1980, 10), (1981, 10)) + tuple((y, 2) for y in range(1982, 2025)):
        put("USA", "inflation", y, v, src="imf_weo")
    put("AUS", "sr_bauxite", 2023, 3.5e9, src="usgs_mcs")
    for y in range(2018, 2024):  # gallium: China rising from 60% to 98%, with USGS's world total
        put("CHN", "sp_gallium", y, 600e3 + 76e3 * (y - 2018), src="usgs_mcs")
        put("JPN", "sp_gallium", y, 300e3 - 58e3 * (y - 2018), src="usgs_mcs")
        put("RUS", "sp_gallium", y, 100e3 - 18e3 * (y - 2018), src="usgs_mcs")
    put("world", "sp_gallium", 2023, 1_000e3, src="usgs_mcs")
    put("JPN", "sp_gallium", 2024, 11e3, src="usgs_mcs")  # only one country has reported the newest year
    put("world", "ree_price_dy", 2024, 230, src="usgs_mcs")
    put("world", "ree_price_sc", 2025, 820, src="usgs_mcs")
    con.executemany("INSERT INTO observations VALUES (" + ", ".join("?" * 10) + ")", rows)
    for src in sorted({r[6] for r in rows}):
        con.execute("INSERT INTO vintages BY NAME SELECT ? AS source_id, 't' AS vintage, 't' AS release, true AS is_latest", [src])
    inds = {"sx_bauxite": ("US dollars", "baci"), "sxq_bauxite": ("tonnes", "baci"), "sm_bauxite": ("US dollars", "baci"),
            "smq_bauxite": ("tonnes", "baci"), "sm_alumina": ("US dollars", "baci"), "smq_alumina": ("tonnes", "baci"),
            "sp_bauxite": ("tonnes", "usgs_mcs"), "sp_lithium_raw": ("tonnes", "usgs_mcs"), "sp_iron_ore": ("tonnes", "usgs_mcs"), "sp_gallium": ("kilograms", "usgs_mcs"), "sr_bauxite": ("tonnes", "usgs_mcs"),
            "ree_price_dy": ("US$ per kg", "usgs_mcs"), "ree_price_sc": ("US$ per kg", "usgs_mcs"),
            "sx_chips": ("US dollars", "baci"), "ev_sales_share": ("%", "iea_ev"), "price_aluminium": ("US$ per mt", "wb_pinksheet"),
            "tgx_04": ("US dollars", "baci"), "tgm_04": ("US dollars", "baci"), "tgx_44": ("US dollars", "baci"),
            "tgm_44": ("US dollars", "baci"), "tgx_87": ("US dollars", "baci"), "tgm_87": ("US dollars", "baci"),
            "pindex_metals": ("index, 2010 = 100", "wb_pinksheet"), "ffpi_dairy": ("index, 2014-2016 = 100", "fao_ffpi"),
            "anz_dairy": ("index", "anz_cpi"), "anz_dairy_nzd": ("index", "anz_cpi"), "price_sugar": ("US$ per kg", "wb_pinksheet"),
            "price_sugar_us": ("US$ per kg", "wb_pinksheet"), "price_sugar_eu": ("US$ per kg", "wb_pinksheet")}
    for i, (unit, src) in inds.items():
        con.execute("INSERT INTO indicators BY NAME SELECT ? AS indicator_id, ? AS name, '' AS description, 'trade' AS domain, "
                    "? AS unit, 0 AS decimals, ? AS frequency, '' AS breakdowns, 'none' AS agg_method, true AS default_on",
                    [i, i.replace("_", " "), unit, "M" if i.startswith(("price", "pindex", "ffpi", "anz")) else "A"])
        con.execute("INSERT INTO indicator_sources BY NAME SELECT ? AS indicator_id, ? AS source_id, ? AS series, 1.0 AS scale, 1 AS rank",
                    [i, src, i])
    con.execute("INSERT INTO indicator_sources BY NAME SELECT 'sp_bauxite' AS indicator_id, 'wmd' AS source_id, 'sp_bauxite' AS series, 1.0 AS scale, 2 AS rank")
    con.execute("INSERT INTO indicator_sources BY NAME SELECT 'sp_iron_ore' AS indicator_id, 'wmd' AS source_id, 'sp_iron_ore' AS series, 1.0 AS scale, 2 AS rank")
    refs = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [-87.5, 41.7]},
             "properties": {"name": "Whiting (BP)", "country": "USA", "state": "Indiana", "kind": "deep", "kbd": 435, "imports_kbd": 336,
                            "imports_api": 23.8, "imports_sulfur": 3.24, "imports_from": [["Canada", 98]], "imports_year": 2025}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-74.2, 40.6]},
             "properties": {"name": "Linden (Phillips 66)", "country": "USA", "kind": "cracking", "kbd": 275, "imports_kbd": 218,
                            "imports_api": 35.0, "imports_sulfur": 0.34, "imports_from": [["Nigeria", 60]], "imports_year": 2025}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [174.5, -35.8]},
             "properties": {"name": "Marsden Point", "country": "NZL", "kind": "cracking", "status": "closed"}}]
    con.execute("DELETE FROM layers WHERE layer_id = 'refineries'")
    con.execute("INSERT INTO layers BY NAME SELECT 'refineries' AS layer_id, 'Oil refineries' AS name, '' AS description, 'point' AS kind, "
                "'eia_refineries' AS source_id, 't' AS vintage, 3 AS feature_count, ? AS geojson",
                [json.dumps({"type": "FeatureCollection", "features": refs})])
    mines = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [141.9, -12.6]},
              "properties": {"id": "m1", "name": "Weipa", "country": "AUS", "metal": "bauxite", "output": 35e6, "year": 2023, "rank": 1,
                             "size": 1.0, "owners": "Rio Tinto (100%)", "opened": 1963, "years": 63, "series": "[[2022,34000000],[2023,35000000]]",
                             "found": "Typed in"}},
             {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-13.6, 11.2]},
              "properties": {"id": "m2", "name": "Sangaredi", "country": "GIN", "metal": "bauxite", "output": 14e6, "year": 2023, "rank": 2, "size": 0.63}},
             {"type": "Feature", "geometry": {"type": "Point", "coordinates": [116.06, -33.86]},
              "properties": {"id": "m3", "name": "Greenbushes", "country": "AUS", "metal": "lithium", "also": "tin", "output": 220000, "year": 2024,
                             "rank": 1, "size": 1.0, "status": "operating"}},
             {"type": "Feature", "geometry": {"type": "Point", "coordinates": [116.0, -33.0]},
              "properties": {"id": "m4", "name": "Old tin pit", "country": "AUS", "metal": "tin", "status": "closed", "closed": 1990}}]
    con.execute("DELETE FROM layers WHERE layer_id = 'big_mines'")
    con.execute("INSERT INTO layers BY NAME SELECT 'big_mines' AS layer_id, 'Big mines' AS name, '' AS description, 'point' AS kind, "
                "'mine_production' AS source_id, 't' AS vintage, 4 AS feature_count, ? AS geojson",
                [json.dumps({"type": "FeatureCollection", "features": mines})])
    pt = lambda lon, lat, **p: {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": p}  # noqa: E731
    fields = [pt(2.8, 58.85, id="f1", name="Johan Sverdrup", country="NOR", kind="oil", status="producing", setting="offshore",
                 oil_kbd=690.0, gas_mcmd=2.7, boe_kbd=707.0, year=2024, found=2010, fid=2015, first=2019, rank=1, size=1.0,
                 reserves_mboe=1700.0, years_left=6.6, image="Johan Sverdrup field.jpg", found_by="Typed in + Sodir",
                 series=json.dumps([[2019 + i, v] for i, v in enumerate([100, 400, 520, 600, 690, 707])])),
              pt(2.2, 61.2, id="f2", name="Troll", country="NOR", kind="gas", status="producing", setting="offshore", oil_kbd=30.0,
                 gas_mcmd=110.0, boe_kbd=722.0, year=2024, found=1979, fid=1986, first=1995, rank=2,
                 series=json.dumps([[2000 + i, 900 - 15 * i] for i in range(25)])),
              pt(174.0, -39.4, id="f3", name="Pohokura", country="NZL", kind="gas", status="producing", setting="offshore", gas_mcmd=3.0,
                 boe_kbd=19.0, year=2026, forecast=True, found=2000, first=2006, outlook=json.dumps([[2026, 19.0], [2027, 15.0], [2028, 12.0]])),
              pt(10.0, 10.0, id="f4", name="Waiting field", country="NGA", kind="oil", status="found", setting="onshore", found=2008,
                 reserves_mboe=500.0)]
    for i in range(6):  # more North Sea fields that peaked, for the run-down curve
        fields.append(pt(1.0 + i / 10, 57.0, id=f"n{i}", name=f"North {i}", country="GBR", kind="oil", status="producing", setting="offshore",
                         found=1975, fid=1978, first=1980 + i, oil_kbd=20.0, boe_kbd=20.0, year=2024,
                         series=json.dumps([[2000 + k, round(200 * 0.9 ** k, 1)] for k in range(25)])))
    con.execute("DELETE FROM layers WHERE layer_id = 'big_fields'")
    con.execute("INSERT INTO layers BY NAME SELECT 'big_fields' AS layer_id, 'Big oil and gas fields' AS name, '' AS description, 'point' AS kind, "
                "'sodir_fields' AS source_id, 't' AS vintage, ? AS feature_count, ? AS geojson",
                [len(fields), json.dumps({"type": "FeatureCollection", "features": fields})])
    steel = [pt(174.73, -37.2, id="s1", name="Glenbrook", country="NZL", status="operating", route="dri", capacity=650, owners="BlueScope"),
             pt(129.4, 36.0, id="s2", name="Pohang", country="KOR", status="operating", route="bf", capacity=17000)]
    con.execute("DELETE FROM layers WHERE layer_id = 'steel_plants'")
    con.execute("INSERT INTO layers BY NAME SELECT 'steel_plants' AS layer_id, 'Steel plants' AS name, '' AS description, 'point' AS kind, "
                "'gem_steel_plants' AS source_id, 't' AS vintage, 2 AS feature_count, ? AS geojson",
                [json.dumps({"type": "FeatureCollection", "features": steel})])
    con.close()


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("sectors_api")
    path = d / "sectors-sample.duckdb"
    shutil.copy(SAMPLE, path)
    add_sector_rows(path)
    mp = pytest.MonkeyPatch()
    mp.setenv("WORLDMODEL_HOME", str(d))
    mp.setenv("WORLDMODEL_USER_DIR", str(d / "user"))
    old = core.warehouse
    core.warehouse = Warehouse(str(path))
    yield TestClient(main.app)
    core.warehouse = old
    mp.undo()


def test_mineral_leaders(client):
    r = client.get("/api/v1/sectors/leaders").json()
    ga = next(m for m in r["minerals"] if m["stage"] == "gallium")
    # 2023: China 980 t, Japan 10 t, Russia 10 t, of USGS's world total 1,000 t
    assert ga["year"] == 2023 and ga["leader"]["entity_id"] == "CHN" and ga["basis"] == "world"
    assert ga["leader"]["share"] == pytest.approx(98.0) and ga["what"] == "refinery"
    assert ga["then"]["year"] == 2018 and ga["then"]["share"] == pytest.approx(60.0)
    li = next(m for m in r["minerals"] if m["stage"] == "lithium_raw")
    assert li["basis"] == "listed" and li["leader"]["entity_id"] == "AUS" and li["leader"]["share"] == pytest.approx(66.2)
    assert r["minerals"][0]["stage"] == "gallium"  # biggest leader share first
    assert {"entity_id": "CHN", "name": ga["leader"]["name"], "leads": 1} in r["tally"]
    assert "Indium" in r["missing"] and r["half"] == 2
    every = client.get("/api/v1/sectors/leaders?every=true").json()
    baux = next(m for m in every["minerals"] if m["stage"] == "bauxite")
    assert not baux["critical"] and baux["leader"]["entity_id"] == "AUS"
    assert client.get("/api/v1/sectors/leaders?year=2020").json()["minerals"][0]["year"] == 2020


def test_list(client):
    r = client.get("/api/v1/sectors").json()
    assert r["has_trade"] and "metals" in r["groups"]
    alu = next(s for s in r["sectors"] if s["id"] == "aluminium")
    baux = alu["stages"][0]
    assert baux["exports"]["top"] == "GIN" and baux["exports"]["year"] == 2023
    assert baux["production"]["total"] == pytest.approx(287e6)  # one figure a country, from its best source: 100 + 90 + 97 Mt
    assert alu["nz"] is True  # Tiwai Point
    assert any(s["id"] == "semiconductors" for s in r["sectors"])
    # countries only (not the source's own World line), in the newest year most countries have reported
    ga = next(t for s in r["sectors"] for t in s["stages"] if t["id"] == "gallium")
    assert ga["production"]["top"] == "CHN" and ga["production"]["year"] == 2023 and ga["production"]["top_share"] == pytest.approx(98.0)


def test_a_year_few_have_reported_is_not_the_latest(client):
    def gallium(year=""):
        r = client.get(f"/api/v1/sectors/gallium_germanium?country=JPN{year}").json()
        return next(t for t in r["stages"] if t["id"] == "gallium")["production"]
    assert gallium()["year"] == 2023 and gallium()["years"][-1] == 2024
    assert gallium("&year=2024")["year"] == 2024  # still there to pick
    mine = client.get("/api/v1/sectors/by-country?country=JPN").json()["stages"]
    ga = next(s for s in mine if s["stage"] == "gallium")["production"]
    assert ga["year"] == 2023 and ga["of"] == 3


def test_sector_page(client):
    r = client.get("/api/v1/sectors/aluminium?year=2022&country=NZL").json()
    baux = r["stages"][0]
    assert baux["exports"]["year"] == 2022 and baux["exports"]["rows"][0]["entity_id"] == "GIN"
    assert baux["exports"]["rows"][0]["share"] == pytest.approx(60.0)
    prod = {x["entity_id"]: x["value"] for x in baux["production"]["rows"]}
    assert prod["CHN"] == 90e6  # USGS (rank 1) wins over World Mining Data for China
    assert prod["GIN"] == 97e6  # and World Mining Data fills in where USGS has nothing
    y, top3, hhi, n = baux["production"]["concentration"][-1]
    assert n == 3 and top3 == 100.0 and 3000 < hhi < 3500
    assert baux["routes"][0] == {"from": "GIN", "from_name": baux["routes"][0]["from_name"], "to": "CHN",
                                 "to_name": baux["routes"][0]["to_name"], "value": pytest.approx(935e6)}
    assert baux["reserves"]["rows"][0]["entity_id"] == "AUS"
    china = next(x for x in baux["reliance"] if x["entity_id"] == "CHN")
    assert china["reliance"] == pytest.approx(25.0)  # 30 Mt imported of 120 Mt used
    alumina = r["stages"][1]
    assert alumina["country"]["series"]["imports"][-1] == [2023, 400e6]
    assert [p[0] for p in baux["unit_value"]] == [2021, 2022, 2023]
    assert r["prices"][0]["id"] == "price_aluminium" and r["prices"][0]["points"][-1] == ["2024-02", 2202.0]
    assert any(c.get("nz") for c in r["companies"])
    ways = r["routes"][0]  # Ways of making it (contract sector_routes.yaml)
    assert ways["at"] == "aluminium" and [w["id"] for w in ways["list"]] == ["primary", "recycle"]
    assert [w["at"] for w in r["routes"]] == ["aluminium", "bauxite"]
    assert ways["fact_names"]["start"] == "Starts from" and ways["list"][0]["needs"]["power"]["rate"] == 5
    assert client.get("/api/v1/sectors/nothing").status_code == 404


def test_a_mineral_counted_two_ways_keeps_to_one_source(client):
    """USGS weighs the iron ore, World Mining Data the iron in it: one table takes only one of them."""
    d = client.get("/api/v1/sectors/steel").json()
    st = next(s for s in d["stages"] if s["production_indicator"] == "sp_iron_ore")
    assert {r["entity_id"]: r["value"] for r in st["production"]["rows"]} == {"AUS": 591e6, "BRA": 280e6, "IND": 160e6}
    assert "iron in it" in st["production_note"] and st["production_note"].endswith("wmd.")
    assert not any(s["production_note"] for s in d["stages"] if s is not st)


def test_cars_and_batteries(client):
    cars = client.get("/api/v1/sectors/cars").json()
    assert cars["electric"]["ranking"][0]["entity_id"] == "NOR"
    assert cars["electric"]["sales_share"]["NZL"][-1] == [2023, 12]
    bat = client.get("/api/v1/sectors/ev_batteries").json()["battery"]
    lith = next(m for m in bat["materials"] if m["material"] == "lithium")
    assert lith["steps"][0]["top"][0]["entity_id"] == "AUS" and lith["steps"][0]["high"] is True
    assert {r["country"] for r in bat["rules"]} >= {"IDN", "CHN"}
    assert bat["chemistries"][0]["chemistry"] == "NMC 811"


def test_by_country(client):
    r = client.get("/api/v1/sectors/by-country?country=NZL&since=2021").json()
    assert r["year"] == 2023 and r["since"] == 2021
    dairy = next(c for c in r["chapters"] if c["chapter"] == "04")
    assert dairy["exports"] == pytest.approx(14.4e9) and dairy["exports_change"] == pytest.approx(20.0)
    assert dairy["export_partners"][0]["entity_id"] == "CHN"
    cars = next(c for c in r["chapters"] if c["chapter"] == "87")
    assert cars["balance"] < 0 and cars["import_partners"][0]["entity_id"] == "JPN"
    chips = next(s for s in r["stages"] if s["stage"] == "chips")
    assert chips["exports"]["rank"] == 3 and chips["exports"]["of"] == 3
    assert r["totals"][-1][0] == 2023


def test_overview(client):
    r = client.get("/api/v1/sectors/overview").json()
    metals = next(g for g in r["board"] if g["id"] == "metals")
    alu = next(x for x in metals["items"] if x["id"] == "price_aluminium")
    assert alu["date"] == "2024-02" and alu["value"] == 2202
    assert alu["pos10"] == 100 or alu["value"] < alu["high10"]  # Jan-Feb 2024 sit below Dec 2023's 3190
    assert len(alu["spark"]) == 60 and alu["y1"] is not None
    assert metals["index"]["id"] == "pindex_metals"
    food = next(g for g in r["board"] if g["id"] == "food")
    assert any(x["id"] == "ffpi_dairy" for x in food["items"])
    nz = next(g for g in r["board"] if g["id"] == "nz")
    assert nz["items"][0]["id"] == "anz_dairy"
    # trade by group, per sector, makers and New Zealand
    metals_trade = next(g for g in r["trade_groups"] if g["id"] == "metals")
    assert metals_trade["value"] == pytest.approx((600e6 + 900e6) * 1.2) and metals_trade["top"][0]["name"]
    assert r["sectors"]["aluminium"]["trade"]["year"] == 2023
    assert r["sectors"]["aluminium"]["makers"]["rows"][0]["entity_id"] == "AUS"
    assert r["sectors"]["dairy"]["price"]["id"] == "anz_dairy"
    assert r["heads"]["world_trade"]["year"] == 2023
    assert r["heads"]["concentrated"]


def test_prices_table_series_and_trade(client):
    t = client.get("/api/v1/sectors/prices").json()
    alu = next(x for x in t["items"] if x["id"] == "price_aluminium")
    assert alu["group"] == "metals" and alu["sectors"][0]["id"] == "aluminium" and "spark" not in alu
    assert t["deflator"][0] == [1980, 1.0]
    s = client.get("/api/v1/sectors/prices/series?ids=price_aluminium,anz_dairy,nonsense").json()
    assert [x["id"] for x in s["series"]] == ["price_aluminium", "anz_dairy"]
    assert s["series"][0]["points"][0] == ["2014-01", 2000]
    tr = client.get("/api/v1/sectors/prices/price_aluminium/trade").json()
    assert tr["stage"] == "bauxite" and tr["sellers"][0]["entity_id"] == "GIN"
    assert client.get("/api/v1/sectors/prices/price_nothing/trade").status_code == 404


def test_sector_figures_on_the_map(client):
    # share of world: bauxite exports, Guinea 900 of 1,500 (2021)
    rows = {r["entity_id"]: r["value"] for r in client.get("/api/v1/map?indicator=sec__t_bauxite__x__world&year=2021").json()["rows"]}
    assert rows["GIN"] == pytest.approx(60.0) and rows["AUS"] == pytest.approx(40.0)
    # US dollars, every aluminium stage added up; price per tonne for one stage
    usd = {r["entity_id"]: r["value"] for r in client.get("/api/v1/map?indicator=sec__s_aluminium__x__usd&year=2021").json()["rows"]}
    assert usd["AUS"] == pytest.approx(600e6)
    ppt = {r["entity_id"]: r["value"] for r in client.get("/api/v1/map?indicator=sec__t_bauxite__x__ppt&year=2021").json()["rows"]}
    assert ppt["AUS"] == pytest.approx(50.0)  # 600 m US$ / 12 Mt
    # net trade: China only buys bauxite
    net = {r["entity_id"]: r["value"] for r in client.get("/api/v1/map?indicator=sec__t_bauxite__net__usd&year=2021").json()["rows"]}
    assert net["CHN"] == pytest.approx(-1400e6) and net["GIN"] == pytest.approx(900e6)
    # share of its own goods exports: dairy (HS 04) is 12 of 15.2 bn of New Zealand's chapters
    own = {r["entity_id"]: r["value"] for r in client.get("/api/v1/map?indicator=sec__h_04__x__own&year=2021").json()["rows"]}
    assert own["NZL"] == pytest.approx(100 * 12 / 15.2)
    # production takes each country's best-ranked source (USGS, then World Mining Data)
    prod = {r["entity_id"]: r["value"] for r in client.get("/api/v1/map?indicator=sec__s_aluminium__p__unit&year=2022").json()["rows"]}
    assert prod["CHN"] == 90e6 and prod["GIN"] == 97e6
    # bad ids are refused
    assert client.get("/api/v1/map?indicator=sec__s_nothing__x__world&year=2021").status_code == 404
    assert client.get("/api/v1/map?indicator=sec__s_aluminium__net__world&year=2021").status_code == 404
    # series and series-many work as for stored indicators
    s = client.get("/api/v1/series?indicator=sec__t_bauxite__x__usd&entities=AUS").json()["rows"]
    assert [r["period"] for r in s] == ["2021", "2022", "2023"]
    many = client.get("/api/v1/series-many?indicators=sec__t_bauxite__x__usd,tfr&entities=AUS").json()
    assert len(many["sec__t_bauxite__x__usd"]) == 3
    pop = client.get("/api/v1/popup?entity=GIN&indicator=sec__t_bauxite__x__world&year=2022").json()
    assert pop["rank"] == 1 and pop["value"] == pytest.approx(60.0)


@pytest.fixture
def fresh_indicator_rows():
    """Indicator rows are cached per build id, which the sample copies share: start and end empty."""
    from worldmodel_api.routes import indicators
    indicators.forget()
    yield
    indicators.forget()


def test_sector_indicator_rows(client, fresh_indicator_rows):
    menu = [i for i in client.get("/api/v1/indicators").json() if i["indicator_id"].startswith("sec__")]
    alu = next(i for i in menu if i["indicator_id"] == "sec__s_aluminium__x__world")
    assert alu["available"] and alu["enabled"] and alu["domain"] == "Sectors: metals" and alu["unit"] == "% of world"
    assert alu["first_year"] == 2021 and alu["last_year"] == 2023
    assert any(i["indicator_id"] == "sec__h_04__x__world" and i["domain"].startswith("Kinds of goods") for i in menu)
    got = client.get("/api/v1/indicators/sector?ids=sec__t_bauxite__x__chg,sec__t_bauxite__p__pp,bad").json()
    assert [g["indicator_id"] for g in got] == ["sec__t_bauxite__x__chg", "sec__t_bauxite__p__pp"]
    assert got[0]["first_year"] is None and not got[0]["available"] and not got[0]["enabled"]  # ten years of change need ten years
    assert got[1]["unit"] == "tonnes per person" and got[1]["sector"]["measure"] == "p"


def test_sector_routes_and_popup(client):
    r = client.get("/api/v1/sectors/measure/routes?indicator=sec__s_aluminium__x__world&year=2022").json()
    assert r["year"] == 2022 and r["routes"][0]["from"] == "GIN" and r["routes"][0]["to"] == "CHN"
    assert r["routes"][0]["value"] == pytest.approx(935e6)
    only = client.get("/api/v1/sectors/measure/routes?indicator=sec__s_aluminium__x__world&entity=AUS").json()
    assert {x["from"] for x in only["routes"]} == {"AUS"} and only["year"] == 2023
    p = client.get("/api/v1/sectors/measure/popup?indicator=sec__s_aluminium__x__world&entity=AUS").json()
    assert p["price"]["id"] == "price_aluminium" and p["price"]["points"][0][0] == 2014
    assert p["tonnes_of"].startswith("Bauxite") and p["series"]["xq"][-1] == [2023, 12e6]
    assert p["series"]["p"][-1] == [2023, 100e6] and p["partners"]["buyers"][0]["entity_id"] == "CHN"
    assert client.get("/api/v1/sectors/measure/popup?indicator=nope&entity=AUS").status_code == 404


def test_sector_bar_choices(client):
    c = client.get("/api/v1/sectors/measure/choices").json()
    alu = next(s for s in c["sectors"] if s["id"] == "aluminium")
    assert alu["stages"][0] == {"id": "bauxite", "name": alu["stages"][0]["name"], "production": True}
    assert c["chapters"]["04"] and "metals" in c["groups"]


def test_local_prices_drill_down(client):
    r = client.get("/api/v1/sectors/overview").json()
    food = next(g for g in r["board"] if g["id"] == "food")
    sugar = next(x for x in food["items"] if x["id"] == "price_sugar")
    assert sugar["places"] == ["World", "EU", "US"]  # the "3 places" tag
    nz = next(g for g in r["board"] if g["id"] == "nz")
    assert nz["items"][0]["places"] == ["World price", "In NZ dollars"]
    metals = next(g for g in r["board"] if g["id"] == "metals")
    assert next(x for x in metals["items"] if x["id"] == "price_aluminium")["places"] == []

    d = client.get("/api/v1/sectors/prices/price_sugar/drill").json()
    assert [x["place"] for x in d["local"]["lines"]] == ["World", "EU", "US"]
    assert len(d["local"]["lines"][0]["points"]) == 120  # the last ten years
    gaps = {g["other"]: g for g in d["local"]["gap"]["rows"]}
    assert gaps["US"]["mode"] == "ratio" and gaps["US"]["now"] == pytest.approx(0.39 / 0.71, abs=0.01)
    assert gaps["EU"]["mode"] == "diff" and gaps["EU"]["now"] == pytest.approx(0.04) and gaps["EU"]["usual"] == pytest.approx(0, abs=1e-9)
    assert d["sellers"] is None  # no sugar trade in the sample

    a = client.get("/api/v1/sectors/prices/anz_dairy/drill").json()
    assert a["local"]["gap"]["mode"] == "currency" and a["local"]["gap"]["world_y1"] == 0 and a["local"]["gap"]["nzd_y1"] > 0

    al = client.get("/api/v1/sectors/prices/price_aluminium/drill").json()
    assert "local" not in al
    s = al["sellers"]
    assert s["stage"] == "bauxite" and s["year"] == 2023 and s["unit"] == "US$ a tonne"
    assert {x["entity_id"]: x["value"] for x in s["rows"]} == {"AUS": pytest.approx(600e6 * 1.2 / 12e6), "GIN": pytest.approx(900e6 * 1.2 / 20e6)}
    assert s["world"] == pytest.approx((600e6 + 900e6) * 1.2 / 32e6)
    assert s["map"] == "sec__t_bauxite__x__ppt" and s["years"] == [2021, 2022, 2023] and s["count"] == 2
    assert client.get(f"/api/v1/map?indicator={s['map']}&year=2023").status_code == 200
    b = al["buyers"]  # what each buyer pays: import value over import tonnes
    assert b["side"] == "m" and b["year"] == 2023 and b["rows"][0]["entity_id"] == "CHN"
    assert b["rows"][0]["value"] == pytest.approx(b["rows"][0]["trade"] / b["rows"][0]["tonnes"])
    assert b["map"] == "sec__t_bauxite__m__ppt"
    old = client.get("/api/v1/sectors/prices/price_aluminium/drill?year=2021").json()
    assert old["sellers"]["year"] == 2021 and old["buyers"]["year"] == 2021
    assert client.get("/api/v1/sectors/prices/price_aluminium/drill?year=1990").json()["sellers"]["year"] == 2023
    assert client.get("/api/v1/sectors/prices/price_nothing/drill").status_code == 404
    assert client.get("/api/v1/sectors/prices/nonsense/drill").status_code == 404


def test_explainer_nav_find_and_glossary(client):
    r = client.get("/api/v1/sectors/copper").json()
    e = r["explain"]
    assert e["what"] and e["nz"] and e["price"]["parts"]
    assert any(t["term"] == "smelting" for t in e["terms"])  # from the shared glossary
    assert any(x["sector"] == "sulfur" and x["sector_name"] for x in e["needs"])
    assert r["nav"]["next"] and r["nav"]["prev"] and r["nav"]["of"] > 1
    f = client.get("/api/v1/sectors/find?q=hydrogen").json()
    assert any(x["sector"] == "hydrogen" for x in f["sectors"])
    assert any(x["sector"] == "steel" for x in f["research"])
    assert any(v["id"] == "green-steel" for v in f["inventions"])
    g = client.get("/api/v1/sectors/glossary").json()
    assert any(t["term"] == "ore" for t in g)


def test_fuel_stages_have_a_balance(client):
    oil = client.get("/api/v1/sectors/oil").json()
    diesel = next(s for s in oil["stages"] if s["id"] == "diesel")
    assert "fuel" in diesel and set(diesel["fuel"]) >= {"use", "imports", "exports", "country"}
    assert "fuel" not in next(s for s in oil["stages"] if s["id"] == "crude_oil")


def test_new_service_and_everyday_sector_pages_open(client):
    for sid in ("electricity", "ports", "tourism", "finance", "software", "digital", "education", "footwear",
                "furniture", "toys_sports", "beer_spirits", "tobacco", "vegetables", "construction", "salt",
                "boron", "industrial_gases", "synthetic_fibres", "veg_oils", "crop_chemicals", "gems", "scrap", "cosmetics",
                "paints", "seeds_flowers", "packaging", "health_care", "telecoms", "media", "water"):
        r = client.get(f"/api/v1/sectors/{sid}")
        assert r.status_code == 200, sid
        d = r.json()
        assert d["explain"]["what"] and d["routes"] and d["nav"]
    groups = client.get("/api/v1/sectors").json()["groups"]
    assert groups["services"] == "Services and digital"


def test_who_uses_which_way_from_data(monkeypatch):
    """The steel split comes from worldsteel's shares when they are newer than the hand rows:
    every country with figures, biggest first, the rest of 100 as the third way, notes kept."""
    from worldmodel_api import sectors as s
    rows = []
    for i in range(12):
        e = f"C{i:02d}"
        rows += [{"ind": "steel_eaf_share", "e": e, "y": 2026, "v": 10.0 + i},
                 {"ind": "sp_crude_steel", "e": e, "y": 2026, "v": (i + 1) * 1e6}]
        if i:  # C00 comes from an older build: electric share only
            rows.append({"ind": "steel_bof_share", "e": e, "y": 2026, "v": 85.0 - i})
    monkeypatch.setattr(s, "_yearly", lambda q, inds, entity=None: [r for r in rows if r["ind"] in inds])
    c = {"year": 2025, "parts": [{"name": "BF", "data": "steel_bof_share"}, {"name": "EAF", "data": "steel_eaf_share"}, {"name": "Other"}],
         "size": {"data": "sp_crude_steel", "unit": "Mt", "per": 1e6}, "rows": [{"c": "C11", "split": [1, 99, 0], "note": "kept"}]}
    got = s._split_from_data(lambda *a: [], c)
    assert got["year"] == 2026 and got["from_data"] and len(got["rows"]) == 12
    top = got["rows"][0]
    assert top == {"c": "C11", "split": [74, 21, 5], "size": 12.0, "note": "kept"}
    assert next(r for r in got["rows"] if r["c"] == "C00")["split"] == [90, 10, 0]
    assert all(sum(r["split"]) == 100 for r in got["rows"])
    # nothing newer than the hand rows: they stay
    assert s._split_from_data(lambda *a: [], {**c, "year": 2027}) is None


def test_oil_grades_and_refinery_cargoes(client):
    d = client.get("/api/v1/sectors/oil").json()
    g = d["grades"][0]
    assert g["at"] == "crude_oil" and len(g["grades"]) >= 20
    wcs = next(x for x in g["grades"] if x["id"] == "wcs")
    assert wcs["where_names"] and wcs["cls"] == "hs"
    assert next(r for r in g["countries"]["rows"] if r["c"] == "NZL")["name"]
    deep = next(p for p in g["plants"] if p["id"] == "deep")
    assert "wcs" in deep["takes"]
    refining = next(r for r in d["routes"] if r["at"] == "refined_products")
    simple = next(m for m in refining["list"] if m["id"] == "simple")
    assert simple["takes"]["noun"] == "crude" and "Western Canadian Select" not in simple["takes"]["grades"]
    assert "Brent / North Sea" in simple["takes"]["grades"]
    c = g["cargoes"]
    assert c["year"] == 2025 and [r["name"] for r in c["rows"]] == ["Whiting (BP)", "Linden (Phillips 66)"]
    assert c["kinds"]["deep"]["api"] == 23.8 and c["kinds"]["cracking"]["sulfur"] == 0.34
    assert client.get("/api/v1/sectors/cars").json()["grades"] == []


def test_mines_and_lead_times(client):
    r = client.get("/api/v1/sectors/mines?metal=bauxite").json()
    assert [m["name"] for m in r["rows"]] == ["Weipa", "Sangaredi"] and r["total"] == 2 and r["counts"]["bauxite"] == 2
    w = r["rows"][0]
    # 35 Mt of 2023 world bauxite mine output 287 Mt (AUS 100 + CHN 90 + GIN 97, the best-ranked source each)
    assert w["share"] == pytest.approx(12.2, abs=0.05) and w["series"] == [[2022, 34000000], [2023, 35000000]] and w["unit"] == "t bauxite"
    li = client.get("/api/v1/sectors/mines?metal=lithium").json()["rows"][0]
    assert li["share"] is None and li["also"] == ["tin"]  # USGS counts lithium content, not carbonate equivalent
    assert client.get("/api/v1/sectors/mines?metal=tin").json()["total"] == 2  # Greenbushes also mines tin
    assert client.get("/api/v1/sectors/mines?status=closed").json()["rows"][0]["name"] == "Old tin pit"
    assert client.get("/api/v1/sectors/mines?country=GIN").json()["total"] == 1
    assert client.get("/api/v1/sectors/mines?q=rio").json()["rows"][0]["name"] == "Weipa"
    lt = client.get("/api/v1/sectors/mine-lead-times").json()
    gold = next(x for x in lt["by_metal"] if x["metal"] == "gold")
    assert gold["years"] == 14.4 and len(gold["parts"]) == 3 and gold["source_name"].startswith("S&P")
    assert any(w["name"] == "Bystrinskoye" and w["years"] == 32 for w in lt["waiting"])
    page = client.get("/api/v1/sectors/aluminium").json()["mining"]
    assert page["metal"] == "bauxite" and page["mines"][0]["name"] == "Weipa" and page["lead"] is None
    cu = client.get("/api/v1/sectors/copper").json()["mining"]
    assert cu["lead"]["years"] == 17.5 and cu["mines"] == []


def test_web_mine_metals_match_the_contract():
    """lib/mines.ts copies each metal's name, colour and unit from contract mines.METALS."""
    import re
    from pathlib import Path

    from worldmodel_contract import mines as spec

    ts = (Path(__file__).resolve().parents[2] / "web" / "lib" / "mines.ts").read_text(encoding="utf-8")
    got = re.findall(r'\["([a-z_]+)", "([^"]+)", "(#[0-9a-f]{6})", "([^"]+)"\]', ts)
    assert [(k, n, c, u) for k, n, c, u in got] == [(k, m["name"], m["colour"], m["unit"]) for k, m in spec.METALS.items()]


def test_fields_lead_times_and_run_down(client):
    r = client.get("/api/v1/sectors/fields").json()
    assert r["stored"] == 10 and r["rows"][0]["name"] == "Troll" and r["counts"]["oil"] == 8
    js = client.get("/api/v1/sectors/fields?kind=oil&country=NOR").json()["rows"][0]
    # 690 kb/d of oil for a year is about 428 TWh: 42.9% of Norway's 999 TWh in 2024 (the sample's OWID figures), 0.81% of the world's
    assert js["name"] == "Johan Sverdrup" and js["oil_country"] == pytest.approx(42.9, abs=0.2) and js["oil_world"] == pytest.approx(0.81, abs=0.01)
    assert client.get("/api/v1/sectors/fields?kind=gas").json()["total"] == 2
    assert client.get("/api/v1/sectors/fields?q=equinor").json()["total"] == 0
    lt = client.get("/api/v1/sectors/field-lead-times").json()
    off = next(x for x in lt["by_setting"] if x["setting"] == "offshore")
    assert off["n"] == 9 and off["to_first"] == 8.0 and lt["waiting"][0]["name"] == "Waiting field"
    d = client.get("/api/v1/sectors/field-decline").json()
    assert d["fields"] == 7 and d["middle"][0][:2] == [0, 100.0] and d["drop_per_year"] == pytest.approx(10.0, abs=0.5)
    nz = client.get("/api/v1/sectors/field-outlook/NZL").json()
    assert nz["total"] == [[2026, 19.0], [2027, 15.0], [2028, 12.0]]
    page = client.get("/api/v1/sectors/oil").json()["extraction"]
    assert page["kind"] == "fields" and page["fields"][0]["name"] == "Johan Sverdrup"
    st = client.get("/api/v1/sectors/plants/steel").json()
    assert st["rows"][0]["name"] == "Pohang" and st["routes"] == {"bf": 1, "dri": 1}
    c = client.get("/api/v1/entities/NZL/fields").json()
    assert c["fields"][0]["name"] == "Pohokura" and c["outlook"]["fields"][0]["name"] == "Pohokura" and c["plants"]["steel"]["count"] == 1


def test_site_card_for_a_field_and_a_mine(client):
    f = client.get("/api/v1/map/site/big_fields?lat=58.85&lon=2.8&name=Johan%20Sverdrup").json()
    assert f["found"] and f["kind"] == "field" and f["image"]["src"].startswith("https://commons.wikimedia.org/wiki/Special:FilePath/Johan_Sverdrup")
    assert [t[0] for t in f["timeline"]] == ["Found", "Go-ahead (FID)", "First output"] and f["lead"]["years"] == 9
    assert f["share"]["oil_country"] == pytest.approx(42.9, abs=0.2) and len(f["series"]) == 6
    m = client.get("/api/v1/map/site/big_mines?lat=-12.6&lon=141.9").json()
    assert m["found"] and m["kind"] == "mine" and m["name"] == "Weipa" and m["image"] is None
    assert client.get("/api/v1/map/site/big_mines?lat=0&lon=0").json()["found"] is False


def test_web_field_kinds_match_the_contract():
    """lib/fields.ts copies the field kinds and steel routes (name, colour) from contract fields.py."""
    import re
    from pathlib import Path

    from worldmodel_contract import fields as spec

    ts = (Path(__file__).resolve().parents[2] / "web" / "lib" / "fields.ts").read_text(encoding="utf-8")
    kinds = ts.split("export const FIELD_KINDS")[1].split("];")[0]
    routes = ts.split("export const STEEL_ROUTES")[1].split("];")[0]
    pick = lambda t: re.findall(r'\["([a-z_]+)", "([^"]+)", "(#[0-9a-f]{6})"\]', t)  # noqa: E731
    assert pick(kinds) == [(k, v["name"], v["colour"]) for k, v in spec.KINDS.items()]
    assert pick(routes) == [(k, v["name"], v["colour"]) for k, v in spec.STEEL_ROUTES.items()]
    assert spec.PLANTS["steel"]["colour"] in ts and spec.PLANTS["cement"]["colour"] in ts


def test_rare_earth_elements_table(client):
    r = client.get("/api/v1/sectors/rare_earths").json()
    e = r["elements"]
    assert e["title"] == "The 17 rare earths" and len(e["elements"]) == 17
    by = {x["sym"]: x for x in e["elements"]}
    assert by["Dy"]["prices"] == [[2024, 230.0]]  # USGS oxide price, first grade listed
    assert by["Sc"]["prices"] == [[2025, 820.0]]
    assert by["Sm"]["prices"] == [] and by["Sm"]["rule"] == "licence"
    assert client.get("/api/v1/sectors/copper").json()["elements"] is None
