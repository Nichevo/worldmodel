from datetime import date

from worldmodel_contract import SCHEMA_VERSION, catalogue, is_compatible
from worldmodel_contract.queries import SeriesQuery, series_sql, stream_query


def test_catalogues_are_consistent():
    assert catalogue.validate() == []


def test_crosswalk_covers_the_world():
    ents = catalogue.entities()
    countries = [e for e in ents.values() if e.type == "country"]
    assert len(countries) >= 240
    world = {m["member_id"] for m in catalogue.memberships() if m["group_id"] == "world"}
    assert {"NZL", "CHN", "XKX", "TWN"} <= world
    assert not any(ents[m].type == "historical_country" for m in world)


def test_no_text_in_the_lists_is_cut_at_a_comma():
    """In {label: Housing starts (US, a year's pace)} the comma ends the label and the rest becomes a name of its own with
    nothing after it: a text with a comma needs quotes."""
    from pathlib import Path

    import yaml

    may_be_empty = {"strength", "deaths", "power", "end"}
    cut = []

    def look(node, where):
        if isinstance(node, dict):
            cut.extend(f"{where}: {k}" for k, v in node.items() if v is None and k not in may_be_empty)
            for v in node.values():
                look(v, where)
        elif isinstance(node, list):
            for v in node:
                look(v, where)

    for f in sorted((Path(catalogue.__file__).parent / "catalogues").glob("*.yaml")):
        look(yaml.safe_load(f.read_text(encoding="utf-8")), f.name)
    assert not cut


def test_every_source_has_a_subject():
    """source_subjects.yaml groups the Source guide: each source once, and none it does not know."""
    listed = [s for d in catalogue._yaml("source_subjects.yaml") for s in d["sources"]]
    assert len(listed) == len(set(listed))
    active = {s.id for s in catalogue.sources().values() if s.status == "active"}
    live = {k["source"] for k in catalogue.api_keys()} | set(catalogue.feed_docs())
    assert active <= set(listed)
    assert set(listed) <= active | live


def test_codes_map_to_one_entity_at_a_time():
    seen = {}
    for c in catalogue.entity_codes():
        key = (c["scheme"], c["code"])
        assert key not in seen or c["valid_from"] != seen[key], key
        seen[key] = c["valid_from"]


def test_bloc_membership_dates():
    eu = [m for m in catalogue.memberships() if m["group_id"] == "eu"]
    gbr = next(m for m in eu if m["member_id"] == "GBR")
    assert (gbr["valid_from"], gbr["valid_to"]) == ("1973-01-01", "2020-01-31")

    def members(group, on):
        return {m["member_id"] for m in catalogue.memberships() if m["group_id"] == group
                and (m["valid_from"] or "") <= on and (m["valid_to"] or "9999") >= on}

    assert len(members("eu", "1990-07-01")) == 12
    assert len(members("eu", "2024-07-01")) == 27
    assert "FIN" in members("nato", "2024-01-01") and "SWE" not in members("nato", "2024-01-01")
    assert len(members("oecd", "2024-01-01")) == 38 and "COL" not in members("oecd", "2019-12-31")
    assert "GBR" in members("cptpp", "2025-01-01") and "GBR" not in members("cptpp", "2024-01-01")
    assert members("usmca", "2019-07-01") == set() and members("nafta", "2019-07-01") == {"USA", "CAN", "MEX"}


def test_every_indicator_has_plain_language_fields():
    for i in catalogue.indicators().values():
        assert i.name and i.description and i.synonyms, i.id


def test_schema_version_rules():
    assert is_compatible(SCHEMA_VERSION)
    major, minor, _ = (int(x) for x in SCHEMA_VERSION.split("."))
    assert is_compatible(f"{major}.{minor + 1}.0")
    assert not is_compatible(f"{major + 1}.0.0")
    assert not is_compatible(f"{major}.{minor}.0", f"{major}.{minor + 1}.0")


def test_series_sql_parameters_line_up():
    sql, params = series_sql(SeriesQuery("tfr", ["NZL", "AUS"], start=1990, end=2000, as_of=date(2025, 1, 1)))
    assert sql.count("?") == len(params)
    st = next(s for s in catalogue.streams() if s["name"] == "g7-gdp-growth")
    sql, params = series_sql(stream_query(st))
    assert sql.count("?") == len(params) and "g7" in params


