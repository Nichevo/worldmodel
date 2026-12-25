"""Routes flown: OpenSky's daily list of every flight, routes between airports, a plane's flights."""

import json
from itertools import pairwise
from datetime import UTC, datetime

import pytest

from worldmodel_api import airbusy, flightlists

AIRPORTS = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [174.79, -37.01]},
     "properties": {"icao": "NZAA", "iata": "AKL", "name": "Auckland Airport", "city": "Auckland", "country": "NZL"}},
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [151.18, -33.94]},
     "properties": {"icao": "YSSY", "iata": "SYD", "name": "Sydney Airport", "city": "Sydney", "country": "AUS"}},
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [174.81, -41.33]},
     "properties": {"icao": "NZWN", "iata": "WLG", "name": "Wellington Airport", "city": "Wellington", "country": "NZL"}},
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-118.41, 33.94]},
     "properties": {"icao": "KLAX", "iata": "LAX", "name": "Los Angeles", "city": "Los Angeles", "country": "USA"}}]}


def q(sql, params):
    return [{"geojson": json.dumps(AIRPORTS)}] if params and params[0] == "airports" else []


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    from worldmodel_api import journeys

    journeys._index.pop("airports_by_icao", None)
    flightlists._route_cache.clear()
    flightlists._day_cache.clear()
    return tmp_path


def ts(day: str, hour: int) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp()) + hour * 3600


def flight(icao, cs, dep, arr, day, hour):
    return {"icao24": icao, "callsign": cs + " ", "estDepartureAirport": dep, "estArrivalAirport": arr,
            "firstSeen": ts(day, hour), "lastSeen": ts(day, hour) + 3 * 3600}


def test_compact_and_summarise():
    rows = flightlists.compact([flight("c81e05", "ANZ103", "NZAA", "YSSY", "2026-11-20", 8),
                                flight("c81e05", "ANZ103", "NZAA", "YSSY", "2026-11-20", 8),  # twice: kept once
                                flight("7c1234", "QFA144", "YSSY", "NZAA", "2026-11-20", 10),
                                flight("c80000", "ZKABC", "NZWN", None, "2026-11-20", 3)])
    assert len(rows) == 3 and rows[0][:4] == ["c81e05", "ANZ103", "NZAA", "YSSY"]
    got = flightlists.summarise(rows, lambda icao: "B789" if icao == "c81e05" else None)
    p = got["pairs"]["NZAA|YSSY"]
    assert p["n"] == 2 and p["ab"] == 1 and p["airlines"] == {"ANZ": 1, "QFA": 1} and p["types"] == {"B789": 1, "-": 1}
    assert p["hours"][8] == 1 and p["hours"][10] == 1
    assert got["no_airport"] == 1 and got["airports"]["NZWN"] == {"dep": 1} and got["airports"]["NZAA"] == {"dep": 1, "arr": 1}


