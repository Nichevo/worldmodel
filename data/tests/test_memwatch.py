"""The memory record of a run (worldmodel_data.memwatch) and how Data status reads it (worldmodel_api.memory_runs)."""

import json
import time

import duckdb
import pytest

from worldmodel_data import memwatch


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(memwatch, "SAMPLE_S", 0.05)
    monkeypatch.setattr(memwatch, "SAVE_S", 0.1)
    monkeypatch.setattr(memwatch, "POINT_S", 0.05)
    monkeypatch.setattr(memwatch, "TRIVIAL_S", 0)  # keep even tiny runs


def _only(home):
    files = list(memwatch.folder(home).glob("*.json"))
    assert len(files) == 1, files
    return files[0], json.loads(files[0].read_text())


def test_stages_peaks_and_duckdb_share(tmp_path, quick):
    with memwatch.watching(tmp_path, "build", ["build"]) as w:
        assert w is not None
        with memwatch.watching(tmp_path, "load") as inner:  # a command run by another is part of its record
            assert inner is w
        memwatch.begin("fetch: alpha")
        memwatch.lane("slow_site", True)
        big = bytearray(300 * 1024 ** 2)  # 300 MB held during this stage
        time.sleep(0.3)
        del big
        memwatch.lane("slow_site", False)
        memwatch.begin("build: sources")
        con = duckdb.connect(str(tmp_path / "x.duckdb"))
        db = memwatch.add_db(con)
        con.execute("CREATE TABLE t AS SELECT range i, random() r FROM range(3000000)")
        time.sleep(0.4)
        memwatch.drop_db(db)
        con.close()
        memwatch.ended("build: sources")
        (tmp_path / "x.duckdb").rename(tmp_path / "y.duckdb")  # the file is not held open by the watcher
        assert memwatch.summary()["peak"] > 0
    assert memwatch.current() is None
    _, d = _only(tmp_path)
    assert d["status"] == "ok" and d["finished_at"]
    names = {s["name"]: s for s in d["stages"]}
    assert names["fetch: alpha"]["peak"] >= 300 * 1024 ** 2
    assert names["fetch: alpha"]["with"] == ["slow_site"]
    assert names["build: sources"]["peak_db"] and names["build: sources"]["peak_db"] > 0
    assert d["db_limit"] and d["pc_total"] and d["low_free"]
    assert d["points"]


def test_a_failed_run_is_marked_and_a_stopped_one_left_as_it_was(tmp_path, quick):
    import typer

    with pytest.raises(typer.Exit):
        with memwatch.watching(tmp_path, "refresh"):
            memwatch.begin("fetch: beta")
            raise typer.Exit(1)
    _, d = _only(tmp_path)
    assert d["status"] == "failed"


def test_quick_small_runs_are_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(memwatch, "SAVE_S", 0.0)
    with memwatch.watching(tmp_path, "refresh --due"):
        pass
    assert not list(memwatch.folder(tmp_path).glob("*.json"))


def test_switched_off(tmp_path, quick):
    (tmp_path / "user").mkdir()
    (tmp_path / "user" / "settings.json").write_text(json.dumps({"memory_record": False}))
    from worldmodel_contract import local

    if local.load_settings(tmp_path).get("memory_record", True):
        pytest.skip("settings are kept elsewhere in this set-up")
    with memwatch.watching(tmp_path, "build") as w:
        assert w is None
    assert not memwatch.folder(tmp_path).exists()


def test_words():
    line = memwatch.words({"peak": 24 * memwatch.GB, "peak_stage": "build: dbt models and tests", "peak_db": None,
                           "pc_total": 94 * memwatch.GB, "low_free": 3 * memwatch.GB})
    assert "24.0 GB" in line and "dbt" in line and "SHORT OF MEMORY" in line


def test_a_real_build_notes_steps_dbt_models_and_duckdb(tmp_path, monkeypatch, quick):
    from typer.testing import CliRunner

    from test_pipeline import fetch_all
    from worldmodel_data.cli import app
    from worldmodel_data.config import Paths

    home = Paths(tmp_path / "var")
    monkeypatch.setenv("WORLDMODEL_HOME", str(home.home))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    fetch_all(home)
    res = CliRunner().invoke(app, ["build"])
    assert res.exit_code == 0, res.output
    assert "Memory: highest" in res.output
    _, d = _only(home.home)
    names = {s["name"] for s in d["stages"]}
    assert {"build: sources", "build: dbt models and tests", "build: checks"} <= names
    assert any(n.startswith("after: ") for n in names)
    assert not d["peak_stage"].endswith("between steps") or "between" in max(d["stages"], key=lambda s: s["peak"])["name"]
    assert d["models"] and all(m["peak"] > 0 and "seconds" in m for m in d["models"])
    # the log record points at the memory file
    from worldmodel_contract import local

    rec = local.read_refresh_log(home.home)[-1]
    assert rec["memory"]["file"] == _only(home.home)[0].name

    from worldmodel_api import memory_runs

    got = memory_runs.listing(home.home)
    assert got["runs"][0]["state"] == "finished" and got["newest"]["stages"] and got["newest"]["models"]
