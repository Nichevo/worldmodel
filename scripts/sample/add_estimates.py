"""Add our estimates (schema 1.24.0) to the app's sample warehouse and stamp it 1.24.0:
the estimates table (worked out by the build's own int_estimates model), the new aggregates
columns (no group figure in the sample has members filled), and the views series (sourced only)
and series_filled.

    python scripts/sample/add_estimates.py [sample.duckdb]
"""

import sys
from pathlib import Path

import duckdb
import jinja2

from worldmodel_contract import estimates
from worldmodel_contract.schema import SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "app" / "sample" / "worldmodel-sample.duckdb"
DBT = ROOT / "data" / "worldmodel_data" / "dbt"


def render(model: str) -> str:
    text = (DBT / "macros" / "estimates.sql").read_text() + (DBT / "models" / model).read_text()
    text = text.replace("{{ config(materialized='view') }}", "")
    env = jinja2.Environment()
    return env.from_string(text).render(ref=lambda n: n, source=lambda a, b: f"tmp_{b}", var=lambda n, d: d)


def main(db: str = str(SAMPLE)) -> None:
    con = duckdb.connect(db)
    try:
        con.execute("CREATE OR REPLACE TEMP TABLE tmp_fillable AS SELECT indicator_id FROM indicators WHERE false")
        con.executemany("INSERT INTO tmp_fillable VALUES (?)", [
            (i,) for i, d, f in con.execute("SELECT indicator_id, domain, frequency FROM indicators").fetchall()
            if estimates.fillable(i, d or "", f or "A")])
        con.execute("CREATE OR REPLACE TEMP VIEW int_latest AS SELECT o.* FROM observations o "
                    "JOIN vintages v ON v.source_id = o.source_id AND v.vintage = o.vintage AND v.is_latest")
        con.execute("DROP TABLE IF EXISTS estimates")
        con.execute("CREATE TABLE estimates AS " + render("intermediate/int_estimates.sql")
                    + " ORDER BY indicator_id, entity_id, period_start")
        cols = {r[0] for r in con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'aggregates'").fetchall()}
        for col, typ, val in (("members_estimated", "INTEGER", "0"), ("value_sourced", "DOUBLE", "value"),
                              ("status_sourced", "VARCHAR", "status"), ("coverage_sourced", "DOUBLE", "coverage"),
                              ("members_sourced", "INTEGER", "members_reporting")):
            if col not in cols:
                con.execute(f"ALTER TABLE aggregates ADD COLUMN {col} {typ}")
                con.execute(f"UPDATE aggregates SET {col} = {val}")
        con.execute("DROP VIEW IF EXISTS series")
        con.execute("CREATE VIEW series AS " + render("core/series.sql"))
        con.execute("DROP VIEW IF EXISTS series_filled")
        con.execute("CREATE VIEW series_filled AS " + render("core/series_filled.sql"))
        con.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", [SCHEMA_VERSION])
        print(con.execute("SELECT method, count(*) FROM estimates GROUP BY 1").fetchall())
        con.execute("CHECKPOINT")
    finally:
        con.close()


if __name__ == "__main__":
    main(*sys.argv[1:])
