"""Counting in all of a city's cameras: when it reads them, what it keeps, how a day is judged, and its calls (made-up
pictures and a made-up model; no network)."""

import io
import json
from datetime import date, datetime, timedelta

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from worldmodel_api import camcounts, camtrial, cityactivity, main
from worldmodel_api.routes import cityinside
from worldmodel_api.usualweeks import TZ, WEEK_DAYS

CITY = {"city_id": "2193733", "name": "Auckland", "country_id": "NZL", "country": "New Zealand", "lat": -36.85, "lon": 174.76,
        "population": 1_000_000, "timezone": "Pacific/Auckland"}
MONDAY = datetime(2026, 11, 2, tzinfo=TZ)  # term time, with no public holiday for weeks; the sun is up from 6:10 to 19:50
S = {"cam_counts_every_min": 30, "cam_counts_checks": 4}
N = 12


def _cam(i, lat=None, offline=False):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [174.76, lat or -36.85 - i / 1000]},
            "properties": {"id": f"nzta:{i}", "name": f"Cam {i}", "image": f"https://cams.test/{i}.jpg", "offline": offline}}


class _Model:
    cars = 10  # in every picture


@pytest.fixture()
def counts(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    at = {"t": MONDAY}
    monkeypatch.setattr(camcounts, "clock", lambda: at["t"].timestamp())
    model = _Model()
    monkeypatch.setattr(camtrial.Counter, "load", lambda self, client, used, way: self.sessions.update(yolov10m=model))
    monkeypatch.setattr(camtrial.Counter, "count", lambda self, img, way: ({"car": model.cars, "motorbike": 0, "bus": 0, "truck": 0}, 1.5))
    monkeypatch.setattr(camcounts.Counts, "_list_again", lambda self, client: None)
    c = camcounts.of("2193733")
    c.set_clock = lambda t: at.update(t=t)
    c.model = model
    c.start(CITY, [_cam(i) for i in range(1, N + 1)] + [_cam(98, -38.5), _cam(99, offline=True)])
    return c


def _jpeg() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (640, 360), (90, 90, 90)).save(b, "JPEG")
    return b.getvalue()


PIC = _jpeg()


def _client(bad=(), status=404, seen=None):
    def answer(r: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(r.url))
        return httpx.Response(status) if any(f"/{i}.jpg" in str(r.url) for i in bad) else httpx.Response(200, content=PIC)
    return httpx.Client(transport=httpx.MockTransport(answer))


def _step(c, t, cars=10, client=None):
    c.set_clock(t)
    c.model.cars = cars
    return c.step(S, t.timestamp(), client or _client())


def _fill(c, days=7, cars=10):
    """A week of rounds every half hour, straight into the file, with cars in every camera (twice as many at 8)."""
    with open(c.folder() / "counts-2026-11.jsonl", "a") as f:
        for d in range(days):
            for m in range(6 * 60, 20 * 60, 30):
                t = MONDAY + timedelta(days=d, minutes=m + 12)
                f.write(json.dumps({"t": round(t.timestamp()), "s": [cars * (2 if t.hour == 8 else 1)] * N}) + "\n")
    c.set_clock(MONDAY + timedelta(days=days))


def test_a_round_reads_every_working_camera_in_reach(counts):
    seen = []
    assert _step(counts, MONDAY + timedelta(hours=9), client=_client(bad=(3,), seen=seen)) == "learn"
    assert len(seen) == N  # not the one 180 km away, nor the one that is off
    row = json.loads((counts.folder() / "counts-2026-11.jsonl").read_text())
    assert len(row["s"]) == N and row["s"].count(None) == 1 and row["s"].count(10) == N - 1
    st = counts.state(S)
    assert st["used"]["pictures"] == N - 1 and st["used"]["failed"] == 1 and st["used"]["readings"] == 1 and st["used"]["disk_bytes"] > 0
    assert st["state"] == "on" and st["cameras"] == N and st["round"] is None and st["today"]["state"] == "learning"
    assert camcounts.picture("nzta:1", "2026-11-02-09") and not camcounts.picture("nzta:3", "")
    assert not camtrial.COUNTER.sessions  # the model does not stay in memory


