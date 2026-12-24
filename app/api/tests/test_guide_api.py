"""The Source guide: the list of sources, one source's tables with column meanings and
example rows, and the Markdown copy, against the sample warehouse."""

import json

from fastapi.testclient import TestClient

from worldmodel_api import main
from worldmodel_contract import columns
from worldmodel_contract.schema import TABLES


def test_every_source_table_column_has_a_meaning():
    from worldmodel_api.guide import SKIP
    missing = [f"{t}.{c}" for t, tab in TABLES.items() if "source_id" in tab.columns and t not in SKIP
               for c in tab.columns if not columns.note(t, c)[0]]
    assert missing == []


def test_list_and_source(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    (tmp_path / "warehouse" / "guide").mkdir(parents=True)
    (tmp_path / "warehouse" / "guide.json").write_text(json.dumps({"sources": {"ioda": {
        "description": "Outages IODA detects.", "urls": ["https://api.ioda.inetintel.cc.gatech.edu/v2/outages/events"]}}}))
    (tmp_path / "warehouse" / "guide" / "ioda.json").write_text(json.dumps({"vintage": "v1", "files": [
        {"name": "ioda_2025-01.json", "bytes": 100, "format": "JSON", "fields": [{"name": "score", "type": "number"}]}]}))
    c = TestClient(main.app)
    got = c.get("/api/v1/guide").json()
    rows = got["sources"]
    wdi = next(r for r in rows if r["source_id"] == "world_bank_wdi")
    assert wdi["rows"] > 0 and "observations" in wdi["tables"]
    assert wdi["subject"] == "Many subjects" and {r["subject"] for r in rows} <= set(got["subjects"])

    d = c.get("/api/v1/guide/ioda").json()
    assert d["code"]["description"] == "Outages IODA detects."
    assert d["profile"]["files"][0]["fields"][0]["name"] == "score"
    ev = next(t for t in d["tables"] if t["table"] == "events")
    kinds = {col["name"]: col for col in ev["columns"]}
    assert kinds["entity_id"]["filled"] == ev["rows"] and kinds["entity_id"]["meaning"]
    assert ev["examples"] and "geojson" not in ev["examples"][0]

    w = c.get("/api/v1/guide/world_bank_wdi").json()
    obs = next(t for t in w["tables"] if t["table"] == "observations")
    assert obs["indicators"] and obs["indicators"][0]["unit"] is not None

    assert c.get("/api/v1/guide/nope").status_code == 404
    assert c.get("/api/v1/guide/..%2Fsecret").status_code == 404
    md = c.get("/api/v1/guide.md", params={"source": "ioda"}).text
    assert md.startswith("# Source guide") and "| entity_id |" in md


def test_live_feeds_are_listed(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    c = TestClient(main.app)
    rows = {r["source_id"]: r for r in c.get("/api/v1/guide").json()["sources"]}
    assert rows["live_ships"]["how"] == "live"
    d = c.get("/api/v1/guide/live_ships").json()
    assert d["api"]["env"] == ["AISSTREAM_API_KEY"] and d["unlocks"] and d["tables"] == []


def test_live_feeds_are_explained():
    """Every live feed has a How it works entry, and each field row is name, meaning, unit, example."""
    from worldmodel_contract import catalogue
    from worldmodel_api import guide
    docs = catalogue.feed_docs()
    missing = set(guide.live_feeds()) - set(docs)
    assert not missing, f"live feeds with no entry in feed_docs.yaml: {sorted(missing)}"
    for sid, e in docs.items():
        assert e.get("explain"), sid
        for m in e.get("messages") or []:
            for f in m.get("fields") or []:
                assert len(f) == 4 and all(isinstance(x, str) for x in f), (sid, f)


def test_free_live_feeds_listed():
    """Free services with no key (adsb.lol and the like) are in the guide, with no key asked for."""
    from worldmodel_api import guide
    feeds = guide.live_feeds()
    assert "live_adsb_lol" in feeds and not feeds["live_adsb_lol"]["needs_key"]
    d = guide._live_detail(feeds["live_adsb_lol"])
    assert d["source"]["url"].startswith("https://") and d["explain"]["messages"]
