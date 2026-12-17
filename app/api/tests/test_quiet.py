"""Background work waits for a quiet moment, the biggest rounds for quiet hours (quiet.py)."""

from datetime import datetime

import pytest

from worldmodel_api import quiet


@pytest.fixture(autouse=True)
def _nobody_yet(monkeypatch):
    monkeypatch.setattr(quiet, "_last_used", None)
    quiet._waiting.clear()


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def at(hour):
    return lambda: datetime(2026, 12, 17, hour, 30)


S = {"background_wait_idle": True, "background_idle_minutes": 2, "quiet_hours_on": True, "quiet_hours_from": 1, "quiet_hours_to": 6}


def test_quiet_hours_wrap_round_midnight():
    assert quiet.in_quiet_hours(S, at(3)) and not quiet.in_quiet_hours(S, at(9))
    late = {**S, "quiet_hours_from": 22, "quiet_hours_to": 5}
    assert quiet.in_quiet_hours(late, at(23)) and quiet.in_quiet_hours(late, at(2)) and not quiet.in_quiet_hours(late, at(12))
    assert quiet.in_quiet_hours({**S, "quiet_hours_to": 1}, at(15))  # the same hour twice: always


def test_idle_work_waits_until_nobody_has_used_the_app_for_a_while():
    c = Clock()
    quiet.note_use(c.t)
    assert quiet.wait_turn(lambda: S, "x", "idle", sleep=c.sleep, now=c) == "turn"
    assert c.t - 1000 >= 120
    assert quiet.wait_turn(lambda: S, "x", "idle", sleep=c.sleep, now=c) == "now"  # still nobody: at once


def test_nobody_has_used_it_since_start_counts_as_idle_and_the_switch_turns_waiting_off():
    assert quiet.is_idle(S)
    quiet.note_use()
    assert not quiet.is_idle(S) and quiet.is_idle({**S, "background_wait_idle": False})


def test_night_work_waits_for_quiet_hours_but_not_for_ever():
    c = Clock()
    assert quiet.wait_turn(lambda: S, "x", "night", sleep=c.sleep, now=c, clock=at(4)) == "now"
    assert quiet.wait_turn(lambda: S, "x", "night", sleep=c.sleep, now=c, clock=at(10)) == "cap"
    assert c.t - 1000 >= quiet.NIGHT_CAP
    assert quiet.wait_turn(lambda: {**S, "quiet_hours_on": False}, "x", "night", sleep=c.sleep, now=c, clock=at(10)) == "now"


def test_activity_is_noted_and_does_not_count_as_a_change(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api import main
    from worldmodel_api.routes import upkeep as routes_upkeep

    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    client = TestClient(main.app)
    gen = routes_upkeep._TODO_GEN[0]
    assert client.post("/api/v1/activity").json() == {"ok": True}
    assert quiet.idle_for() < 5 and routes_upkeep._TODO_GEN[0] == gen
    st = client.get("/api/v1/background").json()
    assert st["idle"] is False and st["waiting"] == []
