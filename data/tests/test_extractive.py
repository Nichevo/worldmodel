"""Gas flaring (World Bank tracker Excel files, wide and long layouts) and mining polygons (GeoPackage)."""

import json
import sqlite3
import struct

import duckdb
import openpyxl

from worldmodel_data.connectors import extractive as ex

CODES = {"Iraq": "IRQ", "Russia": "RUS", "New Zealand": "NZL", "Australia": "AUS", "IRQ": "IRQ", "AUS": "AUS", "NZL": "NZL"}


def _xlsx(path, sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for r in rows:
            ws.append(r)
    wb.save(path)


def test_sites_wide_and_long(tmp_path):
    _xlsx(tmp_path / "wide.xlsx", {"Flares": [
        ["Global Gas Flaring Tracker"], [],
        ["Flare ID", "Country", "Latitude", "Longitude", "Flare Type", "BCM 2023", "BCM 2024", "BCM 2025"],
        [101, "Iraq", 30.5, 47.6, "Upstream", 0.4, 0.5, 0.7],
        [102, "Russia", 61.0, 73.0, "Downstream oil", 0.2, 0.1, None],
        [103, "Iraq", "n/a", 47.0, "Upstream", 1, 1, 1]]})
    sites = ex.read_sites(tmp_path / "wide.xlsx")
    assert len(sites) == 2  # the row with no latitude is left out
    iraq = next(s for s in sites if s["country"] == "Iraq")
    assert iraq["bcm"] == {2023: 0.4, 2024: 0.5, 2025: 0.7} and iraq["kind"] == "Upstream" and iraq["id"] == "101"
    feats = ex.flare_features(sites, CODES.get)
    top = feats[0]["properties"]
    assert top["bcm"] == 0.7 and top["bcm_before"] == 0.5 and top["year"] == 2025 and top["first_year"] == 2023
    assert top["country"] == "IRQ" and top["id"] == "flare-101"
    ru = feats[1]["properties"]
    assert ru["year"] == 2024 and ru["bcm_before"] == 0.2  # its latest year with a figure

    _xlsx(tmp_path / "long.xlsx", {"Data": [
        ["Country", "Year", "Latitude", "Longitude", "BCM"],
        ["Australia", 2024, -20.1, 116.5, 0.05], ["Australia", 2025, -20.1, 116.5, 0.08]]})
    long = ex.read_sites(tmp_path / "long.xlsx")
    assert len(long) == 1 and long[0]["bcm"] == {2024: 0.05, 2025: 0.08}


def test_countries_wide_two_sheets_and_long(tmp_path):
    _xlsx(tmp_path / "c.xlsx", {
        "Flare volume (bcm)": [["Country", 2024, 2025], ["Iraq", 17.9, 18.2], ["Russia", 24.0, 22.1], ["Total", 150, 151]],
        "Flaring intensity": [["Country", 2024, 2025], ["Iraq", 9.1, 9.0]]})
    rows = set(ex.read_countries(tmp_path / "c.xlsx"))
    assert ("Iraq", "flare_bcm", 2025, 18.2) in rows and ("Iraq", "flare_intensity", 2024, 9.1) in rows
    assert not any(r[0] == "Total" for r in rows)
    _xlsx(tmp_path / "l.xlsx", {"Sheet": [["Country", "Year", "Flared volume (bcm)", "Intensity (m3/bbl)"], ["Iraq", 2025, 18.2, 9.0]]})
    assert set(ex.read_countries(tmp_path / "l.xlsx")) == {("Iraq", "flare_bcm", 2025, 18.2), ("Iraq", "flare_intensity", 2025, 9.0)}


def test_flaring_stage_adds_sites_up_without_country_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "iso3_of", CODES.get)
    _xlsx(tmp_path / "Flare-Volume-Estimates-by-individual-Flare-Location-2012-2025.xlsx", {"Flares": [
        ["Country", "Latitude", "Longitude", "2024", "2025"], ["Iraq", 30.5, 47.6, 0.5, 0.7], ["Iraq", 30.6, 47.7, 0.1, 0.2]]})
    c = ex.WBGasFlaring.__new__(ex.WBGasFlaring)
    con = duckdb.connect()
    sql = c.stage(con, tmp_path, "2025", "v1")
    got = {(r[3], r[5].year): round(r[9], 3) for r in con.execute(sql).fetchall()}
    assert got == {("IRQ", 2024): 0.6, ("IRQ", 2025): 0.9}
    layer = c.layers[0]
    assert layer["layer_id"] == "gas_flares" and layer["feature_count"] == 2
    assert json.loads(layer["geojson"])["features"][0]["properties"]["bcm"] == 0.7


def _poly(w, s, e, n):
    pts = [(w, s), (e, s), (e, n), (w, n), (w, s)]
    wkb = struct.pack("<BIII", 1, 3, 1, len(pts)) + b"".join(struct.pack("<dd", *p) for p in pts)
    return b"GP" + bytes([0, 1]) + struct.pack("<i", 4326) + wkb


def test_mines(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "iso3_of", CODES.get)
    p = tmp_path / "global_mining_polygons_v2.gpkg"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT)")
    con.execute("INSERT INTO gpkg_geometry_columns VALUES ('mining_polygons', 'geom')")
    con.execute("CREATE TABLE mining_polygons (fid INTEGER PRIMARY KEY, geom BLOB, ISO3_CODE TEXT, COUNTRY_NAME TEXT, AREA REAL)")
    con.execute("INSERT INTO mining_polygons (geom, ISO3_CODE, COUNTRY_NAME, AREA) VALUES (?, 'AUS', 'Australia', 12.5)",
                (_poly(118.0, -23.4, 118.1, -23.3),))
    con.execute("INSERT INTO mining_polygons (geom, ISO3_CODE, COUNTRY_NAME, AREA) VALUES (?, 'NZL', 'New Zealand', 0.8)",
                (_poly(175.83, -37.4, 175.86, -37.38),))
    con.commit()
    con.close()
    mines = ex.read_mines(p)
    assert mines[0]["box"] == [118.0, -23.4, 118.1, -23.3] and abs(mines[0]["lon"] - 118.05) < 1e-6 and mines[0]["km2"] == 12.5
    c = ex.MiningPolygons.__new__(ex.MiningPolygons)
    dcon = duckdb.connect()
    got = {r[3]: r[9] for r in dcon.execute(c.stage(dcon, tmp_path, "2.0", "v1")).fetchall()}
    assert got == {"AUS": 12.5, "NZL": 0.8}
    props = json.loads(c.layers[0]["geojson"])["features"][0]["properties"]
    assert props["ha"] == 1250.0 and props["country"] == "AUS" and props["box"] == [118.0, -23.4, 118.1, -23.3]


def test_wkb_box_multipolygon():
    ring = [(1.0, 2.0), (3.0, 2.0), (3.0, 5.0), (1.0, 2.0)]
    poly = struct.pack("<BIII", 1, 3, 1, len(ring)) + b"".join(struct.pack("<dd", *q) for q in ring)
    multi = struct.pack("<BII", 1, 6, 2) + poly + poly.replace(struct.pack("<d", 5.0), struct.pack("<d", 9.0))
    assert ex.wkb_box(multi) == (1.0, 2.0, 3.0, 9.0)
