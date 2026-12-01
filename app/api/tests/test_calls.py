"""Every prediction in one list: right or wrong, surprise, grades, patterns in the misses, Coming up lanes,
Look back, notes and the endpoints."""

import random
import shutil
import sqlite3
from datetime import date, timedelta

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import calls as C
from worldmodel_api import core, main
from worldmodel_api import forecast_scores as S
from worldmodel_api.routes import forecasts as forecasts_routes
from worldmodel_api.warehouse import SAMPLE, Warehouse

TODAY = date(2026, 12, 1)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    C._cache.clear()


def call(i: int, **kw) -> dict:
    c = {"id": f"x{i}", "src": "model", "family": "stat", "measure": "gdp_growth", "group": "stat:gdp_growth", "entity": "NZL",
         "who_kind": "app", "who": "App", "question": f"Q{i}", "topic": "economics", "kind": "number", "value": 2.0, "lo": 1.0,
         "hi": 3.0, "usual": 2.5, "made": "2025-01-01", "due": "2026-07-01", "horizon": 1, "actual": None}
    c.update(kw)
    return C.settle(c)


def test_settle_right_wrong_and_surprise():
    assert call(1, actual=2.5)["result"] == "right" and call(1, actual=2.5)["surprise"] == pytest.approx(0.25)
    far = call(2, actual=5.0)
    assert far["result"] == "wrong" and far["surprise"] == pytest.approx(9.0) and far["beat_usual"] is False
    sure = C.settle({"kind": "chance", "value": 0.9, "usual": 0.2, "actual": False})
    assert sure["result"] == "wrong" and sure["surprise"] == pytest.approx(4 * 0.81) and sure["beat_usual"] is False
    coin = C.settle({"kind": "chance", "value": 0.5, "actual": True})
    assert coin["result"] == "right" and coin["surprise"] == pytest.approx(1.0)
    d = C.settle({"kind": "date", "value": "2026-03-01", "window_days": 30, "actual": "2026-04-15"})
    assert d["result"] == "wrong" and d["miss"] == 45
    open_ = call(3)
    assert "result" not in open_ and C.news({**open_, "value": 4.0, "lo": 3.0, "hi": 5.0}) == pytest.approx(1.5)


def test_grades_need_twenty_and_beat_the_simple_guess():
    few = [call(i, actual=2.1) for i in range(5)]
    assert C.grades(few)["stat:gdp_growth"]["key"] == "new"
    good = [call(i, actual=2.1) for i in range(25)]  # miss 0.1 against the usual's 0.4
    g = C.grades(good)["stat:gdp_growth"]
    assert g["key"] == "proven" and g["skill"] == pytest.approx(0.75) and g["last5"] == ["right"] * 5
    bad = [call(i, actual=2.6) for i in range(25)]  # the usual (2.5) was nearer every time
    assert C.grades(bad)["stat:gdp_growth"]["key"] == "weak"
    # a model short of its own 20 is graded on its back-test, and says so
    done = {"stat:gdp_growth": {"result": {"pooled": [{"group": "all", "h": 1, "n": 40, "skill": 0.05},
                                                      {"group": "key", "h": 1, "n": 8, "skill": 0.9}]}}}
    g = C.grades(few, done)["stat:gdp_growth"]
    assert g["key"] == "mixed" and g["from"] == "back-test" and g["n"] == 40
    # people on chance calls: against a coin toss
    you = [C.settle({"id": f"y{i}", "src": "log", "group": "who:you:You", "kind": "chance", "value": 0.8, "actual": i % 5 != 0,
                     "due": "2026-01-01"}) for i in range(20)]
    assert C.grades(you)["who:you:You"]["key"] == "proven"


def test_patterns_in_the_misses():
    cs = [call(i, value=3.0, lo=2.8, hi=3.2, actual=2.0, horizon=1 + (i % 2) * 4, due=f"2026-0{1 + i % 2}-15") for i in range(8)]
    cs += [call(10 + i, actual=2.0, horizon=1, due="2026-03-15") for i in range(8)]
    got = C.patterns(cs, {"NZL": "New Zealand"})
    kinds = {p["kind"] for p in got}
    assert "direction" in kinds and "ranges" in kinds
    assert any("too high" in p["text"] for p in got)


