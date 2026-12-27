"""Projects being built: picking under the slow start, watched shapes, checks with fake picture
services, stages, life (building, review, history), answers and the collection log."""

from __future__ import annotations

import io
import json
import re
import time
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from worldmodel_api import projectwatch as pw
from worldmodel_api import zonewatch
from worldmodel_contract import projects as spec


class R:
    def __init__(self, status: int, body=None, content: bytes = b"") -> None:
        self.status_code, self._body, self.content, self.headers = status, body, content, {}

    def json(self):
        return self._body


def _npy(a) -> bytes:
    buf = io.BytesIO()
    np.save(buf, a)
    return buf.getvalue()


def _jpg(w: int, h: int) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (90, 120, 60)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    monkeypatch.setattr(pw, "_country", lambda lon, lat: "NZL" if lon > 160 else None)
    for f in ("_linz_new", "_aerials_new", "_maxar_new"):
        monkeypatch.setattr(zonewatch, f, lambda z, st: [])
    monkeypatch.setattr(pw, "esri_years", lambda box, fetch=None: {"years": {}})
    monkeypatch.setattr(pw, "_sharp_before", lambda p, before: {"src": "wayback:2019-01-01", "release": 1, "date": "2019-01-01", "label": "Esri", "rank": 2})
    monkeypatch.setattr(pw, "_sharp_after", lambda p, after: {"src": "linz:x", "date": "2027", "label": "LINZ aerial 2027", "rank": 0})
    return tmp_path


def _feat(pid, name, kind, lon, lat, size=None, country=None, status="building", shape=None):
    p = {"id": pid, "name": name, "kind": kind, "size": size, "country": country, "status": status, "sources": ["Test"]}
    if shape:
        p["shape"] = json.dumps(shape)
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": {k: v for k, v in p.items() if v is not None}}


def _rows(feats):
    def q(sql, params):
        if "FROM layers" in sql:
            return [{"geojson": json.dumps({"type": "FeatureCollection", "features": feats})}]
        return []
    return q


SETTINGS = {**spec.DEFAULTS}


def test_allowed_follows_the_slow_start():
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    s = dict(SETTINGS)
    assert pw.allowed(s, t0.isoformat(), 0, t0) == 10
    assert pw.allowed(s, t0.isoformat(), 10, t0 + timedelta(hours=20)) == 0
    assert pw.next_add(s, t0.isoformat(), 10, t0 + timedelta(hours=20)) == (t0 + timedelta(days=1)).isoformat(timespec="minutes")
    assert pw.allowed(s, t0.isoformat(), 10, t0 + timedelta(days=1)) == 2  # then a few a day, from the second day
    assert pw.allowed(s, t0.isoformat(), 12, t0 + timedelta(days=5)) == 9
    assert pw.allowed(s, t0.isoformat(), 10, t0 + timedelta(days=14)) == 32
    assert pw.allowed(s, t0.isoformat(), 90, t0 + timedelta(days=34)) == 0  # 10 + 4 x 20 by the end of the slow start
    assert pw.allowed(s, t0.isoformat(), 90, t0 + timedelta(days=35)) == 1  # then the monthly rate, a little a day
    assert pw.allowed(s, t0.isoformat(), 90, t0 + timedelta(days=64)) == 40
    assert pw.allowed({**s, "projects_paused": True}, t0.isoformat(), 0, t0) == 0
    assert pw.allowed({**s, "projects_per_month": 0}, t0.isoformat(), 0, t0) == 0
    assert pw.next_add({**s, "projects_paused": True}, t0.isoformat(), 10, t0) is None


def test_pick_order_nz_first_then_biggest():
    feats = [_feat("a", "Big Indian Solar", "power", 71, 24, 3000, "IND"), _feat("b", "Kiwi Wind", "power", 175, -41, 30, "NZL"),
             _feat("c", "Small Indian Gas", "power", 72, 24, 100, "IND"), _feat("d", "Texas Solar", "power", -100, 31, 400, "USA"),
             _feat("e", "Old Plant", "power", 73, 24, 900, "IND", status="finished"), _feat("f", "No Height Tower", "tower", 55, 25, None, "ARE")]
    cands = pw.candidates(_rows(feats))
    got = pw.pick_order(cands, dict(SETTINGS), set(), set(), [])
    assert [p["name"] for p in got] == ["Kiwi Wind", "Texas Solar", "Big Indian Solar"]
    got = pw.pick_order(cands, {**SETTINGS, "projects_kinds": {"power": False}}, set(), set(), [])
    assert got == []


