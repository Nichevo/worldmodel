"""Data centres from OpenStreetMap: Overpass answers (nodes and ways with a centre) into dots, each once."""

from worldmodel_data.connectors import datacentres as dc

BODY = {"elements": [
    {"type": "node", "id": 1, "lat": -36.85, "lon": 174.76, "tags": {"telecom": "data_center", "name": "AKL1", "operator": "Somecloud"}},
    {"type": "way", "id": 2, "center": {"lat": -41.29, "lon": 174.78}, "tags": {"building": "data_center"}},
    {"type": "way", "id": 3, "tags": {"building": "data_center"}},
]}


def test_features():
    feats = dc.datacentre_features([BODY, BODY])  # the same answer twice: each place once
    assert len(feats) == 2
    assert feats[0]["properties"]["name"] == "AKL1" and feats[0]["properties"]["operator"] == "Somecloud"
    assert feats[1]["geometry"]["coordinates"] == [174.78, -41.29] and feats[1]["properties"]["name"] == "Data centre"
    assert "telecom" in dc.query(-180, -90, -60, 0) and "(-90,-180,0,-60)" in dc.query(-180, -90, -60, 0)
