"""series-many: where the first-ranked source of a monthly figure stops, the next one carries the country on."""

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
    con.execute("UPDATE i SET indicator_id = 'cpi_m_test', frequency = 'M'")
    con.execute("INSERT INTO indicators SELECT * FROM i")
    (a, va), (b, vb) = con.execute("""SELECT source_id, vintage FROM vintages WHERE is_latest
                                      ORDER BY source_id LIMIT 2""").fetchall()
    con.execute("CREATE TEMP TABLE r AS SELECT * FROM indicator_sources WHERE indicator_id = 'tfr' AND rank = 1")
    con.execute("UPDATE r SET indicator_id = 'cpi_m_test'")
    for src, rank in ((a, 1), (b, 2)):
        con.execute("UPDATE r SET source_id = ?, rank = ?", [src, rank])
        con.execute("INSERT INTO indicator_sources SELECT * FROM r")
    con.execute("CREATE TEMP TABLE m AS SELECT * FROM observations LIMIT 0")
    # first source: NZL to 2021-06 only (value 1); second: NZL and AUS to 2026-10 (value 2)
    for src, vint, e, end, v in ((a, va, "NZL", "2021-07-01", 1), (b, vb, "NZL", "2026-11-01", 2), (b, vb, "AUS", "2026-11-01", 2)):
        con.execute(f"""INSERT INTO m BY NAME SELECT '{e}' AS entity_id, 'cpi_m_test' AS indicator_id, d::DATE AS period_start,
            'M' AS freq, '' AS breakdown, 'central' AS variant, '{src}' AS source_id, '{vint}' AS vintage,
            {v} AS value, 'E' AS status FROM range(DATE '2019-01-01', DATE '{end}', INTERVAL 1 MONTH) t(d)""")
    con.execute("INSERT INTO observations BY NAME SELECT * FROM m")
    con.close()
    old = core.warehouse
    core.warehouse = Warehouse(str(db))
    indicators.forget()
    yield TestClient(main.app)
    core.warehouse = old
    indicators.forget()


def test_later_source_carries_on(client):
    got = client.get("/api/v1/series-many", params={"indicators": "cpi_m_test", "entities": "NZL,AUS"}).json()
    rows = got["cpi_m_test"]
    nz = [r for r in rows if r["entity_id"] == "NZL"]
    assert [str(r["period_start"])[:7] for r in nz] == sorted(str(r["period_start"])[:7] for r in nz)
    assert {r["value"] for r in nz if str(r["period_start"]) < "2021-07"} == {1}       # first source kept where it has the month
    assert {r["value"] for r in nz if str(r["period_start"]) >= "2021-07"} == {2}      # then the second carries on
    assert str(nz[-1]["period_start"])[:7] == "2026-10" and len(nz) == 94
    assert len([r for r in rows if r["entity_id"] == "AUS"]) == 94                     # a country only the second has
