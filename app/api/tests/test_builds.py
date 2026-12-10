"""Data > Builds: the kept builds, their step times, and going back to an earlier one."""

import json

import duckdb
import pytest

from worldmodel_contract import SCHEMA_VERSION
from worldmodel_api import builds


def _build(folder, name, schema=SCHEMA_VERSION):
    con = duckdb.connect(str(folder / name))
    con.execute("CREATE TABLE meta (key VARCHAR, value VARCHAR)")
    con.execute("INSERT INTO meta VALUES ('schema_version', ?)", [schema])
    con.close()


@pytest.fixture()
def home(tmp_path):
    b, r = tmp_path / "warehouse" / "builds", tmp_path / "warehouse" / "reports"
    b.mkdir(parents=True)
    r.mkdir(parents=True)
    _build(b, "20261207T035135Z.duckdb", "1.0.0")
    _build(b, "20261208T060915Z.duckdb")
    _build(b, "20261210T023745Z.duckdb")
    (b / "20261210T015812Z.failed.duckdb").write_bytes(b"x")
    (tmp_path / "warehouse" / "CURRENT").write_text("20261210T023745Z.duckdb\n")
    (r / "20261210T023745Z.md").write_text(
        "| build:timing | build | info | Took 14.8 min: crowd 344 s, dbt models and tests 253 s, sources 149 s |\n")
    (r / "20261210T015812Z.timing.json").write_text(json.dumps(
        {"build_id": "20261210T015812Z", "status": "failed", "seconds": 252, "steps": {"sources": 142, "dbt models and tests": 110}}))
    (r / "20261208T060915Z.md").write_text("no timing here\n")
    return tmp_path


def test_listing_reads_step_times_from_json_or_report(home):
    d = builds.listing(home)
    by = {b["build_id"]: b for b in d["builds"]}
    assert d["live"] == "20261210T023745Z" and not d["went_back"]
    assert by["20261210T023745Z"]["status"] == "live" and by["20261210T023745Z"]["steps"]["crowd"] == 344
    assert by["20261210T015812Z"]["status"] == "failed" and not by["20261210T015812Z"]["usable"]
    assert by["20261208T060915Z"]["usable"] and by["20261208T060915Z"]["steps"] is None
    assert not by["20261207T035135Z"]["usable"] and "older version" in by["20261207T035135Z"]["why_not"]
    assert [h["build_id"] for h in d["history"]] == ["20261210T015812Z", "20261210T023745Z"]


def test_go_back_rewrites_the_pointer(home):
    d = builds.use("20261208T060915Z", home)
    assert (home / "warehouse" / "CURRENT").read_text().strip() == "20261208T060915Z.duckdb"
    assert d["went_back"] and d["live"] == "20261208T060915Z"
    for bad in ("20261207T035135Z", "20261210T015812Z", "../x", "20200101T000000Z"):
        with pytest.raises(ValueError):
            builds.use(bad, home)
    assert (home / "warehouse" / "CURRENT").read_text().strip() == "20261208T060915Z.duckdb"


def test_warm_up_asks_for_the_slow_pages():
    from worldmodel_api import main, warmup

    took = warmup.warm_once(main.app, ["/api/v1/scorecard", "/api/v1/no-such-call"])
    assert list(took) == ["/api/v1/scorecard"]
