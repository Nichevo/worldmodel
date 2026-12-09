"""Web sources: the list, running the tools as jobs, the save queue, dropped files and moved pages."""

import json

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import main
from worldmodel_api import upkeep as jobs
from worldmodel_contract import webpages as wp


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    wp.write_json(wp.web_sources_path(tmp_path), {
        "written_at": "2026-12-09T00:00:00+00:00",
        "scrape": [{"source": "un_vetoes", "names": ["vetoes"], "label": "UN vetoes", "check": "https://research.un.org/en/docs/sc/quick/veto"},
                   {"source": "un_treaties", "names": ["treaties"], "label": "UN treaties", "check": "https://treaties.un.org/x"}],
        "verify": [{"id": "un_vetoes:vetoes.html", "key": "un_vetoes", "source": "un_vetoes", "what": "UN vetoes list",
                    "url": "https://research.un.org/en/docs/sc/quick/veto", "file": "vetoes.html", "how": "page", "due": True,
                    "saved_at": None, "only_by_name": False},
                   {"id": "gfp:gfp_listing.html", "key": "gfp", "source": "gfp", "what": "Global Firepower countries listing",
                    "url": "https://www.globalfirepower.com/countries-listing.php", "file": "gfp_listing.html", "how": "page",
                    "due": False, "saved_at": "2026-12-08T00:00:00Z", "only_by_name": False}]})
    started = []

    def fake_start(kind, sources=None):
        started.append((kind, list(sources or [])))
        return {"running": True, "kind": kind, "sources": sources or []}

    monkeypatch.setattr(jobs, "start", fake_start)
    monkeypatch.setattr(jobs, "status", lambda: {"running": False, "kind": None})
    c = TestClient(main.app)
    c.started = started
    return c


def test_list_orders_what_needs_you_first(client, tmp_path):
    wp.write_json(wp.finds_path(tmp_path), {"un_treaties": {"url": "https://treaties.un.org/x", "found": [
        {"kind": "frame", "url": "https://treaties.un.org/y", "usable": True, "ok": True}]}})
    from worldmodel_contract import fetch_methods as fm
    wp.write_json(fm.state_path(tmp_path), {"sources": {"un_vetoes": {"auto": "verify", "can": ["site", "verify"]}}})
    d = client.get("/api/v1/web-sources").json()
    first, second = d["sources"][0], d["sources"][1]
    assert first["source_id"] == "un_treaties" and first["state"] == "changed"
    assert second["source_id"] == "un_vetoes" and second["state"] == "due"  # a page to save, and the scraper set to verify
    gfp = next(r for r in d["sources"] if r["source_id"] == "gfp")
    assert gfp["state"] == "fresh" and not gfp["app_reads"]
    assert any(r["on_demand"] for r in d["sources"])  # Numbeo, Wikipedia: read from their own buttons


def test_run_checks_names(client):
    assert client.post("/api/v1/web-sources/run", json={"kind": "nope"}).status_code == 422
    assert client.post("/api/v1/web-sources/run", json={"kind": "scrape", "sources": ["gfp"]}).status_code == 422
    client.post("/api/v1/web-sources/run", json={"kind": "scrape", "sources": ["un_vetoes", "bogus"]})
    client.post("/api/v1/web-sources/run", json={"kind": "check"})
    client.post("/api/v1/web-sources/run", json={"kind": "watch", "sources": ["un_vetoes:vetoes.html", "x"]})
    assert client.started == [("scrape", ["un_vetoes"]), ("check", []), ("watch", ["un_vetoes:vetoes.html"])]


def test_opening_a_page_starts_waiting_for_the_due_ones(client, tmp_path):
    assert client.post("/api/v1/web-sources/opened", json={"id": "nope"}).status_code == 404
    r = client.post("/api/v1/web-sources/opened", json={"id": "gfp:gfp_listing.html"}).json()
    assert r["note"] == "Watching"
    assert client.started == [("watch", ["un_vetoes:vetoes.html", "gfp:gfp_listing.html"])]
    assert "gfp:gfp_listing.html" in wp.opened(tmp_path)


def test_a_dropped_file_is_kept_for_the_watcher(client, tmp_path):
    assert client.post("/api/v1/web-sources/drop?name=x.exe", content=b"x").status_code == 422
    r = client.post("/api/v1/web-sources/drop?name=Vetoes%20page.html", content=b"<p>veto</p>").json()
    assert r["saved"] == "Vetoes page.html"
    assert (wp.drop_dir(tmp_path) / "Vetoes page.html").read_bytes() == b"<p>veto</p>"
    assert client.started[0][0] == "watch"


def test_load_what_arrived(client, tmp_path):
    assert client.post("/api/v1/web-sources/load-arrived").status_code == 409
    wp.write_json(wp.queue_path(tmp_path), {"items": [{"id": "a", "source": "un_vetoes", "status": "arrived"},
                                                      {"id": "b", "source": "crisiswatch", "status": "waiting"}]})
    client.post("/api/v1/web-sources/load-arrived")
    assert client.started == [("load", ["un_vetoes"])]


def test_choose_and_undo_a_moved_page(client, tmp_path):
    wp.write_json(wp.finds_path(tmp_path), {"un_vetoes": {"url": "https://old/x", "found": [
        {"kind": "script", "url": "https://old/data.js", "usable": False, "ok": True},
        {"kind": "frame", "url": "https://new/x", "usable": True, "ok": True}]}})
    put = lambda to: client.put("/api/v1/web-sources/moves", json={"source_id": "un_vetoes", "url": "https://old/x", "to": to})
    assert put("https://elsewhere").status_code == 404
    assert put("https://old/data.js").status_code == 422
    d = put("https://new/x").json()
    row = next(r for r in d["sources"] if r["source_id"] == "un_vetoes")
    assert row["moves"][0]["to"] == "https://new/x" and row["find"] is None
    assert json.loads((tmp_path / "user" / "page_moves.json").read_text())["un_vetoes"]["https://old/x"]["to"] == "https://new/x"
    d = client.delete("/api/v1/web-sources/moves", params={"source_id": "un_vetoes", "url": "https://old/x"}).json()
    assert next(r for r in d["sources"] if r["source_id"] == "un_vetoes")["moves"] == []


def test_jobs_run_the_same_tools_as_the_bat_files():
    assert jobs._command("scrape", ["un_vetoes"])[-3:] == ["scrape", "un_vetoes", "--build"]
    assert jobs._command("check", [])[-2:] == ["scrape", "--check"]
    assert jobs._command("watch", ["a:b"])[-3:] == ["verify", "--watch", "a:b"]
    assert jobs._command("load", ["a", "b"])[-4:] == ["load", "--only", "a,b", "--build"]
    assert jobs._command("load", ["a"])[-3:] == ["load", "a", "--build"]
