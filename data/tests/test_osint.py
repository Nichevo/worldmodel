"""Detail from the OSINT communities: located events (UCDP, ACLED), war trackers (Oryx, claimed
losses, DeepState, Kiel), internet outages (IODA, Cloudflare Radar, #KeepItOn), sanctions in force
(OpenSanctions), military strength (Global Firepower) and arms deals (SIPRI), staged from small
hand-made fixtures and built into one warehouse."""

from datetime import date
from pathlib import Path

import duckdb
import pytest
from worldmodel_contract import osint
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.military import gfp_listing, gfp_page, gfp_values, sipri_deals
from worldmodel_data.connectors.wars import area_km2, oryx_totals
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"
SOURCES = ("ucdp_ged", "ucdp_candidate", "acled", "oryx", "ua_claimed_losses", "deepstate", "kiel_ukraine", "ioda",
           "cloudflare_radar", "keepiton", "opensanctions", "gfp", "sipri_arms")


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    home = Paths(tmp_path_factory.mktemp("w") / "var")
    store = VintageStore(home)
    for source in ("un_wpp", *SOURCES):
        CONNECTORS[source]().ingest(store, FIXTURES / source)
    result = build(home)
    return duckdb.connect(str(result.path), read_only=True)


def test_contract_names():
    assert osint.acled_kind("Explosions/Remote violence") == "explosion" and osint.acled_kind("Protests") == "protest"
    assert osint.loss_category("Armoured Fighting Vehicles") == "afv" and osint.loss_category("Tanks") == "tanks"
    assert osint.authority("New Zealand Russia Sanctions Register") == "NZL"
    assert osint.authority("US OFAC Specially Designated Nationals (SDN) List") == "USA"
    assert osint.authority("UN Security Council Consolidated List") == "un"
    assert osint.authority("EU Financial Sanctions Files (FSF)") == "eu"
    assert osint.war("russia_ukraine")["sides"] == ["RUS", "UKR"]


def test_oryx_page_totals():
    t = oryx_totals((FIXTURES / "oryx" / "oryx_RUS_2026-11-20.html").read_text(encoding="utf-8"))
    assert t["total"] == {"total": 21839, "destroyed": 16050, "damaged": 978, "abandoned": 1186, "captured": 3625}
    assert t["tanks"]["total"] == 4085 and t["tanks"]["captured"] == 521
    assert t["naval"]["total"] == 28 and "afv" in t


def test_gfp_pages():
    listing = gfp_listing((FIXTURES / "gfp" / "gfp_listing.html").read_text(encoding="utf-8"))
    assert listing["new-zealand"] == {"name": "New Zealand", "power_index": 1.8962}
    v = gfp_values((FIXTURES / "gfp" / "gfp_new-zealand.html").read_text(encoding="utf-8"))
    assert v["gfp_personnel_total"] == 9450 and v["gfp_personnel_active"] == 8750
    assert v["gfp_helicopters"] == 18 and v["gfp_helicopters_attack"] == 0
    assert v["gfp_tanks"] == 0 and v["gfp_aircraft_tankers"] == 0 and v["gfp_navy_total"] == 9
    assert v["gfp_budget_usd"] == 3.75e9 and v["gfp_power_index"] == 1.8962


def test_gfp_page_counts_not_ranks():
    # A page shaped like Global Firepower's: an overview strip of ranks ("Fighters", "145/ 145") comes before
    # each section's rank, label and count ("82/145", "Aircraft Total:", "Stock: 47"). Ranks used to be read
    # as counts (New Zealand showed 145 fighters and tanks: last of 145).
    v, ranks = gfp_page((FIXTURES / "gfp_pages" / "new-zealand.html").read_text(encoding="utf-8"))
    assert v["gfp_aircraft_total"] == 47 and v["gfp_aircraft_fighters"] == 0 and v["gfp_aircraft_transports"] == 7
    assert v["gfp_helicopters"] == 30 and v["gfp_tanks"] == 0
    assert v["gfp_personnel_total"] == 13650 and v["gfp_personnel_active"] == 10050 and v["gfp_personnel_paramilitary"] == 300
    assert v["gfp_navy_total"] == 8 and v["gfp_submarines"] == 0 and v["gfp_frigates"] == 2
    assert v["gfp_budget_usd"] == 2_455_949_332 and v["gfp_merchant_fleet"] == 117
    assert v["gfp_ports"] == 7 and v["gfp_airports"] == 206
    assert ranks["gfp_aircraft_fighters"] == (145, 145) and ranks["gfp_aircraft_total"] == (82, 145)
    assert ranks["gfp_airports"] == (28, 145) and ranks["gfp_frigates"] == (48, 145) and ranks["gfp_personnel_active"] == (128, 145)


