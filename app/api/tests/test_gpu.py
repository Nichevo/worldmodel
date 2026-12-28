"""Another program (such as Forge) pausing the local AI with a file (gpu.py, docs/gpu-pause.md)."""

import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import ai, gpu, main, spotting
from worldmodel_api import core
from worldmodel_api.warehouse import SAMPLE, Warehouse
from test_spotting import FakeModel, land_fetch, make_scan

CALLS: list[dict] = []


@pytest.fixture()
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_GPU_DIR", str(tmp_path / "gpu"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    monkeypatch.setattr(gpu, "CHECK_EVERY", 0.0)
    CALLS.clear()
    gpu.GUARD.used.clear()  # models other tests in this process asked for
    from worldmodel_api import slim, warehouse

    slim.state.update(slim=False, since=None, last=None)
    yield gpu.folder()
    gpu.GUARD.stop()
    slim.state.update(slim=False, since=None, last=None)
    warehouse.MEMORY_LIMIT = None


def pause(folder, **fields):
    (folder / gpu.PAUSE).write_text(json.dumps(fields) if fields else "", encoding="utf-8")


def ollama(lines_then=None):
    """A fake Ollama; lines_then(i) runs before streamed piece i (to pause part-way)."""
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        CALLS.append({"url": str(request.url), "body": body})
        if str(request.url).endswith("/api/chat"):
            pieces = [{"message": {"content": "one "}, "done": False}, {"message": {"content": "two "}, "done": False},
                      {"message": {"content": "three"}, "done": False}, {"message": {"content": ""}, "done": True, "eval_count": 3}]

            def stream():
                for i, p in enumerate(pieces):
                    if lines_then:
                        lines_then(i)
                    yield (json.dumps(p) + "\n").encode()
            return httpx.Response(200, content=stream())
        if str(request.url).endswith("/api/tags"):
            return httpx.Response(200, json={"models": [{"name": "m:8b", "size": 5e9}]})
        if str(request.url).endswith("/api/show"):
            return httpx.Response(200, json={"capabilities": ["completion"]})
        if str(request.url).endswith("/api/version"):
            return httpx.Response(200, json={"version": "0.12.0"})
        return httpx.Response(200, json={"done": True})
    return lambda timeout=30: httpx.Client(transport=httpx.MockTransport(handler))


def test_pause_file_forms(folder):
    assert gpu.pause_info() == {"paused": False, "expired": False}
    pause(folder)  # empty file: a pause with the defaults
    p = gpu.pause_info()
    assert p["paused"] and p["by"] == "another program" and p["now"] and p["unload"]
    (folder / gpu.PAUSE).write_text("not json{", encoding="utf-8")
    assert gpu.paused()
    (folder / gpu.PAUSE).write_bytes(b"\xef\xbb\xbf" + json.dumps({"by": "Forge", "reason": "Render job"}).encode())
    p = gpu.pause_info()
    assert p["by"] == "Forge" and p["reason"] == "Render job"
    assert "Forge is using the graphics card (Render job)" in gpu.words(p)
    pause(folder, by="Forge", until=(time.time() - 5) * 1000)  # epoch milliseconds, passed
    p = gpu.pause_info()
    assert not p["paused"] and p["expired"]
    pause(folder, by="Forge", until="2999-01-01T00:00:00Z", now=False, unload=False)
    p = gpu.pause_info()
    assert p["paused"] and not p["now"] and not p["unload"]


def test_setting_off_ignores_the_file(folder, monkeypatch):
    from worldmodel_contract import local

    pause(folder, by="Forge")
    real = local.load_settings
    monkeypatch.setattr(local, "load_settings", lambda *a, **k: {**real(), "ai_gpu_pause": False})
    p = gpu.pause_info()
    assert not p["paused"] and p["ignored"]


def test_chat_refused_while_paused(folder, monkeypatch):
    monkeypatch.setattr(ai, "_client", ollama())
    assert ai.chat({}, {"model": "m:8b", "messages": []})["message"]["content"] == "one two three"
    assert CALLS[-1]["body"]["stream"] is True
    pause(folder, by="Forge", reason="Render job")
    CALLS.clear()
    with pytest.raises(gpu.Paused, match="Forge is using the graphics card"):
        ai.chat({}, {"model": "m:8b", "messages": []})
    assert CALLS == []  # Ollama was not asked
    # a web search query falls back to the question itself
    assert ai.write_query("Why is fertility falling?", "m:8b", {"ai_temperature": 0.3, "ai_context_tokens": 4096}) \
        == "Why is fertility falling?"


