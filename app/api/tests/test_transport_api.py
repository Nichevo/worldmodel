"""Transport, tourism and networks endpoints, against a copy of the sample warehouse with a
few rivers, a basin, a cable, chokepoint days and port months added. Live planes and ships
are tested with their network calls replaced."""

import json
import shutil
from datetime import date, timedelta

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import live, main, ports
from worldmodel_api.warehouse import SAMPLE, Warehouse
from worldmodel_api import core

LINE = {"type": "LineString", "coordinates": [[175.0, -38.0], [176.0, -37.5]]}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    geo = [
        ("rivers", "1:3", None, 3, {"flow": 340, "order": 3}, "NZL", 175.0, -38.0, 176.0, -37.5, LINE),
        ("rivers", "2:5", None, 5, {"flow": 12, "order": 5}, "NZL", 175.0, -38.0, 176.0, -37.5, LINE),
        ("rivers", "3:6:tiny:115_-26", "Tiny", 6, {"flow": 2, "order": 6}, "NZL", 175.0, -38.0, 176.0, -37.5, LINE),
        ("rivers", "4:3:wiggly", "Wiggly", 3, {"flow": 2000, "order": 3}, "NZL", 170.0, -40.0, 171.0, -39.99,
         {"type": "LineString", "coordinates": [[170 + i / 100, -40 + (i % 2) / 1000] for i in range(101)]}),
        ("basins", "600", "Murray basin", 1, {"area": 1050000, "shares": {"AUS": 1.0}, "of_country": {"AUS": 0.14},
                                                "flow": 420, "transboundary": False}, "AUS", 138.5, -37.0, 150.0, -26.0,
         {"type": "MultiPolygon", "coordinates": [[[[138.5, -37], [138.5, -26], [150, -26], [150, -37], [138.5, -37]]]]}),
        ("cables", "southern-cross-next", "Southern Cross NEXT", 1, {"rfs": 2022, "owners": "Spark"}, "AUS,FJI,NZL,USA",
         151.2, -33.9, 178.4, -18.1, {"type": "LineString", "coordinates": [[151.2, -33.9], [178.4, -18.1]]}),
        ("timezones", "Pacific/Auckland", "Pacific/Auckland", 1, {"tz": "Pacific/Auckland", "sea": False}, "", 166.0, -48.0, 179.0, -34.0,
         {"type": "Polygon", "coordinates": [[[166, -48]] + [[166 + i * 13 / 200, -48 + (i % 2) / 1000] for i in range(1, 200)]
                                             + [[179, -48], [179, -34], [166, -34], [166, -48]]]}),
    ] + [("pop_grid", f"{r}:{x}:-37", "", r, {"people": n, "deg": d}, "", x, -37.0, x, -37.0, {"type": "Point", "coordinates": [x, -37.0]})
         for r, d, x, n in [(1, 1.0, 174.5, 2_000_000), (2, 0.25, 174.75, 1_500_000), (2, 0.25, 175.25, 300), (3, 0.1, 174.75, 900_000)]]
    con.executemany("INSERT INTO geo_features VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'x', 'v1')",
                    [(*g[:4], json.dumps(g[4]), *g[5:10], json.dumps(g[10])) for g in geo])
    con.execute("CREATE TABLE cities (city_id VARCHAR, name VARCHAR, country_id VARCHAR, lat DOUBLE, lon DOUBLE, "
                "population DOUBLE, capital VARCHAR)")
    con.executemany("INSERT INTO cities VALUES (?, ?, 'NZL', ?, ?, ?, ?)", [
        ("gn1", "Auckland", -36.85, 174.76, 1_700_000, ""), ("gn2", "Wellington", -41.29, 174.78, 215_000, "national"),
        ("gn3", "Timaru", -44.4, 171.25, 28_000, "")])
    last = date(2024, 12, 31)
    days = [("chokepoint1", "Suez Canal", last - timedelta(days=i), 30.0 if i < 200 else 70.0) for i in range(800)]
    con.executemany("INSERT INTO chokepoint_traffic VALUES (?, ?, ?, ?, 10, 10, 5, 5, 1e6, 'portwatch', 'v1')", days)
    con.executemany("INSERT INTO port_traffic VALUES ('port1', 'NZL', 2024, ?, 100, 1000, 2000, 'portwatch', 'v1')",
                    [(m,) for m in range(1, 13)])
    con.execute("""INSERT INTO airport_traffic VALUES ('NZAA', 'Auckland', 'NZL', 2024, 18500000, 140000, 6000000, 120000, 'airport_traffic', 'v1'),
                   ('NZAA', 'Auckland', 'NZL', 2023, 17000000, 130000, NULL, NULL, 'airport_traffic', 'v1'),
                   ('NZWN', 'Wellington', 'NZL', 2024, 5300000, NULL, NULL, NULL, 'airport_traffic', 'v1'),
                   ('LFPG', 'Paris', 'FRA', 2019, 76000000, NULL, NULL, NULL, 'airport_traffic', 'v1'),
                   ('LFPG', 'Paris', 'FRA', 2024, 70300000, NULL, NULL, NULL, 'airport_traffic', 'v1')""")
    con.execute("""INSERT INTO events (event_id, source_id, vintage, entity_id, kind, subkind, title, start_date, precision, deaths)
                   VALUES ('wikidata:a1', 'wikidata', 'v1', 'NZL', 'transport', 'air', 'Air New Zealand Flight 901', '1979-11-28', 'day', 257),
                          ('wikidata:a2', 'wikidata', 'v1', 'NZL', 'transport', 'sea', 'Small boat', '2001-01-01', 'day', 3)""")
    con.close()
    core.warehouse = Warehouse(str(db))
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))


