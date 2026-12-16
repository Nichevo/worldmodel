"""Religion Links tab: a made-up world where fighting follows region and income, not religion,
so the plain link between Muslim share and fighting should mostly go once they are counted."""

import math
import random
import shutil
from datetime import date

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main, religion_links
from worldmodel_api.warehouse import SAMPLE, Warehouse


def add_rows(path):
    con = duckdb.connect(str(path))
    regions = religion_links.regions(lambda *a, **k: [])  # read from the catalogue
    gdp = dict(con.execute("""SELECT entity_id, avg(value) FROM series WHERE indicator_id = 'gdp_ppp_per_capita'
                              AND year(period_start) BETWEEN 1995 AND 2015 AND status = 'E' GROUP BY 1""").fetchall())
    pop = dict(con.execute("""SELECT entity_id, avg(value) FROM series WHERE indicator_id = 'pop_total'
                              AND year(period_start) BETWEEN 1995 AND 2015 AND status = 'E' GROUP BY 1""").fetchall())
    ents = sorted(e for e in gdp if e in regions and pop.get(e))
    rnd = random.Random(4)
    obs, events = [], []

    def put(e, ind, y, v, src, bd=""):
        obs.append((e, ind, date(y, 1, 1), "A", bd, "central", src, "t", float(v), "E"))

    base = {"mena": 70, "ssa": 35, "sasia": 40, "easia": 15}
    for e in ents:
        r = regions[e]
        muslim = max(0.0, min(99.0, base.get(r, 3) + rnd.gauss(0, 12)))
        hot = r in ("mena", "ssa", "sasia")
        for y in (1995, 2000, 2005, 2010):
            put(e, "rel_share", y, max(0, muslim + rnd.gauss(0, 2)), "cow_religion", "rel=muslim")
        put(e, "clim_temp_year", 2020, (25 if hot else 12) + rnd.gauss(0, 3), "cckp_normals")
        risk = (2.0 if r in ("mena", "ssa") else 0.3) * (2.5 if gdp[e] < 8000 else 0.6)
        for y in range(1995, 2016):
            put(e, "fighting_deaths", y, pop[e] * 1e-5 * risk ** 2 * (0.5 + rnd.random()), "ucdp_ged")
        if rnd.random() < 0.3 * risk:
            events.append((f"c{e}", e, "ucdp_acd", "t", "conflict", "intrastate", "x", date(2001, 1, 1), date(2004, 6, 1)))
    con.executemany("INSERT INTO observations VALUES (" + ", ".join("?" * 10) + ")", obs)
    con.executemany("INSERT INTO events (event_id, entity_id, source_id, vintage, kind, subkind, title, start_date, end_date) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", events)
    for ind, src in (("clim_temp_year", "cckp_normals"), ("fighting_deaths", "ucdp_ged"), ("rel_share", "cow_religion")):
        con.execute("INSERT INTO indicators (indicator_id, name, domain, unit, decimals, frequency) VALUES (?, ?, 'x', 'x', 1, 'A')",
                    [ind, ind])
        con.execute("INSERT INTO indicator_sources VALUES (?, ?, ?, 1, 1, '')", [ind, src, ind])
    for src in ("cow_religion", "cckp_normals", "ucdp_ged", "ucdp_acd"):
        con.execute("INSERT INTO vintages BY NAME SELECT ? AS source_id, 't' AS vintage, 't' AS release, true AS is_latest", [src])
    con.close()
    return len(ents)


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("religion_links")
    path = d / "w.duckdb"
    shutil.copy(SAMPLE, path)
    n = add_rows(path)
    assert n > 80
    mp = pytest.MonkeyPatch()
    mp.setattr(core, "warehouse", Warehouse(path))
    with TestClient(main.app) as c:
        yield c
    mp.undo()