def test_a_camera_that_is_down_is_said_to_be_and_never_counts_as_empty(counts):
    card = io.BytesIO()
    Image.new("RGB", (640, 360), (0, 0, 0)).save(card, "JPEG")

    def answer(r):
        return httpx.Response(200, content=card.getvalue()) if "/3.jpg" in str(r.url) else httpx.Response(404) if "/4.jpg" in str(r.url) else httpx.Response(200, content=PIC)

    _step(counts, MONDAY + timedelta(hours=9), client=httpx.Client(transport=httpx.MockTransport(answer)))
    got = {c["id"]: cityactivity.summary(c) for c in camcounts.sites("term")}
    assert (got["cam:nzta:3"]["missed"], got["cam:nzta:4"]["missed"], got["cam:nzta:5"]["missed"]) == ("down", "failed", None)
    assert got["cam:nzta:3"]["average"] is None and got["cam:nzta:5"]["average"] == 10
    _step(counts, MONDAY + timedelta(hours=10))
    assert not any(c["missed"] for c in camcounts.sites("term"))


def test_learns_two_rounds_an_hour_in_daylight_only(counts):
    why = [_step(counts, MONDAY + timedelta(minutes=m)) for m in range(0, 24 * 60, 5)]
    assert "check" not in why
    rows = [json.loads(x) for x in (counts.folder() / "counts-2026-11.jsonl").read_text().splitlines()]
    hours = [datetime.fromtimestamp(r["t"], TZ).hour for r in rows]
    assert min(hours) == 6 and max(hours) == 19 and all(hours.count(h) == 2 for h in range(7, 19)) and hours.count(6) == 1
    term = counts.progress(S)[0]
    assert term["done"] == 14 and term["of"] == 14 * 7


