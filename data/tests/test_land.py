"""Land, cities and trees (connectors/land.py and FAOSTAT's land use), on small synthetic
fixtures shaped like the real files."""

import json
from pathlib import Path

import duckdb
import pytest
from worldmodel_contract.land import LCDB_CLASSES, lcdb_level, nz_region
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.land import (
    hyde_txt,
    mollweide_to_lonlat,
    nzf_figures,
    nztm_to_lonlat,
)
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"
SOURCES = ("un_wpp", "geonames", "faostat", "hyde_land", "ghsl_ucdb", "gfw_treecover", "council_trees", "nz_lcdb", "nz_forestry")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    home = Paths(tmp_path_factory.mktemp("w") / "var")
    store = VintageStore(home)
    for source in SOURCES:
        CONNECTORS[source]().ingest(store, FIXTURES / source)
    result = build(home)
    return result, duckdb.connect(str(result.path), read_only=True)


def val(con, ent, ind, year, breakdown=""):
    r = con.execute("SELECT value FROM series WHERE entity_id = ? AND indicator_id = ? AND year(period_start) = ? AND breakdown = ?",
                    [ent, ind, year, breakdown]).fetchone()
    return r and r[0]


def test_projections_and_helpers():
    lon, lat = nztm_to_lonlat(1756000, 5920000)
    assert lon == pytest.approx(174.75, abs=0.01) and lat == pytest.approx(-36.853, abs=0.01)  # central Auckland
    assert mollweide_to_lonlat(0, 0) == (0.0, 0.0)
    lon, lat = mollweide_to_lonlat(13889000, -4362000)
    assert -40 < lat < -30 and 150 < lon < 180
    assert hyde_txt("region 1700AD 10000BC\n554 1.5 0\n") == [("554", 1700, 1.5), ("554", -10000, 0.0)]
    assert nz_region("Manawatū-Whanganui Region") == "NZ-MWT" and nz_region("Auckland Region") == "NZ-AUK"
    assert lcdb_level(71, 1) == "Forest" and lcdb_level(71, 2) == "Exotic forest" and len(LCDB_CLASSES) >= 33
    got = nzf_figures([["Year", "New planting (ha)", "Net stocked area (ha)"], ["2022", "40000", "1760000"]], "nefd_harvest")
    assert sorted(got) == [("nz_new_planting_ha", None, 2022, 40000.0), ("nz_plantation_ha", None, 2022, 1760000.0)]


def test_faostat_land_use_and_animals(built):
    _, con = built
    assert val(con, "NZL", "land_forest_ha", 2020) == 9_900_000
    assert val(con, "NZL", "land_forest_pct", 2020) == pytest.approx(9900 / 26300 * 100)
    assert val(con, "NZL", "land_pasture_ha", 2000) == 12_500_000
    assert val(con, "NZL", "livestock_sheep_head", 2023) == 24_000_000
    assert val(con, "NZL", "livestock_dairy_cows", 2023) == 4_800_000
    assert val(con, "NZL", "sa_kiwifruit", 2023) == 13_500
    assert val(con, "NZL", "fert_n_per_ha", 2022) == pytest.approx(666.7)
    assert val(con, "NZL", "sp_milk", 2023) == 21_500_000  # production still read as before


def test_faostat_every_crop_area(built):
    _, con = built
    assert val(con, "NZL", "crop_area_ha", 2023, "crop=kiwifruit") == 13_500
    assert val(con, "NZL", "crop_area_ha", 2023, "crop=wheat") == 40_000
    assert not con.execute("SELECT count(*) FROM series WHERE indicator_id = 'crop_area_ha' AND breakdown LIKE '%cereals%'").fetchone()[0]


