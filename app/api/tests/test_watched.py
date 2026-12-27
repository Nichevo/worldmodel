"""Who watched here: the pass search checked against a one-second brute force, the marks, pictures matched to
passes, cloud at the place, the geostationary list and the calls. Orbit lists and archives replaced."""

import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from worldmodel_contract import watched as W

from worldmodel_api import satellites as S
from worldmodel_api import watched

EPOCH = "2026-12-20T00:00:00.000000"
NOW = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)
TAURANGA = (176.18, -37.65)


def omm(name, nid, mm, inc, raan, ma, ecc=0.0001):
    return {"OBJECT_NAME": name, "NORAD_CAT_ID": nid, "OBJECT_ID": f"2020-{nid % 1000:03d}A", "EPOCH": EPOCH, "MEAN_MOTION": mm,
            "ECCENTRICITY": ecc, "INCLINATION": inc, "RA_OF_ASC_NODE": raan, "ARG_OF_PERICENTER": 90.0, "MEAN_ANOMALY": ma,
            "EPHEMERIS_TYPE": 0, "CLASSIFICATION_TYPE": "U", "ELEMENT_SET_NO": 999, "REV_AT_EPOCH": 1000, "BSTAR": 0.0001,
            "MEAN_MOTION_DOT": 0.0, "MEAN_MOTION_DDOT": 0.0}


S2C = omm("SENTINEL-2C", 60989, 14.30818, 98.57, 70.0, 10.0)
L9 = omm("LANDSAT 9", 49260, 14.57110, 98.22, 75.0, 200.0)
S1A = omm("SENTINEL-1A", 39634, 14.59198, 98.18, 72.0, 120.0)
WV = omm("WORLDVIEW-3 (WV-3)", 40115, 14.85, 97.86, 160.0, 40.0)
NOAA21 = omm("NOAA 21 (JPSS-2)", 54234, 14.19, 98.75, 100.0, 300.0)
ISS = omm("ISS (ZARYA)", 25544, 15.4966, 51.63, 199.95, 281.3, ecc=0.0007)
STARLINK = omm("STARLINK-1007", 44713, 15.06, 53.05, 10.0, 0.0)  # in the stations group by mistake: left out
HIMAWARI = omm("HIMAWARI-9", 41836, 1.0027, 0.02, 100.0, 50.0)   # geostationary: never a "pass"

LISTS = {"resource": [S2C, L9, S1A, WV], "weather": [NOAA21, HIMAWARI], "planet": [], "stations": [ISS, STARLINK]}


def store(tmp_path):
    def fetch(url):
        for g, rows in LISTS.items():
            if f"GROUP={g}&" in url or (g == "resource" and "NAME=SENTINEL&" in url):
                return rows
        return []
    return S.Satellites(folder=tmp_path, fetch_json=fetch)


def test_profiles():
    assert W.profile_for("SENTINEL-2C").archive == "s2"
    assert W.profile_for("LANDSAT 9").archive == "landsat"
    assert W.profile_for("SENTINEL-1A").kind == "radar"
    assert W.profile_for("WORLDVIEW-3 (WV-3)").kind == "steer"
    assert W.profile_for("ICEYE-X27").kind == "steer_radar"
    assert W.profile_for("FLOCK 4Y-12").kind == "camera"
    assert W.profile_for("SOMETHING NEW").kind == "steer"
    assert W.profile_for("SENTINEL-1B").kind == "science" and W.profile_for("SENTINEL-1D").kind == "radar"
    assert W.profile_for("JASON-3").kind == "science" and W.profile_for("SENTINEL-5P").kind == "weather"
    assert W.profile_for("ISS (ZARYA)", 25544).kind == "crew"
    assert W.platform_key("Sentinel-2C") == W.platform_key("SENTINEL-2C")
    assert W.platform_key("landsat-9") == W.platform_key("LANDSAT 9")


def test_field_sizes():
    assert watched.field_deg(W.profile_for("SENTINEL-2A"), 786) == pytest.approx(math.degrees(145 / 6378.137), rel=1e-6)
    # 35 degrees off straight down from 600 km reaches about 430 km to the side
    km = math.radians(watched.field_deg(W.profile_for("WORLDVIEW-3"), 600)) * 6378.137
    assert 380 < km < 480
    # the ISS 10 degrees up in the sky: about 1,400 km away on the ground
    km = math.radians(watched.field_deg(W.CREW, 418)) * 6378.137
    assert 1200 < km < 1600
    eta, el = watched.off_nadir(0.0, 700)
    assert eta == pytest.approx(0) and el == pytest.approx(90)


