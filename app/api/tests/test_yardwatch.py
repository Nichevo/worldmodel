"""Shipyards: the yard list (typed + OpenStreetMap), the radar hull counter with fake picture
services, possible launches and deliveries, marks, new ships from the ship store, and Sectors."""

from __future__ import annotations

import io
import json
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest
from worldmodel_api import yardwatch as yw
from worldmodel_contract import shipyards as spec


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
    Image.new("RGB", (w, h), (40, 40, 40)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    monkeypatch.setattr(yw, "_country", lambda lon, lat: "NZL" if lon > 160 else "AUS" if lon > 110 else None)
    yw._YARDS.update(at=0.0, key=None, rows=[])
    return tmp_path


def _q(outlines):
    def q(sql, params=None):
        if "geo_features" in sql:
            return outlines
        return []
    return q


def _outline(fid, name, w, s, e, n, ha, countries=""):
    return {"feature_id": fid, "name": name, "props": json.dumps({"ha": ha, "osm": f"way/{fid[1:]}", "operator": "Op"}),
            "countries": countries, "west": w, "south": s, "east": e, "north": n}


def test_yards_merge_typed_and_osm(home):
    hhi = next(y for y in spec.typed() if y["id"] == "hhi_ulsan")
    outlines = [
        _outline("w1", "HHI", hhi["lon"] - 0.01, hhi["lat"] - 0.01, hhi["lon"] + 0.01, hhi["lat"] + 0.01, 400),   # the typed yard's ground
        _outline("w2", "Big Elsewhere", 10.0, 54.0, 10.02, 54.01, 80),                                            # big: watched
        _outline("w3", "Small Elsewhere", 11.0, 54.0, 11.002, 54.001, 5),                                         # small: not
        _outline("w4", "Small NZ", 174.70, -36.84, 174.702, -36.839, 3),                                          # small, but NZ
    ]
    got = {y["id"]: y for y in yw.yards(_q(outlines), {"shipyards_osm_min_ha": 50, "shipyards_osm_fetch": True})}
    assert got["hhi_ulsan"]["osm"] == "way/1" and got["hhi_ulsan"]["ha"] == 400
    assert got["hhi_ulsan"]["box"][0] < hhi["lon"] - 0.01  # the outline's box with a margin
    assert "osm_w2" in got and "osm_w3" not in got and "osm_w4" in got
    assert got["osm_w4"]["country"] == "NZL"
    assert len([y for y in got.values() if y["typed"]]) == len(spec.typed())


def _scene_grid(size, ships):
    """Water (dark) on the bottom half, land (mid) on top, bright hulls at the given cells."""
    w, h = size
    a = np.full((h, w), 0.1, dtype="float32")
    a[h // 2:, :] = 0.01
    for x, y, length in ships:
        a[y:y + 2, x:x + length] = 0.8
    return a


def test_hulls_and_compare():
    b = spec.square(129.4, 35.5, 2)
    size = yw.grid_size(b)
    counts = {"dark": np.zeros((size[1], size[0]), dtype="uint16"), "n": 0}
    for _ in range(3):
        yw._add_scene(counts, _scene_grid(size, []))
    water = yw.water_mask(counts)
    vv = _scene_grid(size, [(20, size[1] - 20, 15), (100, size[1] - 30, 3), (60, 10, 20)])  # 150 m afloat, 30 m afloat, one on land
    found = yw.hulls(vv, water, b)
    assert len(found) == 1 and 120 <= found[0]["m"] <= 200
    new, gone = yw.compare([], found)
    assert new == found and gone == []
    new, gone = yw.compare(found, [])
    assert gone == found


def _services(size_of, scenes, ships_by_item):
    def post(url, body):
        if body["collections"] == ["sentinel-1-rtc"]:
            return R(200, {"features": [{"id": s, "bbox": [-180, -90, 180, 90], "properties": {"datetime": f"{d}T10:00:00Z"}} for s, d in scenes]})
        return R(200, {"features": []})

    def get(url):
        item = url.split("item=")[1].split("&")[0]
        px = url.split("/")[-1].split("?")[0].split(".")[0]
        w, h = (int(v) for v in px.split("x"))
        if ".npy" in url:
            return R(200, content=_npy(_scene_grid((w, h), ships_by_item.get(item, []))))
        return R(200, content=_jpg(w, h))
    return get, post


def test_check_and_record_finds_a_launch(home):
    y = {"id": "testyard", "name": "Test yard", "country": "KOR", "lon": 129.4, "lat": 35.5, "box": spec.square(129.4, 35.5, 2), "typed": True}
    size = yw.grid_size(y["box"])
    scenes = [("S3", "2026-11-20"), ("S2", "2026-11-08"), ("S1", "2026-10-27")]
    get, post = _services(size, scenes, {"S3": [(20, size[1] - 20, 15)]})
    now = datetime(2026, 11, 21, tzinfo=UTC)
    c = yw.check_yard(y, now, get, post)
    assert c["mask_ready"] and c["water_scenes"] == 3 and len(c["hulls"]) == 1
    st = yw.record(y, {}, c, now)
    assert st["checks"][-1]["hulls"] == 1 and not st.get("events")  # nothing to compare with yet
    # a month later: a second hull afloat
    scenes2 = [("S4", "2026-12-20")] + scenes
    get, post = _services(size, scenes2, {"S4": [(20, size[1] - 20, 15), (120, size[1] - 40, 20)]})
    later = now + timedelta(days=30)
    c2 = yw.check_yard(y, later, get, post)
    st = yw.record(y, st, c2, later)
    assert st["checks"][-1]["new"] == 1 and st["checks"][-1]["gone"] == 0
    ev = st["events"][-1]
    assert ev["kind"] == "in" and "Possible new hull" in ev["what"]
    assert (home / "yards" / "testyard" / "2026-12-20" / "radar.jpg").is_file()
    yw._keep("testyard", st)
    out = yw.mark("testyard", ev["id"], "right")
    assert out["hit_rate"] == {"right": 1, "wrong": 0}
    with pytest.raises(ValueError):
        yw.mark("testyard", ev["id"], "maybe")
    assert yw.file_of("testyard", "2026-12-20", "radar.jpg").is_file()
    with pytest.raises(KeyError):
        yw.file_of("testyard", "2026-12-20", "../yards.json")


def test_run_once_uses_due_and_notes_failures(home):
    s = {"shipyards_watch": True, "shipyards_every": "monthly", "shipyards_new_ships": False, "shipyards_osm_fetch": False}
    seen = []

    def check(y, now):
        seen.append(y["id"])
        raise RuntimeError("no radar picture")
    done = yw.run_once(None, s, datetime(2026, 12, 1, tzinfo=UTC), check=check)
    assert done["failed"] == yw.PER_RUN_CHECKS and len(seen) == yw.PER_RUN_CHECKS
    st = yw.registry()["yards"][seen[0]]
    assert "no radar picture" in st["error"]
    assert not yw.due(st, s, datetime(2026, 12, 5, tzinfo=UTC)) and yw.due(st, s, datetime(2027, 1, 2, tzinfo=UTC))
    assert yw.run_once(None, {**s, "shipyards_watch": False})["checked"] == 0


class FakeStore:
    def __init__(self, rows, details):
        self._rows, self.details, self.names, self.kinds = rows, details, {}, {}

    def _query(self, start, end, sql, params):
        return self._rows


def test_new_ships_first_seen_in_yard():
    now = datetime(2026, 12, 21, tzinfo=UTC).timestamp()
    boxes = {"a": [129.3, 35.4, 129.5, 35.6]}
    store = FakeStore([(1, now - 86400 * 5, 129.4, 35.5), (2, now - 86400 * 5, 129.4, 35.5)],
                      {1: {"first_seen": now - 86400 * 5, "name": "NEW ONE"}, 2: {"first_seen": now - 86400 * 400}})
    got = yw.new_ships(boxes, now, store)
    assert [s["name"] for s in got["a"]] == ["NEW ONE"]


def test_sector_tables(home):
    def q(sql, params=None):
        if "FROM entities" in sql:
            return [{"entity_id": "CHN", "name": "China", "short_name": None}, {"entity_id": "KOR", "name": "Korea", "short_name": "South Korea"}]
        if "freq = 'A'" in sql:
            assert "en.type = 'country' OR s.entity_id = 'world'" in sql  # no regions or blocs in the lists
            return [{"i": spec.BUILT_GT, "e": "CHN", "y": 2025, "v": 41.6e6}, {"i": spec.BUILT_GT, "e": "KOR", "y": 2025, "v": 21.1e6},
                    {"i": spec.BUILT_GT, "e": "world", "y": 2025, "v": 77.3e6}, {"i": spec.BUILT_SHARE, "e": "CHN", "y": 2025, "v": 53.8}]
        if "freq = 'M'" in sql:
            assert "NOT is_aggregate" in sql
            return [{"e": "USA", "d": date(2026, 10, 1), "v": 118.0}] if params[0] == "ship_output_us" else []
        return []
    out = yw.sector(q)
    assert out["built"]["last"] == 2025 and [r["id"] for r in out["built"]["rows"]] == ["CHN", "KOR"]
    assert out["built"]["rows"][1]["name"] == "South Korea" and out["built"]["rows"][0]["share"] == 53.8
    us = next(m for m in out["monthly"] if m["id"] == "ship_output_us")
    assert us["series"][0]["points"] == [["2026-10", 118.0]]
    assert out["china_miit"][-1]["year"] >= 2025 and len(out["yards"]) == len(spec.typed())


def test_geojson_and_overview(home):
    s = {"shipyards_osm_fetch": False, "shipyards_every": "monthly"}
    g = yw.geojson(None)
    assert len(g["features"]) == len(spec.typed())
    f = next(x for x in g["features"] if x["properties"]["id"] == "devonport_nz")
    assert f["properties"]["colour"] == spec.colour("NZL")
    o = yw.overview(None, s)
    assert o["yards"][0]["typed"] and o["hit_rate"] == {"right": 0, "wrong": 0}
