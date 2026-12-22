"""Speed tracking (speed.py): the stopwatch, the day's book, reports from the web app, sweeps,
looking inside a call, and the speed budget every call is held to."""

import json
import socket
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from worldmodel_api import core, main, speed
from worldmodel_api.warehouse import SAMPLE, Warehouse


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    (tmp_path / "user").mkdir()
    speed.forget_settings()
    speed.BOOK.clear()
    yield tmp_path
    speed.forget_settings()
    speed.BOOK.clear()


@pytest.fixture()
def client(home):
    core.warehouse = Warehouse(str(SAMPLE))
    return TestClient(main.app)


def _settings(home: Path, **kw) -> None:
    (home / "user" / "settings.json").write_text(json.dumps(kw), encoding="utf-8")
    speed.forget_settings()


def test_calls_are_timed_by_route_with_their_queries(client):
    r = client.get("/api/v1/entities/NZL/profile")
    assert r.status_code == 200
    assert "db;dur=" in r.headers["server-timing"] and "queries=" in r.headers["server-timing"]
    client.get("/api/v1/entities/AUS/profile")
    s = client.get("/api/v1/speed").json()
    row = next(x for x in s["kinds"]["api"] if x["name"] == "/api/v1/entities/{entity_id}/profile")
    assert row["n"] == 2 and row["queries"] >= 1 and row["median_ms"] > 0


def test_the_same_query_again_is_counted_and_named():
    c = speed.Call()
    for _ in range(30):
        c.note("SELECT *  FROM ports\n WHERE port_id = ?", 2.0)
    c.note("SELECT 1", 1.0)
    n, sql, ms = c.most_repeated()
    assert n == 30 and sql == "SELECT * FROM ports WHERE port_id = ?" and ms == 60.0
    st = speed._Stat()
    st.add(9000, queries=31, q_ms=8000, rep=30, rep_sql=sql)
    assert speed.why("api", "/api/v1/x", st, 9000).startswith("Runs the same warehouse query 30 times")


def test_book_is_written_and_read_back(home):
    speed.BOOK.add("api", "/api/v1/x", 120.0, queries=3)
    speed.BOOK.write()
    day = list((home / "reports" / "speed").glob("????-??-??.json"))
    assert len(day) == 1
    speed.BOOK.clear()  # as after a restart: today's file is read again
    speed.BOOK.add("api", "/api/v1/x", 80.0, queries=1)
    s = speed.summary(7)
    row = s["kinds"]["api"][0]
    assert row["n"] == 2 and row["max_ms"] == 120.0


def test_pages_and_layers_from_the_web_app(client):
    got = client.post("/api/v1/speed/report", content=json.dumps({
        "pages": [{"path": "/scorecard", "ms": 7300, "calls": 12, "bytes": 1000, "slowest": {"url": "/api/v1/scorecard", "ms": 6000}},
                  {"path": "not a page", "ms": 5}],
        "layers": [{"id": "fires", "ms": 6400, "data_ms": 5000, "features": 1200, "ok": True}]}),
        headers={"content-type": "text/plain"}).json()
    assert got == {"on": True, "took": 2}
    s = client.get("/api/v1/speed").json()
    assert s["kinds"]["page"][0]["why"] == "Waits on /api/v1/scorecard (6.0 s)"
    assert s["kinds"]["layer"][0]["why"].startswith("Waits on its data")
    assert s["kinds"]["page"][0]["slow"] == 1  # over the 5 s default


def test_switched_off_records_nothing(client, home):
    _settings(home, speed_record=False)
    r = client.get("/api/v1/meta")
    assert "server-timing" not in r.headers
    assert client.post("/api/v1/speed/report", json={"pages": [{"path": "/", "ms": 1}]}).json() == {"on": False}
    assert client.get("/api/v1/speed").json()["kinds"]["api"] == []


def test_queries_not_counted_when_that_is_off(client, home):
    _settings(home, speed_queries=False)
    r = client.get("/api/v1/entities/NZL/profile")
    assert "queries=" not in r.headers["server-timing"]
    row = next(x for x in client.get("/api/v1/speed").json()["kinds"]["api"] if "profile" in x["name"])
    assert row["queries"] == 0


def test_look_inside_names_queries_and_functions(client, home):
    d = client.post("/api/v1/speed/inside", json={"path": "/api/v1/scorecard"}).json()
    assert d["status"] == 200 and d["queries"] >= 1 and d["verdict"]
    assert any("Python work" in p["what"] for p in d["parts"])
    assert any(f["fn"].startswith("api.") for f in d["functions"])
    assert Path(d["saved"]).is_file() and Path(d["saved"]).parent == home / "reports" / "speed"
    assert client.post("/api/v1/speed/inside", json={"path": ""}).status_code == 400


