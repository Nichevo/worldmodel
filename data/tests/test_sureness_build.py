"""The build step that fills source_agreement from the latest figures of every source."""

import json

import duckdb

from worldmodel_contract import sureness


def _warehouse():
    con = duckdb.connect()
    con.execute("CREATE TABLE indicators (indicator_id VARCHAR, unit VARCHAR)")
    con.execute("INSERT INTO indicators VALUES ('pop_total', 'persons'), ('gdp_usd', 'US$'), ('inflation', 'percent')")
    con.execute("CREATE TABLE indicator_sources (indicator_id VARCHAR, source_id VARCHAR, rank INTEGER)")
    con.execute("""INSERT INTO indicator_sources VALUES ('pop_total', 'un_wpp', 1), ('pop_total', 'world_bank_wdi', 2),
        ('pop_total', 'cia_factbook', 3), ('gdp_usd', 'imf_weo', 1), ('gdp_usd', 'world_bank_wdi', 2),
        ('inflation', 'imf_weo', 1)""")
    con.execute("CREATE TABLE entities (entity_id VARCHAR, type VARCHAR)")
    con.execute("INSERT INTO entities VALUES ('ETH', 'country'), ('VEN', 'country'), ('world', 'world')")
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, period_start DATE, freq VARCHAR,
        breakdown VARCHAR, variant VARCHAR, source_id VARCHAR, value DOUBLE, status VARCHAR, is_aggregate BOOLEAN)""")
    rows = [
        ("ETH", "pop_total", "2023-01-01", "un_wpp", 128.7e6), ("ETH", "pop_total", "2023-01-01", "world_bank_wdi", 128.7e6),
        ("ETH", "pop_total", "2023-01-01", "cia_factbook", 116.5e6),
        ("VEN", "gdp_usd", "2019-01-01", "imf_weo", 22.4e9), ("VEN", "gdp_usd", "2019-01-01", "world_bank_wdi", 73.0e9),
        ("VEN", "gdp_usd", "2020-01-01", "imf_weo", 20.0e9),  # one source only: no row
        ("world", "gdp_usd", "2019-01-01", "imf_weo", 1e14), ("world", "gdp_usd", "2019-01-01", "world_bank_wdi", 2e14),
        ("VEN", "inflation", "2019-01-01", "imf_weo", 19906.0),  # indicator with one source: left out
    ]
    con.executemany("INSERT INTO series VALUES (?, ?, ?, 'A', '', 'central', ?, ?, 'E', false)",
                    [(e, i, d, s, v) for e, i, d, s, v in rows])
    return con


def test_agreement_rows_for_countries_with_two_sources():
    con = _warehouse()
    counts = sureness.compute(con)
    got = {(r[0], r[1], r[2]): r for r in con.execute("SELECT * FROM source_agreement").fetchall()}
    assert set(got) == {("pop_total", "ETH", 2023), ("gdp_usd", "VEN", 2019)}  # no world, no single-source years
    eth = got[("pop_total", "ETH", 2023)]
    assert eth[3] == "some" and eth[8] == 2  # CIA alone can only make it "some"; the World Bank copies the UN
    assert json.loads(eth[9])[1] == ["world_bank_wdi", 128.7e6, "un_wpp"]
    ven = got[("gdp_usd", "VEN", 2019)]
    assert ven[3] == "disputed" and ven[6] == 22.4e9 and ven[7] == 73.0e9
    assert counts["some"] == 1 and counts["disputed"] == 1