def test_then_checks_and_an_odd_day_is_left_out(counts):
    _fill(counts)
    before = counts.sites()[0]["days"]
    assert before[WEEK_DAYS[0]][8] == 20 and before[WEEK_DAYS[0]][10] == 10 and before[WEEK_DAYS[0]][3] is None
    usual = MONDAY + timedelta(days=7)
    why = [_step(counts, usual + timedelta(minutes=m), cars=22 if m // 60 == 8 else 11) for m in range(5 * 60, 21 * 60, 5)]
    today = counts.today(S)
    assert "learn" not in why and today["state"] == "checking" and [(c["pct"], c["odd"]) for c in today["checks"]] == [(10, False)] * 4
    odd = MONDAY + timedelta(days=9)
    for m in range(5 * 60, 21 * 60, 5):
        _step(counts, odd + timedelta(minutes=m), cars=40)
    today = counts.today(S)
    assert today["state"] == "odd" and len(today["checks"]) == 2 and today["checks"][0]["pct"] >= 100 and today["checks"][0]["cameras"] == N
    wednesday = counts.sites()[0]["days"][WEEK_DAYS[2]]
    assert wednesday == before[WEEK_DAYS[2]]


def test_few_vehicles_need_a_larger_difference(counts):
    week = np.full((7, 24, 4), 5.0)
    assert not counts.judge([3, 3, 3, 4], week, 0, 9)["odd"]  # 13 instead of 20 can be chance
    assert counts.judge([0, 1, 1, 1], week, 0, 9)["odd"]
    assert counts.judge([65, 65, 65, 65], np.full((7, 24, 4), 100.0), 0, 9)["odd"]
    assert counts.judge([None] * 4, week, 0, 9) is None


def test_a_refusal_stops_the_round_and_waits(counts):
    seen = []
    t = MONDAY + timedelta(hours=9)
    _step(counts, t, client=_client(bad=(1,), status=403, seen=seen))
    assert len(seen) == 1 and "refused" in counts.state(S)["used"]["error"]
    _step(counts, t + timedelta(hours=1), client=_client(seen=seen))
    assert len(seen) == 1
    _step(counts, t + timedelta(hours=7), client=_client(seen=seen))
    assert len(seen) == 1 + N and not counts.state(S)["used"]["error"]


def test_a_round_that_mostly_failed_is_not_kept(counts):
    _step(counts, MONDAY + timedelta(hours=9), client=_client(bad=range(1, 9)))
    assert not list(counts.folder().glob("counts-*")) and "4 of 12" in counts.state(S)["used"]["error"]


def test_a_new_camera_goes_last_and_a_gone_one_keeps_its_place(counts):
    _step(counts, MONDAY + timedelta(hours=9))
    counts.take_list([_cam(i) for i in range(2, N + 1)] + [_cam(0)])
    kept = json.loads((counts.folder() / "cameras.json").read_text())
    assert kept["ids"][-1] == "nzta:0" and "nzta:1" in kept["ids"] and "nzta:1" not in kept["working"]
    _step(counts, MONDAY + timedelta(hours=10), cars=7)
    by = {x["id"]: x["days"][WEEK_DAYS[0]] for x in counts.sites()}
    assert by["cam:nzta:0"][9] is None and by["cam:nzta:0"][10] == 7 and by["cam:nzta:1"][9] == 10 and by["cam:nzta:1"][10] is None


def test_the_city_view_shows_the_counted_cameras_once(counts, monkeypatch):
    _fill(counts)
    monkeypatch.setattr(camtrial, "hourly_sites", lambda: [{"id": "cam:nzta:1", "lat": -36.85, "lon": 174.76}, {"id": "cam:nzta:77", "lat": -36.85, "lon": 174.76, "days": {}}])
    ids = [x["id"] for x in cityactivity.camera_sites()]
    assert len(ids) == len(set(ids)) == N + 1
    act = cityactivity.city(-36.85, 174.76, 20)
    one = next(p for p in act["places"] if p["id"] == "cam:nzta:2")
    assert one["week"] == "term" and one["days"] == 7 and one["peak_hour"] == 8 and one["average"] > 10
    card = cityactivity.squares(cityactivity.site("cam:nzta:2"))
    assert [r["label"] for r in card["rows"]] == cityactivity.WD
    assert counts.state(S)["curves"]["term"]["weekday"][2] == 20 and counts.state(S)["curves"]["term"]["weekend"][15] is None


def test_calls(counts, monkeypatch):
    counts.stop()
    monkeypatch.setattr(cityinside, "_city", lambda cid: dict(CITY, city_id=cid, country_id="FRA" if cid == "9" else "NZL"))
    monkeypatch.setattr(cityinside, "_nzta_cameras", lambda: [_cam(i) for i in range(1, N + 1)])
    c = TestClient(main.app)
    new = c.get("/api/v1/cities/5/camcounts").json()
    assert new["state"] == "none" and new["cameras"] == N and new["allowed"] and new["cost"]["learn"]["pictures"] == 28 * N
    assert c.get("/api/v1/cities/9/camcounts").json()["cameras"] == 0 and c.post("/api/v1/cities/9/camcounts").status_code == 422
    assert c.get("/api/v1/cities/2193733/camcounts").json()["state"] == "off"
    on = c.post("/api/v1/cities/2193733/camcounts").json()
    assert on["state"] == "on" and camcounts.any_on() and [w["id"] for w in on["weeks"]] == ["term", "holidays", "christmas"]
    assert c.post("/api/v1/cities/2193733/camtrial").status_code == 409  # not both at once
    assert c.post("/api/v1/cities/2193733/camcounts/stop").json()["state"] == "off" and not camcounts.any_on()
    monkeypatch.setattr(camtrial.TRIAL, "state", lambda: {"state": "running"})
    assert c.post("/api/v1/cities/2193733/camcounts").status_code == 409


def test_the_christmas_break_from_now(counts):
    """What the first days look like: 30 December to 10 January, with New Year's holidays left out."""
    wanted = counts.wanted(S, date(2026, 12, 30))
    assert wanted[6] == 1 and wanted[7] == 2 and wanted[19] == 2 and wanted[20] == 1 and wanted[21] == 0 and wanted[5] == 0
    assert counts.why(S, datetime(2027, 1, 1, 12, tzinfo=TZ).timestamp()) is None
    assert counts.why(S, datetime(2027, 1, 3, 12, tzinfo=TZ).timestamp()) == "learn"


def test_kinds_of_week_are_set_against_one_average(counts):
    """So a quiet holiday looks quiet beside term time, and the view knows which hours it can offer."""
    _fill(counts, days=5, cars=20)
    with open(counts.folder() / "counts-2026-12.jsonl", "a") as f:
        t = datetime(2026, 12, 30, 12, 12, tzinfo=TZ)
        f.write(json.dumps({"t": round(t.timestamp()), "s": [10] * N}) + "\n")
    counts.set_clock(t + timedelta(hours=1))
    of = {k: cityactivity.summary(camcounts.sites(k)[0]) for k in ("term", "christmas")}
    assert of["term"]["average"] == of["christmas"]["average"]
    noon = 12 - camcounts.FIRST
    assert of["christmas"]["weekday"][noon] < -40 < of["term"]["weekday"][noon] and of["christmas"]["weekday"][noon + 1] is None
    has = camcounts.counted({camcounts.sites("term")[0]["id"]})
    assert has["term"]["weekday"][noon] and not any(has["term"]["weekend"]) and has["christmas"]["weekday"].count(True) == 1 and not any(has["holidays"]["weekday"])
    assert camcounts.counted({"cam:elsewhere"}) == {}
