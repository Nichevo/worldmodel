"""Laser surveys (LINZ LiDAR): the catalogue, the sums on height grids, working out a place, map tiles and the routes,
with made-up heights in place of LINZ's files (no internet)."""

from __future__ import annotations

import math
import time

import numpy as np
import pytest

from worldmodel_api import lidar
from worldmodel_contract import lidar as L


class R:
    def __init__(self, status: int, body=None) -> None:
        self.status_code, self._body = status, body

    def json(self):
        return self._body


ITEMS = lidar.items  # the real one: home() swaps it
BOX = [176.10, -37.71, 176.13, -37.69]   # about 2.6 x 2.2 km near Tauranga


def _catalogue_get(url: str):
    """LINZ's store as two surveys of one place, each with bare ground and top surface, one square each."""
    if url == L.CATALOG:
        return R(200, {"links": [{"rel": "child", "href": f"./bay-of-plenty/{s}/{k}_1m/2193/collection.json"}
                                 for s in ("tauranga_2015", "tauranga_2025") for k in ("dem", "dsm")]
                                + [{"rel": "child", "href": "./new-zealand/new-zealand/dem_1m/2193/collection.json"}]})
    for s, start, end in (("tauranga_2015", "2015-02-01T00:00:00Z", "2015-03-01T00:00:00Z"), ("tauranga_2025", "2025-01-10T00:00:00Z", "2025-01-20T00:00:00Z")):
        for k in ("dem", "dsm"):
            base = f"{L.ROOT}bay-of-plenty/{s}/{k}_1m/2193/"
            if url == base + "collection.json":
                return R(200, {"title": f"Tauranga LiDAR 1m {k.upper()} ({s[-4:]})", "updated": "2026-01-01",
                               "extent": {"spatial": {"bbox": [[176.0, -37.8, 176.3, -37.6]]}, "temporal": {"interval": [[start, end]]}},
                               "providers": [{"name": "Tauranga City Council", "roles": ["licensor"]}, {"name": "AAM", "roles": ["producer"]}],
                               "links": [{"rel": "item", "href": "./BD37_10000_0101.json"}]})
            if url == base + "BD37_10000_0101.json":
                return R(200, {"assets": {"visual": {"href": "./BD37_10000_0101.tiff"}}, "bbox": [176.0, -37.8, 176.3, -37.6]})
            if url == base + "capture-area.geojson":
                return R(200, {"geometry": {"type": "Polygon", "coordinates": [[[176.0, -37.8], [176.3, -37.8], [176.3, -37.6], [176.0, -37.6], [176.0, -37.8]]]}})
    return R(404)


def _fake_read(urls, bounds, cell):
    """Hillside ground with a forest block; in 2025 the forest is cut, a slip has fallen 3 m and a building is up."""
    w = int(round((bounds[2] - bounds[0]) / cell))
    h = int(round((bounds[3] - bounds[1]) / cell))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    later = any("2025" in u for u in urls)
    dsm = any("/dsm_1m/" in u for u in urls)
    ground = 20 + xx * cell * 0.5                       # a 27° slope rising east
    if later:
        slip = (abs(yy - h * 0.3) < h * 0.08) & (abs(xx - w * 0.7) < w * 0.08)
        ground = np.where(slip, ground - 3, ground)
    if not dsm:
        return ground.astype(np.float32), 0
    top = ground.copy()
    forest = (yy < h / 2) & (xx < w / 2)
    if not later:
        top = np.where(forest, ground + 22 + (xx % 3), top)  # rough tree tops
    else:
        house = (abs(yy - h * 0.8) < 8 / cell) & (abs(xx - w * 0.2) < 8 / cell)
        top = np.where(house, ground + 6, top)               # a flat-topped building
    return top.astype(np.float32), 0


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    idx = lidar.read_index(_catalogue_get)
    monkeypatch.setitem(lidar._state, "index", idx)
    monkeypatch.setitem(lidar._state, "state", "done")
    real_items = lidar.items
    monkeypatch.setattr(lidar, "items", lambda sv, kind, get=None: real_items(sv, kind, _catalogue_get))
    monkeypatch.setattr(lidar, "_get", _catalogue_get)
    monkeypatch.setattr(lidar, "_jobs", {})
    monkeypatch.setattr(lidar, "_queue", [])
    return tmp_path


def test_contract_helpers():
    assert L.cell_m(1_000_000) == 1
    assert L.cell_m(150e6) == 5
    assert L.years_of("2018-12-30", "2020-10-08") == "2018-2020" and L.years_of("2023-09-10", "2023-11-12") == "2023"
    assert 2023.7 < L.mid_year("2023-09-10", "2023-11-12") < 2023.9
    assert L.patch_kind(True, 25) == "slip" and L.patch_kind(True, 3) == "dug" and L.patch_kind(False, 30) == "debris" and L.patch_kind(False, 2) == "filled"
    assert L.box_in_nz([178.0, -38.2, 178.2, -38.0]) and not L.box_in_nz([150, -34, 151, -33])
    assert L.key_ok("gisborne/gisborne_2023") and not L.key_ok("../etc") and not L.key_ok("a/../b")


