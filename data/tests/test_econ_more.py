"""More economic figures (OECD tables, BIS, Eurostat, FRED, World Bank governance, Tax Foundation,
credit ratings, TI CPI, ILOSTAT quarterly, MBIE fuel) on small fixtures."""

import json

import duckdb
import pytest
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.econ_more import rating_score, ratings_rows, score_letters, ti_cpi_rows
from worldmodel_data.vintage_store import VintageStore

PRICES = (
    "STRUCTURE,STRUCTURE_ID,STRUCTURE_NAME,ACTION,REF_AREA,Reference area,FREQ,Frequency of observation,METHODOLOGY,Methodology,"
    "MEASURE,Measure,UNIT_MEASURE,Unit of measure,EXPENDITURE,Expenditure,ADJUSTMENT,Adjustment,TRANSFORMATION,Transformation,"
    "TIME_PERIOD,Time period,OBS_VALUE,Observation value,UNIT_MULT,Unit multiplier\n"
    + "".join(f"DATAFLOW,X,X,I,{a},X,{f},X,{m},X,CPI,X,{u},X,{e},X,N,X,{t},X,{p},,{v},,0\n" for a, f, m, u, e, t, p, v in [
        ("USA", "M", "N", "IX", "_T", "_Z", "2026-09", 320.0),
        ("USA", "M", "N", "IX", "_T", "_Z", "2026-10", 321.6),
        ("USA", "M", "N", "PA", "_TXCP01_NRG", "GY", "2026-10", 3.0),
        ("USA", "M", "N", "PA", "CP01", "GY", "2026-10", 2.4),
        ("NZL", "Q", "N", "PA", "_TXCP01_NRG", "GY", "2026-Q3", 2.9),
        ("FRA", "M", "HICP", "PA", "_T", "GY", "2026-10", 1.1),
        ("FRA", "M", "N", "PA", "CP045_0722", "GY", "2026-10", -4.2),
    ]))

LABOUR = (
    "STRUCTURE,STRUCTURE_ID,STRUCTURE_NAME,ACTION,REF_AREA,Reference area,MEASURE,Measure,UNIT_MEASURE,Unit,TRANSFORMATION,T,"
    "ADJUSTMENT,A,SEX,S,AGE,Age,ACTIVITY,Act,FREQ,F,TIME_PERIOD,Time,OBS_VALUE,Value,UNIT_MULT,Mult\n"
    + "".join(f"DATAFLOW,X,X,I,{a},X,{m},X,{u},X,_Z,X,Y,X,_T,X,{age},X,_Z,X,{f},X,{p},,{v},,{mult}\n" for a, m, u, age, f, p, v, mult in [
        ("AUS", "EMP", "PS", "Y_GE15", "M", "2026-09", 14800.0, 3),
        ("AUS", "EMP", "PS", "Y_GE15", "M", "2026-10", 14842.5, 3),
        ("AUS", "EMP", "PS", "Y15T64", "M", "2026-10", 13000.0, 3),  # the 15+ figure wins
        ("AUS", "UNE_LF_M", "PT_LF_SUB", "Y15T24", "M", "2026-10", 9.8, 0),
        ("AUS", "LF_WAP", "PT_WAP_SUB", "Y15T64", "Q", "2026-Q3", 81.2, 0),
    ]))

