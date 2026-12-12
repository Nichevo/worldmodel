"""Trouble ahead, then and now: each country's past, every moved call kept, why a call moved (split exactly into its
inputs and the refitted model), the change marks and biggest moves, and the API on made-up figures."""

import json
import math
from datetime import date

import pytest

from worldmodel_api import econ_forecasts as EF
from worldmodel_api import forecast_scores as S
from worldmodel_api import trouble as T


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    T._cache.clear()


def _model():
    return {"w": [-2.0, 0.8, -0.5], "mu": [1.0, 3.0], "sd": [2.0, 1.0], "base": 0.1}


def _call(x, made, origin="2026-11", value=None, family="coup"):
    m = _model()
    ins = EF.policy_inputs(m, x, [("a", "First input", f"{x[0]:g}"), ("b", "Second input", f"{x[1]:g}")])
    p = EF.policy_p(m, x) if value is None else value
    return {"family": family, "measure": "m", "entity": "AAA", "origin": origin, "target": "2027-11", "value": p,
            "lo": None, "hi": None, "made_at": made, "why": json.dumps(["why " + made]), "inputs": json.dumps(ins)}


def test_policy_inputs_rebuild_the_chance():
    m, x = _model(), [3.0, 1.0]
    ins = EF.policy_inputs(m, x, [("a", "A", "3"), ("b", "B", "1")])
    z = ins["b"] + sum(p["s"] * p["z"] for p in ins["parts"])
    assert 1 / (1 + math.exp(-z)) == pytest.approx(EF.policy_p(m, x), abs=1e-4)


def test_explain_splits_a_move_exactly_into_its_inputs():
    a, b = _call([1.0, 3.0], "2026-11-05"), _call([5.0, 3.0], "2026-12-05", "2026-12")
    x = T.explain(a, b, "coup")
    assert x["exact"]
    assert sum(p["share"] for p in x["parts"]) == pytest.approx(b["value"] - a["value"], abs=1e-6)
    assert x["parts"][0]["label"] == "First input" and x["parts"][0]["share"] > 0
    assert T.reason(x, "coup") == "First input: 1 → 5"


def test_explain_names_the_refitted_model_when_inputs_stand_still():
    a = _call([1.0, 3.0], "2026-11-05")
    b = _call([1.0, 3.0], "2026-12-05", value=0.4)  # same inputs, new chance: the model moved
    x = T.explain(a, b, "coup")
    assert x["parts"][0]["input"] is False
    assert x["parts"][0]["share"] == pytest.approx(0.4 - a["value"], abs=1e-6)


def test_explain_without_inputs_keeps_the_reasons():
    a, b = _call([1.0, 3.0], "2026-11-05"), _call([5.0, 3.0], "2026-12-05")
    a["inputs"] = None
    x = T.explain(a, b, "coup")
    assert x["parts"] == [] and x["why_to"] == ["why 2026-12-05"]


def test_changes_compare_with_the_call_made_by_then():
    calls = [_call([1.0, 3.0], "2026-10-01", "2026-10"), _call([1.0, 3.0], "2026-11-01", "2026-11", value=0.30),
             _call([5.0, 3.0], "2026-12-08", "2026-12")]
    cells, moves = T.changes(calls, 30, 3, today=date(2026, 12, 10))
    c = cells[("AAA", "coup")]
    assert c["prev"] == 0.30 and c["prev_made"] == "2026-11-01" and not c["first"]
    assert moves and moves[0]["entity"] == "AAA" and moves[0]["why"]
    cells, _ = T.changes(calls, 400, 3, today=date(2026, 12, 10))  # nothing that old: from the first call
    assert cells[("AAA", "coup")]["first"]


def test_small_moves_are_not_marked():
    calls = [_call([1.0, 3.0], "2026-11-01"), _call([1.05, 3.0], "2026-12-08", "2026-12")]
    cells, moves = T.changes(calls, 30, 3, today=date(2026, 12, 10))
    assert not cells[("AAA", "coup")]["big"] and not moves


