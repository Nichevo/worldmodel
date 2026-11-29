"""Weapons through time: the catalogue and Seshat's records."""

from worldmodel_contract import catalogue
from worldmodel_data.connectors.weapons import presence_rows, seshat_variables, value_of


def test_catalogue_hangs_together():
    w = catalogue.weapons()
    levels = {lv["id"] for lv in w["levels"]}
    assert levels == set(range(1, 9))
    assert all(x["level"] in levels for x in w["weapons"])
    assert all(set(r) <= {2, 3, 4, 5, 6, 7} for r in w["region_levels"].values())
    regions = {r["id"] for r in catalogue.history()["regions"]} | {"pacific"}
    assert set(w["region_levels"]) == regions
    for x in w["weapons"]:
        assert set(x["spread"]) <= regions, x["id"]
        assert x["common"] is None or x["common"] >= x["year"], x["id"]
        assert -90 <= x["lat"] <= 90 and -180 <= x["lon"] <= 180
    ids = [x["id"] for x in w["weapons"]]
    assert len(ids) == len(set(ids))
    assert [x["year"] for x in w["weapons"]] == sorted(x["year"] for x in w["weapons"])
    assert len(w["battles"]) >= 25 and len(w["aotearoa"]["events"]) >= 10


def test_seshat_variables_and_values():
    vars_ = seshat_variables()
    assert "handheld-firearms" in vars_ and "bronzes" in vars_ and len(vars_) == len(set(vars_))
    rec = {"id": 1, "polity": {"name": "cn_ming_dyn", "long_name": "Great Ming", "start_year": 1368, "end_year": 1644},
           "year_from": None, "year_to": None, "tag": "IFR", "is_uncertain": False, "name": "Crossbow", "crossbow": "Present"}
    assert value_of(rec) == "present"
    assert presence_rows("crossbows", [rec]) == [("cn_ming_dyn", "Great Ming", 1368, 1644, "crossbows", "present", "inferred", False, None, None)]
    assert presence_rows("crossbows", [{"polity": {}, "tag": "TRS"}]) == []