def test_faostat_land_cover_shares(built):
    _, con = built
    total = 9000 + 30 + 14000 + 400 + 100 + 800 + 100 + 370  # coastal water left out; MODIS rows ignored
    assert val(con, "NZL", "lc_trees_pct", 1992) == pytest.approx(9030 / total * 100)
    assert val(con, "NZL", "lc_built_pct", 2022) == pytest.approx(140 / (9200 + 30 + 13600 + 450 + 140 + 810 + 90 + 380) * 100)
    assert con.execute("SELECT count(*) FROM indicators WHERE indicator_id LIKE 'lc_%_pct'").fetchone()[0] == 7


def test_hyde(built):
    _, con = built
    assert val(con, "NZL", "hyde_cropland_ha", 1700) == 1000
    assert val(con, "NZL", "hyde_cropland_ha", 1600) is None  # kept from 1700
    assert val(con, "NZL", "hyde_grazing_ha", 1800) == 200 * 100  # km² to ha


def test_ghsl_cities_and_outlines(built):
    _, con = built
    rows = {r[0]: (r[1], json.loads(r[2])) for r in con.execute(
        "SELECT feature_id, name, props FROM geo_features WHERE layer_id = 'urban_centres'").fetchall()}
    assert set(rows) == {"1", "2"}  # the centre in no known country is left out
    name, props = rows["1"]
    assert name == "Auckland" and props["pop"]["1975"] == 700000 and props["growth"] == pytest.approx(128.6, abs=0.1)
    w, s, e, n = con.execute("SELECT west, south, east, north FROM geo_features WHERE feature_id = '1'").fetchone()
    assert 174.5 < w < 174.7 and 174.8 < e < 175.0 and -37.1 < s < -36.9  # Mollweide turned back into degrees
    auckland = con.execute("SELECT city_id FROM cities WHERE name = 'Auckland'").fetchone()[0]
    got = dict(con.execute("SELECT year(period_start), value FROM city_series WHERE city_id = ? AND indicator_id = 'ghsl_population'",
                           [auckland]).fetchall())
    assert got[2025] == 1_600_000 and got[2030] == 1_700_000
    assert con.execute("SELECT status FROM city_series WHERE city_id = ? AND indicator_id = 'ghsl_population' "
                       "AND year(period_start) = 2030", [auckland]).fetchone()[0] == "P"
    dens = con.execute("SELECT value FROM city_series WHERE city_id = ? AND indicator_id = 'ghsl_density' AND year(period_start) = 2025",
                       [auckland]).fetchone()[0]
    assert dens == pytest.approx(1_600_000 / 330)


def test_tree_cover(built):
    _, con = built
    assert val(con, "NZL", "gfw_tree_cover_loss_ha", 2023) == 52000  # the 30% canopy row
    assert val(con, "NZL", "gfw_tree_cover_ha", 2010) == 10_100_000
    assert val(con, "BRA", "gfw_tree_cover_pct", 2000) == pytest.approx(520 / 851 * 100)
    trees = con.execute("SELECT name, props FROM geo_features WHERE layer_id = 'street_trees' ORDER BY feature_id").fetchall()
    # three in Auckland, one in Wellington (NZTM; a row without a place left out), one living tree in
    # Christchurch (Esri JSON; a removed one left out), two in New York, one in Melbourne
    assert len(trees) == 8
    props = [json.loads(p) for _, p in trees]
    assert [p["council"] for p in props].count("auckland") == 3
    assert {p.get("planted") for p in props if p["council"] == "auckland"} == {2000, 2010, None}
    assert [p["council"] for p in props].count("newyork") == 2
    assert next(p for p in props if p["council"] == "christchurch")["species"] == "Platanus orientalis"
    m = next(p for p in props if p["council"] == "melbourne")
    assert m["planted"] == 2008 and m["common"] == "Peppercorn Tree"
    countries = dict(con.execute("""SELECT json_extract_string(props, '$.council'), any_value(countries) FROM geo_features
                                    WHERE layer_id = 'street_trees' GROUP BY 1""").fetchall())
    assert countries["newyork"] == "USA" and countries["melbourne"] == "AUS" and countries["auckland"] == "NZL"
    w = next(p for p in props if p["council"] == "wellington")
    assert w["planted"] == 1995 and w["species"] == "Sophora microphylla"


