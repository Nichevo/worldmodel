from pathlib import Path

import duckdb

from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"


def test_chart_ids_and_domains(tmp_path):
    store = VintageStore(Paths(tmp_path / "var"))
    conn = CONNECTORS["owid_grapher"]()
    m, _ = conn.ingest(store, FIXTURES / "owid_grapher")
    d = store.vintage_dir("owid_grapher", m.vintage)
    ids = {r[0] for r in duckdb.sql(f"SELECT DISTINCT indicator_id FROM '{d / 'observations.parquet'}'").fetchall()}
    assert "wid_income_top1" in ids  # one column: the chart's own id
    assert "wvs_religion_important_very_important" in ids  # several: id and column
    assert "owid_death_rate_in_armed_conflicts" in ids  # no id given: as before
    listed = {i["id"]: i for i in conn.listed_indicators}
    assert listed["wid_income_top1"]["domain"] == "inequality"
    assert listed["owid_death_rate_in_armed_conflicts"]["domain"] == "conflict"


def test_democracy_charts(tmp_path):
    store = VintageStore(Paths(tmp_path / "var"))
    conn = CONNECTORS["owid_grapher"]()
    m, _ = conn.ingest(store, FIXTURES / "owid_grapher")
    d = store.vintage_dir("owid_grapher", m.vintage)
    got = dict(duckdb.sql(f"""SELECT indicator_id || ':' || source_code || ':' || year(period_start), value
        FROM '{d / 'observations.parquet'}' WHERE indicator_id IN ('democracy_eiu', 'regime_row')""").fetchall())
    assert got["democracy_eiu:NZL:2024"] == 9.61 and got["regime_row:CHN:2024"] == 0
    listed = {i["id"]: i for i in conn.listed_indicators}
    assert listed["democracy_eiu"]["domain"] == "democracy"


def test_causes_of_death(tmp_path):
    store = VintageStore(Paths(tmp_path / "var"))
    conn = CONNECTORS["owid_grapher"]()
    m, _ = conn.ingest(store, FIXTURES / "owid_grapher")
    d = store.vintage_dir("owid_grapher", m.vintage)
    got = dict(duckdb.sql(f"""SELECT indicator_id || ':' || year(period_start), value FROM '{d / 'observations.parquet'}'
        WHERE source_code = 'NZL' AND indicator_id LIKE 'cause_death_rate_%'""").fetchall())
    assert round(got["cause_death_rate_cancers:2018"], 1) == 112.4 and len(got) == 18
    assert {i["domain"] for i in conn.listed_indicators if i["id"].startswith("cause_death_rate_")} == {"health"}


def test_picked_columns(tmp_path):
    store = VintageStore(Paths(tmp_path / "var"))
    conn = CONNECTORS["owid_grapher"]()
    m, _ = conn.ingest(store, FIXTURES / "owid_grapher")
    d = store.vintage_dir("owid_grapher", m.vintage)
    got = dict(duckdb.sql(f"""SELECT indicator_id || ':' || year(period_start), value FROM '{d / 'observations.parquet'}'
        WHERE source_code = 'USA' AND indicator_id LIKE 'us_%'""").fetchall())
    assert got["us_synthetic_opioid_rate:2022"] == 22.7 and got["us_opioid_overdose_rate:1999"] == 2.9
    assert not any("cocaine" in k for k in got) and len(got) == 8  # columns not picked are left out
    listed = {i["id"]: i for i in conn.listed_indicators}
    assert listed["us_heroin_overdose_rate"]["name"].startswith("US overdose deaths from heroin")


def test_visitors_from_abroad(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "international-tourist-arrivals.csv").write_text(
        "Entity,Code,Year,in_tour_arrivals\nNew Zealand,NZL,2019,3702000\nNew Zealand,NZL,2024,3100000\n", encoding="utf-8")
    store = VintageStore(Paths(tmp_path / "var"))
    conn = CONNECTORS["owid_grapher"]()
    m, _ = conn.ingest(store, raw)
    d = store.vintage_dir("owid_grapher", m.vintage)
    got = duckdb.sql(f"SELECT DISTINCT indicator_id, year(period_start), value FROM '{d / 'observations.parquet'}' ORDER BY 2").fetchall()
    assert got == [("tourist_arrivals_un", 2019, 3702000.0), ("tourist_arrivals_un", 2024, 3100000.0)]
    assert conn.listed_indicators[0]["domain"] == "tourism"
