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
    C._kept.clear()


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
    got = C.coming(allc, place="key", keys=["NZL"], topic=None, who=None, hide_weak=True, today=TODAY)
    lanes = {ln["key"]: [x["id"] for x in ln["calls"]] for ln in got["lanes"]}
    assert lanes["48h"] == ["x2"] and lanes["month"] == ["x3"] and lanes["later"] == [] and got["hidden_weak"] == 1
    shown = C.coming(allc, place="all", keys=[], topic=None, who=None, hide_weak=False, today=TODAY)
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
    # the sample's one open AUS crowd question closes on a fixed day; keep it a month ahead so the test holds on any date
    import duckdb
    with duckdb.connect(core.warehouse.setting) as con:
        con.execute("UPDATE crowd_questions SET closes = ? WHERE question_key = 'manifold:m1'", [today + timedelta(days=30)])
    made = (today - timedelta(days=60)).isoformat()
    a = client.post("/api/v1/predictions", json={"question": "NZ holds a snap election", "kind": "binary", "chance": 0.9, "made": made,
                                                 "due": (today - timedelta(days=3)).isoformat(), "entity": "NZL",
                                                 "why": "Coalition talks failing"}).json()
    client.post(f"/api/v1/predictions/{a['id']}/outcome", json={"actual": False})
    client.post("/api/v1/predictions", json={"question": "AU rate cut", "kind": "binary", "chance": 0.3, "made": today.isoformat(),
                                             "due": (today + timedelta(days=5)).isoformat(), "entity": "AUS"})
    up = client.get("/api/v1/calls/coming").json()
    week = next(ln for ln in up["lanes"] if ln["key"] == "week")
    # the sample warehouse has its own calls, some of which fall due this week depending on today's date
    mine = [c for c in week["calls"] if c["question"] in ("AU rate cut", "NZ holds a snap election")]
    assert [c["question"] for c in mine] == ["AU rate cut"] and mine[0]["grade"]["key"] == "new"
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


def _open(c: dict, grade: str = "new") -> dict:
    c.update(state="open", lane=C.lane(c.get("due"), TODAY), grade={"key": grade}, news=C.news(c))
    return c


def crowd(i: int, value: float, title: str, week_ago=None, volume=1e6, **kw) -> dict:
    c = {"id": f"c{i}", "src": "crowd", "family": "crowd", "measure": None, "group": "crowd:polymarket", "model": "crowd:polymarket",
         "entity": "USA", "who_kind": "crowd", "who": "Polymarket", "question": title, "topic": "economics", "kind": "chance",
         "value": value, "lo": None, "hi": None, "usual": None, "due": (TODAY + timedelta(days=20)).isoformat(),
         "closes": (TODAY + timedelta(days=20)).isoformat(), "week_ago": week_ago, "volume": volume, "actual": None}
    c.update(kw)
    return _open(c)


def test_one_card_per_series_with_the_later_weeks_folded_in():
    flu = [_open(call(i, family="disease", measure="flu_pct_positive", group="disease:flu_pct_positive", model="disease",
                      target=(TODAY + timedelta(weeks=h)).isoformat(), due=(TODAY + timedelta(weeks=h, days=3)).isoformat(),
                      value=10.0 + h, usual=5.0)) for i, h in enumerate((1, 2, 4, 8))]
    got = C.coming(flu, place="all", keys=[], topic=None, who=None, hide_weak=False, today=TODAY)
    cards = [c for ln in got["lanes"] for c in ln["calls"]]
    assert len(cards) == 1 and cards[0]["id"] == "x0" and [a["value"] for a in cards[0]["ahead"]] == [12.0, 14.0, 18.0]


def test_models_take_turns_and_none_fills_a_lane():
    soon = (TODAY + timedelta(days=10)).isoformat()
    flu = [_open(call(i, family="disease", measure=f"m{i}", group=f"disease:m{i}", model="disease", due=soon, value=9.0,
                      usual=2.0)) for i in range(8)]
    fires = [_open(call(20 + i, family="fires", measure="modis_7d", group="fires:modis_7d", model="fires", entity=f"E{i}",
                        due=soon, value=2.6)) for i in range(3)]
    cr = [crowd(i, 0.4, f"Question {chr(65 + i)} happens?") for i in range(3)]
    got = C.coming(flu + fires + cr, place="all", keys=[], topic=None, who=None, hide_weak=False, per_lane=6, today=TODAY)
    month = next(ln for ln in got["lanes"] if ln["key"] == "month")["calls"]
    models = [c.get("model") for c in month]
    assert len(month) == 6 and models.count("disease") == 2 and models.count("fires") == 2 and models.count("crowd:polymarket") == 2


