"""Dated events: coups, conflicts, disasters, Wikidata elections, leaders and sporting
events, the curated notable episodes, and episodes worked out from the data."""

import json
from datetime import date
from pathlib import Path

import duckdb
import pytest

from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.wikidata import disaster_events, leader_events
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    home = Paths(tmp_path_factory.mktemp("e") / "var")
    store = VintageStore(home)
    for source in ("un_wpp", "imf_weo", "world_bank_wdi", "wikidata", "powell_thyne", "ucdp_acd", "emdat"):
        CONNECTORS[source]().ingest(store, FIXTURES / source)
    result = build(home)
    return home, duckdb.connect(str(result.path), read_only=True)


def events(con, where: str, params=()):
    cols = ("event_id", "entity_id", "source_id", "kind", "subkind", "title", "start_date", "end_date", "precision",
            "size", "size_unit", "deaths", "affected", "damage_usd", "place", "detail", "color")
    rows = con.execute(f"SELECT {', '.join(cols)} FROM events WHERE {where} ORDER BY start_date, entity_id", params).fetchall()
    return [dict(zip(cols, r)) for r in rows]


def test_coups_are_dated_and_matched_by_name(built):
    _, con = built
    got = events(con, "source_id = 'powell_thyne'")
    assert [(e["entity_id"], e["start_date"], e["subkind"]) for e in got] == [
        ("CIV", date(1999, 12, 24), "successful"), ("THA", date(2006, 9, 19), "successful"),
        ("THA", date(2014, 5, 22), "successful"), ("TUR", date(2016, 7, 15), "failed")]


def test_conflicts_are_episodes_for_each_country_involved(built):
    _, con = built
    got = events(con, "source_id = 'ucdp_acd'")
    ukraine = [e for e in got if e["start_date"] == date(2022, 2, 24)]
    assert {e["entity_id"] for e in ukraine} == {"RUS", "UKR"}
    assert all(e["end_date"] is None and e["size"] == 2 and e["subkind"] == "interstate" for e in ukraine)
    afg = next(e for e in got if e["entity_id"] == "AFG")
    assert afg["end_date"] == date(2002, 12, 31) and afg["subkind"] == "internationalised intrastate"


def test_disasters_carry_deaths_affected_and_damage(built):
    _, con = built
    got = {e["title"]: e for e in events(con, "source_id = 'emdat'")}
    quake = got["Earthquake and tsunami: Tohoku"]
    assert quake["deaths"] == 19846 and quake["damage_usd"] == 290e9  # the inflation-adjusted figure
    assert got["River flood, Indus valley"]["size_unit"] == "deaths" and got["River flood, Indus valley"]["precision"] == "day"
    assert got["COVID-19"]["kind"] == "epidemic" and got["COVID-19"]["precision"] == "month"
    assert "Atlantis" not in str(got)


def test_a_mistyped_end_year_is_left_out():
    from worldmodel_data.connectors import emdat

    head = ["DisNo.", "Disaster Type", "Disaster Subtype", "Event Name", "ISO", "Start Year", "Start Month", "Start Day", "End Year", "End Month", "End Day"]
    got, _ = emdat.read([head, ["2000-0643-HND", "Storm", "Tropical cyclone", "Hurricane 'Keith'", "HND", 2000, 9, 29, 2026, 10, 3],
                         ["1931-9001-AUS", "Drought", "Drought", "", "AUS", 1931, None, None, 1940, None, None]])
    assert [(e[4], e[6]) for e in got] == [("Hurricane Keith", None), ("Drought", date(1940, 1, 1))]


def test_a_toll_shared_by_countries_is_put_on_none_of_them():
    def item(q, iso3, label, deaths):
        return {"e": {"value": f"http://www.wikidata.org/entity/{q}"}, "iso3": {"value": iso3}, "eLabel": {"value": label},
                "typeName": {"value": "earthquake"}, "date": {"value": "2004-12-26T00:00:00Z"}, "deaths": {"value": str(deaths)}}
    got = {e[0]: e for e in disaster_events([item("Q130754", "IDN", "2004 Indian Ocean earthquake", 227898),
                                             item("Q130754", "ZAF", "2004 Indian Ocean earthquake", 227898),
                                             item("Q61037088", "NZL", "Q61037088", 2)])}
    assert got["ZAF"][8] is None and got["ZAF"][12] == "227,898 deaths in all 2 countries together"
    assert got["NZL"][4] == "Earthquake" and got["NZL"][8] == 2  # an item with no English name goes by what it was


