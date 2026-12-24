"""Satellite part 2: what is inside a disaster, plants running, ships meeting at sea, fishing by sea zone."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from worldmodel_api import gfwevents, inside, plantheat, sathome, worthwatch


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    monkeypatch.setenv("GFW_API_TOKEN", "test-token")
    worthwatch.forget()
    return tmp_path


# ----------------------------------------------------------------------------- inside a disaster
ITEMS = [
    {"layer_id": "ports", "item_id": "p1", "name": "Bonny", "category": None, "size": 900.0, "entity_id": "NGA", "lat": 4.43, "lon": 7.15},
    {"layer_id": "refineries", "item_id": "r1", "name": "Port Harcourt refinery", "category": None, "size": None, "entity_id": "NGA", "lat": 4.75, "lon": 7.05},
    {"layer_id": "power_plants", "item_id": "g1", "name": "Afam", "category": "Gas", "size": 900.0, "entity_id": "NGA", "lat": 4.9, "lon": 7.3},
    {"layer_id": "power_plants", "item_id": "c1", "name": "Far coal", "category": "Coal", "size": 600.0, "entity_id": "NGA", "lat": 9.0, "lon": 7.3},
]


def place_q(sql, params=None):
    if "information_schema" in sql:
        return [{"x": 1}] if params and params[0] == "layer_items" else []
    layers, s, n, w, e = params
    return [dict(r) for r in ITEMS if r["layer_id"] in layers and s <= r["lat"] <= n and w <= r["lon"] <= e]


def test_area_of_event():
    box, how = inside.area_of({"kind": "FL", "lon": 7.1, "lat": 4.6})
    assert how == "within about 75 km of the event"
    assert box[0] < 7.1 < box[2] and box[1] < 4.6 < box[3]
    box, how = inside.area_of({"kind": "flood", "lon": 7.1, "lat": 4.6}, {"bbox": [6.9, 4.3, 7.4, 4.9]})
    assert box == [6.9, 4.3, 7.4, 4.9] and "Copernicus EMS" in how
    _, how = inside.area_of({"kind": "earthquake", "lon": 7.1, "lat": 4.6})
    assert "100 km" in how


def test_inside_counts_places_and_commodities():
    got = inside.for_event(place_q, "b", {"id": "FL1", "kind": "FL", "lon": 7.1, "lat": 4.6})
    assert got["people"] is None and got["farming"] is None
    assert got["places"]["ports"]["count"] == 1
    assert got["places"]["power_plants"]["mw_by_fuel"] == {"Gas": 900}
    assert "c1" not in [i["id"] for i in got["places"]["power_plants"]["items"]]
    ids = [s["id"] for s in got["sectors"]]
    assert "oil" in ids and "gas" in ids
    assert got["words"].startswith("Inside within about 75 km") and "1 refinery" in got["words"] and "900 MW" in got["words"]
    assert any("population grid" in n for n in got["notes"])


def test_inside_words_with_people_and_crops():
    w = inside.words(120000, {}, {"crops": [{"id": "rice", "name": "Rice", "of_world": 0.004}]}, "the box")
    assert w == "Inside the box: up to 120,000 people; 0.4% of the world's rice."
    assert inside.words(None, {}, None, "the box") == "Nothing the app holds the box."
    hit = inside.sectors_hit({}, {"crops": [{"id": "rice", "name": "Rice", "of_world": 0.004}, {"id": "wheat", "name": "Wheat", "of_world": 0.00001}],
                                  "animals": []})
    assert [s["id"] for s in hit] == ["rice"]


# ----------------------------------------------------------------------------- plants running
PLANT_ROWS = [
    {"layer_id": "refineries", "item_id": "r1", "name": "Big refinery", "category": None, "size": 300.0, "entity_id": "SGP", "lat": 1.25, "lon": 103.70},
    {"layer_id": "power_plants", "item_id": "g1", "name": "Gas plant", "category": "Gas", "size": 1200.0, "entity_id": "AUS", "lat": -33.0, "lon": 151.5},
]


def plant_q(sql, params=None):
    if "information_schema" in sql:
        return [{"x": 1}]
    return [dict(r) for r in PLANT_ROWS]


def firms(*points):
    head = "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,bright_ti5,frp,daynight\n"
    return head + "".join(f"{lat},{lon},330,0.4,0.4,2026-12-08,0130,N20,VIIRS,n,2.0NRT,290,{frp},N\n" for lat, lon, frp in points)


def test_sites_and_hot_sites(home):
    ss = plantheat.sites(plant_q)
    assert {s["sector"] for s in ss} == {"oil", "gas"}
    assert ss[1]["kind"] == "gas power plant"
    hot = plantheat.hot_sites(firms((1.251, 103.701, 5.5), (1.252, 103.702, 2.0), (1.40, 103.70, 9.0)), ss)
    assert hot == {"refineries:r1": [2, 7.5]}


def _history(days_back: int, hot_on, today: date):
    for i in range(days_back, 0, -1):
        d = (today - timedelta(days=i)).isoformat()
        plantheat.record(d, {"refineries:r1": [1, 3.0]} if hot_on(i) else {}, now=today)


def test_plant_gone_quiet(home):
    today = date(2026, 12, 8)
    _history(60, lambda i: i > 10, today)  # hot every day until 11 days ago
    d = plantheat.kept()
    st = plantheat.status(d, "refineries:r1", today)
    assert st["state"] == "quiet" and st["usual"] == 1.0
    fs = plantheat.finds(plant_q, today)
    assert len(fs) == 1 and fs[0]["watch"] == "heat" and fs[0]["confidence"] == "medium" and fs[0]["sector"] == "oil"
    assert "no heat seen for 10 days" in fs[0]["title"]
    assert plantheat.status(d, "power_plants:g1", today)["state"] == "cold"


def test_plant_newly_hot_and_running(home):
    today = date(2026, 12, 8)
    _history(60, lambda i: i <= 4, today)
    assert plantheat.status(plantheat.kept(), "refineries:r1", today)["state"] == "new"
    rows = plantheat.table(plant_q, "oil", today)
    assert rows[0]["state"] == "new" and rows[0]["name"] == "Big refinery"


def test_plant_too_few_days(home):
    today = date(2026, 12, 8)
    _history(3, lambda i: True, today)
    assert plantheat.status(plantheat.kept(), "refineries:r1", today)["state"] == "unknown"
    assert plantheat.finds(plant_q, today) == []


def test_read_today_once(home):
    today = date(2026, 12, 8)
    calls = []

    def get(url):
        calls.append(url)
        return firms((1.251, 103.701, 5.5))
    got = plantheat.read_today(plant_q, get, today)
    assert got["read"] and got["hot"] == 1
    assert not plantheat.read_today(plant_q, get, today)["read"]
    assert len(calls) == 1


# ----------------------------------------------------------------------------- ships meeting at sea
class R:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def json(self):
        return self.body


ENCOUNTER = {"id": "e1", "type": "encounter", "start": "2026-12-01T02:00:00.000Z", "end": "2026-12-01T07:30:00.000Z",
             "position": {"lat": -40.5, "lon": 172.9}, "regions": {"eez": ["8492"]},
             "distances": {"startDistanceFromShoreKm": 120.0, "startDistanceFromPortKm": 180.0},
             "vessel": {"id": "v1", "name": "SEA ONE", "ssvid": "412000001", "flag": "CHN", "type": "fishing"},
             "encounter": {"vessel": {"id": "v2", "name": "REEFER TWO", "ssvid": "636000002", "flag": "LBR", "type": "carrier"},
                           "medianDistanceKilometers": 0.05, "medianSpeedKnots": 1.2, "type": "carrier-fishing"}}


def test_parse_and_meeting_find():
    rows = gfwevents.parse_events({"entries": [ENCOUNTER, {"id": "bad", "position": {}}]})
    assert len(rows) == 1
    r = rows[0]
    assert r["hours"] == 5.5 and r["other"]["flag"] == "LBR" and r["eez"] == ["8492"]
    f = gfwevents.meeting_find(r)
    assert f["watch"] == "meet" and f["confidence"] == "medium" and f["sector"] == "fish"
    assert "SEA ONE (CHN) and REEFER TWO (LBR)" in f["why"] and f["title"] == "Two ships met at sea: fishing and carrier"


def test_events_pages_and_keeps(home):
    sent = []

    def post(url, params, body):
        sent.append((params, body))
        if params["offset"] == 0:
            return R({"entries": [dict(ENCOUNTER, id=f"e{i}") for i in range(gfwevents.PAGE)], "nextOffset": gfwevents.PAGE}, 201)
        return R({"entries": [ENCOUNTER], "nextOffset": None}, 201)  # the events call answers 201, not 200
    got = gfwevents.events_kept("encounter", days=14, box=[165, -48, 179.9, -33], post=post, today=date(2026, 12, 8))
    assert len(got["rows"]) == gfwevents.PAGE + 1 and len(sent) == 2
    assert sent[0][1]["datasets"] == ["public-global-encounters-events:latest"]
    assert sent[0][1]["geometry"]["type"] == "Polygon"
    again = gfwevents.events_kept("encounter", days=14, box=[165, -48, 179.9, -33], post=lambda *a: 1 / 0, today=date(2026, 12, 8))
    assert len(again["rows"]) == len(got["rows"])
    kept_only = gfwevents.events_kept("encounter", days=14, box=[0, 0, 1, 1], fetch=False)
    assert kept_only.get("missing") and kept_only["rows"] == []


def test_events_refused(home):
    got = gfwevents.events_kept("encounter", box=[0, 0, 1, 1], post=lambda *a: R({}, 401))
    assert "refused the token" in got["error"]
    said = R({"statusCode": 422, "messages": [{"title": "date-range", "detail": "The range is too long"}]}, 422)
    got = gfwevents.events_kept("encounter", box=[0, 0, 1, 1], post=lambda *a: said)
    assert got["error"] == "Global Fishing Watch answered 422: The range is too long"


def test_meeting_finds_from_kept_only(home):
    post = lambda url, params, body: R({"entries": [ENCOUNTER]})  # noqa: E731
    s = {"sat_places": {"Cook Strait": [174.0, -41.6, 175.0, -41.0]}}
    assert gfwevents.meeting_finds(gfwevents.meeting_boxes(s)) == []
    assert gfwevents.refresh(s, post=post) == len(gfwevents.meeting_boxes(s))
    fs = gfwevents.meeting_finds(gfwevents.meeting_boxes(s))
    assert [f["id"] for f in fs] == ["meet:e1"]


def test_no_key_says_so(home, monkeypatch):
    monkeypatch.delenv("GFW_API_TOKEN", raising=False)
    monkeypatch.setattr(gfwevents.darkships, "token", lambda: "")
    assert "GFW_API_TOKEN" in gfwevents.events_kept("encounter", box=[0, 0, 1, 1])["error"]
    assert "GFW_API_TOKEN" in gfwevents.fishing_in("NZL")["error"]


# ----------------------------------------------------------------------------- fishing by sea zone
def test_fishing_in_country(home):
    get = lambda url, params=None: R([{"id": 8492, "label": "New Zealand Exclusive Economic Zone", "iso3": "NZL"},  # noqa: E731
                                     {"id": 5690, "label": "Australian EEZ", "iso3": "AUS"}])
    sent = []

    def post(url, params, body):
        sent.append((params, body))
        return R({"entries": [{"public-global-fishing-effort:v3.0": [
            {"date": "2026-10", "flag": "NZL", "hours": 600.0}, {"date": "2026-10", "flag": "KOR", "hours": 200.0},
            {"date": "2026-11", "flag": "NZL", "hours": 150.0}, {"date": "2026-11", "flag": "CHN", "hours": 50.0}]}]})
    got = gfwevents.fishing_in("nzl", 3, get=get, post=post, today=date(2026, 12, 8))
    assert [z["id"] for z in got["zones"]] == ["8492"]
    assert got["total_hours"] == 1000 and got["own_share"] == 75.0
    assert got["flags"][0] == {"flag": "NZL", "hours": 750, "share": 75.0}
    assert [m["month"] for m in got["by_month"]] == ["2026-10", "2026-11"]
    assert sent[0][1] == {"region": {"dataset": "public-eez-areas", "id": "8492"}}
    assert sent[0][0]["group-by"] == "FLAG" and sent[0][0]["date-range"] == "2026-10-01,2026-12-08"


def test_fishing_is_asked_a_year_at_a_time():
    """A report over more than 366 days is refused (422), as 12 months counted back from today's month was."""
    assert gfwevents._spans(12, date(2026, 12, 23)) == [("2026-01-01", "2026-12-23")]
    assert gfwevents._spans(12, date(2028, 2, 29)) == [("2027-03-01", "2028-02-29")]
    assert gfwevents._spans(18, date(2026, 3, 10)) == [("2024-10-01", "2025-09-30"), ("2025-10-01", "2026-03-10")]
    for n in range(1, 37):
        for a, b in gfwevents._spans(n, date(2028, 12, 31)):
            assert (date.fromisoformat(b) - date.fromisoformat(a)).days < 366


