"""Web sources > Add a page: find the tables on a page, preview a choice of columns, keep it."""

import httpx
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import main
from worldmodel_api import upkeep as jobs
from worldmodel_api.routes import mytables as route
from worldmodel_contract import mytables as mt

PAGE = """<html><head><title>Coffee - Example</title></head><body><h2>Coffee drunk per person</h2>
<table><tr><th>Rank</th><th>Country</th><th>2021</th><th>2022</th></tr>
<tr><td>1</td><td>Finland</td><td>12.0</td><td>11.8</td></tr>
<tr><td>2</td><td>New Zealand</td><td>4.1</td><td>4.2</td></tr>
<tr><td>3</td><td>Atlantis</td><td>9</td><td>9</td></tr></table></body></html>"""


class FakeClient:
    status, body, kind = 200, PAGE, "text/html; charset=utf-8"

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url):
        return httpx.Response(self.status, text=self.body, headers={"content-type": self.kind},
                              request=httpx.Request("GET", url))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    started = []
    monkeypatch.setattr(jobs, "start", lambda kind, sources=None: started.append((kind, list(sources or []))) or {})
    monkeypatch.setattr(jobs, "status", lambda: {"running": False})
    monkeypatch.setattr(route.httpx, "Client", FakeClient)
    c = TestClient(main.app)
    c.started = started
    return c


def test_find_preview_add_and_remove(client, tmp_path):
    r = client.post("/api/v1/my-tables/find", json={"url": "example.org/coffee"})
    assert r.status_code == 200, r.text
    found = r.json()
    assert found["title"] == "Coffee - Example" and found["url"] == "https://example.org/coffee"
    t = found["tables"][0]
    assert t["countries"] == 2 and t["guess"]["year_mode"] == "headings"
    spec = t["guess"]
    p = client.post("/api/v1/my-tables/preview", json={"page_key": found["page_key"], "spec": spec}).json()
    assert p["count"] == 4 and p["missed"] == ["Atlantis"] and p["years"] == [2021, 2022]
    p = client.post("/api/v1/my-tables/preview", json={"page_key": found["page_key"],
                                                       "spec": {**spec, "names": {"Atlantis": "GRC"}}}).json()
    assert p["count"] == 6 and not p["missed"]
    r = client.post("/api/v1/my-tables", json={"page_key": found["page_key"], "spec": spec, "name": "Coffee per person",
                                               "unit": "kg", "every_days": 30})
    assert r.status_code == 200, r.text
    assert r.json()["added"]["id"] == "coffee_per_person"
    assert client.started == [("scrape", ["my_tables"])]
    assert mt.saved_page("coffee_per_person").read_text(encoding="utf-8") == PAGE
    assert mt.read()[0]["value_cols"] == [2, 3]
    again = client.post("/api/v1/my-tables", json={"page_key": found["page_key"], "spec": spec, "name": "Coffee 2"})
    assert again.status_code == 409
    listed = client.get("/api/v1/my-tables").json()["tables"]
    assert listed[0]["indicator_id"] == "my_coffee_per_person" and listed[0]["site"] == "example.org" and not listed[0]["due"]
    client.patch("/api/v1/my-tables/coffee_per_person", json={"every_days": 7, "name": "Coffee"})
    assert mt.read()[0]["every_days"] == 7 and mt.read()[0]["name"] == "Coffee"
    assert client.delete("/api/v1/my-tables/coffee_per_person").json()["tables"] == []
    assert client.started[-1] == ("scrape", ["my_tables"])


def test_a_refused_page_can_be_dropped_instead(client, monkeypatch):
    monkeypatch.setattr(FakeClient, "status", 403)
    r = client.post("/api/v1/my-tables/find", json={"url": "https://example.org/coffee"})
    assert r.status_code == 502 and "save it" in r.json()["detail"]
    saved = "<!-- saved from url=(0026)https://example.org/coffee -->\n" + PAGE
    r = client.post("/api/v1/my-tables/find-file?name=Coffee.html", content=saved.encode())
    assert r.status_code == 200 and r.json()["url"] == "https://example.org/coffee" and r.json()["tables"]


def test_no_tables_says_what_to_do(client, monkeypatch):
    monkeypatch.setattr(FakeClient, "body", "<p>nothing</p>")
    r = client.post("/api/v1/my-tables/find", json={"url": "https://example.org/x"}).json()
    assert r["tables"] == [] and "save the page" in r["note"]
