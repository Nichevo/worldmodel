"""Inside a city: suburbs from Stats NZ's ArcGIS layers (answers shaped like the live service's), the
hourly counting places against their own averages, the quiet-time finder and the camera counting trial
(with a stand-in model, so no download)."""

import io
import json
from datetime import date, timedelta
from urllib.parse import parse_qs

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from worldmodel_api import camtrial, cityactivity, main, roads, suburbs
from worldmodel_contract import suburbs as S

CITY = {"city_id": "2193733", "name": "Auckland", "country_id": "NZL", "lat": -36.85, "lon": 174.76,
        "population": 1_000_000, "timezone": "Pacific/Auckland"}


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    return tmp_path


# ----------------------------------------------------------------------------- suburbs
def test_radius_grows_with_people_and_is_held():
    assert S.radius_km(None) == 4 and S.radius_km(50_000) < S.radius_km(1_500_000) <= 30
    assert abs(S.km_between(-36.85, 174.76, -36.85, 174.86) - 8.9) < 0.2


def _field(name, alias):
    return {"name": name, "alias": alias, "type": "esriFieldTypeDouble"}


def _nz_service(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    layer = "people" if "individuals_by_SA2/FeatureServer/0" in url else "work" if "FeatureServer/3" in url else "homes"
    if url.split("?")[0].endswith(("/0", "/3")) and "query" not in url:
        fields = [_field("SA22023_V1_00", "SA2 code"), _field("SA22023_V1_00_NAME", "SA2 name"),
                  _field("LAND_AREA_SQ_KM", "Land area")]
        if layer == "people":
            fields += [_field("VAR_1_1", "Year: 2023, Measure: Count, Var1: Census usually resident population count (Total)"),
                       _field("VAR_1_2", "Year: 2018, Measure: Count, Var1: Census usually resident population count (Total)"),
                       _field("VAR_1_3", "Year: 2023, Measure: Median, Var1: Age (Median)")]
        elif layer == "homes":
            fields += [_field("VAR_2_1", "Year: 2023, Measure: Count, Var1: Dwelling occupancy status (Total)")]
        return httpx.Response(200, json={"fields": fields})
    a = {"SA22023_V1_00": "100100", "SA22023_V1_00_NAME": "Ponsonby", "LAND_AREA_SQ_KM": 2.0}
    b = {"SA22023_V1_00": "100200", "SA22023_V1_00_NAME": "Far Away", "LAND_AREA_SQ_KM": 9.0}
    if layer == "people":
        a.update(VAR_1_1=4000, VAR_1_2=3800, VAR_1_3=35.5)
        b.update(VAR_1_1=100, VAR_1_2=100, VAR_1_3=50.0)
        sq = lambda x, y: {"type": "Polygon", "coordinates": [[[x, y], [x + .01, y], [x + .01, y + .01], [x, y + .01], [x, y]]]}
        return httpx.Response(200, json={"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": a, "geometry": sq(174.76, -36.86)},
            {"type": "Feature", "properties": b, "geometry": sq(176.5, -38.0)}]})
    if layer == "homes":
        a.update(VAR_2_1=1500)
        b.update(VAR_2_1=40)
    return httpx.Response(200, json={"features": [{"attributes": a}, {"attributes": b}]})


