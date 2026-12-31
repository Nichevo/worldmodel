"""OSINT detail endpoints on the sample warehouse (its OSINT tables come from the data side's test
files: scripts/sample/add_osint.py). Live military planes are tested with the network call replaced."""

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import live, main, osint
from worldmodel_api.warehouse import SAMPLE, Warehouse
from worldmodel_api import core


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    core.warehouse = Warehouse(str(SAMPLE))
    return TestClient(main.app)


def test_map_events(client):
    r = client.get("/api/v1/osint/events", params={"days": 3650, "end": "2025-12-31"}).json()
    assert r["loaded"] and r["count"] >= 6
    ids = {f["properties"]["id"] for f in r["features"]}
    assert "acled:NZL1" in ids and "ged:2" in ids
    deaths = [f["properties"]["deaths"] or 0 for f in r["features"]]
    assert deaths == sorted(deaths, reverse=True)  # biggest first
    # a Pacific-centred window across the date line still finds Wellington
    r = client.get("/api/v1/osint/events", params={"days": 3650, "end": "2025-12-31", "west": 160, "east": 200,
                                                   "south": -50, "north": -30}).json()
    assert [f["properties"]["id"] for f in r["features"]] == ["acled:NZL1"]
    r = client.get("/api/v1/osint/events", params={"days": 3650, "end": "2025-12-31", "kinds": "protest,riot"}).json()
    assert {f["properties"]["kind"] for f in r["features"]} == {"protest", "riot"}


def test_country_months_and_mismatch(client):
    r = client.get("/api/v1/osint/country/UKR", params={"months": 240}).json()
    months = {m["month"]: m for m in r["months"]}
    assert months["2024-02"]["ucdp_deaths"] == 120
    assert months["2025-01"]["ucdp_deaths"] == 25 and months["2025-01"]["acled_deaths"] == 7
    assert r["has"]["ucdp"] and r["has"]["acled"]
    items = [{"crisiswatch": cw, "ucdp_deaths": d, "acled_deaths": None, "violence": 0, "protests": 0, "riots": 0}
             for cw, d in [(None, 100), (None, 100), (None, 100), ("deteriorated", 20), ("improved", 400)]]
    osint._flag(items)
    assert items[3]["mismatch"] and "worse" in items[3]["mismatch"]
    assert items[4]["mismatch"] and "better" in items[4]["mismatch"]
    nz = client.get("/api/v1/osint/country/NZL", params={"months": 240}).json()
    assert any(m["protests"] for m in nz["months"])


def test_crisiswatch_month(client):
    r = client.get("/api/v1/osint/crisiswatch-month", params={"month": "2025-01"}).json()
    assert r["countries"]["UKR"]["ucdp_deaths"] == 25 and r["countries"]["UKR"]["acled_deaths"] == 7
    assert r["countries"]["IRN"]["outages"] >= 1


def test_wars_and_front(client):
    ws = client.get("/api/v1/osint/wars").json()["wars"]
    assert ws[0]["id"] == "russia_ukraine" and ws[0]["area"]["day"] == "2026-11-20"
    w = client.get("/api/v1/osint/wars/russia_ukraine").json()
    tanks = next(d for d in w["latest"] if d["category"] == "tanks")
    assert tanks["RUS_seen"] == 4085 and tanks["RUS_claimed"] == 12485 and tanks["UKR_seen"] == 1100
    assert w["statuses"]["RUS"]["captured"] == 3625
    assert [a[0] for a in w["areas"]] == ["2024-07-08", "2026-11-19", "2026-11-20"]
    f = client.get("/api/v1/osint/front/russia_ukraine", params={"day": "2025-01-01"}).json()
    assert f["features"][0]["properties"]["day"] == "2024-07-08" and "2026-11-20" in f["days"]
    assert client.get("/api/v1/osint/wars/nope").status_code == 404


def test_sanctions(client):
    r = client.get("/api/v1/osint/sanctions").json()
    assert r["loaded"] and [a["id"] for a in r["authorities"]][:4] == ["NZL", "AUS", "GBR", "USA"]
    rus = next(t for t in r["rows"] if t["target"] == "RUS")
    assert rus["cells"]["NZL"]["listed"] == 1 and rus["cells"]["eu"]["listed"] == 1
    assert r["recent"][0]["first_seen"] >= r["recent"][-1]["first_seen"]
    s = client.get("/api/v1/osint/sanctions/search", params={"q": "shadow"}).json()["items"]
    assert s[0]["schema"] == "Vessel" and s[0]["url"].startswith("https://www.opensanctions.org/")
    assert "9123456" in osint.sanctioned_ship_ids(main.rows)


def test_military_and_arms(client):
    r = client.get("/api/v1/osint/military", params={"entities": "NZL,USA"}).json()
    assert r["loaded"] and r["edition"] == 2026
    nz = r["countries"][0]
    assert nz["entity_id"] == "NZL" and nz["values"]["gfp_personnel_active"]["value"] == 8750
    pi = nz["values"]["gfp_power_index"]
    assert pi["rank"] == 3 and pi["of"] == 3  # lower is stronger: New Zealand last of the three
    us = r["countries"][1]["values"]["gfp_power_index"]
    assert us["rank"] == 1
    m = client.get("/api/v1/osint/military/map", params={"measure": "gfp_power_index"}).json()
    assert m["values"]["AUS"] == 0.3298
    a = client.get("/api/v1/osint/arms/NZL").json()
    assert a["suppliers"][0]["partner"] == "USA" and a["deals"][0]["weapon"] == "P-8A Poseidon"


