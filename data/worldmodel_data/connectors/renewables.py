"""Solar farms and wind turbines seen from space.

grw_renewables
    Global Renewables Watch (Microsoft, the Planet Labs mosaics and TransitionZero; MIT licence):
    every commercial solar farm (about 86,000 outlines) and onshore wind turbine (about 375,000)
    its models found in satellite pictures each quarter from late 2017 to mid 2024, with the
    quarter each first showed and the land cover there in 2018. Two GeoPackages from the
    project's GitHub release (about 450 MB, read once; the release is not updated often).
    Kept as the map layer renewables (solar farms as dots sized by area, turbines gathered into
    squares of about 5 km) and, per country, solar farm area and turbines standing each year
    (grw_solar_km2, grw_wind_turbines). "2017" means seen in the first pictures, so built then
    or before. Found by a model: some farms are missed and a few things are not farms.
"""

from __future__ import annotations

import logging
import math
import sqlite3
import struct
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError, sql_str
from worldmodel_data.connectors.power import _gpkg_wkb
from worldmodel_data.connectors.tabular import indicator
from worldmodel_data.connectors.transport import iso3_of, stage_geo

log = logging.getLogger(__name__)

GRW_BASE = "https://github.com/microsoft/global-renewables-watch/releases/download/v1.0/"
GRW_FILES = {"solar": "solar_all_2024q2_v1.gpkg", "wind": "wind_all_2024q2_v1.gpkg"}
WIND_CELL = 0.05  # degrees: turbines gathered into squares about 5 km across
FIRST_YEAR, LAST_YEAR = 2017, 2024
R = 6378137.0

# ESA CCI land cover classes (the files' landcover_in_2018) in words
CCI_WORDS = {10: "cropland", 11: "cropland", 12: "cropland", 20: "cropland", 30: "cropland and natural plants", 40: "natural plants and cropland",
             50: "forest", 60: "forest", 61: "forest", 62: "forest", 70: "forest", 71: "forest", 72: "forest", 80: "forest", 81: "forest",
             82: "forest", 90: "forest", 100: "trees and shrubs", 110: "grass and shrubs", 120: "shrubland", 121: "shrubland",
             122: "shrubland", 130: "grassland", 140: "lichens and mosses", 150: "sparse plants", 151: "sparse plants", 152: "sparse plants",
             153: "sparse plants", 160: "flooded forest", 170: "flooded forest", 180: "wetland", 190: "built-up", 200: "bare ground",
             201: "bare ground", 202: "bare ground", 210: "water", 220: "snow and ice"}


def merc_to_lonlat(x: float, y: float) -> tuple[float, float]:
    return x / R * 180 / math.pi, math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)


