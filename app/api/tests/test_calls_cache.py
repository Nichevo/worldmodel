import threading
import time

from worldmodel_api import calls as C


def _reset():
    C._kept.clear()


def test_one_request_works_it_out_others_wait():
    _reset()
    n = []

    def slow():
        n.append(1)
        time.sleep(0.2)
        return {"v": len(n)}

    got = []
    ts = [threading.Thread(target=lambda: got.append(C.cached(("a",), slow, keep=("b",)))) for _ in range(5)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(n) == 1 and all(g == {"v": 1} for g in got)


def test_soft_change_answers_old_list_and_works_out_new_one_behind():
    _reset()
    C.cached(("a", 1), lambda: {"v": 1}, keep=("b",))
    started = threading.Event()

    def slow():
        started.set()
        time.sleep(0.2)
        return {"v": 2}

    t0 = time.time()
    assert C.cached(("a", 2), slow, keep=("b",)) == {"v": 1}
    assert time.time() - t0 < 0.1
    assert started.wait(2)
    for _ in range(50):
        if C._kept.key == (("a", 2), ("b",)):
            break
        time.sleep(0.05)
    assert C.cached(("a", 2), slow, keep=("b",)) == {"v": 2}


def test_hard_change_waits_for_the_new_list():
    _reset()
    C.cached(("a", 1), lambda: {"v": 1}, keep=("b",))
    assert C.cached(("a", 2), lambda: {"v": 3}, keep=("c",)) == {"v": 3}


def test_slow_work_answers_still_working_and_keeps_going(monkeypatch):
    import pytest

    from worldmodel_api import busy

    _reset()
    gate = threading.Event()

    def slow():
        gate.wait(5)
        return {"v": 9}

    t0 = time.time()
    with pytest.raises(busy.StillWorking):
        C._kept.get((("x",), ("k",)), slow, wait=0.2)
    assert time.time() - t0 < 1
    gate.set()
    assert C.cached(("x",), slow, keep=("k",)) == {"v": 9}


def test_error_reaches_the_waiting_request_and_next_one_tries_again():
    import pytest

    _reset()
    tries = []

    def bad():
        tries.append(1)
        if len(tries) == 1:
            raise ValueError("boom")
        return {"v": 1}

    with pytest.raises(ValueError):
        C.cached(("e",), bad, keep=("k",))
    assert C.cached(("e",), bad, keep=("k",)) == {"v": 1}


def test_port_table_read_once_for_many_ports():
    from datetime import date

    from worldmodel_api import more_forecasts as MF

    MF._port_kept.clear()
    asked = []

    def q(sql, params=None):
        asked.append(sql)
        return [{"p": "port1", "e": "NZL", "w": date(date.today().year, 1, 5), "r": 1.0, "n": 10.0},
                {"p": "port2", "e": "AUS", "w": date(date.today().year, 1, 5), "r": 0.5, "n": 10.0}]

    a = MF.port_actuals(q, "calls|port1|One")
    b = MF.port_actuals(q, "calls|port2|Two")
    assert len(asked) == 1
    assert a == {("NZL", f"{date.today().year}-01-05"): 100.0} and round(b[("AUS", f"{date.today().year}-01-05")]) == 50