def test_sipri_deals():
    rows = sipri_deals((FIXTURES / "sipri_arms" / "Trade-Register-1950-2025.csv").read_text(encoding="utf-8"))
    nz = next(r for r in rows if r[1] == "NZL")
    assert nz[0] == "USA" and nz[2] == 2018 and nz[3:5] == (2022, 2023) and nz[5] == "P-8A Poseidon" and nz[8] == 360


def test_area_is_about_right():
    from shapely.geometry import box
    # one degree square at the equator: about 111.2 km x 110.6 km
    assert 12_200 < area_km2(box(0, 0, 1, 1)) < 12_400


def test_conflict_events(con):
    rows = con.execute("SELECT event_id, entity_id, kind, deaths, source_id FROM conflict_events ORDER BY event_id").fetchall()
    ids = {r[0] for r in rows}
    assert {"ged:1", "ged:2", "ged:3", "ged:4", "ged:901", "acled:NZL1", "acled:UKR77", "acled:AUS5"} <= ids
    assert "ged:900" not in ids  # a candidate event the yearly dataset already covers
    by = {r[0]: r for r in rows}
    assert by["ged:3"][1] == "MMR" and by["ged:3"][2] == "onesided"
    assert by["acled:NZL1"][1] == "NZL" and by["acled:NZL1"][2] == "protest"
    assert by["acled:AUS5"][1] == "AUS" and by["acled:AUS5"][2] == "riot"
    ged_deaths = con.execute("""SELECT value FROM series WHERE indicator_id = 'fighting_deaths' AND entity_id = 'UKR'
        AND year(period_start) = 2024 AND source_id = 'ucdp_ged'""").fetchone()
    assert ged_deaths and ged_deaths[0] == 120
    acled = con.execute("""SELECT value FROM series WHERE indicator_id = 'fighting_deaths' AND entity_id = 'UKR'
        AND year(period_start) = 2024 AND source_id = 'acled'""").fetchone()
    assert acled and acled[0] == 12  # the same indicator from both sources, side by side


def test_war_trackers(con):
    seen = con.execute("""SELECT count FROM war_losses WHERE side = 'RUS' AND category = 'tanks' AND status = 'total'
        AND basis = 'seen' AND day = DATE '2026-11-20'""").fetchone()
    assert seen and seen[0] == 4085
    ukr = con.execute("SELECT count FROM war_losses WHERE side = 'UKR' AND category = 'tanks' AND status = 'captured'").fetchone()
    assert ukr and ukr[0] == 150
    claimed = con.execute("""SELECT count FROM war_losses WHERE side = 'RUS' AND category = 'tanks' AND basis = 'claimed'
        ORDER BY day DESC LIMIT 1""").fetchone()
    assert claimed and claimed[0] == 12485
    assert con.execute("SELECT count FROM war_losses WHERE category = 'personnel'").fetchone()[0] == 1633130
    areas = con.execute("SELECT day, area_km2 FROM war_areas ORDER BY day").fetchall()
    assert [a[0] for a in areas] == [date(2024, 7, 8), date(2026, 11, 19), date(2026, 11, 20)]
    assert 32_000 < areas[0][1] < 34_000  # 2 x 2 degrees at 48 N and areas[2][1] > areas[1][1] > areas[0][1]
    front = con.execute("SELECT feature_id, rank FROM geo_features WHERE layer_id = 'front_line' ORDER BY feature_id").fetchall()
    assert ("russia_ukraine:2026-11-20", 1) in front and ("russia_ukraine:2024-07-08", 2) in front  # a Monday
    aid = con.execute("""SELECT value FROM series WHERE indicator_id = 'ukraine_aid_military_eur' AND entity_id = 'NZL'""").fetchone()
    assert aid and aid[0] == 0.06


