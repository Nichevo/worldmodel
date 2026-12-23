"""era5_monthly: ERA5 monthly means on half-degree squares (weather_grids rows), the plan of years to ask the
CDS for, and the drought index drawn onto the same squares; made-up files, no network."""

import calendar
import zipfile
import zlib
from datetime import date, datetime, timezone

import duckdb
import numpy as np
import pytest

from worldmodel_contract import weather_grid as WG
from worldmodel_data.connectors import pressures as PR
from worldmodel_data.connectors import weather_grid as W

h5py = pytest.importorskip("h5py")

LAT = np.array([-41.0, -41.5])
LON = np.array([174.5, 175.0, 175.5])


def nc(path, year: int, months: list[int], fields: dict) -> None:
    """A NetCDF-4 file like the CDS sends: valid_time in seconds since 1970, latitude, longitude, and each
    field(time, lat, lon) = fill(month)."""
    with h5py.File(path, "w") as f:
        f["latitude"] = LAT
        f["longitude"] = LON
        secs = [datetime(year, m, 1, tzinfo=timezone.utc).timestamp() for m in months]
        t = f.create_dataset("valid_time", data=np.array(secs, dtype="int64"))
        t.attrs["units"] = b"seconds since 1970-01-01"
        for name, fill in fields.items():
            a = np.zeros((len(months), len(LAT), len(LON)), dtype="float32")
            for i, m in enumerate(months):
                a[i] = fill(m)
            a[0, 0, 0] = np.nan
            f.create_dataset(name, data=a)


def zipped(raw, year, months, fields, now=False):
    tmp = raw / f"tmp_{year}.nc"
    nc(tmp, year, months, fields)
    with zipfile.ZipFile(raw / f"wg_{year}{'_now' if now else ''}.zip", "w") as z:
        z.write(tmp, "data_stream-moda_stepType-avgad.nc")
    tmp.unlink()


def value(rows, measure, year, month, lat, lon):
    r, c = WG.row_col(lat, lon)
    b = r // WG.BAND_ROWS
    for m, y, mo, band, _w, _h, _br, scale, blob in rows:
        if (m, y, mo, band) == (measure, year, month, b):
            g = np.frombuffer(zlib.decompress(blob), dtype="<i2").reshape(WG.BAND_ROWS, WG.WIDTH)
            v = g[r - b * WG.BAND_ROWS, c]
            return None if v == WG.NO_DATA else float(v) * scale
    return None


def test_months_become_squares_with_normals(tmp_path):
    raw, scratch = tmp_path / "raw", tmp_path / "s"
    raw.mkdir(), scratch.mkdir()
    for y in range(1991, 2012):  # 21 years of 1991-2020: enough for the normals
        zipped(raw, y, list(range(1, 13)), {"tp": lambda m, y=y: 0.002 + 0.001 * (y == 2000), "t2m": lambda m: 288.15})
    zipped(raw, 2026, [1, 2], {"tp": lambda m: 0.005, "t2m": lambda m: 290.15, "d2m": lambda m: 290.15, "si10": lambda m: 5.0}, now=True)
    zipped(raw, 2011, [1], {"tp": lambda m: 0.5}, now=True)  # an old year-so-far file: the whole year wins
    rows, found = W.grid_rows(raw, scratch, "era5_monthly")
    assert found["rain"] == set(range(1991, 2012)) | {2026}
    # rain is the daily mean in metres x days x 1000: 2 mm a day in January is 62 mm
    assert value(rows, "rain", 1995, 1, -41.0, 175.0) == pytest.approx(62)
    assert value(rows, "rain", 1995, 2, -41.0, 175.0) == pytest.approx(2 * calendar.monthrange(1995, 2)[1])
    assert value(rows, "rain", 2011, 1, -41.0, 175.0) == pytest.approx(62)
    assert value(rows, "temp", 2026, 2, -41.5, 175.5) == pytest.approx(17.0)
    assert value(rows, "humid", 2026, 1, -41.0, 175.0) == pytest.approx(100)  # dew point = temperature: saturated
    assert value(rows, "wind", 2026, 1, -41.0, 175.0) == pytest.approx(18.0)  # 5 m/s
    assert W.humidity(np.array([273.15]), np.array([283.15]))[0] == pytest.approx(50, abs=1)
    assert value(rows, "rain", 1995, 1, -41.0, 174.5) is None  # the gap stays a gap
    # the January normal: 20 years at 62 mm and 2000 at 93
    assert value(rows, "rain", WG.NORMAL_YEAR, 1, -41.0, 175.0) == pytest.approx((20 * 62 + 93) / 21, abs=0.5)
    assert value(rows, "temp", WG.NORMAL_YEAR, 7, -41.0, 175.0) == pytest.approx(15.0)
    assert not any(r[0] == "rain" and r[1] == WG.NORMAL_YEAR and r[3] == 0 for r in rows)  # empty bands left out


