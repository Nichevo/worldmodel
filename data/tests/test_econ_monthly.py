"""Monthly economic figures (OECD short-term indicators and confidence, World Bank GEM) on small fixtures."""

import json

import duckdb
import pytest
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.econ_monthly import chain_index, gem_scale, period_start, yoy
from worldmodel_data.vintage_store import VintageStore

H = ("STRUCTURE,STRUCTURE_ID,STRUCTURE_NAME,ACTION,REF_AREA,Reference area,FREQ,Frequency of observation,MEASURE,Measure,"
     "UNIT_MEASURE,Unit of measure,ACTIVITY,Economic activity,ADJUSTMENT,Adjustment,TRANSFORMATION,Transformation,"
     "TIME_PERIOD,Time period,OBS_VALUE,Observation value\n")


def kei(area, freq, measure, label, unit, act, adj, trans, period, v):
    return (f"DATAFLOW,OECD.SDD.STES:DSD_KEI@DF_KEI(4.0),Key short-term economic indicators,I,{area},X,{freq},X,{measure},"
            f"{label},{unit},X,{act},X,{adj},X,{trans},X,{period},,{v}\n")


KEI = H + "".join([
    # US: published year-on-year CPI, monthly
    kei("USA", "M", "CP", "Consumer prices", "PA", "_Z", "N", "GY", "2026-09", 2.9),
    kei("USA", "M", "CP", "Consumer prices", "PA", "_Z", "N", "GY", "2026-10", 2.8),
    kei("USA", "M", "CP", "Consumer prices", "PA", "_Z", "N", "G1", "2026-10", 0.2),  # growth on the month: left out
    # NZ: quarterly CPI index only, growth worked out
    kei("NZL", "Q", "CP", "Consumer prices", "IX", "_Z", "N", "_Z", "2025-Q3", 100.0),
    kei("NZL", "Q", "CP", "Consumer prices", "IX", "_Z", "N", "_Z", "2026-Q3", 102.6),
    # unemployment: seasonally adjusted wins over not adjusted; a renamed code found by its label
    kei("USA", "M", "UNRATE_X", "Unemployment rate", "PT_LF", "_Z", "N", "_Z", "2026-10", 4.6),
    kei("USA", "M", "UNRATE_X", "Unemployment rate", "PT_LF", "_Z", "Y", "_Z", "2026-10", 4.4),
    # unemployment: NZ quarterly and monthly -> monthly from its first month, quarters before it
    kei("NZL", "Q", "UNEMP", "Unemployment rate", "PT_LF", "_Z", "Y", "_Z", "2026-Q2", 5.4),
    kei("NZL", "Q", "UNEMP", "Unemployment rate", "PT_LF", "_Z", "Y", "_Z", "2026-Q3", 5.3),
    kei("NZL", "M", "UNEMP", "Unemployment rate", "PT_LF", "_Z", "Y", "_Z", "2026-09", 5.2),
    # industrial production: total industry wins over manufacturing
    kei("DEU", "M", "PRVM", "Production volume", "IX", "C", "Y", "GY", "2026-09", -3.0),
    kei("DEU", "M", "PRVM", "Production volume", "IX", "BTE", "Y", "GY", "2026-09", -1.5),
    kei("EA20", "M", "IRLT", "Long-term interest rates", "PA", "_Z", "_Z", "_Z", "2026-10", 3.1),
    kei("XYZ", "M", "IRLT", "Long-term interest rates", "PA", "_Z", "_Z", "_Z", "2026-10", 3.1),  # not a place
    kei("USA", "M", "HOURS", "Hours worked", "H", "_Z", "Y", "_Z", "2026-10", 34.0),  # not a figure we keep
    # share prices: only changes are published; the index is chained from the change on the month
    kei("AUS", "M", "SHARE", "Share prices", "GR", "_Z", "_Z", "G1", "2026-08", 0.0),
    kei("AUS", "M", "SHARE", "Share prices", "GR", "_Z", "_Z", "G1", "2026-09", 10.0),
    kei("AUS", "M", "SHARE", "Share prices", "GR", "_Z", "_Z", "G1", "2026-10", -5.0),
    kei("AUS", "M", "SHARE", "Share prices", "GR", "_Z", "_Z", "GY", "2026-10", 12.5),
    kei("AUS", "Q", "SHARE", "Share prices", "GR", "_Z", "_Z", "G1", "2026-Q3", 4.0),  # monthly wins
])

CONF = ("STRUCTURE,STRUCTURE_ID,STRUCTURE_NAME,ACTION,REF_AREA,Reference area,FREQ,Frequency,MEASURE,Measure,UNIT_MEASURE,Unit,"
        "ACTIVITY,Activity,ADJUSTMENT,Adjustment,TRANSFORMATION,Transformation,TIME_HORIZ,Horizon,METHODOLOGY,Method,"
        "TIME_PERIOD,Time,OBS_VALUE,Value\n"
        "DATAFLOW,X,X,I,NZL,X,M,X,BCICP,Business confidence,IX,X,_Z,X,AA,X,IX,X,_Z,X,H,X,2026-10,,101.2\n"
        "DATAFLOW,X,X,I,NZL,X,M,X,CCICP,Consumer confidence,IX,X,_Z,X,AA,X,IX,X,_Z,X,H,X,2026-10,,98.4\n"
        "DATAFLOW,X,X,I,NZL,X,M,X,CCICP,Consumer confidence,IX,X,_Z,X,NOR,X,IX,X,_Z,X,H,X,2026-10,,97.0\n")