QNA = (
    "STRUCTURE,STRUCTURE_ID,STRUCTURE_NAME,ACTION,FREQ,F,ADJUSTMENT,A,REF_AREA,Area,SECTOR,S,COUNTERPART_SECTOR,C,TRANSACTION,T,"
    "INSTR_ASSET,I,ACTIVITY,Act,EXPENDITURE,E,UNIT_MEASURE,U,PRICE_BASE,P,TRANSFORMATION,TR,TABLE_IDENTIFIER,TI,TIME_PERIOD,Time,"
    "OBS_VALUE,Value\n"
    + "".join(f"DATAFLOW,X,X,I,Q,X,Y,X,{a},X,S1,X,S1,X,{t},X,_Z,X,{act},X,_Z,X,XDC,X,{pb},X,N,X,T0102,X,{p},,{v}\n"
              for a, t, act, pb, p, v in [
                  ("NZL", "B1GQ", "_Z", "LR", "2025-Q2", 100.0),
                  ("NZL", "B1GQ", "_Z", "LR", "2026-Q2", 99.0),
                  ("NZL", "B1GQ", "_Z", "V", "2026-Q2", 110.0),  # current prices: not used
                  ("NZL", "B1G", "C", "LR", "2025-Q2", 20.0),
                  ("NZL", "B1G", "C", "LR", "2026-Q2", 19.0),
              ]))

WAGES = ("STRUCTURE,STRUCTURE_ID,STRUCTURE_NAME,ACTION,REF_AREA,Area,MEASURE,M,UNIT_MEASURE,U,PAY_PERIOD,PP,PRICE_BASE,PB,"
         "AGGREGATION_OPERATION,AO,SEX,S,TIME_PERIOD,Time,OBS_VALUE,Value\n"
         "DATAFLOW,X,X,I,NZL,X,WG,X,USD_PPP,X,A,X,Q,X,MEAN,X,_Z,X,2024,,58000\n"
         "DATAFLOW,X,X,I,NZL,X,WG,X,NZD,X,A,X,V,X,MEAN,X,_Z,X,2024,,74000\n")

CIT = ("STRUCTURE,STRUCTURE_ID,STRUCTURE_NAME,ACTION,REF_AREA,Area,FREQ,F,MEASURE,M,TARGETING,T,UNIT_MEASURE,U,SECTOR,S,"
       "DIV_TREATMENT,D,RATE_STRUCTURE,R,TAX_BASE,B,TIME_PERIOD,Time,OBS_VALUE,Value\n"
       "DATAFLOW,X,X,I,USA,X,A,X,CIT_C,X,_Z,X,PT,X,S13,X,_Z,X,_Z,X,_Z,X,2025,,25.6\n")

CBTA = ("FREQ,REF_AREA,COMP_METHOD,UNIT_MEASURE,CURRENCY,TRANSFORMATION,DECIMALS,UNIT_MULT,TIME_PERIOD,OBS_VALUE\n"
        "M,NZ,B,USD,_Z,N,2,9,2026-09,43.9\n"
        "M,NZ,B,XDC,NZD,N,3,9,2026-09,75.1\n"
        "M,NZ,B,USD,_Z,B,3,9,2026-09,1.0\n")
CREDIT = ("FREQ,BORROWERS_CTY,TC_BORROWERS,TC_LENDERS,VALUATION,UNIT_TYPE,TC_ADJUST,TIME_PERIOD,OBS_VALUE\n"
          "Q,NZ,P,A,M,770,A,2026-Q2,161.9\n")

# The new table (NACE Rev. 2.1): the newest euro area carries the whole history, the one before stops.
JVS = ("DATAFLOW,LAST UPDATE,freq,nace_r2_1,sizeclas,s_adj,indic_em,geo,TIME_PERIOD,OBS_VALUE,OBS_FLAG,CONF_STATUS\n"
       "ESTAT:JVS_Q_R21(1.0),x,Q,B-T,TOTAL,NSA,JVR,DE,2026-Q2,3.0,,\n"
       "ESTAT:JVS_Q_R21(1.0),x,Q,B-T,TOTAL,SA,JVR,DE,2026-Q2,2.8,,\n"
       "ESTAT:JVS_Q_R21(1.0),x,Q,B-T,TOTAL,NSA,JVR,EL,2026-Q2,1.4,,\n"
       "ESTAT:JVS_Q_R21(1.0),x,Q,B-T,TOTAL,SA,JVR,EA20,2026-Q1,2.2,,\n"
       "ESTAT:JVS_Q_R21(1.0),x,Q,B-T,TOTAL,SA,JVR,EA21,2026-Q1,2.1,,\n"
       "ESTAT:JVS_Q_R21(1.0),x,Q,B-T,TOTAL,SA,JVR,EA21,2026-Q2,2.0,,\n")
