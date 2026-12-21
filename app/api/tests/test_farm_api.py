"""The map's Crops and animals layer: choices, tiles and a clicked square, against a copy of the sample
warehouse with small crop and animal grids added (coffee and cattle around 20°S 47°W, maize further south)."""

import io
import shutil
import zlib

import duckdb
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from worldmodel_contract.crops import GRID_BAND, GRID_CROPS, GRID_H, GRID_W, PICK_COLOURS, grid_code

from worldmodel_api import core, farm, main
from worldmodel_api.warehouse import SAMPLE, Warehouse


def _rc(lat, lon):
    return int((90 - lat) * 12), int((lon + 180) * 12)


def _rows(item, kind, unit, cells, scale, codes=False):
    g = np.zeros((GRID_H, GRID_W), dtype=np.uint8)
    for (lat0, lat1, lon0, lon1), v in cells:
        r0, c0 = _rc(lat1, lon0)
        r1, c1 = _rc(lat0, lon1)
        g[r0:r1, c0:c1] = v if codes else grid_code(v)
    out = []
    for b in range(GRID_H // GRID_BAND):
        part = g[b * GRID_BAND:(b + 1) * GRID_BAND]
        if part.any():
            out.append((item, kind, unit, b, GRID_W, GRID_H, GRID_BAND, scale, 1000.0, zlib.compress(part.tobytes()), "farm_grid", "v1"))
    return out


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    coffee_box, maize_box = (-21, -19, -48, -46), (-31, -29, -55, -53)
    rows = (_rows("coffee", "crop", "ha", [(coffee_box, 2000)], 10.0)
            + _rows("maize", "crop", "ha", [(coffee_box, 300), (maize_box, 4000)], 20.0)
            + _rows("cattle", "animal", "head", [(coffee_box, 400), (maize_box, 900)], 5.0)
            + _rows("_all_crops", "crop", "ha", [(coffee_box, 2300), (maize_box, 4000)], 20.0)
            + _rows("_top_crop", "crop", "code", [(coffee_box, GRID_CROPS.index("coffee") + 1), (maize_box, GRID_CROPS.index("maize") + 1)], 0, codes=True)
            + _rows("_all_animals", "animal", "lu", [(coffee_box, 280), (maize_box, 630)], 3.0)
            + _rows("_top_animal", "animal", "code", [(coffee_box, 1), (maize_box, 1)], 0, codes=True))
    con.executemany("INSERT INTO farm_grids VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.close()
    core.warehouse = Warehouse(str(db))
    farm._meta.clear(); farm._bands.clear(); farm._tiles.clear(); farm._views.clear()
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    farm._meta.clear(); farm._bands.clear(); farm._tiles.clear(); farm._views.clear()


def _tile_at(client, lat, lon, z=6, **params):
    import math
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    lr = math.radians(lat)
    y = int((1 - math.log(math.tan(lr) + 1 / math.cos(lr)) / math.pi) / 2 * n)
    r = client.get(f"/api/v1/farm/tiles/{z}/{x}/{y}.png", params=params)
    assert r.status_code == 200, r.text
    return Image.open(io.BytesIO(r.content)).convert("RGBA")


def _colours(img):
    a = np.asarray(img).reshape(-1, 4)
    return {tuple(int(v) for v in px[:3]) for px in a if px[3] > 0}


def test_choices_list_crops_and_animals(client):
    got = client.get("/api/v1/farm/choices").json()
    assert got["loaded"] is True
    assert [c["id"] for c in got["crops"]] == ["coffee", "maize"] or {c["id"] for c in got["crops"]} == {"coffee", "maize"}
    assert [a["id"] for a in got["animals"]] == ["cattle"]
    assert got["crops"][0]["colour"].startswith("#")


def test_pick_colours_each_square_by_the_strongest(client):
    """Picked items take the strong pick colours by the order picked, not their own colours."""
    hex_ = lambda c: tuple(int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    near_coffee = _tile_at(client, -20, -47, items="coffee,cattle,maize")
    # Coffee: 2000 ha against a busiest of 10/km2 beats cattle (400 head, busiest 5/km2) and maize
    assert hex_(PICK_COLOURS[0]) in _colours(near_coffee)
    near_maize = _tile_at(client, -30, -54, items="coffee,cattle,maize")
    assert _colours(near_maize) == {hex_(PICK_COLOURS[2])}
    only_cattle = _tile_at(client, -30, -54, items="cattle")
    assert _colours(only_cattle) == {hex_(PICK_COLOURS[0])}
    empty = _tile_at(client, 50, 10, items="coffee")
    assert not _colours(empty)


def test_eight_picks_allowed(client):
    eight = ",".join(["coffee", "maize", "cattle"] + [g for g in GRID_CROPS if g not in ("coffee", "maize")][:5])
    assert len(PICK_COLOURS) == 8
    assert client.get("/api/v1/farm/tiles/6/20/36.png", params={"items": eight}).status_code == 200


def test_view_sums_the_box(client):
    """Crops and animals in view: amounts and shares over the map's box; the coffee box alone, then both."""
    got = client.get("/api/v1/farm/view", params={"box": "-48,-21,-46,-19"}).json()
    assert got["loaded"] is True
    crops = {c["id"]: c for c in got["crops"]}
    # 2000 ha a square over 24 x 24 squares
    assert crops["coffee"]["amount"] == pytest.approx(2000 * 576, rel=0.08)
    assert crops["coffee"]["share"] == pytest.approx(2000 / 2300, rel=0.05)
    assert got["animals"][0]["id"] == "cattle" and got["animals"][0]["unit"] == "head"
    both = client.get("/api/v1/farm/view", params={"box": "-60,-35,-40,-15"}).json()
    assert {c["id"]: c for c in both["crops"]}["maize"]["amount"] > crops.get("maize", {"amount": 0})["amount"]
    wrap = client.get("/api/v1/farm/view", params={"box": "170,-50,-170,-30"}).json()  # across 180°
    assert wrap["crops"] == [] and wrap["animals"] == []
    assert client.get("/api/v1/farm/view", params={"box": "1,2,3"}).status_code == 422


def test_top_crop_and_animal_modes(client):
    hex_ = lambda c: tuple(int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    assert _colours(_tile_at(client, -30, -54, mode="crops")) == {hex_(farm.colour("maize"))}
    assert _colours(_tile_at(client, -20, -47, mode="crops")) == {hex_(farm.colour("coffee"))}
    assert _colours(_tile_at(client, -20, -47, mode="animals")) == {hex_(farm.colour("cattle"))}
    flat = _tile_at(client, -30, -54, mode="crops", shade="flat")
    assert set(np.asarray(flat)[..., 3].ravel().tolist()) <= {0, 216}


def test_square_lists_crops_and_animals(client):
    got = client.get("/api/v1/farm/square", params={"lat": -20.0, "lon": -47.0}).json()
    assert [c["id"] for c in got["crops"]] == ["coffee", "maize"]
    assert got["crops"][0]["amount"] == pytest.approx(2000, rel=0.08)
    assert got["crops"][0]["unit"] == "ha"
    assert got["animals"][0]["id"] == "cattle" and got["animals"][0]["unit"] == "head"
    assert 0 < got["farmed_share"] < 1
    sea = client.get("/api/v1/farm/square", params={"lat": -40.0, "lon": -20.0}).json()
    assert sea["crops"] == [] and sea["animals"] == []


def test_not_loaded_says_so(tmp_path, monkeypatch):
    core.warehouse = Warehouse(str(SAMPLE))
    farm._meta.clear()
    c = TestClient(main.app)
    got = c.get("/api/v1/farm/choices").json()
    assert got["loaded"] is False and "refresh" in got["note"]
    assert c.get("/api/v1/farm/tiles/3/1/1.png").status_code == 404


def test_over_time_counts_each_country_for_its_part_in_view(tmp_path, monkeypatch):
    """Brazil's yearly FAOSTAT coffee and cattle, counted in full for a view holding all of Brazil's coffee
    and cattle on the grids, and for its share of cattle for a view holding only the southern box."""
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    coffee_box, maize_box = (-21, -19, -48, -46), (-31, -29, -55, -53)
    rows = (_rows("coffee", "crop", "ha", [(coffee_box, 2000)], 10.0)
            + _rows("_all_crops", "crop", "ha", [(coffee_box, 2000), (maize_box, 4000)], 20.0)
            + _rows("cattle", "animal", "head", [(coffee_box, 400), (maize_box, 400)], 5.0)
            + _rows("cattle@2010", "animal", "head", [(coffee_box, 300), (maize_box, 300)], 5.0)
            + _rows("_all_animals@2010", "animal", "lu", [(coffee_box, 210), (maize_box, 210)], 5.0)
            + _rows("coffee@2017", "crop", "ha", [(coffee_box, 1500)], 10.0)
            + _rows("_all_crops@2017", "crop", "ha", [((-10, -5, 20, 25), 100)], 10.0))  # Africa only: Brazil not covered
    con.executemany("INSERT INTO farm_grids VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.execute("CREATE TABLE fao_extra AS SELECT * FROM series LIMIT 0")
    for y, cof, cat in ((2000, 2.0e6, 1.6e8), (2010, 2.2e6, 2.0e8), (2020, 1.8e6, 2.2e8)):
        con.execute("""INSERT INTO fao_extra (entity_id, indicator_id, period_start, freq, breakdown, variant, source_id, vintage, value)
                       VALUES ('BRA', 'crop_area_ha', make_date(?, 1, 1), 'A', 'crop=coffee', 'central', 'faostat', 'v', ?),
                              ('BRA', 'livestock_cattle_head', make_date(?, 1, 1), 'A', '', 'central', 'faostat', 'v', ?)""", [y, cof, y, cat])
    view_sql = con.execute("SELECT sql FROM duckdb_views() WHERE view_name = 'series'").fetchone()[0]
    con.execute("ALTER VIEW series RENAME TO series_base")
    con.execute("CREATE VIEW series AS SELECT * FROM series_base UNION ALL SELECT * FROM fao_extra")
    con.close()
    assert view_sql
    core.warehouse = Warehouse(str(db))
    for cache in (farm._meta, farm._bands, farm._tiles, farm._views, farm._times, farm._totals):
        cache.clear()
    try:
        c = TestClient(main.app)
        got = c.get("/api/v1/farm/over-time", params={"box": "-60,-35,-40,-15"}).json()
        assert got["years"] == [2000, 2010, 2020]
        coffee = next(r for r in got["crops"] if r["id"] == "coffee")
        assert coffee["values"] == [2000000, 2200000, 1800000]
        assert coffee["grid"] == {"2020": pytest.approx(2000 * 576, rel=0.08)}
        cattle = next(r for r in got["animals"] if r["id"] == "cattle")
        assert cattle["values"][-1] == pytest.approx(2.2e8, rel=0.01)
        assert set(cattle["grid"]) == {"2010", "2020"} and cattle["grid"]["2010"] < cattle["grid"]["2020"]
        assert got["grid_years"] == [2010, 2017, 2020]
        assert set(coffee["grid"]) == {"2020"}  # the 2017 grid has nothing in Brazil, so no 2017 coffee dot
        assert [a["id"] for a in c.get("/api/v1/farm/choices").json()["animals"]] == ["cattle"]  # cattle@2010 not offered
        assert got["countries"][0]["id"] == "BRA"
        south = c.get("/api/v1/farm/over-time", params={"box": "-56,-32,-52,-28"}).json()
        cattle = next(r for r in south["animals"] if r["id"] == "cattle")
        assert cattle["values"][-1] == pytest.approx(1.1e8, rel=0.02)  # half of Brazil's cattle on the grid
        assert not any(r["id"] == "coffee" for r in south["crops"])
    finally:
        core.warehouse = Warehouse(str(SAMPLE))
        for cache in (farm._meta, farm._bands, farm._tiles, farm._views, farm._times, farm._totals):
            cache.clear()


def test_view_reads_its_bands_in_one_query(client):
    """A view over every item asks the warehouse for its bands once, not once per item and band (the Satellite
    home page's event cards each read a view)."""
    asked = []

    def q(sql, params):
        asked.append(sql)
        return core.rows(sql, params)

    first = farm.view(q, "b1", -60, -35, -40, -15)
    grid_reads = [s for s in asked if "SELECT" in s and "grid FROM farm_grids" in s]
    assert len(grid_reads) == 1, grid_reads
    farm._views.clear()
    assert farm.view(q, "b1", -60, -35, -40, -15) == first  # read again from the kept bands
    assert len([s for s in asked if "grid FROM farm_grids" in s]) == 1
    assert {c["id"] for c in first["crops"]} >= {"coffee", "maize"}