def test_geo_by_window_and_zoom(client):
    far = client.get("/api/v1/geo/rivers", params={"west": 170, "south": -45, "east": 180, "north": -30, "zoom": 3}).json()
    assert {f["properties"]["id"] for f in far["features"]} == {"1:3", "4:3:wiggly"}
    # Zoomed out, lines come simplified to about a pixel; closer in, as stored
    wiggly = {f["properties"]["id"]: f for f in far["features"]}["4:3:wiggly"]
    assert 2 <= len(wiggly["geometry"]["coordinates"]) < 10 and wiggly["properties"]["name"] == "Wiggly"
    near = client.get("/api/v1/geo/rivers", params={"west": 170, "south": -45, "east": 180, "north": -30, "zoom": 7}).json()
    assert {f["properties"]["id"] for f in near["features"]} == {"1:3", "2:5", "3:6:tiny:115_-26", "4:3:wiggly"}
    assert len({f["properties"]["id"]: f for f in near["features"]}["4:3:wiggly"]["geometry"]["coordinates"]) == 101
    mid = client.get("/api/v1/geo/rivers", params={"west": 170, "south": -45, "east": 180, "north": -30, "zoom": 5.2}).json()
    assert "3:6:tiny:115_-26" not in {f["properties"]["id"] for f in mid["features"]}  # 1 to 10 m3/s from zoom 5.5
    # A Pacific-centred window across the date line still finds them
    wrap = client.get("/api/v1/geo/rivers", params={"west": 170, "south": -45, "east": 200, "north": -30, "zoom": 7}).json()
    assert len(wrap["features"]) == 4
    none = client.get("/api/v1/geo/rivers", params={"west": 0, "south": 0, "east": 10, "north": 10, "zoom": 7}).json()
    assert none["features"] == [] and "loaded" not in none  # loaded, just none here
    gas = client.get("/api/v1/geo/gas_pipelines").json()  # never loaded: says how to get it
    assert gas["features"] == [] and gas["loaded"] is False and "gem_infrastructure" in gas["note"]
    assert client.get("/api/v1/geo/nonsense").status_code == 404


def test_simplified_lines_kept_between_moves(client, monkeypatch):
    """A second move at the same zoom step reuses the simplified lines instead of simplifying them again."""
    from worldmodel_api import transport

    transport._SHAPES.clear()
    calls = []
    real = transport.simplified
    monkeypatch.setattr(transport, "simplified", lambda g, t: calls.append(t) or real(g, t))
    box = {"west": 170, "south": -45, "east": 180, "north": -30}
    one = client.get("/api/v1/geo/rivers", params={**box, "zoom": 3.1}).json()
    first = len(calls)
    assert first >= 1
    two = client.get("/api/v1/geo/rivers", params={**box, "west": 171, "zoom": 3.3}).json()
    assert len(calls) == first and one["features"] == two["features"]


def test_time_zones_whole_and_simplified(client):
    far = client.get("/api/v1/geo/timezones", params={"west": 100, "south": -60, "east": 200, "north": 10, "zoom": 2.4}).json()
    nz = far["features"][0]
    assert nz["properties"]["tz"] == "Pacific/Auckland" and nz["properties"]["sea"] is False
    assert nz["geometry"]["type"] == "Polygon" and len(nz["geometry"]["coordinates"][0]) < 10  # the wiggly edge smoothed
    again = client.get("/api/v1/geo/timezones", params={"west": 120, "south": -60, "east": 200, "north": 10, "zoom": 2.9}).json()
    assert again["features"][0]["geometry"] == nz["geometry"]  # same zoom step: the kept shape
    near = client.get("/api/v1/geo/timezones", params={"west": 170, "south": -45, "east": 180, "north": -30, "zoom": 7}).json()
    assert len(near["features"][0]["geometry"]["coordinates"][0]) == 204


