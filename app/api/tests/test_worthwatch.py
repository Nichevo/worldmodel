"""Worth a look (the short list of finds), the quiet rules from your checks, regional field signals,
the rain check and built-up land against homes consented."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest

from worldmodel_api import fieldwatch, regionwatch, worthwatch
from worldmodel_contract.spotting import KINDS

G, C, B, W = KINDS.index("grass"), KINDS.index("crops"), KINDS.index("built"), KINDS.index("water")
TODAY = date(2026, 11, 30)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    return tmp_path


# ----------------------------------------------------------------------------- sample fields
def test_farm_spot():
    st = np.full((9, 256, 256), G, dtype=np.int16)
    st[:, 100:156, :] = B  # a town across the middle
    got = regionwatch.farm_spot(st)
    assert got is not None
    r, c, kind = got
    assert kind == "grass" and not (90 <= r <= 166)
    st2 = np.full((9, 256, 256), G, dtype=np.int16)
    st2[::2, ::10, ::10] = W  # a few wet pixels here and there no longer rule a place out
    assert regionwatch.farm_spot(st2) is not None
    st2[::2, ::3, ::3] = W  # but water dotted thickly everywhere in some years does
    assert regionwatch.farm_spot(st2) is None
    st4 = np.full((9, 256, 256), G, dtype=np.int16)
    st4[3, 120:136, 120:124] = 4  # one year mapped as bare on a strip: still at least 80% farm
    assert regionwatch.farm_spot(st4) is not None
    st5 = np.full((9, 256, 256), G, dtype=np.int16)
    st5[:, 126:129, 126:129] = B  # a shed: the middle block is out, others are found
    spots = regionwatch.farm_spots(st5)
    assert len(spots) == regionwatch.PER_TILE and all(abs(r - 127) > 6 or abs(c - 127) > 6 for r, c, _ in spots)
    st3 = np.full((9, 64, 64), C, dtype=np.int16)
    assert regionwatch.farm_spot(st3)[2] == "crops"


def test_pick_and_drop_samples(home):
    st = np.full((9, 256, 256), G, dtype=np.int16)
    d = regionwatch.pick_samples("canterbury", stack_for=lambda z, x, y: st)
    assert len(d["fields"]) == regionwatch.SAMPLES
    f = d["fields"][0]
    assert fieldwatch.valid_id(f["id"]) and f["geometry"]["type"] == "Polygon"
    w, s, e, n = regionwatch.region("canterbury")["box"]
    assert all(w - 0.1 <= g["lon"] <= e + 0.1 and s - 0.1 <= g["lat"] <= n + 0.1 for g in d["fields"])
    d2 = regionwatch.drop_sample("canterbury", f["id"])
    assert len(d2["fields"]) == regionwatch.SAMPLES - 1 and d2["dropped"]
    d3 = regionwatch.pick_samples("canterbury", stack_for=lambda z, x, y: st)
    assert len(d3["fields"]) == regionwatch.SAMPLES and all(g["id"] != f["id"] for g in d3["fields"])
    with pytest.raises(KeyError):
        regionwatch.drop_sample("canterbury", "0000000000")


def _rows(shift: float, today: date = TODAY) -> dict:
    """A year of readings every 10 days for this year and three past years; this year shifted by `shift`."""
    rows = {}
    for yr_back in range(0, 4):
        for k in range(0, 365, 10):
            d = today - timedelta(days=k + 365 * yr_back)
            v = 0.7 + 0.05 * ((k // 10) % 3)
            if yr_back == 0 and k <= 60:
                v += shift
            rows[f"{yr_back}-{k}"] = {"day": d.isoformat(), "ndvi": round(v, 3), "clear": 1.0}
    return {"rows": rows}


def test_signal_browner_and_usual(home):
    st = np.full((9, 256, 256), G, dtype=np.int16)
    regionwatch.pick_samples("canterbury", stack_for=lambda z, x, y: st)
    sig = regionwatch.signal("canterbury", TODAY, readings_of=lambda fid: _rows(-0.25))
    assert sig["verdict"] == "browner" and sig["below"] == regionwatch.SAMPLES and sig["confidence"] == "high"
    assert any(p["ndvi"] is not None and p["low"] is not None for p in sig["line"])
    sig2 = regionwatch.signal("canterbury", TODAY, readings_of=lambda fid: _rows(0.0))
    assert sig2["verdict"] == "usual"
    assert regionwatch.signal("waikato", TODAY)["label"] == "Sample fields not picked yet"


def _weather(rain_now: float, rain_normal: float, soil_now: float) -> dict:
    n_days = (date(2020, 12, 31) - date(1991, 1, 1)).days + 1
    start = date(2015, 1, 1)
    n_recent = (TODAY - start).days + 1
    soil = [0.3] * n_recent
    soil[-14:] = [soil_now] * 14
    rain = [rain_normal] * n_recent
    rain[-60:] = [rain_now] * 60
    return {"normal": {"start": "1991-01-01", "rain": [rain_normal] * n_days}, "recent": {"start": "2015-01-01", "rain": rain, "soil": soil}}


def test_weather_check_and_judge():
    w = regionwatch.weather_check("canterbury", _weather(1.0, 2.0, 0.1))
    assert w["rain_pct"] == 50 and w["rain_mm"] == 60 and w["normal_mm"] == 120
    assert "driest" in w["soil_words"]
    assert regionwatch.judge_against_rain({"verdict": "browner"}, w)["check"] == "agrees"
    wet = regionwatch.weather_check("canterbury", _weather(2.0, 2.0, 0.3))
    assert wet["rain_pct"] == 100
    j = regionwatch.judge_against_rain({"verdict": "browner"}, wet)
    assert j["check"] == "differs" and j["check_words"].startswith("Differs")
    assert regionwatch.judge_against_rain({"verdict": "off_season"}, wet)["check"] is None


def test_weather_refresh_asks_only_new_days(home):
    asked = []

    class R:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    def get(url, params):
        asked.append(params)
        a, b = date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
        n = (b - a).days + 1
        daily = {"time": [str(a + timedelta(days=i)) for i in range(n)], "precipitation_sum": [1.0] * n}
        if "soil" in params["daily"]:
            daily["soil_moisture_0_to_7cm_mean"] = [0.2] * n
        if "temperature" in params["daily"]:
            daily["temperature_2m_mean"] = [12.0] * n
        return R({"daily": daily})

    d = regionwatch.weather_refresh("canterbury", get=get, today=TODAY)
    # a new region: the years since 2015 give a rain check against themselves
    assert len(asked) == 1 and asked[0]["start_date"] == "2015-01-01" and "temperature_2m_mean" in asked[0]["daily"]
    assert len(d["recent"]["rain"]) == (TODAY - date(2015, 1, 1)).days + 1
    w = regionwatch.weather_check("canterbury")
    assert w["rain_pct"] == 100 and w["base"] == f"2015-{TODAY.year - 1}" and regionwatch._held("canterbury") == (True, False)
    assert len(regionwatch.rain_months("canterbury")) == 12 and regionwatch.rain_months("canterbury")[0]["usual_mm"]
    # the years before that come later, and the two make the 1991-2020 normals
    d = regionwatch.normals_refresh("canterbury", get=get, today=TODAY)
    assert len(asked) == 2 and (asked[1]["start_date"], asked[1]["end_date"]) == ("1991-01-01", "2014-12-31")
    regionwatch.normals_refresh("canterbury", get=get, today=TODAY)
    assert len(asked) == 2 and regionwatch._held("canterbury") == (True, True) and "early_temp" not in d
    assert len(d["normal_temp"]["temp"]) == len(d["normal"]["rain"])
    assert len(d["normal"]["rain"]) == (date(2020, 12, 31) - date(1991, 1, 1)).days + 1
    years = regionwatch._read(regionwatch._climate_file("canterbury"), {}).get("years") or {}
    assert min(years) == "1991" and max(years) == str(TODAY.year - 1)
    regionwatch.weather_refresh("canterbury", get=get, today=TODAY + timedelta(days=7), force=True)
    assert len(asked) == 3 and date.fromisoformat(asked[2]["start_date"]) >= TODAY - timedelta(days=31)
    w = regionwatch.weather_check("canterbury")
    assert w["rain_pct"] == 100 and w["base"] == "1991-2020"


def test_rain_is_asked_up_to_the_utc_day(home, monkeypatch):
    class NzMorning(date):  # 1:20 am on the 28th in New Zealand, still the 27th in UTC
        @classmethod
        def today(cls):
            return cls(2026, 12, 28)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 27, 12, 20, tzinfo=tz)
    monkeypatch.setattr(regionwatch, "date", NzMorning)
    monkeypatch.setattr(regionwatch, "datetime", Clock)
    asked = []

    class Refused:
        status_code, text = 400, "end_date is out of allowed range"

    def get(url, params):
        asked.append(params["end_date"])
        return Refused()
    with pytest.raises(RuntimeError, match="out of allowed range"):
        regionwatch.weather_refresh("canterbury", get=get)
    assert asked == ["2026-12-27"]
    assert regionwatch.om_use()["used"] == 0  # a refused request does not use up the day's allowance


def test_a_failing_region_does_not_hold_up_the_others(home, monkeypatch):
    rs = [{"id": "a", "core": True, "name": "A"}, {"id": "b", "name": "B"}, {"id": "c", "name": "C"}]
    assert [r["id"] for r in regionwatch._weather_order(rs)] == ["a", "b", "c"]
    regionwatch._write(regionwatch._weather_fails(), {"a": "2026-12-27T00:00:00+00:00", "b": "2026-12-20T00:00:00+00:00"})
    assert [r["id"] for r in regionwatch._weather_order(rs)] == ["c", "b", "a"]


def test_every_region_gets_a_rain_check_before_the_long_histories(home, monkeypatch):
    rs = [{"id": i, "name": i, "core": i == "a"} for i in "abc"]
    done = []
    held = {"a": (True, False), "b": (False, False), "c": (False, False)}
    monkeypatch.setattr(regionwatch, "active", lambda s: rs)
    monkeypatch.setattr(regionwatch, "_held", lambda rid: held[rid])

    def recent(rid):
        done.append(("recent", rid))
        if rid == "b":
            raise RuntimeError("timed out")
        held[rid] = (True, held[rid][1])

    def normals(rid):
        done.append(("normals", rid))
        if rid == "c":
            raise regionwatch.Deferred("used")
    monkeypatch.setattr(regionwatch, "weather_refresh", recent)
    monkeypatch.setattr(regionwatch, "normals_refresh", normals)
    monkeypatch.setattr(regionwatch, "climate_refresh", lambda rid, backfill=True: done.append(("climate", rid)) if backfill else None)
    monkeypatch.setattr(regionwatch, "land_check", lambda rid: None)
    monkeypatch.setattr(regionwatch, "pick_samples", lambda rid, want=None: None)
    monkeypatch.setattr(regionwatch, "due_samples", lambda every: [])
    monkeypatch.setattr(regionwatch, "samples", dict)
    monkeypatch.setattr(regionwatch, "candidates", lambda box: [])
    for r in rs:
        r["box"] = [0, 0, 1, 1]
    regionwatch.work_once({"region_forecasts": False, "price_outlook_fetch": False, "watch_consents": False}, pause=0)
    assert done == [("recent", "a"), ("recent", "b"), ("recent", "c"), ("normals", "a"), ("normals", "c")]
    assert list(regionwatch._read(regionwatch._weather_fails(), {})) == ["b"]


# ----------------------------------------------------------------------------- homes consented
HEAD = "Series_reference,Period,Data_value,Suppressed,Status,Units,Magnitude,Subject,Group,Series_title_1,Series_title_2,Series_title_3,Series_title_4,Series_title_5"


def _consents_zip() -> bytes:
    lines = [HEAD]
    for yr in (2023, 2024, 2025):
        for m in range(1, 13):
            lines.append(f"BLDM.X,{yr}.{m:02d},10,n,F,Number,0,Building Consents - BLD,Building consents by territorial authority,Selwyn District,Dwelling units,New,Number,")
            lines.append(f"BLDM.Y,{yr}.{m:02d},999,n,F,Dollars,0,Building Consents - BLD,Building consents by territorial authority,Selwyn District,Dwelling units,New,Value,")
            lines.append(f"BLDM.Z,{yr}.{m:02d},40,n,F,Number,0,Building Consents - BLD,Building consents by territorial authority,Hamilton City,Dwelling units,New,Number,")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_BZIP2) as z:
        z.writestr("Building consents by territorial authority (Monthly).csv", "\n".join(lines))
        z.writestr("Building consents by region (Monthly).csv", HEAD)
    return buf.getvalue()


def test_read_consents_zip():
    got = regionwatch.read_consents_zip(_consents_zip())
    assert got["Selwyn District"]["2024-05"] == 10 and len(got["Selwyn District"]) == 36
    assert got["Hamilton City"]["2025-12"] == 40


def test_consents_refresh_and_check(home):
    class R:
        def __init__(self, code, text="", content=b""):
            self.status_code, self.text, self.content = code, text, content

    def get(url, params):
        if url.endswith(".zip"):
            return R(200, content=_consents_zip())
        if "october-2026" in url:
            return R(200, '{&quot;DocumentLink&quot;:&quot;\\/assets\\/Uploads\\/x\\/Download-data\\/building-consents-issued-october-2026.zip&quot;}')
        return R(404)

    d = regionwatch.consents_refresh(get=get, today=TODAY)
    assert d["release"] == "October 2026" and d["dwellings"]["Selwyn District"]["2023-01"] == 10
    assert d["url"] == "https://www.stats.govt.nz/assets/Uploads/x/Download-data/building-consents-issued-october-2026.zip"
    years = [{"year": y, "built_ha": 100 + (y - 2017) * 20} for y in range(2017, 2026)]
    small = [{"year": y, "built_ha": 100.0} for y in range(2017, 2026)]
    regionwatch._write(regionwatch._growth_file(), {"Selwyn District": {"years": years, "last_year": 2025},
                                                   "Hamilton City": {"years": small, "last_year": 2025}})
    rows = {r["district"]: r for r in regionwatch.consents_check()["rows"]}
    s = rows["Selwyn District"]
    assert s["built_added_ha"] == 40 and s["homes"] == 240 and s["m2_per_home"] == 1667 and s["check"] == "agrees"
    h = rows["Hamilton City"]
    assert h["check"] == "differs" and h["m2_per_home"] == 0
    assert rows["Nelson City"]["check"] is None


# ----------------------------------------------------------------------------- quiet rules and the short list
def _rates(**by):
    out = []
    for key, (yes, no) in by.items():
        kind, conf = key.split("_")
        out.append({"kind": kind, "confidence": conf, "yes": yes, "no": no})
    return out


def test_rules():
    r = {x["watch"]: x for x in worthwatch.rules(_rates(field_medium=(1, 1)), {})}
    assert r["field"]["lets"] == "medium" and "fewer than 5" in r["field"]["why"]
    r = {x["watch"]: x for x in worthwatch.rules(_rates(built_medium=(2, 4), built_high=(4, 1)), {})}
    assert r["built"]["lets"] == "high" and r["built"]["right_medium"] == 33
    r = {x["watch"]: x for x in worthwatch.rules(_rates(bare_medium=(1, 4), bare_high=(1, 3)), {})}
    assert r["bare"]["lets"] == "off"
    r = {x["watch"]: x for x in worthwatch.rules(_rates(radar_low=(5, 1)), {})}
    assert r["radar"]["lets"] == "all"
    r = {x["watch"]: x for x in worthwatch.rules(_rates(radar_low=(5, 1)), {"radar": "high"})}
    assert r["radar"]["auto"] == "all" and r["radar"]["lets"] == "high"
    assert worthwatch.lets_through("medium", "medium") and not worthwatch.lets_through("medium", "low")
    assert not worthwatch.lets_through("off", "high")


def _find(i, watch="field", conf="medium", check=None, place=0, size=1.0):
    return {"id": f"{watch}:{i}", "watch": watch, "confidence": conf, "check": check, "place": place, "size": size, "title": str(i)}


def test_pick_order_cap_and_hiding(home, monkeypatch):
    monkeypatch.setattr(worthwatch.darkships, "marks", lambda: {"built|built:9": {"mark": "yes"}})
    now = datetime(2026, 12, 1, tzinfo=UTC)
    finds = [_find(1, "field", "high"), _find(2, "field", "high"), _find(3, "field", "high"),
             _find(4, "region", "medium", check="differs"), _find(5, "region", "medium"), _find(6, "region", "medium", check="agrees", place=2),
             _find(7, "radar", "low"), _find(8, "event", "high", place=2), _find(9, "built", "high")]
    st = {"seen": {}, "hidden": {}, "visits": [], "levels": {}}
    levels = {w: "medium" for w in worthwatch.WATCHES}
    got = worthwatch.pick(finds, st, levels, 5, now)
    ids = [f["id"] for f in got["items"]]
    assert ids[0] == "event:8"                       # high, NZ first among highs
    assert ids.count("field:1") + ids.count("field:2") + ids.count("field:3") == 2   # at most two from one watch
    assert ids[3] == "region:4"                       # differs from the official figures before the rest
    assert "radar:7" not in ids and got["held_back"] == 1
    assert "built:9" not in ids                        # already marked
    st["hidden"]["event:8"] = {"until": (now + timedelta(days=30)).isoformat(), "size": 1}
    assert "event:8" not in [f["id"] for f in worthwatch.pick(finds, st, levels, 5, now)["items"]]
    finds[7]["size"] = 2.0                             # it grew by half: back
    assert "event:8" in [f["id"] for f in worthwatch.pick(finds, st, levels, 5, now)["items"]]
    later = now + timedelta(days=10)                   # seen ten days ago and visited since: no longer new
    st["visits"] = [(now + timedelta(days=1)).isoformat()]
    assert worthwatch.pick(finds, st, levels, 5, later)["items"] == []


def test_routes(home, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api.main import app

    monkeypatch.setattr(regionwatch, "run_now", lambda settings: True)
    c = TestClient(app)
    r = c.get("/api/v1/watch/worth-a-look", params={"visit": True})
    assert r.status_code == 200, r.text
    assert r.json()["items"] == [] and len(r.json()["rules"]) == len(worthwatch.WATCHES)
    assert c.post("/api/v1/watch/worth-a-look/not-now", json={"id": "field:x:bare", "size": 2}).status_code == 200
    assert "field:x:bare" in worthwatch.state()["hidden"]
    assert c.post("/api/v1/watch/rules", json={"watch": "bare", "level": "off"}).json()["lets"] == "off"
    assert c.post("/api/v1/watch/rules", json={"watch": "bare", "level": "loud"}).status_code == 422
    assert next(x for x in c.get("/api/v1/watch/rules").json()["rules"] if x["watch"] == "bare")["set"] == "off"
    regs = c.get("/api/v1/watch/regions").json()["regions"]
    assert len(regs) == len(regionwatch.REGIONS) and regs[0]["label"] == "Sample fields not picked yet"
    assert c.get("/api/v1/watch/regions/nowhere").status_code == 404
    assert c.get("/api/v1/watch/regions/canterbury").json()["samples"] == []
    assert c.delete("/api/v1/watch/regions/canterbury/samples/0123456789").status_code == 404
    assert c.post("/api/v1/watch/regions/run").json()["started"] is True
    assert len(c.get("/api/v1/watch/official").json()["rows"]) == len(regionwatch.GROWTH)
    assert c.get("/api/v1/watch/week-count").json()["count"] == 0
    assert c.post("/api/v1/watch/marks", json={"kind": "region", "id": "region:canterbury:browner:2026-11", "mark": "yes",
                                                "confidence": "high"}).status_code == 200


def test_pool_reads_kept_finds(home, monkeypatch):
    """Finds from the watches' kept answers: a worked-out land area and a field with a flag."""
    from worldmodel_api import landwatch

    last = landwatch._years()[-1]
    d = home / "live" / "landwatch"
    d.mkdir(parents=True)
    (d / "a.json").write_text(json.dumps({"patches": [
        {"id": "built-13-1-2-172.4-43.6", "kind": "built", "label": "Possible new built-up land", "lon": 172.4, "lat": -43.6, "ha": 41.0,
         "year": last - 1, "years_held": 2, "was": "grass", "confidence": "high", "reasons": "held"},
        {"id": "old", "kind": "built", "label": "x", "lon": 172.4, "lat": -43.6, "ha": 3.0, "year": last - 5, "confidence": "high", "reasons": ""}]}))
    f = fieldwatch.add_field("Home paddock", lon=172.0, lat=-43.7, metres=100)
    rows = {k: v for k, v in _rows(0.0)["rows"].items() if not k.startswith("0-") or int(k[2:]) > 12}
    rows["drop1"] = {"day": (TODAY - timedelta(days=12)).isoformat(), "ndvi": 0.75, "clear": 1}
    rows["drop2"] = {"day": (TODAY - timedelta(days=2)).isoformat(), "ndvi": 0.3, "clear": 1}
    fieldwatch._readings_file(f["id"]).write_text(json.dumps({"rows": rows}))
    finds = worthwatch.pool(TODAY)
    ids = {x["id"]: x for x in finds}
    assert "land:built-13-1-2-172.4-43.6" in ids and "land:old" not in ids
    assert ids["land:built-13-1-2-172.4-43.6"]["place"] == 2
    drop = next(x for x in finds if x["watch"] == "field")
    assert drop["title"].startswith('Your field "Home paddock"')
    got = worthwatch.worth_a_look(count=5)
    assert got["shown"] >= 1 and got["total"] == len(finds)


