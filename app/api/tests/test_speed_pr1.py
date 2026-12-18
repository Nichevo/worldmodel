"""Speed changes of Dec 2026: series-many in one query, DuckDB's thread count, orjson answers."""

import json

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, jsonroute, main, warehouse
from worldmodel_api.routes import data
from worldmodel_api.warehouse import SAMPLE, Warehouse


@pytest.fixture(scope="module")
def client():
    core.warehouse = Warehouse(str(SAMPLE))
    with TestClient(main.app) as c:
        yield c


def test_series_many_gives_what_series_gives_one_by_one(client):
    ids = [r["indicator_id"] for r in core.rows("SELECT indicator_id FROM indicators ORDER BY 1")][:59] + ["no_such"]
    for params in ({"entities": "NZL,AUS,world"}, {"entities": "NZL,JPN", "start": 2000, "end": 2010}, {}):
        got = client.get("/api/v1/series-many", params={"indicators": ",".join(ids), **params}).json()
        assert set(got) == set(ids)
        for i in ids:
            one = data._series(i, params.get("entities"), None, params.get("start"), params.get("end"),
                               None, "", "central", True, None) if i != "no_such" else []
            assert got[i] == json.loads(json.dumps(one, default=str)), i


def test_series_many_asks_yearly_figures_in_one_query(client):
    ids = [r["indicator_id"] for r in core.rows("SELECT indicator_id FROM indicators WHERE frequency = 'A' ORDER BY 1 LIMIT 20")]
    got = client.get("/api/v1/series-many", params={"indicators": ",".join(ids), "entities": "NZL"})
    timing = got.headers.get("server-timing", "")
    if "queries=" in timing:  # counted when the Speed setting speed_queries is on (the default)
        n = int(timing.split("queries=")[1].split()[0].strip('"'))
        assert n <= 3, timing  # was 2-4 per indicator


def test_thread_count_follows_the_setting(monkeypatch):
    w = Warehouse(str(SAMPLE))
    monkeypatch.setenv("WORLDMODEL_DB_THREADS", "3")
    cur = w.cursor()
    assert cur.execute("SELECT current_setting('threads')").fetchone()[0] == 3
    monkeypatch.setenv("WORLDMODEL_DB_THREADS", "2")
    w._checked = 0.0  # as after RECHECK seconds
    assert w.cursor().execute("SELECT current_setting('threads')").fetchone()[0] == 2
    assert warehouse.db_threads() == 2


def test_orjson_answers_match_and_fall_back():
    if jsonroute.orjson is None:
        pytest.skip("orjson not installed")
    big = {"n": 2 ** 70, "rows": [1.5, float("nan")]}  # orjson refuses integers past 64 bits: json.dumps takes over
    assert json.loads(jsonroute.encode(big)) == {"n": 2 ** 70, "rows": [1.5, None]}
    import numpy as np

    assert json.loads(jsonroute.encode({"v": np.float64(2.5), "i": np.int64(3)})) == {"v": 2.5, "i": 3}
