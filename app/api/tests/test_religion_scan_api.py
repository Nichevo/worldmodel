"""Religion page, Lines up with: the made-up world of the Links tab test, plus three figures: one that
truly follows the Muslim share (still there after income, temperature and region), one that only
follows income (goes away), and a total (left out). Also a smaller faith (Sikhs) mostly in one country."""

import random
import shutil
from datetime import date

import duckdb
import pytest
from fastapi.testclient import TestClient
from test_religion_links_api import add_rows

from worldmodel_api import core, main, people, religion_links, religion_scan
from worldmodel_api.warehouse import SAMPLE, Warehouse


def add_figures(path):
    con = duckdb.connect(str(path))
    muslim = dict(con.execute("""SELECT entity_id, avg(value) FROM series WHERE indicator_id = 'rel_share'
                                 AND breakdown = 'rel=muslim' GROUP BY 1""").fetchall())
    gdp = dict(con.execute("""SELECT entity_id, avg(value) FROM series WHERE indicator_id = 'gdp_ppp_per_capita'
                              AND year(period_start) BETWEEN 1995 AND 2015 AND status = 'E' GROUP BY 1""").fetchall())
    rnd = random.Random(9)
    obs = []

    def put(e, ind, y, v, src, bd=""):
        obs.append((e, ind, date(y, 1, 1), "A", bd, "central", src, "t", float(v), "E"))

    for e, m in muslim.items():
        if e not in gdp:
            continue
        for y in (2000, 2010):
            put(e, "fake_follows", y, 50 + 0.6 * m + rnd.gauss(0, 6), "fake")
            put(e, "fake_income_only", y, 10 * (gdp[e] ** 0.5) + rnd.gauss(0, 5), "fake")
            put(e, "fake_total", y, 1e6 * (1 + m), "fake")
        sikh = 1.7 if e == "IND" else 0.0 if rnd.random() < 0.9 else 0.6
        put(e, "rel_share", 2010, sikh, "cow_religion", "rel=other.sikh")
    con.executemany("INSERT INTO observations VALUES (" + ", ".join("?" * 10) + ")", obs)
    for ind, agg in (("fake_follows", "mean"), ("fake_income_only", "mean"), ("fake_total", "sum")):
        con.execute("""INSERT INTO indicators (indicator_id, name, domain, unit, decimals, frequency, agg_method, default_on)
                       VALUES (?, ?, 'society', 'x', 1, 'A', ?, true)""", [ind, ind.replace("_", " "), agg])
        con.execute("INSERT INTO indicator_sources VALUES (?, 'fake', ?, 1, 1, '')", [ind, ind])
    con.execute("INSERT INTO vintages BY NAME SELECT 'fake' AS source_id, 't' AS vintage, 't' AS release, true AS is_latest")
    con.close()


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("religion_scan")
    path = d / "w.duckdb"
    shutil.copy(SAMPLE, path)
    add_rows(path)
    add_figures(path)
    mp = pytest.MonkeyPatch()
    mp.setattr(core, "warehouse", Warehouse(path))
    with TestClient(main.app) as c:
        yield c
    mp.undo()


YEARS = {"lo": 1995, "hi": 2015}


def test_scan_finds_the_real_link_and_drops_the_income_one(client):
    d = client.get("/api/v1/religion/scan", params={"measure": "rel:muslim", **YEARS}).json()
    by = {r["id"]: r for r in d["rows"]}
    assert "fake_total" not in by  # totals measure size, not left in
    assert "rel_share" not in by and "gdp_ppp_per_capita" not in by  # the measure and the factors are not tested
    f = by["fake_follows"]
    assert f["status"] == "holds" and f["after"] > 0.25 and f["grade"] in ("some", "strong") and not f["chance"]
    assert f["lo"] < f["after"] < f["hi"] and f["n"] >= religion_scan.SCAN_MIN
    assert "left" in f["reading"] or "still there" in f["reading"]
    g = by["fake_income_only"]
    if abs(g["raw"]) >= 0.2:
        assert g["status"] == "goes" and "income" in g["reading"]
    assert "fighting_deaths_100k" in by
    assert d["tested"] == len(d["rows"]) and sum(d["counts"].values()) == len(d["rows"])
    assert d["measure"]["name"].startswith("Muslims")


def test_scan_default_years_and_bad_asks(client):
    lo, hi = religion_scan.default_years()
    assert hi - lo == 10
    assert client.get("/api/v1/religion/scan", params={"measure": "nope"}).status_code == 404
    assert client.get("/api/v1/religion/scan", params={"account": "stars"}).status_code == 422


def test_figure_card(client):
    d = client.get("/api/v1/religion/scan/figure", params={"indicator": "fake_follows", **YEARS}).json()
    top = d["rows"][0]
    assert top["measure"] == "rel:muslim" and top["after"] > 0.25
    assert client.get("/api/v1/religion/scan/figure", params={"indicator": "no_such"}).status_code == 404


