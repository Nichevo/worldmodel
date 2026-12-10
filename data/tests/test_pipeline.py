"""End to end on small fixtures: fetch, vintages, build, gates, swap, failure handling."""

import json
import gzip
from pathlib import Path

import duckdb
import pytest

from worldmodel_data.build import BuildFailed, build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def home(tmp_path):
    return Paths(tmp_path / "var")


def fetch_all(home: Paths, wpp_dir: Path = FIXTURES / "un_wpp"):
    store = VintageStore(home)
    wpp, new_wpp = CONNECTORS["un_wpp"]().ingest(store, wpp_dir)
    imf, new_imf = CONNECTORS["imf_weo"]().ingest(store, FIXTURES / "imf_weo")
    return wpp, imf, new_wpp, new_imf


def test_fetch_stores_vintages_and_skips_unchanged(home):
    wpp, imf, new_wpp, new_imf = fetch_all(home)
    assert (wpp.vintage, imf.vintage) == ("2024", "2015-04")
    assert new_wpp and new_imf and wpp.row_count > 1000
    assert (home.home / wpp.raw_dir / "WPP2024_Demographic_Indicators_Medium.csv.gz").exists()
    staged = duckdb.sql(f"SELECT * FROM '{home.vintages / 'un_wpp' / '2024' / 'observations.parquet'}'")
    assert {"pop_total", "tfr", "pop_by_age_sex", "pop_share_65_plus"} <= {r[0] for r in staged.select("indicator_id").distinct().fetchall()}
    # Same content again: no new vintage.
    _, _, again_wpp, again_imf = fetch_all(home)
    assert not again_wpp and not again_imf


def test_build_passes_gates_and_goes_live(home):
    fetch_all(home)
    result = build(home)
    assert home.current_build() == result.path
    con = duckdb.connect(str(result.path), read_only=True)
    meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
    assert meta["schema_version"]
    world, = con.execute("""SELECT value FROM series WHERE entity_id = 'world' AND indicator_id = 'pop_total'
        AND period_start = DATE '2023-01-01'""").fetchone()
    assert 8.0e9 < world < 8.2e9
    eu = con.execute("""SELECT value, members_total, coverage FROM series WHERE entity_id = 'eu'
        AND indicator_id = 'pop_total' AND period_start = DATE '2023-01-01'""").fetchone()
    assert eu[1] == 27 and eu[2] == pytest.approx(1.0) and 4.4e8 < eu[0] < 4.6e8
    statuses = dict(con.execute("SELECT status, count(*) FROM build_checks GROUP BY 1").fetchall())
    assert statuses.get("fail", 0) == 0
    assert not {r[0] for r in con.execute("SELECT schema_name FROM information_schema.schemata").fetchall()} & {"src", "int"}


def test_failed_gate_keeps_previous_build(home, tmp_path):
    fetch_all(home)
    good = build(home).path

    # A new WPP vintage that has lost China: the world total no longer adds up.
    broken = tmp_path / "broken_wpp"
    broken.mkdir()
    for f in (FIXTURES / "un_wpp").iterdir():
        with gzip.open(f, "rt") as src, gzip.open(broken / f.name, "wt") as dst:
            for line in src:
                if ",156,,CHN," not in line:
                    dst.write(line)
    CONNECTORS["un_wpp"]().ingest(VintageStore(home), broken, release="2024")

    with pytest.raises(BuildFailed) as exc:
        build(home)
    assert home.current_build() == good
    report = exc.value.report.read_text()
    assert "assert_world_population_matches_countries" in report
    assert "## Failing rows: dbt:assert_world_population_matches_countries" in report  # shows what broke
    assert list(home.builds.glob("*.failed.duckdb"))
    failed = {f["check_id"]: f for f in exc.value.failures}
    assert failed["dbt:assert_world_population_matches_countries"]["examples"]  # recorded for the Problems list