def test_basin_card_and_depends(client):
    b = client.get("/api/v1/geo/basins/600").json()
    assert b["name"] == "Murray basin" and b["split"][0]["id"] == "AUS" and b["split"][0]["share"] == 1.0
    assert b["people"] and b["people"] > 1_000_000  # 14% of Australia's people, roughly
    d = client.get("/api/v1/depends/cables/southern-cross-next").json()
    assert {c["id"] for c in d["countries"]} == {"AUS", "FJI", "NZL", "USA"}
    s = client.get("/api/v1/depends/chokepoints/Strait of Hormuz").json()
    assert {c["id"] for c in s["countries"]} == {"IRN", "OMN", "ARE"}


def test_transport_page_and_country(client):
    t = client.get("/api/v1/transport").json()
    suez = t["chokepoints"][0]
    assert suez["name"] == "Suez Canal" and suez["now"] == 30 and suez["change"] < -50
    assert t["ports"][0]["calls"] == 1200 and t["airports"][0]["airport"] == "LFPG"
    assert [a["title"] for a in t["accidents"]] == ["Air New Zealand Flight 901"]  # the 3-death one is under 10
    assert any(e["subkind"] == "pipeline" for e in t["infrastructure"]) or t["infrastructure"] == []
    assert t["loaded"]["rivers"] == 4
    c = client.get("/api/v1/transport/country/NZL").json()
    assert c["networks"]["cables"][0]["name"] == "Southern Cross NEXT" and c["ports"][0]["port_id"] == "port1"
    assert client.get("/api/v1/transport/country/AUS").json()["networks"]["basins"][0]["id"] == "600"
    ck = client.get("/api/v1/transport/chokepoint/chokepoint1", params={"start": 2023}).json()
    assert ck["name"] == "Suez Canal" and ck["points"] and {c["id"] for c in ck["depends"]} == {"EGY"}
    assert len(client.get("/api/v1/transport/port/port1").json()["months"]) == 12


def test_heads_and_country_ports(client):
    h = {x["id"]: x for x in client.get("/api/v1/transport/heads", params={"home": "NZL"}).json()}
    assert h["chokepoints"]["value"] == "30 a day" and "▼" in h["chokepoints"]["note"]
    assert h["ports"]["value"] == "100 a month" and h["ports"]["note"].endswith("12 months to 2024-12")
    assert h["cuts"]["id"] == "cuts"
    p = client.get("/api/v1/transport/ports/NZL").json()
    assert p["ports"][0]["calls_12m"] == 1200 and len(p["ports"][0]["months"]) == 36 and p["ports"][0]["months"][-1] == ["2024-12", 100]
    assert p["finding"].startswith("port1 the busiest, 1,200 ship calls")
    t = client.get("/api/v1/transport").json()
    assert t["choke_finding"].startswith("Suez Canal traffic") and "below a year before" in t["choke_finding"]


def test_tourism(client):
    t = client.get("/api/v1/tourism").json()
    assert t["covid"]["start_date"] == "2020-03-01" and "visitors" in t["tabs"]
    c = client.get("/api/v1/tourism/country/NZL").json()
    assert c["entity"] == "NZL" and isinstance(c["sites"], list)


def test_most_visited_countries_share_one_year():
    """France's 2020 (borders closed) stood above Poland's 2019 when each country's own latest year was used."""
    import duckdb

    from worldmodel_api import transport
    con = duckdb.connect()
    con.execute("CREATE TABLE entities (entity_id VARCHAR, short_name VARCHAR, type VARCHAR)")
    con.execute("CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, period_start DATE, breakdown VARCHAR, variant VARCHAR, value DOUBLE)")
    con.execute("CREATE TABLE layers (layer_id VARCHAR, feature_count INTEGER)")
    con.execute("CREATE TABLE indicators (indicator_id VARCHAR, name VARCHAR, unit VARCHAR, decimals INTEGER)")
    con.execute("INSERT INTO indicators VALUES ('tourist_arrivals', 'Tourist arrivals', 'people', 0)")
    con.execute("INSERT INTO entities SELECT 'C' || i, 'Country ' || i, 'country' FROM range(20) t(i)")
    con.execute("INSERT INTO entities VALUES ('world', 'World', 'world')")
    con.execute("INSERT INTO series SELECT 'C' || i, 'tourist_arrivals', make_date(y, 1, 1), '', 'central', 1000 * i + y FROM range(20) t(i), range(2017, 2020) u(y)")
    con.execute("INSERT INTO series SELECT 'C' || i, 'tourist_arrivals', DATE '2020-01-01', '', 'central', 99999 FROM range(12) t(i)")
    con.execute("INSERT INTO series VALUES ('world', 'tourist_arrivals', DATE '2019-01-01', '', 'central', 1e9)")

    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    top = transport.tourism(q)["top"]
    assert {t["year"] for t in top} == {2019} and top[0]["entity_id"] == "C19" and len(top) == 20
    # UN Tourism's figures run to later years than the World Bank's, and are used once they are there
    con.execute("INSERT INTO indicators VALUES ('tourist_arrivals_un', 'International tourist arrivals', 'arrivals', 0)")
    con.execute("INSERT INTO series SELECT 'C' || i, 'tourist_arrivals_un', make_date(y, 1, 1), '', 'central', 5000 - i FROM range(15) t(i), range(2017, 2025) u(y)")
    top = transport.tourism(q)["top"]
    assert {(t["year"], t["indicator"]) for t in top} == {(2024, "tourist_arrivals_un")} and top[0]["entity_id"] == "C0"
    # a hand-saved file that stops earlier does not take their place
    con.execute("INSERT INTO indicators VALUES ('unt_arrivals', 'Visitor arrivals', 'arrivals', 0)")
    con.execute("INSERT INTO series SELECT 'C' || i, 'unt_arrivals', DATE '2022-01-01', '', 'central', 7 FROM range(15) t(i)")
    assert transport.tourism(q)["top"][0]["indicator"] == "tourist_arrivals_un"


