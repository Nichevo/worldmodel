"""Lessons from forecasting-bot contests: guard checks hold broken forecasts, chances stay within 2-98% and are
corrected only when that helps newer years, team calls weight voices by their record so far, and every country
gets a chance its economy shrinks next year."""

import math
import random
from datetime import date

import duckdb
import pytest

from worldmodel_api import forecast_checks as FC
from worldmodel_api import forecast_scores as S
from worldmodel_api import more_forecasts as MF
from worldmodel_api import teams as T


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))


TODAY = date(2026, 12, 10)


# ----------------------------------------------------------------------------- guard checks
def test_guard_checks_hold_broken_forecasts_with_a_reason():
    ok = {"family": "price", "f": 101.0, "lo": 95.0, "hi": 108.0, "o": "2026-11", "t": "2027-02", "base": {"naive": 100.0}}
    assert FC.check(ok, False, TODAY) is None
    assert "Not a number" in FC.check(dict(ok, f=float("nan")), False, TODAY)
    assert "Outside its own range" in FC.check(dict(ok, f=120.0), False, TODAY)
    assert "Units" in FC.check(dict(ok, f=10100.0, lo=None, hi=None), False, TODAY)
    assert "Due before made" in FC.check(dict(ok, t="2026-10"), False, TODAY)
    assert "Stale figures" in FC.check(dict(ok, o="2025-01", t="2025-04"), False, TODAY)
    assert "Chance out of range" in FC.check({"family": "coup", "f": 1.4, "o": "2026", "t": "2027"}, True, TODAY)


def test_screen_caps_chances_and_keeps_the_raw_one():
    rows = [{"family": "coup", "f": 0.001, "o": "2026-11", "t": "2027-11"},
            {"family": "coup", "f": 0.5, "o": "2026-11", "t": "2027-11"},
            {"family": "coup", "f": 2.0, "o": "2026-11", "t": "2027-11"}]
    keep, held = FC.screen(rows, {"coup"}, on=True, today=TODAY, recal={})
    assert [r["f"] for r in keep] == [0.02, 0.5]
    assert keep[0]["base"]["raw"] == 0.001 and "raw" not in keep[1]["base"]
    assert len(held) == 1 and "out of range" in held[0]["reason"]
    keep, held = FC.screen(rows, {"coup"}, on=False, today=TODAY, recal={})
    assert len(keep) == 3 and not held  # checks off: nothing held, but chances still kept within 2-98%
    assert [r["f"] for r in keep] == [0.02, 0.5, 0.98]


def test_held_rows_are_stored_not_logged(tmp_path):
    con = S._db()
    S.save([{"family": "coup", "measure": "coup_12m", "e": "NZL", "h": 1, "o": "2026-11", "t": "2027-11", "f": 3.0, "base": {}},
                 {"family": "coup", "measure": "coup_12m", "e": "AUS", "h": 1, "o": "2026-11", "t": "2027-11", "f": 0.03, "base": {}}], "b1", con)
    made = con.execute("SELECT entity FROM made").fetchall()
    assert made == [("AUS",)]
    held = S.held(con)
    assert len(held) == 1 and held[0]["entity"] == "NZL" and "out of range" in held[0]["reason"]


def test_correction_is_used_only_when_it_helps_the_newer_half():
    rnd = random.Random(3)
    sure = []  # a model that is far too sure: says 5% or 95%, but the truth is 30% / 70%
    for o in range(2000, 2020):
        for _ in range(12):
            hi = rnd.random() < 0.5
            sure.append({"p": 0.95 if hi else 0.05, "a": int(rnd.random() < (0.7 if hi else 0.3)), "o": str(o)})
    got = FC.learn(sure)
    assert got["use"] and got["b"] < 0.95 and "too sure" in got["why"]
    assert got["brier_corrected_newer"] < got["brier_raw_newer"]
    assert 0.6 < FC.apply_recal(got, 0.95) < 0.8
    honest = [{"p": p, "a": int(rnd.random() < p), "o": str(o)} for o in range(2000, 2020) for p in (0.1, 0.3, 0.5, 0.7, 0.9) for _ in range(3)]
    assert not FC.learn(honest)["use"]
    assert "Too few" in FC.learn(sure[:30])["why"]


def test_causes_of_misses():
    base = {"result": "wrong", "kind": "number", "family": "price", "value": 100.0}
    assert FC.cause_of(dict(base, actual=1000.0)) == "units"
    assert FC.cause_of(dict(base, actual=130.0, origin="2026-01-01", made="2026-12-01")) == "stale"
    assert FC.cause_of(dict(base, actual=130.0, origin="2026-11-01", made="2026-12-01")) == "surprise"
    assert FC.cause_of(dict(base, result="right", actual=100.0)) is None


