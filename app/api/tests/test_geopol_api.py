"""Current wars, lines from a country and groups on the sample warehouse (the lists themselves are the
contract's conflicts.yaml, foreign_bases.yaml, missile_reach.yaml, groups.yaml and group_roles.csv)."""

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import conflicts, core, main
from worldmodel_api.warehouse import SAMPLE, Warehouse
from worldmodel_contract import catalogue, osint


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    core.warehouse = Warehouse(str(SAMPLE))
    return TestClient(main.app)


def test_lists_name_known_entities():
    ents = catalogue.entities()
    wars = osint.conflicts()
    assert len(wars) >= 30 and len({w["id"] for w in wars}) == len(wars)
    for w in wars:
        assert w["countries"] and all(c in ents for c in w["countries"]), w["id"]
        for s in w["sides"]:
            assert not s.get("entity") or s["entity"] in ents, w["id"]
            for b in s.get("backers") or []:
                # a country or group by its id; armed groups and others by name
                looks_like_id = b["who"].isupper() and len(b["who"]) == 3 or b["who"].islower()
                assert not looks_like_id or b["who"] in ents, (w["id"], b["who"])
                assert set(b.get("how") or []) <= set(osint.BACKING), (w["id"], b)
    for b in osint.foreign_bases():
        assert b["owner"] in ents and b["host"] in ents and -90 <= b["lat"] <= 90
    for m in osint.missile_reach():
        assert m["entity"] in ents and m["range_km"] > 0
    assert catalogue.validate() == []


def test_current_wars(client):
    r = client.get("/api/v1/conflicts").json()
    assert len(r["conflicts"]) == len(osint.conflicts())
    ukr = next(w for w in r["conflicts"] if w["id"] == "russia-ukraine")
    assert ukr["days"] > 1000 and ukr["tracker"] == "russia_ukraine"
    assert ukr["heading"]["word"] in ("escalating", "about the same", "calming", None)
    d = client.get("/api/v1/conflicts/russia-ukraine").json()
    assert {s["entity"] for s in d["sides"]} >= {"RUS", "UKR"}
    assert any(b["how"] for s in d["sides"] for b in s["backers"])
    assert client.get("/api/v1/conflicts/nowhere").status_code == 404
    of = client.get("/api/v1/conflicts/of/RUS").json()["wars"]
    assert any(w["id"] == "russia-ukraine" and w["role"] == "one side" for w in of)


def test_heading_words():
    rows = []
    def fake(sql, params=None):  # no events at all: nothing to say
        return rows
    h = conflicts.heading(fake, osint.conflict("russia-ukraine"))
    assert h["word"] is None


@pytest.mark.parametrize("kind", ["fighting", "allies", "rivals", "buys", "sells", "bases", "missiles"])
def test_ties_every_kind(client, kind):
    r = client.get("/api/v1/ties", params={"entity": "USA", "kind": kind})
    assert r.status_code == 200
    j = r.json()
    assert j["kind"] == kind and j["entity"] == "USA"
    for i in j["items"]:
        assert len(i["from"]) == 2 and len(i["to_at"]) == 2


def test_ties_specifics(client):
    bases = client.get("/api/v1/ties", params={"entity": "USA", "kind": "bases"}).json()
    assert any(i["to"] == "JPN" for i in bases["items"])
    miss = client.get("/api/v1/ties", params={"entity": "RUS", "kind": "missiles"}).json()
    assert miss["rings"] and max(r["km"] for r in miss["rings"]) > 5000
    fight = client.get("/api/v1/ties", params={"entity": "RUS", "kind": "fighting"}).json()
    assert any(i["to"] == "UKR" for i in fight["items"])
    assert client.get("/api/v1/ties", params={"entity": "USA", "kind": "hugs"}).status_code == 422
    assert {k["id"] for k in client.get("/api/v1/ties/kinds").json()["kinds"]} >= {"allies", "missiles"}


def test_groups(client):
    r = client.get("/api/v1/groups").json()
    assert any(g["id"] == "nato" and g["kind"] == "defence" for g in r["groups"])
    nato = client.get("/api/v1/groups/nato").json()
    assert nato["defence"] and nato["members"]
    assert any(x["role"] == "candidate" for x in nato["roles"]) or any(x["role"] == "partner" for x in nato["roles"])
    assert client.get("/api/v1/groups/NZL").status_code == 404