def test_typed_plants_come_in_outside_the_slow_start(home):
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    fabs = []
    for i in range(6):
        f = _feat(f"typed:f{i}", f"Fab {i}", "factory", -76 + i, 43, None, "USA")
        f["properties"].update(first=True, box_km=5)
        fabs.append(f)
    feats = [_feat("b", "Kiwi Wind", "power", 175, -41, 30, "NZL"), *fabs]
    q = _rows(feats)
    s = dict(SETTINGS)
    got = pw.add_some(q, s, t0 + timedelta(hours=1), most=0)  # no room in the slow start: the typed ones still come
    assert [p["name"] for p in got] == ["Fab 0", "Fab 1", "Fab 2", "Fab 3"] and all(p["by"] == "you" for p in got)
    got = pw.add_some(q, s, t0 + timedelta(hours=2), most=0)
    assert [p["name"] for p in got] == ["Fab 4", "Fab 5"]
    assert pw.add_some(q, {**s, "projects_paused": True}, t0 + timedelta(hours=3)) == []
    got = pw.add_some(q, s, t0 + timedelta(hours=3))
    assert [p["name"] for p in got] == ["Kiwi Wind"]  # the slow start's own, which typed ones did not use up


def test_typed_plants_jump_the_queue():
    fab = _feat("t", "Micron New York megafab", "factory", -76.157, 43.197, None, "USA")
    fab["properties"].update(first=True, box_km=5, approx=True)
    feats = [_feat("b", "Kiwi Wind", "power", 175, -41, 30, "NZL"), _feat("d", "Texas Solar", "power", -100, 31, 400, "USA"), fab]
    got = pw.pick_order(pw.candidates(_rows(feats)), dict(SETTINGS), set(), set(), [])
    assert [p["name"] for p in got] == ["Micron New York megafab", "Kiwi Wind", "Texas Solar"]
    geom, _ = pw.watched_geometry(got[0])
    b = zonewatch.bbox(geom)
    assert 4.5 < (b[3] - b[1]) * 111 < 5.5  # the wider box typed for the site


def test_watched_shapes():
    road = {"type": "LineString", "coordinates": [[174.70, -36.70], [174.72, -36.60]]}  # about 11 km
    secs = pw.sections(road)
    assert 5 <= len(secs) <= 6 and secs[0]["km"] < secs[-1]["km"]
    p = {"kind": "road", "lon": 174.71, "lat": -36.65, "shape": road}
    g, s2 = pw.watched_geometry(p)
    assert g["type"] == "MultiPolygon" and len(g["coordinates"]) == len(s2)
    g, _ = pw.watched_geometry({"kind": "tower", "lon": 151.2, "lat": -33.86, "size": 250})
    b = zonewatch.bbox(g)
    assert 0.5 < zonewatch.box_km(b)[0] < 0.7


def _fake(stage: dict):
    def post(url, body):
        d0 = body["datetime"].split("/")[0][:10]
        if body["collections"][0] == "sentinel-1-rtc":
            return R(200, {"features": []})
        return R(200, {"features": [{"id": f"S2_{d0}", "bbox": [-180, -85, 180, 85],
                                     "properties": {"datetime": d0 + "T22:00:00Z", "eo:cloud_cover": 3, "s2:processing_baseline": "05.11"}}]})

    def get(url):
        m = re.search(r"/(\d+)x(\d+)\.(npy|jpg)", url)
        w, h, fmt = int(m.group(1)), int(m.group(2)), m.group(3)
        if fmt == "jpg":
            return R(200, content=_jpg(w, h))
        a = np.zeros((5, h, w))
        a[0] = 0.7
        a[1] = -0.5
        a[3] = 4
        a[4] = 255
        before = re.search(r"S2_(\d{4})", url)
        if before and int(before.group(1)) < 2026:  # the years before the work
            a[0, :, : int(w * stage.get("base", 0.0))] = 0.05
            return R(200, content=_npy(a))
        if stage.get("snow"):
            a[0], a[3] = 0.05, 11
        share = stage.get("bare", 0.0)
        if share:
            a[0, :, : int(w * share)] = 0.05
            a[2, :, : int(w * share * stage.get("built", 0.0))] = 0.3
        return R(200, content=_npy(a))
    return get, post


