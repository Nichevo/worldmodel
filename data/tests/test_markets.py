"""Markets (daily exchange rates, gas and oil storage, JODI stocks), BIS effective exchange
rates and the Stats NZ regions. All from small sample files."""

import json
from pathlib import Path

import duckdb
import pytest

from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.statsnz import parse_flows, pick_flow, read_flows, region_of
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"
SOURCES = ("ecb_fx", "fed_h10", "fred_markets", "gie_agsi", "eia", "jodi", "statsnz", "bis")


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    home = Paths(tmp_path_factory.mktemp("markets") / "var")
    store = VintageStore(home)
    for source in ("un_wpp",) + SOURCES:
        CONNECTORS[source]().ingest(store, FIXTURES / source)
    return duckdb.connect(str(build(home).path), read_only=True)


def value(con, entity, indicator, period, source=None, freq=None):
    sql = "SELECT value FROM series WHERE entity_id = ? AND indicator_id = ? AND period_start = ? AND breakdown = ''"
    params = [entity, indicator, period]
    if source:
        sql += " AND source_id = ?"
        params.append(source)
    if freq:
        sql += " AND freq = ?"
        params.append(freq)
    r = con.execute(sql, params).fetchone()
    return r[0] if r else None


def test_ecb_rates_per_us_dollar_on_every_user_of_the_currency(con):
    assert value(con, "NZL", "fx_usd_d", "2024-01-02", "ecb_fx") == pytest.approx(1.7408 / 1.0956)
    assert value(con, "DEU", "fx_usd_d", "2024-01-02", "ecb_fx") == pytest.approx(1 / 1.0956)
    assert value(con, "eu", "fx_usd_d", "2024-01-02", "ecb_fx") == pytest.approx(1 / 1.0956)
    assert value(con, "USA", "fx_usd_d", "2024-01-02", "ecb_fx") == 1
    # Croatia: kuna until 2022, the euro from 2023; Bulgaria's lev until 2025
    assert value(con, "HRV", "fx_usd_d", "2022-12-30", "ecb_fx") == pytest.approx(7.5365 / 1.0666)
    assert value(con, "HRV", "fx_usd_d", "2024-01-02", "ecb_fx") == pytest.approx(1 / 1.0956)
    assert value(con, "BGR", "fx_usd_d", "2024-01-02", "ecb_fx") == pytest.approx(1.9558 / 1.0956)
    freq, f = con.execute("SELECT frequency, default_on FROM indicators WHERE indicator_id = 'fx_usd_d'").fetchone()
    assert freq == "D" and f is False
    ranks = con.execute("SELECT source_id FROM indicator_sources WHERE indicator_id = 'fx_usd_d' ORDER BY rank").fetchall()
    assert [r[0] for r in ranks] == ["ecb_fx", "fed_h10"]


def test_fed_rates_reach_back_and_invert_dollar_quotes(con):
    assert value(con, "NZL", "fx_usd_d", "1985-01-02", "fed_h10") == pytest.approx(1 / 0.49)
    assert value(con, "NZL", "fx_usd_d", "1985-01-03", "fed_h10") is None
    assert value(con, "JPN", "fx_usd_d", "1985-01-02", "fed_h10") == pytest.approx(251.8)
    assert value(con, "TWN", "fx_usd_d", "2024-01-02", "fed_h10") == pytest.approx(30.75)


def test_fred_daily_markets(con):
    assert value(con, "USA", "mk_bond_10y_d", "2026-12-03", "fred_markets", "D") == pytest.approx(4.15)
    assert value(con, "USA", "mk_bond_10y_d", "2026-12-02") is None  # "." is no value
    assert value(con, "USA", "mk_sp500", "2026-12-01") == pytest.approx(6500.5)
    assert value(con, "world", "mk_brent", "2026-12-01") == pytest.approx(63.2)
    listed = {r[0] for r in con.execute("SELECT indicator_id FROM indicators WHERE indicator_id LIKE 'mk_%'").fetchall()}
    assert listed == {"mk_bond_10y_d", "mk_sp500", "mk_brent"}  # only series with a file


def test_gas_storage_and_lng(con):
    assert value(con, "eu", "gas_storage_fill", "2024-01-02") == pytest.approx(85.7)
    assert value(con, "DEU", "gas_storage_twh", "2024-01-01") == pytest.approx(227.1)
    assert value(con, "DEU", "gas_storage_fill", "2024-01-02") is None  # "-" in the file
    assert value(con, "GBR", "lng_stock_fill", "2024-01-01") == pytest.approx(70)