def test_nz_suburbs_read_kept_and_summed(home):
    client = httpx.Client(transport=httpx.MockTransport(_nz_service))
    got = suburbs.for_city(CITY, client=client)
    names = [f["properties"]["name"] for f in got["features"]]
    assert names == ["Ponsonby"]  # the far one is outside the radius
    p = got["features"][0]["properties"]
    assert p["people"] == 4000 and p["dwellings"] == 1500 and p["density"] == 2000 and p["growth"] == 5.3
    assert got["city"]["people"] == 4000 and got["measures"]["median_age"]["unit"]
    assert suburbs.kept(CITY["city_id"])["features"]  # kept for next time
    again = suburbs.for_city(CITY, client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    assert again["fetched_at"] == got["fetched_at"]


def test_suburbs_not_covered(home):
    with pytest.raises(suburbs.NotCovered):
        suburbs.for_city(dict(CITY, country_id="BRA", country="Brazil"))


# ----------------------------------------------------------------------------- busy hours
def _hours(day: date, scale: float = 1.0) -> list[float]:
    """A weekday with peaks at 8 and 17, a quieter weekend; 100 vehicles an hour at the base."""
    we = day.weekday() >= 5
    out = []
    for h in range(24):
        v = 40 if h < 6 or h > 21 else 100
        if not we and h in (8, 17):
            v = 200
        if not we and h in (13, 14):
            v = 60
        out.append(v * (0.7 if we else 1.0) * scale)
    return out


def _site(days=21, odd_day=None):
    last = date(2026, 12, 20)
    d = {}
    for i in range(days):
        day = last - timedelta(days=i)
        v = _hours(day)
        if day == odd_day:
            v[12] = 600
        d[day.isoformat()] = v
    return {"id": "webtris:1", "name": "M25", "kind": "road", "lat": -36.85, "lon": 174.76, "unit": "vehicles an hour",
            "hourly": True, "days": d, "source": "WebTRIS"}


def test_profile_against_own_average():
    s = cityactivity.summary(_site())
    assert s["peak_hour"] in (8, 17) and s["average"] > 100
    i8 = cityactivity.HOURS.index(8)
    assert s["weekday"][i8] > 50 and s["weekend"][i8] < 0
    assert s["am_pm"] == "even"


def test_squares_mark_unusual_hours():
    odd = date(2026, 12, 17)  # a Thursday
    g = cityactivity.squares(_site(odd_day=odd))
    assert len(g["rows"]) == cityactivity.GRID_DAYS
    row = next(r for r in g["rows"] if r["day"] == odd.isoformat())
    cell = row["cells"][cityactivity.HOURS.index(12)]
    assert cell["odd"] and cell["pct"] > 300
    assert not row["cells"][cityactivity.HOURS.index(11)]["odd"]
    assert row["label"] == "Thu 17"


def test_quiet_finder_picks_the_lunch_dip():
    q = cityactivity.quiet(_site(), need=2, start=7, end=18)
    assert q[0]["from"] == 13 and q[0]["to"] == 15 and q[0]["pct"] < 0 and q[0]["held"] == q[0]["of"] > 0
    assert cityactivity.quiet(_site(), need=12, start=7, end=18) == []


def test_city_curve_and_suburb_link(home, monkeypatch):
    monkeypatch.setattr(cityactivity, "all_sites", lambda within=None, week=None: [_site()])
    sub = [{"properties": {"id": "100100", "lat": -36.86, "lon": 174.77}},
           {"properties": {"id": "999", "lat": -37.5, "lon": 175.5}}]
    got = cityactivity.city(-36.85, 174.76, 20, sub)
    assert got["hourly_count"] == 1 and got["suburb_place"] == {"100100": "webtris:1"}
    assert got["curve"]["weekday"][cityactivity.HOURS.index(8)] > 50


def test_road_sites_read_from_road_files(home):
    roads._write("webtris_sites.json", {"7": {"name": "A1", "description": "north", "lat": -36.86, "lon": 174.75}})
    roads._write("webtris_hours.json", {"7": {"2026-12-18": {"v": [10] * 24, "mph": [50] * 24}}})
    roads._write("nzta_sites.json", {"01N1": {"name": "SH1", "lat": -36.9, "lon": 174.8}})
    roads._write("nzta_counts.json", {"01N1": {"2026-12-18": 40000, "2026-12-19": 30000}})
    got = cityactivity.all_sites((-36.85, 174.76, 20))
    ids = {s["id"] for s in got}
    assert ids == {"webtris:7", "nzta:01N1"}
    nz = cityactivity.summary(next(s for s in got if s["id"] == "nzta:01N1"))
    assert nz["by_weekday"][4] == 40000 and "weekday" not in nz
    assert cityactivity.site("webtris:7")["days"]["2026-12-18"][0] == 10


def test_an_nzta_counter_listed_twice_is_one_place(home):
    at = {"lat": -36.9, "lon": 174.8}
    roads._write("nzta_sites.json", {"01N40449": {"name": "SH1 Gt South Rd", **at, "aadt": [28886, 30603, 34305, 36324, 37267]},
                                     "40449": {"name": "SH1 Gt South Rd", **at, "aadt": [30603, 34305, 36324, 37267, 38232]},
                                     "02010021": {"name": "SH20 Tunnel NB", **at, "aadt": [1, 2, 3, 4, 5]},
                                     "7": {"name": "Nothing counted", **at, "aadt": [None] * 5}})
    roads._write("nzta_counts.json", {"02010021": {"2026-12-18": 40000}})
    roads._write("nzta_about.json", {"year": 2025})
    got = {s["id"]: cityactivity.summary(s) for s in cityactivity.all_sites((-36.85, 174.76, 20))}
    assert set(got) == {"nzta:01N40449", "nzta:02010021"}
    assert got["nzta:01N40449"]["yearly"] == [28886, 30603, 34305, 36324, 37267, 38232] and got["nzta:01N40449"]["year"] == 2025
    assert "by_weekday" not in got["nzta:01N40449"]
    assert got["nzta:02010021"]["yearly"] == [1, 2, 3, 4, 5, None]  # only in the list a year older
    assert got["nzta:02010021"]["by_weekday"][4] == 40000
    assert cityactivity.site("nzta:01N40449")["name"] == "SH1 Gt South Rd"


def test_cameras_not_counted_are_listed_for_their_picture(home, monkeypatch):
    def cam(i, **p):
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [174.76, -36.85]}, "properties": {"id": f"nzta:{i}", "name": f"Cam {i}", "image": f"https://cams.test/{i}.jpg", **p}}

    monkeypatch.setattr(cityactivity.CAMERAS, "kept", lambda source: [cam(1), cam(2, offline=True), cam(3, image=None)])
    got = cityactivity.all_sites((-36.85, 174.76, 20))
    assert [c["id"] for c in got] == ["cam:nzta:1"]
    s = cityactivity.squares(cityactivity.site("cam:nzta:1"))
    assert s["counted"] is False and s["rows"] == [] and s["average"] is None and s["image"]
    assert cityactivity.all_sites((51.5, -0.1, 20)) == []  # NZTA's list is only for New Zealand


