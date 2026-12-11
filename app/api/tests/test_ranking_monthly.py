"""The indicator page's ranking (map, value bands, every-country table) with monthly figures:
one row per country, its latest month in the year (more than one row each broke the map)."""

import shutil

import duckdb
from fastapi.testclient import TestClient

from worldmodel_api import core, main
from worldmodel_api.warehouse import SAMPLE, Warehouse


def test_monthly_ranking_one_row_each(tmp_path):
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    for m in (4, 7, 10):  # three more months in every year, the last one highest
        con.execute(f"""INSERT INTO observations SELECT * REPLACE (period_start + INTERVAL {m - 1} MONTH AS period_start,
            value * {1 + m / 100} AS value) FROM observations WHERE indicator_id = 'inflation' AND month(period_start) = 1""")
    con.close()
    before = core.warehouse
    core.warehouse = Warehouse(str(db))
    try:
        r = TestClient(main.app).get("/api/v1/indicators/inflation/ranking", params={"year": 2014})
        assert r.status_code == 200
        rows = r.json()["rows"]
        ids = [x["entity_id"] for x in rows]
        assert rows and len(ids) == len(set(ids))
        ven = next(x for x in rows if x["entity_id"] == "VEN")
        assert abs(ven["value"] - 62.2 * 1.10) < 0.1  # October's value
        assert ven["ten_years_before"] is not None
    finally:
        core.warehouse = before