def test_eia_weekly_stocks(con):
    assert value(con, "USA", "us_spr_stocks", "2024-01-05") == pytest.approx(354.4)
    assert value(con, "USA", "us_gas_storage", "2024-01-05") == 3336
    assert con.execute("SELECT frequency FROM indicators WHERE indicator_id = 'us_spr_stocks'").fetchone()[0] == "W"


def test_jodi_stocks_and_days_of_cover(con):
    assert value(con, "NZL", "jodi_product_stocks", "2024-01-01", freq="M") == 6200
    assert value(con, "NZL", "jodi_crude_stocks", "2024-01-01", freq="M") == 1500  # thousand barrels, not tonnes
    assert value(con, "NZL", "jodi_product_days", "2024-01-01", freq="M") == pytest.approx(6200 / 155)
    assert value(con, "AUS", "jodi_product_days", "2024-01-01") is None  # no demand figure


def test_bis_effective_exchange_rates(con):
    assert value(con, "NZL", "bis_eer_nominal", "2023-01-01", freq="A") == pytest.approx(99.0)
    assert value(con, "NZL", "bis_eer_nominal_m", "2023-02-01", freq="M") == pytest.approx(99.5)
    assert value(con, "eu", "bis_eer_nominal", "2023-01-01", freq="A") == pytest.approx(95.0)
    assert value(con, "NZL", "bis_policy_rate_m", "2023-01-01", freq="M") == pytest.approx(4.75)


def test_regions_from_stats_nz_files(con):
    assert value(con, "NZ-NTL", "nzreg_population", "2023-01-01") == 203900  # the total, not males
    assert value(con, "NZ-AUK", "nzreg_population", "2023-01-01") == 1739300
    assert value(con, "NZ-MWT", "nzreg_population", "2023-01-01") == 260900  # macron in the label
    assert value(con, "NZ-NTL", "nzreg_maori", "2023-01-01") == 72000
    assert value(con, "NZ-MWT", "nzreg_maori", "2023-01-01") == 60000  # no macron in the label
    kind = con.execute("SELECT type FROM entities WHERE entity_id = 'NZ-AUK'").fetchone()[0]
    assert kind == "subnational"
    parent = con.execute("SELECT parent_id, code FROM subdivisions WHERE entity_id = 'NZ-AUK'").fetchone()
    assert parent == ("NZL", "02")


def test_region_names_and_table_choice():
    assert region_of("08: Manawatū-Whanganui Region") == "NZ-MWT"
    assert region_of("Hawke's Bay") == "NZ-HKB"
    assert region_of("0100: Far North District") is None
    xml = ("<m:Structure xmlns:m='m' xmlns:s='s' xmlns:c='c'><m:Structures><s:Dataflows>"
           "<s:Dataflow id='POPES_SUB_001' agencyID='STATSNZ' version='1.0'><c:Name xml:lang='en'>Subnational population estimates (TA)</c:Name></s:Dataflow>"
           "<s:Dataflow id='POPES_SUB_006' agencyID='STATSNZ' version='1.0'><c:Name xml:lang='en'>Subnational population estimates (RC, SA2), by age and sex</c:Name></s:Dataflow>"
           "</s:Dataflows></m:Structures></m:Structure>")
    flows = parse_flows(xml)
    assert len(flows) == 2
    assert pick_flow(flows, {"find": ["subnational", "population", "estimates"], "prefer": ["rc", "sex"]})["id"] == "POPES_SUB_006"
    assert pick_flow(flows, {"find": ["census"]}) is None
    # The same list with a byte order mark, gzipped, or as SDMX-JSON; a web page fails saying what came back.
    import gzip

    import pytest

    from worldmodel_data.connectors.base import ConnectorError

    assert read_flows(b"\xef\xbb\xbf" + xml.encode()) == flows
    assert read_flows(gzip.compress(xml.encode())) == flows
    js = {"data": {"dataflows": [{"id": "POPES_SUB_006", "agencyID": "STATSNZ", "version": "1.0",
                                  "names": {"en": "Subnational population estimates (RC, SA2), by age and sex"}}]}}
    assert read_flows(json.dumps(js).encode())[0]["id"] == "POPES_SUB_006"
    with pytest.raises(ConnectorError, match="neither XML nor JSON; it starts: 'Access denied"):
        read_flows(b"Access denied due to invalid subscription key.")


def _q(con):
    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return q