class Resp:
    def __init__(self, code, body=None, left=None):
        self.status_code, self._body = code, body
        self.headers = {"X-Rate-Limit-Remaining": str(left)} if left is not None else {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return self._body


class Client:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def get(self, url, headers=None, params=None):
        self.asked.append(params)
        return self.answer(params)


def test_fetch_day_in_pieces_and_resume(monkeypatch):
    monkeypatch.setattr(flightlists, "ASK_GAP", 0)
    monkeypatch.setattr(flightlists, "_type_of", lambda: None)
    day = "2026-11-20"
    state = {"n": 0}

    def answer(params):
        state["n"] += 1
        if state["n"] == 5:
            return Resp(429)
        hour = (params["begin"] - ts(day, 0)) // 3600
        return Resp(200, [flight("c81e05", f"ANZ{hour}", "NZAA", "YSSY", day, hour)], left=3000)

    c = flightlists.Collector()
    with pytest.raises(flightlists.Refused):
        c.fetch_day(Client(answer), day)
    assert not flightlists.has_day(day)
    again = Client(answer)
    c.fetch_day(again, day)  # the 4 pieces fetched before are not asked again
    assert len(again.asked) == 8 and flightlists.has_day(day) and c.remaining == 3000
    assert len(flightlists.load_day(day)) == 12
    assert all(p["end"] - p["begin"] == 7200 for p in again.asked)


def test_server_error_keeps_pieces_and_round_goes_on(monkeypatch):
    """OpenSky's /flights/all often answers 502/503 or times out on a busy piece: the pieces got so far
    are kept, and the round ends with a note instead of an error that loses them."""
    import httpx

    monkeypatch.setattr(flightlists, "ASK_GAP", 0)
    monkeypatch.setattr(flightlists, "_type_of", lambda: None)
    day = "2026-11-20"
    state = {"n": 0}

    def answer(params):
        state["n"] += 1
        if state["n"] == 4:
            raise httpx.ReadTimeout("slow")
        hour = (params["begin"] - ts(day, 0)) // 3600
        return Resp(200, [flight("c81e05", f"ANZ{hour}", "NZAA", "YSSY", day, hour)])

    c = flightlists.Collector()
    monkeypatch.setattr(c, "wanted", lambda now, keep: [day])
    st = c.round({}, client=Client(answer), now=ts("2026-11-22", 12))
    assert "did not give" in (st.get("error") or "") and not flightlists.has_day(day)
    again = Client(answer)
    c.fetch_day(again, day)
    assert len(again.asked) == 9 and len(flightlists.load_day(day)) == 12


def seed(days: dict[str, int]):
    for d, n in days.items():
        rows = flightlists.compact([flight(f"c8{i:04x}", f"ANZ{i}", "NZAA" if i % 2 else "YSSY", "YSSY" if i % 2 else "NZAA", d, i % 24)
                                    for i in range(n)]
                                   + [flight("c81e05", "ANZ401", "NZWN", "NZAA", d, 6)])
        flightlists.save_day(d, rows)


def test_routes_map_pair_airport_table():
    seed({f"2026-10-{d:02d}": 10 for d in range(1, 29)} | {f"2026-11-{d:02d}": 14 for d in range(1, 8)})
    m = flightlists.map_routes(q, days=7)
    lines = [f for f in m["features"] if f["properties"]["kind"] == "route"]
    akl_syd = next(f for f in lines if {f["properties"]["a"], f["properties"]["b"]} == {"NZAA", "YSSY"})
    assert akl_syd["properties"]["per_day"] == 14 and m["days"] == 7
    pts = {f["properties"]["icao"] for f in m["features"] if f["properties"]["kind"] == "airport"}
    assert pts == {"NZAA", "YSSY", "NZWN"}
    coords = akl_syd["geometry"]["coordinates"]
    assert all(abs(b[0] - a[0]) < 180 for a, b in pairwise(coords))  # no jump at the date line
    # with an airport picked, its routes start there
    m2 = flightlists.map_routes(q, days=7, airport="NZWN", min_per_day=5)
    wn = [f for f in m2["features"] if f["properties"]["kind"] == "route" and f["properties"]["focus"]]
    assert len(wn) == 1 and wn[0]["geometry"]["coordinates"][0] == [174.81, -41.33]

    p = flightlists.pair(q, "YSSY", "NZAA", days=7)
    assert p["per_day"] == 14 and p["change_pct"] == 40.0 and p["a_name"] == "Sydney"
    assert p["airlines"][0]["code"] == "ANZ" and len(p["series"]) == 35
    assert p["from_a"] + p["from_b"] == 98

    a = flightlists.airport(q, "AKL", days=7)
    assert a["icao"] == "NZAA" and a["destinations"][0]["icao"] == "YSSY" and a["countries"][0]["country"] == "AUS"

    t = flightlists.table(q, country="NZL", days=7)
    assert t["rows"][0]["per_day"] == 14 and t["rows"][0]["change_pct"] == 40.0
    tc = flightlists.table(q, days=7, by="country")
    assert {(r["a"], r["b"]) for r in tc["rows"]} == {("AUS", "NZL"), ("NZL", "NZL")}


def test_plane_flights():
    seed({"2026-11-01": 4, "2026-11-02": 4})
    got = flightlists.plane_flights(q, "C81E05", days=14)
    assert [f["from_name"] for f in got["flights"]] == ["Wellington", "Wellington"]
    assert got["flights"][0]["first_seen"] > got["flights"][1]["first_seen"]


def test_busy_hours_from_the_daily_list(monkeypatch):
    seed({"2026-11-01": 6})
    now = ts("2026-11-03", 12)
    monkeypatch.setattr(airbusy, "BACKFILL_DAYS", 3)
    todo = [{"icao": "NZAA", "tz": "Pacific/Auckland"}, {"icao": "NZWN", "tz": "Pacific/Auckland"}]
    got = airbusy.Collector().count_from_lists(todo, now, {"routes_long_flights": False})
    assert got == 1  # only 1 Nov is saved (2 Nov is not complete yet)
    store = json.loads((airbusy.root() / "NZWN.json").read_text())
    assert store["done"] == ["2026-11-01"]
    total = sum(sum(v["dep"]) for v in store["parts"]["2026-11-01"].values())
    assert total == 1


def test_collector_waits_on_low_allowance(monkeypatch):
    c = flightlists.Collector()
    c.remaining = 100
    asked = []
    monkeypatch.setattr(c, "fetch_day", lambda client, d: asked.append(d))
    now = ts("2026-11-20", 12)
    out = c.round({}, client=object(), now=now)
    assert len(asked) == 1 and "Older days wait" in (out.get("error") or "")


def test_long_flights_added_once(monkeypatch):
    """/flights/all never holds a flight over two hours: each listed airport's departures and arrivals add
    them, without counting a flight twice or on two days."""
    monkeypatch.setattr(flightlists, "ASK_GAP", 0)
    monkeypatch.setattr(flightlists, "_type_of", lambda: None)
    day = "2026-11-20"
    flightlists.save_day(day, flightlists.compact([flight("c80001", "ANZ401", "NZWN", "NZAA", day, 6)]))
    assert flightlists.has_day(day) and not flightlists.has_long(day)
    assert not flightlists.day_ready(day) and flightlists.day_ready(day, {"routes_long_flights": False})
    long_haul = {"icao24": "c81e05", "callsign": "ANZ6", "estDepartureAirport": "NZAA", "estArrivalAirport": "KLAX",
                 "firstSeen": ts(day, 3), "lastSeen": ts(day, 15)}
    from_before = {"icao24": "7c0001", "callsign": "QFA143", "estDepartureAirport": "YSSY", "estArrivalAirport": "NZAA",
                   "firstSeen": ts(day, 0) - 3600, "lastSeen": ts(day, 2)}  # left the day before from a listed airport
    from_unlisted = {"icao24": "c00001", "callsign": "FJI411", "estDepartureAirport": "NFFN", "estArrivalAirport": "NZAA",
                     "firstSeen": ts(day, 0) - 3600, "lastSeen": ts(day, 2)}

    def answer(params):
        kind = "departure" if "departure" in params.get("_url", "") else "arrival"
        if params["airport"] == "NZAA" and kind == "departure":
            return Resp(200, [long_haul, flight("c80001", "ANZ401", "NZWN", "NZAA", day, 6)], left=2000)
        if params["airport"] == "NZAA":
            return Resp(200, [from_before, from_unlisted, flight("c80001", "ANZ401", "NZWN", "NZAA", day, 6)])
        if params["airport"] == "KLAX" and kind == "arrival":
            return Resp(200, [long_haul])
        return Resp(404)

    class UrlClient(Client):
        def get(self, url, headers=None, params=None):
            return super().get(url, headers, {**params, "_url": url})

    c = flightlists.Collector()
    cl = UrlClient(answer)
    aps = [{"icao": "NZAA", "country": "NZL"}, {"icao": "YSSY", "country": "AUS"}, {"icao": "KLAX", "country": "USA"}]
    asks = c.asks(aps)
    assert asks == ["NZAA:departure", "NZAA:arrival", "YSSY:departure", "YSSY:arrival", "KLAX:departure"]
    c.fill_long(cl, day, aps)
    assert len(cl.asked) == 5 and c.remaining == 2000
    rows = flightlists.load_day(day)
    assert sorted(r[1] for r in rows) == ["ANZ401", "ANZ6", "FJI411"]  # QFA143 belongs to the day before (YSSY departures)
    assert flightlists.has_long(day) and flightlists.day_ready(day) and not flightlists.long_path(day).exists()


def test_long_flights_resume_after_refusal(monkeypatch):
    monkeypatch.setattr(flightlists, "ASK_GAP", 0)
    monkeypatch.setattr(flightlists, "_type_of", lambda: None)
    day = "2026-11-20"
    flightlists.save_day(day, [])
    state = {"n": 0}

    def answer(params):
        state["n"] += 1
        return Resp(429) if state["n"] == 3 else Resp(404)

    asks = ["NZAA:departure", "NZAA:arrival", "YSSY:departure", "YSSY:arrival"]
    c = flightlists.Collector()
    with pytest.raises(flightlists.Refused):
        c.fill_long(Client(answer), day, asks)
    assert flightlists.long_path(day).exists() and not flightlists.has_long(day)
    again = Client(answer)
    c.fill_long(again, day, asks)
    assert len(again.asked) == 2 and flightlists.has_long(day)


def test_long_flights_show_before_the_list_is_done(monkeypatch):
    """What came in before OpenSky stopped is added to the day at once, and kept answers from an
    older run are added on the next round without asking again."""
    monkeypatch.setattr(flightlists, "ASK_GAP", 0)
    monkeypatch.setattr(flightlists, "_type_of", lambda: None)
    day = "2026-11-20"
    base = flightlists.compact([flight("c80001", "ANZ401", "NZWN", "NZAA", day, 6)])
    flightlists.save_day(day, base)
    akl_syd = {"icao24": "c81e05", "callsign": "ANZ103", "estDepartureAirport": "NZAA", "estArrivalAirport": "YSSY",
               "firstSeen": ts(day, 3), "lastSeen": ts(day, 6)}

    def answer(params):
        return Resp(200, [akl_syd]) if params["airport"] == "NZAA" else Resp(429)

    asks = ["NZAA:departure", "YSSY:departure", "KLAX:departure"]
    c = flightlists.Collector()
    with pytest.raises(flightlists.Refused):
        c.fill_long(Client(answer), day, asks)
    assert sorted(r[1] for r in flightlists.load_day(day)) == ["ANZ103", "ANZ401"] and not flightlists.has_long(day)
    m = flightlists.map_routes(q, days=1, min_per_day=0, scope="international")
    assert [(f["properties"]["a"], f["properties"]["b"]) for f in m["features"] if f["properties"]["kind"] == "route"] == [("NZAA", "YSSY")]
    # a state kept by an older run (asked, never added): added without asking
    import gzip as gz
    with gz.open(flightlists.long_path(day), "rt") as fh:
        st = json.load(fh)
    st.pop("merged"), st.pop("base")
    flightlists.save_day(day, base)
    with gz.open(flightlists.long_path(day), "wt") as fh:
        json.dump(st, fh)
    none = Client(lambda p: Resp(429))
    assert c.fill_long(none, day, asks, upto=1) == 0 and not none.asked
    assert sorted(r[1] for r in flightlists.load_day(day)) == ["ANZ103", "ANZ401"]


def test_domestic_and_international_apart():
    d = "2026-11-20"
    rows = flightlists.compact([flight(f"c8{i:04x}", f"ANZ{i}", "NZAA", "NZWN", d, i % 24) for i in range(20)]
                               + [flight("c81e05", "ANZ103", "NZAA", "YSSY", d, 8), flight("c81e06", "ANZ6", "NZAA", "KLAX", d, 3)])
    flightlists.save_day(d, rows)
    m = flightlists.map_routes(q, days=1, min_per_day=0, limit=1)
    lines = {(f["properties"]["a"], f["properties"]["b"]): f["properties"]["intl"] for f in m["features"] if f["properties"]["kind"] == "route"}
    # limit 1 of each kind: the busiest domestic route does not crowd out the international ones
    assert lines == {("NZAA", "NZWN"): False, ("NZAA", "YSSY"): True} and "(1 international)" in m["note"]
    mi = flightlists.map_routes(q, days=1, min_per_day=0, scope="international")
    assert {f["properties"]["intl"] for f in mi["features"] if f["properties"]["kind"] == "route"} == {True}
    akl = next(f["properties"] for f in mi["features"] if f["properties"].get("icao") == "NZAA")
    assert akl["intl_per_day"] == 2 and akl["dom_per_day"] == 0

    a = flightlists.airport(q, "AKL", days=1)
    assert a["domestic_per_day"] == 20 and a["international_per_day"] == 2
    assert [r["icao"] for r in a["top_international"]] == ["YSSY", "KLAX"] or [r["icao"] for r in a["top_international"]] == ["KLAX", "YSSY"]
    assert [r["icao"] for r in a["top_domestic"]] == ["NZWN"]
    ai = flightlists.airport(q, "AKL", days=1, scope="international")
    assert {r["icao"] for r in ai["destinations"]} == {"YSSY", "KLAX"}

    t = flightlists.table(q, days=1, scope="domestic")
    assert [(r["a"], r["b"]) for r in t["rows"]] == [("NZAA", "NZWN")] and t["rows"][0]["intl"] is False
    tc = flightlists.table(q, days=1, by="country", scope="international")
    assert {(r["a"], r["b"]) for r in tc["rows"]} == {("AUS", "NZL"), ("NZL", "USA")}


def test_busy_hours_wait_for_long_flights_then_count_again(monkeypatch):
    monkeypatch.setattr(airbusy, "BACKFILL_DAYS", 3)
    d = "2026-11-01"
    flightlists.save_day(d, flightlists.compact([flight("c80001", "ANZ401", "NZWN", "NZAA", d, 6)]))
    todo = [{"icao": "NZAA", "tz": "Pacific/Auckland"}]
    c, now = airbusy.Collector(), ts("2026-11-03", 12)
    assert c.count_from_lists(todo, now, {}) == 0  # long flights not in yet: waits
    assert c.count_from_lists(todo, now, {"routes_long_flights": False}) == 1  # counted without them
    flightlists.save_day(d, flightlists.compact([flight("c80001", "ANZ401", "NZWN", "NZAA", d, 6),
                                                 flight("c81e05", "ANZ6", "KLAX", "NZAA", d, 1)]), long=True)
    assert c.count_from_lists(todo, now, {}) == 1  # counted again with them
    store = json.loads((airbusy.root() / "NZAA.json").read_text())
    assert sum(sum(v["arr"]) for v in store["parts"][d].values()) == 2 and store["with_long"] == [d]
    assert c.count_from_lists(todo, now, {}) == 0


def test_long_flights_say_why_when_no_airports(monkeypatch):
    flightlists.save_day("2026-11-19", [])
    c = flightlists.Collector()
    monkeypatch.setattr(c, "listed", lambda s: [])
    msg = c.fill_long_days(None, {}, ts("2026-11-21", 12), 730)
    assert msg and "no airports" in msg
    assert c.status()["long_now"] is None and c.status()["long_of"] == 1


def test_routes_map_endpoint_passes_scope(monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api import main

    aps = {"NZAA": {"icao": "NZAA", "country": "NZL", "lon": 174.8, "lat": -37.0},
           "NZWN": {"icao": "NZWN", "country": "NZL", "lon": 174.8, "lat": -41.3},
           "YSSY": {"icao": "YSSY", "country": "AUS", "lon": 151.2, "lat": -33.9}}
    monkeypatch.setattr(flightlists, "_airports", lambda q: aps)
    d = "2026-11-20"
    flightlists.save_day(d, flightlists.compact([flight("c80001", "ANZ401", "NZWN", "NZAA", d, 6),
                                                 flight("c81e05", "ANZ103", "NZAA", "YSSY", d, 8)]))
    tc = TestClient(main.app)
    for scope, want in (("international", [True]), ("domestic", [False]), ("all", [False, True])):
        got = tc.get(f"/api/v1/routes/map?days=7&min_per_day=0&scope={scope}").json()
        assert sorted(f["properties"]["intl"] for f in got["features"] if f["properties"]["kind"] == "route") == want


def test_airport_card_airlines_and_weeks(monkeypatch):
    from worldmodel_api import place_cards

    monkeypatch.setattr(airbusy, "airports", lambda q, s=None: [])
    seed({f"2026-11-{d:02d}": 10 for d in range(1, 22)})
    card = place_cards.airport(q, ["NZAA", "AKL"], -37.0, 174.8, {"airport_delays_fetch": False})
    r = card["routes"]
    assert r["airlines"][0]["code"] == "ANZ" and r["airlines"][0]["per_day"] > 0
    assert len(r["weekly"]) == 3 and r["weekly"][-1]["per_day"] == 11  # 10 to or from AKL plus the WLG flight
    assert r["international"][0]["icao"] == "YSSY" and r["domestic"][0]["icao"] == "NZWN"
    assert card["delays"] is None


def test_airport_day_lists_each_flight(monkeypatch):
    monkeypatch.setattr(airbusy, "airports", lambda q, s=None: [{"icao": "NZAA", "tz": "Pacific/Auckland"}])
    d = "2026-11-20"
    flightlists.save_day(d, flightlists.compact([flight("c80001", "ANZ401", "NZWN", "NZAA", d, 6),
                                                 flight("c81e05", "ANZ103", "NZAA", "YSSY", d, 8)]))
    got = flightlists.airport_day(q, "AKL")
    assert got["day"] == d and got["tz"] == "Pacific/Auckland" and got["departures"] == 1 and got["arrivals"] == 1
    assert [(f["kind"], f["callsign"], f["other"], f["intl"]) for f in got["flights"]] == [
        ("departure", "ANZ103", "YSSY", True), ("arrival", "ANZ401", "NZWN", False)]
    assert got["flights"][0]["time"] == ts(d, 8) and got["flights"][1]["time"] == ts(d, 9)  # landing time


def test_long_flag_and_routes_kept_until_a_day_changes(tmp_path, monkeypatch):
    """has_long and merged read each day's routes file once per version of it (megabytes a day), not at every ask."""
    import json as _json

    from worldmodel_api import flightlists as F

    monkeypatch.setattr(F, "root", lambda: tmp_path)
    (tmp_path / "routes").mkdir(exist_ok=True)
    p = tmp_path / "routes" / "2026-12-01.json"
    p.write_text(_json.dumps({"pairs": {"NZAA|NZWN": {"n": 3}}, "airports": {}, "flights": 3, "long": False}))
    reads = []
    real = F._read
    monkeypatch.setattr(F, "_read", lambda path, d: reads.append(path) or real(path, d))
    assert F.has_long("2026-12-01") is False and F.has_long("2026-12-01") is False and len(reads) == 1
    a = F.merged(["2026-12-01"], counts_only=True)
    assert F.merged(["2026-12-01"], counts_only=True) is a and reads.count(p) == 2
    F._route_cache.clear()  # as after a restart: the day's counts come from their own small file
    assert F.merged(["2026-12-01"], counts_only=True)["pairs"] == a["pairs"] and reads.count(p) == 2
    assert F.days_saved() == ["2026-12-01"]
    p.write_text(_json.dumps({"pairs": {"NZAA|NZWN": {"n": 4}}, "airports": {}, "flights": 4, "long": True}))
    import os as _os
    _os.utime(p, ns=(p.stat().st_mtime_ns + 10**9, p.stat().st_mtime_ns + 10**9))
    assert F.has_long("2026-12-01") is True and F.merged(["2026-12-01"], counts_only=True)["pairs"]["NZAA|NZWN"]["n"] == 4
    assert F.great_circle((174.8, -36.8), (-118.4, 33.9)) == F.great_circle((174.8, -36.8), (-118.4, 33.9))