def test_problems_count_repeats_and_close_once_a_run_passes(tmp_path):
    import json

    from worldmodel_contract import local

    log = local.refresh_log_path(tmp_path)
    log.parent.mkdir(parents=True)
    (tmp_path / "warehouse" / "reports").mkdir()
    # An older run logged before failures were recorded: they come from its report.
    (tmp_path / "warehouse" / "reports" / "B1.md").write_text(
        "# Build B1\n\nResult: FAILED, not swapped in\nFile: B1.failed.duckdb\n\n| Check | Kind | Status | Detail |\n"
        "| --- | --- | --- | --- |\n| dbt:within_indicator_bounds_observations_ | dbt_test | fail | 2 failing row(s) |\n"
        "\n## Failing rows: dbt:within_indicator_bounds_observations_\n\n- gdp_growth KWT: 1 row(s), 1992-1992\n")
    bounds = {"check_id": "dbt:within_indicator_bounds_observations_", "kind": "dbt_test",
              "detail": "1 failing row(s)", "examples": ["gdp_growth STP: 1 row(s), 2012-2012"]}
    runs = [
        {"kind": "refresh", "status": "failed", "started_at": "2026-10-01T00:00:00+00:00", "build_id": "B1",
         "error": "1 validation gate(s) failed", "sources": [{"source_id": "imf_weo", "status": "error", "error": "HTTP 403"}]},
        {"kind": "build", "status": "failed", "started_at": "2026-10-02T00:00:00+00:00", "build_id": "B2",
         "error": "1 validation gate(s) failed", "failures": [bounds], "sources": []},
        {"kind": "refresh", "status": "ok", "started_at": "2026-10-03T00:00:00+00:00", "build_id": "B3",
         "sources": [{"source_id": "imf_weo", "status": "error", "error": "HTTP 403"}]},
        {"kind": "build", "status": "failed", "started_at": "2026-10-04T00:00:00+00:00", "build_id": "B4",
         "error": "1 validation gate(s) failed", "failures": [bounds], "sources": []},
    ]
    log.write_text("".join(json.dumps(r) + "\n" for r in runs))
    found = {p["key"]: p for p in local.problems(tmp_path)}
    b = found["check:dbt:within_indicator_bounds_observations_"]
    assert b["title"] == "Values outside the plausible range" and b["times"] == 3 and b["open"]
    assert b["in_a_row"] == 1 and b["first_seen"].startswith("2026-10-01") and b["examples"][0].startswith("gdp_growth STP")
    f = found["fetch:imf_weo"]
    assert f["times"] == 2 and f["open"] and f["in_a_row"] == 2 and f["summary"] == "HTTP 403"
    # A later run that fetches the source and passes closes both.
    log.write_text(log.read_text() + json.dumps({"kind": "refresh", "status": "ok", "started_at": "2026-10-05T00:00:00+00:00",
                                                 "sources": [{"source_id": "imf_weo", "status": "unchanged"}]}) + "\n")
    assert not any(p["open"] for p in local.problems(tmp_path))
    # A source whose download is gone, skipped on purpose from then on: its old failure closes too.
    log.write_text(log.read_text() + "".join(json.dumps(r) + "\n" for r in [
        {"kind": "refresh", "status": "ok", "started_at": "2026-10-06T00:00:00+00:00", "sources": [{"source_id": "un_wup", "status": "error", "error": "HTTP 404"}]},
        {"kind": "refresh", "status": "ok", "started_at": "2026-10-07T00:00:00+00:00", "sources": [{"source_id": "un_wup", "status": "skipped", "settled": True}]}]))
    assert not local.problems(tmp_path)[0]["open"]
    # A source fetched fine after its failure (by a run that logged nothing for it) and then left
    # alone until due: the skip says when its data was fetched, which closes the failure.
    log.write_text(log.read_text() + "".join(json.dumps(r) + "\n" for r in [
        {"kind": "refresh", "status": "ok", "started_at": "2026-10-08T00:00:00+00:00", "sources": [{"source_id": "council_trees", "status": "error", "error": "Auckland"}]},
        {"kind": "refresh", "status": "ok", "started_at": "2026-10-10T00:00:00+00:00",
         "sources": [{"source_id": "council_trees", "status": "skipped", "note": "fetched 1 days ago", "fetched_at": "2026-10-09T00:00:00+00:00"}]}]))
    assert not {p["key"]: p for p in local.problems(tmp_path)}["fetch:council_trees"]["open"]
    # ... but not when the stored data is older than the failure.
    log.write_text(log.read_text() + "".join(json.dumps(r) + "\n" for r in [
        {"kind": "refresh", "status": "ok", "started_at": "2026-10-11T00:00:00+00:00", "sources": [{"source_id": "council_trees", "status": "error", "error": "Auckland"}]},
        {"kind": "refresh", "status": "ok", "started_at": "2026-10-12T00:00:00+00:00",
         "sources": [{"source_id": "council_trees", "status": "skipped", "note": "fetched 3 days ago", "fetched_at": "2026-10-09T00:00:00+00:00"}]}]))
    assert {p["key"]: p for p in local.problems(tmp_path)}["fetch:council_trees"]["open"]


