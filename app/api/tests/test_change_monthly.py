"""Change between two years for a monthly indicator (the sample has only yearly figures, so a copy gets some)."""

import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main
from worldmodel_api.routes import indicators
from worldmodel_api.warehouse import SAMPLE, Warehouse


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db = tmp_path_factory.mktemp("wh") / "worldmodel-sample.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    con.execute("CREATE TEMP TABLE i AS SELECT * FROM indicators WHERE indicator_id = 'tfr'")
    con.execute("UPDATE i SET indicator_id = 'unemp_m'")
    con.execute("INSERT INTO indicators SELECT * FROM i")
    src, vint = con.execute("SELECT source_id, vintage FROM vintages WHERE is_latest AND source_id = 'un_wpp'").fetchall()[0]
    con.execute("CREATE TEMP TABLE r AS SELECT * FROM indicator_sources WHERE indicator_id = 'tfr' AND rank = 1")
    con.execute("UPDATE r SET indicator_id = 'unemp_m', source_id = ?", [src])
    con.execute("INSERT INTO indicator_sources SELECT * FROM r")
    con.execute("CREATE TEMP TABLE m AS SELECT * FROM observations LIMIT 0")
    # NZL monthly 2016-01 .. 2026-07, AUS from 2020 only; value = month number so changes are known
    for e, y0 in (("NZL", 2016), ("AUS", 2020)):
        con.execute(f"""INSERT INTO m BY NAME SELECT '{e}' AS entity_id, 'unemp_m' AS indicator_id, d::DATE AS period_start,
            'M' AS freq, '' AS breakdown, 'central' AS variant, '{src}' AS source_id, '{vint}' AS vintage,
            year(d) + month(d) / 100.0 AS value, 'E' AS status
            FROM range(DATE '{y0}-01-01', DATE '2026-08-01', INTERVAL 1 MONTH) t(d)""")
    con.execute("INSERT INTO observations BY NAME SELECT * FROM m")
    con.close()
    old = core.warehouse
    core.warehouse = Warehouse(str(db))
    indicators._ind_cache["key"] = None  # cached per build id, which the copy shares
    yield TestClient(main.app)
    core.warehouse = old
    indicators._ind_cache["key"] = None


def test_monthly_same_month_both_years(client):
    r = client.get("/api/v1/indicators/unemp_m/change", params={"start": 2016, "end": 2026}).json()
    assert r["freq"] == "M" and [x["entity_id"] for x in r["rows"]] == ["NZL"]
    nz = r["rows"][0]
    assert nz["from_period"] == "2016-07" and nz["to_period"] == "2026-07"
    assert nz["change"] == pytest.approx(10)
    assert 2016 in r["years"] and 2026 in r["years"] and r["suggest"] is None


def test_no_overlap_suggests_years(client):
    r = client.get("/api/v1/indicators/unemp_m/change", params={"start": 2010, "end": 2026}).json()
    assert r["rows"] == [] and r["suggest"] == {"start": 2016, "end": 2026, "countries": 1}
