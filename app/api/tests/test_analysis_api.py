"""Part 7 analysis tools against a copy of the sample warehouse (plus made-up BACI routes and a small peer group)."""

import shutil
from datetime import date

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import analysis, core, main
from worldmodel_api.warehouse import SAMPLE, Warehouse


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    con.execute("INSERT INTO vintages VALUES ('bacitest', 'v1', 'v1', now(), 'x', 0, 'test', true)")
    con.execute("DELETE FROM indicators WHERE indicator_id = 'sx_bauxite'")
    con.execute("INSERT INTO indicators (indicator_id, name, domain, unit, decimals, frequency) VALUES ('sx_bauxite', 'Bauxite exports', 'sectors', 'US dollars', 0, 'A')")
    con.execute("INSERT INTO indicator_sources VALUES ('sx_bauxite', 'bacitest', 'sx_bauxite', 1, 1, '')")
    routes = [("GIN", "CHN", 3e9), ("AUS", "CHN", 1e9), ("AUS", "JPN", 2e8), ("BRA", "USA", 1e8), ("GIN", "IRL", 1e8), ("AUS", "NZL", 1e6)]
    con.executemany("INSERT INTO observations (entity_id, indicator_id, period_start, freq, breakdown, variant, source_id, vintage, value, status) "
                    "VALUES (?, 'sx_bauxite', ?, 'A', ?, 'central', 'bacitest', 'v1', ?, 'E')",
                    [(e, date(2023, 1, 1), f"partner={p}", v) for e, p, v in routes])
    con.executemany("INSERT INTO memberships VALUES ('peerstest', ?, NULL, NULL, 'test', 'no')", [("AUS",), ("NZL",), ("GBR",), ("USA",)])
    con.close()
    core.warehouse = Warehouse(str(db))
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))


def test_two_periods(client):
    d = client.get("/api/v1/analysis/periods", params={"entity": "NZL", "a": "1990-1999", "b": "2010-2019", "peers": "peerstest"}).json()
    by = {r["indicator_id"]: r for r in d["rows"]}
    u = by["unemployment"]
    assert u["a"] > u["b"] and u["better"] == "lower" and u["good"] is True and u["change"] == pytest.approx(u["b"] - u["a"])
    assert u["of_b"] >= 2 and 1 <= u["rank_b"] <= u["of_b"]
    assert client.get("/api/v1/analysis/periods", params={"a": "1999-1990"}).status_code == 422


def test_leaders(client):
    d = client.get("/api/v1/analysis/leaders/NZL").json()
    assert d["office"] in ("government", "state") and d["terms"]
    t = d["terms"][-1]
    assert t["first"] <= t["last"] and {c["indicator_id"] for c in t["cells"]} >= {"gdp_growth", "inflation"}
    assert all(t["to"] is None or t["from"] <= t["to"] for t in d["terms"])


def test_supplier(client):
    d = client.get("/api/v1/analysis/supplier", params={"supplier": "GIN", "stage": "bauxite"}).json()
    assert d["year"] == 2023 and d["total"] == pytest.approx(3.1e9)
    chn = next(b for b in d["buyers"] if b["entity_id"] == "CHN")
    assert chn["share"] == pytest.approx(3 / 4)  # China bought 3 of its 4 bn from Guinea
    assert [o["entity_id"] for o in d["others"]][:2] == ["AUS", "BRA"]
    assert d["rest_vs_them"] == pytest.approx((1.201e9 + 1e8) / 3.1e9)
    assert any(s["id"] == "bauxite" for s in client.get("/api/v1/analysis/stages").json()["stages"])
    assert client.get("/api/v1/analysis/supplier", params={"stage": "nope"}).status_code == 404


def test_source_of_a_number(client):
    d = client.get("/api/v1/analysis/source", params={"entity": "NZL", "indicator": "unemployment", "year": 2015}).json()
    assert d["shown"]["source_id"] == "world_bank_wdi" and d["shown"]["series"] and d["indicator_name"]
    assert all(o["rank"] is None or o["rank"] >= d["shown"]["rank"] for o in d["others"])
    assert client.get("/api/v1/analysis/source", params={"entity": "NZL", "indicator": "nope", "year": 2015}).status_code == 404


def test_hundred(client):
    d = client.get("/api/v1/analysis/hundred").json()
    assert d["rows"] and all(sum(g["people"] for g in r["groups"]) == 100 for r in d["rows"])
    assert client.get("/api/v1/analysis/hundred", params={"entity": "NZL"}).json()["rows"]


def test_split_rounds_to_100():
    got = analysis._split([("a", 1), ("b", 1), ("c", 1)])
    assert sum(g["people"] for g in got) == 100 and sorted(g["people"] for g in got) == [33, 33, 34]


def _money_rows(client, unit, per=False):
    import json
    from worldmodel_contract import local
    local.user_dir().mkdir(parents=True, exist_ok=True)
    (local.user_dir() / "settings.json").write_text(json.dumps({"money_unit": unit, "money_per_person": per}))
    core._money["mtime"] = None
    cur = core.cursor()
    unitname = cur.execute("SELECT unit, name FROM indicators WHERE indicator_id = 'gdp_usd'").fetchone()
    vals = dict(cur.execute("SELECT entity_id, value FROM series WHERE indicator_id = 'gdp_usd' AND source_id = 'world_bank_wdi' "
                            "AND year(period_start) = 2020 AND entity_id IN ('NZL', 'IND', 'world')").fetchall())
    rate = cur.execute("SELECT value FROM series WHERE indicator_id = 'exchange_rate_usd' AND entity_id = 'NZL' AND year(period_start) = 2020 "
                       "ORDER BY source_id LIMIT 1").fetchone()
    return unitname, vals, rate


def test_money_switch(client):
    (u, name), usd, rate = _money_rows(client, "usd")
    assert u == "US dollars" and "NZL" in usd
    (u, name), nzd, _ = _money_rows(client, "nzd")
    assert u == "NZ dollars" and "NZ dollars" in name
    if rate:  # every place in NZ$ at New Zealand's rate for the year, groups included
        assert nzd["NZL"] == pytest.approx(usd["NZL"] * rate[0], rel=1e-6)
        assert nzd["world"] == pytest.approx(usd["world"] * rate[0], rel=1e-6)
    (u, _), ppp, _ = _money_rows(client, "ppp")
    assert u == "PPP dollars" and "world" not in ppp  # groups have no price level
    if "IND" in ppp:
        assert ppp["IND"] > usd["IND"]  # prices in India are below US prices
    (u, _), per, _ = _money_rows(client, "usd", True)
    assert u == "US dollars per person" and 1_000 < per["NZL"] < 200_000
    (u, _), back, _ = _money_rows(client, "usd", False)
    assert u == "US dollars" and back == usd


def test_ai_research_and_steps(client):
    from worldmodel_api import ai_extras
    found = ai_extras.research_for("Does climate change make armed conflict more likely?")
    assert found and found[0]["ref"] == "R1" and all(r["finding"] for r in found) and len(found) <= ai_extras.TOP
    assert ai_extras.research_for("hello") == []
    steps = ai_extras.steps_for(core.rows, "How has inflation moved?",
                                "Inflation in New Zealand rose to 7% in 2022, above Australia's peak, and has fallen since the 2010s.", None)
    kinds = [s["kind"] for s in steps]
    assert kinds[0] == "compare" and "/compare?ids=NZL,AUS&indicator=inflation" == steps[0]["href"]
    assert "periods" in kinds and len(steps) <= ai_extras.MAX_STEPS
    assert ai_extras.steps_for(core.rows, "hi", "nothing here", None) == []
