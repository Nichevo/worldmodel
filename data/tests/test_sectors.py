"""Sectors: trade by product and country pair (BACI), production (USGS, World Mining Data,
FAOSTAT), commodity prices (Pink Sheet) and electric cars (IEA). All from small sample files."""

from pathlib import Path

import duckdb
import pytest

from worldmodel_contract import catalogue
from worldmodel_contract import sectors as sec
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.sectors import to_tonnes
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"
SOURCES = ("baci", "usgs_mcs", "wmd", "faostat", "wb_pinksheet", "fao_ffpi", "anz_cpi", "iea_ev", "worldsteel")


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    home = Paths(tmp_path_factory.mktemp("sectors") / "var")
    store = VintageStore(home)
    for source in ("un_wpp", "imf_weo", "world_bank_wdi") + SOURCES:
        CONNECTORS[source]().ingest(store, FIXTURES / source)
    return duckdb.connect(str(build(home).path), read_only=True)


def value(con, entity, indicator, period, breakdown="", source=None):
    sql = ("SELECT value FROM series WHERE entity_id = ? AND indicator_id = ? AND period_start = ? "
           "AND breakdown = ? AND variant = 'central'")
    params = [entity, indicator, period, breakdown]
    if source:
        sql += " AND source_id = ?"
        params.append(source)
    r = con.execute(sql, params).fetchone()
    return r[0] if r else None


def test_sector_file_is_valid_and_codes_map_to_stages():
    assert catalogue.validate() == []
    assert len(sec.sectors()) >= 39
    assert sec.hs_stage("260600") == "bauxite"
    assert sec.hs_stage("854231") == "chips"  # four-digit prefix
    assert sec.hs_stage("760110") == "aluminium"
    assert sec.hs_stage("010121") is None
    assert sec.sector("semiconductors")["stages"][1]["id"] == "chips"


def test_ways_of_making_it():
    assert sec._validate_routes() == []
    cu = sec.routes("copper")
    assert [r["at"] for r in cu] == ["copper_refined", "copper_ore"]
    assert [r["id"] for r in cu[0]["list"]] == ["smelt", "leach", "recycle"]
    assert cu[1]["verb"] == "mine" and cu[1]["before"]["tiles"] and cu[1]["machines"]["rows"]
    for sid in ("steel", "aluminium", "nickel", "lithium", "semiconductors"):
        for r in sec.routes(sid):
            assert len(r["list"]) >= 1 and all(set(x["needs"]) <= set(r["needs"]) for x in r["list"])
    chips = sec.routes("semiconductors")[0]
    assert len(chips["machines"]["sizes"]) == 3 and chips["machines"]["rows"][0]["need"][0][0] == "no"
    assert sec.routes("wheat")[0]["at"] == "wheat"
    # sectors added December 2026: filled in with routes, or trade-only placeholders
    for sid, at in [("power_grid", "transformers"), ("chemicals", "olefins"), ("hydrogen", "hydrogen_gas"),
                    ("magnesium", "magnesium_metal"), ("sulfur", "sulfuric_acid"), ("helium", "helium_gas")]:
        assert sec.routes(sid)[0]["at"] == at
    assert sec.routes("hydrogen")[0]["countries"]["world"] == [62, 21, 16, 1]
    for sid in ("barley_feed", "medical_devices", "defence", "glass", "trains_trucks"):
        assert sec.sector(sid)["stages"]
    assert all(sec.routes(s["id"]) for s in sec.sectors())  # every sector now has at least one set
    # methods still being researched, and the energy and fertiliser route sets
    steel = sec.routes("steel")[0]
    assert {x["ready"] for x in steel["research"]} <= {"lab", "pilot", "demo", "early"} and len(steel["research"]) >= 3
    assert [r["at"] for r in sec.routes("oil")] == ["refined_products", "crude_oil"]
    for sid in ("gas", "coal", "uranium", "fertilizer_n", "fertilizer_p", "fertilizer_k", "cobalt", "graphite", "manganese",
                "rare_earths", "tungsten", "antimony", "zinc", "lead", "tin", "gold", "silver", "platinum_metals",
                "cars", "ev_batteries", "ships", "machinery", "electronics", "wind_turbines", "plastics", "cement",
                "medical_devices", "defence", "glass", "trains_trucks", "forestry", "aircraft", "space"):
        assert sec.routes(sid)
    assert [r["at"] for r in sec.routes("silicon_solar")] == ["silicon", "solar_cells"]
    assert [r["at"] for r in sec.routes("gallium_germanium")] == ["gallium", "germanium"]
    assert [r["at"] for r in sec.routes("titanium")] == ["titanium_pigment", "titanium_metal"]
    assert [r["at"] for r in sec.routes("medicines")] == ["medicines", "vaccines_blood"]
    assert sec.hs_stage("850423") == "transformers" and sec.hs_stage("271112") == "lpg"
    gas = sec.sector("gas")["stages"]
    assert sec.hs_stage("271111") == "natural_gas" and sec.hs_stage("271112") == "lpg" and len(gas) == 2


