"""The front door (front.py): which calls the readers answer, how a call is passed on, and real processes behind it."""

import asyncio
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import httpx
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, front, main, procs, userdata
from worldmodel_api.warehouse import SAMPLE
from worldmodel_contract import local

GETS = {r.path.removeprefix(front.API) for r in core.api.routes if "GET" in (getattr(r, "methods", None) or ())}
WIN = sys.platform == "win32"
LISTED = front.reader_routes()
# What to ask each listed call: enough to run its code on the sample warehouse.
FILL = {"entity_id": "NZL", "entity": "NZL", "country": "USA", "parent": "USA", "indicator_id": "pop_total", "figure": "growth", "crop": "wheat",
        "price_id": "oil_brent", "power_id": "roman_empire", "osm_id": "1", "key:path": "x/1", "layer": "rivers", "layer_id": "hospitals",
        "feature_id": "1", "ident": "1", "kind": "steel", "city_id": "akl", "set_id": "nothing", "look": "relief", "z": "2", "x": "1", "y": "1",
        "period": "1991-2020", "scenario": "x"}
ASK = {"q": "zealand", "indicator": "pop_total", "indicators": "pop_total,gdp_usd", "entities": "NZL,AUS", "entity": "NZL", "year": "1900",
       "bbox": "165,-48,179,-34", "lat": "-41.3", "lon": "174.8", "west": "165", "south": "-48", "east": "179", "north": "-34", "src": "gibs:x",
       "a": "NZL", "b": "AUS", "x": "gdp_per_capita_usd", "y": "tfr", "account": "income", "start": "1900", "month": "2020-07", "ids": "NZL", "box": "165,-48,179,-34", "crop": "wheat", "item": "wheat"}


# ------------------------------------------------------------------ the list
def test_every_listed_call_is_a_read_that_exists():
    assert len(LISTED) == len(set(LISTED))
    assert not set(LISTED) - GETS


def test_nothing_else_reaches_a_reader():
    """Every call not on the list, writes above all, stays with the keeper even where a listed path looks like it."""
    for r in core.api.routes:
        path = re.sub(r"\{[^}]+\}", "x1", r.path)
        for method in r.methods:
            want = method == "GET" and r.path.removeprefix(front.API) in LISTED
            assert front.for_readers(method, path) == want, f"{method} {r.path}"
    assert not front.for_readers("GET", "/api/public/v1/series") and not front.for_readers("GET", "/health")


def test_live_calls_and_your_own_files_stay_with_the_keeper():
    kept = ("/live/", "/refresh", "/jobs", "/todo", "/settings", "/keys", "/speed", "/predictions", "/news", "/ai", "/storage-check", "/spot/scans")
    assert not [r for r in LISTED if r.startswith(kept)]


def test_listed_calls_run_in_a_reader_and_leave_nothing_behind(tmp_path, monkeypatch):
    """Each one asked as a reader would be: none answers "keeper only", breaks, writes a file of yours or leaves a thread running."""
    user = tmp_path / "user"
    user.mkdir()
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(user))
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_PROCESS", "reader-1")
    monkeypatch.setattr(httpx.Client, "send", _no_network)
    before = {t.ident for t in threading.enumerate()}
    client, bad = TestClient(main.app, raise_server_exceptions=False), []
    routes = {r.path.removeprefix(front.API): r for r in core.api.routes if "GET" in r.methods}
    for route in LISTED:
        if route == "/watch/pic/{z}/{x}/{y}":  # needs a real picture's name, and then the network
            continue
        path = re.sub(r"\{([^}]+)\}", lambda m: FILL[m[1]], route)
        params = {p.alias: ASK[p.alias] for p in routes[route].dependant.query_params if p.alias in ASK}
        r = client.get(front.API + path, params=params)
        unasked = r.status_code == 422 and isinstance(r.json()["detail"], list)  # an input missing here, so its code never ran
        if unasked or r.status_code == 421 or r.status_code >= 500 and r.status_code != 503:
            bad.append((route, r.status_code, r.text[:200]))
    assert not bad, "\n".join(map(str, bad))
    assert not [p for p in user.rglob("*") if p.is_file()]
    end = time.monotonic() + 10
    while (left := [t.name for t in threading.enumerate() if t.ident not in before and t.name != "asyncio_0"
                    and not t.name.startswith(("AnyIO", "asyncio-portal", "ThreadPool"))]) and time.monotonic() < end:
        time.sleep(0.1)
    assert not left