def test_smaller_faith_measures(client):
    m = client.get("/api/v1/religion/links/meta").json()
    ids = {x["id"] for x in m["measures"]}
    assert {"rel:other.sikh", "relp:other.sikh", "rel:jewish", "relp:jewish"} <= ids
    assert "rel:jewish" in m["grid"]["measures"]
    x, _ = religion_links.series_for(core.rows, "relp:other.sikh")
    assert x["IND"][2010] == 1.0 and any(v.get(2010) == 0.0 for v in x.values())
    d = client.get("/api/v1/religion/links", params={"measure": "relp:other.sikh", "outcome": "fake_follows", **YEARS}).json()
    assert d["n"] > 50 and (d["reading"] is None or "Sikh community" in d["reading"])
    g = client.get("/api/v1/religion/links/grid", params={**YEARS, "outcomes": "fake_follows,tfr"}).json()
    assert [o["id"] for o in g["outcomes"]] == ["fake_follows", "tfr"]
    assert client.get("/api/v1/religion/links/grid", params={"outcomes": "nope"}).status_code == 404


def test_map_for_a_smaller_faith(client):
    d = client.get("/api/v1/religion", params={"group": "other.sikh", "year": 2010}).json()
    assert {g["id"] for g in d["small"]} >= {"other.sikh", "folk.shinto", "jewish.orthodox"}
    ind = next(r for r in d["map"]["rows"] if r["entity_id"] == "IND")
    assert ind["share"] == 1.7 and ind["share_year"] == 2010 and ind["share_source"] == "cow_religion"


def test_factbook_smaller_faiths():
    got = people.factbook_religion("Hindu 79.8%, Muslim 14.2%, Christian 2.3%, Sikh 1.7%, other and unspecified 2% "
                                   "(2011 est.)", 2020)
    assert got["shares"]["other.sikh"] == 1.7 and got["shares"]["other"] == 1.7 and got["year"] == 2011
    got = people.factbook_religion("Shinto 48.6%, Buddhist 46.4%, Christian 1.1%, other 3.9% (2021 est.)", 2023)
    assert got["shares"]["folk.shinto"] == 48.6 and got["shares"]["folk"] == 48.6
    got = people.factbook_religion("Baha'i 2%, Christian 90%, none 8% (2018 est.)", 2022)
    assert got["shares"]["other.bahai"] == 2
    assert people.classify_small("Jain", "other") == "other.jain" and people.classify_small("Jain", "folk") is None


def test_a_faith_in_one_country_is_not_scanned(client):
    """Sikhs are 1.7% in India and under 1% everywhere else here: every link would rest on India alone."""
    d = client.get("/api/v1/religion/scan", params={"measure": "rel:other.sikh", **YEARS}).json()
    assert d["tested"] == 0 and d["rows"] == [] and d["places"] < religion_scan.MIN_PLACES and "at least" in d["note"]


def test_goes_only_when_most_of_the_link_goes():
    base = {"grade": "unclear", "chance": False}
    assert religion_scan._status({**base, "raw": 0.9, "after": 0.98}) == "unclear"   # as big, just less sure
    assert religion_scan._status({**base, "raw": 0.6, "after": 0.1}) == "goes"
    assert religion_scan._status({**base, "raw": 0.05, "after": 0.02}) == "none"


def test_rests_on_a_few_countries():
    import numpy as np

    rng = np.random.default_rng(3)
    n = 80
    x = np.zeros(n)
    x[:2] = [40.0, 35.0]                      # two countries with lots of the faith
    y = rng.normal(0, 1, n)
    y[:2] = [6.0, 5.5]                         # and high on the figure: the whole link
    rows = [f"C{i}" for i in range(n)]
    k = float(y.std()) / float(x.std())
    b1 = religion_scan._fit(x, y, np.zeros((n, 0)))[0] / k
    assert set(religion_scan._without(rows, x, y, np.zeros((n, 0)), k, b1)) >= {"C0"}
    x2 = rng.normal(0, 1, n)
    y2 = 0.7 * x2 + rng.normal(0, 0.5, n)      # a link spread over all countries stands without the far ones
    k2 = float(y2.std()) / float(x2.std())
    b2 = religion_scan._fit(x2, y2, np.zeros((n, 0)))[0] / k2
    assert religion_scan._without(rows, x2, y2, np.zeros((n, 0)), k2, b2) is None


def test_figures_that_cant_be_compared_are_left_out():
    assert not religion_scan.comparable("Rent prices", "index, 2015 = 100")
    assert not religion_scan.comparable("Trade balance (goods), monthly", "US$")
    assert not religion_scan.comparable("GDP per capita (current LCU)", "LCU")
    assert religion_scan.comparable("Average monthly earnings (PPP dollars)", "PPP $ a month")
    assert religion_scan.comparable("Fossil fuel subsidies, share of GDP", "% of GDP")
    assert religion_scan.near_factor("GNI per capita, Atlas method (current US$)") == "income"
    assert religion_scan.near_factor("GDP per capita (annual % growth)") is None
    assert religion_scan.near_factor("Average land temperature (Berkeley Earth)") == "temp"
    assert religion_scan.near_factor("Average land temperature (Berkeley Earth)", ["income"]) is None