def test_link_shrinks_once_region_and_income_are_counted(client):
    d = client.get("/api/v1/religion/links", params={"measure": "rel:muslim", "outcome": "fighting_deaths_100k",
                                                      "lo": 1995, "hi": 2015}).json()
    assert d["n"] > 80 and d["logged"]
    lad = {s["key"]: s for s in d["ladder"]}
    assert set(lad) >= {"plain", "only:income", "only:temp", "only:region", "all"}
    assert lad["plain"]["b"] > 0.2 and lad["plain"]["lo"] < lad["plain"]["b"] < lad["plain"]["hi"]
    assert abs(lad["all"]["b"]) < lad["plain"]["b"] / 2
    assert lad["plain"]["grade"] in ("some", "strong")
    s = d["split"]
    total = sum(p["share"] for p in s["parts"]) + s["shared"] + s["unexplained"]
    assert abs(total - 100) < 1
    own = {p["key"]: p["share"] for p in s["parts"]}
    assert own["religion"] < own["region"] + own["income"]
    assert len(d["dots"]) == d["n"] and all("rx" in p and p["region"] for p in d["dots"])
    assert d["reading"] and "not proof" in d["reading"]
    for p in d["pairs"]:
        assert p["xa"] >= p["xb"]


def test_within_needs_change_over_time(client):
    d = client.get("/api/v1/religion/links", params={"measure": "rel:muslim", "outcome": "fighting_deaths_100k",
                                                      "lo": 1995, "hi": 2015, "account": "income"}).json()
    w = d["within"]
    assert w and w["n"] > 50 and w["grade"] in ("none", "unclear", "weak")


def test_conflict_years_and_grid_and_splits(client):
    d = client.get("/api/v1/religion/links", params={"measure": "rel:muslim", "outcome": "conflict_years",
                                                      "lo": 1995, "hi": 2015, "account": "region"}).json()
    assert d["n"] > 80 and d["ladder"][0]["b"] is not None
    g = client.get("/api/v1/religion/links/grid", params={"lo": 1995, "hi": 2015}).json()
    cell = next(c for c in g["cells"] if c["measure"] == "rel:muslim" and c["outcome"] == "fighting_deaths_100k")
    assert cell["raw"] > 0.2 and abs(cell["after"]) < cell["raw"] and cell["flag"] in ("mostly goes", None, "flips")
    empty = next(c for c in g["cells"] if c["measure"] == "pew_gov_restrictions")
    assert empty["raw"] is None and empty["n"] == 0
    s = client.get("/api/v1/religion/links/splits", params={"measure": "rel:muslim", "lo": 1995, "hi": 2015}).json()
    assert [r["outcome"] for r in s["rows"]][:1] == ["fighting_deaths_100k"]


def test_bad_asks(client):
    assert client.get("/api/v1/religion/links", params={"account": "income,stars"}).status_code == 422
    assert client.get("/api/v1/religion/links", params={"outcome": "no_such_thing"}).status_code == 404
    m = client.get("/api/v1/religion/links/meta").json()
    assert {f["id"] for f in m["factors"] if f["default"]} == {"income", "temp", "region"}


def test_country_strip(client):
    d = client.get("/api/v1/entities/NGA/religion-fighting").json()
    assert d["entity_id"] == "NGA" and isinstance(d["conflict_years"], list) and not d["relac_loaded"]
    c = client.get("/api/v1/religion/conflicts").json()
    assert c == {"years": [], "claims": {}}


def test_grade_words():
    assert religion_links.grade(0.5, 0.3, 0.7, 100) == "strong"
    assert religion_links.grade(0.5, -0.1, 0.9, 100) == "unclear"
    assert religion_links.grade(0.5, 0.3, 0.7, 10) == "too few"
    assert religion_links.grade(0.05, 0.01, 0.09, 100) == "none"
    assert not math.isnan(religion_links.DRAWS)


def test_any_pair_on_the_relationships_page(client):
    d = client.get("/api/v1/relationships/fair", params={"x": "tfr", "y": "life_expectancy", "account": "income,region",
                                                          "lo": 2000, "hi": 2015}).json()
    assert d["n"] > 100 and d["measure"]["name"] != "tfr"
    lad = {s["key"]: s for s in d["ladder"]}
    assert lad["plain"]["b"] < -0.5  # more children per woman goes with shorter lives
    assert abs(lad["all"]["b"]) < abs(lad["plain"]["b"])
    assert "a higher" in d["reading"]