def test_failed_build_is_logged_with_its_checks_and_repeats(home, tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from worldmodel_contract import local
    from worldmodel_data.cli import app

    monkeypatch.setenv("WORLDMODEL_HOME", str(home.home))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    fetch_all(home)
    broken = tmp_path / "broken_wpp"
    broken.mkdir()
    for f in (FIXTURES / "un_wpp").iterdir():
        with gzip.open(f, "rt") as src, gzip.open(broken / f.name, "wt") as dst:
            dst.writelines(line for line in src if ",156,,CHN," not in line)
    CONNECTORS["un_wpp"]().ingest(VintageStore(home), broken, release="2024")
    runner = CliRunner()
    runner.invoke(app, ["build"])
    out = runner.invoke(app, ["build"])
    assert out.exit_code == 1
    assert "Totals do not add up" in out.output and "2 times since" in out.output
    assert "| Check | Kind |" not in out.output and len(out.output.splitlines()) < 60  # a summary, not the report
    p = next(p for p in local.problems(home.home) if p.get("check_id") == "dbt:assert_world_population_matches_countries")
    assert p["open"] and p["times"] == p["in_a_row"] == 2


def test_refresh_skips_downloads_the_server_says_are_unchanged(home):
    import httpx

    served = []

    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        etag = f'"{name}-v1"'
        if request.headers.get("if-none-match") == etag:
            return httpx.Response(304, headers={"ETag": etag})
        if not (FIXTURES / "un_wpp" / name).exists():
            return httpx.Response(404)  # the optional other-variants file: only warns
        served.append(name)
        return httpx.Response(200, content=(FIXTURES / "un_wpp" / name).read_bytes(), headers={"ETag": etag})

    store = VintageStore(home)
    first, new = CONNECTORS["un_wpp"](httpx.Client(transport=httpx.MockTransport(handler))).ingest(store)
    assert new and len(served) == 2
    again, new_again = CONNECTORS["un_wpp"](httpx.Client(transport=httpx.MockTransport(handler))).ingest(store)
    assert not new_again and again.vintage == first.vintage
    assert len(served) == 2  # nothing downloaded the second time


def test_busy_server_is_tried_again(home, monkeypatch, tmp_path):
    import httpx

    from worldmodel_data.connectors import base

    waits, calls = [], []
    monkeypatch.setattr(base.time, "sleep", waits.append)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "7"} if len(calls) == 1 else {})
        return httpx.Response(200, content=b"ok")

    conn = CONNECTORS["imf_weo_history"](httpx.Client(transport=httpx.MockTransport(handler)))
    conn.get("https://example.org/file", tmp_path / "file")
    assert (tmp_path / "file").read_bytes() == b"ok" and waits == [7, base.RETRY_WAITS[1]]


def test_build_logs_changes_disk_and_storage(home, monkeypatch):
    import json

    from typer.testing import CliRunner

    from worldmodel_contract import local
    from worldmodel_data.cli import app

    monkeypatch.setenv("WORLDMODEL_HOME", str(home.home))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    fetch_all(home)
    runner = CliRunner()
    first = runner.invoke(app, ["build"])
    assert first.exit_code == 0, first.output
    assert "Whole data folder:" in first.output
    second = runner.invoke(app, ["build", "--force"])
    assert second.exit_code == 0, second.output
    log = [json.loads(line) for line in local.refresh_log_path(home.home).read_text().splitlines()]
    assert [r["kind"] for r in log] == ["build", "build"]
    wpp = {s["source_id"]: s for s in log[0]["sources"]}["un_wpp"]
    assert wpp["added"] == wpp["rows"] > 1000
    again = {s["source_id"]: s for s in log[1]["sources"]}["un_wpp"]
    assert again["added"] == again["changed"] == again["removed"] == 0
    assert log[1]["disk"]["builds"] > 0 and log[1]["checks"]["fail"] == 0
    report = (home.reports / f"{log[1]['build_id']}.md").read_text()
    assert "## Storage" in report
    assert "build:timing" in report and "dbt models and tests" in report  # how long each step took
    assert [r["build_id"] for r in local.read_refresh_log(home.home)] == [r["build_id"] for r in log]

    # Nothing new since then: the build is skipped and the live one kept.
    live = home.current_build()
    third = runner.invoke(app, ["build"])
    assert third.exit_code == 0, third.output
    assert "Nothing new since build" in third.output
    assert home.current_build() == live
    last = json.loads(local.refresh_log_path(home.home).read_text().splitlines()[-1])
    assert last["build_skipped"] and last["build_id"] == live.stem and last["status"] == "ok"
    # Switched off in Settings: it builds again.
    (home.home / "user").mkdir(exist_ok=True)
    (home.home / "user" / "settings.json").write_text(json.dumps({"build_reuse": False}))
    fourth = runner.invoke(app, ["build"])
    assert fourth.exit_code == 0 and "Nothing new" not in fourth.output and home.current_build() != live


def test_free_space_keeps_the_newest_downloads(home):
    from worldmodel_contract import local

    for stamp in ("20250101T000000Z", "20250601T000000Z", "20260101T000000Z"):
        d = home.raw / "imf_weo" / "2025-10" / stamp
        d.mkdir(parents=True)
        (d / "a.xls").write_bytes(b"x" * 10)
    assert [f["fetched"] for f in local.freeable_raw(home.home)] == ["20250101T000000Z"]
    assert local.free_raw(home.home)["freed_bytes"] == 10
    assert sorted(p.name for p in (home.raw / "imf_weo" / "2025-10").iterdir()) == ["20250601T000000Z", "20260101T000000Z"]