def test_add_check_stages_and_life(home):
    feats = [_feat("gem:L2", "Kiwi Wind", "power", 175.4, -41.2, 30, "NZL")]
    q = _rows(feats)
    t0 = datetime(2026, 12, 1, 6, tzinfo=UTC)
    s = {**SETTINGS, "projects_review_checks": 2}
    got = pw.add_some(q, s, t0)
    assert [p["name"] for p in got] == ["Kiwi Wind"]
    assert pw.add_some(q, s, t0) == []  # never twice
    p = next(iter(pw.registry()["projects"].values()))
    assert p["stage"] == "listed" and p["life"] == "building"
    stage: dict = {}
    get, post = _fake(stage)
    # month by month: green, then cleared, growing, built, then the same for months
    plan = [(0.0, 0), (0.2, 0), (0.3, 0), (0.45, 0), (0.5, 0.5), (0.5, 0.5), (0.5, 0.5), (0.5, 0.5)]
    t = t0
    for i, (bare, built) in enumerate(plan):
        stage.update(bare=bare, built=built)
        t = t0 + timedelta(days=31 * i)
        pw.check_project(p, s, t, get, post)
    names = [x["stage"] for x in p["stages"]]
    assert names[:4] == ["listed", "ground", "spreading", "structures"]
    assert "settling" in names
    assert (pw.project_dir(p) / "start.jpg").is_file() and p["start_pic"]["src"].startswith("wayback:")
    # settled long enough: it looks finished, then the review, then history
    for i in range(len(plan), len(plan) + 10):
        t = t0 + timedelta(days=31 * i)
        pw.check_project(p, s, t, get, post)
        if p["life"] == "history":
            break
    assert p["life"] == "history" and p["end"] == "finished" and p["end_note"]
    assert (pw.project_dir(p) / "end.jpg").is_file() and p["end_pic"]["src"] == "linz:x"
    assert not pw.due(p, s, t + timedelta(days=400))
    log = pw.collection_log(s, now=t, days=400)
    assert sum(d["clear"] for d in log["days"]) >= 10 and sum(d["added"] for d in log["days"]) == 1


def test_answers_actions_and_lists(home):
    t0 = datetime(2026, 12, 1, 6, tzinfo=UTC)
    p = pw.add_by_hand({"name": "Harbour Bridge Two", "kind": "bridge", "lon": 174.75, "lat": -36.83, "size": 900}, t0)
    with pw._lock:
        d = pw.registry()
        x = d["projects"][p["id"]]
        pw._move(x, "ground", "2026-12-02", "test")
        x["question"] = pw.question(x)
        pw._save(d)
    got = pw.answer(p["id"], "no", t0)
    assert got["stage"] == "listed" and got["undone"]
    assert pw.action(p["id"], "stop", t0)["life"] == "history"
    assert pw.action(p["id"], "again", t0)["life"] == "building"
    ov = pw.overview(SETTINGS)
    assert ov["projects"][0]["name"] == "Harbour Bridge Two" and "bridge" in ov["kinds"]
    gj = pw.geojson()
    assert gj["features"][0]["properties"]["kind"] == "bridge"
    gr = pw.growth(t0)
    assert gr["months"][0]["added"] == 1 and gr["last_added"][0]["by"] == "you"
    pw.action(p["id"], "remove", t0)
    assert pw.registry()["projects"] == {} and pw.registry()["removed"]
    with pytest.raises(ValueError):
        pw.add_by_hand({"name": "x", "kind": "castle", "lon": 0, "lat": 0})


def test_run_once_waits_while_zones_check(home, monkeypatch):
    feats = [_feat("b", "Kiwi Wind", "power", 175, -41, 30, "NZL")]
    t0 = datetime(2026, 12, 1, 6, tzinfo=UTC)
    zonewatch._BUSY.acquire()
    try:
        done = pw.run_once(_rows(feats), dict(SETTINGS), t0, check=lambda p, s, now: None)
    finally:
        zonewatch._BUSY.release()
    assert done["added"] == 1 and done["waited"] and done["checked"] == 0
    seen = []
    done = pw.run_once(_rows(feats), dict(SETTINGS), t0 + timedelta(minutes=15), check=lambda p, s, now: seen.append(p["name"]))
    assert done["checked"] == 1 and seen == ["Kiwi Wind"]
    assert [r["what"] for r in pw.read_log(1, t0 + timedelta(minutes=20))] == ["added", "waited"]


