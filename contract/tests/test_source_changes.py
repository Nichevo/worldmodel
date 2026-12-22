"""Figures that go quiet while their download still works (source_changes.py)."""

from datetime import date

import duckdb
import pytest

from worldmodel_contract import source_changes as sc

TODAY = date(2026, 12, 22)
PLACES = [f"C{i:02d}" for i in range(20)]


def months(first: date, last: date) -> list[date]:
    n = (last.year - first.year) * 12 + last.month - first.month + 1
    return [date(first.year + (first.month - 1 + i) // 12, (first.month - 1 + i) % 12 + 1, 1) for i in range(n)]


@pytest.fixture()
def con():
    c = duckdb.connect()
    c.execute("CREATE TABLE series (source_id VARCHAR, indicator_id VARCHAR, entity_id VARCHAR, period_start DATE, "
              "freq VARCHAR, value DOUBLE, status VARCHAR, is_aggregate BOOLEAN)")
    c.execute("CREATE TABLE observations (source_id VARCHAR, vintage VARCHAR, indicator_id VARCHAR, entity_id VARCHAR, "
              "period_start DATE, freq VARCHAR, value DOUBLE, status VARCHAR)")
    c.execute("CREATE TABLE vintages (source_id VARCHAR, vintage VARCHAR, retrieved_at TIMESTAMP)")
    yield c
    c.close()


def fill(con, source, ind, last: dict[str, date], first=date(2020, 1, 1)):
    con.executemany("INSERT INTO series VALUES (?, ?, ?, ?, 'M', 1.0, 'E', false)",
                    [(source, ind, e, d) for e, end in last.items() for d in months(first, end)])


def test_a_group_that_stops_together(con):
    fill(con, "oecd", "cpi", {e: date(2025, 12, 1) if i < 9 else date(2026, 11, 1) for i, e in enumerate(PLACES)})
    (it,) = sc.compute(con, TODAY)
    assert (it["kind"], it["last"], it["front"]) == ("part", "2025-12-01", "2026-11-01")
    assert it["members"][0]["entities"] == PLACES[:9] and it["members"][0]["places"] == 20


def test_ragged_ends_are_not_a_group_but_are_listed(con):
    ends = {e: date(2026, 11, 1) for e in PLACES}
    ends.update({"C00": date(2025, 1, 1), "C01": date(2024, 5, 1)})
    fill(con, "s", "x", ends)
    (it,) = sc.compute(con, TODAY)
    assert it["kind"] == "straggler" and [m["entities"] for m in it["members"]] == [["C00"], ["C01"]]


def test_a_group_that_stopped_long_ago_is_history(con):
    fill(con, "bis", "rate", {e: date(1998, 12, 1) if i < 9 else date(2026, 11, 1) for i, e in enumerate(PLACES)}, first=date(1990, 1, 1))
    assert {i["kind"] for i in sc.compute(con, TODAY)} == {"straggler"}


def test_a_key_country_alone(con):
    fill(con, "s", "permits", {**{e: date(2026, 11, 1) for e in PLACES}, "NZL": date(2026, 6, 1)})
    (it,) = sc.compute(con, TODAY)
    assert it["kind"] == "key" and it["members"][0]["entities"] == ["NZL"]
    assert sc.compute(con, TODAY, off={"s"}) == []


def test_a_whole_figure_late_against_its_own_habit(con):
    fill(con, "slow", "x", {e: date(2026, 6, 1) for e in PLACES})
    assert [i["kind"] for i in sc.compute(con, TODAY)] == ["whole"]
    assert sc.compute(con, TODAY, by_hand={"slow"}) == []
    # Its last update came when the figures were 200 days old: 174 days is nothing unusual.
    for v, got, last in (("a", "2026-07-01", date(2025, 12, 13)), ("b", "2026-07-01 01:00", date(2026, 6, 1))):
        con.execute("INSERT INTO vintages VALUES ('slow', ?, ?)", [v, got])
        con.execute("INSERT INTO observations VALUES ('slow', ?, 'x', 'C00', ?, 'M', 1.0, 'E')", [v, last])
    assert sc.compute(con, TODAY) == []


def test_projections_do_not_hide_a_stop(con):
    fill(con, "s", "x", {e: date(2025, 1, 1) for e in PLACES})
    con.execute("INSERT INTO series VALUES ('s', 'x', 'C00', DATE '2026-12-01', 'M', 1.0, 'P', false)")
    assert sc.compute(con, TODAY)[0]["kind"] == "whole"


def _item(last="2025-12-01", inds=("cpi",)):
    return {"kind": "part", "source_id": "oecd", "freq": "M", "last": last, "front": "2026-11-01",
            "members": [{"indicator_id": i, "last": last, "entities": ["FRA", "ITA"], "places": 47} for i in inds]}


def test_only_what_goes_quiet_later_is_new_and_ended_stays_away(tmp_path, monkeypatch):
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    sc.save_quiet([_item()], "b1", tmp_path)
    (it,) = sc.quiet(tmp_path)["items"]
    assert not it["new"] and not it["ended"]
    sc.save_quiet([_item(inds=("cpi", "core"))], "b2", tmp_path)
    (it,) = sc.quiet(tmp_path)["items"]
    assert it["new"]
    sc.save_quiet([_item(inds=("cpi", "core"))], "b3", tmp_path)
    assert sc.quiet(tmp_path)["items"][0]["new"]  # until dealt with, not just for one build
    sc.set_ended(it["id"], True, tmp_path)
    (it,) = sc.quiet(tmp_path)["items"]
    assert it["ended"] and not it["new"]
    assert sc.notes(tmp_path)["cpi"]["FRA"] == [{"source_id": "oecd", "last": "2025-12-01", "freq": "M", "ended": True, "why": None, "others": 1}]
    sc.save_quiet([_item(last="2026-02-01")], "b4", tmp_path)  # it moved, then stopped again
    assert not sc.quiet(tmp_path)["items"][0]["ended"]
    with pytest.raises(ValueError):
        sc.set_ended("nothing", True, tmp_path)


def test_figures_known_to_have_ended_say_why(tmp_path):
    it = _item("2023-02-01", ("m_ppi_yoy", "m_cpi_yoy"))
    it["source_id"] = "oecd_kei"
    sc.save_quiet([it], "b1", tmp_path)
    ended, other = sorted(sc.quiet(tmp_path)["items"], key=lambda i: not i.get("why"))
    assert ended["ended"] and not ended["new"] and [m["indicator_id"] for m in ended["members"]] == ["m_ppi_yoy"]
    assert not other["ended"] and [m["indicator_id"] for m in other["members"]] == ["m_cpi_yoy"] and ended["id"] != other["id"]
    with pytest.raises(ValueError):
        sc.set_ended(ended["id"], False, tmp_path)
    assert all("stopped publishing" in n["why"] for found in sc.notes(tmp_path)["m_ppi_yoy"].values() for n in found)
    it["members"][0]["last"] = it["last"] = "2026-01-01"  # went on, then stopped again: raised anew
    sc.save_quiet([it], "b2", tmp_path)
    assert not any(i.get("why") for i in sc.quiet(tmp_path)["items"])


def test_the_ended_list_names_real_sources():
    from worldmodel_contract import catalogue

    known = {s.id for s in catalogue.sources().values()}
    assert catalogue.ended_figures() and all(e["source"] in known and e["why"] and e["indicators"] for e in catalogue.ended_figures())


def test_words():
    assert sc.plain_period("2025-12-01", "M") == "December 2025"
    assert sc.plain_period("2025-10-01", "Q") == "Q4 2025" and sc.plain_period("2016-01-01", "A") == "2016"
    assert sc.looks_like_index("index, 2015 = 100") and sc.looks_like_index("constant 2021 US$")
    assert not sc.looks_like_index("thousand tonnes") and not sc.looks_like_index(None)