def test_sweep_is_kept_and_compared(client, home, monkeypatch):
    monkeypatch.setattr(speed, "sweep_paths", lambda app: ["/api/v1/meta", "/api/v1/scorecard"])
    a = speed.run_sweep(main.app, sid="20261201-000000")
    assert {r["name"] for r in a["rows"]} == {"/api/v1/meta", "/api/v1/scorecard"}
    assert all(r["status"] == 200 and r["queries"] is not None for r in a["rows"])
    client.post("/api/v1/speed/sweep/20261201-000000/add", json={"rows": [{"kind": "page", "name": "/scorecard", "ms": 900}]})
    b = {"id": "20261202-000000", "at": "x", "how": "api", "rows": [{"kind": "page", "name": "/scorecard", "ms": 4000}]}
    speed._save_sweep(b)
    got = client.get("/api/v1/speed/sweeps").json()["sweeps"]
    assert [s["id"] for s in got] == ["20261202-000000", "20261201-000000"]
    assert got[0]["slower"][0]["name"] == "/scorecard" and got[0]["slower"][0]["before_ms"] == 900
    assert got[1]["kinds"]["page"]["count"] == 1 and got[1]["kinds"]["api"]["count"] == 2
    assert client.post("/api/v1/speed/sweep/../../x/add", json={"rows": []}).status_code in (400, 404)


def test_layer_sweep_rows_make_their_own_sweep(client, home, monkeypatch):
    rows = [{"kind": "layer", "name": "hospitals · world · first", "ms": 1200, "bytes": 5000, "features": 40},
            {"kind": "layer", "name": "hospitals · world · off", "ms": 12}]
    r = client.post("/api/v1/speed/sweep/20261203-000000/add", json={"rows": rows, "how": "Time map layers (world)"})
    assert r.status_code == 200 and r.json()["rows"] == 2
    got = client.get("/api/v1/speed/sweeps").json()["sweeps"][0]
    assert got["how"] == "Time map layers (world)" and got["kinds"]["layer"]["count"] == 2
    assert got["slowest"][0]["features"] == 40 and got["slowest"][0]["bytes"] == 5000
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert speed.main(["--layers"]) == 0 and opened == [speed.LAYER_SWEEP_URL]


def test_old_days_are_pruned(home):
    f = home / "reports" / "speed"
    f.mkdir(parents=True)
    (f / "2001-01-01.json").write_text("{}")
    for i in range(speed.SWEEPS_KEPT + 3):
        (f / f"sweep-20260101-0000{i:02d}.json").write_text("{}")
    speed.prune()
    assert not (f / "2001-01-01.json").exists()
    assert len(list(f.glob("sweep-*.json"))) == speed.SWEEPS_KEPT


@pytest.fixture()
def no_network(monkeypatch):
    """Calls that ask outside sites fail at once rather than wait on them."""
    real = socket.socket.connect

    def connect(self, addr, *a):
        host = addr[0] if isinstance(addr, tuple) else addr
        if isinstance(host, str) and host not in ("127.0.0.1", "localhost", "::1"):
            raise OSError("no network in the speed budget test")
        return real(self, addr, *a)

    monkeypatch.setattr(socket.socket, "connect", connect)


def test_query_budget(home, no_network):
    """Every call that needs no inputs, asked once on the sample: none may run too many warehouse
    queries, or the same one too often (speed_budget.yaml)."""
    budget = yaml.safe_load((Path(__file__).parent / "speed_budget.yaml").read_text(encoding="utf-8"))
    _settings(home, live_planes=False, live_ships=False, planes_collect=False, ships_collect=False, weather_maps=False)
    core.warehouse = Warehouse(str(SAMPLE))
    d = speed.run_sweep(main.app, sid="20260101-000000")
    assert len(d["rows"]) > 100
    over = []
    for r in d["rows"]:
        if r.get("queries") is None:
            continue
        lim = {**{"queries": budget["queries"], "repeat": budget["repeat"]}, **(budget["exceptions"].get(r["name"]) or {})}
        if r["queries"] > lim["queries"] or (r["repeat"] or 0) > lim["repeat"]:
            over.append(f"{r['name']}: {r['queries']} queries, the same one {r['repeat']} times")
    assert not over, ("Over the speed budget (app/api/tests/speed_budget.yaml). Read the data once for the call, "
                      "or in one query, rather than once per item:\n  " + "\n  ".join(over))
    timed = {r["name"] for r in d["rows"]}
    stale = [p for p in budget["exceptions"] if p not in timed]
    assert not stale, f"speed_budget.yaml lists calls that no longer exist or are no longer asked: {stale}"


def test_each_process_keeps_its_own_book(client, home, monkeypatch):
    """Several processes of the app: a book each, added up on the Speed page with who answered how many."""
    monkeypatch.setenv("WORLDMODEL_PROCESS", "Reader-1")
    speed.BOOK.clear()
    r = client.get("/api/v1/entities/NZL/profile")
    assert 'process;desc="reader-1"' in r.headers["server-timing"]
    speed.BOOK.write()
    (p,) = (home / "reports" / "speed").glob("*.json")
    assert p.name.endswith(".reader-1.json")
    monkeypatch.delenv("WORLDMODEL_PROCESS")
    speed.BOOK.clear()
    client.get("/api/v1/entities/AUS/profile")
    s = client.get("/api/v1/speed").json()
    row = next(x for x in s["kinds"]["api"] if x["name"] == "/api/v1/entities/{entity_id}/profile")
    assert row["n"] == 2 and row["by"] == {"keeper": 1, "reader-1": 1} and s["processes"] == ["keeper", "reader-1"]