def test_add_now_takes_the_next_outside_the_slow_start(home):
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    feats = [_feat(f"p{i}", f"Plant {i}", "power", 175 + i * 0.1, -41, 300 - i, "NZL") for i in range(8)]
    q = _rows(feats)
    s = dict(SETTINGS)
    assert len(pw.add_some(q, s, t0)) == 3  # the plan's own (one look)
    got = pw.add_now(q, s, 4, t0 + timedelta(hours=1), check=False)
    assert [a["name"] for a in got["added"]] == ["Plant 3", "Plant 4", "Plant 5", "Plant 6"] and got["waiting"] == 1
    d = pw.registry()
    assert sum(1 for p in d["projects"].values() if p["by"] == "you") == 4
    # the button's adds leave the slow start's room as it was
    assert pw.allowed(s, d["started"], sum(1 for p in d["projects"].values() if p["by"] == "auto"), t0 + timedelta(hours=1)) == 7
    got = pw.add_now(q, s, 10, t0 + timedelta(hours=2), check=False)
    assert len(got["added"]) == 1
    got = pw.add_now(q, s, 10, t0 + timedelta(hours=3), check=False)
    assert got["added"] == [] and "refresh.bat" in got["note"]


def test_add_now_checks_them_at_once(home, monkeypatch):
    seen = []
    monkeypatch.setattr(pw, "check_project", lambda p, s, now=None: seen.append(p["name"]))
    q = _rows([_feat("a", "Plant A", "power", 175, -41, 300, "NZL"), _feat("b", "Plant B", "power", 175.2, -41, 300, "NZL")])
    got = pw.add_now(q, dict(SETTINGS), 2)
    assert got["checking"] is True
    for _ in range(50):
        if len(seen) == 2:
            break
        time.sleep(0.05)
    assert seen == ["Plant A", "Plant B"]


def _one(home, **kw):
    t0 = datetime(2026, 12, 1, 6, tzinfo=UTC)
    q = _rows([_feat("gem:L2", "Kiwi Wind", "power", 175.4, -41.2, 30, "NZL")])
    pw.add_some(q, dict(SETTINGS), t0)
    p = next(iter(pw.registry()["projects"].values()))
    stage = dict(kw)
    return p, stage, *_fake(stage), t0


def test_stage_is_held_against_the_same_season(home):
    p, stage, get, post, t0 = _one(home, bare=0.4, base=0.4)
    pw.check_project(p, SETTINGS, t0, get, post)  # as bare as these weeks always are
    assert p["stage"] == "listed" and p["series_last"]["base"] == pytest.approx(0.4, abs=0.02)
    stage["bare"] = 0.6
    pw.check_project(p, SETTINGS, t0 + timedelta(days=5), get, post)
    assert p["stage"] == "ground" and "same weeks before" in p["stages"][-1]["why"]


def test_snow_is_not_bare_ground(home):
    p, stage, get, post, t0 = _one(home, snow=True)
    pw.check_project(p, SETTINGS, t0, get, post)
    row = json.loads((pw.project_dir(p) / "series.json").read_text())[-1]
    assert row["worked"] is None and row["snow"] and p["stage"] == "listed" and not p.get("last_clear_day")


def test_cloudy_and_failed_checks_come_round_sooner():
    t0 = datetime(2026, 12, 16, tzinfo=UTC)
    p = {"last_check": t0.isoformat(), "checks": 1, "last_clear_day": "2026-12-16", "cloudy": False}
    assert not pw.due(p, SETTINGS, t0 + timedelta(days=29)) and pw.due(p, SETTINGS, t0 + timedelta(days=30))
    assert pw.due({**p, "cloudy": True}, SETTINGS, t0 + timedelta(days=7))
    assert pw.due({"last_check": t0.isoformat(), "checks": 1}, SETTINGS, t0 + timedelta(days=7))  # cloudy, from before this was noted
    assert pw.due({**p, "error": "x"}, SETTINGS, t0 + timedelta(days=2))
    assert not pw.due({**p, "error": "x"}, SETTINGS, t0 + timedelta(days=1))