def test_live_planes(client, monkeypatch):
    calls = []

    class Resp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"states": [["abc", "ANZ1 ", "New Zealand", 0, 0, 174.8, -37.0, 10000, False, 250, 90, 0, None, 0, None, False, 0],
                               ["def", "GRND", "New Zealand", 0, 0, 174.8, -37.0, 0, True, 0, 0, 0, None, 0, None, False, 0]]}

    class Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, params=None, headers=None):
            calls.append(params)
            return Resp()

    monkeypatch.setattr(live.httpx, "Client", Client)
    live.PLANES.__init__()
    # The app's background world snapshot (started with the app, first run a minute later) must not ask
    # through this fake meanwhile: on a slow runner it woke mid-test and counted as a second request.
    monkeypatch.setattr(live.PLANES, "world_every", lambda: 0.0)
    monkeypatch.setattr(live.PLANES.aircraft, "due", lambda: False)
    p = client.get("/api/v1/live/planes", params={"west": 170, "south": -45, "east": 190, "north": -30, "wait": True}).json()
    assert [f["properties"]["callsign"] for f in p["features"]] == ["ANZ1"]  # the one on the ground left out
    assert len(calls) == 1 and "lamin" not in calls[0]  # two big boxes cost more than the world: one world request
    client.get("/api/v1/live/planes", params={"west": 172, "south": -40, "east": 176, "north": -35, "wait": True})
    assert len(calls) == 1  # inside the last box, within the minute: no new request