def brute(sat, prof, lon, lat, start, days, h):
    """Every closest approach inside the field, from a sample each second (the slow, sure way)."""
    secs = np.arange(0, days * 86400, 1.0)
    ang, _h, ok = watched._angles([sat], start, secs, watched._unit(lon, lat))
    a = np.where(ok[0], ang[0], 999)
    f = watched.field_deg(prof, h)
    out = []
    for i in range(1, len(a) - 1):
        if a[i] <= f and a[i] <= a[i - 1] and a[i] < a[i + 1]:
            out.append(start + timedelta(seconds=float(secs[i])))
    return out


@pytest.mark.parametrize("o", [S2C, WV, ISS])
def test_no_pass_missed(o):
    sat = S.satrec(o)
    prof = W.profile_for(o["OBJECT_NAME"], o["NORAD_CAT_ID"])
    start = NOW - timedelta(days=2)
    got = watched.find_passes([(o, sat)], *TAURANGA, start, 2)
    h = got[0]["height_km"] if got else watched.subpoint(sat, start)[2]
    sure = brute(sat, prof, *TAURANGA, start, 2, h)
    assert len(got) == len(sure), (len(got), len(sure))
    for g, b in zip(got, sure):
        assert abs((g["at"] - b).total_seconds()) <= 2


def test_marks():
    p = {"profile": W.profile_for("SENTINEL-2A")}
    assert watched.mark_for(p, True, True) == "picture"
    assert watched.mark_for(p, True, False) == "on"
    assert watched.mark_for(p, False, False) == "passed"
    assert watched.mark_for({"profile": W.profile_for("SENTINEL-1A")}, False, False) == "could"
    assert watched.mark_for({"profile": W.profile_for("WORLDVIEW-3")}, True, False) == "could"
    assert watched.mark_for({"profile": W.profile_for("WORLDVIEW-3")}, False, False) == "passed"
    assert watched.mark_for({"profile": W.profile_for("ICEYE-X2")}, False, False) == "could"
    assert watched.mark_for({"profile": W.profile_for("NOAA 21")}, True, False) == "picture"   # NASA's daily picture
    assert watched.mark_for({"profile": W.CREW}, True, True) == "passed"
    assert watched.mark_for({"profile": W.profile_for("SENTINEL-6A")}, True, False) == "passed"


def test_match_picture_to_pass():
    at = datetime(2026, 12, 23, 22, 0, tzinfo=UTC)
    s2 = {"omm": {"OBJECT_NAME": "SENTINEL-2C"}, "at": at}
    s2b = {"omm": {"OBJECT_NAME": "SENTINEL-2B"}, "at": at}
    pics = [{"platform": "Sentinel-2C", "at": at - timedelta(minutes=4)},        # strip began 4 minutes earlier
            {"platform": "Sentinel-2C", "at": at - timedelta(hours=3)},          # too far: no pass
            {"platform": "Sentinel-2A", "at": at}]                               # another satellite
    watched.match([s2, s2b], pics)
    assert pics[0]["pass"] is s2 and s2["pictures"] == [pics[0]]
    assert pics[1]["pass"] is None and pics[2]["pass"] is None and "pictures" not in s2b


class Resp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body

    def json(self):
        return self._b


def test_cloud_here():
    pic = {"archive": "s2", "id": "S2C_MSIL2A_20261223T221551_R029_T60HUD_20261224T001122"}
    assert watched.cloud_here(pic, *TAURANGA, get=lambda u: Resp(200, {"values": [4]})) == "clear"
    assert watched.cloud_here(pic, *TAURANGA, get=lambda u: Resp(200, {"values": [9]})) == "cloudy"
    assert watched.cloud_here(pic, *TAURANGA, get=lambda u: Resp(200, {"values": [0]})) is None
    assert watched.cloud_here(pic, *TAURANGA, get=lambda u: Resp(500, {})) is None
    seen = []
    watched.cloud_here(pic, *TAURANGA, get=lambda u: seen.append(u) or Resp(200, {"values": [4]}))
    assert "assets=SCL" in seen[0] and "176.18000,-37.65000" in seen[0]
    ls = {"archive": "landsat", "id": "LC09_L2SP_072086_20261225_02_T1"}
    assert watched.cloud_here(ls, *TAURANGA, get=lambda u: Resp(200, {"values": [21824]})) == "clear"     # clear land
    assert watched.cloud_here(ls, *TAURANGA, get=lambda u: Resp(200, {"values": [1 << 3 | 1 << 6]})) == "cloudy"
    assert watched.cloud_here({"archive": "s1", "id": "x"}, *TAURANGA) == "radar sees through cloud"


def test_geostationary_seen_from_new_zealand():
    names = [g["name"] for g in watched.geostationary(*TAURANGA, 7)]
    assert "Himawari" in names and "GOES-West" in names and "GOES-East" not in names and "Meteosat (0°)" not in names
    hima = next(g for g in watched.geostationary(*TAURANGA, 7) if g["name"] == "Himawari")
    assert hima["pictures"] == 7 * 144 and hima["layer"]