def test_nz_land_cover(built):
    _, con = built
    assert val(con, "NZL", "nz_lcdb_ha", 2018, "class=71") == pytest.approx(100)
    assert val(con, "NZL", "nz_lcdb_ha", 2012, "class=40") == pytest.approx(200)
    assert val(con, "NZ-AUK", "nz_lcdb_ha", 2018, "class=69") == pytest.approx(400)
    assert val(con, "NZ-AUK", "nz_lcdb_ha", 2018, "class=1") is None  # the Canterbury polygon is outside the Auckland boundary
    assert val(con, "NZL", "nz_lcdb_change_ha", 2018, "change=40>1") == pytest.approx(100)
    changes = con.execute("SELECT props FROM geo_features WHERE layer_id = 'nz_land_change'").fetchall()
    assert len(changes) == 2


def test_nz_forestry(built):
    _, con = built
    assert val(con, "NZL", "nz_new_planting_ha", 2022) == 40000
    assert val(con, "NZL", "nz_harvest_area_ha", 2021) == 47000
    assert val(con, "NZL", "nz_plantation_ha", 2022) == 1_760_000
    assert val(con, "NZL", "nz_ets_forest_ha", 2022) == 410000


def test_council_trees_download(tmp_path, monkeypatch):
    """Each council read its own way; one that fails is skipped, the rest are kept."""
    import httpx
    from worldmodel_contract import land as contract_land
    from worldmodel_data.connectors import land as land_mod

    monkeypatch.setattr(land_mod, "_settings", lambda: {"council_trees_overseas": True})
    councils = {k: contract_land.COUNCILS[k] for k in ("auckland", "wellington", "christchurch", "newyork", "melbourne", "london")}
    # Auckland is saved by hand now (its open data has only notable trees); here it stands in for a "hub" council.
    councils["auckland"] = {**councils["auckland"], "how": "hub",
                            "url": "https://data-aucklandcouncil.opendata.arcgis.com/api/search/v1/collections/dataset/items?q=trees"}
    monkeypatch.setattr(land_mod, "COUNCILS", councils)
    seen = []

    def handler(request: httpx.Request):
        url = str(request.url)
        seen.append(url)
        if "aucklandcouncil" in url:
            return httpx.Response(200, json={"features": [
                {"properties": {"title": "Notable trees", "url": "https://x.arcgis.com/Notable/FeatureServer"}},
                {"properties": {"title": "Auckland Council Trees", "url": "https://x.arcgis.com/Trees/FeatureServer"}}]})
        if "x.arcgis.com/Trees/FeatureServer/0/query" in url:
            off = int(request.url.params["resultOffset"])
            feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [174.7, -36.8]}, "properties": {"OBJECTID": off + i}}
                     for i in range(3 if off == 0 else 0)]
            return httpx.Response(200, json={"type": "FeatureCollection", "features": feats, "properties": {"exceededTransferLimit": off == 0}})
        if "gis.wcc.govt.nz" in url:
            if request.url.params["f"] == "geojson":
                return httpx.Response(200, json={"error": {"code": 400, "message": "Invalid format"}})
            return httpx.Response(200, json={"features": [{"attributes": {"OBJECTID": 1}, "geometry": {"x": 174.78, "y": -41.29}}]})
        if "gis.ccc.govt.nz" in url:
            return httpx.Response(503)
        if "cityofnewyork" in url:
            assert request.url.params["$where"] == "status='Alive'"
            off = int(request.url.params["$offset"])
            return httpx.Response(200, json=[{"tree_id": "1", "spc_latin": "Acer", "latitude": "40.7", "longitude": "-73.9"}] if off == 0 else [])
        if "melbourne" in url:
            return httpx.Response(200, content=b"com_id,latitude,longitude\n1,-37.8,144.9\n2,-37.81,144.91\n")
        return httpx.Response(404)

    c = land_mod.CouncilTrees(client=httpx.Client(transport=httpx.MockTransport(handler)))
    c.pause_seconds = 0
    got = c.download(tmp_path, "2026-11")
    assert got == "auckland,melbourne,newyork,wellington"
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["auckland_000.geojson", "melbourne_000.csv", "newyork_000.csv", "wellington_000.json"]
    assert not any("Notable" in u for u in seen)
    assert len(land_mod.tree_records(tmp_path / "wellington_000.json")) == 1
    assert not any("london" in u for u in seen)  # saved by hand only


