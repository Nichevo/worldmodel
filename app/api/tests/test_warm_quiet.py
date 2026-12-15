"""The warm-up after a build waits for a quiet moment, and big map layers stay read (15 Dec 2026 socket hang ups)."""

from __future__ import annotations

import asyncio
import time

import pytest
from worldmodel_api import layerwin, warmup


@pytest.fixture(autouse=True)
def _quiet_after():
    yield
    warmup._last = 0.0  # so a later test's warm-up does not wait for these calls


def _call(scope_client: str, headers=None):
    seen = {}

    async def inner(scope, receive, send):
        seen["busy_inside"] = warmup.busy()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        seen["busy_after_start"] = warmup.busy()
        await send({"type": "http.response.body", "body": b"{}"})

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(_msg):
        return None

    scope = {"type": "http", "path": "/api/v1/economy/links/TCD", "method": "GET", "client": (scope_client, 1),
             "headers": headers or []}
    asyncio.run(warmup.Visitors(inner)(scope, receive, send))
    return seen


def test_a_call_counts_as_busy_until_its_answer_starts():
    seen = _call("127.0.0.1")
    assert seen == {"busy_inside": 1, "busy_after_start": 0}
    assert warmup.busy() == 0


def test_the_warm_ups_own_calls_and_sweeps_are_not_counted():
    assert _call("testclient")["busy_inside"] == 0
    assert _call("127.0.0.1", [(b"x-speed-sweep", b"1")])["busy_inside"] == 0


def test_wait_quiet_waits_after_a_call_and_gives_up_in_time():
    _call("127.0.0.1")
    t = time.monotonic()
    waited = warmup.wait_quiet(quiet=0.8, longest=5)
    assert 0.3 <= waited < 3 and time.monotonic() - t < 3
    with warmup._busy_lock:
        warmup._busy += 1  # a call still being worked on
    try:
        assert warmup.wait_quiet(quiet=0.1, longest=1.0) >= 1.0
    finally:
        with warmup._busy_lock:
            warmup._busy -= 1


def test_every_big_layer_stays_read_after_the_warm_up(monkeypatch):
    reads: list[str] = []

    def fake_read(_q, layer_id):
        reads.append(layer_id)
        return {"layer": layer_id}

    monkeypatch.setattr(layerwin, "_read", fake_read)
    monkeypatch.setattr(layerwin, "_kept", type(layerwin._kept)())
    names = [f"layer{i}" for i in range(11)]  # as many big layers as on 15 Dec 2026
    for n in names:
        layerwin.load(None, "b1", n)
    for n in names:  # the map then asks again: nothing is read twice
        layerwin.load(None, "b1", n)
    assert reads == names
