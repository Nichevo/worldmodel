"""Add the weather_grids table of schema 1.25.0 (weather by month on squares) to the app's sample warehouse and
stamp it 1.25.0.

    python scripts/sample/add_weather_grids.py [sample.duckdb]

The sample holds no grids, so the Weather by month layer says a refresh with the Copernicus key fills
it (and the square card reads Open-Meteo)."""

import sys
from pathlib import Path

import duckdb

from worldmodel_contract.schema import SCHEMA_VERSION
from worldmodel_data.nature_tables import DDL

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "app" / "sample" / "worldmodel-sample.duckdb"


def main(db: str = str(SAMPLE)) -> None:
    con = duckdb.connect(db)
    try:
        con.execute(f"CREATE TABLE IF NOT EXISTS weather_grids ({DDL['weather_grids']})")
        con.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", [SCHEMA_VERSION])
        con.execute("CHECKPOINT")
    finally:
        con.close()


if __name__ == "__main__":
    main(*sys.argv[1:])