def test_ghsl_reads_2026_file_with_byte_order_marks(tmp_path):
    """The V1-1 file of late 2026 starts every column name and text value with a byte-order
    mark, and its exposure theme has POP/BUS columns that are not the city's totals."""
    import shutil
    import sqlite3

    from worldmodel_data.connectors.land import ghsl_centres

    p = tmp_path / "ucdb.gpkg"
    shutil.copy(FIXTURES / "ghsl_ucdb" / "GHS_UCDB_GLOBE_R2024A_V1_1.gpkg", p)
    con = sqlite3.connect(p)
    for (t,) in con.execute("SELECT table_name FROM gpkg_contents").fetchall():
        for (c,) in [(r[1],) for r in con.execute(f'PRAGMA table_info("{t}")').fetchall()]:
            if c not in ("fid", "geom"):
                con.execute(f'ALTER TABLE "{t}" RENAME COLUMN "{c}" TO "﻿{c}"')
        for c in ("GC_UCN_MAI_2025", "GC_CNT_GAD_2025", "GC_CNT_ISO_2025"):
            if c in [r[1].lstrip("﻿") for r in con.execute(f'PRAGMA table_info("{t}")')]:
                con.execute(f'UPDATE "{t}" SET "﻿{c}" = char(65279) || "﻿{c}"')
    con.execute('CREATE TABLE "GHS_UCDB_THEME_EXPOSURE_GLOBE_R2024A" (fid INTEGER, "﻿ID_UC_G0" REAL, "﻿EX_010_POP_1975" REAL)')
    con.execute('INSERT INTO "GHS_UCDB_THEME_EXPOSURE_GLOBE_R2024A" VALUES (1, 1, 5)')
    con.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier) VALUES "
                "('GHS_UCDB_THEME_EXPOSURE_GLOBE_R2024A', 'attributes', 'x')")
    con.commit()
    con.close()
    auckland = next(c for c in ghsl_centres(p) if c["id"] == "1")
    assert auckland["name"] == "Auckland" and auckland["pop"][1975] == 700000


def test_gfw_download_tries_the_yearly_folder_first(tmp_path, monkeypatch):
    """The old file address answers 404; since 2026 the file is at .../download/<year>/global.xlsx."""
    from worldmodel_data.connectors.base import ConnectorError
    from worldmodel_data.connectors.land import GFWTreeCover

    c = GFWTreeCover()
    asked = []

    def get(url, dest, **kw):
        asked.append(url)
        if len(asked) < 2:  # this year's folder is not there yet
            raise ConnectorError(f"GET {url} returned HTTP 404")
        dest.write_bytes(b"x")

    monkeypatch.setattr(c, "get", get)
    assert c.download(tmp_path, "2026").endswith("/global.xlsx") and "/download/20" in asked[1]
    assert (tmp_path / "global_country_stats.xlsx").exists() and "/download/" in asked[0]


def test_gfw_adds_up_countries_listed_in_several_rows():
    """GFW splits disputed areas off China, India and Pakistan under the same country name;
    the pieces are added up so each country has one value a year (they failed the build's
    uniqueness check when repeated)."""
    from worldmodel_data.connectors.land import gfw_rows

    table = [["country", "threshold", "area_ha", "extent_2000_ha", "extent_2010_ha", "tc_loss_ha_2001"],
             ["India", 30, 300, 30, 28, 5],
             ["India", 30, 100, 50, 49, 1],
             ["India", 50, 999, 999, 999, 999],  # another canopy threshold: left out
             ["Pakistan", 30, 80, 1, 1, None]]
    got = {(e, i, y): v for e, i, y, v in gfw_rows(table)}
    assert len(got) == len(gfw_rows(table))  # no repeats
    assert got[("IND", "gfw_tree_cover_loss_ha", 2001)] == 6
    assert got[("IND", "gfw_tree_cover_ha", 2000)] == 80
    assert got[("IND", "gfw_tree_cover_pct", 2010)] == pytest.approx(77 / 400 * 100)
    assert ("PAK", "gfw_tree_cover_loss_ha", 2001) not in got


