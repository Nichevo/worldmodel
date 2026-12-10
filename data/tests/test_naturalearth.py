"""Natural Earth extras: names, peaks, lakes, ice, roads, ferries, disputed areas, parts of countries,
small islands and borders as a country draws them, staged from trimmed copies of the real files."""

import json
from pathlib import Path

import duckdb
import pytest
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS, naturalearth
from worldmodel_data.connectors.naturalearth import (Where, area_km2, label_point, line_km, rank_of, road_rank,
                                                     worldview_rows)
from worldmodel_data.vintage_store import VintageStore

FIXTURE = Path(__file__).parent / "fixtures" / "natural_earth"


def test_ranks_from_natural_earths_zoom_levels():
    assert rank_of({"min_zoom": 2}) == 1 and rank_of({"min_zoom": 4}) == 2 and rank_of({"min_zoom": 5.5}) == 3
    assert rank_of({"min_zoom": 7}) == 4
    assert rank_of({"SCALERANK": 1}) == 1 and rank_of({"scalerank": 9}) == 4  # no zoom level: from the scale rank
    assert road_rank({"type": "Major Highway", "scalerank": 3}) == 1
    assert road_rank({"type": "Road", "scalerank": 9}) == 3


def test_sizes():
    square = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}
    assert area_km2(square) == pytest.approx(111.32 ** 2, rel=0.01)  # a degree square at the equator
    assert line_km([[[0, 0], [1, 0]]]) == pytest.approx(111.32, rel=0.001)
    assert line_km([[[179.5, 0], [-179.5, 0]]]) == pytest.approx(111.32, rel=0.001)  # across the date line
    lp = label_point(square)
    assert 0 < lp[0] < 1 and 0 < lp[1] < 1


@pytest.fixture(scope="module")
def staged():
    con = duckdb.connect()
    c = CONNECTORS["natural_earth"]()
    orig = naturalearth.worldview_wanted
    naturalearth.worldview_wanted = lambda: "ind"
    try:
        c.stage(con, FIXTURE, "2026", "2026")
    finally:
        naturalearth.worldview_wanted = orig
    rows = con.execute("SELECT layer_id, feature_id, name, rank, props, countries, geojson FROM geo").fetchall()
    return [(lid, fid, name, rank, json.loads(p), c, json.loads(g)) for lid, fid, name, rank, p, c, g in rows]


def by(rows, layer):
    return [r for r in rows if r[0] == layer]


def test_every_layer_staged(staged):
    layers = {r[0] for r in staged}
    assert layers == {"ne_disputed", "ne_subunits", "ne_lat_lines", "ne_land_names", "ne_sea_names", "ne_peaks", "ne_lakes",
                      "ne_ice", "ne_reefs", "ne_playas", "ne_roads", "ne_ferries", "ne_islands", "ne_worldview"}


def test_names_and_peaks(staged):
    peaks = {r[2]: r for r in by(staged, "ne_peaks")}
    cook = peaks["Aoraki (Mount Cook)"]
    assert cook[4]["elevation"] == 3754 and cook[5] == "NZL" and cook[6]["type"] == "Point"
    assert cook[3] == 3  # shown from a country's zoom (by height; Natural Earth's own level is street zoom)
    seas = {r[2] for r in by(staged, "ne_sea_names")}
    assert {"Tasman Sea", "Cook Strait"} <= seas
    alps = next(r for r in by(staged, "ne_land_names") if r[2].startswith("Southern Alps"))  # with its Māori name
    assert alps[4]["kind"] == "range" and alps[5] == "NZL"


def test_lakes_and_ice(staged):
    lakes = {r[2]: r for r in by(staged, "ne_lakes")}
    taupo = lakes["Lake Taupo"]
    assert taupo[4]["kind"] == "lake" and 400 < taupo[4]["area_km2"] < 800 and taupo[5] == "NZL"  # about 616 km²
    ice = by(staged, "ne_ice")
    assert {r[4]["kind"] for r in ice} == {"glacier", "ice shelf"}
    ross = sum(r[4]["area_km2"] for r in ice if r[2] == "Ross Ice Shelf")  # in two pieces
    assert 400_000 < ross < 600_000  # about 480,000 km²


def test_disputed(staged):
    got = {r[2]: r for r in by(staged, "ne_disputed")}
    aksai = got["Aksai Chin"]
    assert aksai[4]["kind"] == "claim" and "Claimed by India" in aksai[4]["note"] and aksai[5].startswith("CHN")
    assert any(r[4].get("line") for r in got.values())  # disputed border lines too


def test_roads_and_ferries(staged):
    roads = by(staged, "ne_roads")
    assert roads and all(r[5] in ("NZL", "") for r in roads)
    assert sum(r[4]["length_km"] for r in roads) > 500
    assert all(r[3] in (1, 2, 3) for r in roads)


def test_parts_and_islands(staged):
    parts = {r[2] for r in by(staged, "ne_subunits")}
    assert {"North Island", "South Island", "Chatham Islands"} <= parts
    islands = by(staged, "ne_islands")
    assert islands and all(r[4]["iso3"] == "NZL" for r in islands if r[4]["iso3"])  # the nearest country


def test_worldview(staged):
    views = by(staged, "ne_worldview")
    assert {r[1] for r in views} >= {"coarse:NZL", "fine:NZL"}
    assert all(r[4]["view"] == "ind" for r in views)


def test_worldview_codes_follow_the_apps_own():
    feats = [{"type": "Feature", "properties": {"ADM0_A3": "KOS", "ISO_A3": "-99", "NAME": "Kosovo"},
              "geometry": {"type": "Polygon", "coordinates": [[[20, 42], [21, 42], [21, 43], [20, 43], [20, 42]]]}}]
    assert {r[1] for r in worldview_rows(feats, "usa")} == {"coarse:XKX", "fine:XKX"}


def test_nearest_country_for_a_small_island():
    w = Where(FIXTURE / "ne_50m_admin_0_countries.geojson")
    assert w.nearest(174.0, -41.5) == "NZL"       # on land
    assert w.nearest(-176.5, -44.0) == "NZL"      # the Chathams, 800 km out: the grid's nearest within reach
    assert w.nearest(-140.0, -50.0) is None        # open ocean


def test_layers_built(tmp_path):
    home = Paths(tmp_path / "var")
    store = VintageStore(home)
    CONNECTORS["natural_earth"]().ingest(store, FIXTURE)
    con = duckdb.connect(str(build(home).path), read_only=True)
    got = dict(con.execute("SELECT layer_id, count(*) FROM geo_features GROUP BY 1").fetchall())
    assert got["ne_lakes"] == 21 and got["ne_peaks"] == 5 and "ne_worldview" not in got  # no view picked