def test_live_planes_keep_last_after_limit(monkeypatch, tmp_path):
    class Resp:
        status_code = 429
        headers = {"X-Rate-Limit-Retry-After-Seconds": "7200"}

    class Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, params=None, headers=None):
            calls.append(1)
            return Resp()

    calls = []
    monkeypatch.setattr(live.httpx, "Client", Client)
    from worldmodel_api.planestore import PlaneStore

    # A store of its own: the default one (in the data folder) can hold planes other tests saved.
    planes = live.Planes(store=PlaneStore(tmp_path / "planes"), settings=lambda: {})
    planes.last = {"type": "FeatureCollection", "at": 0, "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [174.8, -37.0]}, "properties": {"id": "abc"}}]}
    got = planes.get(170, -45, 180, -30)
    assert len(got["features"]) == 1 and "about 2 hours" in got["error"] and "min ago" in got["error"]
    planes.last_at = 0  # long past the refresh gap, but OpenSky said wait: no new request
    planes.get(170, -45, 180, -30)
    assert len(calls) == 1


def test_live_ships_need_a_key_and_read_messages(client, monkeypatch):
    monkeypatch.delenv("AISSTREAM_API_KEY", raising=False)
    r = client.get("/api/v1/live/ships", params={"west": 170, "south": -45, "east": 180, "north": -30}).json()
    assert "AISSTREAM_API_KEY" in r["note"] and "error" not in r  # Open Waters still brings ships without a key
    assert "AISSTREAM_API_KEY" in live.Ships(settings=lambda: {"openwaters_ships": False}).get(170, -45, 180, -30)["error"]
    ships = live.Ships()
    ships.take({"MessageType": "PositionReport", "MetaData": {"MMSI": 512000001, "ShipName": "AOTEAROA ", "latitude": -36.8, "longitude": 174.8},
                "Message": {"PositionReport": {"Sog": 12.5, "TrueHeading": 511, "Cog": 80}}})
    ships.take({"MessageType": "ShipStaticData", "MetaData": {"MMSI": 512000002, "ShipName": "NO POSITION"}, "Message": {}})
    monkeypatch.setenv("AISSTREAM_API_KEY", "k")
    monkeypatch.setattr(ships, "_run", lambda key: None)
    got = ships.get(170, -45, 180, -30)
    assert [(f["properties"]["name"], f["properties"]["heading"]) for f in got["features"]] == [("AOTEAROA", 80)]


def test_live_ships_keep_the_reason_they_stopped(monkeypatch):
    monkeypatch.setenv("AISSTREAM_API_KEY", "bad")
    ships = live.Ships()
    started = []

    def run(key):
        started.append(key)
        ships.take({"error": "Api Key Is Not Valid"})  # what aisstream sends before closing
        ships.failed_at = live.time.time()  # as the real _run records when the socket closes

    monkeypatch.setattr(ships, "_run", run)
    ships.get(170, -45, 180, -30)
    ships.thread.join(2)
    again = ships.get(170, -45, 180, -30)  # within the retry gap: not started again, the reason still shown
    assert len(started) == 1 and "Api Key Is Not Valid" in again["error"] and "Settings > Keys" in again["error"]
    assert "Connecting" in again["note"]


def test_ship_error_words():
    class ConnectionClosedError(Exception):
        pass

    assert "wrong or expired key" in live._ship_error(ConnectionClosedError("received 1008"))
    assert "Could not reach" in live._ship_error(OSError("blocked"))


def test_port_pressure(client, tmp_path):
    con = duckdb.connect(str(tmp_path / "w.duckdb"))
    start = date(2023, 1, 2)
    weeks = []
    for i in range(80):
        w = start + timedelta(days=7 * i)
        v = 50.0 if i < 76 else 25.0  # the last four weeks at half
        weeks += [("port", "port1", "NZL", w, v, v * 1000, 50.0, v / 50), ("port", "port2", "NZL", w, 30.0, None, 30.0, 1.0)]
    con.executemany("INSERT INTO traffic_weekly VALUES (?, ?, ?, ?, ?, ?, ?, ?)", weeks)
    curve = json.dumps([1, 1, 1, 1, 0.5, 0.6, 0.9, 1.0] + [1.0] * 13)
    con.executemany(f"INSERT INTO traffic_impacts VALUES (?, ?, 'portwatch', ?, 'cyclone', 'NZL', ?, ?, 'port', ?, ?, 50, ?, ?, ?, ?, ?, 5, true, '{curve}')",
                    [("e1|port:port1", "portwatch:e1", "Cyclone A", date(2023, 6, 5), date(2023, 6, 8), "port1", "Auckland", -50.0, date(2023, 6, 5), 45.0, 45000, 14),
                     ("e2|port:port2", "portwatch:e2", "Cyclone B", date(2023, 9, 4), date(2023, 9, 4), "port2", "Tauranga", -30.0, date(2023, 9, 4), 12.0, None, None)])
    # A flood the same week, from the app's own events: the same worst week, so the same fall
    con.execute(f"""INSERT INTO traffic_impacts VALUES ('e3|port:port1', 'event:e3', 'events', 'Flood in Auckland', 'flood', 'NZL', DATE '2023-06-04',
                    DATE '2023-06-08', 'port', 'port1', 'Auckland', 50, -50, DATE '2023-06-05', 46, 46000, 14, 5, true, '{curve}')""")
    con.execute("INSERT INTO port_links VALUES ('port1', 'port2', 1.5, 12000, 0.12, 'portwatch', 'v1')")
    con.execute("INSERT INTO port_daily VALUES ('port1', 'NZL', DATE '2024-07-01', 10, 6, 2, 0, 2, 0, 1000, 2000, 'portwatch', 'v1')")
    con.close()
    pl = {p["id"]: p for p in client.get("/api/v1/transport/pressure/places").json()}
    assert pl["port1"]["vs_normal"] == -50.0 and pl["port2"]["vs_normal"] == 0.0 and pl["port1"]["weekly"] > 40
    one = client.get("/api/v1/transport/pressure/port/port1", params={"event": "e1|port:port1"}).json()
    assert len(one["weeks"]) == 80 and one["impacts"][0]["recover_days"] == 14 and one["impacts"][0]["curve"][4] == 0.5
    assert one["links"][0] == {**one["links"][0], "direction": "out", "port_id": "port2", "days": 1.5, "share": 12.0}
    assert one["mix"][0]["type"] == "container" and one["mix"][0]["share"] == 60.0
    assert one["knock_on"][0]["port_id"] == "port2" and one["knock_on"][0]["vs_normal"] == 0.0
    hits = client.get("/api/v1/transport/impacts").json()
    assert [h["impact_id"] for h in hits] == ["e1|port:port1", "e2|port:port2"]
    assert hits[0]["hazard_name"] == "Storm" and [a["title"] for a in hits[0]["also"]] == ["Flood in Auckland"]  # one fall, listed once
    assert [h["title"] for h in client.get("/api/v1/transport/impacts", params={"hazard": "cyclone"}).json()] == ["Cyclone A", "Cyclone B"]
    assert client.get("/api/v1/transport/impacts", params={"hazard": "flood"}).json() == []
    assert client.get("/api/v1/transport/impacts", params={"entity": "AUS"}).json() == []
    pat = client.get("/api/v1/transport/patterns").json()
    cy = pat["curves"][0]
    assert len(pat["curves"]) == 1 and cy["name"] == "Storms"
    assert cy["hazard"] == "cyclone" and cy["n"] == 2 and cy["mean"][4] == 0.5 and cy["recover_median"] == 14
    assert {r["id"] for r in pat["resilience"]} == {"port1", "port2"}
    lay = client.get("/api/v1/layers/port_pressure").json()
    assert lay["type"] == "FeatureCollection"  # no ports layer in the sample: no coordinates, so no dots
    m = client.get("/api/v1/transport/pressure/map").json()
    assert m["span"] == {"first": "2023-01-02", "last": (start + timedelta(days=7 * 79)).isoformat()}
    # Looking back: the four weeks to mid-2023 were normal for port1, the last four were not
    back = {p["id"]: p for p in ports.places(main.rows, end=date(2023, 7, 5), weeks=4)}
    assert back["port1"]["vs_normal"] == 0.0 and back["port1"]["as_of"] == "2023-07-09" and back["port1"]["from"] == "2023-06-12"
    assert {p["id"]: p for p in ports.places(main.rows)}["port1"]["vs_normal"] == -50.0
    assert ports.places(main.rows, end=date(2000, 1, 1))[0]["as_of"] == "2023-01-08"  # before the first week: the first week
    c = client.get("/api/v1/transport/pressure-country/NZL").json()
    assert [p["id"] for p in c["ports"]] == ["port1", "port2"] and len(c["ports"][0]["weeks"]) == 26


def test_port_goods(client, tmp_path):
    con = duckdb.connect(str(tmp_path / "w.duckdb"))
    rows = []
    for m in range(1, 13):
        p = date(2024, m, 1)
        rows += [("NZ:tauranga", "Port of Tauranga", "port2", "sea", "NZL", p, "M", "out", "04", "Dairy, eggs and honey", "",
                  800.0, 4e6, "NZD"),
                 ("NZ:tauranga", "Port of Tauranga", "port2", "sea", "NZL", p, "M", "out", "44", "Wood and logs", "",
                  5000.0, 2e6, "NZD"),
                 ("NZ:tauranga", "Port of Tauranga", "port2", "sea", "NZL", p, "M", "in", "27", "Oil, gas and coal", "",
                  2000.0, 1e6, "NZD"),
                 ("NZ:tauranga", "Port of Tauranga", "port2", "sea", "NZL", p, "M", "out", "TOTAL", "All goods", "CHN",
                  5800.0, 6e6, "NZD"),
                 ("NZ:akl-air", "Auckland Airport", None, "air", "NZL", p, "M", "in", "87", "Vehicles", "", 3.0, 5e5, "NZD")]
    rows.append(("AU:port-hedland", "Port Hedland", None, "sea", "AUS", date(2024, 6, 30), "FY", "out", "TOTAL", "All goods", "",
                 5.6e8, 8.4e10, "AUD"))
    con.executemany("INSERT INTO port_goods VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'x', 'v1')", rows)
    con.close()
    cs = {c["entity_id"]: c for c in client.get("/api/v1/transport/goods/countries").json()}
    assert cs["NZL"]["ports"] == 2 and cs["AUS"]["ports"] == 1
    ps = client.get("/api/v1/transport/goods/ports/NZL").json()
    assert [p["key"] for p in ps] == ["NZ:tauranga", "NZ:akl-air"]
    assert ps[0]["out_t"] == 5800 * 12 and ps[0]["in_v"] == 12e6 and ps[0]["from"] == "2024-01-01"
    assert client.get("/api/v1/transport/goods/for/port2").json() == ["NZ:tauranga"]
    one = client.get("/api/v1/transport/goods/port/NZ:tauranga").json()
    assert one["measure"] == "value" and one["goods"][0]["id"] == "04" and one["partners"][0]["id"] == "CHN"
    assert one["years"] == [{"year": 2024, "full": True, "in_t": 24000, "out_t": 69600, "in_v": 12e6, "out_v": 72e6}]
    assert {k["id"] for k in one["mix"]["keys"]} == {"04", "44", "27"}
    au = client.get("/api/v1/transport/goods/port/AU:port-hedland").json()
    assert au["years"][0]["out_t"] == 5.6e8 and au["goods"] == [] and au["freq"] == "FY"
    assert client.get("/api/v1/transport/goods/port/nope").status_code == 404


def test_airport_years_and_port_near(client, tmp_path):
    con = duckdb.connect(str(tmp_path / "w.duckdb"))
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [174.78, -36.84]}, "properties": {"id": "port1", "name": "Auckland"}}]}
    con.execute("INSERT INTO layers VALUES ('ports', 'Ports', '', 'point', 'portwatch', 'v1', 1, ?)", [json.dumps(fc)])
    con.close()
    # by ICAO, IATA or both (any case); unknown codes give no years
    a = client.get("/api/v1/transport/airport", params=[("code", "nzaa"), ("code", "AKL")]).json()
    assert a["years"][-1] == {"year": 2024, "passengers": 18500000, "freight_t": 140000} and a["name"] == "Auckland"
    assert client.get("/api/v1/transport/airport", params={"code": "XXXX"}).json()["years"] == []
    got = client.get("/api/v1/transport/port-near", params={"lat": -36.85, "lon": 174.77}).json()
    assert got["id"] == "port1" and got["km"] < 2
    assert client.get("/api/v1/transport/port-near", params={"lat": -41.3, "lon": 174.8}).json() is None