def test_old_stages_are_judged_again(home, monkeypatch):
    p, stage, get, post, t0 = _one(home, bare=0.4, base=0.4)
    pw.check_project(p, SETTINGS, t0, get, post)
    # as the older rules left it: past two stages on a dry-season difference, one of them in a second project you agreed to
    p.pop("judged")
    pw._move(p, "ground", "2026-12-01", "old")
    pw._move(p, "structures", "2026-12-01", "old")
    with pw._lock:
        d = pw.registry()
        d["projects"][p["id"]] = p
        pw._save(d)
    monkeypatch.setattr(zonewatch, "_http_get", get)
    monkeypatch.setattr(zonewatch, "_http_post", post)
    pw._rejudge_some(t0)
    got = pw.registry()["projects"][p["id"]]
    assert got["stage"] == "listed" and got["judged"] == pw.JUDGED and len(got["stages"]) == 1 and "question" not in got
    assert pw.read_log(400, t0)[-1]["what"] == "judged again"
    p["answers"] = [{"stage": "ground", "said": "yes"}]
    pw.rejudge(p, t0, get, post)
    assert p["stage"] == "ground"


def test_a_no_holds():
    p = {"stage": "listed", "stages": [], "undone": [{"stage": "ground", "undone": "2026-12-01"}]}
    assert not pw._move(p, "ground", "2027-01-01", "again")
    assert pw._move(p, "ground", "2027-07-01", "again")


def test_parts_of_one_road_and_nameless_sites():
    feats = [_feat("s", "Building site", "site", 175.0, -40.0, 300, "NZL"),
             _feat("r", "Ōtaki to North of Levin", "road", 175.2, -40.7, 37.6, "NZL"),
             _feat("b", "Otaki to north of Levin Bridge", "bridge", 175.25, -40.65, 177, "NZL"),
             _feat("h1", "Hawke's Bay Expressway Stage 1", "road", 176.8, -39.6, 7, "NZL"),
             _feat("h2", "Hawke’s Bay Expressway Stage 2", "road", 176.82, -39.55, 6, "NZL"),
             _feat("p", "Texas Solar", "power", -100, 31, 400, "USA")]
    got = pw.pick_order(pw.candidates(_rows(feats)), dict(SETTINGS), set(), set(), [])
    assert [p["id"] for p in got] == ["r", "h1", "h2", "p", "s"]
    got = pw.pick_order(pw.candidates(_rows(feats)), dict(SETTINGS), {"r"}, set(), [],
                        [{"kind": "road", "name": "Ōtaki to North of Levin", "lon": 175.2, "lat": -40.7}])
    assert "b" not in [p["id"] for p in got]
    assert not spec.same_work({"kind": "road", "name": "State Highway 1", "lon": 175, "lat": -40},
                              {"kind": "road", "name": "State Highway 1 Taupō", "lon": 175, "lat": -40})


def test_tidy_puts_away_sea_fields_and_parts(home):
    t0 = datetime(2026, 12, 1, 6, tzinfo=UTC)
    recs = [_feat("f", "Tiber", "oil_gas", -90.5, 26.0, 372, "USA"), _feat("g", "Permian Field", "oil_gas", -102.0, 31.8, 900, "USA"),
            _feat("p1", "O Mahurangi Penlink", "road", 174.70, -36.64, 8.4, "NZL"), _feat("p2", "Ō Mahurangi Penlink", "road", 174.72, -36.65, 5.4, "NZL"),
            _feat("m", "Itmann No. 5 Mine", "mine", -81.4, 37.6, 16e6, "USA")]
    with pw._lock:
        d = pw.registry()
        d["started"] = t0.isoformat()
        for f in recs:
            p = pw._new_record({**f["properties"], "lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1]}, "auto", t0)
            d["projects"][p["id"]] = p
        pw._save(d)
    recs[-1]["properties"].update(size=16.0, unit="Mt a year")
    pw.add_some(_rows(recs), dict(SETTINGS), t0)
    by = {p["name"]: p for p in pw.registry()["projects"].values()}
    assert by["Tiber"]["end"] == "unseen" and by["Permian Field"]["life"] == "building"
    assert by["Ō Mahurangi Penlink"]["end"] == "same" and by["O Mahurangi Penlink"]["life"] == "building"
    assert by["Itmann No. 5 Mine"]["size"] == 16.0
    pid = by["Tiber"]["id"]
    pw.action(pid, "again", t0)
    pw.add_some(_rows(recs), dict(SETTINGS), t0)
    assert pw.registry()["projects"][pid]["life"] == "building"  # your word stands