def test_save_keeps_each_moved_call_once():
    row = {"family": "crisis", "measure": "deteriorated", "e": "AAA", "h": 1, "o": "2026-11", "t": "2026-12", "f": 0.2,
           "why": ["w"], "inputs": {"link": "logit", "b": 0, "parts": []}}
    S.save([row], "b1")
    S.save([row], "b2")                        # the same call again: nothing new
    S.save([dict(row, f=0.35)], "b3")          # the same month, moved by revised figures
    S.save([dict(row, o="2026-12", t="2027-01", f=0.35)], "b4")  # next month's call
    got = S.trouble_calls(entity="AAA")
    assert [c["value"] for c in got] == [0.2, 0.35, 0.35]
    assert json.loads(got[1]["inputs"])["link"] == "logit"


def test_past_record_from_the_panels():
    g = {"AAA": {y: (-2.0 if y in (1991, 2009, 2020) else 2.5) for y in range(1980, 2026)}}
    rec = {"gdp": {"AAA": {k: (-0.5 if k in (24240, 24243) else 0.6) for k in range(23880, 24300, 3)}},
           "recs": {"AAA": [(24240, 24245)]}}
    crisis = {"AAA": {k: ("deteriorated" if k in (24300, 24301, 24310) else "unchanged") for k in range(24250, 24311)}}
    deaths = {"AAA": {k: (500.0 if k == 24290 else 10.0) for k in range(24200, 24311)}}
    P = {"growth": (g, {}), "rec": rec, "crisis": crisis, "deaths": deaths,
         "quakes": {"AAA": [date(2016, 11, 13), date(2024, 3, 1)]}, "coups": {"AAA": [(date(1987, 5, 14), "successful"), (date(2000, 5, 19), "failed")]}}
    p = T.past_one(P, "AAA", date(2026, 12, 10))
    assert p["downturn"]["n"] == 3 and p["downturn"]["last"] == "2020" and p["downturn"]["worst"]["value"] == -2.0
    assert p["recession"]["n"] == 1 and p["recession"]["list"][0][2] == 2
    assert p["crisis"]["n"] == 3 and p["crisis"]["last"] == "2025-11"
    assert p["coup"]["n"] == 2 and p["coup"]["ok"] == 1 and "failed" in p["coup"]["sub"]
    assert p["fighting"]["peak"]["value"] == 500 and len(p["fighting"]["strip"]["v"]) == T.STRIP_MONTHS
    assert p["quake"]["n"] == 2 and p["quake"]["last"] == "2024-03-01"


def test_api_on_the_sample_warehouse():
    from fastapi.testclient import TestClient

    from worldmodel_api import main

    rows = [{"family": "coup", "measure": "attempt_12m", "e": "NZL", "h": 12, "o": "2026-11", "t": "2027-11", "f": 0.02,
             "why": ["a"], "inputs": EF.policy_inputs(_model(), [1.0, 3.0], [("a", "A", "1"), ("b", "B", "3")])},
            {"family": "coup", "measure": "attempt_12m", "e": "NZL", "h": 12, "o": "2026-12", "t": "2027-12", "f": 0.09,
             "why": ["b"], "inputs": EF.policy_inputs(_model(), [3.0, 3.0], [("a", "A", "3"), ("b", "B", "3")])}]
    S.save(rows[:1], "b1")
    S.save(rows[1:], "b2")
    c = TestClient(main.app)
    got = c.get("/api/v1/outlook/trouble", params={"since": 30}).json()
    assert "moves" in got and got["since"] == 30
    past = c.get("/api/v1/outlook/trouble/past").json()
    assert isinstance(past["rows"], list)
    st = c.get("/api/v1/outlook/trouble/story/NZL").json()
    coup = st["kinds"]["coup"]
    assert [v for _d, _o, v in coup["calls"]] == [0.02, 0.09]
    assert coup["changes"][0]["parts"][0]["label"] == "A"
    assert set(st["kinds"]) == set(T.KINDS)