def test_busiest_airports_filters(client):
    t = client.get("/api/v1/transport/airports").json()
    assert [r["airport"] for r in t["rows"]] == ["LFPG", "NZAA", "NZWN"] and t["total"] == 3 and t["years"][0] == 2024
    nzaa = next(r for r in t["rows"] if r["airport"] == "NZAA")
    assert round(nzaa["change"], 3) == round(18.5 / 17 - 1, 3) and round(nzaa["intl_share"], 3) == round(6 / 18.5, 3)
    assert round(nzaa["flights_day"]) == round(120000 / 365) and round(nzaa["per_flight"]) == round(18500000 / 120000)
    paris = t["rows"][0]
    assert round(paris["vs_2019"], 3) == round(70.3 / 76 - 1, 3)
    assert [r["airport"] for r in client.get("/api/v1/transport/airports", params={"place": "NZL"}).json()["rows"]] == ["NZAA", "NZWN"]
    assert [r["airport"] for r in client.get("/api/v1/transport/airports", params={"size": "10m", "sort": "growth"}).json()["rows"]] == \
        ["NZAA", "LFPG"]
    assert [r["airport"] for r in client.get("/api/v1/transport/airports", params={"year": 2019}).json()["rows"]] == ["LFPG"]
    assert any(p["id"] == "NZL" and p["n"] == 2 for p in t["places"])


