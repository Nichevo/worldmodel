"""Castles, forts, palaces, pā and historic places (Wikidata) and their outlines (OpenStreetMap) on
small fixtures: Larnach Castle, a pā, a demolished cinema, ruins with and without dates."""

import json
import shutil
from pathlib import Path

import duckdb
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.heritage import (UNKNOWN_SINCE, heritage_queries, osm_kind, osm_year, outline_query,
                                                 outline_rows, place_rows)
from worldmodel_data.vintage_store import VintageStore

FIX = Path(__file__).parent / "fixtures"


def _load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_queries():
    qs = dict(heritage_queries())
    assert set(qs) == {"places_castles", "places_forts", "places_palaces", "places_cathedrals", "places_nz_list",
                       "places_cn_national", "places_cn_provincial"}
    assert "wd:Q1188574" in qs["places_cn_national"] and "pq:P217 ?code" in qs["places_cn_national"]
    assert "FILTER(?links" not in qs["places_cn_national"] and 'wikibase:language "en,zh-hans' in qs["places_cn_national"]
    assert "wdt:P279 wd:Q21055986" in qs["places_cn_provincial"] and "FILTER NOT EXISTS" in qs["places_cn_provincial"]
    assert "wd:Q23413" in qs["places_castles"] and "FILTER(?links >= 3)" in qs["places_castles"]
    assert "wdt:P3728" in qs["places_nz_list"] and "FILTER(?links" not in qs["places_nz_list"]
    q = outline_query(170, -50, 10)
    assert '"ref:nz:heritage"' in q and "(-50,170,-40,180)" in q and "out body geom" in q


def test_place_rows():
    rows = {r[1]: r for r in place_rows(_load("historic_places/places_castles.json")["results"]["bindings"])}
    assert set(rows) == {"Q71279", "Q900001", "Q900002", "Q900003"}  # an item with no English name is left out
    m = rows["Q71279"]
    assert m[2] == "Malbork Castle" and m[3] == 1 and m[5] == ["POL"]
    p = m[4]
    assert p["kind"] == "castle" and p["built"] == 1270 and p["built_how"] == "inception" and p["state"] == "standing"
    assert p["img"] == "Panorama of Malbork Castle, part 4.jpg" and p["osm"] == "r6436433" and len(p["desig"]) == 2
    assert m[6] == {"type": "Point", "coordinates": [19.027778, 54.039722]}
    ruin = rows["Q900001"][4]
    assert ruin["state"] == "ruin" and ruin["ruin_y"] == 1648 and ruin["built"] == 1150 and ruin["built_how"] == "construction"
    assert "gone_y" not in ruin
    razed = rows["Q900002"][4]
    assert razed["state"] == "gone" and razed["gone_y"] == 1450 and "ruin_y" not in razed
    keep = rows["Q900003"][4]
    assert keep["state"] == "ruin" and keep["ruin_y"] == UNKNOWN_SINCE and "built" not in keep
    nz = {r[1]: r for r in place_rows(_load("historic_places/places_nz_list.json")["results"]["bindings"], nz_list=True)}
    assert "Q900010" not in nz  # a shell midden is not a building
    assert nz["Q1759455"][4]["kind"] == "castle" and nz["Q1759455"][4]["nz"] == "2190" and nz["Q1759455"][3] == 2
    assert nz["Q76851644"][4]["kind"] == "pa"
    assert nz["Q900012"][4]["kind"] == "church"
    assert nz["Q1036311"][4]["state"] == "gone" and nz["Q1036311"][4]["gone_y"] == 2013
    assert nz["Q1036311"][4]["kind"] == "building" and nz["Q1036311"][4]["built"] == 1881
    assert nz["Q37175887"][4]["state"] == "gone"


def test_group_too_big_is_asked_class_by_class(tmp_path, monkeypatch):
    """The query service answers 200 with a cut-off result when a query runs past 60 seconds
    (palaces did, live): that group is asked again one class at a time, and staging reads every
    answer that is whole."""
    from worldmodel_data.connectors import heritage

    whole = (FIX / "historic_places/places_castles.json").read_text(encoding="utf-8")
    asked = []

    def fake_get(self, url, dest, **kw):
        from urllib.parse import unquote
        q = unquote(url)
        asked.append(q)
        big = "wd:Q16560 wd:Q53536964" in q  # the whole palaces group
        dest.write_text(whole[:400] + "\njava.util.concurrent.TimeoutException" if big else whole, encoding="utf-8")

    monkeypatch.setattr(heritage.WikidataHeritage, "get", fake_get)
    monkeypatch.setattr(heritage.WikidataHeritage, "_eras", lambda self, raw_dir: None)
    monkeypatch.setattr(heritage.time, "sleep", lambda s: None)
    con = heritage.WikidataHeritage.__new__(heritage.WikidataHeritage)
    con.download(tmp_path, "2026-11")
    names = sorted(p.name for p in tmp_path.glob("places_*.json"))
    assert "places_palaces.json" not in names
    assert {f"places_palaces__{c}.json" for c in heritage.GROUPS["palaces"]} <= set(names)
    assert len(asked) == len(heritage.heritage_queries()) + len(heritage.GROUPS["palaces"])


def test_osm_bits():
    assert osm_year("1871") == 1871 and osm_year("c. 1250") == 1250 and osm_year("1250..1300") == 1250
    assert osm_year("C13") == 1200 and osm_year("~1660-05") == 1660 and osm_year("unknown") is None and osm_year(None) is None
    assert osm_kind({"historic": "castle", "castle_type": "stately"}) == "house"
    assert osm_kind({"historic": "archaeological_site", "site_type": "fortification", "fortification_type": "pa"}) == "pa"
    assert osm_kind({"historic": "archaeological_site", "site_type": "fortification"}) == "fort"
    assert osm_kind({"historic": "castle"}) == "castle" and osm_kind({"building": "cathedral"}) == "church"


