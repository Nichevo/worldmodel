"""Borders of the time (CShapes) and the monthly sea ice outlines (NSIDC), from small hand-made fixtures."""

import json
import zipfile
from datetime import date
from pathlib import Path

import duckdb
import pytest
import shapefile
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.borders_then import border_rows, gw_entity, read_geojson
from worldmodel_data.connectors.sea_ice_map import _ray, ice_rows, months_between, to_lonlat
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"


def _zip(path: Path, kind: str, parts: list[list[list[tuple[float, float]]]]) -> Path:
    """A zipped shapefile in polar metres, as NSIDC puts them out."""
    base = path.parent / "_shp"
    w = shapefile.Writer(str(base), shapeType=shapefile.POLYGON if kind == "poly" else shapefile.POLYLINE)
    w.field("id", "N")
    for i, p in enumerate(parts):
        (w.poly if kind == "poly" else w.line)(p)
        w.record(i)
    w.close()
    with zipfile.ZipFile(path, "w") as z:
        for ext in ("shp", "shx", "dbf"):
            z.write(f"{base}.{ext}", f"{path.stem}.{ext}")
            Path(f"{base}.{ext}").unlink()
    return path


def _square(r: float) -> list[tuple[float, float]]:
    return [(-r, -r), (-r, r), (r, r), (r, -r), (-r, -r)]  # around the pole, clockwise as shapefiles want


@pytest.fixture(scope="module")
def ice_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("ice")
    _zip(d / "extent_N_202409_polygon_v4.0.zip", "poly", [[_square(1_500_000)]])
    _zip(d / "extent_S_202409_polygon_v4.0.zip", "poly", [[_square(3_000_000), list(reversed(_square(1_500_000)))]])
    _zip(d / "median_extent_N_09_1981-2010_polyline_v4.0.zip", "line", [[[(-2e6, -2e6), (-2e6, 2e6), (2e6, 2e6), (2e6, -2e6)]]])
    return d


@pytest.fixture(scope="module")
def built(tmp_path_factory, ice_dir):
    home = Paths(tmp_path_factory.mktemp("w") / "var")
    store = VintageStore(home)
    for source, folder in (("un_wpp", FIXTURES / "un_wpp"), ("cshapes", FIXTURES / "cshapes"), ("nsidc_ice_edges", ice_dir)):
        CONNECTORS[source]().ingest(store, folder)
    result = build(home)
    return duckdb.connect(str(result.path), read_only=True)


def test_gw_codes_follow_the_date():
    assert gw_entity(365, date(1960, 1, 1)) == "SUN" and gw_entity(365, date(1991, 12, 26)) == "RUS"
    assert gw_entity(678, date(1980, 1, 1)) == "YAR" and gw_entity(678, date(1990, 5, 22)) == "YEM"
    assert gw_entity(345, date(1950, 1, 1)) == "YUG" and gw_entity(681, date(1950, 1, 1)) is None


def test_border_rows():
    rows = {r[1]: r for r in border_rows(read_geojson(FIXTURES / "cshapes" / "CShapes-2.0.geojson"))}
    assert set(rows) == {"365-1945-08-27", "365-1991-12-21", "678-1945-01-01", "678-1990-05-22", "681-1945-01-01", "920-1945-01-01"}
    su = rows["365-1945-08-27"]
    assert su[4]["entity"] == "SUN" and su[4]["to"] == "1991-12-20" and su[5] == ["SUN"] and su[4]["cap"] == "Moscow"
    assert rows["365-1991-12-21"][4]["to"] == ""  # still in use at the end of 2019: open-ended
    assert rows["681-1945-01-01"][4]["entity"] == "" and rows["681-1945-01-01"][5] == []
    assert rows["920-1945-01-01"][6]["type"] == "MultiPolygon"


def test_projection_matches_nsidc_grid_corners():
    lon, lat = to_lonlat(-3850000, 5850000, "N")
    assert abs(lon - 168.35) < 0.01 and abs(lat - 30.98) < 0.01
    lon, lat = to_lonlat(-3950000, 4350000, "S")
    assert abs(lon + 42.24) < 0.01 and abs(lat + 39.23) < 0.01
    for h in "NS":
        assert abs(to_lonlat(*_ray(h, 120, 3e6), h)[0] - 120) < 1e-6


def test_ice_cut_into_quarters(ice_dir):
    rows = {r[1]: r for r in ice_rows(sorted(ice_dir.iterdir()))}
    assert set(rows) == {"N-202409", "S-202409", "N-09"}
    n = rows["N-202409"][6]
    assert n["type"] == "MultiPolygon" and len(n["coordinates"]) == 4
    for poly in n["coordinates"]:
        lons = [p[0] for p in poly[0]]
        assert max(lons) - min(lons) <= 90.001  # no piece crosses 180 or wraps
        assert max(p[1] for p in poly[0]) == 90.0  # it reaches the pole
    s = rows["S-202409"][6]
    assert all(min(p[1] for r in poly for p in r) > -80 for poly in s["coordinates"])  # a ring: the hole round the pole is not ice
    assert rows["S-202409"][4] == {"hemi": "S", "month": "2024-09"}
    edge = rows["N-09"][6]
    assert edge["type"] == "MultiLineString"
    assert all(abs(a[0] - b[0]) <= 180 for line in edge["coordinates"] for a, b in zip(line, line[1:]))


def test_months_between():
    assert months_between((1978, 11), (1979, 2)) == [(1978, 11), (1978, 12), (1979, 1), (1979, 2)]


def test_layers_in_warehouse(built):
    got = {r[0]: r[1] for r in built.execute("SELECT layer_id, count(*) FROM geo_features GROUP BY 1").fetchall()}
    assert got.get("borders_then") == 6 and got.get("sea_ice") == 2 and got.get("sea_ice_median") == 1
    props = json.loads(built.execute("SELECT props FROM geo_features WHERE feature_id = 'S-202409'").fetchone()[0])
    assert props["month"] == "2024-09"
