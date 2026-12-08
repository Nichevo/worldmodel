"""Connections: the catalogue file, the web put together from a small made-up warehouse and scan, and
the three calls against the sample warehouse."""

import re
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_contract import catalogue
from worldmodel_api import connections as cx
from worldmodel_api import core, main
from worldmodel_api.warehouse import SAMPLE, Warehouse

WEB = Path(__file__).resolve().parents[2] / "web"


def test_catalogue_is_consistent():
    c = catalogue.connections()
    ids = [m["id"] for m in c["models"]]
    assert len(ids) == len(set(ids)) and {"stat", "projections", "whatif", "recession", "crowd"} <= set(ids)
    for m in c["models"]:
        assert m["name"] and m["href"].startswith("/") and m.get("attach") in (None, "yearly", "projections", "prices", "crowd")
    hrefs = [p["href"] for p in c["pages"]]
    assert len(hrefs) == len(set(hrefs))
    for h in hrefs:  # every page names a real route of the web app
        route = WEB / "app" / h.strip("/") / "page.tsx" if h != "/" else WEB / "app" / "page.tsx"
        assert route.is_file(), h


def test_stories_match_the_stories_files():
    """connections.yaml lists each story with the figures it draws; the stories themselves live in
    app/web/stories/*.ts, so the two must not drift apart."""
    found = {}
    for f in sorted((WEB / "stories").glob("*.ts")):
        t = f.read_text(encoding="utf-8")
        ms = list(re.finditer(r'^\s+id: "([^"]+)", group: "[^"]+", title: "([^"]+)"', t, re.M))
        for i, m in enumerate(ms):
            body = t[m.end():ms[i + 1].start() if i + 1 < len(ms) else len(t)]
            inds = set()
            for one, many in re.findall(r'indicators?: (?:"([a-z0-9_]+)"|\[([^\]]*)\])', body):
                inds |= {one} if one else set(re.findall(r'"([a-z0-9_]+)"', many))
            found[m.group(1)] = inds
    listed = {s["id"]: set(s.get("indicators", [])) for s in catalogue.connections()["stories"]}
    assert set(found) == set(listed), "add or remove the story in connections.yaml too"
    for sid, inds in found.items():
        assert inds == listed[sid], f"{sid}: figures differ from the story's file"


@pytest.fixture
def q():
    con = duckdb.connect()
    con.execute("""CREATE TABLE indicators (indicator_id VARCHAR, name VARCHAR, domain VARCHAR, unit VARCHAR, frequency VARCHAR,
                   default_on BOOLEAN, synonyms VARCHAR)""")
    con.execute("""INSERT INTO indicators VALUES
        ('tfr', 'Fertility rate', 'population', 'births per woman', 'A', true, 'fertility|children per woman'),
        ('births', 'Births', 'population', 'persons', 'A', true, NULL),
        ('gdp_growth', 'GDP growth', 'economy', '%', 'A', true, 'growth'),
        ('price_copper', 'Copper price', 'prices', 'US$ a tonne', 'M', true, NULL),
        ('sx_copper_ore', 'Copper ore and concentrate: exports', 'trade', 'US$', 'A', false, NULL)""")
    con.execute("CREATE TABLE sources (source_id VARCHAR, name VARCHAR)")
    con.execute("INSERT INTO sources VALUES ('un_wpp', 'UN World Population Prospects'), ('imf_weo', 'IMF WEO')")
    con.execute("CREATE TABLE indicator_sources (indicator_id VARCHAR, source_id VARCHAR)")
    con.execute("INSERT INTO indicator_sources VALUES ('tfr', 'un_wpp'), ('gdp_growth', 'imf_weo')")
    con.execute("CREATE TABLE series (indicator_id VARCHAR, source_id VARCHAR, status VARCHAR)")
    con.execute("INSERT INTO series VALUES ('tfr', 'un_wpp', 'P'), ('tfr', 'un_wpp', 'E'), ('gdp_growth', 'imf_weo', 'P')")
    con.execute("""CREATE TABLE crowd_questions (indicator_id VARCHAR, title VARCHAR, url VARCHAR, site VARCHAR, chance DOUBLE,
                   closes TIMESTAMP, status VARCHAR, volume DOUBLE)""")
    con.execute("INSERT INTO crowd_questions VALUES ('gdp_growth', 'US recession in 2027?', 'https://example.org/q', 'polymarket', 0.3, NULL, 'open', 5)")

    def run(sql, params=None):
        r = con.execute(sql, params or [])
        cols = [d[0] for d in r.description]
        return [dict(zip(cols, x)) for x in r.fetchall()]
    return run


PAIRS = [
    {"x": "births", "y": "tfr", "x_domain": "population", "y_domain": "population", "labels": ["together", "first"], "r": 0.76,
     "first": "x", "best_lag": 1, "n_countries": 200, "near_same": False, "built_from": None},
    {"x": "tfr", "y": "gdp_growth", "x_domain": "population", "y_domain": "economy", "labels": ["together"], "r": -0.2,
     "first": "y", "best_lag": 3, "n_countries": 150, "near_same": False, "built_from": None},
    {"x": "tfr", "y": "price_copper", "x_domain": "population", "y_domain": "prices", "labels": ["together"], "r": 0.1,
     "first": None, "best_lag": None, "n_countries": 12, "near_same": False, "built_from": None},
]