def test_concentration():
    c = sec.concentration([50, 30, 20])
    assert c == {"top3": 100.0, "hhi": 3800, "n": 3}
    assert sec.concentration([0, None])["hhi"] is None


def test_baci_totals_routes_and_taiwan(con):
    assert value(con, "AUS", "sx_bauxite", "2021-01-01") == 600_000_000  # thousand US$ to US$
    assert value(con, "AUS", "sx_bauxite", "2021-01-01", "partner=CHN") == 500_000_000
    assert value(con, "AUS", "sxq_bauxite", "2021-01-01") == 12_000_000
    assert value(con, "CHN", "sm_bauxite", "2022-01-01") == 600_000_000
    assert value(con, "TWN", "sx_chips", "2022-01-01") == 2_500_000_000  # "Other Asia, nes" is Taiwan
    # a route under US$ 1 million counts in the total but is not kept on its own
    assert value(con, "NZL", "sx_aluminium", "2021-01-01") == 800_500_000
    assert value(con, "NZL", "sx_aluminium", "2021-01-01", "partner=AUS") is None
    # years before Settings > Sectors "trade kept from" (2005) are left out
    assert value(con, "AUS", "sx_bauxite", "2004-01-01") is None


def test_baci_chapters_for_the_by_country_view(con):
    assert value(con, "NZL", "tgx_04", "2021-01-01") == 3_000_000_000
    assert value(con, "NZL", "tgx_04", "2022-01-01", "partner=CHN") == 3_500_000_000
    assert value(con, "NZL", "tgx_01", "2021-01-01") == 2_000_000  # not in any sector, still in its chapter
    assert value(con, "CHN", "tgm_85", "2022-01-01") == 3_400_000_000
    names = {r[0]: r[1] for r in con.execute("SELECT indicator_id, name FROM indicators WHERE indicator_id IN ('tgx_04', 'sx_chips')").fetchall()}
    assert "Dairy" in names["tgx_04"] and "chips" in names["sx_chips"]


def test_baci_market_concentration(con):
    # NZL 2021 exports: CHN 3,002,000, JPN 800,000, AUS 500 (thousand US$)
    total = 3_002_000 + 800_000 + 500
    shares = [3_002_000 / total, 800_000 / total, 500 / total]
    assert value(con, "NZL", "export_top1_partner_share", "2021-01-01") == pytest.approx(100 * shares[0])
    assert value(con, "NZL", "export_top5_partner_share", "2021-01-01") == pytest.approx(100)
    assert value(con, "NZL", "export_partner_count", "2021-01-01") == 3
    hhi = ((sum(s * s for s in shares)) ** 0.5 - (1 / 3) ** 0.5) / (1 - (1 / 3) ** 0.5)
    assert value(con, "NZL", "export_market_hhi", "2021-01-01") == pytest.approx(hhi)
    # AUS 2021: CHN 500,000, NZL 400,000, JPN 100,000
    assert value(con, "AUS", "export_top1_partner_share", "2021-01-01") == pytest.approx(50)
    # CHN 2021 imports from AUS, TWN, KOR, NZL; a single partner is fully concentrated
    assert value(con, "CHN", "import_partner_count", "2021-01-01") == 4
    assert value(con, "USA", "import_market_hhi", "2021-01-01") == pytest.approx(1)
    # product spread over HS chapters: NZL 2021 sells dairy (04), aluminium (76) and animals (01)
    assert 0 < value(con, "NZL", "export_product_hhi", "2021-01-01") < 1
    name, unit = con.execute("SELECT name, unit FROM indicators WHERE indicator_id = 'export_top5_partner_share'").fetchone()
    assert "top 5" in name and unit == "%"


