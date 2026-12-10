"""Settings > View only for other computers: others on the network can read but not change."""

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import main

LAN = {"x-forwarded-for": "192.168.1.20"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    return TestClient(main.app)


def test_off_by_default_others_can_change(client):
    r = client.get("/api/v1/settings", headers=LAN)
    assert r.json()["view_only"] is False
    assert client.put("/api/v1/settings", json={"chart_values": False}, headers=LAN).status_code == 200


def test_on_refuses_changes_from_others_only(client):
    assert client.put("/api/v1/settings", json={"lan_view_only": True}).status_code == 200
    assert client.get("/api/v1/settings").json()["view_only"] is False  # this PC
    got = client.get("/api/v1/settings", headers=LAN)
    assert got.status_code == 200 and got.json()["view_only"] is True
    r = client.put("/api/v1/settings", json={"lan_view_only": False}, headers=LAN)
    assert r.status_code == 403 and "View only" in r.json()["detail"]
    assert client.get("/api/v1/keys", headers=LAN).status_code == 403
    assert client.get("/api/v1/keys").status_code == 200
    # reads that post a question still work
    assert client.post("/api/v1/query/parse", json={"text": "gdp of nz"}, headers=LAN).status_code != 403
    assert client.get("/api/v1/entities", headers=LAN).status_code == 200
    # this PC can still switch it off
    assert client.put("/api/v1/settings", json={"lan_view_only": False}).status_code == 200
    assert client.put("/api/v1/settings", json={"chart_values": True}, headers=LAN).status_code == 200