JVS_OLD = ("DATAFLOW,LAST UPDATE,freq,s_adj,nace_r2,sizeclas,indic_em,geo,TIME_PERIOD,OBS_VALUE,OBS_FLAG,CONF_STATUS\n"
       "ESTAT:JVS_Q_NACE2(1.0),x,Q,NSA,B-S,TOTAL,JVR,DE,2026-Q2,3.0,,\n"
       "ESTAT:JVS_Q_NACE2(1.0),x,Q,SA,B-S,TOTAL,JVR,DE,2026-Q2,2.8,,\n"
       "ESTAT:JVS_Q_NACE2(1.0),x,Q,NSA,B-S,TOTAL,JVR,EL,2026-Q2,1.4,,\n")
TENURE = ("DATAFLOW,LAST UPDATE,freq,rskpovth,hhcomp,tenure,unit,geo,TIME_PERIOD,OBS_VALUE,OBS_FLAG,CONF_STATUS\n"
          "ESTAT:ILC_LVHO02(1.0),x,A,TOTAL,TOTAL,OWN,PC,DE,2024,47.2,,\n")

H = "ESTAT:PRC_HICP_MINR(1.0),17/12/26 11:00:00,M"
HICP = ("DATAFLOW,LAST UPDATE,freq,unit,coicop18,geo,TIME_PERIOD,OBS_VALUE,OBS_FLAG,CONF_STATUS\n"
        f"{H},RCH_A,TOTAL,EA,2026-10,3.5,,\n{H},RCH_A,TOTAL,EA,2026-11,3.7,,\n"
        f"{H},RCH_A,TOTAL,EA20,2026-11,3.6,,\n"  # fixed composition: left out
        f"{H},RCH_A,TOTAL,EU27_2020,2026-11,3.9,,\n{H},RCH_A,TOTAL,FR,2026-11,3.1,,\n"
        f"{H},RCH_A,TOTAL,EL,2026-11,2.9,,\n{H},RCH_M,TOTAL,FR,2026-11,0.2,,\n"
        f"{H},RCH_A,TOT_X_NRG_FOOD,EA,2026-11,2.4,,\n{H},RCH_A,NRG,EA,2026-11,7.6,,\n"
        f"{H},RCH_A,CP01,FR,2026-11,1.4,,\n{H},RCH_A,CP04,FR,2026-11,5.2,,\n"
        f"{H},I25,TOTAL,FR,2026-11,103.1,,\n{H},RCH_A,TOTAL,US,2026-11,2.7,,\n")

P = "ESTAT:STS_INPP_M(1.0),x,M,PRC_PRR,B-E36,NSA,PCH_SM"
PPI = ("DATAFLOW,LAST UPDATE,freq,indic_bt,nace_r2,s_adj,unit,geo,TIME_PERIOD,OBS_VALUE,OBS_FLAG,CONF_STATUS\n"
       f"{P},DE,2026-10,1.8,,\n{P},UK,2020-10,-0.7,,\n{P},EA20,2025-12,9.0,,\n{P},EA21,2025-12,1.1,,\n"
       f"{P},EA21,2026-10,2.2,,\n{P},EU27_2020,2026-10,2.4,,\n{P},EU28,2020-01,5.0,,\n")