def gem(series, name, rows):
    return [{"page": 1, "pages": 1, "per_page": 20000, "total": len(rows)},
            [{"indicator": {"id": series, "value": name},
              # "id:WSM" stands for a row whose code is only in country.id (countryiso3code left empty)
              "country": {"id": iso[3:] if iso.startswith("id:") else "X", "value": "X"},
              "countryiso3code": "" if iso.startswith("id:") else iso,
              "date": d, "value": v} for iso, d, v in rows]]


def test_periods_and_growth():
    assert period_start("2026M05")[0].isoformat() == "2026-05-01" and period_start("2026-Q3") [1] == "Q"
    assert period_start("2026") is None and period_start("2026M13") is None
    from datetime import date
    assert yoy({date(2025, 3, 1): 100, date(2026, 3, 1): 103}, "M") == {date(2026, 3, 1): 3.0}
    # chained from the latest unbroken run; the base year averages 100
    got = chain_index({date(2014, 12, 1): 50.0, date(2015, 6, 1): 0.0, date(2015, 7, 1): 10.0}, "M")
    assert got == {date(2015, 6, 1): 95.238, date(2015, 7, 1): 104.762}
    assert chain_index({}, "M") == {}
    assert gem_scale("Exports Merchandise, Customs, current US$, millions, seas. adj.") == 1e6


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("econm")
    (tmp / "kei").mkdir()
    (tmp / "kei" / "kei.csv").write_text(KEI, encoding="utf-8")
    (tmp / "kei" / "confidence.csv").write_text(CONF, encoding="utf-8")
    (tmp / "gem").mkdir()
    files = {
        "CPTOTSAXNZGY": gem("CPTOTSAXNZGY", "CPI Price, % y-o-y", [("FJI", "2026M09", 3.1), ("USA", "2026M09", 2.95), ("", "2026M09", 5),
                                                                ("id:WSM", "2026M09", 4.4)]),
        "DXGSRMRCHSACD": gem("DXGSRMRCHSACD", "Exports Merchandise, current US$, millions", [("FJI", "2026M09", 100.0)]),
        "DMGSRMRCHSACD": gem("DMGSRMRCHSACD", "Imports Merchandise, current US$, millions", [("FJI", "2026M09", 250.0)]),
        "TOTRESV": gem("TOTRESV", "Total Reserves", [("FJI", "2026M09", 1500.0)]),
        "IPTOTSAKD": gem("IPTOTSAKD", "Industrial production", [("FJI", "2025M09", 50.0), ("FJI", "2026M09", 51.0)]),
    }
    for s, data in files.items():
        (tmp / "gem" / f"{s}.json").write_text(json.dumps(data), encoding="utf-8")
    home = Paths(tmp / "var")
    store = VintageStore(home)
    CONNECTORS["oecd_kei"]().ingest(store, tmp / "kei")
    CONNECTORS["wb_gem"]().ingest(store, tmp / "gem")
    return duckdb.connect(str(build(home).path), read_only=True)


def vals(con, ind, ent, src=None):
    q = "SELECT strftime(period_start, '%Y-%m'), freq, round(value, 3) FROM series WHERE indicator_id = ? AND entity_id = ?"
    args = [ind, ent]
    if src:
        q += " AND source_id = ?"
        args.append(src)
    return con.execute(q + " ORDER BY period_start", args).fetchall()


def test_kei(con):
    assert vals(con, "m_cpi_yoy", "USA", "oecd_kei") == [("2026-09", "M", 2.9), ("2026-10", "M", 2.8)]
    assert vals(con, "m_cpi_yoy", "NZL") == [("2026-07", "Q", 2.6)]
    assert vals(con, "m_unemployment", "USA") == [("2026-10", "M", 4.4)]
    assert vals(con, "m_unemployment", "NZL") == [("2026-04", "Q", 5.4), ("2026-09", "M", 5.2)]
    assert vals(con, "m_ip_yoy", "DEU") == [("2026-09", "M", -1.5)]
    assert vals(con, "m_bond_10y", "euro-area") == [("2026-10", "M", 3.1)]  # EA20 is the euro area, not the EU
    assert vals(con, "m_bond_10y", "eu") == []
    assert vals(con, "m_bci", "NZL") == [("2026-10", "M", 101.2)]
    assert vals(con, "m_cci", "NZL") == [("2026-10", "M", 98.4)]
    # share price index from the monthly changes, the first year of the run = 100 on average
    assert vals(con, "m_share_prices", "AUS") == [("2026-08", "M", 95.39), ("2026-09", "M", 104.928),
                                                    ("2026-10", "M", 99.682)]
    assert vals(con, "m_share_prices_yoy", "AUS") == [("2026-10", "M", 12.5)]


def test_gem(con):
    assert vals(con, "m_cpi_yoy", "FJI") == [("2026-09", "M", 3.1)]
    assert vals(con, "m_cpi_yoy", "USA", "wb_gem") == [("2026-09", "M", 2.95)]  # kept as the second source
    assert vals(con, "m_cpi_yoy", "WSM", "wb_gem") == [("2026-09", "M", 4.4)]  # code only in country.id
    assert vals(con, "m_trade_balance_usd", "FJI") == [("2026-09", "M", -150e6)]
    assert vals(con, "m_reserves_usd", "FJI") == [("2026-09", "M", 1.5e9)]  # in millions, though the name does not say so
    assert vals(con, "m_ip_yoy", "FJI") == [("2026-09", "M", 2.0)]


def test_catalogue(con):
    got = dict(con.execute("SELECT indicator_id, frequency FROM indicators WHERE indicator_id LIKE 'm\\_%' ESCAPE '\\'").fetchall())
    assert got["m_cpi_yoy"] == "M" and "m_trade_balance_usd" in got
    srcs = [r[0] for r in con.execute("SELECT source_id FROM indicator_sources WHERE indicator_id = 'm_cpi_yoy' ORDER BY rank").fetchall()]
    assert srcs == ["oecd_kei", "wb_gem"]