# ----------------------------------------------------------------------------- team calls
def _call(i, group, who, value, actual=None, usual=None, due="2020-01-01", made="2019-01-01", target="2020", entity="NZL", src="model"):
    return {"id": f"{group}-{i}", "src": src, "family": "stat" if src == "model" else "expert", "measure": "inflation",
            "entity": entity, "target": target, "group": group, "who": who, "who_kind": "model" if src == "model" else "expert",
            "kind": "number", "value": value, "lo": value - 1, "hi": value + 1, "actual": actual, "usual": usual,
            "due": due, "made": made, "question": "Inflation", "origin": made[:4]}


def test_team_call_weights_voices_by_their_record_before_it_was_made():
    calls = []
    for i in range(12):  # past checked forecasts on other countries: the app is good, the IMF poor
        e, due = f"C{i}", f"2024-{i % 12 + 1:02d}-01"
        calls.append(_call(i, "stat:inflation", "The app", 3.0, actual=3.1, usual=4.0, due=due, entity=e, target="2024"))
        calls.append(_call(i, "expert:imf", "IMF", 5.0, actual=3.1, usual=4.0, due=due, entity=e, target="2024", src="expert"))
        calls.append(_call(i, "expert:oecd", "OECD", 3.5, actual=3.1, usual=4.0, due=due, entity=e, target="2024", src="expert"))
    calls.append(_call(99, "stat:inflation", "The app", 2.0, made="2026-06-01", target="2027"))
    calls.append(_call(99, "expert:imf", "IMF", 6.0, made="2026-05-01", target="2027", src="expert"))
    calls.append(_call(99, "expert:oecd", "OECD", 2.4, made="2026-05-01", target="2027", src="expert"))
    calls.append(_call(99, "expert:wb", "World Bank", 9.0, made="2026-05-01", target="2027", src="expert"))
    team = next(c for c in T.team_calls(calls) if c["target"] == "2027")
    by = {m["who"]: m for m in team["members"]}
    assert by["IMF"]["weight"] == 0 and "no better" in by["IMF"]["left_out"]
    assert by["World Bank"]["weight"] == 0 and "needs" in by["World Bank"]["left_out"]
    assert by["The app"]["weight"] > by["OECD"]["weight"] > 0
    assert 2.0 < team["value"] < 2.4 and not team["plain_average"]
    assert team["disagree"] > 0 and team["src"] == "team"


def test_team_chance_pools_in_log_odds_and_falls_back_to_plain_average():
    a = {"id": "m1", "src": "model", "family": "recession", "measure": "recession_12m", "entity": "USA", "target": "2027-12",
         "group": "recession", "who": "The app", "who_kind": "model", "kind": "chance", "value": 0.1, "made": "2026-12-01",
         "question": "Recession?", "others": {"nyfed": 0.4}}
    team = T.team_calls([a])
    assert len(team) == 1 and team[0]["plain_average"]
    want = 1 / (1 + math.exp(-(math.log(0.1 / 0.9) + math.log(0.4 / 0.6)) / 2))
    assert abs(team[0]["value"] - want) < 1e-9
    assert {m["who"] for m in team[0]["members"]} == {"The app", "New York Fed"} or len(team[0]["members"]) == 2


# ----------------------------------------------------------------------------- shrinking economies
def _gdp_warehouse():
    con = duckdb.connect()
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, source_id VARCHAR, period_start DATE, freq VARCHAR,
                   status VARCHAR, variant VARCHAR, breakdown VARCHAR, value DOUBLE)""")
    con.execute("CREATE TABLE indicator_sources (indicator_id VARCHAR, source_id VARCHAR, rank INTEGER)")
    con.execute("CREATE TABLE entities (entity_id VARCHAR, type VARCHAR)")
    rnd = random.Random(5)
    rows = []
    for k in range(30):
        e = f"C{k:02d}"
        con.execute("INSERT INTO entities VALUES (?, 'country')", [e])
        g = 3.0
        for y in range(1975, 2026):
            g = 0.5 * g + 1.5 + rnd.gauss(0, 2.5)  # slumps follow slow years
            rows.append((e, "gdp_growth", "weo", date(y, 1, 1), "A", "E", "central", "", g))
            rows.append((e, "inflation", "weo", date(y, 1, 1), "A", "E", "central", "", 3 + rnd.gauss(0, 2)))
    con.executemany("INSERT INTO series VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.execute("INSERT INTO indicator_sources VALUES ('gdp_growth', 'weo', 1), ('inflation', 'weo', 1)")

    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return q


def test_every_country_gets_a_chance_its_economy_shrinks():
    q = _gdp_warehouse()
    now = MF.downturn_now(q, TODAY)
    assert len(now) == 30 and all(0 < r["f"] < 1 and r["t"] == "2026" for r in now)
    bt = MF.downturn_backtest(q, {}, S.table)
    assert bt and bt["unit"] == "chance"