_real_send = httpx.Client.send


def _no_network(self, request, **kw):
    if request.url.host == "testserver":
        return _real_send(self, request, **kw)
    raise httpx.ConnectError("no network in this test")


def test_a_reader_will_not_save_your_files(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_PROCESS", "reader-1")
    with pytest.raises(procs.KeeperOnly):
        userdata._write_json("notes.json", {})
    r = TestClient(main.app, raise_server_exceptions=False).put("/api/v1/settings", json={"text_size": "large"})
    assert r.status_code == 421 and not (tmp_path / "settings.json").exists()


def test_a_reader_follows_the_keepers_file(tmp_path):
    p, state = tmp_path / "index.json", {"index": None}
    p.write_text("1")
    procs.follow(state, p)
    state["index"] = {"old": 1}
    procs.follow(state, p)
    assert state["index"]  # looked at a moment ago
    state["looked"] -= procs.FOLLOW_S
    procs.follow(state, p)
    assert state["index"]  # the same file
    p.write_text("22")
    os.utime(p, ns=(1, 1))
    state["looked"] -= procs.FOLLOW_S
    procs.follow(state, p)
    assert state["index"] is None


def test_a_key_saved_by_the_keeper_reaches_a_reader(monkeypatch):
    kept = {"A_KEY": "1", "B_KEY": "2"}
    monkeypatch.setattr(core, "_keys", kept, raising=False)
    monkeypatch.setattr(core, "_saved_keys", lambda: {"B_KEY": "3", "C_KEY": "4"})
    monkeypatch.setenv("A_KEY", "1")
    monkeypatch.setenv("B_KEY", "2")
    monkeypatch.setenv("C_KEY", "")
    core._follow_keys()
    assert "A_KEY" not in os.environ and os.environ["B_KEY"] == "3" and os.environ["C_KEY"] == "4"


# ------------------------------------------------------------------ the door, with pretend processes
class Wire:
    """Stands in for the processes: answers by port with whatever the test says."""

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    async def handle_async_request(self, request):
        self.asked.append(request)
        got = self.answer(request)
        if isinstance(got, Exception):
            raise got
        return got

    async def aclose(self):
        pass


def door(answer, readers=3) -> front.Door:
    house = front.House(readers, say=lambda text: None)
    for i, c in enumerate(house.all):
        c.port, c.up = 9000 + i, True
    d = front.Door(house)
    d.wire = Wire(answer)
    return d


def ask(d: front.Door, method="GET", path="/api/v1/entities", headers=None, body=None, client="127.0.0.1"):
    async def go():
        t = httpx.ASGITransport(app=d, client=(client, 5000))
        async with httpx.AsyncClient(transport=t, base_url="http://localhost:8000") as c:
            return await c.request(method, path, headers=headers, content=body)
    return asyncio.run(go())


def ok(request):
    return httpx.Response(200, json={"port": request.url.port})


def test_reads_go_to_a_reader_and_the_rest_to_the_keeper():
    d = door(ok)
    assert ask(d).json()["port"] in (9001, 9002, 9003)
    assert ask(d, path="/api/v1/settings").json()["port"] == 9000
    assert ask(d, "PUT", "/api/v1/entities", body=b"{}").json()["port"] == 9000
    assert d.wire.asked[-1].headers["content-length"] == "2"
    assert all(c.now == 0 for c in d.house.all) and d.house.keeper.calls == 2


def test_the_address_is_passed_on_as_it_came():
    d = door(ok)
    ask(d, path="/api/v1/search?q=c%C3%B4te%20d%27ivoire&limit=5")
    assert d.wire.asked[-1].url.raw_path == b"/api/v1/search?q=c%C3%B4te%20d%27ivoire&limit=5"
    ask(d, path="/api/v1/long/shape/a%2Fb")
    assert d.wire.asked[-1].url.raw_path == b"/api/v1/long/shape/a%2Fb"


def test_a_page_keeps_to_one_reader_until_it_is_clearly_busier(monkeypatch):
    d = door(ok)
    monkeypatch.setattr(d, "same_page", lambda: True)
    page = {"referer": "http://localhost:3030/country/NZL?tab=2"}
    ports = {ask(d, headers=page).json()["port"] for _ in range(6)}
    assert len(ports) == 1
    d.house.all[ports.pop() - 9000].now = front.SPILL
    assert ask(d, headers=page).json()["port"] not in ports
    monkeypatch.setattr(d, "same_page", lambda: False)
    d = door(ok)
    monkeypatch.setattr(d, "same_page", lambda: False)
    assert len({ask(d, headers=page).json()["port"] for _ in range(6)}) == 3


def test_look_inside_runs_where_asked():
    d = door(ok)
    assert ask(d, "POST", "/api/v1/speed/inside?process=reader-2", body=b"{}").json()["port"] == 9002
    assert ask(d, "POST", "/api/v1/speed/inside", body=b"{}").json()["port"] == 9000
    assert ask(d, headers={"x-worldmodel-process": "reader-3"}).json()["port"] == 9003
    assert ask(d, "POST", "/api/v1/notes?process=reader-2", body=b"{}").json()["port"] == 9000


@pytest.mark.parametrize("trouble", [httpx.ConnectError("gone"), httpx.ReadError("cut"), httpx.Response(421)])
def test_a_reader_that_cannot_answer_leaves_it_to_the_keeper(trouble):
    d = door(lambda r: ok(r) if r.url.port == 9000 else trouble)
    r = ask(d)
    assert r.status_code == 200 and r.json()["port"] == 9000 and len(d.wire.asked) == 2


def test_no_keeper_says_come_back_soon():
    d = door(lambda r: httpx.ConnectError("gone"))
    for method, path in (("GET", "/api/v1/entities"), ("GET", "/api/v1/settings"), ("POST", "/api/v1/notes")):
        r = ask(d, method, path, body=b"{}" if method == "POST" else None)
        assert r.status_code == 503 and r.json()["working"] and r.headers["retry-after"]
    n = len([q for q in d.wire.asked if q.method == "POST"])
    assert n == 1  # a change is never sent twice


@pytest.mark.parametrize(("client", "sent", "local_"), [
    ("127.0.0.1", None, True), ("127.0.0.1", "127.0.0.1", True),
    ("127.0.0.1", "192.168.1.20", False),  # the web app, passing on another computer's call
    ("192.168.1.20", None, False), ("192.168.1.20", "127.0.0.1", False), ("192.168.1.20", "testclient", False)])
def test_another_computer_is_never_taken_for_this_one(client, sent, local_, monkeypatch):
    """The processes see every call come from this PC; what the door adds must still tell the others apart."""
    from fastapi import Request
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    from worldmodel_api import public

    d, seen = door(ok), []
    ask(d, client=client, headers={"x-forwarded-for": sent} if sent else None)

    async def inner(scope, receive, send):
        seen.append(public.is_local(Request(scope)))

    scope = {"type": "http", "scheme": "http", "client": ("127.0.0.1", 1), "headers": [(k.lower(), v) for k, v in d.wire.asked[0].headers.raw]}
    asyncio.run(ProxyHeadersMiddleware(inner)(scope, None, None))
    assert seen == [local_]


class Drip(httpx.AsyncByteStream):
    """An answer that never ends, as the live streams are."""

    def __init__(self):
        self.closed = False

    async def __aiter__(self):
        while True:
            yield b"data: 1\n\n"
            await asyncio.sleep(0.01)

    async def aclose(self):
        self.closed = True


def test_a_stream_comes_as_it_is_made_and_stops_when_you_leave():
    drip = Drip()
    d = door(lambda r: httpx.Response(200, stream=drip, headers={"content-type": "text/event-stream"}))
    got = []

    async def go():
        left = asyncio.Event()
        asked = [{"type": "http.request", "body": b"", "more_body": False}]

        async def receive():
            if asked:
                return asked.pop()
            await left.wait()
            return {"type": "http.disconnect"}

        async def send(msg):
            got.append(msg)
            if len(got) == 5:
                left.set()

        scope = {"type": "http", "method": "GET", "path": "/api/v1/live/stream", "query_string": b"", "headers": [], "client": ("127.0.0.1", 1)}
        await asyncio.wait_for(d(scope, receive, send), 5)

    asyncio.run(go())
    assert got[0]["status"] == 200 and got[1]["body"] == b"data: 1\n\n"
    assert drip.closed and d.house.keeper.now == 0


def test_an_answer_cut_short_is_not_passed_off_as_whole():
    class Cut(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"half"
            raise httpx.ReadError("gone")

    d = door(lambda r: httpx.Response(200, stream=Cut()))
    with pytest.raises(ConnectionResetError):
        ask(d)


def test_how_many_readers(monkeypatch):
    monkeypatch.delenv("WORLDMODEL_READERS", raising=False)
    for saved, want in ((3, 3), (0, 0), (99, 6)):
        monkeypatch.setattr(local, "load_settings", lambda saved=saved: local.clean_settings({"api_readers": saved}))
        assert front.readers_wanted() == want


# ------------------------------------------------------------------ the whole thing
def _get(port, path, **headers):
    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers), timeout=30) as r:
        return json.loads(r.read()), r.headers


