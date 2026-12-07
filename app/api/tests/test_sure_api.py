"""The "how sure" calls against the sample warehouse (source_agreement added by
scripts/sample/add_source_agreement.py)."""

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main
from worldmodel_api.warehouse import SAMPLE, Warehouse


@pytest.fixture(scope="module")
def client():
    core.warehouse = Warehouse(str(SAMPLE))
    return TestClient(main.app)


def test_one_figure_lists_sources_and_mark(client):
    r = client.get("/api/v1/sure", params={"indicator": "pop_total", "entity": "NZL"}).json()
    assert r["year"] and r["mark"] in ("solid", "some", "disputed", "one")
    assert len(r["sources"]) >= 2 and all("name" in s for s in r["sources"])
    # A known dispute makes a figure disputed whatever the sources say, with the reason
    leb = client.get("/api/v1/sure", params={"indicator": "pop_total", "entity": "LBN"}).json()
    assert leb["mark"] == "disputed" and "1932" in leb["dispute"]


def test_single_source_figure_still_has_its_kind(client):
    kinds = client.get("/api/v1/sure/kinds").json()
    assert "marks" in kinds and isinstance(kinds["kinds"], dict)
    r = client.get("/api/v1/sure", params={"indicator": "pop_total", "entity": "NZL", "year": 1700})
    assert r.status_code == 200 and r.json()["sources"] == []


def test_marks_by_country_and_year(client):
    m = client.get("/api/v1/sure/marks", params={"indicator": "tfr"}).json()
    assert m["marks"]["NZL"] and set("".join(m["marks"]["NZL"].values())) <= set("smdfo")
    assert "LBN" in m["disputes"]


def test_range_for_the_chart_band(client):
    r = client.get("/api/v1/sure/range", params={"indicator": "pop_total", "entity": "NZL"}).json()
    assert r["years"] and all(lo <= hi for _, lo, hi, _ in r["years"])


def test_summary_for_data_status(client):
    s = client.get("/api/v1/sure/summary").json()
    names = {m["indicator_id"]: m for m in s["measures"]}
    assert "pop_total" in names and names["pop_total"]["countries"] > 50
    assert sum(names["pop_total"]["counts"].values()) == names["pop_total"]["countries"]
    assert isinstance(s["check"], list)