def test_index_reads_surveys_and_leaves_out_national_mosaic(home):
    idx = lidar.index()
    assert set(idx["surveys"]) == {"bay-of-plenty/tauranga_2015", "bay-of-plenty/tauranga_2025"}
    sv = idx["surveys"]["bay-of-plenty/tauranga_2025"]
    assert sv["title"] == "Tauranga LiDAR (2025)" and sv["trees"] and sv["years"] == "2025" and sv["who"] == ["Tauranga City Council"]
    assert [s["key"] for s in lidar.surveys_over(BOX)] == ["bay-of-plenty/tauranga_2015", "bay-of-plenty/tauranga_2025"]
    assert lidar.files_over(sv, "dem", BOX) == [f"{L.ROOT}bay-of-plenty/tauranga_2025/dem_1m/2193/BD37_10000_0101.tiff"]


def test_sums_on_grids():
    cell = 2.0
    dem = np.tile(np.arange(100, dtype=np.float32) * cell * 0.5, (80, 1))
    assert abs(float(np.median(lidar.slope_deg(dem, cell))) - math.degrees(math.atan(0.5))) < 0.5
    hs = lidar.hillshade(dem, cell)
    assert hs.dtype == np.uint8 and hs.shape == dem.shape
    chm = np.zeros_like(dem)
    chm[10:20, 10:20] = 6.0                                     # flat top: a building
    rng = np.random.default_rng(1)
    chm[40:70, 40:90] = 15 + rng.uniform(-4, 4, (30, 50))       # rough top: trees
    bld = lidar.buildings_mask(chm, cell)
    assert bld[12:18, 12:18].all() and bld[40:70, 40:90].mean() < 0.2
    mask = np.ones(dem.shape, bool)
    f = lidar.survey_figures(dem, chm, mask, cell, bld)
    assert f["cover"] == 1.0 and f["buildings"]["count"] == 1 and 0.15 < f["trees_share"] < 0.22
    assert sum(f["bands"].values()) + bld.mean() == pytest.approx(1.0, abs=0.01)
    assert lidar.box_mean(np.ones((5, 5)), 1).tolist() == np.ones((5, 5)).tolist()


def test_pair_figures_find_slip_cut_trees_and_offset():
    cell = 2.0
    h, w = 120, 120
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    g0 = 50 + xx * cell * 0.3
    g1 = g0 + 0.8                                                 # the whole area reads 0.8 m higher (datum or quake)
    slip = (yy > 20) & (yy < 50) & (xx > 60) & (xx < 100)
    g1 = np.where(slip, g1 - 4, g1)
    c0 = np.where((yy > 70) & (xx < 60), 20.0, 0.0).astype(np.float32)
    c1 = np.zeros_like(c0)
    a = {"dem": g0.astype(np.float32), "chm": c0, "bld": np.zeros((h, w), bool)}
    b = {"dem": g1.astype(np.float32), "chm": c1, "bld": np.zeros((h, w), bool)}
    figs, patches, grids = lidar.pair_figures(a, b, np.ones((h, w), bool), cell, 10.0)
    assert figs["offset_m"] == pytest.approx(0.8, abs=0.05) and "moved" in figs
    assert figs["trees_lost_ha"] == pytest.approx(50 * 60 * 4 / 10000, rel=0.05) and figs["trees_new_ha"] == 0
    kinds = {p["kind"] for p in patches}
    assert "slip" in kinds and "trees_cut" in kinds
    slip_p = next(p for p in patches if p["kind"] == "slip")
    assert slip_p["ha"] == pytest.approx(29 * 39 * 4 / 10000, rel=0.1) and slip_p["depth_m"] == pytest.approx(4, abs=0.2)


def test_work_out_place_every_survey_and_changes(home):
    place = {"id": "t1", "name": "Test", "bbox": BOX}
    out = lidar.work_out(place, home / "zones" / "t1" / "lidar", "zone", read=_fake_read)
    assert [s["years"] for s in out["surveys"]] == ["2015", "2025"]
    first, last = out["surveys"]
    assert first["figures"]["trees_share"] > 0.15 and last["figures"]["trees_share"] < 0.01
    assert last["figures"]["buildings"]["count"] >= 1 and first["who"] == ["Tauranga City Council"]
    assert {"trees", "relief", "slope", "low", "buildings"} <= set(last["files"])
    (pair,) = out["pairs"]
    assert pair["figures"]["trees_lost_ha"] > 50 and pair["figures"]["fell_ha"] > 5
    assert any(p["kind"] == "slip" for p in pair["patches"])
    assert pair["figures"].get("buildings_new", 0) >= 1
    d = home / "zones" / "t1" / "lidar"
    assert (d / "lidar.json").is_file() and (d / "patches.geojson").is_file()
    assert (d / pair["files"]["trees_change"]).is_file() and (d / last["files"]["trees"]).is_file()
    # Read again: the kept heights are used, not the files.
    out2 = lidar.work_out(place, d, "zone", read=lambda *a: (_ for _ in ()).throw(AssertionError("read again")))
    assert len(out2["surveys"]) == 2 and out2["skipped"] == []


