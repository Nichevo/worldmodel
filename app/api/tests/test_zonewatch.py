"""My zones: the list, migration from sat_places, timetables, and a check with fake picture services."""

from __future__ import annotations

import io
import re
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from PIL import Image

from worldmodel_api import zonewatch


class R:
    def __init__(self, status: int, body=None, content: bytes = b"") -> None:
        self.status_code, self._body, self.content, self.headers = status, body, content, {}

    def json(self):
        return self._body


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    monkeypatch.setattr(zonewatch, "_sync_places", lambda rows: None)
    return tmp_path


BOX = [176.80, -39.55, 176.90, -39.50]


def test_shapes_and_inside():
    g = zonewatch.box_shape(BOX)
    assert zonewatch.inside(176.85, -39.52, g)
    assert not zonewatch.inside(176.95, -39.52, g)
    c = zonewatch.circle(176.85, -39.52, 2)
    assert 12 < zonewatch.area_km2(c) < 12.7  # pi * 2^2
    with pytest.raises(ValueError):
        zonewatch.clean_geometry({"type": "Polygon", "coordinates": [[[0, 0], [1, 1]]]})
    mp = zonewatch.clean_geometry({"type": "MultiPolygon", "coordinates": [[[[0, 0], [1, 0], [1, 1]]], [[[2, 2], [3, 2], [3, 3]]]]})
    assert mp["type"] == "MultiPolygon" and mp["coordinates"][0][0][-1] == [0, 0]
    assert zonewatch.bbox(mp) == [0, 0, 3, 3]


def test_add_update_remove_and_places(home):
    s = {"sat_places": {"Port": [176.88, -39.5, 176.93, -39.46]}}
    got = zonewatch.zones(s)
    assert [z["name"] for z in got] == ["Port"] and got[0]["kind"] == "box"
    z = zonewatch.add({"name": "Orchards", "geometry": {"type": "Polygon", "coordinates": [[[176.8, -39.6], [176.9, -39.6], [176.85, -39.55]]]},
                       "group": "Farming", "every": "fortnightly"})
    assert z["kind"] == "shape" and z["every"] == "fortnightly" and z["checks"]["ai"] is False
    with pytest.raises(ValueError):
        zonewatch.add({"name": "Orchards", "bbox": BOX})
    with pytest.raises(ValueError):
        zonewatch.add({"name": "Too big", "bbox": [170, -45, 179, -35]})
    c = zonewatch.add({"name": "Round", "circle": {"lon": 176.85, "lat": -39.5, "km": 3}})
    assert c["kind"] == "circle"
    u = zonewatch.update(z["id"], {"name": "Orchards 2", "checks": {"ai": True}, "every": "monthly"})
    assert u["name"] == "Orchards 2" and u["checks"]["ai"] and u["every"] == "monthly"
    assert zonewatch.remove(c["id"]) and not zonewatch.remove(c["id"])
    assert len(zonewatch.zones(s)) == 2


def test_next_check_weekly_on_its_day():
    z = {"every": "weekly", "day": "mon"}
    t = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)  # a Tuesday
    nxt = zonewatch.next_check(z, {"checked": t.isoformat()})
    assert nxt.weekday() == 0 and nxt > t + timedelta(days=4)
    assert zonewatch.next_check({"every": "monthly"}, {"checked": t.isoformat()}) == t + timedelta(days=30)
    assert zonewatch.next_check({"every": "daily"}, {}, now=t) == t


def test_patches_join_cells_and_size():
    c = np.zeros((20, 20), dtype=np.uint8)
    c[2:6, 2:6] = 1      # 16 cells
    c[10, 10] = 1        # a lone cell: too small
    c[12:14, 15:19] = 3  # 8 cells of new water
    got = zonewatch.patches(c, px_ha=0.25)
    assert [(p["kind"], p["px"]) for p in got] == [(1, 16), (3, 8)]
    assert got[0]["ha"] == 4.0


def _npy(a) -> bytes:
    buf = io.BytesIO()
    np.save(buf, a)
    return buf.getvalue()


def _jpg(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (90, 120, 60)).save(buf, "JPEG")
    return buf.getvalue()


