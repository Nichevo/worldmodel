"""Live map layers answered at once from the last copy (livekeep)."""

import threading
import time

from worldmodel_api import livekeep


def _keeper(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    return livekeep.Keeper()


def test_first_answer_waits_then_is_kept_on_disk(tmp_path, monkeypatch):
    k = _keeper(tmp_path, monkeypatch)
    calls = []
    got = k.get("x", lambda: calls.append(1) or {"features": [1]}, keep_s=60)
    assert got == {"features": [1]} and calls == [1]
    assert k.get("x", lambda: calls.append(1) or {"features": [2]}, keep_s=60) == {"features": [1]}
    assert calls == [1]
    # a restart reads the copy back from disk
    k2 = livekeep.Keeper()
    assert k2.get("x", lambda: {"features": [3]}, keep_s=60) == {"features": [1]}


def test_old_copy_answered_at_once_while_a_new_one_is_fetched(tmp_path, monkeypatch):
    k = _keeper(tmp_path, monkeypatch)
    k.get("x", lambda: {"features": [1]}, keep_s=60)
    k.mem["x"]["at"] -= 120
    gate = threading.Event()

    def slow():
        gate.wait(5)
        return {"features": [2]}
    t0 = time.monotonic()
    assert k.get("x", slow, keep_s=60) == {"features": [1]}
    assert time.monotonic() - t0 < 1
    gate.set()
    for _ in range(50):
        if not k.busy():
            break
        time.sleep(0.05)
    assert k.get("x", slow, keep_s=60) == {"features": [2]}


def test_failure_is_remembered_and_the_copy_kept(tmp_path, monkeypatch):
    k = _keeper(tmp_path, monkeypatch)
    calls = []

    def down():
        calls.append(1)
        return {"features": [], "note": "NOAA did not answer"}
    assert "NOAA" in k.get("y", down, keep_s=60)["note"]
    assert "NOAA" in k.get("y", down, keep_s=60)["note"]
    assert calls == [1]  # not tried again within FAIL_S
    k.get("z", lambda: {"features": [1]}, keep_s=60)
    k.mem["z"]["at"] -= 120
    assert k.get("z", down, keep_s=60) == {"features": [1]}
    for _ in range(50):
        if not k.busy():
            break
        time.sleep(0.05)
    assert k.get("z", down, keep_s=60) == {"features": [1]}  # a failed refresh keeps the good copy
