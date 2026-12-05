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
from worldmodel_contract.crops import ANIMALS, GRID_BAND, GRID_CROPS, GRID_H, GRID_W, grid_code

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
    farm._meta.clear(); farm._bands.clear(); farm._tiles.clear()
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    farm._meta.clear(); farm._bands.clear(); farm._tiles.clear()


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
    hex_ = lambda c: tuple(int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    near_coffee = _tile_at(client, -20, -47, items="coffee,cattle,maize")
    # Coffee: 2000 ha against a busiest of 10/km2 beats cattle (400 head, busiest 5/km2) and maize
    assert hex_(farm.colour("coffee")) in _colours(near_coffee)
    near_maize = _tile_at(client, -30, -54, items="coffee,cattle,maize")
    assert _colours(near_maize) == {hex_(farm.colour("maize"))}
    only_cattle = _tile_at(client, -30, -54, items="cattle")
    assert _colours(only_cattle) == {hex_(ANIMALS["cattle"][1])}
    empty = _tile_at(client, 50, 10, items="coffee")
    assert not _colours(empty)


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