RATINGS = """<html><body>
<div class="mw-heading mw-heading2"><h2 id="S&amp;P">Standard &amp; Poor's</h2></div>
<table class="wikitable sortable"><tbody>
<tr><th>Country/Territory</th><th>Rating</th><th>Outlook</th><th>Date</th><th>Ref.</th></tr>
<tr><td><span class="flagicon"></span> <a href="./New_Zealand">New Zealand</a></td><td data-sort-value="1"><span><style>.x{}</style>AA+</span></td><td>Stable</td><td>6 October 2026</td><td><sup>[3]</sup></td></tr>
<tr><td><a>Argentina</a></td><td>CCC</td><td>Positive</td><td>1 March 2025</td><td></td></tr>
<tr><td><a>Atlantis</a></td><td>AAA</td><td>Stable</td><td>1 March 2025</td><td></td></tr>
</tbody></table>
<div class="mw-heading mw-heading2"><h2>Moody's</h2></div>
<table class="wikitable"><tbody>
<tr><th>Country/Territory</th><th>Rating</th><th>Outlook</th><th>Date</th></tr>
<tr><td>New Zealand</td><td>Aaa</td><td>Negative</td><td>2 May 2026</td></tr>
</tbody></table>
<div class="mw-heading mw-heading2"><h2>Unrated</h2></div>
<table class="wikitable"><tbody><tr><th>Country</th><th>Details</th></tr><tr><td>Algeria</td><td></td></tr></tbody></table>
</body></html>"""

TI = [["CORRUPTION PERCEPTIONS INDEX 2025", None, None], [None, None, None],
      ["Country / Territory", "ISO3", "Region", "CPI score 2025", "Rank"],
      ["New Zealand", "NZL", "AP", 81, 4], ["Denmark", "DNK", "WE", 89, 1], ["Nowhere", "XXX", "", 10, 180]]

# Two surveys for one quarter: ILOSTAT marks the one it prefers with best_source = 1.
ILO = ("ref_area,source,indicator,sex,classif1,time,obs_value,best_source\n"
       "FJI,X,UNE_DEAP_SEX_AGE_RT_Q,SEX_T,AGE_YTHADULT_YGE15,2026Q2,4.1,1\n"
       "FJI,Y,UNE_DEAP_SEX_AGE_RT_Q,SEX_T,AGE_YTHADULT_YGE15,2026Q2,4.6,0\n"
       "FJI,X,UNE_DEAP_SEX_AGE_RT_Q,SEX_T,AGE_YTHADULT_Y15-24,2026Q2,12.0,1\n"
       "FJI,Y,UNE_DEAP_SEX_AGE_RT_Q,SEX_T,AGE_YTHADULT_Y15-24,2026Q2,13.0,0\n"
       "FJI,X,UNE_DEAP_SEX_AGE_RT_Q,SEX_F,AGE_YTHADULT_YGE15,2026Q2,5.0,1\n")

FUEL = ("Week,Date,Fuel,Variable,Value,Unit,Status\n"
        "45,2026-11-06,Regular Petrol,Adjusted retail price,265.4,NZc/litre,\n"
        "45,2026-11-06,Diesel,Adjusted retail price,198.0,NZc/litre,\n"
        "45,2026-11-06,Diesel,Importer cost,120.0,NZc/litre,\n")


def test_rating_scores():
    assert rating_score("AAA") == 22 and rating_score("Aaa") == 22 and rating_score("AA+") == 21 and rating_score("Aa1") == 21
    assert rating_score("BBB−") == 13 and rating_score("Baa3") == 13 and rating_score("SD") == 1 and rating_score("") is None
    assert score_letters(21) == "AA+" and score_letters(13, "moodys") == "BAA3"
    rows = ratings_rows(RATINGS)
    assert ("NZL", "sp", 21, 0) in [r[:4] for r in rows] and ("NZL", "moodys", 22, -1) in [r[:4] for r in rows]
    assert not any(r[0] == "DZA" for r in rows)


