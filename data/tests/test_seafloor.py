"""Undersea feature names (GEBCO gazetteer), staged from a trimmed copy of its TopoJSON."""

import json
from pathlib import Path

import duckdb
import pytest
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.seafloor import Topo, feature_rows, kind_of, rank_of
from worldmodel_data.vintage_store import VintageStore

FIXTURE = Path(__file__).parent / "fixtures" / "gebco_gazetteer"


def test_kinds_and_ranks():
    assert kind_of("Kermadec Trench") == "trench" and rank_of("trench") == 1
    assert kind_of("Romanche Fracture Zone") == "fracture zone" and rank_of("fracture zone") == 1
    assert kind_of("Don Quixote Seamount") == "seamount" and rank_of("seamount") == 2
    assert rank_of(kind_of("Little Knoll")) == 3


def test_topojson_decoded():
    topo = json.loads((FIXTURE / "gebco_gazetteer.json").read_text())
    t = Topo(topo)
    trench = t.line([3])
    assert trench[0] == pytest.approx([184.63551, -25.78229]) and len(trench) == 11
    assert t.line([~3])[0] == trench[-1]  # an arc read backwards
    assert t.point([168666667, -39333333]) == pytest.approx([168.666667, -39.333333])


def test_rows():
    rows = {r[1]: r for r in feature_rows(json.loads((FIXTURE / "gebco_gazetteer.json").read_text()))}
    _, _, name, rank, props, _, geom = rows["32640"]
    assert name == "Kermadec Trench" and rank == 1 and props == {"kind": "trench", "shape": "line"}
    assert geom == {"type": "Point", "coordinates": [-176.1435, -29.2692]}
    assert rows["32640:shape"][6]["type"] == "MultiLineString" and rows["32640:shape"][4]["outline"] is True
    assert rows["28045:shape"][6]["type"] == "MultiPolygon" and rows["28045"][4]["shape"] == "area"
    assert rows["21303"][4]["shape"] == "point" and "21303:shape" not in rows
    knoll = rows["28046"]  # no label point given: placed at its line's start
    assert knoll[3] == 3 and knoll[6]["type"] == "Point"


def test_layer_built(tmp_path):
    home = Paths(tmp_path / "var")
    store = VintageStore(home)
    CONNECTORS["gebco_gazetteer"]().ingest(store, FIXTURE)
    con = duckdb.connect(str(build(home).path), read_only=True)
    got = dict(con.execute("SELECT feature_id, rank FROM geo_features WHERE layer_id = 'undersea_features'").fetchall())
    assert got["14339"] == 1 and got["14339:shape"] == 1 and got["21303"] == 2
