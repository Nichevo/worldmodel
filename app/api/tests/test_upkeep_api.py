"""Looking after the sources: the To do list, the inbox, every source's health, keys and jobs."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import main
from worldmodel_contract import upkeep


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    monkeypatch.setattr(upkeep, "env_file", lambda: tmp_path / ".env")
    (tmp_path / "manual").mkdir()
    (tmp_path / "manual" / "_sources.json").write_text(json.dumps({"emdat": {"manual": True, "keeps_files": False},
                                                                   "world_policy": {"needs_settings": ["world_dataverse_name"]}}))
    return TestClient(main.app)


def test_todo_lists_mark_and_snooze(client):
    d = client.get("/api/v1/todo").json()
    kinds = {i["kind"] for i in d["items"]}
    assert "download" in kinds and "form" in kinds
    first = d["items"][0]
    after = client.put(f"/api/v1/todo/{first['key']}", json={"action": "snooze", "days": 7}).json()
    assert after["count"] == d["count"] - 1 and after["hidden"][0]["key"] == first["key"]
    back = client.put(f"/api/v1/todo/{first['key']}", json={"action": "clear"}).json()
    assert back["count"] == d["count"]
    client.put("/api/v1/settings", json={"sources_off": "emdat"})
    assert not any(i["source_id"] == "emdat" for i in client.get("/api/v1/todo").json()["items"])


def test_inbox_waiting_file(client, tmp_path):
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "whatever.bin").write_bytes(b"x")
    d = client.get("/api/v1/inbox").json()
    assert d["waiting"][0]["name"] == "whatever.bin" and d["waiting"][0]["source_id"] is None
    assert any(i["kind"] == "inbox" for i in client.get("/api/v1/todo").json()["items"])
    assert client.post("/api/v1/inbox/assign", json={"name": "nope.csv", "source_id": "emdat"}).status_code == 404
    assert client.post("/api/v1/inbox/assign", json={"name": "whatever.bin", "source_id": "nosuch"}).status_code == 422


def test_source_health(client):
    d = client.get("/api/v1/source-health").json()
    row = next(r for r in d["sources"] if r["source_id"] == "world_bank_wdi")
    assert row["uses"] > 10 and row["state"] in ("ok", "due", "never", "failing")
    client.put("/api/v1/settings", json={"sources_off": "world_bank_wdi"})
    row = next(r for r in client.get("/api/v1/source-health").json()["sources"] if r["source_id"] == "world_bank_wdi")
    assert row["state"] == "off"


def test_keys_written_to_env(client, tmp_path, monkeypatch):
    monkeypatch.delenv("EIA_API_KEY", raising=False)
    (tmp_path / ".env").write_text("OTHER=1\nEIA_API_KEY=old\n")
    assert client.put("/api/v1/keys/NOT_A_KEY", json={"value": "x"}).status_code == 404
    assert client.put("/api/v1/keys/EIA_API_KEY", json={"value": "a\nb"}).status_code == 422
    assert client.put("/api/v1/keys/EIA_API_KEY", json={"value": "new"}).json()["set"]
    assert (tmp_path / ".env").read_text() == "OTHER=1\nEIA_API_KEY=new\n"
    client.put("/api/v1/keys/EIA_API_KEY", json={"value": ""})
    assert "EIA_API_KEY" not in (tmp_path / ".env").read_text()


def test_backup_job(client, tmp_path):
    client.put("/api/v1/settings", json={"backup_folder": str(tmp_path / "bk")})
    assert client.post("/api/v1/jobs", json={"kind": "nope"}).status_code == 422
    j = client.post("/api/v1/jobs", json={"kind": "backup"}).json()
    assert j["kind"] == "backup"
    for _ in range(60):
        j = client.get("/api/v1/jobs").json()
        if not j["running"]:
            break
        time.sleep(0.5)
    assert j["exit_code"] == 0, j["lines"]
    assert client.get("/api/v1/upkeep").json()["backups"]


def test_todo_is_kept_until_a_change(client, monkeypatch):
    """The menu asks for the To do count on every page change: the list is worked out once for a
    few seconds, and afresh after any change made through the API."""
    from worldmodel_api.routes import upkeep as routes_upkeep

    from worldmodel_api import core

    monkeypatch.setattr(routes_upkeep, "TODO_KEEP", 60)
    # This test's new user folder is itself a change, noticed at the next look (at most twice a second): on a slow
    # computer that look came between the two calls below and worked the list out again. Look now, so it doesn't.
    monkeypatch.setattr(core.CHANGES, "looked", 0.0)
    core.CHANGES.look()
    routes_upkeep._forget_todo()
    made = []
    real = routes_upkeep._todo_items
    monkeypatch.setattr(routes_upkeep, "_todo_items", lambda: made.append(1) or real())
    first = client.get("/api/v1/todo").json()
    assert client.get("/api/v1/todo").json()["count"] == first["count"] and len(made) == 1
    client.put("/api/v1/settings", json={"sources_off": "emdat"})
    assert not any(i["source_id"] == "emdat" for i in client.get("/api/v1/todo").json()["items"])
    assert len(made) == 2


def test_todo_keys_for_the_menu_badge(client):
    """The menu's badge reads only keys, from a list kept off the request; a snoozed item drops out of them."""
    import time

    from worldmodel_api.routes import upkeep as routes_upkeep

    routes_upkeep._forget_todo()
    got = client.get("/api/v1/todo/keys").json()
    for _ in range(50):  # the first list is worked out on a background thread
        if got["keys"] is not None:
            break
        time.sleep(0.1)
        got = client.get("/api/v1/todo/keys").json()
    full = client.get("/api/v1/todo").json()
    assert sorted(got["keys"]) == sorted(i["key"] for i in full["items"] if i["kind"] not in ("wish", "warning"))
    key = got["keys"][0]
    client.put(f"/api/v1/todo/{key}", json={"action": "snooze", "days": 7})
    assert key not in client.get("/api/v1/todo/keys").json()["keys"]


