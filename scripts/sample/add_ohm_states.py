"""Add the ohm_states table of schema 1.26.0 (OpenHistoricalMap's countries and empires with exact dates) to the
app's sample warehouse and stamp it 1.26.0.

    python scripts/sample/add_ohm_states.py [overpass.json] [sample.duckdb]

With an Overpass answer saved from the ohm_states query (connectors/ohm.py) the sample gets every state in it
(data CC0); without one, the few in the data tests' fixture."""

import json
import sys
from pathlib import Path

import duckdb

from worldmodel_contract.schema import SCHEMA_VERSION
from worldmodel_data.connectors.ohm import state_rows
from worldmodel_data.history import OHM_DDL

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "app" / "sample" / "worldmodel-sample.duckdb"
FIXTURE = ROOT / "data" / "tests" / "fixtures" / "ohm_states" / "ohm_states.json"


def main(src: str = str(FIXTURE), db: str = str(SAMPLE)) -> None:
    rows = state_rows(json.loads(Path(src).read_text(encoding="utf-8"))["elements"])
    con = duckdb.connect(db)
    try:
        con.execute("DROP TABLE IF EXISTS ohm_states")
        con.execute(OHM_DDL)
        con.executemany(f"INSERT INTO ohm_states VALUES ({', '.join('?' * 14)}, 'ohm_states', '2026-12')", rows)
        con.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", [SCHEMA_VERSION])
        con.execute("CHECKPOINT")
    finally:
        con.close()
    print(f"ohm_states: {len(rows)} rows")


if __name__ == "__main__":
    main(*sys.argv[1:])