# ----------------------------------------------------------------------------- camera trial
def test_letterbox_and_vehicle_rows():
    x, scale, left, top = camtrial.letterbox(Image.new("RGB", (320, 160), (255, 0, 0)))
    assert x.shape == (1, 3, 640, 640) and scale == 2 and top == 160 and left == 0
    assert abs(float(x[0, 0, 320, 320]) - 1.0) < 1e-6 and abs(float(x[0, 0, 10, 10]) - 114 / 255) < 1e-6
    out = np.array([[[100, 260, 140, 300, 0.9, 2], [10, 200, 30, 220, 0.9, 7], [0, 0, 5, 5, 0.2, 2], [0, 0, 5, 5, 0.9, 0]]], dtype=np.float32)
    got = camtrial.finds(out, scale, left, top, 1000, 500, min_score=0.35)
    assert got[:, 5].tolist() == [2, 7] and got[0, :4].tolist() == [1050, 550, 1070, 570]  # back on the whole picture
    assert not len(camtrial.finds(np.zeros((0,)), 1, 0, 0))


def test_a_vehicle_seen_twice_counts_once():
    r = np.array([[0, 0, 100, 50, 0.5, 2], [2, 2, 60, 48, 0.8, 2], [90, 0, 190, 50, 0.6, 7], [300, 0, 310, 5, 0.3, 2]], dtype=float)
    assert camtrial.once(r)[:, 4].tolist() == [0.8, 0.6, 0.3]  # the first is the second, cut by a piece's edge
    assert camtrial.once(r[:0]).shape == (0, 6)


def test_pieces_cover_the_picture_under_its_banner():
    got = camtrial.pieces(480, 270, 3)
    assert len(got) == 9 and camtrial.pieces(480, 270, 0) == []
    seen = np.zeros((270, 480), dtype=int)
    for x1, y1, x2, y2 in got:
        assert x1 >= 0 and x2 <= 480 and y2 <= 270
        seen[y1:y2, x1:x2] += 1
    assert (seen[23:] >= 1).all() and not seen[:22].any() and seen.max() == 4


def test_the_dark_and_the_notice_are_not_counted():
    noon, night = 1798502400 - 3600, 1798460000  # 29 December 2026: 12 noon and 1 am in Auckland
    assert camtrial.sun_up(noon, -36.85, 174.76) and not camtrial.sun_up(night, -36.85, 174.76)
    card = Image.new("RGB", (640, 360))
    card.paste((255, 255, 255), (200, 170, 440, 190))
    assert camtrial.notice(card) and not camtrial.notice(Image.new("RGB", (640, 360), (60, 60, 60)))


