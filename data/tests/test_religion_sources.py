"""RELAC (religious claims in armed conflicts) and Pew's restrictions on religion, staged from
small hand-made fixtures."""

from pathlib import Path

import duckdb

from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.religion_conflict import pew_restrictions_read, relac_read, sav_rows
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"


def _obs(tmp_path, source):
    store = VintageStore(Paths(tmp_path / "var"))
    manifest, _ = CONNECTORS[source]().ingest(store, FIXTURES / source)
    d = store.vintage_dir(source, manifest.vintage)
    rows = duckdb.connect().execute(f"SELECT source_code, indicator_id, breakdown, year(period_start), value "
                                    f"FROM '{d / 'observations.parquet'}'").fetchall()
    return {(c, i, b, y): v for c, i, b, y, v in rows}


def test_relac_flags_each_conflict_and_counts_by_country(tmp_path):
    obs = _obs(tmp_path, "relac")
    # two dyads of conflict 333 in 2001: one with a religious claim marks the conflict
    assert obs[("world", "relac_claim", "conflict=333", 2001)] == 1
    assert obs[("world", "relac_identity", "conflict=333", 2001)] == 0
    assert obs[("world", "relac_claim", "conflict=230", 2001)] == 0
    assert obs[("PHL", "relac_conflicts", "", 2001)] == 2 and obs[("PHL", "relac_claim_conflicts", "", 2001)] == 1
    assert obs[("PHL", "relac_identity_conflicts", "", 2001)] == 1
    assert obs[("AFG", "relac_conflicts", "", 2001)] == 1  # the conflict counted once, not per dyad
    assert not any(k[0] not in ("world", "AFG", "PHL", "COL") for k in obs)


def test_relac_reader_needs_its_columns():
    assert relac_read([["name", "year", "value"], ["x", 2001, 1]]) == ({}, {})


def test_pew_restrictions_from_a_compressed_sav(tmp_path):
    obs = _obs(tmp_path, "pew_restrictions")
    assert obs[("NZL", "pew_gov_restrictions", "", 2021)] == 0.9
    assert obs[("NGA", "pew_social_hostilities", "", 2021)] == 8.1
    assert obs[("NZL", "pew_gov_restrictions", "", 2022)] == 1.0
    assert not any(k[1].startswith("gri") for k in obs)  # item columns (GRI_Q_1) are passed over


def test_sav_reader_plain_file_and_table_reader():
    rows = sav_rows((FIXTURES / "restrictions_plain.sav").read_bytes())
    assert rows[0] == ["country", "year", "GRI", "SHI"] and rows[2][0] == "Iran"
    got = pew_restrictions_read(rows)
    assert got[("IRN", 2020)] == {"gri": 8.5, "shi": 4.0}
    assert sav_rows(b"not a sav file") == []