def wkb_centre(b: bytes) -> tuple[float, float] | None:
    """A point, or the mean of a polygon's (first) outer ring, from WKB (2D, Z or M dropped)."""
    order = "<" if b[0] == 1 else ">"
    (t,) = struct.unpack_from(order + "I", b, 1)
    dims = 3 if (t // 1000) in (1, 2) or t & 0x80000000 or t & 0x40000000 else 4 if t // 1000 == 3 else 2
    base = (t & 0xFFFF) % 1000
    if base == 1:
        x, y = struct.unpack_from(order + "dd", b, 5)
        return x, y
    if base == 3:
        (rings,) = struct.unpack_from(order + "I", b, 5)
        if not rings:
            return None
        (n,) = struct.unpack_from(order + "I", b, 9)
        pts = struct.unpack_from(order + "d" * (n * dims), b, 13)
        xs, ys = pts[0::dims], pts[1::dims]
        k = max(1, n - 1)  # the last point repeats the first
        return sum(xs[:k]) / k, sum(ys[:k]) / k
    if base == 6:  # MultiPolygon: the first polygon
        return wkb_centre(b[9:])
    return None


def landcover_word(v) -> str | None:
    try:
        return CCI_WORDS.get(int(str(v).replace("landcover_", "")))
    except ValueError:
        return None


def read_gpkg(path: Path) -> list[dict]:
    """Rows of a GRW GeoPackage: lon, lat, year, quarter, was, country, area (m², solar only)."""
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        table, gcol = con.execute("SELECT table_name, column_name FROM gpkg_geometry_columns").fetchone()
        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{table}")').fetchall()]
        want = [c for c in ("construction_year", "construction_quarter", "landcover_in_2018", "COUNTRY", "area") if c in cols]
        out = []
        for row in con.execute(f'SELECT "{gcol}", {", ".join(chr(34) + c + chr(34) for c in want)} FROM "{table}"'):
            if not row[0]:
                continue
            c = wkb_centre(_gpkg_wkb(row[0]))
            if not c:
                continue
            lon, lat = merc_to_lonlat(*c)
            r = dict(zip(want, row[1:]))
            yr = r.get("construction_year")
            out.append({"lon": round(lon, 5), "lat": round(lat, 5), "year": int(yr) if yr else None,
                        "quarter": int(r["construction_quarter"]) if r.get("construction_quarter") else None,
                        "was": landcover_word(r.get("landcover_in_2018")), "country": r.get("COUNTRY"), "area": r.get("area")})
        return out
    finally:
        con.close()


def geo_rows(solar: list[dict], wind: list[dict], code_of) -> list[tuple]:
    """geo_features rows: each solar farm a dot; turbines gathered into ~5 km squares."""
    rows = []
    for i, s in enumerate(solar):
        ha = round((s["area"] or 0) / 10_000, 1)
        code = code_of(s["country"])
        rows.append(("renewables", f"s{i}", "Solar farm", 1 if ha >= 10 else 2,
                     {"kind": "solar", "ha": ha, "year": s["year"], "quarter": s["quarter"], "was": s["was"], "country": s["country"]},
                     [code] if code else [], {"type": "Point", "coordinates": [s["lon"], s["lat"]]}))
    cells: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for w in wind:
        cells[(int(math.floor(w["lon"] / WIND_CELL)), int(math.floor(w["lat"] / WIND_CELL)))].append(w)
    for (cx, cy), ts in cells.items():
        years = [t["year"] for t in ts if t["year"]]
        was = defaultdict(int)
        for t in ts:
            if t["was"]:
                was[t["was"]] += 1
        country = max((t["country"] for t in ts if t["country"]), key=lambda c: sum(1 for t in ts if t["country"] == c), default=None)
        code = code_of(country)
        rows.append(("renewables", f"w{cx}_{cy}", "Wind turbines", 1 if len(ts) >= 10 else 2,
                     {"kind": "wind", "turbines": len(ts), "first_year": min(years) if years else None, "year": max(years) if years else None,
                      "was": max(was, key=was.get) if was else None, "country": country},
                     [code] if code else [],
                     {"type": "Point", "coordinates": [round(sum(t["lon"] for t in ts) / len(ts), 4), round(sum(t["lat"] for t in ts) / len(ts), 4)]}))
    return rows


def yearly(solar: list[dict], wind: list[dict], code_of) -> list[tuple]:
    """(code, indicator, year, value): solar farm area (km²) and turbines standing at the end of each year."""
    add: dict[tuple[str, str, int], float] = defaultdict(float)
    for s in solar:
        code = code_of(s["country"])
        if code and s["year"]:
            add[(code, "grw_solar_km2", max(FIRST_YEAR, s["year"]))] += (s["area"] or 0) / 1e6
    for w in wind:
        code = code_of(w["country"])
        if code and w["year"]:
            add[(code, "grw_wind_turbines", max(FIRST_YEAR, w["year"]))] += 1
    out = []
    for code, ind in {(c, i) for c, i, _ in add}:
        run = 0.0
        for yr in range(FIRST_YEAR, LAST_YEAR + 1):
            run += add.get((code, ind, yr), 0.0)
            if run:
                out.append((code, ind, yr, round(run, 3)))
    return out


class GlobalRenewablesWatch(Connector):
    source_id = "grw_renewables"
    switch = "renewables_fetch"
    fetch_every_days = 180

    def default_release(self, fetched_at: datetime) -> str:
        return "1.0"

    def release_from_files(self, files: list[Path]) -> str | None:
        return "1.0"

    def download(self, raw_dir: Path, release: str) -> str:
        for name in GRW_FILES.values():
            self.get(GRW_BASE + name, raw_dir / name, timeout=1800)
        return "https://github.com/microsoft/global-renewables-watch/releases/tag/v1.0"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        paths = {k: raw_dir / v for k, v in GRW_FILES.items()}
        missing = [p.name for p in paths.values() if not p.exists()]
        if missing:
            raise ConnectorError(f"grw_renewables: {', '.join(missing)} missing from {raw_dir}")
        solar, wind = read_gpkg(paths["solar"]), read_gpkg(paths["wind"])
        if not solar and not wind:
            raise ConnectorError("grw_renewables: no solar farms or turbines read")
        codes: dict = {}

        def code_of(name):
            if name not in codes:
                codes[name] = iso3_of(name)
            return codes[name]

        self.history_queries = {"geo_features": stage_geo(con, geo_rows(solar, wind, code_of))}
        obs = yearly(solar, wind, code_of)
        con.execute("CREATE TABLE grw (source_code VARCHAR, indicator_id VARCHAR, period_start DATE, value DOUBLE)")
        con.executemany("INSERT INTO grw VALUES (?, ?, ?, ?)", [(c, i, date(y, 1, 1), v) for c, i, y, v in obs])
        note = ("Global Renewables Watch (Microsoft, Planet, TransitionZero; MIT licence): solar farms and onshore turbines found by a model "
                "in quarterly satellite mosaics, late 2017 to mid 2024, summed by country here. 2017 includes everything already built then.")
        self.listed_indicators = [
            indicator("grw_solar_km2", "Solar farm area seen from space", "Area of commercial solar farms standing at the end of the year, "
                      "as found in satellite pictures (Global Renewables Watch). Rooftop panels are not counted.", "km²", "energy", self.source_id,
                      "solar area", decimals=1, notes=note, aggregation={"method": "sum"}),
            indicator("grw_wind_turbines", "Wind turbines seen from space", "Onshore wind turbines standing at the end of the year, as found "
                      "in satellite pictures (Global Renewables Watch). Offshore turbines are not counted.", "turbines", "energy", self.source_id,
                      "wind turbines", decimals=0, notes=note, aggregation={"method": "sum"}),
        ]
        log.info("grw_renewables: %s solar farms, %s turbines, %s country-years", len(solar), len(wind), len(obs))
        return (f"SELECT {sql_str(self.source_id)} AS source_id, {sql_str(vintage)} AS vintage, 'iso3' AS scheme, source_code, "
                "indicator_id, period_start, 'A' AS freq, '' AS breakdown, 'central' AS variant, value, 'E' AS status FROM grw")