def _cams():
    def cam(i, lat, offline=False):
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [174.76, lat]},
                "properties": {"id": f"nzta:{i}", "name": f"Cam {i}", "image": f"https://cams.test/{i}.jpg", "offline": offline}}
    return [cam(1, -36.85), cam(2, -36.86), cam(3, -36.87, offline=True), cam(4, -38.5), cam(5, -36.84)]


def test_pick_cameras_near_working_random():
    got = camtrial.pick_cameras(_cams(), -36.85, 174.76, 15, 2, seed=1)
    assert len(got) == 2 and {c["id"] for c in got} <= {"nzta:1", "nzta:2", "nzta:5"}
    assert len(camtrial.pick_cameras(_cams(), -36.85, 174.76, 15, 10)) == 3


class _FakeSession:
    def get_inputs(self):
        return [type("I", (), {"name": "images"})()]

    def run(self, _names, feed):
        assert feed["images"].shape == (1, 3, 640, 640)
        return [np.array([[[100, 200, 110, 205, 0.9, 2], [200, 200, 210, 205, 0.8, 5]]], dtype=np.float32)]


def _jpeg() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (640, 360), (90, 90, 90)).save(b, "JPEG")
    return b.getvalue()


def test_trial_round_counts_keeps_pictures_and_usage(home, monkeypatch):
    monkeypatch.setattr(camtrial.COUNTER, "sessions", {w["model"]: _FakeSession() for w in camtrial.WAYS.values()})
    pic = _jpeg()
    client = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=pic) if "/1.jpg" in str(r.url) or "/2.jpg" in str(r.url) else httpx.Response(404)))
    monkeypatch.setattr(camtrial.Trial, "_go", lambda self, c: None)  # no thread in tests
    st = camtrial.TRIAL.start(CITY, {"cam_trial_cameras": 3, "cam_trial_hours": 24, "cam_trial_close": False}, _cams(), seed=3)
    assert st["state"] == "running" and len(st["cameras"]) == 3
    raw = json.loads((camtrial.folder() / "trial.json").read_text())
    assert camtrial.TRIAL.round(raw, client) == 2
    st = camtrial.TRIAL.state()
    assert st["used"]["pictures"] == 2 and st["used"]["failed"] == 1 and st["used"]["bytes_down"] == 2 * len(pic)
    assert st["used"]["disk_bytes"] > 0
    lines = camtrial.counts()
    assert {l["n"] for l in lines} == {2} and lines[0]["by"]["bus"] == 1
    kept = list((camtrial.folder() / "pictures").rglob("*.jpg"))
    assert len(kept) == 2 and Image.open(kept[0]).width == camtrial.KEEP_WIDTH
    sites = camtrial.hourly_sites()
    assert len(sites) == 3 and sum(1 for s in sites if s["days"]) == 2
    cam = next(s for s in sites if s["days"])
    assert camtrial.picture(cam["id"][4:], "") is not None
    assert camtrial.TRIAL.stop()["state"] == "stopped"
    raw["way"] = "close"  # the same cameras counted the other way: the quick counts are not mixed in
    camtrial._write("trial.json", raw)
    assert not any(s["days"] for s in camtrial.hourly_sites())
    assert camtrial.TRIAL.round(raw, client) == 2
    assert {l["n"] for l in camtrial.counts() if l["way"] == "close"} == {20}  # two in the whole picture and in each piece


def test_trial_needs_cameras_near(home):
    with pytest.raises(RuntimeError):
        camtrial.TRIAL.start(dict(CITY, lat=-45.0, lon=170.0), {}, _cams())


def test_routes(home, monkeypatch):
    from worldmodel_api.routes import cityinside

    monkeypatch.setattr(cityinside, "_city", lambda cid: dict(CITY, country="New Zealand", geonames_population=1_000_000))
    monkeypatch.setattr(cityactivity, "all_sites", lambda within=None, week=None: [_site()])
    monkeypatch.setattr(cityactivity, "site", lambda sid, week=None: _site() if sid == "webtris:1" else None)
    c = TestClient(main.app)
    r = c.get("/api/v1/cities/2193733/inside")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["suburbs_covered"] and body["trial"]["state"] == "none" and body["activity"]["hourly_count"] == 1
    r = c.get("/api/v1/cities/inside/place/webtris:1", params={"need": 2})
    assert r.status_code == 200 and r.json()["quiet"][0]["from"] == 13 and len(r.json()["rows"]) == 7
    assert c.get("/api/v1/cities/inside/place/nope:1").status_code == 404
    monkeypatch.setattr(cityinside, "_city", lambda cid: dict(CITY, country_id="AUS", country="Australia"))
    assert c.post("/api/v1/cities/1/camtrial").status_code == 422
    assert c.get("/api/v1/camtrial").json()["state"] == "none"


