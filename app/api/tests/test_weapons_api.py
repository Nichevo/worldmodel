"""Weapons through time: the catalogue, levels by state and year, forts by century, arms by kind."""

import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main, weapons
from worldmodel_api.warehouse import SAMPLE, Warehouse


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    cols = [r[0] for r in con.execute("DESCRIBE polities").fetchall()]
    if "seshat_id" not in cols:
        con.execute("ALTER TABLE polities ADD COLUMN seshat_id VARCHAR")
    # Two Ming shapes and a 1700 shape get Seshat ids; one state in 1500 stays uncoded
    con.execute("UPDATE polities SET seshat_id = 'cn_ming_dyn' WHERE name ILIKE '%Ming%'")
    con.execute("CREATE TABLE IF NOT EXISTS weapon_presence (polity VARCHAR, polity_name VARCHAR, polity_from INTEGER, "
                "polity_to INTEGER, tech VARCHAR, value VARCHAR, sure VARCHAR, uncertain BOOLEAN, year_from INTEGER, "
                "year_to INTEGER, source_id VARCHAR, vintage VARCHAR)")
    con.execute("DELETE FROM weapon_presence")
    con.executemany("INSERT INTO weapon_presence VALUES (?, 'Great Ming', 1368, 1644, ?, ?, 'recorded', false, ?, ?, 'seshat_military', '2026-11')", [
        ("cn_ming_dyn", "bronzes", "present", None, None), ("cn_ming_dyn", "irons", "present", None, None),
        ("cn_ming_dyn", "handheld-firearms", "present", None, None), ("cn_ming_dyn", "gunpowder-siege-artilleries", "present", None, None),
        ("cn_ming_dyn", "crossbows", "present", None, None), ("cn_ming_dyn", "plate-armors", "absent", None, None)])
    con.execute("""INSERT INTO geo_features (layer_id, feature_id, name, rank, props, geojson, west, south, east, north)
                   SELECT 'historic_places', id, 'P' || id, 1, props, '{"type":"Point","coordinates":[0,0]}', 0, 0, 0, 0 FROM (VALUES
                   ('Q1', '{"kind":"castle","built":1150}'), ('Q2', '{"kind":"castle","built":1180}'),
                   ('Q3', '{"kind":"fort","cls":"star fort","built":1560}'), ('Q4', '{"kind":"fort","built":1820}'),
                   ('Q5', '{"kind":"castle"}'), ('Q6', '{"kind":"palace","built":1600}')) t(id, props)""")
    con.close()
    core.warehouse = Warehouse(str(db))
    core._lh_cache.clear()
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    core._lh_cache.clear()


def test_overview(client):
    r = client.get("/api/v1/long/weapons").json()
    assert len(r["levels"]) == 8 and len(r["lanes"]) == 11 and len(r["battles"]) >= 25
    cannon = next(w for w in r["weapons"] if w["id"] == "cannon")
    assert cannon["seshat_have"] == 1 and cannon["seshat_coded"] == 1 and cannon["spread"]["europe"] == 1330
    assert cannon["seshat_first"].get("east_asia") == 1368
    plate = next(w for w in r["weapons"] if w["id"] == "plate-armour")
    assert plate["seshat_have"] == 0 and plate["seshat_coded"] == 1
    assert r["seshat"]["states"] == 1 and any(e["title"] == "Ruapekapeka" for e in r["aotearoa"]["events"])


def test_levels_from_seshat_and_estimates(client):
    r = client.get("/api/v1/long/weapons/levels", params={"year": 1500}).json()
    lv = r["levels"]
    ming = [v for v in lv.values() if v.get("id") == "cn_ming_dyn"]
    assert ming and all(v["l"] == 4 and v["e"] == 0 and "crossbows" in v["t"] for v in ming)  # both guns, but before 1550
    others = [v for v in lv.values() if v["s"] == "region"]
    assert others and all(v["e"] == 1 and 1 <= v["l"] <= 5 for v in others)
    assert r["coded"] == len(ming) and r["total"] == len(lv)
    later = client.get("/api/v1/long/weapons/levels", params={"year": 1600}).json()["levels"]
    assert all(v["l"] == 5 for v in later.values() if v.get("id") == "cn_ming_dyn")


def test_nuclear_and_region_levels():
    assert weapons.region_level("europe", 1000) == 3 and weapons.region_level("europe", 1920) == 7
    assert weapons.region_level("pacific", 1700) == 1 and weapons.region_level("pacific", 1820) == 5
    assert weapons.region_level("africa", -1000) == 1 and weapons.region_level(None, 2000) == 1
    assert "Q30" in weapons.nuclear_by_qid(1950) and "Q30" not in weapons.nuclear_by_qid(1944)
    assert "Q258" in weapons.nuclear_by_qid(1985) and "Q258" not in weapons.nuclear_by_qid(1995)
    rows = [{"tech": "handheld-firearms", "value": "present", "year_from": 1886, "year_to": 1904},
            {"tech": "handheld-firearms", "value": "absent", "year_from": 1905, "year_to": 1948},
            {"tech": "irons", "value": "unknown", "year_from": None, "year_to": None}]
    assert weapons.seshat_level(rows, 1890) == (4, ["handheld-firearms"])
    assert weapons.seshat_level(rows, 1920) == (1, [])
    assert weapons.seshat_level([{"tech": "horses", "value": "present", "year_from": None, "year_to": None}], 100) is None


def test_forts_by_century(client):
    r = client.get("/api/v1/long/weapons/forts").json()
    by = {c["century"]: c for c in r["centuries"]}
    assert by[1100]["castle"] == 2 and by[1500]["star"] == 1 and by[1800]["fort"] == 1
    assert r["undated"] == 1 and 1600 not in by  # palaces are not counted


def test_arms_kinds():
    assert weapons.arms_kind("FGA aircraft") == "aircraft"
    assert weapons.arms_kind("anti-ship missile") == "missiles"
    assert weapons.arms_kind("air search radar") == "sensors"
    assert weapons.arms_kind("aircraft carrier") == "ships"
    assert weapons.arms_kind("APC") == "armour" and weapons.arms_kind("self-propelled gun") == "artillery"
    assert weapons.arms_kind("turbofan") == "engines" and weapons.arms_kind("something") == "other"


def test_arms_by_type_without_the_table(client):
    r = client.get("/api/v1/osint/arms/NZL/types").json()
    assert r["entity_id"] == "NZL" and len(r["kinds"]) == 8 and isinstance(r["bought"], list)