def test_needs_work_and_ready_places(home, monkeypatch):
    monkeypatch.setattr(L, "PLACES", (("tauranga", "Tauranga", *BOX),))
    assert lidar.needs_work("place", "tauranga")
    lidar.work_out({"id": "tauranga", "name": "Tauranga", "bbox": BOX}, lidar.places_dir() / "tauranga", "place", read=_fake_read)
    assert not lidar.needs_work("place", "tauranga")
    (p,) = lidar.places()
    assert p["state"] == "done" and p["years"] == ["2015", "2025"] and p["newest"]["years"] == "2025"
    r = lidar.result("place", "tauranga")
    assert r["state"] == "done" and r["in_nz"] and r["new_surveys"] == []
    assert lidar.file_path("place", "tauranga", "../../etc/passwd") is None
    assert lidar.file_path("place", "tauranga", r["surveys"][0]["files"]["relief"]) is not None


def test_coverage_here_and_regions(home):
    fc = lidar.coverage()
    assert len(fc["features"]) == 2 and fc["features"][0]["properties"]["year"] == 2015
    h = lidar.here(176.12, -37.70)
    assert [s["years"] for s in h["surveys"]] == ["2015", "2025"] and h["in_nz"]
    (reg,) = lidar.regions()
    assert reg["region"] == "bay-of-plenty" and reg["count"] == 2 and reg["first"] == "2015" and reg["last"] == "2025"


def _tile_of(lon, lat, z):
    n = 2 ** z
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)


def test_tiles(home):
    x, y = _tile_of(176.115, -37.70, 15)
    assert lidar.tile("trees", "newest", 11, x // 16, y // 16) is None       # too far out
    assert lidar.tile("trees", "../x", 15, x, y) is None
    assert lidar.pick(list(lidar.index()["surveys"].values()), "2016", True)[0]["years"] == "2015"
    for look in lidar.LOOKS:
        png = lidar.tile(look, "newest", 15, x, y, read=_fake_read)
        assert png is None or png[:4] == b"\x89PNG"
    assert lidar.tile("relief", "2015", 15, x, y, read=_fake_read)[:4] == b"\x89PNG"
    assert lidar.tile("ground_change", "newest", 15, x, y, read=_fake_read)[:4] == b"\x89PNG"
    x2, y2 = _tile_of(150.0, -34.0, 15)
    assert lidar.tile("trees", "newest", 15, x2, y2) is None                # outside New Zealand


def test_routes(home, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api.main import app

    monkeypatch.setattr(L, "PLACES", (("tauranga", "Tauranga", *BOX),))
    monkeypatch.setattr(lidar, "queue", lambda kind, pid: True)
    c = TestClient(app)
    s = c.get("/api/v1/lidar/status").json()
    assert s["surveys"] == 2 and s["with_trees"] == 2
    assert c.get("/api/v1/lidar/regions").json()["regions"][0]["count"] == 2
    assert c.get("/api/v1/lidar/here", params={"lon": 176.12, "lat": -37.70}).json()["surveys"]
    assert c.get("/api/v1/lidar/place/tauranga").json()["state"] == "none"
    assert c.post("/api/v1/lidar/place/tauranga/work").json()["started"]
    assert c.get("/api/v1/lidar/place/nowhere").status_code == 404
    assert c.get("/api/v1/lidar/place/tauranga/file", params={"name": "../x.png"}).status_code == 404
    r = c.get("/api/v1/lidar/tiles/trees/11/1/1.png")
    assert r.status_code == 200 and r.headers.get("x-tile-missing") == "1"


def test_a_surveys_list_is_read_once_however_many_tiles_ask(home, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setattr(lidar, "_items", {})
    asked = []

    def slow(url):
        asked.append(url)
        time.sleep(0.02)
        return _catalogue_get(url)

    sv = lidar.surveys_over(BOX)[-1]
    with ThreadPoolExecutor(8) as ex:
        got = list(ex.map(lambda _: ITEMS(sv, "dem", slow), range(8)))
    assert got[0] and all(g == got[0] for g in got) and len(asked) == len(set(asked))


def test_files_stay_open_between_tiles(monkeypatch):
    import rasterio

    class Src:
        closed = False

        def close(self):
            self.closed = True

    opened = []
    monkeypatch.setattr(rasterio, "open", lambda u: opened.append(u) or Src())
    h = lidar._Handles(most=2)
    a, b = h.take("a"), h.take("a")  # two tiles at once: one each
    h.give("a", a)
    h.give("a", b)
    assert h.take("a") is b and len(opened) == 2
    h.give("b", Src())
    h.give("c", Src())
    assert a.closed and len(h.idle) == 2