# ----------------------------------------------------------------------------- building kinds, the main map
def test_overture_release_found_and_kept(home):
    from datetime import date as _d

    names = suburbs.overture_candidates(_d(2026, 12, 28), days=30)
    assert names[:2] == ["2026-12-23.1", "2026-12-23.0"] and all(n[:10] <= "2026-12-28" for n in names)
    seen = []

    def answer(r):
        seen.append(str(r.url))
        return httpx.Response(206, content=b"PMTiles\x03") if "/2026-12-16.0/" in str(r.url) else httpx.Response(404)

    got = suburbs.overture_buildings(httpx.Client(transport=httpx.MockTransport(answer)))
    assert got["release"] == "2026-12-16.0" and got["url"].endswith("/2026-12-16.0/buildings.pmtiles")
    again = suburbs.overture_buildings(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    assert again["url"] == got["url"]


def test_near_city_route(home, monkeypatch):
    from worldmodel_api.routes import cityinside

    monkeypatch.setattr(cityinside, "_has_cities", lambda: True)
    monkeypatch.setattr(cityinside, "rows", lambda sql, params: [{"city_id": "1", "name": "Auckland", "country_id": "NZL", "lat": -36.85, "lon": 174.76, "population": 1, "km": 3.21}])
    c = TestClient(main.app)
    got = c.get("/api/v1/cities/inside/near", params={"lat": -36.86, "lon": 174.77}).json()
    assert got["city"]["name"] == "Auckland" and got["city"]["km"] == 3.2 and got["city"]["suburbs"]
    monkeypatch.setattr(cityinside, "rows", lambda sql, params: [])
    assert c.get("/api/v1/cities/inside/near", params={"lat": 0, "lon": 0}).json() == {"city": None}


# ----------------------------------------------------------------------------- the skyline (far-out buildings)
def _tile_bytes():
    import mapbox_vector_tile

    sq = lambda x, y, s: f"POLYGON (({x} {y}, {x + s} {y}, {x + s} {y + s}, {x} {y + s}, {x} {y}))"
    return mapbox_vector_tile.encode([{"name": "building", "features": [
        {"geometry": sq(100, 100, 50), "properties": {"render_height": 120, "render_min_height": 0}},
        {"geometry": sq(300, 300, 20), "properties": {"render_height": 5}},
        {"geometry": sq(500, 500, 20), "properties": {}}]}], default_options={"y_coord_down": True})


def test_skyline_keeps_tall_buildings_in_place():
    from worldmodel_api import skyline

    x, y = skyline.tile_of(-36.85, 174.76)
    got = skyline.buildings_in(_tile_bytes(), skyline.ZOOM, x, y)
    assert len(got) == 1 and got[0]["properties"] == {"h": 120, "b": 0}
    lon, lat = got[0]["geometry"]["coordinates"][0][0]
    assert abs(lon - 174.76) < 0.03 and abs(lat + 36.85) < 0.03
    assert len(skyline.tiles_round(-36.85, 174.76, 2)) >= 4


def test_skyline_read_in_background_then_kept(home):
    import time as _t

    from worldmodel_api import skyline

    body = _tile_bytes()
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"tiles": ["https://t.test/{z}/{x}/{y}.pbf"]})
                                                        if r.url.host == "tiles.openfreemap.org" else httpx.Response(200, content=body)))
    first = skyline.for_city(dict(CITY, population=20_000), client=client)
    assert first["state"] == "working"
    for _ in range(50):
        if skyline.path_for(CITY["city_id"]).exists():
            break
        _t.sleep(0.1)
    kept = skyline.for_city(dict(CITY, population=20_000), client=client)
    assert kept["features"] and kept["min_height"] == skyline.MIN_HEIGHT
