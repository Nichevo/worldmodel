"""EIA refineries: capacity units, crude imports joined to refineries, town positions."""

import json
import zipfile

import duckdb
from openpyxl import Workbook

from worldmodel_data.connectors import refining as rf

CAP_HEAD = ["CORPORATION", "SURVEY", "PERIOD", "COMPANY_NAME", "RDIST_LABEL", "STATE_NAME", "SITE", "PADD", "PRODUCT", "SUPPLY", "QUANTITY"]
CAL = "Atmospheric Crude Distillation Capacity (barrels per calendar day)"
DS = "Downstream Charge Capacity, Current Year (barrels per stream day)"
IMP_HEAD = ["RPT_PERIOD", "R_S_NAME", "LINE_NUM", "PROD_CODE", "PROD_NAME", "PORT_CODE", "PORT_CITY", "PORT_STATE", "PORT_PADD",
            "GCTRY_CODE", "CNTRY_NAME", "QUANTITY", "SULFUR", "APIGRAVITY", "PCOMP_RNAM", "PCOMP_SITEID", "PCOMP_SNAM", "PCOMP_STAT",
            "STATE_NAME", "PCOMP_PADD"]


def _xlsx(path, head, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(head)
    for r in rows:
        ws.append(r)
    wb.save(path)


def _cap(company, state, site, product, supply, q):
    return ["X", 820, 26, company, "", state, site, 3, product, supply, q]


def _imp(company, site, state, country, q, s, api, prod="Crude Oil"):
    return [45688, company, 1, "025", prod, "0901", "", "", 3, 1, country, q, s, api, company, 1, site, "", state, 3]


def _files(tmp_path):
    _xlsx(tmp_path / "refcap26.xlsx", CAP_HEAD, [
        _cap("BP PRODUCTS NORTH AMERICA INC", "Indiana", "WHITING", "TOTAL OPERABLE CAPACITY", CAL, 435000),
        _cap("BP PRODUCTS NORTH AMERICA INC", "Indiana", "WHITING", "THERM CRACKING, DELAYED COKING", DS, 197500),
        _cap("BP PRODUCTS NORTH AMERICA INC", "Indiana", "WHITING", "CAT CRACKING: FRESH FEED", DS, 346500),
        _cap("PHILLIPS 66 COMPANY", "New Jersey", "LINDEN", "TOTAL OPERABLE CAPACITY", CAL, 275000),
        _cap("PHILLIPS 66 COMPANY", "New Jersey", "LINDEN", "CAT CRACKING: FRESH FEED", DS, 273000),
        _cap("PHILLIPS 66 COMPANY", "New Jersey", "LINDEN", "CAT CRACKING: FRESH FEED", "Downstream Charge Capacity, Next Year (barrels per stream day)", 999999),
        _cap("PETRO STAR INC", "Alaska", "VALDEZ", "TOTAL OPERABLE CAPACITY", CAL, 62500),
        _cap("US OIL & REFINING CO", "Washington", "TACOMA", "TOTAL OPERABLE CAPACITY", CAL, 40700),
        _cap("US OIL & REFINING CO", "Washington", "TACOMA", "ASPHALT & ROAD OIL", "Production Capacity, Current Year (barrels per steam day except sulfur and hydrogen)", 15000),
        _cap("FLINT HILLS RESOURCES LP", "Minnesota", "SAINT PAUL", "TOTAL OPERABLE CAPACITY", CAL, 335000),
        _cap("FLINT HILLS RESOURCES LP", "Minnesota", "SAINT PAUL", "THERM CRACKING, DELAYED COKING", DS, 156000),
        _cap("ST PAUL PARK REFINING CO LLC", "Minnesota", "SAINT PAUL", "TOTAL OPERABLE CAPACITY", CAL, 105000),
        _cap("NOWHERE REFINING", "Texas", "NO SUCH TOWN", "TOTAL OPERABLE CAPACITY", CAL, 1000),
    ])
    _xlsx(tmp_path / "impa25d.xlsx", IMP_HEAD, [
        _imp("BP PRODUCTS NORTH AMERICA", "WHITING REFINERY", "INDIANA", "CANADA", 1000, 3.5, 21.0),
        _imp("BP PRODUCTS NORTH AMERICA", "WHITING REFINERY", "INDIANA", "MEXICO", 1000, 3.0, 23.0),
        _imp("PHILLIPS 66 CO", "BAYWAY", "NEW JERSEY", "NIGERIA", 2000, 0.2, 35.0),
        _imp("PHILLIPS 66 CO", "BAYWAY", "NEW JERSEY", "NIGERIA", 50, 0.0, 0.0, prod="Jet Fuel, Kerosene-Type"),
        _imp("FLINT HILLS RESOURCES LP", "PINE BEND REFINERY", "MINNESOTA", "CANADA", 900, 3.5, 21.6),
        _imp("ST PAUL PARK REFINING CO LLC", "ST PAUL PARK REFINING CO LLC", "MINNESOTA", "CANADA", 100, 2.4, 26.1),
        _imp("UNKNOWN PROCESSOR-OK", "UNKNOWN PROCESSOR-OK", "OKLAHOMA", "CANADA", 500, 3.6, 21.9),
    ])
    lines = ["\t".join(["1", name, name, "", str(lat), str(lon), "P", "PPL", "US", "", st, "", "", "", str(pop), "", "", "", ""])
             for name, lat, lon, st, pop in (("Whiting", 41.68, -87.49, "IN", 4900), ("Linden", 40.62, -74.24, "NJ", 43000),
                                             ("Valdez", 61.13, -146.35, "AK", 3900), ("Saint Paul Park", 44.84, -92.99, "MN", 5000), ("Tacoma", 47.25, -122.44, "WA", 200000), ("Whiting", 10, 10, "WI", 1))]
    with zipfile.ZipFile(tmp_path / "cities500.zip", "w") as z:
        z.writestr("cities500.txt", "\n".join(lines))


def test_kind_from_units():
    assert rf.kind_of({"coking": 10, "cracking": 5}) == "deep"
    assert rf.kind_of({"hydrocracking": 5}) == "cracking"
    assert rf.kind_of({"vacuum": 5}) == "simple"


def test_refineries_layer(tmp_path):
    _files(tmp_path)
    c = rf.EIARefineries.__new__(rf.EIARefineries)
    c.stage(duckdb.connect(), tmp_path, "2026-06", "v")
    feats = json.loads(c.layers[0]["geojson"])["features"]
    us = {f["properties"]["name"]: f for f in feats if f["properties"]["country"] == "USA"}
    whiting = us["Whiting (BP Products North America Inc)"]["properties"]
    assert whiting["kind"] == "deep" and whiting["kbd"] == 435.0 and whiting["coking_kbd"] == 197.5
    assert whiting["imports_api"] == 22.0 and whiting["imports_sulfur"] == 3.25 and whiting["imports_year"] == 2025
    assert whiting["imports_from"][0][1] == 50
    assert us["Whiting (BP Products North America Inc)"]["geometry"]["coordinates"] == [-87.49, 41.68]  # Indiana's, not Wisconsin's
    linden = us["Linden (Phillips 66 Company)"]["properties"]
    assert linden["kind"] == "cracking" and linden["cracking_kbd"] == 273.0  # next year's figure not added
    assert linden["imports_api"] == 35.0 and linden["imports_from"] == [["Nigeria", 100]]  # BAYWAY = Linden, jet fuel left out
    assert us["Valdez (Petro Star Inc)"]["properties"]["kind"] == "simple" and "imports_api" not in us["Valdez (Petro Star Inc)"]["properties"]
    assert not any("No Such Town" in n for n in us)
    assert "asphalt" in us["Tacoma (US Oil & Refining Co)"]["properties"]["note"] and "note" not in us["Valdez (Petro Star Inc)"]["properties"]
    assert us["Saint Paul (Flint Hills Resources LP)"]["properties"]["imports_api"] == 21.6  # two refineries in one town
    assert us["Saint Paul (St Paul Park Refining Co LLC)"]["properties"]["imports_api"] == 26.1
    world = [f["properties"] for f in feats if f["properties"]["country"] == "NZL"]
    assert world and world[0]["status"] == "closed" and world[0]["closed"] == 2022


def test_world_refineries_without_eia_files(tmp_path):
    c = rf.EIARefineries.__new__(rf.EIARefineries)
    c.stage(duckdb.connect(), tmp_path, "2026-06", "v")
    feats = json.loads(c.layers[0]["geojson"])["features"]
    assert feats and all(f["properties"]["country"] != "USA" for f in feats)
