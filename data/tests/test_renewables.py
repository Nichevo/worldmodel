"""Global Renewables Watch: GeoPackage rows (Web Mercator points and polygons) into map dots and
yearly country totals."""

import math
import sqlite3
import struct

from worldmodel_data.connectors import renewables as rw

R = 6378137.0


def _merc(lon, lat):
    return lon / 180 * math.pi * R, R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def _gp(wkb: bytes) -> bytes:
    return b"GP" + bytes([0, 1]) + struct.pack("<i", 3857) + wkb  # no envelope


def _point(lon, lat):
    return _gp(struct.pack("<BIdd", 1, 1, *_merc(lon, lat)))


def _square(lon, lat, d=0.01):
    pts = [_merc(lon, lat), _merc(lon + d, lat), _merc(lon + d, lat + d), _merc(lon, lat + d), _merc(lon, lat)]
    return _gp(struct.pack("<BIII", 1, 3, 1, len(pts)) + b"".join(struct.pack("<dd", *p) for p in pts))


def _gpkg(path, table, kind, rows):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT, srs_id INTEGER)")
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT)")
    con.execute("INSERT INTO gpkg_contents VALUES (?, 'features', 3857)", (table,))
    con.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom')", (table,))
    extra = ", area REAL" if kind == "solar" else ""
    con.execute(f"CREATE TABLE {table} (fid INTEGER PRIMARY KEY, geom BLOB, construction_year REAL, construction_quarter REAL, "
                f"landcover_in_2018 TEXT, COUNTRY TEXT{extra})")
    for r in rows:
        con.execute(f"INSERT INTO {table} (geom, construction_year, construction_quarter, landcover_in_2018, COUNTRY{', area' if extra else ''}) "
                    f"VALUES ({', '.join('?' * len(r))})", r)
    con.commit()
    con.close()


def test_read_and_sum(tmp_path):
    _gpkg(tmp_path / "s.gpkg", "solar_all", "solar", [
        (_square(172.0, -43.5), 2017, 4, "landcover_130", "New Zealand", 120_000.0),
        (_square(173.0, -35.0), 2023, 2, "landcover_10", "New Zealand", 900_000.0)])
    _gpkg(tmp_path / "w.gpkg", "wind_all", "wind", [
        (_point(175.68, -40.37), 2019, 1, "landcover_130", "New Zealand"),
        (_point(175.681, -40.371), 2021, 3, "landcover_130", "New Zealand"),
        (_point(-100.0, 35.0), 2020, 2, "landcover_10", "United States")])
    solar, wind = rw.read_gpkg(tmp_path / "s.gpkg"), rw.read_gpkg(tmp_path / "w.gpkg")
    assert abs(solar[0]["lon"] - 172.005) < 1e-3 and abs(solar[0]["lat"] - (-43.495)) < 1e-3  # the square's middle
    assert solar[0]["was"] == "grassland" and wind[0]["year"] == 2019
    codes = {"New Zealand": "NZL", "United States": "USA"}.get
    rows = rw.geo_rows(solar, wind, codes)
    wind_rows = [r for r in rows if r[4]["kind"] == "wind"]
    assert len(wind_rows) == 2  # the two NZ turbines share a ~5 km square
    nz = next(r for r in wind_rows if r[5] == ["NZL"])
    assert nz[4]["turbines"] == 2 and nz[4]["first_year"] == 2019 and nz[4]["year"] == 2021
    assert next(r for r in rows if r[4]["kind"] == "solar")[4]["ha"] == 12.0
    y = {(c, i, yr): v for c, i, yr, v in rw.yearly(solar, wind, codes)}
    assert y[("NZL", "grw_solar_km2", 2017)] == 0.12 and y[("NZL", "grw_solar_km2", 2024)] == 1.02
    assert y[("NZL", "grw_wind_turbines", 2020)] == 1 and y[("NZL", "grw_wind_turbines", 2024)] == 2
    assert ("NZL", "grw_wind_turbines", 2018) not in y  # nothing standing yet