def test_upgrade_rebuilds_an_older_format_only(home, monkeypatch):
    from typer.testing import CliRunner

    from worldmodel_data.cli import app

    monkeypatch.setenv("WORLDMODEL_HOME", str(home.home))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    runner = CliRunner()
    assert "No live warehouse" in runner.invoke(app, ["upgrade"]).output
    fetch_all(home)
    assert runner.invoke(app, ["build"]).exit_code == 0
    first = home.current_build()
    assert "nothing to rebuild" in runner.invoke(app, ["upgrade"]).output
    con = duckdb.connect(str(first))
    con.execute("UPDATE meta SET value = '1.0.0' WHERE key = 'schema_version'")
    con.close()
    out = runner.invoke(app, ["upgrade"])
    assert out.exit_code == 0 and "rebuilding" in out.output, out.output
    assert home.current_build() != first


def test_value_outside_the_bounds_is_left_out_not_fatal(home, tmp_path):
    """One slip in a source (here NZ fertility of 166.7 instead of 1.667) is left out and
    reported as a warning; the rest of the build goes live."""
    slipped = tmp_path / "slipped_wpp"
    slipped.mkdir()
    for f in (FIXTURES / "un_wpp").iterdir():
        with gzip.open(f, "rt") as src, gzip.open(slipped / f.name, "wt") as dst:
            for line in src:
                dst.write(line.replace(",2023,5172.836,2569.512,2603.323,0.83,59.236,11.451,1.66712,",
                                       ",2023,5172.836,2569.512,2603.323,0.83,59.236,11.451,166.712,"))
    fetch_all(home, slipped)
    result = build(home)
    con = duckdb.connect(str(result.path), read_only=True)
    assert con.execute("SELECT count(*) FROM series WHERE entity_id = 'NZL' AND indicator_id = 'tfr' "
                       "AND year(period_start) = 2023").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM series WHERE entity_id = 'NZL' AND indicator_id = 'tfr'").fetchone()[0] > 0
    status, examples = next((c.status, c.examples) for c in result.checks if c.check_id == "out_of_bounds")
    assert status == "warn" and "un_wpp tfr NZL" in examples[0]


def test_failing_rows_are_summed_up_by_measure(tmp_path):
    import duckdb

    from worldmodel_data import build as build_mod, gates

    db = tmp_path / "t.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE o AS SELECT 'world_prison_brief' AS source_id, 'wpb_total' AS indicator_id, "
                "'C' || lpad(i::VARCHAR, 3, '0') AS entity_id, DATE '2026-01-01' AS period_start FROM range(200) t(i)")
    con.close()
    c = gates.Check("dbt:unique", "dbt_test", "fail", "200 failing row(s)")
    build_mod._sample_failures(db, [c], {id(c): "SELECT * FROM o"})
    assert c.examples[0] == "world_prison_brief wpb_total: 200 row(s) in 200 place(s) (C000, C001, C002 and 197 more), 2026"
    assert len(c.examples) < 10


def test_group_totals_may_pass_the_one_country_bound(home, monkeypatch):
    """The upper bound of a summed count is set for one country; a region adding up its
    countries (heritage sites in the Americas went past 200) must not fail the build."""
    from worldmodel_data.connectors import tourism

    real = tourism.indicator

    def tight(id, *a, **kw):
        if id == "heritage_sites":
            kw["bounds"] = (0, 3)   # NZL has 3 in the fixture, NZL + AUS together 4
        return real(id, *a, **kw)

    monkeypatch.setattr(tourism, "indicator", tight)
    store = VintageStore(home)
    CONNECTORS["un_wpp"]().ingest(store, FIXTURES / "un_wpp")
    CONNECTORS["unesco_heritage"]().ingest(store, FIXTURES / "unesco_heritage")
    result = build(home)
    con = duckdb.connect(str(result.path), read_only=True)
    over = con.execute("SELECT count(*) FROM series WHERE indicator_id = 'heritage_sites' AND is_aggregate "
                       "AND value > 3").fetchone()[0]
    assert over > 0
    assert not [c for c in result.checks if c.status == "fail"]


def test_indicator_a_source_dropped_is_kept_from_its_older_vintage(tmp_path):
    """Rows of every vintage go into the build, so an indicator that only an older vintage
    lists must still be in the indicators table (else its rows point at nothing)."""
    import json

    from worldmodel_data.build import all_indicators
    from worldmodel_data.vintage_store import Manifest

    paths = Paths(tmp_path / "var")

    def vintage(name: str, ids: list[str]) -> Manifest:
        folder = paths.vintages / "world_bank_wdi" / name
        folder.mkdir(parents=True)
        (folder / "indicators.json").write_text(json.dumps([
            {"id": i, "name": i.replace("_", " "), "description": "", "domain": "environment", "unit": "%",
             "aggregation": {"method": "none"}, "bounds": [0, 100],
             "sources": [{"source_id": "world_bank_wdi", "series": i.upper()}]} for i in ids]), encoding="utf-8")
        return Manifest("world_bank_wdi", name, name, name, "", "", "")

    old = vintage("v1", ["test_sea_share", "test_land_share"])
    new = vintage("v2", ["test_land_share"])
    got = {i.id: i for i in all_indicators(paths, [new], [old, new])}
    assert "test_sea_share" in got and "test_land_share" in got
    assert len(got["test_land_share"].sources) == 1