def test_ti_rows():
    assert ti_cpi_rows(TI) == [("NZL", 2025, 81, 4), ("DNK", 2025, 89, 1)]


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("econmore")
    dirs = {
        "oecd_econ": {"prices.csv": PRICES, "labour.csv": LABOUR, "national_accounts.csv": QNA, "wages.csv": WAGES,
                      "corporate_tax.csv": CIT},
        "bis_more": {"cbta.csv": CBTA, "credit.csv": CREDIT},
        "eurostat_labour": {"jvs.csv": JVS, "tenure.csv": TENURE},
        "eurostat_hicp": {"hicp.csv": HICP, "ppi.csv": PPI},
        "fred_us": {"PAYEMS.csv": "observation_date,PAYEMS\n2026-09-01,159000\n2026-10-01,159150\n",
                    "PPIFID.csv": "observation_date,PPIFID\n2025-11-01,150\n2026-11-01,153\n",
                    "CBBTCUSD.csv": "observation_date,CBBTCUSD\n2026-12-01,91000.5\n2026-12-02,.\n"},
        "wb_wgi": {"wgi_corruption.json": json.dumps([{"page": 1}, [
            {"countryiso3code": "NZL", "date": "2024", "value": 1.95}, {"countryiso3code": "", "date": "2024", "value": 1}]])},
        "tax_foundation": {"corporate_tax_rates.csv": '"iso_2","iso_3","continent","country","year","rate"\n'
                                                      '"NZ","NZL","OC","New Zealand","2023",28\n"NZ","NZL","OC","New Zealand","2022",NA\n'},
        "credit_ratings": {"ratings.html": RATINGS},
        "ilostat_quarterly": {"UNE_DEAP_SEX_AGE_RT_Q.csv": ILO},
        "mbie_fuel": {"weekly-table.csv": FUEL},
    }
    home = Paths(tmp / "var")
    store = VintageStore(home)
    for sid, files in dirs.items():
        d = tmp / sid
        d.mkdir()
        for name, text in files.items():
            (d / name).write_text(text, encoding="utf-8")
        CONNECTORS[sid]().ingest(store, d)
    from openpyxl import Workbook

    wb = Workbook()
    for r in TI:
        wb.active.append(r)
    (tmp / "ti").mkdir()
    wb.save(tmp / "ti" / "CPI2025_Results.xlsx")
    CONNECTORS["ti_cpi"]().ingest(store, tmp / "ti")
    return duckdb.connect(str(build(home).path), read_only=True)


def vals(con, ind, ent, src=None):
    q = "SELECT strftime(period_start, '%Y-%m'), freq, round(value, 3) FROM series WHERE indicator_id = ? AND entity_id = ?"
    args = [ind, ent]
    if src:
        q += " AND source_id = ?"
        args.append(src)
    return con.execute(q + " ORDER BY period_start", args).fetchall()


def test_oecd_tables(con):
    assert vals(con, "m_cpi_index", "USA") == [("2026-09", "M", 320.0), ("2026-10", "M", 321.6)]
    assert vals(con, "m_cpi_mom", "USA") == [("2026-10", "M", 0.5)]
    assert vals(con, "m_core_cpi_yoy", "USA") == [("2026-10", "M", 3.0)]
    assert vals(con, "m_core_cpi_yoy", "NZL") == [("2026-07", "Q", 2.9)]
    assert vals(con, "m_food_cpi_yoy", "USA") == [("2026-10", "M", 2.4)]
    assert vals(con, "m_hicp_yoy", "FRA", "oecd_econ") == [("2026-10", "M", 1.1)]
    assert vals(con, "m_energy_cpi_yoy", "FRA") == [("2026-10", "M", -4.2)]
    assert vals(con, "m_employed", "AUS") == [("2026-09", "M", 14800000.0), ("2026-10", "M", 14842500.0)]
    assert vals(con, "m_employment_change", "AUS") == [("2026-10", "M", 42500.0)]
    assert vals(con, "m_youth_unemployment", "AUS") == [("2026-10", "M", 9.8)]
    assert vals(con, "m_participation", "AUS") == [("2026-07", "Q", 81.2)]
    assert vals(con, "m_gdp_yoy", "NZL") == [("2026-04", "Q", -1.0)]
    assert vals(con, "m_va_manuf_yoy", "NZL") == [("2026-04", "Q", -5.0)]
    assert vals(con, "avg_annual_wage_ppp", "NZL") == [("2024-01", "A", 58000.0)]
    assert vals(con, "avg_annual_wage_lcu", "NZL") == [("2024-01", "A", 74000.0)]
    assert vals(con, "corp_tax_rate", "USA") == [("2025-01", "A", 25.6)]


