"""Add the source agreement table (schema 1.23.0) to the app's sample warehouse, worked out from
the sample's own figures the way the build does.

    python scripts/sample/add_source_agreement.py [sample.duckdb]
"""

import sys
from pathlib import Path

import duckdb

from worldmodel_contract import sureness
from worldmodel_contract.schema import SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "app" / "sample" / "worldmodel-sample.duckdb"


def main(db: str = str(SAMPLE)) -> None:
    con = duckdb.connect(db)
    try:
        counts = sureness.compute(con)
        con.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", [SCHEMA_VERSION])
        con.execute("CHECKPOINT")
        print(counts)
    finally:
        con.close()


if __name__ == "__main__":
    main(*sys.argv[1:])