def test_lanes_latest_call_and_weak_hidden():
    a = call(1, origin="2024", target="2025", due=(TODAY + timedelta(days=1)).isoformat())
    b = call(2, origin="2025", target="2025", due=(TODAY + timedelta(days=1)).isoformat(), value=2.4)
    c = call(3, due=(TODAY + timedelta(days=20)).isoformat(), target="2026", group="stat:inflation")
    w = call(4, due=(TODAY + timedelta(days=400)).isoformat(), target="2028", group="stat:tfr")
    allc = [a, b, c, w]
    for x in allc:
        x.update(state="open", lane=C.lane(x["due"], TODAY), grade={"key": "weak" if x is w else "new"}, news=C.news(x))
    got = C.coming(allc, place="key", keys=["NZL"], topic=None, who=None, hide_weak=True)
    lanes = {ln["key"]: [x["id"] for x in ln["calls"]] for ln in got["lanes"]}
    assert lanes["48h"] == ["x2"] and lanes["month"] == ["x3"] and lanes["later"] == [] and got["hidden_weak"] == 1
    shown = C.coming(allc, place="all", keys=[], topic=None, who=None, hide_weak=False)
    assert [x["id"] for x in shown["lanes"][3]["calls"]] == ["x4"]


def test_look_back_sorts_by_surprise_and_counts():
    cs = [call(1, actual=2.2, due="2026-11-20"), call(2, actual=9.0, due="2026-11-25"), call(3, due="2026-11-28")]
    for x in cs:
        x["state"] = "settled" if x.get("result") else "waiting"
    got = C.look_back(cs, place="all", keys=[], topic=None, who=None, outcome=None, days=30, sort="surprise", today=TODAY)
    assert [x["id"] for x in got["calls"]] == ["x2", "x1", "x3"]
    assert (got["right"], got["wrong"], got["waiting"]) == (1, 1, 1)
    wrong = C.look_back(cs, place="all", keys=[], topic=None, who=None, outcome="wrong", days=30, sort="newest", today=TODAY)
    assert [x["id"] for x in wrong["calls"]] == ["x2"]
    done = C.look_back(cs, place="all", keys=[], topic=None, who=None, outcome="settled", days=30, sort="newest", today=TODAY)
    assert [x["id"] for x in done["calls"]] == ["x2", "x1"] and done["waiting"] == 1 and done["total"] == 3 and done["shown"] == 2


def test_notes_kept_and_removed():
    assert C.set_note("m123456", "Missed the strike")["note"] == "Missed the strike"
    assert C.notes()["m123456"]["note"] == "Missed the strike"
    C.set_note("m123456", "")
    assert "m123456" not in C.notes()


def test_old_log_gains_a_reasons_column(tmp_path):
    p = tmp_path / "home" / "forecasts" / "log.sqlite"
    p.parent.mkdir(parents=True)
    con = sqlite3.connect(p)
    con.execute("""CREATE TABLE made (family TEXT, measure TEXT, entity TEXT, origin TEXT, target TEXT, horizon INTEGER,
        value REAL, lo REAL, hi REAL, scale REAL, bases TEXT, made_at TEXT, build TEXT, PRIMARY KEY (family, measure, entity, origin, target))""")
    con.execute("INSERT INTO made VALUES ('stat', 'gdp_growth', 'NZL', '2023', '2024', 1, 2, 1, 3, 1, '{}', '2024-01-01', 'b0')")
    con.commit()
    con.close()
    S.save([{"family": "stat", "measure": "gdp_growth", "e": "NZL", "o": "2024", "t": "2025", "h": 1, "f": 2.0,
             "why": ["Latest figure 2"]}], "b1")
    got = {r["origin"]: r for r in S.kept()}
    assert got["2023"]["why"] is None and got["2024"]["why"] == '["Latest figure 2"]'