def test_no_normal_before_twenty_years(tmp_path):
    raw, scratch = tmp_path / "raw", tmp_path / "s"
    raw.mkdir(), scratch.mkdir()
    zipped(raw, 2020, list(range(1, 13)), {"tp": lambda m: 0.002})
    rows, _ = W.grid_rows(raw, scratch, "era5_monthly")
    assert rows and not any(r[1] == WG.NORMAL_YEAR for r in rows)


def test_plan_newest_first():
    got = W.plan(set(), 1991, date(2026, 12, 22), most=3)
    assert got[0] == (2026, False, list(range(1, 12)))
    assert got[1][:2] == (2025, True) and got[2][:2] == (2024, True)
    got = W.plan({(2025, True)}, 1991, date(2026, 12, 22), most=100)
    assert (2025, True, list(range(1, 13))) not in got and got[-1][0] == 1991
    # early January: last year is asked for to November only
    got = W.plan(set(), 2020, date(2027, 1, 3))
    assert got[0] == (2026, False, list(range(1, 12))) and (2025, True, list(range(1, 13))) in got
    assert W.inputs(2020, [1])["grid"] == ["0.5", "0.5"] and "total_precipitation" in W.inputs(2020, [1])["variable"]


def test_standard_grid_fast_path_and_rows():
    lat = 90 - np.arange(WG.HEIGHT) * 0.5
    lon = np.arange(WG.WIDTH) * 0.5 - 180  # ERA5 may start at 180°W
    a = np.tile(lon, (WG.HEIGHT, 1))
    g = W.standard(a, lat, lon)
    r, c = WG.row_col(-41, 175)
    assert g[r, c] == 175 and WG.centre(r, c) == (-41.0, 175.0)
    assert WG.row_col(-41.1, -185) == WG.row_col(-41, 175)


def test_drought_index_on_squares(tmp_path):
    raw, scratch = tmp_path / "raw", tmp_path / "s"
    raw.mkdir(), scratch.mkdir()
    with h5py.File(raw / "spei_2024.nc", "w") as f:
        f["lat"] = np.array([-41.0, -41.25, -41.5])
        f["lon"] = np.array([175.0, 175.25])
        t = f.create_dataset("time", data=np.arange(2, dtype="float64"))
        t.attrs["units"] = b"months since 2024-01-01"
        f.create_dataset("SPEI3", data=np.full((2, 3, 2), -1.5, dtype="float32"))
        f.create_dataset("SPEI12", data=np.full((2, 3, 2), 0.5, dtype="float32"))
    rows = PR.spei_grid_rows(raw, scratch)
    assert {(r[0], r[1], r[2]) for r in rows} == {("drought", 2024, 1), ("drought", 2024, 2)}
    assert value(rows, "drought", 2024, 2, -41.0, 175.0) == pytest.approx(-1.5)


def test_stage_writes_weather_grids(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    zipped(raw, 2020, [1, 2], {"tp": lambda m: 0.003})
    c = W.ERA5Monthly()
    con = duckdb.connect()
    c.stage(con, raw, "2026-12", "v1")
    assert con.execute("SELECT count(DISTINCT month) FROM wg WHERE measure = 'rain'").fetchone()[0] == 2
    assert "weather_grids" in c.history_queries


def test_request_asks_only_for_what_the_monthly_means_offer():
    from worldmodel_data.connectors.weather_grid import inputs
    v = inputs(2024, list(range(1, 13)))["variable"]
    assert "sunshine_duration" not in v
    assert set(v) == {"total_precipitation", "2m_temperature", "snowfall", "volumetric_soil_water_layer_1",
                      "10m_wind_speed", "2m_dewpoint_temperature"}


def test_a_rejected_job_says_why():
    import httpx
    import pytest
    from worldmodel_data.connectors.pressures import CDSError, cds_collect

    def answer(req: httpx.Request) -> httpx.Response:
        assert req.url.path.endswith("/jobs/j1/results")
        return httpx.Response(400, json={"title": "The job failed with: MultiAdaptorNoDataError",
                                         "traceback": "Traceback...\nNo data matching the request: sunshine_duration"})

    client = httpx.Client(transport=httpx.MockTransport(answer))
    with pytest.raises(CDSError, match="rejected: The job failed.*sunshine_duration"):
        cds_collect(client, "ds", {"jobID": "j1", "status": "rejected"}, "t", __import__("pathlib").Path("x.nc"))