def test_outline_rows():
    rows = {r[1]: r for r in outline_rows(_load("osm_historic_sites/osm_historic_160_-50_10.json"))}
    assert set(rows) == {"w288613442", "w111", "w112", "n5"}  # too small, and a point with no wikidata or NZ number, left out
    lar = rows["w288613442"]
    assert lar[2] == "Larnach Castle" and lar[6]["type"] == "Polygon" and lar[3] == 2
    p = lar[4]
    assert p["wd"] == "Q1759455" and p["start"] == 1871 and p["hours"] == "Mo-Su 09:00-17:00" and p["charge"] == "37 USD/adult"
    assert p["tourism"] == "attraction" and p["kind"] == "house" and p["nz"] == "2190" and "ruin" not in p
    assert rows["w111"][4]["kind"] == "pa" and rows["w111"][3] == 1 and rows["w111"][4]["fee"] == "no"
    assert rows["w112"][4]["ruin"] is True and rows["w112"][4]["start"] == 1200
    assert rows["n5"][3] == 9 and rows["n5"][6]["type"] == "Point" and rows["n5"][4]["wd"] == "Q900012"


def test_built(tmp_path):
    home = Paths(tmp_path / "var")
    for src in ("historic_places", "osm_historic_sites"):
        d = tmp_path / src
        shutil.copytree(FIX / src, d)
        CONNECTORS[src]().ingest(VintageStore(home), d)
    con = duckdb.connect(str(build(home).path), read_only=True)
    got = dict(con.execute("SELECT layer_id, count(*) FROM geo_features WHERE layer_id LIKE 'historic_%' GROUP BY 1").fetchall())
    assert got == {"historic_places": 18, "historic_outlines": 4}
    fc = json.loads(con.execute("SELECT props FROM geo_features WHERE feature_id = 'Q900101'").fetchone()[0])
    assert fc["kind"] == "temple" and fc["built"] == 916 and fc["era_en"] == "Liao"  # the era read from the batch page


def test_china_lists():
    from worldmodel_data.connectors.heritage_cn import era_year, era_pages, eras, kind
    assert era_year("辽至清") == (916, "Liao to Qing") and era_year("东汉") == (25, "Eastern Han")
    assert era_year("公元前2000年") == (-2000, "2000 BC") and era_year("20世纪50年代") == (1950, "1950s")
    assert era_year("新石器时代至商")[0] == -7000 and era_year("1920－1921年") == (1920, "1920–1921")
    assert era_year("") == (None, None) and era_year("不详") == (None, None)
    pages = dict(era_pages())
    assert len(pages) == 13 and "cn_list_7_3" in pages and "action=raw" in pages["cn_list_1"]
    got = eras(FIX / "historic_places")
    assert got["1-0100-3-001"] == "明至清" and got["7-0719-3-017"].startswith("汉")
    assert "1-0008-5-008" not in got  # no era given
    assert got["2-0002-5-002"] == "1853至1864年" and got["4-0001-1-001"] == "更新世"  # a footnote dropped; cells over two lines
    from worldmodel_data.connectors import heritage
    parts = heritage.class_queries("cn_national")
    assert len(parts) == 8 and 'FILTER(STRSTARTS(?code, "7-"))' in parts[6][1] and parts[6][0] == "places_cn_national__7"
    assert kind("7-0703-3-001", "良乡多宝佛塔", {}, "building") == "temple"
    assert kind("1-0150-1-010", "半坡遗址", {}, "building") == "site"
    assert kind("1-0160-2-001", "秦始皇陵", {}, "building") == "tomb"
    assert kind(None, "某县文庙", {}, "building") == "temple"
    assert kind(None, None, {"Q12280": "bridge"}, "building") == "building"
    bind = _load("historic_places/places_cn_national.json")["results"]["bindings"]
    rows = {r[1]: r for r in place_rows(bind, cn_list="national", cn_eras=got)}
    fc = rows["Q80962"][4]  # Wikidata's own year wins over the era
    assert fc["kind"] == "palace" and fc["built"] == 1406 and fc["era"] == "明至清" and fc["list"] == "cn_national"
    assert rows["Q80962"][3] == 1 and fc["code"] == "1-0100-3-001" and fc["zh"] == "故宫"
    wall = rows["Q900102"]
    assert wall[2] == "明北京城城墙遗存" and wall[4]["kind"] == "fort" and wall[4]["built"] == 1368 and wall[3] == 3
    assert wall[4]["state"] == "ruin" and "zh" not in wall[4]  # a name only in Chinese is not given twice
    assert rows["Q900103"][4]["kind"] == "modern" and rows["Q900103"][4]["built"] == 1841 and rows["Q900103"][3] == 2
    assert rows["Q900105"][4]["kind"] == "site" and rows["Q900105"][4]["state"] == "ruin" and "built" not in rows["Q900105"][4]
    assert rows["Q900106"][4]["kind"] == "tomb" and rows["Q900106"][4]["list_kind"] == "ancient tomb"
    prov = {r[1]: r for r in place_rows(_load("historic_places/places_cn_provincial.json")["results"]["bindings"],
                                        cn_list="provincial")}
    assert prov["Q900201"][4]["kind"] == "temple" and prov["Q900201"][4]["list"] == "cn_provincial"
    assert prov["Q900202"][4]["kind"] == "building" and "code" not in prov["Q900202"][4]
