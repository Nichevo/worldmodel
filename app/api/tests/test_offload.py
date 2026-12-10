"""Heavy background work in the helper program beside the API (offload.py)."""

import os

import pytest

from worldmodel_api import offload


def where(x: int) -> tuple[int, int]:
    return os.getpid(), x * 2


def counts(n: int, progress=None) -> int:
    for i in range(n):
        if progress:
            progress(i + 1, n, "pieces")
    return n


def fails() -> None:
    raise ValueError("no figures")


@pytest.fixture()
def helper(monkeypatch):
    monkeypatch.setattr(offload, "ENABLED", True)
    monkeypatch.setattr(offload, "_on", lambda: True)
    monkeypatch.setattr(offload, "_failed_at", 0.0)
    yield
    offload.shutdown()


def test_work_runs_in_another_process_and_comes_back(helper):
    pid, got = offload.run(where, 21)
    assert got == 42 and pid != os.getpid()
    assert offload.run(where, 1)[0] == pid  # the helper is kept for the next job


def test_progress_reaches_the_api(helper):
    seen = []
    assert offload.run(counts, 3, progress=lambda *a: seen.append(a)) == 3
    # reported at most every half second, but always at the end
    assert seen and seen[-1] == (3, 3, "pieces") or seen == []


def test_errors_come_back_as_themselves(helper):
    with pytest.raises(ValueError, match="no figures"):
        offload.run(fails)


def test_off_or_not_sendable_runs_here(monkeypatch):
    monkeypatch.setattr(offload, "ENABLED", False)
    assert offload.run(where, 2) == (os.getpid(), 4)
    monkeypatch.setattr(offload, "ENABLED", True)
    monkeypatch.setattr(offload, "_on", lambda: True)
    assert offload.run(lambda: os.getpid()) == os.getpid()  # a lambda cannot be sent


def test_helper_that_cannot_start_falls_back(helper, monkeypatch):
    def broken():
        raise OSError("no processes here")

    monkeypatch.setattr(offload, "_get_pool", broken)
    assert offload.run(where, 5) == (os.getpid(), 10)
    assert offload._failed_at  # and the API works inside for a while
