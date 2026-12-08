"""Our estimates in the API: shown with status I and how each was made, hidden when the setting is off."""

import json

from fastapi.testclient import TestClient

from worldmodel_api import core, main


def _first_estimate():
    return core.rows("SELECT entity_id, indicator_id, year(period_start) AS y FROM series WHERE status = 'I' "
                     "AND NOT is_aggregate LIMIT 1")[0]


def test_estimates_shown_by_default_and_hidden_by_the_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    c = TestClient(main.app)
    e = _first_estimate()
    got = c.get("/api/v1/series", params={"indicator": e["indicator_id"], "entities": e["entity_id"],
                                           "start": e["y"], "end": e["y"]}).json()["rows"]
    assert got and got[0]["status"] == "I" and got[0]["how"].startswith("Our estimate:")
    (tmp_path / "user").mkdir()
    (tmp_path / "user" / "settings.json").write_text(json.dumps({"show_estimates": False}))
    got = c.get("/api/v1/series", params={"indicator": e["indicator_id"], "entities": e["entity_id"],
                                           "start": e["y"], "end": e["y"]}).json()["rows"]
    assert got == []
    assert not core.rows("SELECT 1 FROM series WHERE status = 'I' LIMIT 1")
