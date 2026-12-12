"""Gas flaring and mines seen from space.

wb_gas_flaring
    The World Bank's Global Gas Flaring Tracker (Global Flaring and Methane Reduction Partnership,
    with the Colorado School of Mines' Earth Observation Group): gas burnt off at every flare the
    VIIRS satellites see, in billion cubic metres a year since 2012, by flare and by country, with
    flaring intensity (cubic metres flared per barrel of oil produced). Two Excel files from the
    tracker's data page, read by their headings (the layout changes a little each year), so a
    file saved by hand in var\\manual\\wb_gas_flaring works too. Kept as the map layer gas_flares
    (each flare sized by its last year's volume, with the year before) and the country figures
    flare_bcm and flare_intensity.

mining_polygons
    Global-scale mining polygons, version 2 (Maus et al. 2022, PANGAEA, CC BY-SA 4.0): 44,929
    outlines of mines drawn by hand from satellite pictures (open pits, waste heaps, tailings,
    processing plants), about 101,600 km² in all. Kept as the map layer mines (each mine a dot
    sized by its area, with its outline's box, so the app can watch the ground inside it) and
    the country figure mine_area_km2; the outlines themselves (thinned to about 20 m) are kept as
    the geo_features layer mine_outlines, drawn close in under the Big mines dots. The outlines say
    nothing of what is mined.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import struct
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError, sql_str
from worldmodel_data.connectors.layers import collection, feature
from worldmodel_data.connectors.power import _gpkg_wkb
from worldmodel_data.connectors.tabular import indicator
from worldmodel_data.connectors.transport import iso3_of, stage_geo

log = logging.getLogger(__name__)

FLARE_PAGE = "https://www.worldbank.org/en/programs/gasflaringreduction/global-flaring-data"
FLARE_BASE = "https://thedocs.worldbank.org/en/doc/b34e0c054bb3fe3695e70154c28eef3f-0400072026/related/"
FLARE_FILES = {"sites": "Flare-Volume-Estimates-by-individual-Flare-Location-2012-2025.xlsx",
               "countries": "Flare-volume-and-intensity-estimates-2012-2025.xlsx"}
MINES_URL = "https://download.pangaea.de/dataset/942325/files/global_mining_polygons_v2.gpkg"
MINES_PAGE = "https://doi.pangaea.de/10.1594/PANGAEA.942325"
YEAR = re.compile(r"(?<!\d)(20[1-3]\d)(?!\d)")


def _norm(v) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).strip()


def _num(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(str(v).replace(",", ""))
    except ValueError:
        return None
    return f if f == f else None


# ----------------------------------------------------------------------------- reading the tracker's sheets
def _sheets(path: Path) -> list[tuple[str, list[list]]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]
    finally:
        wb.close()


def _header(rows: list[list], need: tuple[str, ...]) -> int | None:
    """The first row (of the first 30) whose cells include every word in `need` (any cell each)."""
    for i, r in enumerate(rows[:30]):
        cells = [_norm(c) for c in r]
        if all(any(n in c for c in cells) for n in need):
            return i
    return None


def _col(head: list[str], *words: str, avoid: tuple[str, ...] = ()) -> int | None:
    for w in words:
        for i, h in enumerate(head):
            if w in h and not any(a in h for a in avoid):
                return i
    return None


def _year_cols(head: list[str]) -> dict[int, int]:
    """Columns headed by a year (2012, "BCM 2013", "2014 (bcm)"), wide layout."""
    out = {}
    for i, h in enumerate(head):
        m = YEAR.search(h)
        if m and not any(w in h for w in ("intens", "m3 bbl", "per barrel")):
            out[int(m.group(1))] = i
    return out


def read_sites(path: Path) -> list[dict]:
    """Every flare: lat, lon, country, kind, and bcm by year (wide or long layout)."""
    sites: dict[tuple, dict] = {}
    for _, rows in _sheets(path):
        h = _header(rows, ("lat", "lon"))
        if h is None:
            continue
        head = [_norm(c) for c in rows[h]]
        ilat, ilon = _col(head, "latitude", "lat"), _col(head, "longitude", "lon")
        icty = _col(head, "country", "economy")
        ikind = _col(head, "flare type", "type", "segment", "catego")
        iid = _col(head, "flare id", "id")
        years = _year_cols(head)
        iyear = _col(head, "year") if not years else None
        ivol = _col(head, "bcm", "volume", "flared", avoid=("intens",)) if not years else None
        for r in rows[h + 1:]:
            if not r or ilat is None or ilon is None:
                continue
            lat, lon = _num(r[ilat] if ilat < len(r) else None), _num(r[ilon] if ilon < len(r) else None)
            if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            key = (str(r[iid]).strip() if iid is not None and iid < len(r) and r[iid] not in (None, "") else None, round(lat, 4), round(lon, 4))
            s = sites.setdefault(key, {"id": key[0], "lat": round(lat, 4), "lon": round(lon, 4), "country": None, "kind": None, "bcm": {}})
            if icty is not None and icty < len(r) and r[icty]:
                s["country"] = str(r[icty]).strip()
            if ikind is not None and ikind < len(r) and r[ikind]:
                s["kind"] = str(r[ikind]).strip()
            if years:
                for y, i in years.items():
                    v = _num(r[i]) if i < len(r) else None
                    if v is not None and v > 0:
                        s["bcm"][y] = v
            elif iyear is not None and ivol is not None:
                y, v = _num(r[iyear] if iyear < len(r) else None), _num(r[ivol] if ivol < len(r) else None)
                if y and v is not None and v > 0:
                    s["bcm"][int(y)] = v
    return [s for s in sites.values() if s["bcm"]]


def read_countries(path: Path) -> list[tuple[str, str, int, float]]:
    """(country name, indicator, year, value): flare volume (bcm) and intensity (m³ per barrel)."""
    out = []
    for title, rows in _sheets(path):
        h = _header(rows, ("country",)) if _header(rows, ("country",)) is not None else _header(rows, ("economy",))
        if h is None:
            continue
        head = [_norm(c) for c in rows[h]]
        icty = _col(head, "country", "economy")
        sheet_intensity = "intens" in _norm(title)
        years = {}
        for i, hh in enumerate(head):
            m = YEAR.search(hh)
            if m:
                ind = "flare_intensity" if (sheet_intensity or "intens" in hh or "bbl" in hh or "barrel" in hh) else "flare_bcm"
                years[(ind, int(m.group(1)))] = i
        if not years:  # long layout: country, year, volume, intensity
            iyear = _col(head, "year")
            ivol = _col(head, "bcm", "volume", "flared", avoid=("intens",))
            iint = _col(head, "intens", "m3 bbl", "per barrel")
            for r in rows[h + 1:]:
                if not r or icty is None or not r[icty] or iyear is None:
                    continue
                y = _num(r[iyear])
                if not y:
                    continue
                for ind, i in (("flare_bcm", ivol), ("flare_intensity", iint)):
                    v = _num(r[i]) if i is not None and i < len(r) else None
                    if v is not None:
                        out.append((str(r[icty]).strip(), ind, int(y), v))
            continue
        for r in rows[h + 1:]:
            if not r or icty is None or icty >= len(r) or not r[icty]:
                continue
            name = str(r[icty]).strip()
            if _norm(name) in ("total", "world", "global", "grand total"):
                continue
            for (ind, y), i in years.items():
                v = _num(r[i]) if i < len(r) else None
                if v is not None:
                    out.append((name, ind, y, v))
    return out


def flare_features(sites: list[dict], code_of) -> list[dict]:
    feats = []
    for s in sites:
        last = max(s["bcm"])
        prev = s["bcm"].get(last - 1)
        code = code_of(s["country"])
        feats.append(feature({"type": "Point", "coordinates": [s["lon"], s["lat"]]}, {
            "id": f"flare-{s['id']}" if s.get("id") else f"flare-{s['lon']:.4f}_{s['lat']:.4f}", "name": f"Gas flare, {s['country'] or 'unknown country'}", "bcm": round(s["bcm"][last], 4),
            "bcm_before": round(prev, 4) if prev is not None else None, "year": last,
            "first_year": min(s["bcm"]), "kind": s["kind"] or "Not given", "country": code or s["country"]}))
    feats.sort(key=lambda f: -(f["properties"]["bcm"] or 0))
    return feats


class WBGasFlaring(Connector):
    source_id = "wb_gas_flaring"
    switch = "flaring_fetch"
    fetch_every_days = 120
    stage_version = 1

    def default_release(self, fetched_at: datetime) -> str:
        return str(fetched_at.year)

    def release_from_files(self, files: list[Path]) -> str | None:
        years = [int(m) for f in files for m in YEAR.findall(f.name)]
        return str(max(years)) if years else None

    def download(self, raw_dir: Path, release: str) -> str:
        for name in FLARE_FILES.values():
            self.get(FLARE_BASE + name, raw_dir / name, timeout=600)
        return FLARE_PAGE

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(p for p in raw_dir.iterdir() if p.suffix.lower() in (".xlsx", ".xlsm"))
        site_files = [p for p in files if re.search(r"locat|site|individual", p.name, re.I)]
        country_files = [p for p in files if p not in site_files]
        if not files:
            raise ConnectorError(f"wb_gas_flaring: no Excel files in {raw_dir} (save the tracker's two files from {FLARE_PAGE} "
                                 "into var\\manual\\wb_gas_flaring, then run load.bat wb_gas_flaring)")
        codes: dict = {}

        def code_of(name):
            if name not in codes:
                codes[name] = iso3_of(name)
            return codes[name]

        sites = [s for p in site_files for s in read_sites(p)]
        if sites:
            feats = flare_features(sites, code_of)
            self.layers = [{"layer_id": "gas_flares", "name": "Gas flares", "kind": "point", "feature_count": len(feats),
                            "description": "Gas burnt off at each flare seen by the VIIRS satellites, billion m³ a year (World Bank Global Gas Flaring Tracker).",
                            "geojson": collection(feats)}]
        rows = [(code_of(n), ind, y, v) for p in country_files for n, ind, y, v in read_countries(p)]
        rows = [r for r in rows if r[0]]
        if not rows and sites:  # no country file: add the flares up
            add: dict[tuple[str, int], float] = defaultdict(float)
            for s in sites:
                c = code_of(s["country"])
                for y, v in s["bcm"].items():
                    if c:
                        add[(c, y)] += v
            rows = [(c, "flare_bcm", y, round(v, 4)) for (c, y), v in add.items()]
        if not rows and not sites:
            raise ConnectorError("wb_gas_flaring: no flares or country figures read (has the file layout changed? see Data status)")
        con.execute("CREATE TABLE flare (source_code VARCHAR, indicator_id VARCHAR, period_start DATE, value DOUBLE)")
        con.executemany("INSERT INTO flare VALUES (?, ?, ?, ?)", sorted({(c, i, date(y, 1, 1), v) for c, i, y, v in rows}))
        note = ("World Bank Global Gas Flaring Tracker, from VIIRS satellite measurements by the Colorado School of Mines' "
                "Earth Observation Group. Flares too small or hidden by cloud all year are missed.")
        self.listed_indicators = [
            indicator("flare_bcm", "Gas flared", "Natural gas burnt off at oil and gas sites, measured from space.", "bcm", "energy",
                      self.source_id, "gas flared", decimals=2, notes=note, aggregation={"method": "sum"}, bounds=(0, 500)),
            indicator("flare_intensity", "Gas flaring intensity", "Gas flared for each barrel of oil produced.", "m³ per barrel",
                      "energy", self.source_id, "flaring intensity", decimals=1, notes=note, aggregation={"method": "none"}, bounds=(0, 10000)),
        ]
        log.info("wb_gas_flaring: %s flares, %s country figures", len(sites), len(rows))
        return (f"SELECT {sql_str(self.source_id)} AS source_id, {sql_str(vintage)} AS vintage, 'iso3' AS scheme, source_code, "
                "indicator_id, period_start, 'A' AS freq, '' AS breakdown, 'central' AS variant, value, 'E' AS status FROM flare")


# ----------------------------------------------------------------------------- mines
def wkb_box(b: bytes) -> tuple[float, float, float, float] | None:
    """(west, south, east, north) of a WKB Polygon or MultiPolygon (2D, Z or M dropped)."""
    xs: list[float] = []
    ys: list[float] = []

    def read(i: int) -> int:
        order = "<" if b[i] == 1 else ">"
        (t,) = struct.unpack_from(order + "I", b, i + 1)
        dims = 3 if (t // 1000) in (1, 2) or t & 0x80000000 or t & 0x40000000 else 4 if t // 1000 == 3 else 2
        base = (t & 0xFFFF) % 1000
        i += 5
        if base == 3:
            (rings,) = struct.unpack_from(order + "I", b, i)
            i += 4
            for _ in range(rings):
                (n,) = struct.unpack_from(order + "I", b, i)
                i += 4
                pts = struct.unpack_from(order + "d" * (n * dims), b, i)
                xs.extend(pts[0::dims])
                ys.extend(pts[1::dims])
                i += 8 * n * dims
            return i
        if base == 6:
            (n,) = struct.unpack_from(order + "I", b, i)
            i += 4
            for _ in range(n):
                i = read(i)
            return i
        raise ValueError(f"geometry type {t}")
    try:
        read(0)
    except (ValueError, struct.error):
        return None
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


OUTLINE_STEP = 0.0002  # degrees (about 20 m): points of a mine's outline closer than this to the last kept one are dropped


def wkb_polygons(b: bytes, step: float = OUTLINE_STEP) -> dict | None:
    """A WKB Polygon or MultiPolygon as GeoJSON, thinned (points within `step` of the last kept
    one dropped) and rounded to 5 decimals; rings left with under 4 points are dropped."""
    polys: list = []

    def ring(pts: tuple, dims: int) -> list | None:
        out: list = []
        for k in range(0, len(pts), dims):
            x, y = round(pts[k], 5), round(pts[k + 1], 5)
            if not out or abs(x - out[-1][0]) >= step or abs(y - out[-1][1]) >= step:
                out.append([x, y])
        if out and out[0] != out[-1]:
            out.append(out[0])
        return out if len(out) >= 4 else None

    def read(i: int) -> int:
        order = "<" if b[i] == 1 else ">"
        (t,) = struct.unpack_from(order + "I", b, i + 1)
        dims = 3 if (t // 1000) in (1, 2) or t & 0x80000000 or t & 0x40000000 else 4 if t // 1000 == 3 else 2
        base = (t & 0xFFFF) % 1000
        i += 5
        if base == 3:
            (rings,) = struct.unpack_from(order + "I", b, i)
            i += 4
            poly = []
            for _ in range(rings):
                (n,) = struct.unpack_from(order + "I", b, i)
                i += 4
                r = ring(struct.unpack_from(order + "d" * (n * dims), b, i), dims)
                i += 8 * n * dims
                if r:
                    poly.append(r)
            if poly:
                polys.append(poly)
            return i
        if base == 6:
            (n,) = struct.unpack_from(order + "I", b, i)
            i += 4
            for _ in range(n):
                i = read(i)
            return i
        raise ValueError(f"geometry type {t}")
    try:
        read(0)
    except (ValueError, struct.error):
        return None
    if not polys:
        return None
    return {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {"type": "MultiPolygon", "coordinates": polys}


def read_mines(path: Path, shapes: bool = False) -> list[dict]:
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        tables = con.execute("SELECT table_name, column_name FROM gpkg_geometry_columns").fetchall()
        table, gcol = next(((t, g) for t, g in tables if "mining" in t.lower() or "polygon" in t.lower()), tables[0] if tables else (None, None))
        if not table:
            raise ConnectorError(f"mining_polygons: no geometry table in {path.name}")
        cols = {r[1].upper(): r[1] for r in con.execute(f'PRAGMA table_info("{table}")').fetchall()}
        want = [cols[c] for c in ("ISO3_CODE", "COUNTRY_NAME", "AREA") if c in cols]
        out = []
        for i, row in enumerate(con.execute(f'SELECT "{gcol}", {", ".join(chr(34) + c + chr(34) for c in want)} FROM "{table}"')):
            if not row[0]:
                continue
            wkb = _gpkg_wkb(row[0])
            box = wkb_box(wkb)
            if not box:
                continue
            r = {k.upper(): v for k, v in zip(want, row[1:])}
            m = {"id": f"m{i}", "lon": round((box[0] + box[2]) / 2, 5), "lat": round((box[1] + box[3]) / 2, 5),
                 "box": [round(v, 5) for v in box], "iso3": r.get("ISO3_CODE"), "country": r.get("COUNTRY_NAME"),
                 "km2": round(float(r.get("AREA") or 0), 4)}
            if shapes:
                m["geom"] = wkb_polygons(wkb)
            out.append(m)
        return out
    finally:
        con.close()


class MiningPolygons(Connector):
    source_id = "mining_polygons"
    switch = "mines_fetch"
    fetch_every_days = 365
    stage_version = 2  # 2: the outlines themselves too (geo_features layer mine_outlines, drawn close in)

    def default_release(self, fetched_at: datetime) -> str:
        return "2.0"

    def release_from_files(self, files: list[Path]) -> str | None:
        return "2.0"

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(MINES_URL, raw_dir / "global_mining_polygons_v2.gpkg", timeout=1800)
        return MINES_PAGE

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.gpkg"))
        if not files:
            raise ConnectorError(f"mining_polygons: no .gpkg in {raw_dir} (save the GeoPackage from {MINES_PAGE} "
                                 "into var\\manual\\mining_polygons, then run load.bat mining_polygons)")
        mines = read_mines(files[0], shapes=True)
        if not mines:
            raise ConnectorError("mining_polygons: no mines read")
        codes: dict = {}

        def code_of(m):
            k = m["iso3"] or m["country"]
            if k not in codes:
                codes[k] = iso3_of(k)
            return codes[k]

        feats = [feature({"type": "Point", "coordinates": [m["lon"], m["lat"]]}, {
            "id": f"mine-{m['lon']:.4f}_{m['lat']:.4f}", "name": f"Mine, {m['country'] or m['iso3'] or 'unknown country'}", "km2": m["km2"], "ha": round(m["km2"] * 100, 1),
            "box": m["box"], "country": code_of(m) or m["iso3"]}) for m in mines]
        feats.sort(key=lambda f: -(f["properties"]["km2"] or 0))
        # The outlines themselves, for the map close in (rank 1: a square kilometre and more, 2: 10 ha, 3: the rest).
        outlines = [("mine_outlines", m["id"], f"Mine, {m['country'] or m['iso3'] or 'unknown country'}",
                     1 if m["km2"] >= 1 else 2 if m["km2"] >= 0.1 else 3, {"ha": round(m["km2"] * 100, 1)}, [code_of(m) or ""], m["geom"])
                    for m in mines if m.get("geom")]
        self.history_queries = {"geo_features": stage_geo(con, outlines)}
        for m in mines:
            m.pop("geom", None)
        self.layers = [{"layer_id": "mines", "name": "Mines", "kind": "point", "feature_count": len(feats),
                        "description": "Mines outlined by hand from satellite pictures, sized by area (Maus et al. 2022, version 2).",
                        "geojson": collection(feats)}]
        tot: dict[str, float] = defaultdict(float)
        for m in mines:
            c = code_of(m)
            if c:
                tot[c] += m["km2"]
        con.execute("CREATE TABLE mines (source_code VARCHAR, indicator_id VARCHAR, period_start DATE, value DOUBLE)")
        con.executemany("INSERT INTO mines VALUES (?, ?, ?, ?)", [(c, "mine_area_km2", date(2019, 1, 1), round(v, 2)) for c, v in tot.items()])
        self.listed_indicators = [indicator(
            "mine_area_km2", "Land used by mines", "Area of mines (pits, waste heaps, tailings, plants) outlined from satellite pictures "
            "of about 2019.", "km²", "resources", self.source_id, "mine area", decimals=1, aggregation={"method": "sum"},
            notes="Maus et al. 2022, global-scale mining polygons version 2 (PANGAEA, CC BY-SA 4.0). Small and underground mines are missed.")]
        log.info("mining_polygons: %s mines in %s countries", len(mines), len(tot))
        return (f"SELECT {sql_str(self.source_id)} AS source_id, {sql_str(vintage)} AS vintage, 'iso3' AS scheme, source_code, "
                "indicator_id, period_start, 'A' AS freq, '' AS breakdown, 'central' AS variant, value, 'E' AS status FROM mines")
