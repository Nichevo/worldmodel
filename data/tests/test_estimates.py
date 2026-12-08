"""Our estimates: years between surveys, a second source's change, group members filled.
Sourced values always win, and the series view stays sourced only."""

import json
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pytest

from worldmodel_contract import estimates
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.base import Connector
from worldmodel_data.vintage_store import Manifest, VintageStore

FIXTURES = Path(__file__).parent / "fixtures"

G20 = ["ARG", "AUS", "BRA", "CAN", "CHN", "FRA", "DEU", "IND", "IDN", "ITA", "JPN", "KOR", "MEX", "RUS", "SAU",
       "ZAF", "TUR", "GBR", "USA"]


def _fake(source: str, rows: list[tuple], indicators: list[dict]):
    class Fake(Connector):
        source_id = source

        def default_release(self, fetched_at): return "r"
        def download(self, raw_dir, release): return ""
        def release_from_files(self, files): return None

        def stage(self, con, raw_dir, release, vintage):
            self.listed_indicators = indicators
            return " UNION ALL ".join(
                f"SELECT '{source}' AS source_id, '{vintage}' AS vintage, 'iso3' AS scheme, '{c}' AS source_code, "
                f"'{i}' AS indicator_id, make_date({y}, 1, 1) AS period_start, 'A' AS freq, '' AS breakdown, "
                f"'central' AS variant, {v}::DOUBLE AS value, '{s}' AS status" for c, i, y, v, s in rows)
    return Fake()


def _ingest(store: VintageStore, source: str, rows, indicators):
    when = datetime(2026, 11, 1, tzinfo=timezone.utc)
    raw = store.new_raw_dir(source, "v1", when)
    m = Manifest(source, "v1", "v1", when.isoformat(), "", "", str(raw.relative_to(store.paths.home)))
    _fake(source, rows, indicators)._stage_vintage(store, m)


def _ind(id_, unit, sources):
    return {"id": id_, "name": id_.replace("_", " "), "description": "", "domain": "economy", "unit": unit,
            "aggregation": {"method": "none"}, "bounds": [0, 1000],
            "sources": [{"source_id": s, "series": id_.upper()} for s in sources]}


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    paths = Paths(tmp_path_factory.mktemp("est") / "var")
    store = VintageStore(paths)
    CONNECTORS["un_wpp"]().ingest(store, FIXTURES / "un_wpp")
    inds = [_ind("test_gini", "index", ["world_bank_wdi", "cia_factbook"]),
            _ind("test_doctors", "per 1,000 people", ["world_bank_wdi"]),
            _ind("test_turnout", "% of registered voters", ["world_bank_wdi"])]
    wdi = [("AUS", "test_gini", 2010, 34.7, "E"), ("AUS", "test_gini", 2014, 34.4, "E"),
           ("AUS", "test_gini", 2020, 33.8, "E"), ("AUS", "test_gini", 2040, 30.0, "E"),  # 20-year gap: left
           ("NZL", "test_gini", 2022, 36.0 * 1.1, "E"),
           ("NZL", "test_turnout", 2017, 80.0, "E"), ("NZL", "test_turnout", 2020, 82.0, "E")]
    # NZL Gini 2016-2021 also from a second source moving together with the first
    cia = [("NZL", "test_gini", y, 30.0 + (y - 2010) * 0.5, "E") for y in range(2010, 2024)]
    wdi += [("NZL", "test_gini", y, (30.0 + (y - 2010) * 0.5) * 1.1, "E") for y in range(2010, 2015)]
    # G20 doctors per 1,000 (averaged by people): 6 members report 2023, the rest stop in 2022, the USA in 2018
    for c in G20:
        last = 2023 if c in ("ARG", "CHN", "IDN", "RUS", "SAU", "ZAF") else (2018 if c == "USA" else 2022)
        for y in range(2018, last + 1):
            wdi.append((c, "test_doctors", y, 5.0 if c != "CHN" else 3.9, "E"))
    _ingest(store, "world_bank_wdi", wdi, inds)
    _ingest(store, "cia_factbook", cia, [])
    result = build(paths)
    c = duckdb.connect(str(result.path), read_only=True)
    yield c
    c.close()


def _val(con, view, e, i, y):
    r = con.execute(f"SELECT value, status, how FROM {view} WHERE entity_id = ? AND indicator_id = ? "
                    "AND period_start = make_date(?, 1, 1) AND source_id = 'world_bank_wdi'", [e, i, y]).fetchone()
    return r


def test_between_two_sourced_years(con):
    v, s, how = _val(con, "series_filled", "AUS", "test_gini", 2012)
    assert s == "I" and v == pytest.approx(34.55)
    assert "straight line between the 2010 value (34.7) and the 2014 value (34.4)" in how
    assert _val(con, "series", "AUS", "test_gini", 2012) is None  # series stays sourced only
    assert _val(con, "series_filled", "AUS", "test_gini", 2030) is None  # 20 years apart: no line
    assert _val(con, "series_filled", "AUS", "test_gini", 2009) is None  # never before the first year
    assert _val(con, "series_filled", "AUS", "test_gini", 2010)[1] == "E"  # sourced wins


def test_second_source_change_wins_over_a_line(con):
    v, s, how = _val(con, "series_filled", "NZL", "test_gini", 2018)
    assert s == "I" and v == pytest.approx((30.0 + 8 * 0.5) * 1.1)  # follows the other source, not a line to 2022
    assert "change from 2014 to 2018" in how
    method, = con.execute("SELECT method FROM estimates WHERE entity_id = 'NZL' AND indicator_id = 'test_gini' "
                          "AND year(period_start) = 2018").fetchone()
    assert method == "second_source"


def test_counts_of_events_are_not_filled(con):
    assert not estimates.fillable("test_turnout")
    assert _val(con, "series_filled", "NZL", "test_turnout", 2018) is None


def test_group_figure_with_members_filled(con):
    g = con.execute("SELECT value, status, members_reporting, members_estimated, how FROM series_filled "
                    "WHERE entity_id = 'g20' AND indicator_id = 'test_doctors' AND year(period_start) = 2023").fetchone()
    sourced = con.execute("SELECT value, members_reporting FROM series WHERE entity_id = 'g20' "
                          "AND indicator_id = 'test_doctors' AND year(period_start) = 2023").fetchone()
    assert sourced[1] == 6 and sourced[0] < 4.5  # China weighs heavily among the six
    # 12 carried from 2022; the USA's 2018 value is more than 3 years old, so it stays out
    assert g[1] == "I" and g[2] == 18 and g[3] == 12 and g[0] > sourced[0]
    assert "Includes our estimates for 12 of its 19 members" in g[4]
    usa = _val(con, "series_filled", "USA", "test_doctors", 2023)
    assert usa is None  # carried values are for group figures only


def test_unit_gives_the_group_rule():
    assert estimates.group_rule("none", None, "% of GDP") == ("weighted_mean", "gdp_usd")
    assert estimates.group_rule("none", None, "per 1,000 people") == ("weighted_mean", "pop_total")
    assert estimates.group_rule("none", None, "index") == ("none", None)
    assert estimates.group_rule("sum", None, "% of GDP") == ("sum", None)