# ----------------------------------------------------------------------------- on the Satellite page
def test_so_what_for_new_watches():
    meet = gfwevents.meeting_find(gfwevents.parse_events({"entries": [ENCOUNTER]})[0])
    sw = sathome.so_what(meet, [])
    assert "catch handed to a carrier" in sw["text"] and sw["sectors"] == ["fish"]
    heat = {"watch": "heat", "sector": "oil", "lon": 103.7, "lat": 1.25, "country": "SGP"}
    sw = sathome.so_what(heat, [])
    assert sw["sectors"] == ["oil"] and any(x["href"] == "/sectors/oil?country=SGP" for x in sw["links"])
    t = sathome.tags({**heat, "id": "h", "so_what": sw}, {})
    assert "news" in t["doors"] and "plants" in t["picks"] and "commodity:oil" in t["picks"]
    ev = {"watch": "event", "lon": 7.1, "lat": 4.6, "country": "NGA", "mark_id": "FL1",
          "inside": {"words": "Inside x: 1 port.", "sectors": [{"id": "oil"}, {"id": "ports"}],
                     "places": {"ports": {"items": [{"id": "p1", "name": "Bonny"}]}}}}
    sw = sathome.so_what(ev, [])
    assert sw["text"] == "Inside x: 1 port." and sw["sectors"] == ["oil"]
    assert sw["links"][0]["href"] == "/transport?tab=pressure&place=port:p1"


def test_new_watches_in_rules():
    labels = {r["watch"] for r in worthwatch.rules(rates=[], levels={})}
    assert {"meet", "heat"} <= labels