def test_source_changes_reach_status_todo_and_charts(client, tmp_path):
    from worldmodel_contract import source_changes as sc

    line = {"kind": "key", "source_id": "oecd_kei", "freq": "M", "last": "2026-04-01", "front": "2026-10-01",
            "members": [{"indicator_id": "pop_total", "last": "2026-04-01", "entities": ["NZL"]}]}
    part = {"kind": "part", "source_id": "world_bank_wdi", "freq": "A", "last": "2021-01-01", "front": "2025-01-01",
            "members": [{"indicator_id": "tfr", "last": "2021-01-01", "entities": ["FRA", "ITA"], "places": 9}]}
    sc.save_quiet([part], "b1", tmp_path)
    assert not any(i.get("quiet_id") for i in client.get("/api/v1/todo").json()["items"])  # the first look is only a list
    sc.save_quiet([line, part], "b2", tmp_path)
    got = client.get("/api/v1/source-changes").json()
    assert [q["kind"] for q in got["quiet"]] == ["key", "part"]
    assert "New Zealand ends in April 2026" in got["quiet"][0]["text"]
    assert "ends in 2021 for 2 of 9 places, such as France, Italy. The others go on to 2025." in got["quiet"][1]["text"]
    (it,) = [i for i in client.get("/api/v1/todo").json()["items"] if i["kind"] == "quiet"]
    assert it["button"] == "ended"
    assert client.get("/api/v1/source-changes/notes").json()["pop_total"]["NZL"][0]["last"] == "April 2026"
    assert client.put("/api/v1/source-changes/ended", json={"id": it["quiet_id"], "ended": True}).status_code == 200
    assert not any(i["kind"] == "quiet" for i in client.get("/api/v1/todo").json()["items"])
    assert client.put("/api/v1/source-changes/ended", json={"id": "x"}).status_code == 404
    # One on the app's own list of figures that really ended: listed with the reason, never raised or unmarked.
    known = {"kind": "part", "source_id": "oecd_kei", "freq": "M", "last": "2023-02-01", "front": "2026-10-01",
             "members": [{"indicator_id": "m_ppi_yoy", "last": "2023-02-01", "entities": ["FRA", "ITA"], "places": 9}]}
    sc.save_quiet([line, part, known], "b3", tmp_path)
    (k,) = [q for q in client.get("/api/v1/source-changes").json()["quiet"] if q["why"]]
    assert k["ended"] and "stopped publishing" in k["why"] and k["instead"] == []
    assert not any(i.get("quiet_id") == k["id"] for i in client.get("/api/v1/todo").json()["items"])
    assert "stopped publishing" in client.get("/api/v1/source-changes/notes").json()["m_ppi_yoy"]["FRA"][0]["why"]
    client.put("/api/v1/settings", json={"quiet_check": False})
    assert client.get("/api/v1/source-changes").json()["quiet"] == [] and client.get("/api/v1/source-changes/notes").json() == {}


def test_held_back_download_on_todo_and_let_through(client, tmp_path):
    from worldmodel_contract import source_changes as sc

    for v, at, held in (("a", "2026-01-01", None), ("b", "2026-02-01", {"why": ["x"]})):
        d = tmp_path / "vintages" / "jodi" / v
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps({"source_id": "jodi", "vintage": v, "retrieved_at": at, "held": held}))
    sc.record_change("jodi", {"vintage": "b", "against": "a", "at": "2026-02-01T00:00:00+00:00", "held": True,
                              "why": ["x: 50 old values are now 1,000 times larger", "y"], "why_n": 2, "gone": [], "added": [],
                              "units": [], "rebased": []}, tmp_path)
    d = client.get("/api/v1/todo").json()
    (it,) = [i for i in d["items"] if i["kind"] == "held"]
    assert it["button"] == "let_through" and "1,000 times larger (and 1 more)" in it["why"]
    assert client.post("/api/v1/source-changes/let-through/jodi").json()["vintage"] == "b"
    assert json.loads((tmp_path / "vintages" / "jodi" / "b" / "manifest.json").read_text())["held"] is None
    assert not any(i["kind"] == "held" for i in client.get("/api/v1/todo").json()["items"])
    assert client.post("/api/v1/source-changes/let-through/jodi").status_code == 404
    assert client.post("/api/v1/source-changes/let-through/nosuch").status_code == 404


def test_nas_copy_job_and_state(client, tmp_path):
    nas = tmp_path / "nas"
    nas.mkdir()
    client.put("/api/v1/settings", json={"nas_backup_folder": str(nas)})
    u = client.get("/api/v1/upkeep").json()["nas"]
    assert u["folder"] == str(nas / "worldmodel") and u["due"] and not u["from_env"]
    j = client.post("/api/v1/jobs", json={"kind": "nas"}).json()
    assert j["kind"] == "nas"
    for _ in range(60):
        j = client.get("/api/v1/jobs").json()
        if not j["running"]:
            break
        time.sleep(0.5)
    assert j["exit_code"] == 0, j["lines"]
    u = client.get("/api/v1/upkeep").json()["nas"]
    assert u["last_ok"] and not u["due"] and list((nas / "worldmodel").glob("worldmodel-backup-*.zip"))
