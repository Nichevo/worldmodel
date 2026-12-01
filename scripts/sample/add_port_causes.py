"""Add the port weather, port strikes and port cause weeks tables (schema 1.19.0) to the app's
sample warehouse, empty.

    python scripts/sample/add_port_causes.py [sample.duckdb]

port_weather comes from Open-Meteo, port_strikes and port_cause_weeks from the build; the sample
has none of them, so they stay empty and the Port pressure causes and Strike watch say a
refresh fills them (Strike watch still lists the typed-in agreements)."""

import sys
from pathlib import Path

import duckdb

from worldmodel_contract.schema import SCHEMA_VERSION, TABLES

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "app" / "sample" / "worldmodel-sample.duckdb"
NEW = ("port_weather", "port_strikes", "port_cause_weeks")


def main(db: str = str(SAMPLE)) -> None:
    con = duckdb.connect(db)
    try:
        for t in NEW:
            con.execute(f"DROP TABLE IF EXISTS {t}")
            con.execute(f"CREATE TABLE {t} ({', '.join(f'{c} {ty}' for c, ty in TABLES[t].columns.items())})")
        con.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", [SCHEMA_VERSION])
        con.execute("CHECKPOINT")
    finally:
        con.close()


if __name__ == "__main__":
    main(*sys.argv[1:])