def test_series_a_source_stopped_publishing_is_carried_forward(tmp_path):
    """A carried series missing from a new download keeps its rows from the newest vintage that had it,
    so the shrinkage gate does not stop the build and the app keeps the last published figures."""
    import json
    from datetime import datetime, timezone

    import pyarrow.parquet as pq

    from worldmodel_data.connectors.base import Connector
    from worldmodel_data.vintage_store import Manifest

    class Fake(Connector):
        source_id = "world_bank_wdi"
        carried_series = {"test_sea": "stopped"}

        def default_release(self, fetched_at): return "r"
        def download(self, raw_dir, release): return ""
        def release_from_files(self, files): return None

        def stage(self, con, raw_dir, release, vintage):
            ids = json.loads((raw_dir / "ids.json").read_text())
            self.listed_indicators = [{"id": i, "name": i} for i in ids]
            rows = " UNION ALL ".join(
                f"SELECT 'world_bank_wdi' AS source_id, '{vintage}' AS vintage, 'iso3' AS scheme, 'NZL' AS source_code, "
                f"'{i}' AS indicator_id, DATE '2020-01-01' AS period_start, 'A' AS freq, '' AS breakdown, "
                f"'central' AS variant, 1.5 AS value, 'E' AS status" for i in ids)
            return rows

    store = VintageStore(Paths(tmp_path / "var"))

    def stage(name: str, ids: list[str], when: str) -> Path:
        raw = store.new_raw_dir("world_bank_wdi", name, datetime.fromisoformat(when))
        (raw / "ids.json").write_text(json.dumps(ids))
        m = Manifest("world_bank_wdi", name, name, when, "", "", str(raw.relative_to(store.paths.home)))
        conn = Fake()
        conn._stage_vintage(store, m)
        return store.vintage_dir("world_bank_wdi", name)

    stage("v1", ["test_sea", "test_land"], datetime(2026, 10, 1, tzinfo=timezone.utc).isoformat())
    new = stage("v2", ["test_land"], datetime(2026, 11, 1, tzinfo=timezone.utc).isoformat())
    rows = pq.read_table(new / "observations.parquet").to_pylist()
    assert {(r["indicator_id"], r["vintage"]) for r in rows} == {("test_sea", "v2"), ("test_land", "v2")}
    assert {i["id"] for i in json.loads((new / "indicators.json").read_text())} == {"test_sea", "test_land"}


def test_prune_clears_files_left_by_stopped_builds(home):
    from worldmodel_data.build import _prune

    home.builds.mkdir(parents=True)
    for name in ("20261124T034056Z.duckdb.tmp", "20261124T034056Z.duckdb.tmp.wal", "20261125T072353Z.duckdb.compact",
                 "20261207T025606Z.duckdb", "20261208T060915Z.duckdb",
                 "20261208T070000Z.duckdb.tmp"):  # a build running now, newer than the live one
        (home.builds / name).write_bytes(b"x")
    _prune(home)
    assert sorted(p.name for p in home.builds.iterdir()) == ["20261207T025606Z.duckdb", "20261208T060915Z.duckdb",
                                                              "20261208T070000Z.duckdb.tmp"]


def test_prune_keeps_the_build_the_app_went_back_to(home):
    from worldmodel_data.build import KEEP_BUILDS, _prune, write_timing

    home.builds.mkdir(parents=True)
    names = [f"2026120{d}T000000Z.duckdb" for d in range(1, 9)]
    for n in names:
        (home.builds / n).write_bytes(b"x")
    home.current_pointer.write_text(names[0] + "\n")  # went back to the oldest
    _prune(home)
    assert sorted(p.name for p in home.builds.iterdir()) == sorted([names[0], *names[-KEEP_BUILDS:]])
    home.reports.mkdir(parents=True, exist_ok=True)
    write_timing(home, "20261208T000000Z", "ok", {"crowd": 12.34, "sources": 5.0}, [("series", 3.21)])
    t = json.loads((home.reports / "20261208T000000Z.timing.json").read_text())
    assert t["seconds"] == 17.3 and t["steps"]["crowd"] == 12.3 and t["dbt_slowest"] == [["series", 3.2]]
