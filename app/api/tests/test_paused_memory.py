"""A query that runs out of the DuckDB room kept while the GPU is paused runs again with the usual room (core.rows);
the years each indicator has are counted without count(DISTINCT ...) (routes/indicators.py)."""

import duckdb
import pytest

from worldmodel_api import core, slim, warehouse


@pytest.fixture()
def paused():
    was = warehouse.MEMORY_LIMIT
    yield
    warehouse.MEMORY_LIMIT = was
    o = core.warehouse.current()
    o.meta.pop("_memory", None)
    warehouse._set_memory(o)


def _limit() -> str:
    return core.rows("SELECT current_setting('memory_limit') AS m")[0]["m"]


def test_out_of_room_runs_again_with_more(paused, monkeypatch):
    usual = _limit()
    warehouse.MEMORY_LIMIT = slim.PAUSED_DB
    o = core.warehouse.current()
    o.meta.pop("_memory", None)
    warehouse._set_memory(o)
    assert _limit() != usual
    seen = []
    real = core._fetch

    def once_short(cur, sql, params):
        seen.append(cur.execute("SELECT current_setting('memory_limit')").fetchone()[0])
        if len(seen) == 1:
            raise duckdb.OutOfMemoryException("Out of Memory Error: failed to pin block")
        return real(cur, sql, params)

    monkeypatch.setattr(core, "_fetch", once_short)
    assert core.rows("SELECT 1 AS x") == [{"x": 1}]
    assert seen[0] != seen[1] and seen[1] == usual  # the second try had DuckDB's usual room
    monkeypatch.setattr(core, "_fetch", real)
    assert _limit() == seen[0]  # and the pause's limit is back


def test_out_of_room_without_pause_is_raised(paused, monkeypatch):
    warehouse.MEMORY_LIMIT = None

    def short(cur, sql, params):
        raise duckdb.OutOfMemoryException("Out of Memory Error")

    monkeypatch.setattr(core, "_fetch", short)
    with pytest.raises(duckdb.OutOfMemoryException):
        core.rows("SELECT 1")


def test_years_match_the_old_distinct_counts():
    from worldmodel_api.routes import indicators

    old = core.rows("""
        SELECT s.indicator_id, year(s.period_start) AS y,
            count(DISTINCT s.entity_id) FILTER (WHERE s.status <> 'P' AND e.type = 'country') AS ec,
            count(DISTINCT s.entity_id) FILTER (WHERE s.status <> 'P') AS ea,
            count(DISTINCT s.entity_id) FILTER (WHERE s.status = 'P' AND e.type = 'country') AS pc,
            count(DISTINCT s.entity_id) FILTER (WHERE s.status = 'P') AS pa
        FROM series s JOIN entities e USING (entity_id)
        WHERE s.variant = 'central' AND s.breakdown = ''
        GROUP BY 1, 2 ORDER BY 1, 2""")
    assert old
    got = indicators._indicator_years_now()
    for iid in {r["indicator_id"] for r in old}:
        rs = [r for r in old if r["indicator_id"] == iid]
        assert got[iid]["from"] == rs[0]["y"]
        countries = any(r["ec"] or r["pc"] for r in rs)
        k = "ec" if countries else "ea"
        e = [0] * (rs[-1]["y"] - rs[0]["y"] + 1)
        for r in rs:
            e[r["y"] - rs[0]["y"]] = r[k]
        while e and not e[-1]:
            e.pop()
        assert got[iid]["e"] == e