def test_a_wildfire_typed_with_a_two_digit_year_is_put_in_this_century():
    row = {"e": {"value": "http://www.wikidata.org/entity/Q1"}, "iso3": {"value": "USA"}, "eLabel": {"value": "Millberry Fire"},
           "typeName": {"value": "wildfire"}, "date": {"value": "0020-06-24T00:00:00Z"}}
    old = {**row, "e": {"value": "http://www.wikidata.org/entity/Q2"}, "eLabel": {"value": "Vesuvius"}, "iso3": {"value": "ITA"},
           "typeName": {"value": "volcanic eruption"}, "date": {"value": "0079-08-24T00:00:00Z"}}
    assert {e[0]: e[5].year for e in disaster_events([row, old])} == {"USA": 2020, "ITA": 79}


def test_wikidata_accidents_and_visited_places(built):
    _, con = built
    acc = {(r[0], r[1]): (r[2], r[3]) for r in con.execute(
        "SELECT entity_id, title, subkind, deaths FROM events WHERE source_id = 'wikidata' AND kind = 'transport'").fetchall()}
    assert acc[("NZL", "Air New Zealand Flight 901")] == ("air", 257)
    assert acc[("NZL", "TEV Wahine")] == ("sea", 51) and acc[("NZL", "Tangiwai disaster")] == ("rail", 151)
    row = con.execute("SELECT geojson FROM layers WHERE layer_id = 'visited_sites'").fetchone()
    sites = {f["properties"]["name"]: f["properties"] for f in json.loads(row[0])["features"]}
    assert sites["Louvre"]["visitors"] == 8700000 and sites["Louvre"]["year"] == 2023  # the latest year given
    assert sites["Te Papa"]["country"] == "NZL" and "year" not in sites["Te Papa"]


def test_wikidata_events(built):
    _, con = built
    elections = events(con, "source_id = 'wikidata' AND kind = 'election'")
    assert {(e["entity_id"], e["subkind"]) for e in elections} == {("NZL", "general"), ("GBR", "referendum")}
    # Wikidata's own reading of the leaders (party at the start of each term)
    found = json.loads((FIXTURES / "wikidata" / "wikidata_leaders.json").read_text(encoding="utf-8"))["results"]["bindings"]
    raw = {(e[0], e[4], e[5].year): e for e in leader_events(found)}
    assert not any("Q57196" in k[1] for k in raw)  # no English label: left out
    # A party membership whose dates cover the term wins over one that ended long before.
    bolger = raw[("NZL", "Jim Bolger (head of government)", 1990)]
    assert bolger[12] == "New Zealand National Party" and bolger[13] == "#00529F"
    # In the warehouse, the key countries' heads of government are the hand-checked list.
    leaders = {(e["entity_id"], e["title"], e["start_date"].year): e
               for e in events(con, "source_id = 'wikidata' AND kind = 'leader'")}
    ardern = leaders[("NZL", "Jacinda Ardern (head of government)", 2017)]
    assert ardern["detail"] == "New Zealand Labour Party" and ardern["color"] == "#D82A20"
    nz = sorted((k[2], k[1]) for k in leaders if k[0] == "NZL" and "government" in k[1])
    assert len(nz) == 20 and nz[0] == (1940, "Peter Fraser (head of government)") and nz[-1][1].startswith("Christopher Luxon")
    assert all(leaders[("NZL", t, y)]["color"] in ("#D82A20", "#00529F") for y, t in nz)
    us = [k for k in leaders if k[0] == "USA" and k[2] == 2009]
    assert {k[1] for k in us} == {"Barack Obama (head of government)", "Barack Obama (head of state)"}
    assert len([k for k in leaders if k[0] == "GBR" and "government" in k[1]]) == 20
    sport = events(con, "source_id = 'wikidata' AND kind = 'sport'")
    cup = [e for e in sport if e["title"] == "2002 FIFA World Cup"]
    assert {e["entity_id"] for e in cup} == {"KOR", "JPN"}  # co-hosts each get the event
    brazil = next(e for e in sport if e["entity_id"] == "BRA")
    assert brazil["end_date"] == date(2014, 7, 13) and set(brazil["place"].split("; ")) == {"Rio de Janeiro", "São Paulo"}
    quake = events(con, "source_id = 'wikidata' AND kind = 'disaster'")
    assert len(quake) == 1 and quake[0]["deaths"] == 19759 and quake[0]["damage_usd"] == 360e9