def test_crowd_interest_ladders_and_sure_things():
    moved = crowd(1, 0.83, "US x Iran ceasefire by December 31?", week_ago=0.70)
    flat = crowd(2, 0.40, "Something else by December 31?", week_ago=0.40, volume=10)
    assert C.interest(moved) > C.interest(flat)
    ladder = [crowd(10 + n, v, f"Will {n} Fed rate cuts happen in 2026?") for n, v in ((0, 0.05), (1, 0.6), (2, 0.3), (3, 0.05))]
    sure = crowd(20, 0.01, "Will Trump die in 2026?", week_ago=0.01)
    sure_moved = crowd(21, 0.02, "Will X resign before 2027?", week_ago=0.12)
    got = C.coming(ladder + [sure, sure_moved, moved], place="all", keys=[], topic=None, who=None, hide_weak=False, today=TODAY)
    cards = {c["id"]: c for ln in got["lanes"] for c in ln["calls"]}
    assert "c11" in cards and cards["c11"]["folded"] == 3 and not {"c10", "c12", "c13"} & set(cards)
    assert "c20" not in cards and "c21" in cards and got["hidden_sure"] == 1
    assert got["top"][0]["id"] in ("c1", "c11")


def test_key_countries_keep_world_calls_and_a_few_from_elsewhere():
    price = _open(call(1, family="price", measure="price_gold", group="price:all", model="price", entity="world",
                       due=(TODAY + timedelta(days=40)).isoformat()))
    quake = _open(call(2, family="aftershock", measure="M5|q1", group="aftershock:M5", model="aftershock", entity=None,
                       kind="chance", value=0.8, usual=0.05, lo=None, hi=None, due=(TODAY + timedelta(days=3)).isoformat()))
    fights = [_open(call(10 + i, family="fighting", measure="deaths", group="fighting:deaths", model="fighting", entity=f"C{i}",
                         value=100.0 * (i + 1), usual=10.0, due=(TODAY + timedelta(days=20)).isoformat())) for i in range(5)]
    got = C.coming([price, quake, *fights], place="key", keys=["NZL"], topic=None, who=None, hide_weak=False, today=TODAY)
    ids = {c["id"] for ln in got["lanes"] for c in ln["calls"]}
    assert {"x1", "x2"} <= ids and len(ids & {f"x{10 + i}" for i in range(5)}) == 3


def test_worth_a_look_one_per_topic_and_model():
    a = crowd(1, 0.5, "Fed cut in March?", week_ago=0.2)
    b = crowd(2, 0.5, "Ceasefire by March?", week_ago=0.2, topic="geopolitics")
    c = _open(call(3, family="disease", measure="flu", group="disease:flu", model="disease", topic="science", value=9.0, usual=2.0,
                   due=(TODAY + timedelta(days=9)).isoformat()))
    top = C.worth_a_look([a, b, dict(c, interest=C.interest(c))])
    assert [t["topic"] for t in top] in (["economics", "science"], ["science", "economics"])


def test_crowd_topics_from_title_words():
    assert C.crowd_topic("Will the Fed’s lower bound reach 3.0% or lower before 2027?", "politics") == "economics"
    assert C.crowd_topic("Will there be at least 7500 measles cases in the U.S. in 2026?", "climate") == "science"
    assert C.crowd_topic("US x Iran Effective Ceasefire by December 31?", "politics") == "geopolitics"
    assert C.crowd_topic("Who wins the Super Bowl?", "sports") == "other"


def test_grades_against_the_better_plain_guess():
    # beats "usual for the week" every time, but "same as last week" was nearer still: not a good record
    cs = [call(i, family="disease", group="disease:flu", value=10.0, usual=2.0, bases={"usual": 2.0, "last": 11.0}, actual=11.5,
               lo=None, hi=None) for i in range(25)]
    g = C.grades(cs)["disease:flu"]
    assert g["key"] == "weak" and g["skill"] < 0


def test_expert_forecasts_from_the_imf_on_key_countries(tmp_path):
    # own copy: another test in this worker may hold the sample open with other settings
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db), read_only=True)

    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    got = C.expert_calls(q, ["NZL", "USA", "GBR"], {"GBR": "United Kingdom"}, date(2016, 6, 1))
    assert got and all(c["src"] == "expert" and c["who_kind"] == "expert" and c["group"].startswith("expert:") for c in got)
    gb = next(c for c in got if c["entity"] == "GBR" and c["measure"] == "gdp_growth" and c["horizon"] == 1)
    assert gb["question"] == "GDP growth, United Kingdom, 2016" and gb["due"] == "2017-04-30" and gb["usual"] is not None
    assert C.expert_calls(q, [], {}, date(2016, 6, 1), everywhere=False) == []
    keyed = C.expert_calls(q, ["NZL"], {}, date(2016, 6, 1), everywhere=False)
    assert keyed and {c["entity"] for c in keyed} == {"NZL"}
    wide = {c["entity"] for c in C.expert_calls(q, [], {}, date(2016, 6, 1))}
    assert len(wide) > 3  # every country with a published forecast, not just the key ones


def test_key_countries_keep_the_best_crowd_questions_elsewhere_per_topic():
    elsewhere = [crowd(40 + i, 0.3 + 0.05 * i, f"Ceasefire {i}?", week_ago=0.1, entity="IRN", topic="geopolitics",
                       group=f"crowd:polymarket:{i}") for i in range(4)]
    sure = crowd(50, 0.01, "Sure thing?", entity="IRN", topic="geopolitics")
    got = C.coming([*elsewhere, sure], place="key", keys=["NZL"], topic=None, who=None, hide_weak=False, today=TODAY)
    picked = [c for ln in got["lanes"] for c in ln["calls"]]
    assert len(picked) == C.CROWD_ELSEWHERE and all(c.get("elsewhere") for c in picked) and "c50" not in {c["id"] for c in picked}
