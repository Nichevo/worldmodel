"""Add the airport_traffic columns of schema 1.20.0 (intl_passengers, flights) to the app's
sample warehouse and stamp it 1.20.0.

    python scripts/sample/add_airport_columns.py [sample.duckdb]

The sample has no airport figures, so the table stays empty and the Busiest airports card says
a refresh fills it."""

import sys
from pathlib import Path

import duckdb

from worldmodel_contract.schema import SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "app" / "sample" / "worldmodel-sample.duckdb"


def main(db: str = str(SAMPLE)) -> None:
    con = duckdb.connect(db)
    try:
        have = {r[0] for r in con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'airport_traffic'").fetchall()}
        for col in ("intl_passengers", "flights"):
            if col not in have:
                con.execute(f"ALTER TABLE airport_traffic ADD COLUMN {col} DOUBLE")
        # Same column order as the contract (source_id and vintage last).
        con.execute("""CREATE OR REPLACE TABLE airport_traffic AS SELECT airport, name, entity_id, year, passengers, freight_t,
                       intl_passengers, flights, source_id, vintage FROM airport_traffic""")
        con.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", [SCHEMA_VERSION])
        con.execute("CHECKPOINT")
    finally:
        con.close()


if __name__ == "__main__":
    main(*sys.argv[1:])