# ----------------------------------------------------------------------------- one look at a time
def test_pool_worked_out_once_when_asked_together(home, monkeypatch):
    """Several calls at once (the Spotting menu count on every page) share one look at the watches."""
    import threading
    import time

    calls = []

    def slow(today, now):
        # Only this test's own calls count: another test's background work (the Spotting menu count after an
        # app start) can ask for today's watches through the same patched _pool while this one runs.
        if today == TODAY:
            calls.append(1)
        time.sleep(0.3)
        return [{"id": "x"}]

    worthwatch.forget_all()
    monkeypatch.setattr(worthwatch, "_pool", slow)
    got = []
    threads = [threading.Thread(target=lambda: got.append(worthwatch.pool(TODAY))) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    worthwatch.forget()
    assert len(calls) == 1
    assert got == [[{"id": "x"}]] * 5


def test_world_regions_and_watered_check():
    ids = [r["id"] for r in regionwatch.REGIONS]
    assert len(ids) == len(set(ids)) >= 30
    for r in regionwatch.REGIONS:
        w, s, e, n = r["box"]
        assert w < r["point"][0] < e and s < r["point"][1] < n, r["id"]
        assert r["group"] in regionwatch.GROUPS and r["grows"]
    core = regionwatch.active({"watch_regions_world": False})
    assert len(core) == 14 and {"bay_of_plenty", "marlborough"} <= {r["id"] for r in core} and {r["id"] for r in core} >= {"canterbury", "us_corn_belt", "ukraine", "punjab"}
    assert len(regionwatch.active({})) == len(regionwatch.REGIONS)
    dry = {"rain_pct": 30, "rain_mm": 30, "normal_mm": 100}
    assert regionwatch.judge_against_rain({"id": "waikato", "verdict": "usual"}, dry)["check"] == "differs"
    watered = regionwatch.judge_against_rain({"id": "central_valley", "verdict": "usual"}, dry)
    assert watered["check"] == "agrees" and "watered" in watered["check_words"]


def test_land_check_swaps_changed_fields(home):
    st = np.full((9, 256, 256), G, dtype=np.int16)
    d = regionwatch.pick_samples("waikato", stack_for=lambda z, x, y: st, want=8)
    assert len(d["fields"]) == 8
    built = st.copy()
    built[-1] = B  # everything built on in the newest map
    swaps = regionwatch.land_check("waikato", stack_for=lambda z, x, y: built, today=date.today() + timedelta(days=40))
    assert len(swaps) == 8 and swaps[0]["now"] == "built"
    d2 = regionwatch.samples()["waikato"]
    assert not d2["fields"] and len(d2["swaps"]) == 8 and len(d2["dropped"]) == 8
    # not looked at again before a month has passed
    d3 = regionwatch.pick_samples("waikato", stack_for=lambda z, x, y: st, want=8)
    assert regionwatch.land_check("waikato", stack_for=lambda z, x, y: built, today=date.today()) == [] and len(d3["fields"]) == 8


def test_looser_rules_try_again(home):
    regionwatch._save_samples({"punjab": {"fields": [], "dropped": [], "tried": 81, "note": "Only 2 places", "rules": 1}})
    st = np.full((9, 256, 256), C, dtype=np.int16)
    d = regionwatch.pick_samples("punjab", stack_for=lambda z, x, y: st, want=20)
    assert len(d["fields"]) == 20 and d["rules"] == regionwatch.PICK_RULES and d["note"] is None
    assert regionwatch.want_samples({"region_samples": 99}) == 40 and regionwatch.want_samples({}) == regionwatch.SAMPLES


def test_due_samples_take_turns(home, monkeypatch):
    regionwatch._save_samples({"a": {"fields": [{"id": "a1"}, {"id": "a2"}, {"id": "a3"}]}, "b": {"fields": [{"id": "b1"}]}})
    monkeypatch.setattr(fieldwatch, "due", lambda f, every_days=0: True)
    assert [f["id"] for _, f in regionwatch.due_samples()] == ["a1", "b1", "a2", "a3"]


def test_rain_months_and_climate(home):
    w = _weather(1.0, 2.0, 0.1)
    months = regionwatch.rain_months("canterbury", w)
    assert len(months) == 12 and months[-1]["usual_mm"] and months[-1]["rain_mm"] is not None
    days = [(date(1950, 1, 1) + timedelta(days=i)) for i in range((date(2025, 12, 31) - date(1950, 1, 1)).days + 1)]

    class R:
        status_code = 200

        def json(self):
            return {"daily": {"time": [d.isoformat() for d in days],
                              "temperature_2m_mean": [10 + (d.year - 1950) * 0.02 for d in days], "precipitation_sum": [2.0 for _ in days]}}

    regionwatch.climate_refresh("canterbury", get=lambda url, params=None: R(), today=date(2026, 6, 1))
    c = regionwatch.climate("canterbury")
    assert c and c["rows"][0]["year"] == 1950 and abs(c["per_decade"] - 0.2) < 0.01 and c["last10_diff"] > 1


def test_world_summary():
    line = [{"day": "2026-11-01", "ndvi": 0.4, "low": 0.5, "high": 0.7}]
    rows = [
        {"id": "canterbury", "name": "Canterbury", "group": "New Zealand", "verdict": "browner", "check": "agrees", "weather": {"rain_pct": 40}, "line": line},
        {"id": "us_wheat_plains", "name": "Kansas", "group": "North America", "verdict": "browner", "check": "differs", "weather": {"rain_pct": 100}, "line": line},
        {"id": "pampas", "name": "Pampas", "group": "Latin America", "verdict": "greener", "weather": {"rain_pct": 160}, "line": []},
        {"id": "ukraine", "name": "Ukraine", "group": "Europe and the Black Sea", "verdict": None, "weather": None, "line": []},
    ]
    s = regionwatch.world_summary(rows)
    assert s["counts"]["browner"] == 2 and s["counts"]["waiting"] == 1 and s["judged"] == 3
    assert s["dry"] == ["Canterbury"] and s["wet"] == ["Pampas"] and s["dry_brown"] == ["Canterbury"]
    wheat = next(c for c in s["by_crop"] if c["crop"] == "wheat")
    assert wheat["browner"] == 2 and wheat["n"] == 4
    assert s["line"][0]["diff"] == -0.2 and s["line"][0]["n"] == 2
    assert any("Wheat" in w or "wheat" in w for w in s["words"])


def test_key_pct_and_new_regions():
    p = regionwatch.key_pct({"fields_read": 10, "usual": 0.5, "diff": -0.1, "below": 6, "above": 1}, {"rain_pct": 45})
    assert p == {"vs_usual": -20, "below": 60, "above": 10, "rain": 45}
    off = regionwatch.key_pct({"fields_read": 2, "usual": 0.2, "diff": 0.0, "below": 0, "above": 0}, None)
    assert off == {"vs_usual": None, "below": None, "above": None, "rain": None}
    from worldmodel_api import sathome

    ids = [r["id"] for r in regionwatch.REGIONS]
    assert len(ids) == len(set(ids)) and set(ids) <= set(sathome.REGION_SECTORS)
    assert all(r["group"] in regionwatch.GROUPS for r in regionwatch.REGIONS)
    assert regionwatch.country_name("CIV") == "Côte d'Ivoire"


def test_open_meteo_allowance(home):
    """Long history requests count as many calls; the regions stop for the day at their allowance or a 429."""
    assert regionwatch.om_weight(14) == 1 and round(regionwatch.om_weight(30 * 365)) == 782
    regionwatch._OM["budget"] = 500

    class R:
        status_code = 200

        def json(self):
            return {"daily": {}}
    regionwatch._daily(172.0, -43.6, date(2026, 1, 1), date(2026, 3, 1), "precipitation_sum", lambda u, p: R())
    assert 4 < regionwatch.om_use()["used"] < 5
    with pytest.raises(regionwatch.Deferred):
        regionwatch._daily(172.0, -43.6, date(1991, 1, 1), date(2020, 12, 31), "precipitation_sum", lambda u, p: R())

    class Busy(R):
        status_code = 429
    with pytest.raises(regionwatch.Deferred):
        regionwatch._daily(172.0, -43.6, date(2026, 1, 1), date(2026, 1, 5), "precipitation_sum", lambda u, p: Busy())
    assert regionwatch.om_use()["stopped"]
    with pytest.raises(regionwatch.Deferred):  # nothing more today
        regionwatch._daily(172.0, -43.6, date(2026, 1, 1), date(2026, 1, 5), "precipitation_sum", lambda u, p: R())
    regionwatch._OM["budget"] = regionwatch.OM_BUDGET


def test_re_reads_stretch_while_first_readings_wait(home, monkeypatch):
    assert regionwatch.check_every({}, 0) == 7 and regionwatch.check_every({}, 1) == 21
    assert regionwatch.check_every({"region_check_days": 10}, 0.5) == 20 and regionwatch.check_every({"region_check_days": 1}, 0) == 5
    spreads = {regionwatch._spread(f"f{i}") for i in range(50)}
    assert len(spreads) > 40 and all(0 <= s < 1 for s in spreads)
    regionwatch._save_samples({"a": {"fields": [{"id": "a1"}, {"id": "a2"}]}, "b": {"fields": [{"id": "b1"}]}})
    monkeypatch.setattr(fieldwatch, "due", lambda f, every_days=0: True)
    monkeypatch.setattr(fieldwatch, "readings", lambda fid: {"checked": "2026-12-01T00:00:00+00:00"} if fid == "a1" else {})
    assert [f["id"] for _, f in regionwatch.due_samples()] == ["b1", "a2", "a1"]  # never-read fields first
    assert regionwatch.backlog() == {"fields": 3, "unread": 2, "share": 2 / 3}