def test_notable_episodes_and_computed_ones(built):
    _, con = built
    notable = events(con, "source_id = 'notable'")
    assert any(e["title"] == "Interstate Highway System" and e["entity_id"] == "USA" for e in notable)
    recessions = events(con, "source_id = 'worldmodel' AND kind = 'recession'")
    assert recessions, "the IMF fixture has years of falling GDP"
    r = recessions[0]
    assert r["precision"] == "year" and r["start_date"].month == 1 and r["end_date"].month == 12 and r["size"] < 0
    assert dict(con.execute("SELECT check_id, status FROM build_checks").fetchall())["episodes:computed"] == "info"


def test_events_keys_are_unique(built):
    _, con = built
    assert not con.execute("SELECT event_id, entity_id FROM events GROUP BY ALL HAVING count(*) > 1").fetchall()


def test_refresh_skips_hand_loaded_sources_and_refetches_after_new_queries():
    from worldmodel_data.cli import _not_due
    from worldmodel_data.vintage_store import Manifest, now_utc

    assert "manual\\emdat" in _not_due(CONNECTORS["emdat"], None)
    last = Manifest(source_id="wikidata", vintage="2026-10", release="2026-10", retrieved_at=now_utc().isoformat(),
                    origin="", sha256="", raw_dir="")
    assert _not_due(CONNECTORS["wikidata"], last) is None  # fetched today, but before the event queries existed
    last.fetch_version = CONNECTORS["wikidata"].fetch_version
    assert "days ago" in _not_due(CONNECTORS["wikidata"], last)


def test_refresh_passes_a_hand_loaded_source_with_nothing_stored(tmp_path, monkeypatch):
    # A refresh stopped at EM-DAT when it had never been loaded; it now notes it and carries on.
    from typer.testing import CliRunner

    from worldmodel_data import cli

    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "var"))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    monkeypatch.setattr(cli, "CONNECTORS", {"emdat": CONNECTORS["emdat"]})
    built = []
    monkeypatch.setattr(cli, "_build_and_log", lambda allow_shrink, record, force=True: built.append(record))
    out = CliRunner().invoke(cli.app, ["refresh"])
    assert out.exit_code == 0, out.output
    assert "emdat: skipped" in out.output and "nothing loaded yet" in out.output
    entry = built[0]["sources"][0]
    assert entry["status"] == "skipped" and entry["vintage"] is None


def test_powell_thyne_csv_from_the_authors_new_page():
    from worldmodel_data.connectors.coups import CSV_LINK, read

    rows, _ = read("country,ccode,ccode_gw,ccode_polity,year,month,day,coup,version\n"
                   "Thailand,800,,,2006,9,19,2,V2026.08.29\nThailand,800,,,2014,5,22,1,V2026.08.29\n")
    assert [(r[0], r[3], str(r[5])) for r in rows] == [("THA", "successful", "2006-09-19"), ("THA", "failed", "2014-05-22")]
    page = ('<a href="https://jonathanmpowell.com/wp-content/uploads/2026/08/pt_20260708-1.xlsx">x</a>'
            '<a href="https://jonathanmpowell.com/wp-content/uploads/2026/08/pt_20260829.csv">csv</a>')
    assert CSV_LINK.findall(page)[0][1] == "20260829"
