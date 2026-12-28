"""NZTA's live road speeds: read, kept, set out by hour, and shown in the city view (answers shaped like the live
file's; no network)."""

import json
from datetime import date, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from worldmodel_api import cityactivity, main, roadspeeds
from worldmodel_api.routes import cityinside
from worldmodel_contract import nzdays

CITY = {"city_id": "2193733", "name": "Auckland", "country_id": "NZL", "lat": -36.85, "lon": 174.76,
        "population": 1_000_000, "timezone": "Pacific/Auckland"}
MONDAY = datetime(2026, 11, 2, tzinfo=roadspeeds.TZ)  # term time, with no public holiday for weeks
S = {"road_speeds_every_min": 15, "road_speeds_checks": 4}


@pytest.fixture()
def speeds(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    got = roadspeeds.Speeds()
    monkeypatch.setattr(roadspeeds, "SPEEDS", got)
    at = {"t": MONDAY}
    monkeypatch.setattr(roadspeeds, "clock", lambda: at["t"].timestamp())
    got.set_clock = lambda t: at.update(t=t)
    return got


def _link(lid, now, full=100, km=2.0, line=None, at="2026-12-28 21:01:12", name=None):
    return {"type": "Feature", "properties": {"LinkId": lid, "Title": name or f"Road {lid}", "CurrentSpeed": now, "SpeedLimit": full,
                                              "TotalLength": str(km), "LastEstimateAt": at},
            "geometry": {"type": "MultiLineString", "coordinates": line or [[[174.76, -36.85], [174.76, -36.868]]]}}


def _doc(*links):
    """The same stretches under two journeys: one lists them, the other numbers them."""
    return {"type": "FeatureCollection", "features": [
        {"properties": {"Title": "North", "JourneyLinks": list(links)}},
        {"properties": {"Title": "South", "JourneyLinks": {str(i): x for i, x in enumerate(links)}}},
        {"properties": {"Title": "No links", "JourneyLinks": []}}]}


def _at(when: datetime) -> str:
    return when.strftime("%Y-%m-%d %H:%M:%S")


def _client(doc, status=200, seen=None):
    def answer(r: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(dict(r.headers))
        return httpx.Response(status, json=doc, headers={"last-modified": "Mon, 28 Dec 2026 08:02:19 GMT"}) if status == 200 else httpx.Response(status)
    return httpx.Client(transport=httpx.MockTransport(answer))


def test_each_stretch_is_taken_once():
    at, got = roadspeeds.parse(_doc(_link(7209, 38, 80, name="20A Landing Drive\n to Tom Pearce Drive"), _link(7210, 0), _link(7211, 50, 0)))
    assert set(got) == {"7209", "7210"}  # 7211 has no full speed to compare with
    assert got["7209"]["now"] == 38 and got["7209"]["name"] == "20A Landing Drive to Tom Pearce Drive"
    assert got["7210"]["now"] is None  # no speed is not a standstill
    assert datetime.fromtimestamp(at, roadspeeds.TZ).hour == 21


def test_long_stretches_made_of_shorter_ones_are_left_out():
    north = [[174.76, -36.80 - i * 0.01] for i in range(11)]
    roads = {"long": {"km": 11, "line": [north]}, "a": {"km": 6, "line": [north[:6]]}, "b": {"km": 5, "line": [north[5:]]},
             "back": {"km": 11, "line": [north[::-1]]}}
    assert roadspeeds.covered(roads) == {"long"}  # the way back has no shorter pieces


def test_a_reading_is_kept_once_and_new_stretches_go_last(speeds):
    seen: list[dict] = []
    assert speeds.read(_client(_doc(_link(1, 90), _link(2, 50)), seen=seen))
    assert not speeds.read(_client(_doc(_link(1, 90), _link(2, 50)), seen=seen))  # NZTA has nothing newer
    assert "if-modified-since" not in seen[0] and seen[1]["if-modified-since"]
    assert speeds.read(_client(_doc(_link(3, 70, at="2026-12-28 21:16:12"), _link(1, 80, at="2026-12-28 21:16:12"))))
    lines = [json.loads(x) for x in (roadspeeds.folder() / "speeds-2026-12.jsonl").read_text().splitlines()]
    assert [x["s"] for x in lines] == [[90, 50], [80, None, 70]]
    assert speeds.status()["readings"] == 2 and speeds.status()["disk_bytes"] > 0


def test_a_refusal_is_left_alone_for_hours(speeds):
    speeds.fresh(client=_client({}, 403))
    assert "403" in speeds.status()["error"]
    st = roadspeeds._read("status.json", {})
    roadspeeds._write("status.json", dict(st, at=roadspeeds.clock() - 3600))
    assert not speeds.due(60)
    roadspeeds._write("status.json", dict(st, at=0, wait_until=roadspeeds.clock() - 1))
    speeds.fresh(client=_client({"features": []}))
    assert "layout" in speeds.status()["error"]


def _fill(speeds, days=7, every=15, start=MONDAY, n=2, full=100, slow=50, of=1.0):
    """n stretches read every few minutes, 06:00 to 21:59: the first is slow at 8 on weekdays, the rest always at full
    speed (times of). The clock stops at the end of the last day."""
    lines = [[[174.76, -36.85], [174.76, -36.868]]] + [[[174.80 + i / 1000, -36.85], [174.81 + i / 1000, -36.85]] for i in range(n - 1)]
    kept = roadspeeds._read("roads.json", {})
    if not kept:
        roadspeeds._write("roads.json", {"ids": [str(i + 1) for i in range(n)], "covered": [], "roads": {
            str(i + 1): {"name": f"Road {i + 1}", "full": full, "km": 2.0, "line": [line]} for i, line in enumerate(lines)}})
    for d in range(days):
        t = start + timedelta(days=d, hours=6)
        with open(roadspeeds.folder() / f"speeds-{t:%Y-%m}.jsonl", "a") as f:
            while t < start + timedelta(days=d, hours=22):
                v = [slow if t.hour == 8 and t.weekday() < 5 else full] + [full] * (n - 1)
                f.write(json.dumps({"t": round(t.timestamp()), "s": [round(x * of) for x in v]}) + "\n")
                t += timedelta(minutes=every)
    speeds.set_clock(start + timedelta(days=days - 1, hours=22))


def _live(speeds, t, factor=1.0, n=30, full=100):
    """What the app does at this moment, NZTA's file then showing every road at this share of its full speed."""
    speeds.set_clock(t)
    line = lambda i: [[[174.76, -36.85], [174.76, -36.868]]] if i == 0 else [[[174.80 + i / 1000, -36.85], [174.81 + i / 1000, -36.85]]]
    return speeds.step(S, t.timestamp(), _client(_doc(*(_link(i + 1, round(full * factor), full, line=line(i), at=_at(t)) for i in range(n)))))


def test_usual_speeds_by_hour(speeds):
    _fill(speeds)
    act = cityactivity.city(-36.85, 174.76, 20, [
        {"properties": {"id": "near", "lat": -36.86, "lon": 174.765}}, {"properties": {"id": "far", "lat": -36.95, "lon": 174.6}}])
    by = {p["id"]: p for p in act["places"]}
    i8 = cityactivity.HOURS.index(8)
    one = by["spd:1"]
    assert one["weekday_speed"][i8] == 50 and one["weekday_speed"][i8 + 2] == 100 and one["weekend_speed"][i8] == 100
    assert one["peak_hour"] == 8 and one["am_pm"] == "am" and one["weekday"][i8] > 60  # a longer trip than usual
    assert one["days"] == 7 and one["week"] == act["week"] == "term"
    assert act["curve_of"] == "speed" and act["curve"]["weekday"][i8] == 50.0 and act["curve"]["weekday"][i8 + 2] == 0
    assert act["week_curves"]["term"] == act["curve"] and set(act["week_curves"]["holidays"]["weekday"]) == {None}
    assert act["suburb_place"] == {"near": "spd:1"}
    card = cityactivity.squares(cityactivity.site("spd:1"))
    assert [r["label"] for r in card["rows"]] == cityactivity.WD and {c["v"] for r in card["rows"] for c in r["cells"]} == {50, 100}
    assert cityactivity.quiet(cityactivity.site("spd:1"), 2, 7, 12)[0]["from"] >= 9  # the trip is quickest after the peak


def test_only_new_lines_are_added_up(speeds):
    _fill(speeds, days=2)
    before = speeds.sites()[0]["days"]
    path = sorted(roadspeeds.folder().glob("speeds-*.jsonl"))[-1]
    with open(path, "a") as f:
        f.write('{"t": 17')  # a line still being written
    assert speeds.sites()[0]["days"] == before


def test_kinds_of_day():
    assert [nzdays.week(date(*d)) for d in ((2026, 11, 2), (2026, 12, 21), (2026, 12, 29), (2027, 1, 11), (2027, 2, 3), (2027, 4, 12))] == [
        "term", "holidays", "christmas", "holidays", "term", "holidays"]
    assert nzdays.odd(date(2026, 12, 28)) == "Boxing Day (observed)" and nzdays.odd(date(2027, 1, 4)) and nzdays.odd(date(2027, 3, 29)) == "Easter Monday"
    assert nzdays.odd(date(2027, 6, 25)) == "Matariki" and nzdays.odd(date(2027, 2, 1)) and nzdays.odd(date(2026, 12, 29)) is None
    assert nzdays.odd(date(2027, 1, 29)) == "schools are going back" and nzdays.odd(date(2027, 2, 3)) is None
    assert nzdays.weekdays("christmas", date(2026, 12, 29)) == nzdays.weekdays("christmas", date(2027, 1, 8)) == {1, 2, 3, 4, 5, 6}
    assert nzdays.week(date(2031, 7, 1)) == "term"  # later years borrow the last known dates


def test_an_hour_is_learned_once(speeds):
    at = MONDAY + timedelta(hours=8)
    why = [_live(speeds, at + timedelta(minutes=m), n=2) for m in range(0, 60)]
    assert why[0] == "learn" and why[-1] is None and speeds.status()["readings"] == 3  # three of the hour's four are enough
    assert speeds.why(S, (at + timedelta(days=1)).timestamp()) == "learn"  # Tuesday's is not known yet
    assert speeds.why(S, (at + timedelta(hours=14, minutes=30)).timestamp()) is None  # nor is the night's, but it isn't shown
    assert speeds.why(S, datetime(2026, 12, 28, 9, tzinfo=roadspeeds.TZ).timestamp()) is None  # a public holiday
    got = {p["id"]: p for p in speeds.progress(S)}
    assert got["term"]["done"] == 1 and got["term"]["of"] == 112 and got["term"]["now"] and got["christmas"]["next"] == "2026-12-24"


def test_after_that_only_random_checks(speeds):
    _fill(speeds, n=30)
    day = MONDAY + timedelta(days=7)
    why = [_live(speeds, day + timedelta(minutes=m)) for m in range(6 * 60, 22 * 60, 2)]
    assert why.count("check") >= 4 and "learn" not in why
    today = speeds.today(S)
    assert len(today["checks"]) == 4 and today["state"] == "checking"
    assert speeds.sites()[0]["days_kept"] == 8  # an ordinary day's checks count towards the usual week
    assert roadspeeds.check_times(S, day.date()) == roadspeeds.check_times(S, day.date()) != roadspeeds.check_times(S, (day + timedelta(days=1)).date())
    assert roadspeeds.check_times({"road_speeds_checks": 0}, day.date()) == []


def test_an_odd_day_is_left_alone_and_left_out(speeds):
    _fill(speeds, n=30)
    before = speeds.sites()[5]["days"]
    day = MONDAY + timedelta(days=8)
    for m in range(6 * 60, 22 * 60, 2):
        _live(speeds, day + timedelta(minutes=m), 0.5)
    today = speeds.today(S)
    assert today["state"] == "odd" and len(today["checks"]) == 2 and all(c["odd"] for c in today["checks"])
    assert today["checks"][0]["area"] == "Auckland" and today["checks"][0]["share"] >= 95 and today["checks"][0]["pct"] >= 95
    assert today["checks"][1]["at"] - today["checks"][0]["at"] >= roadspeeds.AGAIN
    assert speeds.sites()[5]["days"] == before


def test_a_changed_week_is_learned_again(speeds):
    _fill(speeds, n=30)
    for d in (7, 8, 9, 10, 11):
        for m in range(6 * 60, 22 * 60, 5):
            _live(speeds, MONDAY + timedelta(days=d, minutes=m), 0.5)
    term = speeds.progress(S)[0]
    assert term["again"] == "2026-11-14" and term["done"] == 0
    assert speeds.sites()[5]["days_kept"] == 7  # the old week shows until there is a newer one
    saturday = MONDAY + timedelta(days=12, hours=9)
    assert [_live(speeds, saturday + timedelta(minutes=m), 0.5) for m in (0, 15, 30, 45)] == ["learn", "learn", "learn", None]
    week = speeds.sites()[5]["days"]
    assert week[roadspeeds.WEEK_DAYS[5]][9] == 12 and week[roadspeeds.WEEK_DAYS[0]][9] == 6  # Saturday at 9 is new, Monday is not


def test_city_roads_route(speeds, monkeypatch):
    monkeypatch.setattr(cityinside, "_city", lambda cid: dict(CITY, country_id="NZL" if cid == "2193733" else "FRA"))
    now = MONDAY + timedelta(hours=9)
    speeds.set_clock(now + timedelta(minutes=1))
    real = roadspeeds.Speeds.fresh
    monkeypatch.setattr(roadspeeds.Speeds, "fresh", lambda self, older=0, client=None: real(self, older, _client(_doc(_link(1, 62, at=_at(now))))))
    c = TestClient(main.app)
    got = c.get("/api/v1/cities/2193733/roads").json()  # the first time, it waits for the read
    assert got["state"] == "on" and [f["properties"]["now"] for f in got["features"]] == [62] and got["used"]["readings"] == 1
    assert got["today"]["state"] == "learning" and [w["id"] for w in got["weeks"]] == ["term", "holidays", "christmas"]
    assert c.get("/api/v1/cities/1/roads").json() == {"state": "none", "features": []}
    assert c.get("/api/v1/cities/inside/place/spd:1").json()["full"] == 100
    assert c.get("/api/v1/cities/inside/place/spd:1?week=holidays").json()["days"] == 0
    assert c.get("/api/v1/cities/inside/place/spd:1?week=easter").status_code == 422
    monkeypatch.setattr(roadspeeds, "NOW_FOR", -1)  # an old reading is not "now"
    assert c.get("/api/v1/cities/2193733/roads").json()["features"][0]["properties"]["now"] is None
