"""The map's Weather by month layer: choices, tiles against the normal and a clicked square's round chart,
against a copy of the sample warehouse with small rain and temperature grids added around Wellington; and
the Open-Meteo stand-in for one square while the grids are not loaded."""

import io
import json
import math
import shutil
import zlib

import duckdb
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from worldmodel_contract import weather_grid as WG

from worldmodel_api import core, main, weather_grid
from worldmodel_api.warehouse import SAMPLE, Warehouse

WLG = (-41.0, 175.0)


def _bands(measure, year, month, cells, scale):
    g = np.full((WG.BANDS * WG.BAND_ROWS, WG.WIDTH), WG.NO_DATA, dtype="<i2")
    for (lat, lon), v in cells:
        r, c = WG.row_col(lat, lon)
        g[r, c] = round(v / scale)
    out = []
    for b in range(WG.BANDS):
        part = g[b * WG.BAND_ROWS:(b + 1) * WG.BAND_ROWS]
        if (part != WG.NO_DATA).any():
            out.append((measure, year, month, b, WG.WIDTH, WG.HEIGHT, WG.BAND_ROWS, scale, zlib.compress(part.tobytes()), "era5_monthly", "v1"))
    return out


def _clear():
    for cache in (weather_grid._meta, weather_grid._bands, weather_grid._tiles, weather_grid._squares):
        cache.clear()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    dry, wet = (-41.0, 175.0), (-41.0, 175.5)
    rows = []
    for m in range(1, 13):
        rows += _bands("rain", 0, m, [(dry, 60), (wet, 60)], 1.0)
        rows += _bands("rain", 2025, m, [(dry, 30 + m), (wet, 240)], 1.0)
        rows += _bands("temp", 0, m, [(dry, 12.0)], 0.1)
        rows += _bands("temp", 2025, m, [(dry, 14.0)], 0.1)
    con.executemany("INSERT INTO weather_grids VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)  # the sample has the table, empty
    con.close()
    core.warehouse = Warehouse(str(db))
    _clear()
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    _clear()


def _pixel(client, lat, lon, z=8, **params):
    n = 2 ** z
    fx = (lon + 180) / 360 * n
    lr = math.radians(lat)
    fy = (1 - math.log(math.tan(lr) + 1 / math.cos(lr)) / math.pi) / 2 * n
    r = client.get(f"/api/v1/weather-grid/tiles/{z}/{int(fx)}/{int(fy)}.png", params=params)
    assert r.status_code == 200, r.text
    img = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGBA"))
    return tuple(int(v) for v in img[int((fy % 1) * 256), int((fx % 1) * 256)])


def test_choices(client):
    got = client.get("/api/v1/weather-grid/choices").json()
    assert got["loaded"] is True
    rain = next(m for m in got["measures"] if m["id"] == "rain")
    assert rain["loaded"] and rain["first"] == 2025 and rain["last"] == "2025-12" and rain["normals"] is True
    assert not next(m for m in got["measures"] if m["id"] == "snow")["loaded"]
    assert rain["keys"]["normal"]["labels"][1] == "normal"


def test_tiles_dry_brown_wet_blue(client):
    dry = _pixel(client, *WLG, measure="rain", month="2025-01", show="normal")   # half the normal
    wet = _pixel(client, -41.0, 175.5, measure="rain", month="2025-01", show="normal")  # four times
    assert dry[3] > 0 and wet[3] > 0
    assert dry[0] > dry[2] and wet[2] > wet[0]
    sea = _pixel(client, -45.0, 170.0, measure="rain", month="2025-01", show="normal")
    assert sea[3] == 0  # nothing held there
    hot = _pixel(client, *WLG, measure="temp", month="2025-06", show="normal")  # 2 °C over normal: reddish
    assert hot[0] > hot[2]
    assert client.get("/api/v1/weather-grid/tiles/8/1/1.png", params={"measure": "snow", "month": "2025-01"}).status_code == 404


def test_square_round_chart(client):
    got = client.get("/api/v1/weather-grid/square", params={"lat": -41.1, "lon": 175.1, "measure": "rain"}).json()
    assert got["from"] == "grid" and (got["lat"], got["lon"]) == WLG
    assert got["years"]["2025"][:3] == [31, 32, 33]
    assert got["normal"] == [60] * 12
    t = client.get("/api/v1/weather-grid/square", params={"lat": -41, "lon": 175, "measure": "temp"}).json()
    assert t["years"]["2025"][0] == pytest.approx(14.0) and t["unit"] == "°C"


def test_square_from_open_meteo_when_not_loaded(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    days, rain, temp = [], [], []
    import datetime as dt
    d = dt.date(1991, 1, 1)
    while d <= dt.date(2025, 12, 31):
        days.append(d.isoformat())
        rain.append(2.0 if d.year != 2025 else 1.0)
        temp.append(10.0)
        d += dt.timedelta(days=1)
    asked = []

    class R:
        status_code = 200

        def json(self):
            return {"daily": {"time": days, "precipitation_sum": rain, "temperature_2m_mean": temp}}

    def get(url, params=None):
        asked.append(params)
        return R()

    months = weather_grid.om_square(-41.0, 175.0, get=get, today=dt.date(2026, 1, 5))
    assert months["2025-01"]["rain"] == 31.0 and months["1995-02"]["rain"] == 56.0
    out = weather_grid._from_monthly(months, "rain")
    assert out["normal"][0] == 62.0 and out["years"]["2025"][0] == 31.0
    # kept: the second ask is answered from disk
    weather_grid.om_square(-41.0, 175.0, get=get, today=dt.date(2026, 1, 6))
    assert len(asked) == 1
    kept = json.loads(next((tmp_path / "live" / "weather_squares").glob("*.json")).read_text())
    assert kept["lat"] == -41.0
