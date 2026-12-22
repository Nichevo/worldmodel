"""Big shocks on timelines: the series sums (months, chaining, inverting, after inflation) and one
area read from a copy of the sample warehouse with made-up monthly oil prices."""

import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main, shocks
from worldmodel_api.warehouse import SAMPLE, Warehouse


def test_monthly_averages_days_and_keeps_quarters():
    rows = [{"period_start": "2020-01-06", "value": 2, "freq": "D"}, {"period_start": "2020-01-13", "value": 4, "freq": "D"},
            {"period_start": "2020-02-03", "value": 5, "freq": "D"}, {"period_start": "2020-04-01", "value": 9, "freq": "Q"},
            {"period_start": "2021-01-01", "value": 1, "freq": "A"}, {"period_start": "2020-05-01", "value": None, "freq": "M"}]
    assert shocks.monthly(rows) == [["2020-01", 3.0], ["2020-02", 5.0], ["2020-04", 9.0], ["2021-01", 1.0]]


def test_chain_and_invert():
    assert shocks.chain([["2020-01", 10], ["2020-04", -10]]) == [["2020-01", 110.0], ["2020-04", 99.0]]
    assert shocks.invert([["2020-01", 2.0], ["2020-02", 0]]) == [["2020-01", 0.5]]


def test_after_inflation_in_money_of_the_last_month():
    level = shocks.price_level({2000: 0, 2001: 100})  # prices double in 2001
    assert level == {2000: 1.0, 2001: 2.0}
    pts, last = shocks.real([["2000-07", 10.0], ["2001-01", 10.0], ["2001-07", 10.0]], level)
    assert last == "2001-07"
    assert pts[0][1] == pytest.approx(20)  # 10 in mid-2000 is 20 in mid-2001 money
    assert pts[1][1] == pytest.approx(10 * 2 / 1.5)  # half way between the two years
    assert pts[2][1] == pytest.approx(10)
    assert shocks.real([["2000-07", 10.0]], {}) == ([["2000-07", 10.0]], None)


def test_listing_has_every_area():
    got = shocks.listing()
    ids = {a["id"] for a in got["areas"]}
    assert {"oil", "food", "shares", "fx", "unemployment", "supply"} <= ids
    nz = next(a for a in got["areas"] if a["id"] == "shares")["entities"][0]
    assert nz == {"id": "NZL", "name": nz["name"]} and nz["name"]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db = tmp_path_factory.mktemp("wh") / "worldmodel-sample.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    con.execute("CREATE TEMP TABLE i AS SELECT * FROM indicators WHERE indicator_id = 'tfr'")
    con.execute("UPDATE i SET indicator_id = 'price_crude_oil', frequency = 'M'")
    con.execute("INSERT INTO indicators SELECT * FROM i")
    src, vint = con.execute("SELECT source_id, vintage FROM vintages WHERE is_latest AND source_id = 'un_wpp'").fetchall()[0]
    con.execute("CREATE TEMP TABLE r AS SELECT * FROM indicator_sources WHERE indicator_id = 'tfr' AND rank = 1")
    con.execute("UPDATE r SET indicator_id = 'price_crude_oil', source_id = ?", [src])
    con.execute("INSERT INTO indicator_sources SELECT * FROM r")
    con.execute("CREATE TEMP TABLE m AS SELECT * FROM observations LIMIT 0")
    con.execute(f"""INSERT INTO m BY NAME SELECT 'world' AS entity_id, 'price_crude_oil' AS indicator_id, d::DATE AS period_start,
        'M' AS freq, '' AS breakdown, 'central' AS variant, '{src}' AS source_id, '{vint}' AS vintage,
        50.0 + (year(d) - 2018) * 10 AS value, 'E' AS status
        FROM range(DATE '2018-01-01', DATE '2023-01-01', INTERVAL 1 MONTH) t(d)""")
    con.execute("INSERT INTO observations BY NAME SELECT * FROM m")
    con.close()
    old = core.warehouse
    core.warehouse = Warehouse(str(db))
    yield TestClient(main.app)
    core.warehouse = old


def test_oil_area_money_of_the_time(client):
    r = client.get("/api/v1/shocks/oil", params={"money": "nominal"}).json()
    assert r["entity"] == "world" and r["measure"] == "index" and r["money_shown"] == "nominal"
    assert r["points"][0] == ["2018-01", 50.0] and r["points"][-1] == ["2022-12", 90.0]
    titles = [s["title"] for s in r["shocks"]]
    assert "Russia invades Ukraine" in titles and "Arab oil embargo" in titles
    ukraine = next(s for s in r["shocks"] if s["start"] == "2022-02")
    assert ukraine["episode"] == "inflation-surge" and ukraine["note"]


def test_country_area_keeps_only_its_shocks(client):
    r = client.get("/api/v1/shocks/rates", params={"entity": "AUS"}).json()
    assert r["entity"] == "AUS" and r["points"] == []
    starts = [s["start"] for s in r["shocks"]]
    assert "2022-05" in starts and "2021-10" not in starts and "1979-10" not in starts
    assert client.get("/api/v1/shocks/nothing").status_code == 404
    assert client.get("/api/v1/shocks").json()["groups"]["commodities"]