def test_outages(con):
    ev = con.execute("SELECT entity_id, source_id, subkind FROM events WHERE kind = 'outage' ORDER BY 1, 2").fetchall()
    assert ("IRN", "ioda", "detected") in ev and ("TON", "ioda", "detected") in ev
    assert sum(1 for e in ev if e[:2] == ("TON", "ioda")) == 1  # the half-hour one is left out
    # the noise in IODA's list: a sensor fault in six countries at once, the nightly lull, a 1% dip
    assert {e[0] for e in ev if e[1] == "ioda"} == {"IRN", "TON"}
    long = con.execute("""SELECT title, size, size_unit, detail FROM events WHERE source_id = 'ioda' AND entity_id = 'IRN'
        AND year(start_date) = 2025""").fetchall()
    assert len(long) == 1 and long[0][:3] == ("Internet outage (12 hours)", 12.2, "hours")  # two signals, one outage
    assert long[0][3].startswith("Up to 87% of the country's internet signal was lost")
    assert ("IRQ", "cloudflare_radar", "government order") in ev and ("TON", "cloudflare_radar", "cable cut") in ev
    assert sum(1 for e in ev if e[:2] == ("PAK", "keepiton")) == 2 and ("IND", "keepiton", "government order") in ev
    h = con.execute("""SELECT value FROM series WHERE indicator_id = 'internet_outage_hours' AND entity_id = 'IRN'
        AND year(period_start) = 2024""").fetchone()
    assert h and h[0] == 2
    n = con.execute("""SELECT value FROM series WHERE indicator_id = 'internet_shutdowns' AND entity_id = 'PAK'""").fetchone()
    assert n and n[0] == 2


def test_sanctions(con):
    c = dict(((r[0], r[1]), r[2]) for r in con.execute(
        "SELECT target, authority, sum(listed) FROM sanction_counts GROUP BY 1, 2").fetchall())
    assert c[("RUS", "NZL")] == 1 and c[("RUS", "USA")] == 1 and c[("RUS", "eu")] == 1 and c[("ARE", "eu")] == 1
    assert c[("IRN", "GBR")] == 1 and c[("IRN", "AUS")] == 1 and c[("PRK", "un")] == 1
    ship = con.execute("SELECT identifiers, authorities FROM sanction_listings WHERE schema = 'Vessel'").fetchone()
    assert ship == ("412345678,9123456", "AUS,GBR")


def test_military(con):
    m = dict(con.execute("SELECT measure, value FROM military_strength WHERE entity_id = 'NZL' AND edition = 2026").fetchall())
    assert m["gfp_personnel_active"] == 8750 and m["gfp_power_index"] == 1.8962
    assert con.execute("""SELECT value FROM military_strength WHERE entity_id = 'USA' AND measure = 'gfp_power_index'""").fetchone()[0] == 0.0744
    s = con.execute("""SELECT value FROM series WHERE indicator_id = 'gfp_frigates' AND entity_id = 'NZL'""").fetchone()
    assert s and s[0] == 2
    # a page read by the old parser (which took ranks for counts) is left out until it is read again
    assert not con.execute("""SELECT 1 FROM military_strength WHERE entity_id = 'GBR' AND measure <> 'gfp_power_index'""").fetchall()
    # Global Firepower's own rank (of every country it covers) is kept beside the count
    au = dict(con.execute("SELECT measure, value FROM military_strength WHERE entity_id = 'AUS'").fetchall())
    assert au["gfp_tanks"] == 59 and au["gfp_tanks:rank"] == 72 and au["gfp_tanks:of"] == 145
    assert "gfp_frigates:rank" not in au
    deals = con.execute("SELECT supplier, recipient, weapon FROM arms_deals ORDER BY recipient").fetchall()
    assert ("USA", "AUS", "Virginia") in deals and ("USA", "NZL", "P-8A Poseidon") in deals