def test_currency_pairs_storage_and_regions_for_the_app(con):
    from worldmodel_api import markets

    q = _q(con)
    fx = markets.fx(q, "NZL", ["JPN", "eu"], 2024, 2024)
    assert fx["currency"] == "NZD" and fx["step"] == "day"
    jpy = next(p for p in fx["partners"] if p["entity_id"] == "JPN")
    assert dict(jpy["points"])["2024-01-02"] == pytest.approx(155.65 / 1.7408)  # yen per NZ dollar
    idx = markets.fx(q, "NZL", ["JPN"], 2024, 2024, mode="index")["partners"][0]["points"]
    assert idx[0][1] == pytest.approx(100)
    assert any(c["currency"] == "EUR" and c["entity_id"] == "eu" for c in markets.fx(q, "NZL", None, None, None)["choices"])
    assert markets.top_partners(q, "NZL")[:1] == ["USA"]  # no trade figures here: the standard list
    items = markets.storage_list(q)
    assert {"indicator_id": "gas_storage_fill", "entity_id": "eu"}.items() <= next(i for i in items if i["entity_id"] == "eu").items()
    s = markets.storage(q, "gas_storage_fill", "eu", 5)
    assert s["year"] == 2024 and s["latest"]["value"] == pytest.approx(85.7) and s["years"]["2024"][0][0] == 1
    nz = markets.storage(q, "jodi_product_days", "NZL", 5)
    assert nz["frequency"] == "M" and nz["years"]["2024"][0][0] == 15  # mid-January
    nzl = next(i for i in items if i["entity_id"] == "NZL" and i["indicator_id"] == "jodi_product_stocks")
    assert nzl["region"] == "Oceania" and nzl["subregion"] == "Australia and New Zealand" and nzl["summable"]
    assert not next(i for i in items if i["indicator_id"] == "jodi_product_days")["summable"]
    # Totals over the years: the last figure of each year, added up by continent or by country.
    t = markets.storage_totals(q, "jodi_product_stocks", "region")
    parts = {p["name"]: dict(p["points"]) for p in t["parts"]}
    assert parts["Oceania"] == {"2023": 3000, "2024": 26200} and parts["Europe"]["2024"] == 9000
    assert dict(t["total"])["2024"] == 35200 and t["countries"] == [1, 3]
    t = markets.storage_totals(q, "jodi_product_stocks", "country", "oceania", top=1)
    assert [p["name"] for p in t["parts"]] == ["Australia", "Other"] and t["group_name"] == "Oceania"
    assert dict(t["total"])["2024"] == 26200
    m = markets.storage_totals(q, "jodi_product_stocks", "region", step="month")
    assert m["periods"] == ["2023-12", "2024-01"]
    assert markets.storage_totals(q, "jodi_product_days", "region") is None  # days of cover are not added up
    r = markets.regions(q, "NZL")
    assert len(r["regions"]) == 16
    pop = next(m for m in r["measures"] if m["indicator_id"] == "nzreg_population")
    assert pop["values"]["NZ-AUK"]["2023"] == 1739300
    assert len(markets.regions(q, "AUS")["regions"]) == 8  # the states and territories
    assert markets.regions(q, "JPN")["regions"] == []