def test_bis_eurostat(con):
    assert vals(con, "cb_assets_usd", "NZL") == [("2026-09", "M", 43.9e9)]
    assert vals(con, "cb_assets_lcu", "NZL") == [("2026-09", "M", 75.1e9)]
    assert vals(con, "m_private_credit_gdp", "NZL") == [("2026-04", "Q", 161.9)]
    assert vals(con, "m_job_vacancy_rate", "DEU") == [("2026-04", "Q", 2.8)]  # seasonally adjusted first
    assert vals(con, "m_job_vacancy_rate", "GRC") == [("2026-04", "Q", 1.4)]
    assert vals(con, "home_ownership_rate", "DEU") == [("2024-01", "A", 47.2)]


def test_others(con):
    assert vals(con, "us_payrolls_change", "USA") == [("2026-10", "M", 150000.0)]
    assert vals(con, "mk_bitcoin", "world") == [("2026-12", "D", 91000.5)]
    assert vals(con, "wgi_corruption", "NZL") == [("2024-01", "A", 1.95)]
    assert vals(con, "corp_tax_rate", "NZL") == [("2023-01", "A", 28.0)]
    assert vals(con, "credit_rating_sp", "NZL") == [("2026-10", "D", 21.0)]
    assert vals(con, "credit_outlook_moodys", "NZL") == [("2026-05", "D", -1.0)]
    assert vals(con, "ti_cpi_score", "NZL") == [("2025-01", "A", 81.0)]
    assert vals(con, "ti_cpi_rank", "DNK") == [("2025-01", "A", 1.0)]
    assert vals(con, "m_unemployment", "FJI", "ilostat_quarterly") == [("2026-04", "Q", 4.1)]
    assert vals(con, "m_youth_unemployment", "FJI") == [("2026-04", "Q", 12.0)]
    assert vals(con, "nz_petrol_price", "NZL") == [("2026-11", "D", 265.4)]
    assert vals(con, "nz_diesel_price", "NZL") == [("2026-11", "D", 198.0)]


def test_catalogue(con):
    srcs = [r[0] for r in con.execute("SELECT source_id FROM indicator_sources WHERE indicator_id = 'corp_tax_rate' "
                                      "ORDER BY rank").fetchall()]
    assert srcs == ["oecd_econ", "tax_foundation"]
    got = dict(con.execute("SELECT indicator_id, frequency FROM indicators WHERE indicator_id IN "
                           "('m_core_cpi_yoy', 'credit_rating_sp', 'nz_petrol_price')").fetchall())
    assert got == {"m_core_cpi_yoy": "M", "credit_rating_sp": "D", "nz_petrol_price": "W"}


def test_eurostat_hicp(con):
    src = "eurostat_hicp"
    assert vals(con, "m_hicp_yoy", "euro-area", src) == [("2026-10", "M", 3.5), ("2026-11", "M", 3.7)]
    assert vals(con, "m_cpi_yoy", "euro-area", src) == [("2026-10", "M", 3.5), ("2026-11", "M", 3.7)]
    assert vals(con, "m_cpi_yoy", "eu", src) == [("2026-11", "M", 3.9)]
    assert vals(con, "m_cpi_yoy", "FRA", src) == [("2026-11", "M", 3.1)]
    assert vals(con, "m_cpi_yoy", "GRC", src) == [("2026-11", "M", 2.9)]
    assert vals(con, "m_cpi_mom", "FRA", src) == [("2026-11", "M", 0.2)]
    assert vals(con, "m_cpi_yoy", "USA", src) == []  # Eurostat's experimental US index is left out
    assert vals(con, "m_core_cpi_yoy", "euro-area", src) == [("2026-11", "M", 2.4)]
    assert vals(con, "m_energy_cpi_yoy", "euro-area", src) == [("2026-11", "M", 7.6)]
    assert vals(con, "m_food_cpi_yoy", "FRA", src) == [("2026-11", "M", 1.4)]
    assert vals(con, "m_housing_cpi_yoy", "FRA", src) == [("2026-11", "M", 5.2)]
    listed = {r[0] for r in con.execute("SELECT indicator_id FROM indicator_sources WHERE source_id = ?", [src]).fetchall()}
    assert {"m_cpi_yoy", "m_hicp_yoy", "m_core_cpi_yoy"} <= listed