def test_military_planes(monkeypatch):
    class Resp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"ac": [{"hex": "ae1234", "flight": "RCH123 ", "t": "C17", "lat": -41.3, "lon": 174.8, "alt_baro": 30000, "gs": 450},
                           {"hex": "ae9999", "lat": 50.0, "lon": 10.0, "alt_baro": "ground"}]}

    class Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url):
            return Resp()

    monkeypatch.setattr(live.httpx, "Client", Client)
    planes = live.MilitaryPlanes()
    r = planes.get(160, -50, 200, -30)
    assert r["count"] == 1 and r["features"][0]["properties"]["callsign"] == "RCH123"
    assert r["features"][0]["properties"]["altitude_m"] == 9144
    # The map's ask (wait=False): answered at once, marked updating, while adsb.lol is asked in the background.
    later = live.MilitaryPlanes()
    first = later.get(160, -50, 200, -30, wait=False)
    assert first["updating"]  # its features: none yet, or the new answer if adsb.lol was quicker than this check
    later.fetching.join(5)
    assert later.get(160, -50, 200, -30, wait=False)["count"] == 1


def test_military_rank_is_global_firepowers_own():
    # Only a few country pages may have been read: the rank shown is Global Firepower's own (of every
    # country it covers) where its page gives one, not a rank among the countries read so far.
    import duckdb
    con = duckdb.connect()
    con.execute("CREATE TABLE military_strength (entity_id VARCHAR, edition INTEGER, measure VARCHAR, value DOUBLE)")
    con.executemany("INSERT INTO military_strength VALUES (?, 2026, ?, ?)", [
        ("NZL", "gfp_tanks", 0), ("NZL", "gfp_tanks:rank", 145), ("NZL", "gfp_tanks:of", 145),
        ("AUS", "gfp_tanks", 59), ("AUS", "gfp_tanks:rank", 72), ("AUS", "gfp_tanks:of", 145),
        ("USA", "gfp_tanks", 4640), ("NZL", "gfp_frigates", 2), ("AUS", "gfp_frigates", 8)])

    def rows(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    r = osint.military(rows, ["NZL", "AUS", "USA"])
    nz, au, us = (c["values"] for c in r["countries"])
    assert nz["gfp_tanks"]["value"] == 0 and (nz["gfp_tanks"]["rank"], nz["gfp_tanks"]["of"]) == (145, 145)
    assert (au["gfp_tanks"]["rank"], au["gfp_tanks"]["of"]) == (72, 145)
    assert (us["gfp_tanks"]["rank"], us["gfp_tanks"]["of"]) == (1, 3)  # no rank on its page: among those held
    assert (au["gfp_frigates"]["rank"], au["gfp_frigates"]["of"]) == (1, 2)
    assert "gfp_tanks:rank" not in nz


def test_military_by_year():
    # A picked year shows the latest Global Firepower edition at or before it, and the long-run yearly
    # figures for that year; a year before any edition still has the long-run figures.
    import duckdb
    con = duckdb.connect()
    con.execute("CREATE TABLE military_strength (entity_id VARCHAR, edition INTEGER, measure VARCHAR, value DOUBLE)")
    con.executemany("INSERT INTO military_strength VALUES ('NZL', ?, 'gfp_personnel_active', ?)", [(2025, 9000), (2026, 9200), (2027, 9500)])
    con.execute("CREATE TABLE entities (entity_id VARCHAR, short_name VARCHAR)")
    con.execute("INSERT INTO entities VALUES ('NZL', 'New Zealand')")
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, period_start DATE, value DOUBLE,
        breakdown VARCHAR, variant VARCHAR)""")
    con.executemany("INSERT INTO series VALUES ('NZL', 'armed_forces', ?, ?, '', 'central')",
                    [("1990-01-01", 11000), ("2020-01-01", 9400)])

    def rows(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    r = osint.military(rows, ["NZL"], 2026)
    v = r["countries"][0]["values"]["gfp_personnel_active"]
    assert r["edition"] == 2026 and r["editions"] == [2025, 2026, 2027]
    assert (v["value"], v["before"]) == (9200, 9000) and v["also"] == {"value": 9400, "year": 2020}
    assert r["years"] == {"first": 1990, "last": 2027}
    old = osint.military(rows, ["NZL"], 1992)
    assert old["edition"] is None and old["countries"][0]["values"] == {}
    assert old["long"][0]["values"]["armed_forces"] == {"value": 11000, "year": 1990}
    assert osint.military(rows, ["NZL"], 2010)["long"][0]["values"] == {}  # nothing within 5 years
    assert osint.military(rows, ["NZL"])["edition"] == 2027
    m = osint.military_map(rows, "armed_forces", 1995)
    assert m["values"] == {"NZL": 11000} and m["edition"] == 1990
    assert osint.military_map(rows, "gfp_personnel_active", 2025)["values"] == {"NZL": 9000}
