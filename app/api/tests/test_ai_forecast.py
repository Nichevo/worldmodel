"""The AI forecaster: forecaster and critic rounds, the middle of several tries, saved to the log as "AI (local)"
and settled with the app's question it answers; the past-question test scored against the crowd."""

import json
import time
from datetime import date, datetime

import duckdb
import pytest

from worldmodel_api import ai_forecast as AF
from worldmodel_api import calls as C
from worldmodel_api import predictions
from worldmodel_api import teams as T
from worldmodel_contract import local


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))


def settings(**kw):
    return {**local.SETTINGS, **kw}


class FakeModel:
    """Answers like a model would: the forecaster says the first of `says`, then the next after each critique."""

    def __init__(self, says, critic):
        self.says, self.critic, self.calls = list(says), list(critic), []

    def __call__(self, model, s, system, user, schema, timeout=600):
        self.calls.append((system[:20], user))
        if system == AF.CRITIC:
            return self.critic.pop(0) if self.critic else {"verdict": "agree", "problems": []}
        v = self.says.pop(0) if len(self.says) > 1 else self.says[0]
        return {"reasoning": f"said {v}", "chance": v} if "chance" in schema["properties"] else \
            {"reasoning": "r", "value": v, "low": v - 1, "high": v + 1}


def test_critic_rounds_until_it_agrees_and_the_middle_try_is_kept(monkeypatch):
    fake = FakeModel([90, 60, 40, 50], [{"verdict": "revise", "problems": ["Ignores the base rate of 20%"]},
                                        {"verdict": "agree", "problems": []}])
    monkeypatch.setattr(AF, "_chat", fake)
    sub = {"question": "Will X happen by 2027?", "kind": "chance", "due": "2027-06-30", "usual": 0.2}
    said = []
    got = AF.forecast(lambda *a, **k: [], sub, model="m", s=settings(), runs=3, rounds=4, web=False, say=said.append)
    first = got["tries"][0]["steps"]
    assert [st["who"] for st in first] == ["forecaster", "critic", "forecaster", "critic"]
    assert first[0]["said"]["chance"] == 0.9 and first[2]["said"]["chance"] == 0.6
    assert first[1]["problems"] == ["Ignores the base rate of 20%"]
    assert [t["answer"]["chance"] for t in got["tries"]] == [0.6, 0.4, 0.5]
    assert got["final"]["chance"] == 0.5 and got["final"]["spread"] == 0.2
    assert any("Critic: Ignores" in m for m in said)
    assert "Base rate" in fake.calls[0][1] and "20.0%" in fake.calls[0][1]


def test_number_questions_get_a_value_and_an_80_range(monkeypatch):
    monkeypatch.setattr(AF, "_chat", FakeModel([2.0, 3.0, 2.5], []))
    sub = {"question": "NZ inflation in 2027?", "kind": "number", "due": "2027-12-31", "unit": "%", "usual": 2.2}
    got = AF.forecast(lambda *a, **k: [], sub, model="m", s=settings(), runs=3, rounds=1, web=False)
    assert got["final"]["value"] == 2.5 and got["final"]["low"] == 1.5 and got["final"]["high"] == 3.5


def test_parse_json_reads_wrapped_answers():
    assert AF.parse_json('```json\n{"chance": 30}\n```')["chance"] == 30
    assert AF.parse_json("I think about 35% overall")["chance"] == 35.0
    assert AF._chance(140) is None and AF._chance(0.0) == 0.01 and AF._chance(55) == 0.55


def test_saved_to_the_log_and_settles_with_the_apps_question(monkeypatch):
    monkeypatch.setattr(AF, "_chat", FakeModel([30], []))
    model_call = {"id": "m1", "src": "model", "family": "coup", "measure": "coup_12m", "entity": "MLI", "target": "2027-12",
                  "group": "coup", "who": "App", "who_kind": "app", "kind": "chance", "value": 0.12, "usual": 0.05,
                  "usual_label": "base rate", "question": "Coup attempt in Mali by Dec 2027?", "due": "2027-12-31",
                  "topic": "politics"}
    sub = AF.subject_from_call(model_call, {"MLI": "Mali"})
    got = AF.forecast(lambda *a, **k: [], sub, model="qwen", s=settings(), runs=1, rounds=1, web=False)
    p = AF.save(sub, got)
    assert p["who_kind"] == "ai" and p["who"] == "AI (local)" and p["chance"] == 0.3 and p["ai_model"] == "qwen"
    assert p["about"]["family"] == "coup" and p["about"]["call_id"] == "m1"
    assert AF.transcripts()[0]["id"] == p["id"]
    calls = [dict(model_call, actual=True)] + C.log_calls({})
    C.link_answers(calls)
    mine = next(c for c in calls if c["src"] == "log")
    assert mine["actual"] is True and mine["usual"] == 0.05 and mine["result"] == "wrong" and mine["beat_usual"]


