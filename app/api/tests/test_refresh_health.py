"""Refresh and source health: last night's note, each source's 90 days, the problem report, the self check log."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import main, problemreport, selfcheck
from worldmodel_contract import upkeep


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    monkeypatch.setattr(upkeep, "env_file", lambda: tmp_path / ".env")
    (tmp_path / "warehouse").mkdir()
    return TestClient(main.app)


def _log(home, *runs):
    with (home / "warehouse" / "refresh_log.jsonl").open("a", encoding="utf-8") as f:
        for r in runs:
            f.write(json.dumps(r) + "\n")


def _ago(**kw):
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat(timespec="seconds")


def test_last_night_note_only_after_a_scheduled_refresh(client, tmp_path):
    assert client.get("/api/v1/refresh/last-night").json() == {"run": None}
    _log(tmp_path, {"kind": "refresh", "started_at": _ago(hours=5), "status": "ok", "sources": [{"source_id": "gdacs", "status": "error"}]})
    assert client.get("/api/v1/refresh/last-night").json()["run"] is None  # run by hand: no note
    _log(tmp_path, {"kind": "refresh", "scheduled": True, "started_at": _ago(hours=4), "finished_at": _ago(hours=3), "status": "ok",
                    "build_id": "20261211T150000Z", "sources": [{"source_id": "emdat", "status": "new"},
                                                                 {"source_id": "gdacs", "status": "error", "error": "ReadTimeout"},
                                                                 {"source_id": "imf_weo", "status": "unchanged"}]})
    run = client.get("/api/v1/refresh/last-night").json()["run"]
    assert run["new"] == 1 and run["unchanged"] == 1 and run["failed"][0]["source_id"] == "gdacs"
    assert run["failed"][0]["error"] == "ReadTimeout" and run["build_id"] == "20261211T150000Z"


def test_old_scheduled_refresh_is_not_news(client, tmp_path):
    _log(tmp_path, {"kind": "refresh", "scheduled": True, "started_at": _ago(days=3), "status": "ok", "sources": []})
    assert client.get("/api/v1/refresh/last-night").json()["run"] is None


def test_each_source_has_its_tries_and_getting_worse(client, tmp_path):
    runs = [{"kind": "refresh", "started_at": _ago(days=d), "sources": [{"source_id": "emdat", "status": s, "vintage_rows": n}]}
            for d, s, n in ((10, "new", 100), (8, "unchanged", 100), (6, "error", None), (4, "error", None), (2, "error", None))]
    runs.insert(0, {"kind": "refresh", "started_at": _ago(days=120), "sources": [{"source_id": "emdat", "status": "new"}]})
    _log(tmp_path, *runs)
    rows = {r["source_id"]: r for r in client.get("/api/v1/source-health").json()["sources"]}
    h = rows["emdat"]["history"]
    assert [x[1] for x in h] == ["n", "u", "e", "e", "e"]  # the try 120 days ago is past the strip
    assert h[0][2] == 100 and rows["emdat"]["worse"]
    assert not rows.get("imf_weo", {"worse": False})["worse"]


def test_problem_report_leaves_out_keys_and_names(client, tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("BRAVE_API_KEY=supersecretvalue123\nACLED_PASSWORD=hunter2hunter2\n")
    (tmp_path / "warehouse" / "job.log").write_text(
        "fetching https://x.org/api?key=abcdef0123456789abcdef\n"
        "C:\\Users\\someone\\worldmodel\\var failed with supersecretvalue123\n"
        "mail me at person@example.com\n")
    _log(tmp_path, {"kind": "refresh", "started_at": _ago(hours=2), "status": "ok",
                    "sources": [{"source_id": "gdacs", "status": "error", "error": "ReadTimeout hunter2hunter2"}]})
    monkeypatch.setattr(problemreport.getpass, "getuser", lambda: "someone")
    t = client.post("/api/v1/problem-report", json={"what": "Scorecard said: HTTP 500"}).json()["text"]
    assert "Scorecard said: HTTP 500" in t and "gdacs: ReadTimeout" in t
    for secret in ("supersecretvalue123", "hunter2hunter2", "abcdef0123456789abcdef", "someone", "person@example.com"):
        assert secret not in t
    assert "Keys set: BRAVE_API_KEY, ACLED_PASSWORD (values left out)" in t
    assert "C:\\Users\\user\\worldmodel" in t


def test_scrub_keeps_ordinary_text():
    s = "Refresh 11 Dec: 37 new, build 20261210T153702Z ok in 15.1 min"
    assert problemreport.scrub(s, secrets=[]) == s


def test_self_check_kept_with_what_is_new(client, tmp_path):
    assert client.get("/api/v1/selfcheck/history").json()["checks"] == []
    selfcheck.save([{"part": "API", "what": "/api/v1/scorecard", "status": "slow", "detail": "19 s"}], "weekly", ok=400,
                   at=datetime(2026, 11, 30, 4))
    client.post("/api/v1/selfcheck/save", json={"rows": [
        {"part": "API", "what": "/api/v1/scorecard", "status": "slow", "detail": "18 s"},
        {"part": "API", "what": "/api/v1/transport/watch", "status": "slow", "detail": "7.9 s"}], "ok": 401})
    got = client.get("/api/v1/selfcheck/history").json()["checks"]
    assert [c["how"] for c in got] == ["page", "weekly"]
    assert got[0]["counts"]["ok"] == 401 and got[0]["counts"]["slow"] == 2
    assert [r["what"] for r in got[0]["new"]] == ["/api/v1/transport/watch"]  # the scorecard was slow last time too
    assert not selfcheck.due({"selfcheck_weekly": True}, now=datetime(2026, 12, 3))
    assert selfcheck.due({"selfcheck_weekly": True}, now=datetime(2026, 12, 7, 12))
    assert not selfcheck.due({"selfcheck_weekly": False}, now=datetime(2026, 12, 30))


def test_weekly_self_check_runs_in_the_app(client, monkeypatch):
    monkeypatch.setattr(selfcheck, "_paths", lambda app: ["/api/v1/health", "/api/v1/no-such-call"])
    d = selfcheck.run(main.app)
    assert d["how"] == "weekly" and d["counts"]["fail"] == 0
    assert selfcheck.history()[0]["how"] == "weekly"
