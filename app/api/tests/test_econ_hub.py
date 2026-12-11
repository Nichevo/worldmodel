"""The Economy hub (World now, country pages, indicator boards) on the made-up warehouse of test_economy_api."""

from datetime import date

from tests.test_economy_api import q  # noqa: F401 - the shared fixture
from worldmodel_api import econ_hub

TODAY = date(2026, 12, 8)


def test_country_page(q):  # noqa: F811
    page = econ_hub.country(q, "NZL", TODAY)
    assert page["name"] == "NZL" and page["peers"] == "OECD"
    prices = next(g for g in page["groups"] if g["name"] == "Prices")
    assert any("1–3% band" in s for s in prices["findings"])
    assert all(link["href"].startswith("/") for g in page["groups"] for link in g["links"])
    money = next(g for g in page["groups"] if g["name"] == "Money and credit")
    assert any("NZL" in link["href"] for link in money["links"])


def test_board(q):  # noqa: F811
    b = econ_hub.board(q, "cpi", "Every country", 12, today=TODAY)
    ids = {r["entity_id"] for r in b["rows"]}
    assert ids == {"NZL", "USA", "FJI"}
    assert b["freq"] == "M" and b["columns"][-1] == "2026-11"
    us = next(r for r in b["rows"] if r["entity_id"] == "USA")
    assert us["latest"]["value"] == 2.7 and us["change_year"] is not None
    assert b["line"] == 3.0  # inflation: the 2% mark plus one
    assert econ_hub.board(q, "nope", None, today=TODAY) is None


def test_world(q):  # noqa: F811
    w = econ_hub.world(q, TODAY)
    rates = next(t for t in w["tiles"] if t["id"] == "rates")
    assert rates["text"] == "1 / 0"
    assert any(r["entity_id"] == "NZL" and r["figure"] == "rate" for r in w["latest"])


def test_good_rank():
    vals = {"A": 1.0, "B": 2.0, "C": 3.0, "D": 4.0, "E": 5.0}
    assert econ_hub._good_rank("up", vals, "E") == (1, 5)
    assert econ_hub._good_rank("down", vals, "E") == (5, 5)
    assert econ_hub._good_rank("2", vals, "B") == (1, 5)
    assert econ_hub._good_rank(None, vals, "B") is None