def test_ai_answers_on_a_yearly_figure_join_the_team(monkeypatch):
    stat = {"id": "m2", "src": "model", "family": "stat", "measure": "inflation", "entity": "NZL", "target": "2027",
            "group": "stat:inflation", "who": "App", "who_kind": "app", "kind": "number", "value": 2.0, "lo": 1.0, "hi": 3.0,
            "question": "NZ inflation 2027", "made": "2026-12-01", "due": "2027-12-31"}
    monkeypatch.setattr(AF, "_chat", FakeModel([2.6], []))
    sub = AF.subject_from_call(stat)
    assert sub["year"] == 2027
    AF.save(sub, AF.forecast(lambda *a, **k: [], sub, model="m", s=settings(), runs=1, rounds=1, web=False))
    calls = [stat] + C.log_calls({})
    ai_call = calls[1]
    assert T.question_key(ai_call) == T.question_key(stat)
    team = T.team_calls(calls)
    assert len(team) == 1 and {m["who"] for m in team[0]["members"]} == {"App", "AI (local)"}


def crowd_db():
    con = duckdb.connect()
    con.execute("""CREATE TABLE crowd_questions (question_key VARCHAR, site VARCHAR, title VARCHAR, kind VARCHAR, category VARCHAR,
                   countries VARCHAR, created TIMESTAMP, closes TIMESTAMP, resolution VARCHAR, volume DOUBLE)""")
    con.execute("CREATE TABLE crowd_points (question_key VARCHAR, at_time TIMESTAMP, chance DOUBLE)")
    rows = [("q1", "Will the RBNZ cut rates in March 2026?", "2025-12-01", "2026-03-20", "yes", 0.7),
            ("q2", "Will the RBNZ cut rates in May 2026?", "2026-02-01", "2026-05-28", "no", 0.4),
            ("q3", "Will the RBNZ cut rates in July 2026?", "2026-04-01", "2026-07-09", "no", None),
            ("q4", "Will Fiji hold an election in 2026?", "2024-01-01", "2026-12-01", "yes", 0.9)]
    for k, t, c, cl, res, ch in rows:
        con.execute("INSERT INTO crowd_questions VALUES (?, 'polymarket', ?, 'binary', 'economics', 'NZL', ?, ?, ?, 10)",
                    [k, t, c, cl, res])
        if ch is not None:
            con.execute("INSERT INTO crowd_points VALUES (?, ?, ?)", [k, c, ch])

    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return q


def test_similar_closed_questions_give_the_base_rate():
    q = crowd_db()
    got = AF.similar_closed(q, "Will the RBNZ cut rates in October 2026?", date(2026, 9, 1))
    assert [r["question_key"] if "question_key" in r else r["title"] for r in got][:3]
    assert {r["resolution"] for r in got} == {"yes", "no"} and len(got) == 3
    assert AF.similar_closed(q, "Will the RBNZ cut rates in October 2026?", date(2026, 4, 1))[0]["title"].endswith("March 2026?")


def test_past_question_test_uses_only_questions_after_the_cutoff(monkeypatch):
    q = crowd_db()
    monkeypatch.setattr(AF, "_chat", FakeModel([20], []))
    qs = AF.past_questions(q, date(2025, 6, 1), 10, today=date(2026, 12, 10))
    assert {r["question_key"] for r in qs} == {"q1", "q2", "q3"}  # q4 was asked before the cut-off
    got = AF.pastcast(q, model="m", cutoff=date(2025, 6, 1), n=10, s=settings(), runs=1, rounds=1)
    assert got["n"] == 3 and got["n_crowd"] == 2
    q1 = next(r for r in got["rows"] if r["key"] == "q1")
    assert q1["ai"] == 0.2 and q1["brier_ai"] == pytest.approx(0.64) and q1["brier_crowd"] == pytest.approx(0.09)
    assert "worse than the crowd" in got["words"] and "first look" in got["words"]
    assert AF.pastcasts()[0]["id"] == got["id"]


def test_you_vs_the_others_on_the_same_figure():
    predictions.save({"question": "NZ GDP growth 2025", "kind": "number", "value": 1.0, "indicator": "gdp_growth",
                      "entity": "NZL", "year": 2025, "due": "2025-12-31", "made": "2025-01-05"})
    predictions.set_outcome(predictions.items()[0]["id"], 0.8)
    stat = {"id": "m3", "src": "model", "family": "stat", "measure": "gdp_growth", "entity": "NZL", "target": "2025",
            "group": "stat:gdp_growth", "who": "App", "who_kind": "app", "kind": "number", "value": 2.0}
    got = C.you_vs([stat] + C.log_calls({}))
    assert got["rows"][0]["vs"][0]["closer"] == "you"
    assert got["tally"][0]["you"] == 1 and got["tally"][0]["them"] == 0


def test_jobs_run_in_the_background_one_at_a_time():
    jobs = AF.Jobs()

    def slow(say, stop):
        say("working")
        time.sleep(0.2)
        return {"ok": True}
    j = jobs.start("forecast", "t", slow)
    with pytest.raises(RuntimeError):
        jobs.start("forecast", "t2", slow)
    for _ in range(50):
        if jobs.view(j["id"])["state"] != "running":
            break
        time.sleep(0.05)
    v = jobs.view(j["id"])
    assert v["state"] == "done" and v["result"] == {"ok": True} and v["steps"][0]["text"] == "working"