def test_running_call_stops_part_way(folder, monkeypatch):
    monkeypatch.setattr(ai, "_client", ollama(lambda i: i == 1 and pause(folder, by="Forge")))
    with pytest.raises(gpu.Paused):
        ai.chat({}, {"model": "m:8b", "messages": []})
    assert gpu.GUARD.busy() == 0


def test_now_false_lets_the_running_call_finish(folder, monkeypatch):
    monkeypatch.setattr(ai, "_client", ollama(lambda i: i == 1 and pause(folder, by="Forge", now=False)))
    assert ai.chat({}, {"model": "m:8b", "messages": []})["message"]["content"] == "one two three"


def test_ask_says_why(folder, monkeypatch):
    monkeypatch.setattr(ai, "_client", ollama())
    core.warehouse = Warehouse(str(SAMPLE))
    pause(folder, by="Forge", reason="Render job")
    client = TestClient(main.app)
    with client.stream("POST", "/api/v1/ai/ask", json={"question": "hi", "model": "m:8b"}) as r:
        events = [json.loads(line) for line in r.iter_lines() if line]
    err = [e for e in events if e["type"] == "error"]
    assert err and "Forge is using the graphics card (Render job)" in err[0]["message"]
    st = client.get("/api/v1/ai/status").json()
    assert st["gpu"]["paused"] and st["gpu"]["by"] == "Forge" and st["gpu"]["pause_file"].endswith("gpu-pause.json")
    g = client.get("/api/v1/gpu").json()
    assert g["paused"] and g["folder"] == str(folder)


def test_state_file_and_unload(folder, monkeypatch):
    monkeypatch.setattr(ai, "_client", ollama())
    gpu.GUARD.start(every=3600)  # ticks by hand below
    st = json.loads((folder / gpu.STATE).read_text(encoding="utf-8"))
    assert st["app"] == "worldmodel" and st["v"] == 1 and st["busy"] is False and st["paused"] is False and st["ts"]
    seen = {}

    def mid(i):
        if i == 1:
            seen.update(json.loads((folder / gpu.STATE).read_text(encoding="utf-8")))
    monkeypatch.setattr(ai, "_client", ollama(mid))
    ai.chat({}, {"model": "m:8b", "messages": []})
    assert seen["busy"] is True and seen["model"] == "m:8b" and seen["provider"] == "ollama" and seen["busySince"]
    CALLS.clear()
    pause(folder, by="Forge")
    gpu.GUARD.tick()
    st = json.loads((folder / gpu.STATE).read_text(encoding="utf-8"))
    assert st["paused"] and st["pausedBy"] == "Forge" and not st["busy"] and st["pausedSince"]
    assert [c["body"] for c in CALLS if c["url"].endswith("/api/generate")] == [{"model": "m:8b", "keep_alive": 0}]
    pause(folder, by="Forge", until=time.time() - 1)
    gpu.GUARD.tick()
    st = json.loads((folder / gpu.STATE).read_text(encoding="utf-8"))
    assert not st["paused"] and st["pauseFileExpired"]


def test_tick_cuts_running_calls(folder, monkeypatch):
    monkeypatch.setattr(gpu, "CHECK_EVERY", 3600.0)  # only the watcher's tick can stop it

    def mid(i):
        if i == 1:
            pause(folder, by="Forge")
            gpu.GUARD.tick()
    monkeypatch.setattr(ai, "_client", ollama(mid))
    with pytest.raises(gpu.Paused):
        ai.chat({}, {"model": "m:8b", "messages": []})


def test_scan_waits_and_carries_on(folder, monkeypatch, tmp_path):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    m = make_scan(monkeypatch, tmp_path, [[13, 8000, 5000], [13, 8001, 5000]])
    meta = spotting._meta(m["id"])
    meta["state"] = "running"
    spotting._write(spotting._meta_path(m["id"]), meta)
    seen_waiting = []
    model = FakeModel({"seen": []})
    first = {"done": False}

    def looker(*a):
        if not first["done"]:  # the first square: another program takes the GPU part-way
            first["done"] = True
            pause(folder, by="Forge")
            threading.Timer(0.3, lambda: (folder / gpu.PAUSE).unlink()).start()
            raise gpu.Paused()
        return model(*a)

    real_wait = gpu.wait

    def wait(still, every=2.0):
        seen_waiting.append(spotting._meta(m["id"]).get("waiting"))
        return real_wait(still, every=0.05)
    monkeypatch.setattr(gpu, "wait", wait)
    done = spotting.run_scan(m["id"], fetch=land_fetch, settings={}, looker=looker)
    assert done["state"] == "done" and done["done"] == 2 and done["errors"] == 0
    assert len(model.calls) == 2  # the first square was looked at again after the pause
    assert seen_waiting and "Forge" in seen_waiting[0]
    assert "waiting" not in spotting._meta(m["id"])