def test_opensky_credits_and_pacing(monkeypatch, tmp_path):
    assert live.credits([(170, -40, 175, -35)]) == 1  # 25 square degrees
    assert live.credits([(170, -45, 180, -35)]) == 2
    assert live.credits([(160, -50, 180, -30)]) == 3
    assert live.credits([(-180, -90, 180, 90)]) == 4
    assert live.credits(live.boxes(170, -45, 190, -30)) == 6  # two boxes across the date line


def test_planes_world_snapshot_yields_to_the_map(monkeypatch, tmp_path):
    from worldmodel_api.planestore import PlaneStore

    monkeypatch.delenv("OPENSKY_CLIENT_ID", raising=False)
    planes = live.Planes(store=PlaneStore(tmp_path / "planes"), settings=lambda: {})
    monkeypatch.setattr(live, "to_utc_midnight", lambda now=None: 43200.0)  # half the day to come
    assert planes.left() == 400
    planes.remaining = 90  # less than half of the 200 for the rest of the day: no background world asks
    assert planes.left() - 4 < 400 * 0.5 * 43200 / 86400


def test_live_planes_count_credits_from_header(monkeypatch, tmp_path):
    class Resp:
        status_code = 200
        headers = {"X-Rate-Limit-Remaining": "250"}

        def raise_for_status(self):
            pass

        def json(self):
            return {"states": [["abc", "ANZ1 ", "New Zealand", 0, 0, 174.8, -37.0, 10000, False, 250, 90, 0, None, 0, None, False, 0],
                               ["far", "BAW1 ", "United Kingdom", 0, 0, -0.4, 51.5, 10000, False, 250, 90, 0, None, 0, None, False, 0]]}

    class Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, params=None, headers=None):
            return Resp()

    monkeypatch.setattr(live.httpx, "Client", Client)
    monkeypatch.delenv("OPENSKY_CLIENT_ID", raising=False)
    from worldmodel_api.planestore import PlaneStore

    planes = live.Planes(store=PlaneStore(tmp_path / "planes"), settings=lambda: {})
    got = planes.get(100, -60, 200, 10)  # a big view: the world is asked, the answer cut to the view
    assert [f["properties"]["id"] for f in got["features"]] == ["abc"]
    assert planes.spent == 4 and planes.left() == 250