def test_census_tables_as_the_data_explorer_gives_them(tmp_path):
    """A year dimension of its own (CEN23_YEAR_001), bare area codes named from the table's
    structure, and a key asking only for the regions and totals."""
    from worldmodel_data.connectors.statsnz import parse_structure, plan_key, read_table

    xml = """<m:Structure xmlns:m='m' xmlns:s='s' xmlns:c='c'><m:Structures><s:Codelists>
      <s:Codelist id='CL_YEAR'><c:Name xml:lang='en'>Census year</c:Name><s:Code id='2018'><c:Name>2018</c:Name></s:Code><s:Code id='2023'><c:Name>2023</c:Name></s:Code></s:Codelist>
      <s:Codelist id='CL_AREA'><c:Name xml:lang='en'>Area</c:Name>""" + "".join(
        f"<s:Code id='{c}'><c:Name xml:lang='en'>{n}</c:Name></s:Code>" for c, n in [
            ("01", "Northland Region"), ("02", "Auckland Region"), ("03", "Waikato Region"), ("04", "Bay of Plenty Region"),
            ("05", "Gisborne Region"), ("06", "Hawke's Bay Region"), ("07", "Taranaki Region"), ("08", "Manawatū-Whanganui Region"),
            ("100100", "Some SA2")]) + """</s:Codelist>
      <s:Codelist id='CL_ETH'><c:Name xml:lang='en'>Ethnicity</c:Name><s:Code id='2'><c:Name>Māori</c:Name></s:Code><s:Code id='3'><c:Name>Pacific Peoples</c:Name></s:Code>
        <s:Code id='999'><c:Name>Total - ethnicity</c:Name></s:Code></s:Codelist>
      </s:Codelists><s:DataStructures><s:DataStructure id='DSD'><s:DataStructureComponents><s:DimensionList>
      <s:Dimension id='CEN23_YEAR_001' position='1'><s:LocalRepresentation><s:Enumeration><Ref id='CL_YEAR' class='Codelist'/></s:Enumeration></s:LocalRepresentation></s:Dimension>
      <s:Dimension id='CEN23_GEO_008' position='2'><s:LocalRepresentation><s:Enumeration><Ref id='CL_AREA' class='Codelist'/></s:Enumeration></s:LocalRepresentation></s:Dimension>
      <s:Dimension id='CEN23_ETH_002' position='3'><s:LocalRepresentation><s:Enumeration><Ref id='CL_ETH' class='Codelist'/></s:Enumeration></s:LocalRepresentation></s:Dimension>
      </s:DimensionList></s:DataStructureComponents></s:DataStructure></s:DataStructures></m:Structures></m:Structure>"""
    st = parse_structure(xml)
    assert [d for d, _, _ in st["dims"]] == ["CEN23_YEAR_001", "CEN23_GEO_008", "CEN23_ETH_002"]
    assert plan_key(st, [{"id": "a", "keep": {"ethnic": "maori"}}, {"id": "b", "keep": {}}]) == ".01+02+03+04+05+06+07+08.2+999"
    labels = {d: st["codes"][cl] for d, _, cl in st["dims"]}
    lines = ["DATAFLOW,CEN23_YEAR_001: Census year,CEN23_GEO_008: Area,CEN23_ETH_002: Ethnicity,OBS_VALUE"]
    for n, code in enumerate(["01", "02", "03", "04", "05", "06", "07", "08"]):
        lines += [f"STATSNZ:CEN23_POP_001(1.0),2023: 2023,{code},2: Māori,{100 + n}",
                  f"STATSNZ:CEN23_POP_001(1.0),2023: 2023,{code},999: Total - ethnicity,{1000 + n}"]
    f = tmp_path / "CEN23_POP_001.csv"
    f.write_text("\n".join(lines), encoding="utf-8")
    assert read_table(f, {"id": "a", "keep": {"ethnic": "maori"}}, labels)[("NZ-MWT", 2023)] == 107
    assert read_table(f, {"id": "b", "keep": {}}, labels)[("NZ-NTL", 2023)] == 1000
    assert read_table(f, {"id": "c", "keep": {"ethnic": "asian"}}, labels) == {}  # asked for and missing: skipped, not the total
    assert read_table(f, {"id": "b", "keep": {}}) == {}  # bare codes and no names: no regions found


def test_census_median_income_with_median_age_rows_too(tmp_path):
    """Stats NZ's CEN23_INC_004 now has a median row on the income AND age dimensions, and both
    a 'Total stated' and a plain total for ethnicity: the median income, plain totals elsewhere."""
    from worldmodel_data.connectors.statsnz import read_table

    head = ("DATAFLOW,CEN23_YEAR_001: Census year,CEN23_GEO_002: Area,CEN23_TOI_002: Total personal income,"
            "CEN23_ETH_002: Ethnicity,CEN23_AGE_008: Age,CEN23_GEN_002: Gender,OBS_VALUE,OBS_STATUS: Observation Status")
    regions = ["01: Northland Region", "02: Auckland Region", "03: Waikato Region", "04: Bay of Plenty Region",
               "05: Gisborne Region", "06: Hawke's Bay Region", "07: Taranaki Region", "08: Manawatū-Whanganui Region"]
    lines = [head]
    for n, r in enumerate(regions):
        for eth, add in [("777: Total stated - ethnicity", 1), ("999: Total - ethnicity", 0)]:
            lines += [f"X,2023: 2023,{r},Median: Median ($) - total personal income,{eth},99: Total - age,99,{40000 + n + add},",
                      f"X,2023: 2023,{r},999: Total - total personal income,{eth},Median: Median - age,99,{50 + n},",
                      f"X,2023: 2023,{r},999: Total - total personal income,{eth},99: Total - age,99,{150000 + n},"]
    f = tmp_path / "CEN23_INC_004.csv"
    f.write_text("\n".join(lines), encoding="utf-8")
    for keep in ({"personal income": "median"}, {"*": "median"}):
        got = read_table(f, {"id": "nzreg_median_income", "keep": keep})
        assert len(got) == 8 and got[("NZ-NTL", 2023)] == 40000, keep