def _fake(stage: dict):
    """Picture search and picture service stand-ins: stage["bare"] makes a block of the zone bare."""
    def post(url, body):
        assert "stac" in url
        coll = body["collections"][0]
        d0 = body["datetime"].split("/")[0][:10]
        if coll == "sentinel-1-rtc":
            return R(200, {"features": [{"id": "S1X", "bbox": [170, -45, 180, -35], "properties": {"datetime": d0 + "T07:00:00Z"}}]})
        return R(200, {"features": [{"id": f"S2_{d0}", "bbox": [170, -45, 180, -35],
                                     "properties": {"datetime": d0 + "T22:00:00Z", "eo:cloud_cover": 3, "s2:processing_baseline": "05.11"}}]})

    def get(url):
        m = re.search(r"/(\d+)x(\d+)\.(npy|jpg)", url)
        w, h, fmt = int(m.group(1)), int(m.group(2)), m.group(3)
        if fmt == "jpg":
            return R(200, content=_jpg(w, h))
        assert "expression=" in url and "-2000" in url  # the 1000 offset of newer pictures is taken off
        a = np.zeros((5, h, w))
        a[0] = 0.7   # green everywhere
        a[1] = -0.5
        a[3] = 4 if not stage.get("cloudy") else 9
        a[4] = 255
        if stage.get("bare") and "S2_20" in url and stage["bare"] in url:
            a[0, h // 4:h // 2, w // 4:w // 2] = 0.05
        return R(200, content=_npy(a))

    return get, post


def test_check_zone_keeps_pictures_and_finds_a_patch(home, monkeypatch):
    monkeypatch.setattr(zonewatch, "_finds_inside", lambda z, since, rows=None: [{"kind": "quake", "text": "Earthquake M3.4", "when": "2026-12-09"}])
    z = zonewatch.add({"name": "Orchards", "bbox": BOX})
    stage: dict = {}
    get, post = _fake(stage)
    t1 = datetime(2026, 12, 1, 6, tzinfo=UTC)
    c1 = zonewatch.check_zone(z, get, post, now=t1, settings={})
    assert not c1["cloudy"] and c1["shares"]["green"] == 1.0
    assert c1["summary"].startswith("First picture kept")
    d1 = zonewatch.zone_dir(z) / "2026-12-01"
    for f in ("after.jpg", "plant-health-after.jpg", "grid.npz", "check.json", "report.html", "figures.csv"):
        assert (d1 / f).is_file(), f
    # A week later, part of the zone has gone bare; last year it was green, so it is not the season.
    t2 = t1 + timedelta(days=7)
    stage["bare"] = "S2_2026-11-02"  # the search starts the day after the last picture (1 Nov)
    c2 = zonewatch.check_zone(z, get, post, now=t2, settings={})
    assert c2["patches"] and c2["patches"][0]["kind"] == "green_to_bare"
    assert c2["patches"][0]["confidence"] == "high"
    assert c2["summary"].startswith("Possible") and "green to bare" in c2["summary"]
    assert c2["shares"]["bare"] > 0 and c2["shares_before"]["bare"] == 0
    d2 = zonewatch.zone_dir(z) / "2026-12-08"
    assert (d2 / "before.jpg").is_file() and (d2 / "changes.png").is_file() and (d2 / "changes.geojson").is_file()
    assert "Earthquake M3.4" in (d2 / "report.html").read_text(encoding="utf-8")
    assert [c["day"] for c in zonewatch.checks(z)] == ["2026-12-08", "2026-12-01"]
    f = zonewatch.finds()
    assert f and f[0]["watch"] == "zone" and f[0]["confidence"] == "high"


def test_cloudy_checks_add_radar(home):
    z = zonewatch.add({"name": "West Coast", "bbox": BOX})
    stage = {"cloudy": True}
    get, post = _fake(stage)
    t = datetime(2026, 12, 1, 6, tzinfo=UTC)
    for i in range(3):
        c = zonewatch.check_zone(z, get, post, now=t + timedelta(days=7 * i), settings={})
    assert c["cloudy"] and c["files"].get("radar") == "radar.jpg"
    assert "radar picture" in c["summary"]


def test_import_geojson_and_kml():
    gj = '{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"name":"A"},"geometry":{"type":"Polygon","coordinates":[[[1,1],[2,1],[2,2],[1,1]]]}}]}'
    assert zonewatch.parse_import(gj)[0]["name"] == "A"
    kml = ('<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><name>B</name><Polygon><outerBoundaryIs><LinearRing>'
           '<coordinates>1,1,0 2,1,0 2,2,0 1,1,0</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Document></kml>')
    got = zonewatch.parse_import(kml)
    assert got[0]["name"] == "B" and got[0]["geometry"]["coordinates"][0][1] == [2.0, 1.0]