def test_producer_prices(con):
    assert vals(con, "m_ppi_yoy", "DEU") == [("2026-10", "M", 1.8)]
    assert vals(con, "m_ppi_yoy", "euro-area") == [("2025-12", "M", 1.1), ("2026-10", "M", 2.2)]  # the newest euro area only
    assert vals(con, "m_ppi_yoy", "eu") == [("2026-10", "M", 2.4)]
    assert vals(con, "m_ppi_yoy", "GBR") == []  # Eurostat's stop in 2020
    assert vals(con, "m_ppi_yoy", "USA") == [("2026-11", "M", 2.0)]
    assert vals(con, "us_ppi", "USA")[-1] == ("2026-11", "M", 153)


def test_vacancies_of_the_euro_area(con):
    assert vals(con, "m_job_vacancy_rate", "euro-area") == [("2026-01", "Q", 2.1), ("2026-04", "Q", 2.0)]




def test_the_vacancy_table_before_it_still_reads(tmp_path):
    import csv
    import io

    from worldmodel_data.connectors.econ_more import ESTAT_TABLES, _estat_area, sdmx_rows
    from worldmodel_data.connectors.markets import DatedRows

    out = DatedRows()
    rows = list(csv.DictReader(io.StringIO(JVS_OLD)))
    assert sdmx_rows(rows, ESTAT_TABLES["jvs.csv"][1], out, area=_estat_area, scheme="iso2") == {"m_job_vacancy_rate"}


CONSENTS = [["Table 2", None, None, None], [None], ["Number of new dwellings consented"], [None, None, None, "All dwellings"],
            ["Series ref:\nBLDM.SFTZ", None, None, "1100A1A", None, "1100A1S"], [None], ["Month"],
            [2025, None, "Sept", 3747, None, 3500], [None, None, "Oct", 3520, None, 3400], [None, None, "Dec", 3128],
            [2026, None, "Jan", 2528], [None, None, "Oct", 3159, None, 3100], [None],
            ["1.", "Seasonally adjusted numbers exclude estimated seasonal fluctuations"], ["Source: Stats NZ"]]


def test_stats_nz_consents(tmp_path):
    from datetime import date

    from openpyxl import Workbook

    from worldmodel_data.connectors.econ_more import CONSENTS_LINK, read_consents

    assert read_consents(CONSENTS)[date(2026, 10, 1)] == 3159 and len(read_consents(CONSENTS)) == 5
    page = r'"DocumentLink":"\/assets\/Uploads\/Building-consents-issued\/X\/Download-data\/building-consents-issued-october-2026.xlsx"'
    assert CONSENTS_LINK.search(page.replace("\\/", "/")).group(0).endswith("/Download-data/building-consents-issued-october-2026.xlsx")
    wb = Workbook()
    wb.active.append(["Contents"])
    sheet = wb.create_sheet("Table 2")
    for r in CONSENTS:
        sheet.append(r)
    (tmp_path / "raw").mkdir()
    wb.save(tmp_path / "raw" / "building_consents.xlsx")
    home = Paths(tmp_path / "var")
    CONNECTORS["statsnz_consents"]().ingest(VintageStore(home), tmp_path / "raw")
    c = duckdb.connect(str(build(home).path), read_only=True)
    assert vals(c, "nz_homes_consented", "NZL")[-1] == ("2026-10", "M", 3159)
    assert vals(c, "m_permits_yoy", "NZL") == [("2026-10", "M", round(100 * (3159 / 3520 - 1), 3))]
