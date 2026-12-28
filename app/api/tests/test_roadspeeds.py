"""NZTA's live road speeds: read, kept, set out by hour, and shown in the city view (answers shaped like the live
file's; no network)."""

import json
import time
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from worldmodel_api import cityactivity, main, roadspeeds
from worldmodel_api.routes import cityinside

CITY = {"city_id": "2193733", "name": "Auckland", "country_id": "NZL", "lat": -36.85, "lon": 174.76,
        "population": 1_000_000, "timezone": "Pacific/Auckland"}


@pytest.fixture()
def speeds(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    got = roadspeeds.Speeds()
    monkeypatch.setattr(roadspeeds, "SPEEDS", got)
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
    roadspeeds._write("status.json", dict(st, at=time.time() - 3600))
    assert not speeds.due(60)
    roadspeeds._write("status.json", dict(st, at=0, wait_until=time.time() - 1))
    speeds.fresh(client=_client({"features": []}))
    assert "layout" in speeds.status()["error"]


def _fill(speeds, days=9):
    """Two stretches read every half hour: the first slow at 8 on weekdays, the second always at full speed."""
    now = datetime.now(roadspeeds.TZ).replace(minute=5, second=0, microsecond=0)
    links = lambda t: (_link(1, 50 if t.hour == 8 and t.weekday() < 5 else 100, at=_at(t)),
                       _link(2, 100, line=[[[174.80, -36.85], [174.81, -36.85]]], at=_at(t)))
    speeds.read(_client(_doc(*links(now - timedelta(days=days)))))
    ids = roadspeeds._read("roads.json", {})["ids"]
    t = now - timedelta(days=days) + timedelta(minutes=30)
    while t <= now:
        got = {str(x["properties"]["LinkId"]): x["properties"]["CurrentSpeed"] for x in links(t)}
        with open(roadspeeds.folder() / f"speeds-{t:%Y-%m}.jsonl", "a") as f:
            f.write(json.dumps({"t": round(t.timestamp()), "s": [got[i] for i in ids]}) + "\n")
        t += timedelta(minutes=30)


def test_usual_speeds_by_hour(speeds):
    _fill(speeds)
    act = cityactivity.city(-36.85, 174.76, 20, [
        {"properties": {"id": "near", "lat": -36.86, "lon": 174.765}}, {"properties": {"id": "far", "lat": -36.95, "lon": 174.6}}])
    by = {p["id"]: p for p in act["places"]}
    i8 = cityactivity.HOURS.index(8)
    one = by["spd:1"]
    assert one["weekday_speed"][i8] == 50 and one["weekday_speed"][i8 + 2] == 100 and one["weekend_speed"][i8] == 100
    assert one["peak_hour"] == 8 and one["am_pm"] == "am" and one["weekday"][i8] > 60  # a longer trip than usual
    assert act["curve_of"] == "speed" and act["curve"]["weekday"][i8] == 50.0 and act["curve"]["weekday"][i8 + 2] == 0
    assert act["suburb_place"] == {"near": "spd:1"}
    card = cityactivity.squares(cityactivity.site("spd:1"))
    assert {c["v"] for r in card["rows"] for c in r["cells"]} <= {50, 100, None}
    assert cityactivity.quiet(cityactivity.site("spd:1"), 2, 7, 12)[0]["from"] >= 9  # the trip is quickest after the peak


def test_only_new_lines_are_added_up(speeds):
    _fill(speeds, days=2)
    before = speeds.sites()[0]["days"]
    path = sorted(roadspeeds.folder().glob("speeds-*.jsonl"))[-1]
    with open(path, "a") as f:
        f.write('{"t": 17')  # a line still being written
    assert speeds.sites()[0]["days"] == before


def test_city_roads_route(speeds, monkeypatch):
    monkeypatch.setattr(cityinside, "_city", lambda cid: dict(CITY, country_id="NZL" if cid == "2193733" else "FRA"))
    now = datetime.now(roadspeeds.TZ)
    real = roadspeeds.Speeds.fresh
    monkeypatch.setattr(roadspeeds.Speeds, "fresh", lambda self, older=0, client=None: real(self, older, _client(_doc(_link(1, 62, at=_at(now))))))
    c = TestClient(main.app)
    got = c.get("/api/v1/cities/2193733/roads").json()  # the first time, it waits for the read
    assert got["state"] == "on" and [f["properties"]["now"] for f in got["features"]] == [62] and got["used"]["readings"] == 1
    assert c.get("/api/v1/cities/1/roads").json() == {"state": "none", "features": []}
    assert c.get("/api/v1/cities/inside/place/spd:1").json()["full"] == 100
    monkeypatch.setattr(roadspeeds, "NOW_FOR", -1)  # an old reading is not "now"
    assert c.get("/api/v1/cities/2193733/roads").json()["features"][0]["properties"]["now"] is None