def test_jodi_refined_fuels_by_year(con):
    assert value(con, "NZL", "fuel_diesel_use", "2024-01-01", freq="A") == 3_000_000  # 12 x 250 kt
    assert value(con, "NZL", "fuel_diesel_imports", "2024-01-01", freq="A") == 2_880_000
    assert value(con, "NZL", "fuel_jet_fuel_imports", "2024-01-01", freq="A") == 1_200_000
    assert value(con, "AUS", "sp_petrol", "2024-01-01", freq="A") == 3_600_000  # refinery output is the stage's production
    assert value(con, "NZL", "fuel_diesel_use", "2025-01-01") is None  # half a year is left out


def test_statsnz_national_monthly_visitor_arrivals(con):
    # every other dimension held at its total; each month kept (freq M)
    assert value(con, "NZL", "nz_visitor_arrivals_m", "2025-01-01", "statsnz", "M") == 440000
    assert value(con, "NZL", "nz_visitor_arrivals_m", "2024-07-01", "statsnz", "M") == 180000
    n = con.execute("SELECT count(*) FROM series WHERE indicator_id = 'nz_visitor_arrivals_m' AND freq = 'M'").fetchone()[0]
    assert n == 24


def test_statsnz_national_key_asks_for_totals_only():
    from worldmodel_data.connectors.statsnz import month_of, plan_key_national

    st = {"dims": [("ITM_CTRY", "Country of residence", "CL_C"), ("ITM_PURP", "Travel purpose", "CL_P"), ("TIME_PERIOD", "Time", None)],
          "codes": {"CL_C": {"TOT": "Total all countries", "AU": "Australia"}, "CL_P": {"TOT": "Total all purposes", "HOL": "Holiday"}}}
    assert plan_key_national(st, [{"id": "x", "keep": {}}]) == "TOT.TOT."
    assert str(month_of("2025-03")) == "2025-03-01" and month_of("2025") is None and month_of("2025-Q1") is None


def test_gie_past_years_are_asked_for_again_once_a_month(tmp_path):
    from datetime import date
    from worldmodel_data.connectors.markets import gie_recheck_due
    marker = tmp_path / "past_years_checked.txt"
    assert gie_recheck_due(marker, date(2026, 12, 15))  # never checked
    marker.write_text("2026-12-01")
    assert not gie_recheck_due(marker, date(2026, 12, 15))
    assert gie_recheck_due(marker, date(2026, 12, 31))
    marker.write_text("garbled")
    assert gie_recheck_due(marker, date(2026, 12, 15))


def test_reused_earlier_files_are_told_in_one_line(tmp_path, caplog):
    import logging
    root = tmp_path / "raw" / "gie_agsi"
    old = root / "2026-12-14" / "20261214T040853Z"
    old.mkdir(parents=True)
    names = [f"agsi_DK_{y}.json" for y in range(2016, 2026)]
    for n in names:
        (old / n).write_text("[]")
    here = root / "_incoming" / "20261215T070000Z"
    here.mkdir(parents=True)
    c = CONNECTORS["gie_agsi"]()
    with caplog.at_level(logging.INFO, logger="worldmodel_data"):
        assert all(c.earlier_copy(here, n) for n in names)
        c._say_reused()
    lines = [r.getMessage() for r in caplog.records if r.levelno >= logging.INFO and "gie_agsi" in r.getMessage()]
    assert lines == ["gie_agsi: 10 files reused from 20261214T040853Z"]


def test_jodi_gas_address_comes_from_its_page(tmp_path, monkeypatch):
    from worldmodel_data.connectors.base import ConnectorError

    jodi = CONNECTORS["jodi"]()
    page = '<a href="/_resources/files/downloads/gas-data/jodi_gas_csv_beta.zip">old</a><a href="/jodi-publisher/gas/33/GAS_world_NewFormat.zip">CSV</a>'
    monkeypatch.setattr(jodi, "get", lambda url, to, **kw: to.write_text(page))
    assert jodi._gas_url(tmp_path) == "https://www.jodidata.org/jodi-publisher/gas/33/GAS_world_NewFormat.zip"

    def refuse(url, to, **kw):
        raise ConnectorError("no")

    monkeypatch.setattr(jodi, "get", refuse)
    assert jodi._gas_url(tmp_path) is None and not list(tmp_path.iterdir())