@pytest.fixture()
def q():
    con = duckdb.connect()
    con.execute("CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, period_start DATE, freq VARCHAR, breakdown VARCHAR, "
                "variant VARCHAR, source_id VARCHAR, value DOUBLE, status VARCHAR)")
    con.execute("CREATE TABLE indicator_sources (indicator_id VARCHAR, source_id VARCHAR, rank INTEGER)")
    con.execute("CREATE TABLE indicators (indicator_id VARCHAR, name VARCHAR, unit VARCHAR, decimals INTEGER, bound_min DOUBLE, bound_max DOUBLE)")
    con.execute("INSERT INTO indicators VALUES ('gdp_growth', 'GDP growth', '%', 1, -100, 100)")
    con.execute("INSERT INTO indicator_sources VALUES ('gdp_growth', 'imf_weo', 1)")
    con.execute("CREATE TABLE entities (entity_id VARCHAR, name VARCHAR, short_name VARCHAR, type VARCHAR)")
    con.execute("INSERT INTO entities VALUES ('NZL', 'New Zealand', 'New Zealand', 'country'), ('GBR', 'United Kingdom', 'UK', 'country')")
    rnd = random.Random(5)
    con.executemany("INSERT INTO series VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(e, "gdp_growth", date(y, 1, 1), "A", "", "central", "imf_weo", 2 + rnd.gauss(0, 1), "E")
                     for e in ("NZL", "GBR") for y in range(1990, 2025)])

    def run(sql, params=None):
        rel = con.execute(sql, params or [])
        cols = [d[0] for d in rel.description]
        return [dict(zip(cols, r)) for r in rel.fetchall()]
    run.con = con
    return run


def test_model_calls_keep_reasons_and_settle_when_figures_come(q):
    made = S.stat_now(q, "gdp_growth")
    assert made and all(r["why"] and r["why"][0].startswith("Latest figure") for r in made)
    S.save(made, "b1")
    names = {"NZL": "New Zealand", "GBR": "UK"}
    cs = C.model_calls(q, "v", names)
    assert len(cs) == len(made) and all(c["actual"] is None for c in cs)
    one = next(c for c in cs if c["entity"] == "NZL" and c["horizon"] == 1)
    assert one["question"] == "GDP growth, New Zealand, 2025" and one["due"] == "2026-07-01" and one["usual_label"] == "last figure"
    assert one["why"] == made[0]["why"] or one["why"][0].startswith("Latest figure")
    q.con.execute("INSERT INTO series VALUES ('NZL', 'gdp_growth', '2025-01-01', 'A', '', 'central', 'imf_weo', 1.5, 'E')")
    got = C.everything(q, "v", names, ["NZL"], [], None, today=TODAY)
    nz = next(c for c in got["calls"] if c["id"] == one["id"])
    assert nz["actual"] == 1.5 and nz["state"] == "settled" and nz["result"] in ("right", "wrong") and nz["grade"]["key"] == "new"
    then = C.then_and_now(q, "v", nz)
    assert then["split"] == "2024" and then["points"][-1] == ["2025", 1.5]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    core.warehouse = Warehouse(str(db))
    forecasts_routes._pred_state.clear()
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    forecasts_routes._pred_state.clear()


def test_endpoints(client):
    today = date.today()
    made = (today - timedelta(days=60)).isoformat()
    a = client.post("/api/v1/predictions", json={"question": "NZ holds a snap election", "kind": "binary", "chance": 0.9, "made": made,
                                                 "due": (today - timedelta(days=3)).isoformat(), "entity": "NZL",
                                                 "why": "Coalition talks failing"}).json()
    client.post(f"/api/v1/predictions/{a['id']}/outcome", json={"actual": False})
    client.post("/api/v1/predictions", json={"question": "AU rate cut", "kind": "binary", "chance": 0.3, "made": today.isoformat(),
                                             "due": (today + timedelta(days=5)).isoformat(), "entity": "AUS"})
    up = client.get("/api/v1/calls/coming").json()
    week = next(ln for ln in up["lanes"] if ln["key"] == "week")
    assert [c["question"] for c in week["calls"]] == ["AU rate cut"] and week["calls"][0]["grade"]["key"] == "new"
    back = client.get("/api/v1/calls/back?days=30").json()
    snap = next(c for c in back["calls"] if c["question"] == "NZ holds a snap election")
    assert snap["result"] == "wrong" and snap["why"] == ["Coalition talks failing"] and back["wrong"] >= 1
    assert client.put(f"/api/v1/calls/{snap['id']}/note", json={"note": "Talks held"}).json()["note"] == "Talks held"
    assert client.get(f"/api/v1/calls/{snap['id']}").json()["note"] == "Talks held"
    assert client.get("/api/v1/calls/m000000000000").status_code == 404
    assert client.get("/api/v1/calls/back?place=bad place").status_code == 422
    b = client.get("/api/v1/calls/briefing").json()
    assert "expects" in b and b["came_due"]["total"] >= 1
    e = client.get("/api/v1/calls/entity/AUS").json()
    assert "AU rate cut" in [c["question"] for c in e["calls"]] and any(c["src"] == "crowd" for c in e["calls"])
    assert client.get(f"/api/v1/calls/{snap['id']}/then").status_code == 200
