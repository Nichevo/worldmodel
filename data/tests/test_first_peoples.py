"""First peoples sources, from small fixtures shaped like each service's answer: Royce's land
cessions (Forest Service map service, joined table fields), Native Land Digital, D-PLACE's
Ethnographic Atlas (CLDF), Census TIGERweb with ACS figures, and Canada's reserves."""

import json

from worldmodel_data.connectors.first_peoples import (acs_by_area, ca_land_rows, cession_rows, dplace_features,
                                                      native_land_rows, us_land_rows)
from worldmodel_contract import catalogue

SQ = lambda lon, lat, d=1.0: {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}  # noqa: E731
T = "edw.s_usa.BdyPol_TribalCededLandsTable."


def test_cessions_join_parts_and_take_the_first_date():
    feats = [
        {"properties": {"edw.s_usa.BdyPol_TribalCededLands.cessnum": "203", f"{T}cessdate1": -4228761600000,  # 1835-12-31
                        f"{T}schdtrb": "Cherokee", f"{T}state": "Georgia; Tennessee",
                        f"{T}date1link_kappler_treaty": "https://treaties.okstate.edu/new-echota"}, "geometry": SQ(-85, 34)},
        {"properties": {"cessnum": "203", "cessdate1": "1836-05-23", "schdtrb": "Cherokee", "state": "Alabama"}, "geometry": SQ(-84, 34)},
        {"properties": {"cessnum": "999"}, "geometry": SQ(-80, 40)},  # no date: left out
    ]
    rows = cession_rows(feats)
    assert len(rows) == 1
    layer, fid, name, rank, props, countries, geom = rows[0]
    assert (layer, fid, countries) == ("land_cessions", "203", ["USA"]) and name == "Cession 203: Cherokee"
    assert props["year"] == 1835 and props["date"] == "1835-12-31" and props["dates"] == 2
    assert props["states"] == "Alabama; Georgia; Tennessee" and props["treaty"].endswith("new-echota")
    assert 15000 < props["km2"] < 25000 and geom["type"] == "Polygon"  # two touching squares merged


def test_native_land_rows():
    feats = [{"properties": {"Name": "Comanche", "Slug": "comanche", "description": "https://native-land.ca/maps/territories/comanche/",
                             "color": "#A0B0C0", "ID": 12}, "geometry": SQ(-104, 30, 8)},
             {"properties": {"name": "Lakota", "color": "red"}, "geometry": SQ(-104, 42, 6)},
             {"properties": {"Name": ""}, "geometry": SQ(0, 0)}]
    rows = native_land_rows("native_territories", feats)
    assert [r[1] for r in rows] == ["comanche-12", "lakota"]
    assert rows[0][4]["url"].endswith("/comanche/") and rows[0][4]["color"] == "#A0B0C0"
    assert rows[1][4]["url"] == "https://native-land.ca/maps/territories/lakota/" and rows[1][4]["color"] == ""


def test_dplace_societies(tmp_path):
    (tmp_path / "societies.csv").write_text(
        "ID,Name,Latitude,Longitude,Glottocode,Name_and_ID_in_source,xd_id,alt_names_by_society,main_focal_year,HRAF_name_ID,HRAF_ID,"
        "origLat,origLong,comment,glottocode_comment,region\n"
        "Ng4,Comanche,34,-101,coma1245,Comanche (Ng4),xd1,Numunuu,1870,,,34,-101,,,South-Central U.S.A.\n"
        "Nd1,Hopi,36,-110.5,hopi1249,Hopi (Nd1),xd2,,1920,,,36,-110.5,,,Southwestern U.S.A.\n", encoding="utf-8")
    (tmp_path / "data.csv").write_text(
        "ID,Soc_ID,Var_ID,Value,Code_ID,Comment,Source,sub_case,year,source_coded_data,admin_comment\n"
        "1,Ng4,EA042,3,EA042-3,,,,,,\n2,Ng4,EA033,2,EA033-2,,,,,,\n3,Nd1,EA042,7,EA042-7,,,,,,\n4,Nd1,EA030,NA,EA030-NA,,,,,,\n",
        encoding="utf-8")
    (tmp_path / "codes.csv").write_text(
        "ID,Var_ID,Name,Description,Number\nEA042-3,EA042,Hunting,Hunting contributes most,3\n"
        "EA042-7,EA042,Intensive agriculture,x,7\nEA033-2,EA033,One level,x,2\n", encoding="utf-8")
    f = dplace_features(tmp_path / "societies.csv", tmp_path / "data.csv", tmp_path / "codes.csv")
    by = {x["properties"]["name"]: x["properties"] for x in f}
    assert by["Comanche"]["food"] == "hunting" and by["Comanche"]["levels"] == "One level" and by["Comanche"]["year"] == 1870
    assert by["Hopi"]["food"] == "farming" and "settled" not in by["Hopi"]  # NA codes left out
    assert f[0]["geometry"]["coordinates"] == [-101.0, 34.0]


def test_us_reservations_with_acs(tmp_path):
    p = tmp_path / "acs5_2024_aiannh.json"
    p.write_text(json.dumps([
        ["NAME", "B19013_001E", "B17001_002E", "B17001_001E", "B02001_004E", "B02001_001E",
         "american indian area/alaska native area/hawaiian home land"],
        ["Navajo Nation Reservation", "33000", "60000", "160000", "150000", "165000", "2430"],
        ["Nowhere", "-666666666", None, "0", "0", "0", "9999"]]), encoding="utf-8")
    acs = acs_by_area(p)
    assert acs["2430"] == {"income": 33000.0, "poverty": 37.5, "native_share": 90.9}
    assert acs["9999"]["income"] is None
    rows = us_land_rows([{"properties": {"GEOID": "2430R", "AIANNH": "2430", "NAME": "Navajo Nation Reservation",
                                         "AREALAND": 6.8e10, "POP100": 165158, "_kind": "reservation"}, "geometry": SQ(-110, 35, 3)},
                         {"properties": {"GEOID": "5555T", "NAME": "Small trust land", "_kind": "trust land"}, "geometry": SQ(-100, 45, 0.05)}], acs)
    nav = rows[0]
    assert nav[1] == "us-2430R" and nav[3] == 1 and nav[4]["people"] == 165158 and nav[4]["km2"] == 68000 and nav[4]["poverty"] == 37.5
    assert rows[1][3] == 2 and rows[1][4]["kind"] == "trust land" and "income" not in rows[1][4]


def test_canada_reserves():
    rows = ca_land_rows([{"properties": {"NAME1": "SIX NATIONS 40", "ALCODE": "06560", "ALTYPE": "Indian Reserve"}, "geometry": SQ(-80, 43, 0.2)},
                         {"properties": {"ALCODE": "x"}, "geometry": SQ(-80, 44)}])
    assert len(rows) == 1 and rows[0][1] == "ca-06560" and rows[0][2] == "Six Nations 40" and rows[0][5] == ["CAN"]
    assert rows[0][4]["kind"] == "indian reserve"


def test_catalogue():
    fp = catalogue.first_peoples()
    assert len(fp["nations"]) >= 20 and all(n["family"] in fp["families"] for n in fp["nations"])
    assert {e["kind"] for e in fp["events"]} <= set(catalogue.FP_KINDS)
    years = [c["year"] for c in fp["population"]["census"]]
    assert years == sorted(years) and fp["population"]["census"][-1]["any"] > fp["population"]["census"][-1]["alone"]