def fake_archive(passes_at):
    """Planetary Computer's search answering with one picture per archive taken by the given passes."""
    def post(url, body):
        coll = body["collections"][0]
        feats = []
        for name, at in passes_at:
            key = {"sentinel-2-l2a": "SENTINEL2", "landsat-c2-l2": "LANDSAT", "sentinel-1-grd": "SENTINEL1"}[coll]
            if not W.platform_key(name).startswith(key):
                continue
            plat = {"SENTINEL-2C": "Sentinel-2C", "LANDSAT 9": "landsat-9", "SENTINEL-1A": "SENTINEL-1A"}[name]
            ids = {"SENTINEL-2C": "S2C_MSIL2A_20261223T221551_R029_T60HUD_20261224T001122",
                   "LANDSAT 9": "LC09_L2SP_072086_20261225_02_T1",
                   "SENTINEL-1A": "S1A_IW_GRDH_1SDV_20261224T073000_20261224T073025_056000_06E000_ABCD"}
            feats.append({"id": ids[name], "properties": {"datetime": (at - timedelta(minutes=2)).isoformat().replace("+00:00", "Z"),
                                                          "platform": plat, "eo:cloud_cover": 12.5}})
            feats.append(dict(feats[-1]))  # the same picture twice (a place on a tile edge)
        return Resp(200, {"type": "FeatureCollection", "features": feats})
    return post


def test_work_out(tmp_path):
    st = store(tmp_path)
    first = watched.work_out(*TAURANGA, "past", now=NOW, store=st, pictures=False)
    assert first["satellites"] >= 3 and first["passes"], "a week of sun-synchronous passes over Tauranga"
    names = {p["name"] for p in first["passes"]}
    assert "HIMAWARI-9" not in names and "STARLINK-1007" not in names
    assert "ISS" in names  # shown by its short name
    # pictures for the first Sentinel-2C and Landsat 9 passes in daylight
    def first_day(name):
        return next(datetime.fromisoformat(p["at"]) for p in first["passes"] if p["name"] == name and p["sun"] > 0)
    taken = [(n, first_day(n)) for n in ("SENTINEL-2C", "LANDSAT 9") if any(p["name"] == n and p["sun"] > 0 for p in first["passes"])]
    assert taken
    got = watched.work_out(*TAURANGA, "past", now=NOW, store=st, post=fake_archive(taken), get=lambda u: Resp(200, {"values": [4]}))
    assert len(got["pictures"]) == len(taken)  # the doubles dropped
    assert all(p["pass_at"] for p in got["pictures"]) and got["pictures_clear"] == len(taken)
    marked = [p for p in got["passes"] if p["mark"] == "picture" and p["pictures"]]
    assert {p["name"] for p in marked} == {n for n, _ in taken}
    assert sum(got["counts"].values()) == len(got["passes"])
    assert all(p["mark"] in W.MARKS for p in got["passes"])
    assert any(g["name"] == "Himawari" and g["tile"].startswith("https://gibs") for g in got["geostationary"])
    nxt = watched.work_out(*TAURANGA, "next", now=NOW, store=st)
    assert nxt["days"] == 3 and nxt["pictures"] == [] and datetime.fromisoformat(nxt["passes"][0]["at"]) >= NOW


def test_track(tmp_path):
    st = store(tmp_path)
    p = watched.find_passes([(S2C, S.satrec(S2C))], *TAURANGA, NOW - timedelta(days=3), 3)[0]
    t = watched.track(60989, p["at"], *TAURANGA, store=st)
    assert len(t["track"]) == 49 and t["track"][24][2] == 0
    assert 130 < t["half_km"] < 160 and len(t["strip"]) == 98
    mid = t["track"][24]
    assert abs(mid[1] - TAURANGA[1]) < 2  # closest to the place in the middle
    with pytest.raises(KeyError):
        watched.track(1, NOW, *TAURANGA, store=st)


def test_routes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api.main import app

    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    st = store(tmp_path)
    monkeypatch.setattr(S, "SATS", st)
    monkeypatch.setattr(watched, "search_pictures", lambda *a, **k: ([], []))
    monkeypatch.setattr(watched, "WATCHED", watched.Watched())
    c = TestClient(app)
    got = c.get(f"/api/v1/watch/watched?lat={TAURANGA[1]}&lon={TAURANGA[0]}")
    assert got.status_code == 200 and got.json()["passes"]
    p = next(p for p in got.json()["passes"] if p["name"] == "SENTINEL-2C")
    tr = c.get(f"/api/v1/watch/watched/track?id=60989&at={p['at']}&lat={TAURANGA[1]}&lon={TAURANGA[0]}")
    assert tr.status_code == 200 and tr.json()["track"]
    assert c.get("/api/v1/watch/watched/picture?set=other&t=x&lat=0&lon=0").status_code == 404
    assert c.get("/api/v1/watch/watched/picture?set=s2scene&t=nope&lat=0&lon=0").status_code == 404