def test_usgs_production_reserves_and_units(con):
    assert value(con, "AUS", "sp_bauxite", "2024-01-01", source="usgs_mcs") == 100_000_000
    assert value(con, "AUS", "sr_bauxite", "2024-01-01") == 3_500_000_000
    assert value(con, "AUS", "sp_alumina", "2023-01-01", source="usgs_mcs") == 18_000_000
    assert value(con, "NZL", "sp_aluminium", "2023-01-01", source="usgs_mcs") == 330_000
    assert value(con, "AUS", "sp_gold", "2023-01-01", source="usgs_mcs") == 310_000  # kilograms stay kilograms
    assert to_tonnes("thousand metric dry tons") == 1000 and to_tonnes("kilograms") == 0.001


def test_the_mining_tables_spelling_of_dr_congo_is_known():
    from worldmodel_data.connectors.sectors import wmd_sheet
    from worldmodel_data.connectors.tabular import Rows
    rows, found = Rows(), set()
    wmd_sheet([["Country", "unit", 2023, 2024], ["Congo, D.R.", "metr. t", 175000, 220000], ["Congo, Rep.", "metr. t", 2000, 2100],
               ["Indonesia", "metr. t", 19000, 30920]], ["cobalt_ore"], rows, found)
    assert {r[1]: r[5] for r in rows.rows if r[3].year == 2024} == {"COD": 220000, "COG": 2100, "IDN": 30920}
    lithium = Rows()  # given as lithium oxide there, counted as lithium here, as USGS does
    wmd_sheet([["Country", "unit", 2022, 2023], ["Australia", "metr. t", None, 197600]], ["lithium_raw"], lithium, set())
    assert [round(r[5]) for r in lithium.rows] == [91785]


def test_world_mining_data(con):
    assert value(con, "AUS", "sp_bauxite", "2019-01-01", source="wmd") == 105_000_000
    assert value(con, "NZL", "sp_gold", "2023-01-01", source="wmd") == 10_100
    assert value(con, "GIN", "sp_bauxite", "2023-01-01", source="wmd") == 97_000_000


def test_faostat_production_only(con):
    assert value(con, "NZL", "sp_milk", "2023-01-01") == 21_500_000
    assert value(con, "AUS", "sp_wheat", "2023-01-01") == 26_000_000
    assert value(con, "NZL", "sp_urea", "2022-01-01") == 120_000  # production, not agricultural use
    assert value(con, "world", "sp_milk", "2023-01-01") is None  # countries only
    assert value(con, "NZL", "sp_logs", "2023-01-01", source="faostat") == 35_000_000  # forestry in cubic metres
    assert value(con, "NZL", "sp_sawnwood", "2023-01-01", source="faostat") == 4_200_000


def test_pink_sheet_prices(con):
    assert value(con, "world", "price_crude_oil", "2024-02-01") == pytest.approx(80.1)
    assert value(con, "world", "price_aluminium", "1960-01-01") == pytest.approx(511.47)
    assert value(con, "world", "price_urea", "2024-01-01") == 333
    assert value(con, "world", "price_urea", "2024-02-01") is None
    unit, freq = con.execute("SELECT unit, frequency FROM indicators WHERE indicator_id = 'price_gold'").fetchone()
    assert unit == "US$ per troy oz" and freq == "M"
    # local prices of the same thing, read from the same sheet
    assert value(con, "world", "price_crude_oil", "2024-02-01") == pytest.approx(80.1)  # the average, not Brent
    assert value(con, "world", "price_crude_brent", "2024-02-01") == pytest.approx(83.5)
    assert value(con, "world", "price_crude_wti", "2024-01-01") == pytest.approx(74.2)
    assert value(con, "world", "price_coal_sa", "2024-02-01") == pytest.approx(101.5)  # heading "Coal, South African **"
    assert value(con, "world", "price_sugar_us", "1960-01-01") == pytest.approx(0.12)
    assert value(con, "world", "price_sugar", "2024-01-01") == pytest.approx(0.48)  # "Sugar, world", not EU or US
    assert value(con, "world", "price_tea_colombo", "2024-01-01") is None  # not in the file: left out


