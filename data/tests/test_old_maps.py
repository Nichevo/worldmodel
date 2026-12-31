"""Peoples and cultures (historical-basemaps) and Roman roads (Itiner-e), on small fixtures: a few areas
from the real maps, and five real roads with fewer points."""

import json
from pathlib import Path

import duckdb
import pytest

from worldmodel_contract import catalogue
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.old_maps import map_file, people_kind, unwrapped
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    home = Paths(tmp_path_factory.mktemp("w") / "var")
    store = VintageStore(home)
    for source in ("historical_basemaps", "itinere_roads"):
        CONNECTORS[source]().ingest(store, FIXTURES / source)
    result = build(home)
    return result, duckdb.connect(str(result.path), read_only=True)


def _geo(con, layer):
    return [(n, rank, json.loads(p), json.loads(g)) for n, rank, p, g in con.execute(
        "SELECT name, rank, props, geojson FROM geo_features WHERE layer_id = ?", [layer]).fetchall()]


def test_peoples(built):
    _, con = built
    rows = _geo(con, "past_peoples")
    names = {n for n, *_ in rows}
    assert "Mughal Empire" not in names and "United States of America" not in names  # states are drawn from Cliopatria
    maori = sorted((p["from"], p["to"]) for n, _, p, _ in rows if n == "Māori")
    assert maori and maori[0][0] <= 1300 and maori[-1][1] == catalogue.peoples()["until"]
    assert all(a[1] < b[0] for a, b in zip(maori, maori[1:])), "one map at a time"
    assert all(p["kind"] in ("people", "culture", "broad") for _, _, p, _ in rows)


def test_roman_roads(built):
    _, con = built
    rows = {n: (rank, p, g) for n, rank, p, g in _geo(con, "roman_roads")}
    rank, props, line = rows["Tarracinae-Rome"]
    assert rank == 1 and props["from"] == -312 and props["sure"] == "certain" and "Appius Claudius" in props["built"]
    assert "to" not in props, "9999 means unknown"
    # The file is in World Mercator metres, not degrees: the Via Appia ends in Rome.
    ends = [line["coordinates"][0], line["coordinates"][-1]]
    assert any(abs(x - 12.49) < 0.1 and abs(y - 41.88) < 0.1 for x, y in ends), ends
    assert rows["Tingi-Tamuda"][0] == 2 and rows["Tingi-Tamuda"][1]["main"] is False


def test_helpers():
    assert map_file(-3000) == "world_bc3000.geojson" and map_file(1700) == "world_1700.geojson"
    assert people_kind("Khoisan") in ("people", "broad")
    ring = unwrapped({"type": "Polygon", "coordinates": [[[179, 65], [-179, 66], [-178, 64], [179, 65]]]})["coordinates"][0][0]
    assert max(p[0] for p in ring) - min(p[0] for p in ring) < 5