def test_population_grid_one_grid_a_zoom(client):
    def got(zoom):
        fc = client.get("/api/v1/geo/pop_grid", params={"west": 170, "south": -40, "east": 180, "north": -30, "zoom": zoom}).json()
        return [(f["properties"]["deg"], f["properties"]["people"]) for f in fc["features"]]

    assert got(2) == [(1.0, 2_000_000)]
    assert got(4) == [(0.25, 1_500_000), (0.25, 300)]  # most people first, only the 0.25° grid
    assert got(7) == [(0.1, 900_000)]


def test_towns_biggest_first_and_more_closer_in(client):
    near = client.get("/api/v1/geo/towns", params={"west": 160, "south": -50, "east": 180, "north": -30, "zoom": 7}).json()
    assert [f["properties"]["name"] for f in near["features"]] == ["Auckland", "Wellington", "Timaru"]
    assert near["features"][1]["properties"]["capital"] == "national"
    far = client.get("/api/v1/geo/towns", params={"zoom": 1}).json()
    assert far["least"] == 300_000 and [f["properties"]["name"] for f in far["features"]] == ["Auckland"]


def test_chokepoints_for_ship_coverage(client, monkeypatch):
    from worldmodel_api import journeys, main

    feat = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [32.4, 30.6]},
            "properties": {"id": "chokepoint1", "name": "Suez Canal", "daily": 70.0}}
    monkeypatch.setattr(journeys, "_layer", lambda q, layer_id: [feat] if layer_id == "chokepoints" else [])
    journeys._index.pop("chokepoints", None)
    got = journeys.chokepoints(main.rows)
    assert got[0]["name"] == "Suez Canal" and got[0]["daily"] == 30.0 and got[0]["as_of"]  # the last 30 days, not the yearly figure
    journeys._index.pop("chokepoints", None)


def test_ship_error_after_reports_is_not_a_key_problem():
    class ConnectionClosedError(Exception):
        pass

    words = live._ship_error(ConnectionClosedError("no close frame received or sent"), 3, got=12000)
    assert "after 12,000 reports" in words and "key" not in words and "3 s" in words


def test_working_connection_is_opened_again_at_once(tmp_path, monkeypatch):
    from worldmodel_api import live_ships
    from worldmodel_api.shipstore import ShipStore

    class ConnectionClosedError(Exception):
        pass

    ships = live.Ships(store=ShipStore(tmp_path / "ships"), settings=lambda: {})
    monkeypatch.setattr(ships, "wanted", lambda: True)
    monkeypatch.setattr(live_ships, "QUICK_RETRY", 0)
    monkeypatch.setattr(live_ships, "GOOD_FOR", 0)
    rounds = []

    async def listen(key):
        rounds.append(key)
        if len(rounds) == 1:  # works for a while, then aisstream drops it
            ships.conn_got_now = 500
            raise ConnectionClosedError("no close frame received or sent")
        raise OSError("blocked")  # the reopening fails: the slow way, with the reason on show

    monkeypatch.setattr(ships, "_listen", listen)
    ships._run("k")
    assert len(rounds) == 2 and ships.drops == 1 and ships.fails == 1
    assert "Could not reach" in ships.error and not ships.connected


def test_aisstream_closed(monkeypatch):
    """aisstream.io closed on 31 December 2026: no connection, even with a key, and the map says so."""
    from worldmodel_api import live_ships

    monkeypatch.delenv("WORLDMODEL_AISSTREAM", raising=False)
    monkeypatch.setenv("AISSTREAM_API_KEY", "k")
    s = live.Ships(settings=lambda: {"openwaters_ships": False})
    assert live_ships.aisstream_closed() and s.key() == "" and not s.wanted()
    assert "closed" in s.get(170, -45, 180, -30)["error"]
    monkeypatch.setenv("WORLDMODEL_AISSTREAM", "1")
    assert s.key() == "k"


def test_aisstream_same_failure_written_once(caplog):
    """The same failure every 10 minutes is one console line, not one each time."""
    import logging

    s = live.Ships(settings=lambda: {})
    caplog.set_level(logging.INFO)
    for _ in range(5):
        s._failed(OSError("[Errno 11001] getaddrinfo failed"))
    lines = [r for r in caplog.records if "aisstream stopped" in r.getMessage() and r.levelno >= logging.WARNING]
    assert len(lines) == 1
    s._failed(RuntimeError("something else"))
    lines = [r for r in caplog.records if "aisstream stopped" in r.getMessage() and r.levelno >= logging.WARNING]
    assert len(lines) == 2