def test_forecast_job_stops_with_the_reason(folder, monkeypatch):
    from worldmodel_api import ai_forecast as AF

    monkeypatch.setattr(ai, "_client", ollama())
    pause(folder, by="Forge", reason="Render job")
    with pytest.raises(gpu.Paused):
        AF._chat("m:8b", {"ai_temperature": 0.3, "ai_context_tokens": 4096}, "sys", "user", {"type": "object"})


# ----------------------------------------------------------------------------- less memory while paused (slim.py)
def _db_limit() -> str:
    cur = core.warehouse.cursor()
    try:
        return cur.execute("SELECT current_setting('memory_limit')").fetchone()[0]
    finally:
        cur.close()


def test_pause_uses_less_memory_and_gives_it_back(folder, monkeypatch):
    from worldmodel_api import layerwin, offload, prebuilt, slim

    monkeypatch.setattr(ai, "_client", ollama())
    core.warehouse = Warehouse(str(SAMPLE))
    normal = _db_limit()
    layerwin._kept[("b", "quakes")] = {"x": 1}
    prebuilt._mem["pressures"] = ("b", {"big": 1})
    stopped = []
    monkeypatch.setattr(offload, "release_idle", lambda: stopped.append(1) or True)
    gpu.GUARD.start(every=3600)
    pause(folder, by="Forge")
    gpu.GUARD.tick()
    assert slim.state["slim"] and stopped and not layerwin._kept and "pressures" not in prebuilt._mem
    assert _db_limit() != normal and _db_limit().startswith(("953", "1.0", "1000"))  # DuckDB writes 1GB its own way
    st = json.loads((folder / gpu.STATE).read_text(encoding="utf-8"))
    assert st["memorySlim"] is True
    assert gpu.status()["memory"]["slim"]
    (folder / gpu.PAUSE).unlink()
    gpu.GUARD.tick()
    assert not slim.state["slim"] and _db_limit() == normal
    st = json.loads((folder / gpu.STATE).read_text(encoding="utf-8"))
    assert st["memorySlim"] is False and not st["paused"]


def test_slim_setting_off_keeps_memory(folder, monkeypatch):
    from worldmodel_api import slim
    from worldmodel_contract import local

    real = local.load_settings
    monkeypatch.setattr(local, "load_settings", lambda *a, **k: {**real(), "ai_gpu_pause_slim": False})
    core.warehouse = Warehouse(str(SAMPLE))
    gpu.GUARD.start(every=3600)
    pause(folder, by="Forge")
    gpu.GUARD.tick()
    assert gpu.paused() and not slim.state["slim"]


def test_helper_stops_only_when_idle(monkeypatch):
    from worldmodel_api import offload

    class Pool:
        down = False

        def shutdown(self, wait=True, cancel_futures=False):
            Pool.down = True
    monkeypatch.setattr(offload, "_pool", Pool())
    monkeypatch.setattr(offload, "_running", 1)
    assert offload.release_idle() is False and not Pool.down
    monkeypatch.setattr(offload, "_running", 0)
    assert offload.release_idle() is True and Pool.down and offload._pool is None
    assert offload.release_idle() is False  # none up


def test_front_door_keeps_fewer_readers_while_paused(folder, monkeypatch):
    from worldmodel_api import front
    from worldmodel_contract import local

    house = front.House(3, say=lambda _t: None)
    assert house.readers_now() == 3
    pause(folder, by="Forge")
    assert house.readers_now() == 1
    real = local.load_settings
    monkeypatch.setattr(local, "load_settings", lambda *a, **k: {**real(), "api_readers_paused": 0})
    assert house.readers_now() == 0
    monkeypatch.setattr(local, "load_settings", lambda *a, **k: {**real(), "ai_gpu_pause_slim": False})
    assert house.readers_now() == 3
