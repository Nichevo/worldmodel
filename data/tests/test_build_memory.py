"""A rebuild's memory: the limit from Settings reaches DuckDB in every part, and group totals worked out in
parts are the same as in one go."""

import json
import threading

import duckdb

from test_pipeline import fetch_all
from worldmodel_data import build as b
from worldmodel_data import memwatch
from worldmodel_data.config import Paths

KEY = "entity_id, indicator_id, period_start, freq, breakdown, variant, source_id"


def _aggregates(home, monkeypatch, parts):
    model = b.DBT_DIR / "models" / "intermediate" / "int_aggregates.sql"
    assert "var('aggregate_parts', 16)" in model.read_text()
    from dbt.cli.main import dbtRunner

    real = dbtRunner.invoke
    monkeypatch.setattr(dbtRunner, "invoke", lambda self, args, **kw: real(
        self, [*args, "--vars", json.dumps({"aggregate_parts": parts})], **kw))
    path = b.build(home, reuse=False).path
    monkeypatch.setattr(dbtRunner, "invoke", real)
    with duckdb.connect(str(path), read_only=True) as con:
        return con.execute(f"SELECT {KEY}, * EXCLUDE ({KEY}) FROM aggregates ORDER BY ALL").fetchall()


def _same(x, y):
    if isinstance(x, float) and isinstance(y, float):  # sums in parallel can differ in the last bits
        return abs(x - y) <= 1e-9 * max(abs(x), abs(y))
    return x == y


def test_parts_put_together_are_the_whole(tmp_path, monkeypatch):
    rows = []
    for n in (1, 16):
        home = Paths(tmp_path / str(n))
        fetch_all(home)
        rows.append(_aggregates(home, monkeypatch, n))
    one, many = rows
    assert len(one) == len(many) > 1000
    assert {r[1] for r in one} >= {"pop_total"}
    assert all(_same(x, y) for a, c in zip(one, many) for x, y in zip(a, c))


def test_limit_from_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    home = Paths(tmp_path / "var")
    monkeypatch.setattr(memwatch, "system_memory", lambda: {"total": 94 * memwatch.GB, "free": 40 * memwatch.GB})
    assert b.memory_limit(home) == "24GiB"
    (home.home / "user").mkdir(parents=True)
    for gb, want in ((0, None), (10, "10GiB"), (90, None)):  # off; as set; over DuckDB's own 80%
        (home.home / "user" / "settings.json").write_text(json.dumps({"build_memory_gb": gb}))
        assert b.memory_limit(home) == want


def test_every_part_of_a_build_keeps_to_the_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "memory_limit", lambda paths: "2GiB")
    seen = []
    first = threading.Lock()  # dbt's models finish on several threads at once: only the first to finish looks
    real_db = memwatch.dbt_models

    def spy(con):
        seen.append(con.execute("SELECT current_setting('memory_limit')").fetchall()[0][0])

    def dbt_models(path):
        cm = real_db(path)

        class Wrapped:
            def __enter__(self):
                inner = cm.__enter__()

                def cb(event):
                    if event.info.name == "NodeFinished" and first.acquire(blocking=False):
                        with duckdb.connect(str(path)) as con:
                            spy(con)
                    inner(event)
                return cb

            def __exit__(self, *a):
                return cm.__exit__(*a)
        return Wrapped()

    monkeypatch.setattr(memwatch, "add_db", spy)
    monkeypatch.setattr(memwatch, "drop_db", lambda h: None)
    monkeypatch.setattr(memwatch, "dbt_models", dbt_models)
    home = Paths(tmp_path / "var")
    fetch_all(home)
    b.build(home)
    assert seen == ["2.0 GiB"] * 3  # reading the sources, dbt, the steps after


def test_out_of_memory_says_what_to_do():
    assert "Settings > Speed" in b._memory_hint("Out of Memory Error: Allocation failure", "24GiB")
    assert b._memory_hint("Binder Error", "24GiB") == ""