def test_pop_grid_cells_add_up_by_square(tmp_path):
    """The population grid is added up into 1°, 0.25° and 0.1° squares, a band at a time;
    the sea (no data) counts as nobody and 0.1° squares under 1,000 people are left out."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    from worldmodel_data.connectors.land import pop_grid_cells

    px = 1 / 120  # 30 arc-seconds
    a = np.full((240, 360), -200, dtype="float32")  # 2° x 3° from 175°E, 35°S; all sea
    a[0:12, 0:12] = 10  # one 0.1° square of 1,440 people in the top left corner
    a[200, 300] = 50  # a village of 50 people
    path = tmp_path / "GHS_POP_E2025_GLOBE_R2023A_4326_30ss_V1_0.tif"
    with rasterio.open(path, "w", driver="GTiff", height=240, width=360, count=1, dtype="float32", nodata=-200,
                       crs="EPSG:4326", transform=from_origin(175, -35, px, px)) as dst:
        dst.write(a, 1)
    cells = pop_grid_cells(path)
    by = {r: [c for c in cells if c[0] == r] for r in (1, 2, 3)}
    assert sorted(c[3] for c in by[1]) == [50, 1440]
    assert sum(c[3] for c in by[2]) == 1490
    assert by[3] == [(3, 175.05, -35.05, 1440.0)]  # the village's 0.1° square is under 1,000
    assert (1, 175.5, -35.5, 1440.0) in by[1]


def _grid_tif(path, a, west, north, nodata=-1.0):
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(path, "w", driver="GTiff", height=a.shape[0], width=a.shape[1], count=1, dtype="float32",
                       nodata=nodata, crs="EPSG:4326", transform=from_origin(west, north, 1 / 12, 1 / 12)) as dst:
        dst.write(a.astype("float32"), 1)


def test_farm_grid_stages_crops_animals_and_tops(tmp_path):
    """MapSPAM crop files (in their zip, two coffees added up) and GLW density files (head per km², turned
    into head a square) become one-byte grids in 5° bands, with the top crop and top animal of each square."""
    import zipfile
    import zlib

    import numpy as np
    from worldmodel_contract.crops import ANIMALS, GRID_BAND, GRID_CROPS, GRID_W, grid_value

    from worldmodel_data.connectors.land import FarmGrid, grid_km2

    raw = tmp_path / "raw"
    raw.mkdir()
    # A 2° x 2° patch at 10°S, 50°W: maize everywhere, arabica + robusta coffee in one corner.
    maize = np.full((24, 24), 100.0)
    coff = np.zeros((24, 24)); coff[:2, :2] = 80
    rcof = np.zeros((24, 24)); rcof[:2, :2] = 70
    for name, a in (("MAIZ", maize), ("COFF", coff), ("RCOF", rcof)):
        _grid_tif(tmp_path / f"spam2020V2r2_global_A_{name}_TA.tif", a, -50, -10)
    _grid_tif(tmp_path / "spam2020V2r2_global_A_MAIZ_TI.tif", maize, -50, -10)  # irrigated only: not read
    with zipfile.ZipFile(raw / "spam2020V2r2_global_physical_area.geotiff.zip", "w") as z:
        for p in tmp_path.glob("spam*.tif"):
            z.write(p, f"spam2020V2r2_global_physical_area/{p.name}")
    # Animals over the whole world (the files are global): 5 cattle and 40 sheep a km² in the same patch.
    for code, dens in (("CTL", 5.0), ("SHP", 40.0)):
        a = np.full((2160, 4320), -3.4e38, dtype="float32")
        a[1200:1224, 1560:1584] = dens
        _grid_tif(raw / f"GLW4-2020.D-DA.{code}.tif", a, -180, 90, nodata=-3.4e38)

    con = duckdb.connect()
    FarmGrid().stage(con, raw, "2020", "v1")
    rows = con.execute("SELECT item, kind, unit, band, scale, total, grid FROM fg").fetchall()
    by = {(r[0], r[3]): r for r in rows}
    band = 1200 // GRID_BAND  # 10°S is row 1200
    assert {r[0] for r in rows} == {"maize", "coffee", "_all_crops", "_top_crop", "cattle", "sheep", "_all_animals", "_top_animal"}
    assert {r[3] for r in rows} == {band}  # empty bands are left out

    def cell(item, row, col):
        g = np.frombuffer(zlib.decompress(by[(item, band)][6]), dtype="uint8").reshape(GRID_BAND, GRID_W)
        return g[row - band * GRID_BAND, col]

    assert grid_value(cell("coffee", 1200, 1560)) == pytest.approx(150, rel=0.04)
    assert cell("coffee", 1210, 1570) == 0
    assert grid_value(cell("maize", 1210, 1570)) == pytest.approx(100, rel=0.04)
    assert GRID_CROPS[cell("_top_crop", 1200, 1560) - 1] == "coffee"
    assert GRID_CROPS[cell("_top_crop", 1210, 1570) - 1] == "maize"
    km2 = grid_km2()[1200]
    assert grid_value(cell("cattle", 1200, 1560)) == pytest.approx(5 * km2, rel=0.04)
    # 5 cattle (3.5 livestock units) beat 40 sheep (4 units)? No: sheep win here
    assert list(ANIMALS)[cell("_top_animal", 1200, 1560) - 1] == "sheep"
    assert by[("maize", band)][1:3] == ("crop", "ha") and by[("cattle", band)][2] == "head"
    assert by[("maize", band)][5] == pytest.approx(100 * 24 * 24)
    assert by[("coffee", band)][4] == pytest.approx(150 / grid_km2()[1200], rel=0.01)  # its busiest squares' density


@pytest.mark.parametrize("name", ["spam2010V2r0_global_A_{c}_A.tif", "spam2020_global_a_{c}.tiff",
                                  "spam2020V2r2_global_A_{c}_TA.TIF"])
def test_farm_grid_finds_crop_files_under_other_names(tmp_path, name):
    """Crop files are found whatever the release calls them (TA or A for all ways of farming, no part at
    all, .tiff, upper case), also in a zip inside the zip; parts of the area (_TI, _I) are still left out."""
    import io
    import zipfile

    import numpy as np

    from worldmodel_data.connectors.land import FarmGrid

    raw = tmp_path / "raw"
    raw.mkdir()
    _grid_tif(tmp_path / "w.tif", np.full((24, 24), 100.0), -50, -10)
    _grid_tif(tmp_path / "i.tif", np.full((24, 24), 30.0), -50, -10)
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.write(tmp_path / "w.tif", "tifs/" + name.format(c="WHEA"))
        z.write(tmp_path / "i.tif", "tifs/spam2020V2r2_global_A_WHEA_TI.tif")
        z.write(tmp_path / "i.tif", "tifs/spam2010V2r0_global_A_WHEA_I.tif")
    with zipfile.ZipFile(raw / "physical_area.zip", "w") as z:
        z.writestr("physical_area/geotiff.zip", inner.getvalue())
    con = duckdb.connect()
    FarmGrid().stage(con, raw, "2020", "v1")
    total = con.execute("SELECT max(total) FROM fg WHERE item = 'wheat'").fetchone()[0]
    assert total == pytest.approx(100 * 24 * 24)


def test_nz_land_cover_grid(built):
    """The LCDB drawn onto 200 m squares (table land_grids): the 1 km exotic forest square near Auckland is
    25 squares of class 71 in 2018 and of class 40 in 2012."""
    import zlib

    import numpy as np
    from worldmodel_contract import landuse as lu

    _, con = built
    years = [r[0] for r in con.execute("SELECT DISTINCT year FROM land_grids WHERE grid = 'nz_lcdb' ORDER BY 1").fetchall()]
    assert years == [2012, 2018]
    col, row = int((1756500 - lu.LCDB_X0) / lu.LCDB_CELL), int((lu.LCDB_Y1 - 5920500) / lu.LCDB_CELL)
    band = row // lu.LCDB_BAND_ROWS

    def grid(y):
        data = con.execute("SELECT data FROM land_grids WHERE grid = 'nz_lcdb' AND year = ? AND band = ?", [y, band]).fetchone()[0]
        return np.frombuffer(zlib.decompress(data), dtype=np.uint8).reshape(-1, lu.LCDB_WIDTH)

    g18, g12 = grid(2018), grid(2012)
    r = row - band * lu.LCDB_BAND_ROWS
    assert g18[r, col] == 71 and g12[r, col] == 40
    assert (g18 == 71).sum() == 25 and (g18 == 69).sum() == 100


def test_lcdb_reads_class_names(tmp_path):
    """LCDB v6 may give only Name_<year> columns: the class codes come from the names."""
    from worldmodel_contract.land import lcdb_code
    from worldmodel_data.connectors.land import _lcdb_year_cols

    assert _lcdb_year_cols(["LCDB_UID", "Name_2023", "Name_2018"]) == {1: 2023, 2: 2018}
    assert _lcdb_year_cols(["Class_2018", "Name_2018"]) == {0: 2018}
    assert lcdb_code("Manuka and/or Kanuka") == 52 and lcdb_code("Urban Parkland/Open Space") == 2
    assert lcdb_code("Built-up Area (settlement)") == 1 and lcdb_code(71) == 71 and lcdb_code("Cloud") is None


def test_farm_grid_keeps_older_years_apart(tmp_path):
    """SPAM 2010 and GLW 3 (2010, animals a square) beside the 2020 files: 2020 makes the map's grids, 2010 is
    kept as item@2010; the 2020 release in two zips (V2r2 and V2r0) is read once."""
    import zipfile

    import numpy as np

    from worldmodel_data.connectors.land import FarmGrid, glw_file, spam_file

    assert spam_file("spam2010V2r0_global_A_WHEA_A.tif") == ("whea", 2010)
    assert spam_file("spam2010V2r0_global_H_WHEA_A.tif") is None  # harvested area
    assert spam_file("spam2010V2r0_global_A_WHEA_I.tif") is None  # irrigated part
    assert spam_file("spam2010V2r0_global_A_ACOF_A.tif") == ("acof", 2010)
    assert glw_file("5_Ct_2010_Da.tif") == ("cattle", 2010, False)
    assert glw_file("GLW4-2015.D-DA.SHP.tif") == ("sheep", 2015, True)
    assert glw_file("5_Ct_2010_Aw.tif") is None

    raw = tmp_path / "raw"
    raw.mkdir()
    _grid_tif(tmp_path / "a.tif", np.full((24, 24), 100.0), -50, -10)
    _grid_tif(tmp_path / "b.tif", np.full((24, 24), 60.0), -50, -10)
    for zname, inner, src in (("spam2020V2r2_global_physical_area.geotiff.zip", "spam2020V2r2_global_A_WHEA_TA.tif", "a.tif"),
                              ("spam2020V2r0_global_physical_area.geotiff.zip", "spam2020V2r0_global_A_WHEA_TA.tif", "a.tif"),
                              ("spam2010v2r0_global_phys_area.geotiff.zip", "spam2010V2r0_global_A_WHEA_A.tif", "b.tif")):
        with zipfile.ZipFile(raw / zname, "w") as z:
            z.write(tmp_path / src, inner)
    a = np.full((2160, 4320), -3.4e38, dtype="float32")
    a[1200:1224, 1560:1584] = 50.0
    _grid_tif(raw / "5_Ct_2010_Da.tif", a, -180, 90, nodata=-3.4e38)
    a[1200:1224, 1560:1584] = 2.0
    _grid_tif(raw / "GLW4-2020.D-DA.CTL.tif", a, -180, 90, nodata=-3.4e38)

    con = duckdb.connect()
    FarmGrid().stage(con, raw, "2020", "v1")
    tot = dict(con.execute("SELECT item, max(total) FROM fg GROUP BY item").fetchall())
    assert tot["wheat"] == pytest.approx(100 * 576)  # once, not from both 2020 zips
    assert tot["wheat@2010"] == pytest.approx(60 * 576)
    assert "_all_crops@2010" in tot and "_top_crop" in tot and "_top_crop@2010" not in tot
    assert tot["cattle@2010"] == pytest.approx(50 * 576)  # GLW 3: animals a square, not per km²
    assert tot["cattle"] < 2 * 576 * 100  # GLW 4: per km², times about 85 km² a square


def test_farm_grid_reads_bare_names_from_the_zip_name(tmp_path):
    """SPAM 2000 style: files named by crop alone get their year and variable from the zip; a year on another
    grid is left out rather than stopping the load."""
    import zipfile

    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    from worldmodel_data.connectors.land import FarmGrid

    raw = tmp_path / "raw"
    raw.mkdir()
    _grid_tif(tmp_path / "a.tif", np.full((24, 24), 100.0), -50, -10)
    _grid_tif(tmp_path / "b.tif", np.full((24, 24), 40.0), -50, -10)
    with rasterio.open(tmp_path / "c.tif", "w", driver="GTiff", height=10, width=10, count=1, dtype="float32",
                       crs="EPSG:4326", transform=from_origin(-50, -10, 0.5, 0.5)) as dst:
        dst.write(np.ones((10, 10), dtype="float32"), 1)
    for zname, inner, src in (("spam2020V2r2_global_physical_area.geotiff.zip", "spam2020V2r2_global_A_WHEA_TA.tif", "a.tif"),
                              ("spam2000v3.0.7_global_physical-area.geotiff.zip", "geotiff/whea.tif", "b.tif"),
                              ("spam2000v3.0.7_global_harvested-area.geotiff.zip", "geotiff/whea.tif", "a.tif"),
                              ("spam2005v3r2_global_phys_area.geotiff.zip", "SPAM2005V3r2_global_A_TA_WHEA_A.tif", "c.tif")):
        with zipfile.ZipFile(raw / zname, "w") as z:
            z.write(tmp_path / src, inner)
    con = duckdb.connect()
    FarmGrid().stage(con, raw, "2020", "v1")
    tot = dict(con.execute("SELECT item, max(total) FROM fg GROUP BY item").fetchall())
    assert tot["wheat"] == pytest.approx(100 * 576)
    assert tot["wheat@2000"] == pytest.approx(40 * 576)  # the physical area zip, not the harvested one
    assert not any(k.endswith("@2005") for k in tot)  # half-degree grid: left out


def test_faostat_every_food_and_animal(built):
    _, con = built
    assert val(con, "NZL", "food_prod_t", 2024, "item=01352") == 667_792
    assert val(con, "CHN", "food_prod_t", 2024, "item=01352") == 2_153_480
    assert val(con, "NZL", "food_prod_t", 2023, "item=22211") == 1_400_000
    assert val(con, "NZL", "food_animals_head", 2024, "item=02122") == 23_583_001
    assert val(con, "NZL", "food_animals_head", 2024, "item=02151") == 24_574_000  # "1000 An"
    assert not val(con, "NZL", "food_prod_t", 2024, "item=0231")  # eggs as counts are left out
    assert not con.execute("SELECT count(*) FROM series WHERE indicator_id = 'food_prod_t' AND entity_id = 'world'").fetchone()[0]