def test_statistical_forecast_models():
    import math

    import pytest

    from worldmodel_contract.forecast import forecast, recent_run, use_log

    years = list(range(1980, 2024))
    trend = [100 * 1.02 ** i for i in range(len(years))]
    f = forecast(years, trend, 5, "persons")
    assert f["transform"] == "log" and f["points"][-1]["mean"] == pytest.approx(trend[-1] * 1.02 ** 5, rel=0.01)
    swing = [2 + math.sin(i) for i in range(len(years))]
    g = forecast(years, swing, 10, "percent", bounds=(-1, 3.5))
    assert g["transform"] == "none" and all(-1 <= p["lo95"] and p["hi95"] <= 3.5 for p in g["points"])
    assert recent_run([2000, 2001, 2005, 2006, 2007], [1, 2, 3, 4, 5]) == ([2005, 2006, 2007], [3.0, 4.0, 5.0])
    assert not use_log([1, 2], "percent") and use_log([1, 2], "US dollars")
    with pytest.raises(ValueError):
        forecast([2000, 2001], [1, 2])


def test_hospital_picks_survive_saving():
    """The Layers panel's hospital tick boxes save list keys and kinds the settings check keeps as they are."""
    from worldmodel_contract import health, local
    got = local.clean_settings({"map_hospital_sources": "osm,national", "map_hospital_kinds": "hospital,clinic"})
    assert got["map_hospital_sources"] == "osm,national" and got["map_hospital_kinds"] == "hospital,clinic"
    assert set(local.SETTINGS["map_hospital_sources"].split(",")) == set(health.SOURCES)
    assert local.SETTINGS["map_hospital_kinds"] == "hospital"


def test_shrinkage_problems_name_the_source_once_and_can_be_accepted(tmp_path):
    import json

    from worldmodel_contract import local

    log = local.refresh_log_path(tmp_path)
    log.parent.mkdir(parents=True)
    fails = [{"check_id": f"shrinkage:wherenext:{i}", "kind": "shrinkage", "detail": "43 rows before, 33 now", "examples": []}
             for i in ("wn_median_gross_usd", "wn_median_net_usd")]
    runs = [{"kind": "refresh", "status": "failed", "started_at": f"2026-12-0{d}T00:00:00+00:00", "build_id": f"B{d}",
             "error": "2 validation gate(s) failed", "failures": fails, "sources": []} for d in (1, 2)]
    log.write_text("".join(json.dumps(r) + "\n" for r in runs))
    found = [p for p in local.problems(tmp_path) if p["open"]]
    assert len(found) == 1
    p = found[0]
    assert p["key"] == "check:shrinkage:wherenext" and p["source_id"] == "wherenext" and p["shrink"]
    assert "wherenext" in p["summary"] and "2 indicators" in p["summary"] and p["in_a_row"] == 2
    assert p["title"].endswith("lost many rows") and p["title"] != "A source lost many rows"
    assert len(p["examples"]) == 2

    for v, at in (("2026-11+1", "2026-11-02T00:00:00+00:00"), ("2026-12+1", "2026-12-03T00:00:00+00:00")):
        d = tmp_path / "vintages" / "wherenext" / v
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps({"source_id": "wherenext", "vintage": v, "retrieved_at": at}))
    assert local.accept_shrink("wherenext", tmp_path)["vintage"] == "2026-12+1"
    assert local.accepted_shrinks(tmp_path)["wherenext"]["vintage"] == "2026-12+1"


def test_layer_opacity_setting_is_held_to_0_1():
    from worldmodel_contract import local
    got = local.clean_settings({"map_layer_opacity": {"8": 0.4, "9": "2", "Ò": -1, "x": "nan", "": 0.5, "k": "soft"},
                                "spot_background": "satellite"})
    assert got["map_layer_opacity"] == {"8": 0.4, "9": 1.0, "Ò": 0.0}
    assert got["spot_background"] == "satellite"
    assert local.clean_settings({"map_layer_opacity": '{"k": 0.5}'})["map_layer_opacity"] == {"k": 0.5}
    assert local.clean_settings({"spot_background": "plain"})["spot_background"] == "map"