def test_ioda_download_asks_the_ioda_address(tmp_path, monkeypatch):
    """The class IODA once shadowed the module's IODA address, so every download asked for
    "<class ...>?entityType=..." and failed."""
    from worldmodel_data.connectors import outages

    monkeypatch.setattr(outages, "_settings", lambda: {"ioda_from_year": date.today().year})
    asked = []
    c = outages.IODA()
    c.pause_seconds = 0
    monkeypatch.setattr(c, "last_vintage_dir", lambda raw: None)
    monkeypatch.setattr(c, "get", lambda url, dest, **kw: asked.append(url) or dest.write_text('{"data": []}'))
    assert c.download(tmp_path, "x").startswith("https://api.ioda")
    assert asked and all(u.startswith("https://api.ioda.inetintel.cc.gatech.edu/v2/outages/events?entityType=country") for u in asked)


def test_ioda_windows_that_fail_are_split_then_skipped(tmp_path, monkeypatch):
    """IODA answers HTTP 500/504 for some windows: a window that fails is asked in halves, down to
    two days (with one retry); a month is kept only when all of it was read, and after two months
    in a row fail outright the older ones wait for the next refresh."""
    import json as _json

    from worldmodel_data.connectors import outages
    from worldmodel_data.connectors.base import ConnectorError

    monkeypatch.setattr(outages, "_settings", lambda: {"ioda_from_year": 2023})
    monkeypatch.setattr(outages, "date", type("D", (date,), {"today": staticmethod(lambda: date(2023, 4, 10))}))
    c = outages.IODA()
    c.pause_seconds = 0
    c.RETRY_PAUSE = 0
    monkeypatch.setattr(c, "last_vintage_dir", lambda raw: None)
    ts = outages._ts
    asked = []

    def get(url, dest, **kw):
        frm = int(url.split("from=")[1].split("&")[0])
        until = int(url.split("until=")[1].split("&")[0])
        asked.append((frm, until))
        if ts(date(2023, 1, 1)) <= frm < ts(date(2023, 2, 1)) and until - frm > 8 * 86400:
            raise ConnectorError("HTTP 504")  # January answers only a week or less at a time
        if frm < ts(date(2023, 2, 12)) and until > ts(date(2023, 2, 10)):
            raise ConnectorError("HTTP 500")  # any window with these two days of February fails
        dest.write_text(_json.dumps({"data": [{"start": frm}]}), encoding="utf-8")

    monkeypatch.setattr(c, "get", get)
    c.download(tmp_path, "x")
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["ioda_2023-01.json", "ioda_2023-03.json", "ioda_2023-04.json"]  # February left out
    jan = _json.loads((tmp_path / "ioda_2023-01.json").read_text())["data"]
    assert sorted(r["start"] for r in jan)[0] == ts(date(2023, 1, 1)) and len(jan) >= 4
    assert asked[0][0] == ts(date(2023, 4, 1))  # newest month first

    # IODA down: two months fail outright, the rest are not asked this time.
    asked.clear()
    monkeypatch.setattr(c, "get", lambda url, dest, **kw: asked.append(url) or (_ for _ in ()).throw(ConnectorError("HTTP 504")))
    again = tmp_path / "again"
    again.mkdir()
    with pytest.raises(ConnectorError, match="no month"):
        c.download(again, "x")
    april_and_march = {u.split("from=")[1].split("&")[0] for u in asked}
    assert min(int(x) for x in april_and_march) >= ts(date(2023, 3, 1))


def test_ioda_dropped_tls_connection_counts_as_a_failed_window(tmp_path, monkeypatch):
    """A dropped TLS handshake ([SSL: UNEXPECTED_EOF_WHILE_READING]) used to end the whole
    download; now it is a failed window like a 504, split and tried again."""
    import httpx

    from worldmodel_data.connectors import outages

    monkeypatch.setattr(outages, "_settings", lambda: {"ioda_from_year": date.today().year})
    c = outages.IODA()
    c.pause_seconds = 0
    c.RETRY_PAUSE = 0
    monkeypatch.setattr(c, "last_vintage_dir", lambda raw: None)
    calls = []

    def get(url, dest, **kw):
        calls.append(url)
        if len(calls) == 1:
            raise httpx.ConnectError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol")
        dest.write_text('{"data": []}')

    monkeypatch.setattr(c, "get", get)
    c.download(tmp_path, "x")
    assert len(calls) > 1 and any(p.name.startswith("ioda_") for p in tmp_path.iterdir())