def _until(what, seconds=90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if got := what():
                return got
        except OSError:  # not listening yet, or a 503 while the keeper starts
            pass
        time.sleep(0.2)
    raise AssertionError("waited too long")


def _running(pid: int) -> bool:
    if WIN:  # os.kill(pid, 0) would send it Ctrl+C there
        return procs.parent_alive(pid)(0)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def test_real_processes_start_heal_and_stop_together(tmp_path):
    (tmp_path / "user").mkdir()
    port = front._free_port()
    # the keeper does no background work here either: this is about the processes, and a test must not call outside
    env = {**os.environ, "WORLDMODEL_HOME": str(tmp_path), "WORLDMODEL_WAREHOUSE": str(SAMPLE), "WORLDMODEL_API_PORT": str(port),
           "WORLDMODEL_READERS": "2", "WORLDMODEL_BACKGROUND": "0"}
    for k in ("WORLDMODEL_USER_DIR", "WORLDMODEL_PROCESS", "WORLDMODEL_API_HOST"):
        env.pop(k, None)
    log = (tmp_path / "log").open("w")
    proc = subprocess.Popen([sys.executable, "-P", "-m", "worldmodel_api.front"], env=env, stdout=log, stderr=log,
                            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WIN else 0)
    pids = []
    try:
        def rows():
            got = _get(port, "/api/v1/speed/processes")[0]["processes"]
            return got if all(p["up"] for p in got) else None

        first = {p["process"]: p["pid"] for p in _until(rows)}
        assert list(first) == ["keeper", "reader-1", "reader-2"] and len(set(first.values())) == 3
        assert 'desc="reader-' in _get(port, "/api/v1/entities")[1]["server-timing"]
        assert 'desc="keeper"' in _get(port, "/api/v1/settings")[1]["server-timing"]
        with pytest.raises(urllib.error.HTTPError) as no:
            _get(port, "/api/v1/entities/NOWHERE/profile")
        assert no.value.code == 404

        os.kill(first["reader-1"], signal.SIGTERM if WIN else signal.SIGKILL)  # ended at once, on both
        for _ in range(5):  # its calls are answered all the same
            assert len(_get(port, "/api/v1/entities")[0])
        after = _until(lambda: (r := rows()) and {p["process"]: p for p in r}["reader-1"]["pid"] != first["reader-1"] and r)
        pids = [p["pid"] for p in after]
        assert {p["process"]: p["restarts"] for p in after} == {"keeper": 0, "reader-1": 1, "reader-2": 0}

        proc.send_signal(signal.CTRL_BREAK_EVENT if WIN else signal.SIGINT)  # a test cannot send Ctrl+C on Windows
        code = proc.wait(30)
        assert WIN or code == 0
        assert not [p for p in pids if _running(p)]
    finally:
        proc.kill()
        proc.wait(20)
        log.close()
    said = (tmp_path / "log").read_text()
    assert "Reader 1 stopped" in said and "/speed/process" not in said and "Traceback" not in said


def test_a_process_ends_when_the_door_is_gone():
    door_ = subprocess.Popen([sys.executable, "-c", "import subprocess,sys,time\n"
                              "p=subprocess.Popen([sys.executable,'-c','''\nimport os\nfrom worldmodel_api import procs\n"
                              "alive=procs.parent_alive(os.getppid())\nassert alive(0.3)\nprint(\"watching\",flush=True)\n"
                              "while alive(1): pass\nprint(\"ended\",flush=True)\n'''])\ntime.sleep(60)"], stdout=subprocess.PIPE, text=True)
    assert door_.stdout.readline() == "watching\n"
    door_.kill()
    door_.wait(10)
    assert door_.stdout.readline() == "ended\n"