def test_iea_electric_cars(con):
    assert value(con, "NZL", "ev_sales_share", "2023-01-01") == 21
    assert value(con, "NZL", "ev_sales_bev", "2023-01-01") == 19_000  # cars only, not buses
    assert value(con, "world", "ev_sales_share", "2024-01-01") == 22
    assert value(con, "eu", "ev_stock_share", "2024-01-01") == 4.6
    assert value(con, "CHN", "ev_sales_share", "2030-01-01") is None  # projections left out
    assert value(con, "CHN", "ev_stock_phev", "2024-01-01") == 10_000_000


def test_iea_ev_reads_the_yearly_excel_file(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.title = "Notes"
    ws = wb.create_sheet("GEVO_EV_2026")
    ws.append(["region_country", "category", "parameter", "mode", "powertrain", "year", "unit", "value", "Aggregate group"])
    ws.append(["New Zealand", "Historical", "EV sales share", "Cars", "EV", 2025, "percent", 17, "Other"])
    ws.append(["New Zealand", "Historical", "EV sales", "Cars", "BEV", 2025, "Vehicles", 15000, "Other"])
    ws.append(["New Zealand", "Projection-STEPS", "EV sales share", "Cars", "EV", 2030, "percent", 40, "Other"])
    ws.append(["Chile", "Historical", "EV charging points", "EVSE", "Publicly available fast", 2011, "charging points", 1, "Other"])
    folder = tmp_path / "in"
    folder.mkdir()
    wb.save(folder / "EV data by country 2026.xlsx")
    home = Paths(tmp_path / "var")
    manifest, _ = CONNECTORS["iea_ev"]().ingest(VintageStore(home), folder)
    assert manifest.row_count == 2  # the two historical car rows; projections and chargers left out


def test_wdi_main_maps_each_code_once():
    """A code under two names in MAIN goes to the later name only, and the earlier one's rows vanish."""
    from collections import Counter
    from worldmodel_data.connectors.world_bank_wdi import MAIN
    twice = [c for c, n in Counter(c for codes in MAIN.values() for c in codes).items() if n > 1]
    assert twice == []


def test_pink_sheet_group_indexes(con):
    assert value(con, "world", "pindex_energy", "2024-01-01") == pytest.approx(104.5)
    assert value(con, "world", "pindex_non_energy", "2024-02-01") == pytest.approx(109.0)
    assert value(con, "world", "pindex_food", "2024-01-01") == pytest.approx(120.3)
    assert value(con, "world", "pindex_metals", "2024-01-01") == pytest.approx(105.4)
    assert value(con, "world", "pindex_precious_metals", "1960-01-01") == pytest.approx(2.4)
    unit, freq = con.execute("SELECT unit, frequency FROM indicators WHERE indicator_id = 'pindex_energy'").fetchone()
    assert unit == "index, 2010 = 100" and freq == "M"


def test_fao_food_price_index(con):
    assert value(con, "world", "ffpi_food", "1990-01-01") == pytest.approx(64.4)
    assert value(con, "world", "ffpi_dairy", "2026-10-01") == pytest.approx(117.8)
    assert value(con, "world", "ffpi_oils", "1990-02-01") == pytest.approx(44.5)


def test_anz_commodity_price_index(con):
    assert value(con, "NZL", "anz_dairy", "2026-10-01") == pytest.approx(310.0)
    assert value(con, "NZL", "anz_dairy_nzd", "2026-10-01") == pytest.approx(515.0)
    assert value(con, "NZL", "anz_all", "1986-01-01") == pytest.approx(55.0)
    assert value(con, "NZL", "anz_meat_nzd", "2026-09-01") == pytest.approx(640.0)
    assert value(con, "NZL", "anz_aluminium", "2026-10-01") == pytest.approx(225.0)


def test_anz_reads_other_layouts():
    from datetime import datetime

    from worldmodel_data.connectors.sectors import _month, anz_rows

    # a sheet per currency, months as text
    table = [["ANZ Commodity Price Index"], ["Month", "Overall index", "Dairy", "Meat", "Forestry"],
             ["Jan-86", 100, 90, 80, 70], ["Feb 1986", 101, 91, 81, 71]]
    got = {(i, d.isoformat()): v for i, d, v in anz_rows(table, "NZD index")}
    assert got[("anz_all_nzd", "1986-01-01")] == 100 and got[("anz_forestry_nzd", "1986-02-01")] == 71
    got = {(i, d.isoformat()): v for i, d, v in anz_rows(table, "World price index")}
    assert got[("anz_dairy", "1986-01-01")] == 90
    # two blocks with no currency said: the second is NZ dollars
    table = [["Date", "Dairy", "Forestry", "Seafood", "Dairy", "Forestry", "Seafood"], [datetime(2020, 5, 1), 1, 2, 3, 4, 5, 6]]
    got = {i: v for i, _, v in anz_rows(table)}
    assert got == {"anz_dairy": 1, "anz_forestry": 2, "anz_seafood": 3, "anz_dairy_nzd": 4, "anz_forestry_nzd": 5, "anz_seafood_nzd": 6}
    assert _month("2026M10").isoformat() == "2026-10-01" and _month("10/2026").month == 10 and _month("Oct-99").year == 1999


def test_fao_land_bounds_fit_world_totals():
    """FAOSTAT also gives world, continent and G20 totals: the world has about 13 billion hectares of land."""
    from worldmodel_data.connectors.sectors import fao_land_indicators

    found = {"land_area_ha", "land_agri_ha", "land_forest_ha"}
    for ind in fao_land_indicators("faostat", found):
        if ind["unit"] == "ha":
            assert ind["bounds"][1] >= 1.4e10, ind


def test_gas_shrink_from_the_lpg_split_warns_until_a_build_with_lpg_is_live(tmp_path):
    """BACI stage_version 4 moved LPG out of natural gas: the first build that takes it must pass,
    even when later stage_version bumps came before that build; once a build with LPG is live,
    the same drop stops the build again."""
    import duckdb

    from worldmodel_data import gates

    def prev_build(name, rows):
        path = tmp_path / name
        with duckdb.connect(str(path)) as c:
            c.execute("CREATE TABLE series (source_id VARCHAR, indicator_id VARCHAR)")
            c.executemany("INSERT INTO series VALUES (?, ?)", rows)
        return path

    old = prev_build("old.duckdb", [("baci", "sx_natural_gas"), ("baci", "sx_copper_ore")])
    now = duckdb.connect()
    now.execute("CREATE TABLE series (source_id VARCHAR, indicator_id VARCHAR)")
    for v in (4, 6):
        got = {c.check_id: c for c in gates.shrinkage(now, old, allow_shrink=False, stage_versions={"baci": v})}
        assert got["shrinkage:baci:sx_natural_gas"].status == "warn" and "LPG" in got["shrinkage:baci:sx_natural_gas"].detail
        assert got["shrinkage:baci:sx_copper_ore"].status == "fail"
    before = {c.check_id: c.status for c in gates.shrinkage(now, old, allow_shrink=False, stage_versions={"baci": 3})}
    assert before["shrinkage:baci:sx_natural_gas"] == "fail"
    split = prev_build("split.duckdb", [("baci", "sx_natural_gas"), ("baci", "sx_lpg")])
    later = {c.check_id: c.status for c in gates.shrinkage(now, split, allow_shrink=False, stage_versions={"baci": 6})}
    assert later["shrinkage:baci:sx_natural_gas"] == "fail"


def test_research_methods_link_to_expected_inventions_both_ways():
    steel = [x for r in sec.routes("steel") for x in r.get("research", []) if x["name"] == "Hydrogen direct reduction"][0]
    assert steel["inventions"] == [{"id": "green-steel", "name": "Steel made without coal"}]
    back = sec.research_for_invention("cultivated-meat")
    assert {x["sector"] for x in back} == {"beef", "poultry"}
    assert all(x["stage"] and x["stage_name"] for x in back)


def test_sector_explainers_are_valid():
    assert sec._validate_explain() == []
    assert sec.explain("copper")["into"]


def test_every_sector_has_an_explainer():
    assert {s["id"] for s in sec.sectors()} <= set(sec.explained())


def test_worldsteel_fills_in_every_listed_country(con):
    assert value(con, "AUS", "sp_crude_steel", "2024-01-01", source="worldsteel") == 4_700_000
    assert value(con, "CHN", "sp_crude_steel", "2024-01-01", source="worldsteel") == pytest.approx(1_005_100_000)  # "1 005.1"
    assert value(con, "IND", "sp_crude_steel", "2023-01-01", source="worldsteel") == pytest.approx(140_800_000)  # rank 2 not joined to 149.6
    assert value(con, "AUT", "sp_crude_steel", "2024-01-01", source="worldsteel") == 7_000_000  # second country on a line
    assert value(con, "AUS", "steel_eaf_share", "2024-01-01") == pytest.approx(27.8)
    assert value(con, "NZL", "steel_eaf_share", "2024-01-01") == 0
    assert value(con, "AUS", "steel_bof_share", "2024-01-01") == pytest.approx(72.2)
    assert value(con, "NZL", "steel_bof_share", "2024-01-01") == 100


CONTENTS = """World Steel in Figures 2026
Major steel-producing countries 2024 and 2025 9
Crude steel production by process 2025 10
Mt Oxygen % Electric % Other % Total %
China e 960.1 89.5 10.5 - 100.0
India 164.9 42.3 55.0 2.7 100.0
Finland 3.5 64.4 35.6 100.0
Slovakia 3.9 90.0 10.0 100.0
"""


def test_worldsteel_shares_are_not_read_as_tonnes():
    """The 2026 edition names the production table in its list of contents, just before the table of shares."""
    from worldmodel_data.connectors.sectors import wsif_tables
    prod, eaf = wsif_tables(CONTENTS)
    assert prod == {}
    assert eaf[("IND", 2025)] == 55.0 and eaf[("SVK", 2025)] == 10.0
    # the real table further on still counts
    prod, _ = wsif_tables(CONTENTS + """World 1 850.0
Major steel-producing countries 2024 and 2025
2025 2024
Rank Mt Rank Mt
China e 1 960.1 1 1 005.1
India 2 164.9 2 149.6
World 1 850.0 1 884.6
""")
    assert prod == {("CHN", 2025): pytest.approx(960.1e6), ("CHN", 2024): pytest.approx(1005.1e6),
                    ("IND", 2025): pytest.approx(164.9e6), ("IND", 2024): pytest.approx(149.6e6)}


def test_worldsteel_keeps_the_shares_without_a_production_table(tmp_path):
    from worldmodel_data.connectors.sectors import WorldSteel
    (tmp_path / "World-Steel-in-Figures-2026.txt").write_text(CONTENTS, encoding="utf-8")
    db = duckdb.connect()
    rel = WorldSteel().stage(db, tmp_path, "2026", "2026-12-24")
    got = {i for (i,) in db.execute(f"SELECT DISTINCT indicator_id FROM ({rel})" if rel.lstrip().lower().startswith("select") else f"SELECT DISTINCT indicator_id FROM {rel}").fetchall()}
    assert got == {"steel_eaf_share", "steel_bof_share"}


def test_services_everyday_and_material_sectors():
    groups = sec.groups()
    assert groups["services"] and groups["everyday"] and groups["transport"] == "Transport"
    for sid, at in [("electricity", "electricity"), ("ports", "container_ports"), ("tourism", "tourists"),
                    ("finance", "stock_markets"), ("software", "ict_services"), ("digital", "secure_servers"),
                    ("education", "tertiary_students"), ("footwear", "footwear"), ("furniture", "furniture"),
                    ("toys_sports", "toys"), ("beer_spirits", "beer"), ("tobacco", "tobacco_leaf"),
                    ("vegetables", "vegetables"), ("construction", "prefab_buildings"), ("salt", "salt"),
                    ("boron", "boron_minerals"), ("industrial_gases", "industrial_gases"),
                    ("synthetic_fibres", "synthetic_filament")]:
        assert sec.routes(sid)[0]["at"] == at and sec.explain(sid)["what"]
    assert sec.production_indicator(sec.stage("solar_power")[1]) == "solar_electricity"
    assert sec.stage_unit(sec.stage("tourism_spending")[1]) == "US$"
    assert sec.hs_stage("271600") == "electricity" and sec.hs_stage("640399") == "footwear"
    assert sec.hs_stage("550320") == "synthetic_staple" and sec.hs_stage("280440") == "industrial_gases"
    assert sec.explain("electricity")["price"]["parts"]


def test_more_research_methods_link_to_expected_inventions():
    from worldmodel_contract import catalogue
    linked = {f["id"]: {x["sector"] for x in sec.research_for_invention(f["id"])} for f in catalogue.inventions()["future"]}
    assert {"hydrogen", "fertilizer_n", "ships", "aircraft"} <= linked["cheap-clean-hydrogen"]
    assert {"beef", "sheep", "dairy"} <= linked["methane-vaccine"]
    assert {"nickel", "cobalt", "rare_earths"} <= linked["deep-sea-mining"]
    assert linked["perovskite-solar"] == {"silicon_solar"} and "finance" in linked["digital-cash"]
    # every expected invention that industry works on is reached from at least one sector
    assert sum(1 for v in linked.values() if v) >= 38


def test_last_gap_sectors():
    for sid, at in [("veg_oils", "veg_oils"), ("crop_chemicals", "herbicides"), ("gems", "diamonds"), ("scrap", "steel_scrap"),
                    ("cosmetics", "cosmetics"), ("paints", "paints"), ("seeds_flowers", "seeds"), ("packaging", "cartons"),
                    ("health_care", "hospital_supplies"), ("telecoms", "mobile_subscriptions"), ("media", "royalties"),
                    ("water", "water_withdrawals")]:
        assert sec.routes(sid)[0]["at"] == at and sec.explain(sid)["nz"]
    assert sec.hs_stage("720410") == "steel_scrap" and sec.hs_stage("380830") == "herbicides"
    assert sec.hs_stage("851790") == "network_equipment" and sec.hs_stage("852520") == "phones"


def test_usgs_2026_long_table():
    """MCS 2026's one long table (Windows-1252): only world production rows count, the
    world total lands on the world entity, metric tons become kilograms where the stage
    counts kilograms, and withheld (W) or uncountable (XX) values are left out."""
    from worldmodel_data.connectors.sectors import usgs_long_rows
    from worldmodel_data.connectors.tabular import Rows
    import csv, io
    from worldmodel_data.connectors.sectors import _text
    table = list(csv.reader(io.StringIO(_text(FIXTURES / "usgs_mcs" / "MCS2026_Commodities_Data.csv"))))
    rows, found = Rows(), set()
    assert usgs_long_rows(table, rows, found)
    got = {(r[1], r[2], r[3].year): r[5] for r in rows.rows}
    assert got[("CHN", "sp_gallium", 2025)] == 760_000
    assert got[("world", "sp_gallium", 2025)] == 770_000
    assert got[("CHN", "sp_indium", 2025)] == 690_000
    assert got[("PER", "sp_arsenic", 2025)] == 27_000
    assert not any(e == "USA" for e, _, _ in got)  # salient statistics and withheld figures skipped
    assert not any(i == "sp_arsenic" and e == "world" for e, i, _ in got)
    assert {"gallium", "indium", "arsenic"} <= found
    assert not usgs_long_rows([["SOURCE", "COMMODITY", "COUNTRY", "TYPE"]], Rows(), set())


def test_usgs_2026_in_the_warehouse(con):
    assert value(con, "CHN", "sp_gallium", "2025-01-01", source="usgs_mcs") == 760_000
    assert value(con, "world", "sp_gallium", "2025-01-01", source="usgs_mcs") == 770_000


def test_grades_and_which_plants_take_them():
    assert sec._validate_grades() == []
    assert sec._validate_refineries() == []
    oil = sec.grades("oil")[0]
    assert oil["at"] == "crude_oil"
    takes = {p["id"]: set(p["takes"]) for p in oil["plants"]}
    assert "wcs" in takes["deep"] and "wcs" not in takes["cracking"] and "wcs" not in takes["simple"]
    assert "brent" in takes["simple"] and "urals" in takes["cracking"] and "urals" not in takes["simple"]
    assert any(r["c"] == "NZL" and r["fit"] == "bad" for r in oil["countries"]["rows"])
    assert sec.in_box({"x": 1.0}, {"x": [0, 2]}) and not sec.in_box({"x": 3, "y": 5}, {"x": [0, 4], "y": [10, 20]})
    assert any(r["c"] == "NZL" and r["status"] == "closed" for r in sec.refineries())


def test_other_sectors_grades():
    want = {"uranium", "steel", "coal", "copper", "aluminium", "gas", "wheat", "lithium", "rare_earths", "gold", "fertilizer_p", "forestry"}
    assert want <= set(sec.grade_sectors())
    assert [g["at"] for g in sec.grades("oil")] == ["crude_oil", "diesel"]
    lithium = {p["id"]: set(p["takes"]) for p in sec.grades("lithium")[0]["plants"]}
    assert "greenbushes" in lithium["spod_conv"] and "atacama" not in lithium["spod_conv"] and "atacama" in lithium["brine_plant"]
    gold = {p["id"]: set(p["takes"]) for p in sec.grades("gold")[0]["plants"]}
    assert "macraes" in gold["pox"] and "macraes" not in gold["cil"]


def test_usgs_element_prices_from_the_long_table():
    """Oxide prices from the rare earths, yttrium and scandium chapters (rows laid out as in the
    real MCS 2026 file): one element per row, mischmetal, NdPr, metal and alloy prices left out."""
    from worldmodel_data.connectors.sectors import _text, usgs_element_prices
    from worldmodel_data.connectors.tabular import Rows
    import csv, io
    table = list(csv.reader(io.StringIO(_text(FIXTURES / "usgs_mcs" / "MCS2026_Commodities_Data.csv"))))
    rows, found = Rows(), set()
    usgs_element_prices(table, rows, found)
    got = {(r[1], r[2], r[3].year): r[5] for r in rows.rows}
    assert got == {("world", "ree_price_ce", 2025): 1.71, ("world", "ree_price_dy", 2024): 257, ("world", "ree_price_nd", 2024): 56,
                   ("world", "ree_price_y", 2025): 9, ("world", "ree_price_sc", 2024): 665}  # Y2O3 counts as oxide; a range gives its middle
    assert found == {"ree_price_ce", "ree_price_dy", "ree_price_nd", "ree_price_y", "ree_price_sc"}


def test_sector_elements_are_valid():
    assert sec._validate_elements() == []
    e = sec.elements("rare_earths")
    assert len(e["elements"]) == 17
    by = {x["sym"]: x for x in e["elements"]}
    assert by["Sm"]["rule"] == "licence" and by["Y"]["rule"] == "licence" and by["Er"]["rule"] == "paused"
    assert set(sec.element_prices().values()) <= set(by)
    assert sec.elements("copper") is None


def test_steel_rows_dropped_by_the_2026_fix_do_not_stop_the_build(tmp_path):
    """worldsteel stage_version 3 stops reading the 2026 booklet's shares as tonnes, so its crude steel rows
    go (USGS's are shown): that build must go live. The allowance ends with the next loader change."""
    import duckdb

    from worldmodel_data import gates

    old = tmp_path / "old.duckdb"
    with duckdb.connect(str(old)) as c:
        c.execute("CREATE TABLE series (source_id VARCHAR, indicator_id VARCHAR)")
        c.executemany("INSERT INTO series VALUES (?, ?)", [("worldsteel", "sp_crude_steel")] * 72)
    now = duckdb.connect()
    now.execute("CREATE TABLE series (source_id VARCHAR, indicator_id VARCHAR)")
    status = lambda v: {c.check_id: c for c in gates.shrinkage(now, old, allow_shrink=False,  # noqa: E731
                                                                 stage_versions={"worldsteel": v})}["shrinkage:worldsteel:sp_crude_steel"]
    assert status(3).status == "warn" and "USGS" in status(3).detail
    assert status(2).status == "fail" and status(4).status == "fail"
