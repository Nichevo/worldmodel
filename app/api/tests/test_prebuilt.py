"""Slow answers kept per build on disk (prebuilt.py): whole pages and shared pieces, read back after a restart, the
past copy with its header while a new build's copy is made, and what is never kept."""

import json
import pickle
import time

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main, prebuilt, warmup
from worldmodel_api.warehouse import SAMPLE, Warehouse


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    monkeypatch.delenv("WORLDMODEL_PREBUILT", raising=False)
    (tmp_path / "user").mkdir()
    prebuilt.forget()
    core.warehouse = Warehouse(str(SAMPLE))
    yield tmp_path
    prebuilt.wait_idle(60)
    prebuilt.forget()


@pytest.fixture()
def client(home):
    return TestClient(main.app)


def _files(home, build=None):
    root = home / "prebuilt"
    return sorted(p.name for p in root.rglob("*.pickle") if build is None or p.parent.name == build)


def test_a_kept_page_is_saved_and_read_back_after_a_restart(client, home):
    r1 = client.get("/api/v1/long/factors")
    assert r1.status_code == 200 and "x-prebuilt" not in r1.headers
    prebuilt.wait_idle(30)  # saved on a thread of its own
    build = core._build_id()
    assert any(f.startswith("page_") and "long_factors" in f for f in _files(home, build))
    r2 = client.get("/api/v1/long/factors")
    assert r2.headers["x-prebuilt"] == "kept" and r2.json() == r1.json()
    prebuilt.forget()  # as after a restart: memory empty, the disk copy is read
    r3 = client.get("/api/v1/long/factors?start=1500&step=10")  # the defaults spelled out share the copy
    assert r3.headers["x-prebuilt"] == "kept" and r3.json() == r1.json()
    assert client.get("/api/v1/long/factors?start=1600").headers.get("x-prebuilt") is None  # another query, its own copy


def test_settings_and_code_give_their_own_copies(client, home):
    client.get("/api/v1/climate")
    assert client.get("/api/v1/climate").headers["x-prebuilt"] == "kept"
    prebuilt.wait_idle(30)
    (home / "user" / "settings.json").write_text(json.dumps({"stress_parts": "original"}), encoding="utf-8")
    assert client.get("/api/v1/climate").headers.get("x-prebuilt") is None
    prebuilt.wait_idle(30)  # that answer is saved on a thread of its own: let it land before marking the copies older
    # a copy made by other code is never read back
    for p in (home / "prebuilt").rglob("*.pickle"):
        d = pickle.loads(p.read_bytes())
        d["code"] = "older"
        p.write_bytes(pickle.dumps(d))
    prebuilt.forget()
    assert client.get("/api/v1/climate").headers.get("x-prebuilt") is None


def test_the_last_builds_copy_is_shown_marked_while_the_new_one_is_made(client, home):
    name = prebuilt.page_name("/api/v1/climate/storms", b"", main.app)
    old = {"at": time.time() - 3600, "ctype": b"application/json", "body": b'{"old": true}'}
    prebuilt.save("20260101T000000Z", name, old)
    r = client.get("/api/v1/climate/storms")
    assert r.json() == {"old": True}
    assert r.headers["x-prebuilt"] == "past" and r.headers["x-past-copy"].startswith(time.strftime("%Y", time.gmtime(old["at"])))
    prebuilt.wait_idle(60)
    r2 = client.get("/api/v1/climate/storms")
    assert r2.headers["x-prebuilt"] == "kept" and r2.json() != {"old": True}
    assert "x-past-copy" not in r2.headers


def test_the_warm_up_waits_for_the_new_copy_and_settings_can_say_wait(client, home):
    name = prebuilt.page_name("/api/v1/climate/policy", b"", main.app)
    prebuilt.save("20260101T000000Z", name, {"at": time.time(), "ctype": b"application/json", "body": b'{"old": true}'})
    r = client.get("/api/v1/climate/policy", headers={"x-prebuild": "1"})
    assert r.json() != {"old": True} and "x-past-copy" not in r.headers
    name2 = prebuilt.page_name("/api/v1/climate/enso", b"", main.app)
    prebuilt.save("20260101T000000Z", name2, {"at": time.time(), "ctype": b"application/json", "body": b'{"old": true}'})
    (home / "user" / "settings.json").write_text(json.dumps({"prebuilt_stale": False}), encoding="utf-8")
    assert client.get("/api/v1/climate/enso").json() != {"old": True}


def test_live_personal_and_unlisted_pages_are_never_kept(client, home):
    assert not prebuilt.page_ok("/api/v1/briefing")
    assert not prebuilt.page_ok("/api/v1/stress")  # today's score moves with the news and travel advice
    assert not prebuilt.page_ok("/api/v1/long/wikipedia/rome")
    assert not prebuilt.page_ok("/api/v1/layer-details/conflict_events")  # an events layer counts the last year
    assert prebuilt.page_ok("/api/v1/stress/past") and prebuilt.page_ok("/api/v1/stress/past/NZL")
    assert prebuilt.page_ok("/api/v1/layer-details/hospitals")
    assert prebuilt.page_ok("/api/v1/sectors/copper") and prebuilt.page_ok("/api/v1/transport/pressure/causes")
    assert not prebuilt.page_ok("/api/v1/sectors/find") and not prebuilt.page_ok("/api/v1/transport/pressure/places")
    client.get("/api/v1/entities")
    assert _files(home) == []


def test_switched_off_keeps_nothing(client, home):
    (home / "user" / "settings.json").write_text(json.dumps({"prebuilt_keep": False}), encoding="utf-8")
    client.get("/api/v1/climate")
    assert "x-prebuilt" not in client.get("/api/v1/climate").headers
    assert not (home / "prebuilt").exists()


def test_shared_pieces_are_kept_once_per_build(home):
    made = []
    assert prebuilt.kept("piece", "b1", lambda: made.append(1) or {"v": 1}) == {"v": 1}
    prebuilt.forget()
    assert prebuilt.kept("piece", "b1", lambda: made.append(1) or {"v": 2}) == {"v": 1}  # read back from disk
    assert prebuilt.kept("piece", "b2", lambda: made.append(1) or {"v": 3}) == {"v": 3}  # a new build, made again
    assert len(made) == 2
    assert prebuilt.kept("piece", "", lambda: {"v": 4}) == {"v": 4}  # outside the server: nothing kept


def test_only_the_newest_two_builds_are_kept(home):
    for i, b in enumerate(("b1", "b2", "b3")):
        prebuilt.save(b, "x", i)
        time.sleep(0.02)
    assert sorted(d["build"] for d in prebuilt.status()["builds"]) == ["b2", "b3"]


def test_the_warm_up_list_covers_layer_details_but_not_live_layers():
    paths = warmup.prebuild_paths()
    assert "/api/v1/stress/past" in paths and "/api/v1/outlook/trouble/past" in paths
    assert "/api/v1/layer-details/hospitals" in paths
    assert all(prebuilt.page_ok(p) for p in paths)