def test_a_build_that_went_live_smaller_shows_a_warning_not_a_failure(tmp_path):
    import json
    from datetime import datetime, timedelta, timezone

    from worldmodel_contract import local

    log = local.refresh_log_path(tmp_path)
    log.parent.mkdir(parents=True)
    when = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    log.write_text(json.dumps({"kind": "refresh", "status": "ok", "started_at": when, "build_id": "B1", "sources": [],
                               "shrank": [{"check_id": "shrinkage:wherenext:wn_pay", "detail": "43 rows before, 33 now"}]}) + "\n")
    [p] = local.problems(tmp_path)
    assert p["kind"] == "warning" and p["open"] and p["source_id"] == "wherenext" and "fewer rows" in p["title"]
    old = (datetime.now(timezone.utc) - timedelta(days=local.WARNING_DAYS + 1)).isoformat()
    log.write_text(log.read_text().replace(when, old))
    # The rewrite keeps the file's size, and Windows can give it the same modified time, so the
    # log cache (keyed on both; the real log only ever grows) would hand back the first reading.
    local._LOGGED.clear()
    assert not local.problems(tmp_path)[0]["open"]


def test_an_expected_shrink_is_not_a_problem(tmp_path):
    """Rows moved to another stage on purpose (the build says 'expected: ...'): nothing to look at."""
    import json
    from datetime import datetime, timezone

    from worldmodel_contract import local

    log = local.refresh_log_path(tmp_path)
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"kind": "refresh", "status": "ok", "started_at": datetime.now(timezone.utc).isoformat(),
                               "build_id": "B1", "sources": [], "shrank": [
                                   {"check_id": "shrinkage:baci:sm_natural_gas",
                                    "detail": "4,400 rows before, 3,304 now (expected: LPG moved to its own stage)"}]}) + "\n")
    assert local.problems(tmp_path) == []


def test_disk_usage_and_old_reports_worked_out_once_when_asked_together(tmp_path, monkeypatch):
    """The Upkeep calls ask for these together; one walk of the folder serves them all."""
    import threading
    import time

    from worldmodel_contract import local

    (tmp_path / "warehouse" / "reports").mkdir(parents=True)
    (tmp_path / "raw").mkdir()
    (tmp_path / "raw" / "a.bin").write_bytes(b"x" * 10)
    (tmp_path / "warehouse" / "reports" / "20261101T000000Z.md").write_text("# r\n\nok\n")
    walks, reads = [], []
    real_walk, real_read = local._disk_usage, local._read_reports

    def walk(root):
        walks.append(1)
        time.sleep(0.2)
        return real_walk(root)

    def read(root, only=None):
        reads.append(1)
        time.sleep(0.2)
        return real_read(root, only)

    monkeypatch.setattr(local, "_disk_usage", walk)
    monkeypatch.setattr(local, "_read_reports", read)
    local._REPORTS.clear()
    threads = [threading.Thread(target=lambda: (local.disk_usage(tmp_path, max_age=60), local._from_reports(tmp_path)))
               for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(walks) == 1 and len(reads) == 1
    assert local.disk_usage(tmp_path, max_age=60)["raw"] == 10
    # a new report is read at once
    (tmp_path / "warehouse" / "reports" / "20261201T000000Z.md").write_text("# r\n\nok\n")
    local._from_reports(tmp_path)
    assert len(reads) == 2
    # reports the log already holds are not read at all
    local._from_reports(tmp_path, {"20261101T000000Z", "20261201T000000Z"})
    assert len(reads) == 2 and local._from_reports(tmp_path, {"20261101T000000Z", "20261201T000000Z"}) == []


def test_a_source_waiting_for_a_busy_site_is_not_a_problem(tmp_path):
    """Overpass busy but squares read lately: the run notes the source as waiting. That opens no
    Problem, and closes the one an earlier failed run opened."""
    import json

    from worldmodel_contract import local

    log = local.refresh_log_path(tmp_path)
    log.parent.mkdir(parents=True)
    runs = [
        {"kind": "refresh", "status": "ok", "started_at": "2026-12-15T00:00:00+00:00",
         "sources": [{"source_id": "osm_power_sites", "status": "error", "error": "nothing read this time"}]},
        {"kind": "refresh", "status": "ok", "started_at": "2026-12-15T03:00:00+00:00",
         "sources": [{"source_id": "osm_power_sites", "status": "waiting", "note": "waiting for a free Overpass server",
                      "settled": True}]},
        {"kind": "refresh", "status": "ok", "started_at": "2026-12-15T06:00:00+00:00",
         "sources": [{"source_id": "osm_industry_sites", "status": "waiting", "note": "waiting", "settled": True}]},
    ]
    log.write_text("".join(json.dumps(r) + "\n" for r in runs))
    found = local.problems(tmp_path)
    assert [p["key"] for p in found] == ["fetch:osm_power_sites"] and not found[0]["open"]