def test_one_figure_with_its_forecasts_links_and_news(q):
    w = cx._put_together(q)
    news = [{"date": "2026-12-01", "headline": "Japan's fertility rate falls to a new low", "source": "feeds", "outlet": "BBC"},
            {"date": "2026-12-02", "headline": "Copper climbs on supply worries", "source": "feeds", "outlet": "RNZ"}]
    got = cx.thing(w, "indicator:tfr", [p for p in PAIRS if "tfr" in (p["x"], p["y"])],
                   [{"kind": "recession", "effect_3": -1.05, "unit": "% change", "n_events": 781}], cx.news_for(w, "indicator:tfr", news))
    kinds = {g["kind"]: g for g in got["groups"]}
    assert [i["name"] for i in kinds["source"]["items"]] == ["UN World Population Prospects"]
    assert kinds["topic"]["items"][0]["id"] == "topic:population"
    assert any(i["id"] == "story:fertility" for i in kinds["story"]["items"])
    assert any(i["id"] == "invention:the-pill" for i in kinds["invention"]["items"])
    # moves with: births (it comes first), GDP growth (it first, by 3 years); the copper link is seen in too few countries
    moves = {m["id"]: m for m in got["moves"]}
    assert set(moves) == {"indicator:births", "indicator:gdp_growth"}
    assert moves["indicator:births"]["lead"] == "it first" and moves["indicator:gdp_growth"]["lead"] == "it first"
    flipped = cx.thing(w, "indicator:gdp_growth", PAIRS[1:2], [], [])
    assert flipped["moves"][0]["lead"] == "this first" and flipped["moves"][0]["lag"] == 3
    # forecasts: the what-if model reads it, the UN publishes future years, the statistical forecast works on it
    fc = {f["id"]: f for f in got["forecasts"]}
    assert fc["model:whatif"]["role"] == "reads it"
    assert fc["model:projections"]["note"] == "UN World Population Prospects"
    assert fc["model:stat"]["href"] == "/forecasts?tab=stat&ind=tfr"
    assert [n["headline"] for n in got["news"]] == ["Japan's fertility rate falls to a new low"]
    assert got["effects"][0]["name"] == "Recession"
    every = cx.thing(w, "indicator:tfr", [p for p in PAIRS if "tfr" in (p["x"], p["y"])], [], [], all_links=True)
    assert len(every["moves"]) == 3


def test_growth_gets_recession_odds_nowcast_and_crowd(q):
    w = cx._put_together(q)
    fc = {f["id"]: f for f in cx.forecasts_for(w, "indicator:gdp_growth")}
    assert fc["model:recession"]["role"] == "forecasts it" and fc["model:nowcast"]["role"] == "forecasts it"
    assert fc["model:coup"]["role"] == "reads it"
    assert fc["model:crowd"]["items"][0]["title"] == "US recession in 2027?"
    copper = {f["id"]: f for f in cx.forecasts_for(w, "sector:copper")}
    assert copper["model:price"]["note"] == "Copper price"


def test_areas_web_and_search(q):
    w = cx._put_together(q)
    web = cx.areas(w, PAIRS)
    assert web["links"] == [{"a": "economy", "b": "population", "n": 1}]  # the copper pair has too few countries
    assert len(cx.areas(w, PAIRS, all_links=True)["links"]) == 2
    pop = next(a for a in web["areas"] if a["id"] == "population")
    assert pop["figures"] == 2 and pop["projections"] == 1 and any(p["href"] == "/forecasts" for p in pop["pages"])
    found = cx.search(w, "copper")
    kinds = [g["kind"] for g in found["groups"]]
    assert kinds[:2] == ["sector", "indicator"] and "invention" in kinds  # Bronze: "copper mixed with tin"
    assert any(i["id"] == "invention:bronze" for g in cx.search(w, "tin")["groups"] for i in g["items"])


@pytest.fixture(scope="module")
def client():
    core.warehouse = Warehouse(str(SAMPLE))
    cx.forget()
    return TestClient(main.app)


def test_calls_on_the_sample(client):
    web = client.get("/api/v1/connections").json()
    assert web["areas"] and web["depth"][0]["what"] == "figures" and web["depth"][0]["n"] > 100
    one = client.get("/api/v1/connections/thing", params={"id": "indicator:tfr"}).json()
    assert one["name"] == "Fertility rate" and any(f["id"] == "model:stat" for f in one["forecasts"])
    area = client.get("/api/v1/connections/thing", params={"id": "area:population"}).json()
    assert area["kind_name"] == "Data area" and area["groups"]
    assert client.get("/api/v1/connections/thing", params={"id": "indicator:nothing_here"}).status_code == 404
    hits = client.get("/api/v1/connections/search", params={"q": "fertility"}).json()
    assert hits["total"] and hits["groups"][0]["items"]
