"""Land, cities and trees (version 4, PR 6). Each is switchable in Settings > Land.
FAOSTAT's land use, live animals and area harvested come with the faostat source (sectors.py).

hyde_land
    HYDE 3.3 (Utrecht University / PBL), cropland and grazing land by country back to 1700,
    as Our World in Data publishes it (charts cropland-area and grazing-land), or HYDE's own
    country tables (*_c.txt, km²) saved by hand. Figures before 1961 are modelled from
    population and old maps; the source is graded exploratory and the Land page draws it
    dashed.

ghsl_ucdb
    The GHSL Urban Centre Database (European Commission JRC), R2024A (people and built-up area
    for about 11,000 urban centres, 1975 to 2025 and a 2030 projection) or the older R2019A
    (1975 to 2015). Stored as figures for the matching GeoNames city (city_series) and as one
    outline per centre (geo_features layer urban_centres, props with every year).

gfw_treecover
    Global Forest Watch country statistics (Hansen/UMD tree cover): tree cover in 2000 and
    2010 and the tree cover lost each year since 2001, at 30% canopy.

council_trees
    Street and park trees that councils list one by one: Auckland first (Auckland Council's
    open data, read a page of 2,000 at a time, a second apart), or lists saved by hand in
    var/manual/council_trees (CSV or GeoJSON; the file name starts with the council).
    Stored as points (geo_features layer street_trees) with species and planting year.

nz_lcdb
    New Zealand's Land Cover Database (Manaaki Whenua, LRIS portal; saved by hand because
    the portal needs a free login): the area in each class at each survey year, nationally
    and by region (when a regional council boundary file is saved beside it), the area that
    changed from each class to each other between surveys, and a map of the changes.

ghsl_pop
    GHS-POP R2023A (European Commission JRC), people in every 30 arc-second square for 2025,
    added up into 1°, 0.25° and 0.1° squares for the map's population grid layer (geo_features
    layer pop_grid, rank = the grid).

farm_grid
    Where crops grow and farm animals are kept, in squares of about 10 km: MapSPAM 2020 (IFPRI; the
    land of 46 crops) and FAO's Gridded Livestock of the World 4 for 2020 (six animals), kept as
    compressed grids (history table farm_grids) for the map's Crops and animals layer.

nz_forestry
    New Zealand forestry and farm-to-forest tables saved by hand (MPI National Exotic Forest
    Description, new planting, Emissions Trading Scheme forest registrations, whole farms sold
    for forestry): any table with a year column and figures, matched by its headings.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb
import httpx
from worldmodel_contract.land import COUNCILS, LCDB_CLASSES, lcdb_code, nz_region

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.cities import _values_table
from worldmodel_data.connectors.tabular import (
    Rows,
    entity_for,
    indicator,
    is_country,
    key,
    num,
    xlsx_rows,
)
from worldmodel_data.connectors.transport import iso3_of, read_table, stage_geo

log = logging.getLogger(__name__)
THIS_YEAR = date.today().year


# ----------------------------------------------------------------------------- projections
def nztm_to_lonlat(e: float, n: float) -> tuple[float, float]:
    """NZTM2000 (EPSG:2193) easting and northing to longitude and latitude (GRS80, Snyder's inverse)."""
    a, f = 6378137.0, 1 / 298.257222101
    k0, lon0, fe, fn = 0.9996, math.radians(173.0), 1_600_000.0, 10_000_000.0
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    m = (n - fn) / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    c1 = ep2 * math.cos(p1) ** 2
    t1 = math.tan(p1) ** 2
    n1 = a / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    r1 = a * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    d = (e - fe) / (n1 * k0)
    lat = p1 - (n1 * math.tan(p1) / r1) * (d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
                                           + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720)
    lon = lon0 + (d - (1 + 2 * t1 + c1) * d ** 3 / 6 + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120) / math.cos(p1)
    return math.degrees(lon), math.degrees(lat)


def mollweide_to_lonlat(x: float, y: float, r: float = 6378137.0) -> tuple[float, float]:
    """World Mollweide (ESRI:54009, sphere) to longitude and latitude."""
    s2 = math.sqrt(2)
    th = math.asin(max(-1.0, min(1.0, y / (r * s2))))
    lat = math.asin(max(-1.0, min(1.0, (2 * th + math.sin(2 * th)) / math.pi)))
    c = math.cos(th)
    lon = math.pi * x / (2 * r * s2 * c) if abs(c) > 1e-12 else 0.0
    return math.degrees(lon), math.degrees(lat)


def reproject(geom, fn):
    """A shapely geometry with each point passed through fn(x, y) -> (lon, lat)."""
    import numpy as np
    import shapely

    return shapely.transform(geom, lambda xy: np.array([fn(x, y) for x, y in xy], dtype=float).reshape(-1, 2))


def _proj_of(srs_text: str, srs_id: int | None):
    t = (srs_text or "").lower()
    if srs_id == 2193 or "nztm" in t or "new zealand transverse" in t:
        return nztm_to_lonlat
    if srs_id == 54009 or "mollweide" in t:
        return mollweide_to_lonlat
    return None


# ----------------------------------------------------------------------------- GeoPackage
def gpkg_geometry(blob):
    """A shapely geometry from a GeoPackage geometry blob (GP header, envelope, then WKB)."""
    from shapely import wkb

    if not blob or bytes(blob[:2]) != b"GP":
        return None
    flags = blob[3]
    if flags & 0b10000:  # empty
        return None
    env = (flags >> 1) & 0b111
    size = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}.get(env, 0)
    return wkb.loads(bytes(blob[8 + size:]))


def gpkg_layers(path: Path) -> dict[str, dict]:
    """Each feature table in a GeoPackage: its columns, geometry column and projection."""
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        geo = {r[0]: (r[1], r[2]) for r in con.execute("SELECT table_name, column_name, srs_id FROM gpkg_geometry_columns")}
        srs = {r[0]: r[1] or "" for r in con.execute("SELECT srs_id, definition FROM gpkg_spatial_ref_sys")}
        tables = [r[0] for r in con.execute("SELECT table_name FROM gpkg_contents")]
        out = {}
        for t in tables:
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')]
            gcol, sid = geo.get(t, (None, None))
            out[t] = {"columns": cols, "geom": gcol, "proj": _proj_of(srs.get(sid, ""), sid) if gcol else None, "srs_id": sid}
        return out
    finally:
        con.close()


def gpkg_rows(path: Path, table: str, columns: list[str]):
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        sel = ", ".join(f'"{c}"' for c in columns)
        yield from con.execute(f'SELECT {sel} FROM "{table}"')
    finally:
        con.close()


def _unzip(path: Path, suffixes: tuple[str, ...], into: Path) -> list[Path]:
    out = []
    with zipfile.ZipFile(path) as zf:
        for n in zf.namelist():
            if n.lower().endswith(suffixes) and not n.startswith("__MACOSX"):
                t = into / n.replace("/", "_")
                with zf.open(n) as src, open(t, "wb") as dst:
                    while chunk := src.read(1 << 20):
                        dst.write(chunk)
                out.append(t)
    return out


# ----------------------------------------------------------------------------- HYDE
OWID = "https://ourworldindata.org/grapher/"
OWID_QUERY = "?v=1&csvType=full&useColumnShortNames=false"
HYDE_CHARTS = {"cropland-area": "hyde_cropland_ha", "grazing-land": "hyde_grazing_ha"}
HYDE_FILES = {"cropland": "hyde_cropland_ha", "grazing": "hyde_grazing_ha", "pasture": "hyde_pasture_ha",
              "rangeland": "hyde_rangeland_ha", "uopp": "hyde_builtup_ha"}
HYDE_FROM = 1700


def hyde_txt(text: str) -> list[tuple[str, int, float]]:
    """(m49 code, year, km²) from a HYDE country table: a header of years (1700AD, 1700, 10000BC)
    and a row per country starting with its UN number."""
    lines = [ln.split() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    years = []
    for tok in lines[0][1:]:
        m = re.fullmatch(r"(\d+)\s*(AD|BC)?", tok, re.IGNORECASE)
        years.append(None if not m else -int(m[1]) if (m[2] or "").upper() == "BC" else int(m[1]))
    out = []
    for parts in lines[1:]:
        code = parts[0]
        if not re.fullmatch(r"\d+", code):
            continue
        for y, v in zip(years, parts[1:]):
            val = num(v)
            if y is not None and val is not None:
                out.append((code, y, val))
    return out


class HYDELand(Connector):
    source_id = "hyde_land"
    switch = "land_history_fetch"
    fetch_every_days = 365
    pause_seconds = 1.0

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        got = []
        for i, slug in enumerate(HYDE_CHARTS):
            if i:
                time.sleep(self.pause_seconds)
            try:
                self.get(f"{OWID}{slug}.csv{OWID_QUERY}", raw_dir / f"{slug}.csv")
                got.append(slug)
            except ConnectorError as exc:
                log.warning("hyde_land: %s skipped (%s)", slug, exc)
        if not got:
            raise ConnectorError("hyde_land: neither HYDE chart could be downloaded from Our World in Data")
        return " ".join(OWID + s for s in got)

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows = Rows()
        for p in sorted(raw_dir.iterdir()):
            name = p.stem.lower()
            if p.suffix.lower() == ".csv" and name in HYDE_CHARTS:
                ind = HYDE_CHARTS[name]
                with p.open(encoding="utf-8-sig", newline="") as f:
                    rd = csv.reader(f)
                    head = [h.lower() for h in next(rd)]
                    if "year" not in head:
                        continue
                    ci, yi = head.index("code") if "code" in head else None, head.index("year")
                    vi = next(i for i, h in enumerate(head) if h not in ("entity", "code", "year"))
                    for r in rd:
                        y, v = num(r[yi]), num(r[vi]) if vi < len(r) else None
                        ent = entity_for("iso3", r[ci]) if ci is not None else None
                        if y is None or v is None or not is_country(ent) or y < HYDE_FROM:
                            continue
                        rows.add("iso3", ent, ind, int(y), v)
            elif p.suffix.lower() == ".txt":
                ind = next((i for k, i in HYDE_FILES.items() if name.startswith(k)), None)
                if not ind or not name.endswith("_c"):
                    continue
                for code, y, km2 in hyde_txt(p.read_text(encoding="latin-1", errors="replace")):
                    ent = entity_for("m49", code)
                    if is_country(ent) and y >= HYDE_FROM:
                        rows.add("iso3", ent, ind, y, km2 * 100)
        if not len(rows):
            raise ConnectorError(f"hyde_land: no HYDE figures in {raw_dir}")
        # Grazing from pasture and rangeland when only those were saved
        have = {r[2] for r in rows.rows}
        if "hyde_grazing_ha" not in have and {"hyde_pasture_ha", "hyde_rangeland_ha"} & have:
            sums: dict[tuple, float] = defaultdict(float)
            for r in rows.rows:
                if r[2] in ("hyde_pasture_ha", "hyde_rangeland_ha"):
                    sums[(r[1], r[3].year)] += r[5]
            for (ent, y), v in sums.items():
                rows.add("iso3", ent, "hyde_grazing_ha", y, v)
        names = {"hyde_cropland_ha": ("Cropland, long run (HYDE)", "Land used for crops"),
                 "hyde_grazing_ha": ("Grazing land, long run (HYDE)", "Pasture and rangeland grazed by livestock"),
                 "hyde_pasture_ha": ("Pasture, long run (HYDE)", "Managed pasture"),
                 "hyde_rangeland_ha": ("Rangeland, long run (HYDE)", "Natural grassland grazed by livestock"),
                 "hyde_builtup_ha": ("Built-up land, long run (HYDE)", "Land under towns and cities")}
        used = {r[2] for r in rows.rows}
        self.listed_indicators = [
            indicator(i, n, f"{d}, in hectares, from {HYDE_FROM} (HYDE 3.3). Before FAOSTAT starts in 1961 these are "
                      "modelled from population and historical maps, so treat them as rough.", "ha", "land", self.source_id,
                      i, decimals=0, bounds=(0, 2e10), aggregation={"method": "sum"}, default_on=False,
                      notes="HYDE 3.3 (Klein Goldewijk et al.), via Our World in Data.")
            for i, (n, d) in names.items() if i in used]
        return rows.stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- GHSL urban centres
# Tried in order. In late 2026 the JRC moved the R2024A files one folder down (GHS_UCDB_GLOBE_R2024A/
# GHS_UCDB_GLOBE_R2024A/V1-n/) and renamed the R2019A zip with its version; the old addresses stay last.
_GHSL = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/"
GHSL_URLS = [
    _GHSL + "GHS_UCDB_GLOBE_R2024A/GHS_UCDB_GLOBE_R2024A/V1-1/GHS_UCDB_GLOBE_R2024A_V1_1.zip",
    _GHSL + "GHS_UCDB_GLOBE_R2024A/GHS_UCDB_GLOBE_R2024A/V1-2/GHS_UCDB_GLOBE_R2024A_V1_2.zip",
    _GHSL + "GHS_UCDB_GLOBE_R2024A/V1-1/GHS_UCDB_GLOBE_R2024A_V1_1.zip",
    _GHSL + "GHS_STAT_UCDB2015MT_GLOBE_R2019A/V1-2/GHS_STAT_UCDB2015MT_GLOBE_R2019A_V1_2.zip",
    _GHSL + "GHS_STAT_UCDB2015MT_GLOBE_R2019A/V1-2/GHS_STAT_UCDB2015MT_GLOBE_R2019A.zip",
]
# Only the plain totals (GH_POP_TOT_1975, POP_2015, P75): the R2024A themes also hold POP/BUS columns
# for people exposed to hazards (EX_010_POP_1975) that must not be read as the city's population.
POP_COL = re.compile(r"^(?:G[HC]_)?POP(?:_TOT)?_(\d{4})$|^P(\d{2})$", re.IGNORECASE)
BUILT_COL = re.compile(r"^(?:G[HC]_)?BU[SA]?(?:_TOT)?_(\d{4})$|^B(\d{2})$", re.IGNORECASE)
# Of the R2024A themes only these hold what the app reads (the others have hundreds of columns each).
GHSL_SKIP_THEMES = re.compile(r"_THEME_(?!GENERAL|GHSL_)|centroid", re.IGNORECASE)  # centroids: points in metres


def _year2(s: str) -> int:
    y = int(s)
    return y if y > 100 else (1900 + y if y >= 50 else 2000 + y)


def ghsl_centres(path: Path) -> list[dict]:
    """Urban centres from a GHSL UCDB GeoPackage: id, name, country, lon/lat, pop {year: people},
    built {year: km²}, area km², and the outline (shapely, lon/lat). Tables are joined on the
    centre id; columns are found by their name patterns, which differ between releases."""
    from shapely.geometry import shape  # noqa: F401 - shapely is needed below

    layers = gpkg_layers(path)
    centres: dict[str, dict] = {}
    for table, info in layers.items():
        if GHSL_SKIP_THEMES.search(table):
            continue
        cols = info["columns"]
        # The 2026 V1-1 file starts every column name with a byte-order mark ("\ufeffID_UC_G0").
        bare = {c: c.lstrip("\ufeff").strip() for c in cols}

        def col(pattern: str, full: bool = False) -> str | None:
            f = re.fullmatch if full else re.search
            return next((c for c in cols if f(pattern, bare[c], re.IGNORECASE)), None)

        idc = col(r"^ID_UC")
        if not idc:
            continue
        name_c = col(r"UCN_MAI|UC_NM_MN")
        iso_c = col(r"CNT_ISO|CTR_MN_ISO")
        cname_c = col(r"CNT_GAD|CTR_MN_NM|CNT_NAM")
        lat_c = col(r"GCPNT_LAT")
        lon_c = col(r"GCPNT_LON")
        area_c = col(r"(?:GC_UCA_KM2_\d{4}|AREA|UC_AREA_KM2)", full=True)
        pops = {c: _year2(m[1] or m[2]) for c in cols if (m := POP_COL.search(bare[c]))}
        built = {c: _year2(m[1] or m[2]) for c in cols if (m := BUILT_COL.search(bare[c]))}
        want = [idc] + [c for c in (name_c, iso_c, cname_c, lat_c, lon_c, area_c, info["geom"]) if c] + list(pops) + list(built)
        for r in gpkg_rows(path, table, want):
            row = {k: v.lstrip("\ufeff").strip() if isinstance(v, str) else v for k, v in zip(want, r)}
            cid = str(row[idc]).split(".")[0]
            c = centres.setdefault(cid, {"id": cid, "pop": {}, "built": {}})
            if name_c and row.get(name_c):
                c["name"] = str(row[name_c])
            if iso_c and row.get(iso_c):
                c["iso"] = str(row[iso_c]).split(";")[0].strip()
            if cname_c and row.get(cname_c):
                c.setdefault("country_name", str(row[cname_c]).split(";")[0].strip())
            if lat_c and num(row.get(lat_c)) is not None:
                c["lat"], c["lon"] = num(row[lat_c]), num(row[lon_c])
            if area_c and num(row.get(area_c)):
                c["area"] = num(row[area_c])
            for col, y in pops.items():
                if num(row.get(col)) is not None:
                    c["pop"][y] = num(row[col])
            for col, y in built.items():
                if num(row.get(col)) is not None:
                    c["built"][y] = num(row[col])
            if info["geom"] and row.get(info["geom"]) and "outline" not in c:
                g = gpkg_geometry(row[info["geom"]])
                if g is not None and info["proj"]:
                    g = reproject(g, info["proj"])
                c["outline"] = g
    out = []
    vals = [v for c in centres.values() for v in c["built"].values() if v]
    in_m2 = bool(vals) and sorted(vals)[len(vals) // 2] > 1e5  # built-up given in m² (median far above any km² figure)
    for c in centres.values():
        if not c["pop"]:
            continue
        if in_m2:
            c["built"] = {y: v / 1e6 for y, v in c["built"].items()}
        g = c.get("outline")
        if g is not None and (c.get("lat") is None):
            pt = g.representative_point()
            c["lon"], c["lat"] = pt.x, pt.y
        if g is not None and not c.get("area"):
            c["area"] = None
        out.append(c)
    return out


def ghsl_csv(path: Path) -> list[dict]:
    """Urban centres from the R2019A table (GHS_STAT_UCDB2015MT_GLOBE_R2019A*.csv), without outlines."""
    text = path.read_text(encoding="latin-1", errors="replace")
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        cid = r.get("ID_HDC_G0") or r.get("ID_UC_G0")
        if not cid:
            continue
        pops = {_year2(m[1] or m[2]): num(v) for k, v in r.items() if k and (m := POP_COL.search(k)) and num(v) is not None}
        built = {_year2(m[1] or m[2]): num(v) for k, v in r.items() if k and (m := BUILT_COL.search(k)) and num(v) is not None}
        if not pops:
            continue
        out.append({"id": str(cid).split(".")[0], "name": r.get("UC_NM_MN"), "iso": r.get("CTR_MN_ISO"),
                    "lat": num(r.get("GCPNT_LAT")), "lon": num(r.get("GCPNT_LON")), "area": num(r.get("AREA")),
                    "pop": pops, "built": built})
    return out


class GHSLUrbanCentres(Connector):
    source_id = "ghsl_ucdb"
    switch = "land_cities_fetch"
    fetch_every_days = 365

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        n = " ".join(p.name for p in files)
        m = re.search(r"R(20\d\d)A", n)
        return m[1] if m else None

    def download(self, raw_dir: Path, release: str) -> str:
        last = None
        for url in GHSL_URLS:
            try:
                self.get(url, raw_dir / url.rsplit("/", 1)[-1])
                return url
            except ConnectorError as exc:
                last = exc
                log.warning("ghsl_ucdb: %s not fetched (%s)", url, exc)
        raise ConnectorError(f"ghsl_ucdb: the Urban Centre Database could not be downloaded ({last})")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        tmp = Path(tempfile.mkdtemp(prefix="ghsl_"))
        try:
            files = [p for p in raw_dir.iterdir() if p.suffix.lower() in (".gpkg", ".csv")]
            for z in raw_dir.glob("*.zip"):
                files += _unzip(z, (".gpkg", ".csv"), tmp)
            centres = []
            for p in sorted(files, key=lambda p: p.suffix.lower() != ".gpkg"):
                if p.suffix.lower() == ".gpkg":
                    centres = ghsl_centres(p)
                elif not centres and "ucdb" in p.name.lower():
                    centres = ghsl_csv(p)
                if centres:
                    break
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)
        if not centres:
            raise ConnectorError(f"ghsl_ucdb: no urban centres read from {raw_dir}")
        city, geo = [], []
        for c in centres:
            ent = entity_for("iso3", (c.get("iso") or "").upper()) or iso3_of(c.get("country_name"))
            if not ent:
                continue
            name = c.get("name") or f"Urban centre {c['id']}"
            years = sorted(c["pop"])
            for y in years:
                st = "P" if y > THIS_YEAR else "E"
                city.append((name, ent, c.get("lat"), c.get("lon"), "ghsl_population", y, st, c["pop"][y]))
                b = c["built"].get(y)
                if b:
                    city.append((name, ent, c.get("lat"), c.get("lon"), "ghsl_built_km2", y, st, b))
                    city.append((name, ent, c.get("lat"), c.get("lon"), "ghsl_density", y, st, c["pop"][y] / b))
            g = c.get("outline")
            if g is not None:
                g = g.simplify(0.002, preserve_topology=True)
                now = max((y for y in years if y <= THIS_YEAR), default=years[-1])
                first = years[0]
                p_now, p_first = c["pop"][now], c["pop"][first]
                props = {"country": ent, "pop": {str(y): round(v) for y, v in c["pop"].items()},
                         "built": {str(y): round(v, 2) for y, v in c["built"].items()}, "area": c.get("area"),
                         "now": now, "first": first, "people": round(p_now),
                         "growth": round((p_now / p_first - 1) * 100, 1) if p_first else None,
                         "lat": c.get("lat"), "lon": c.get("lon")}
                rank = 1 if p_now >= 1e6 else 2 if p_now >= 3e5 else 3
                geo.append(("urban_centres", c["id"], name, rank, props, [ent], json.loads(json.dumps(g.__geo_interface__))))
        self.city_values_query = _values_table(con, city)
        if geo:
            self.history_queries = {"geo_features": stage_geo(con, geo)}
        log.info("ghsl_ucdb: %s urban centres, %s with outlines", len(centres), len(geo))
        return Rows().stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- GHSL population grid
# GHS-POP R2023A: people in every 30 arc-second square (about 1 km), here for 2025. Read a band at a
# time (never the whole 3.7 GB grid at once) and added up into three grids of map points: 1° squares
# for the whole world, 0.25° from about a region's zoom, and 0.1° (only squares of 1,000 people or
# more) closer in. Stored as geo_features layer pop_grid, rank = the grid (1, 2, 3).
POP_GRID_URLS = [
    _GHSL + "GHS_POP_GLOBE_R2023A/GHS_POP_E2025_GLOBE_R2023A_4326_30ss/V1-0/GHS_POP_E2025_GLOBE_R2023A_4326_30ss_V1_0.zip",
]
POP_GRIDS = [(1, 1.0, 1), (2, 0.25, 1), (3, 0.1, 1000)]  # rank, square size in degrees, fewest people kept


def pop_grid_cells(path: Path, grids=POP_GRIDS) -> list[tuple[int, float, float, float]]:
    """(rank, lon, lat, people) for every square with people, from a population GeoTIFF in degrees."""
    import numpy as np
    import rasterio
    from rasterio.windows import Window

    out = []
    with rasterio.open(path) as src:
        t = src.transform
        px = abs(t.a)
        ks = {rank: max(1, round(size / px)) for rank, size, _ in grids}
        step = math.lcm(*ks.values())  # rows a band: whole squares of every grid
        nodata = src.nodata
        for r0 in range(0, src.height, step):
            h = min(step, src.height - r0)
            a = src.read(1, window=Window(0, r0, src.width, h)).astype("float64")
            if nodata is not None:
                a[a == nodata] = 0
            a[~np.isfinite(a) | (a < 0)] = 0
            if not a.any():
                continue
            for rank, _, least in grids:
                k = ks[rank]
                hh, ww = (h // k) * k, (src.width // k) * k
                if not hh:
                    continue
                sums = a[:hh, :ww].reshape(hh // k, k, ww // k, k).sum(axis=(1, 3))
                for i, j in zip(*np.nonzero(sums >= max(least, 0.5))):
                    lon = t.c + (j * k + k / 2) * t.a
                    lat = t.f + (r0 + i * k + k / 2) * t.e
                    out.append((rank, round(lon, 4), round(lat, 4), float(sums[i, j])))
    return out


class GHSLPopGrid(Connector):
    source_id = "ghsl_pop"
    switch = "pop_grid_fetch"
    fetch_every_days = 365

    def default_release(self, fetched_at: datetime) -> str:
        return "R2023A"

    def release_from_files(self, files: list[Path]) -> str | None:
        m = re.search(r"R(20\d\d)A", " ".join(p.name for p in files))
        return f"R{m[1]}A" if m else None

    def download(self, raw_dir: Path, release: str) -> str:
        last = None
        for url in POP_GRID_URLS:
            try:
                self.get(url, raw_dir / url.rsplit("/", 1)[-1], timeout=1800)
                return url
            except ConnectorError as exc:
                last = exc
                log.warning("ghsl_pop: %s not fetched (%s)", url, exc)
        raise ConnectorError(f"ghsl_pop: the population grid could not be downloaded ({last})")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        tmp = Path(tempfile.mkdtemp(prefix="ghslpop_"))
        try:
            tifs = [p for p in raw_dir.iterdir() if p.suffix.lower() in (".tif", ".tiff")]
            for z in raw_dir.glob("*.zip"):
                if not tifs:
                    tifs = _unzip(z, (".tif", ".tiff"), tmp)
            if not tifs:
                raise ConnectorError(f"ghsl_pop: no population GeoTIFF in {raw_dir}")
            cells = pop_grid_cells(sorted(tifs, key=lambda p: -p.stat().st_size)[0])
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)
        if not cells:
            raise ConnectorError("ghsl_pop: the grid held no people")
        size = {rank: s for rank, s, _ in POP_GRIDS}
        geo = [("pop_grid", f"{rank}:{lon}:{lat}", "", rank, {"people": round(people), "deg": size[rank]}, [],
                {"type": "Point", "coordinates": [lon, lat]}) for rank, lon, lat, people in cells]
        self.history_queries = {"geo_features": stage_geo(con, geo)}
        log.info("ghsl_pop: %s squares with people (%s)", len(geo),
                 ", ".join(f"{s}°: {sum(1 for c in cells if c[0] == r):,}" for r, s, _ in POP_GRIDS))
        return Rows().stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- crops and farm animals on a grid
# MapSPAM 2020 V2r2 (IFPRI, CC BY 4.0): the land each of 46 crops takes in every 5 arc-minute square (physical
# area, hectares, all farming systems), from the Dropbox copies the MapSPAM site links to (Harvard Dataverse
# asks for a guestbook form first). FAO's Gridded Livestock of the World 4 for 2020 (CC BY 4.0): head of cattle,
# buffalo, sheep, goats, pigs and chickens per km² in the same squares. Kept as one byte a square in bands of
# 5 degrees (history table farm_grids), with the crop with the most land and the animal with the most
# livestock units in each square worked out here.
SPAM_URLS = [
    "https://www.dropbox.com/scl/fi/ubus2gp4u09133trryaai/spam2020V2r2_global_physical_area.geotiff.zip"
    "?rlkey=5wzkn6dtyqq8g8i2xpy49f5wp&dl=1",
    "https://www.dropbox.com/scl/fi/r1c4fmky9hhz97bhsvou4/spam2020V2r0_global_physical_area.geotiff.zip"
    "?rlkey=wdhsdftegjxakqox90cpoi5se&dl=1",
]
GLW_URL = "https://storage.googleapis.com/fao-gismgr-glw4-2020-data/DATA/GLW4-2020/MAPSET/D-DA/GLW4-2020.D-DA.{code}.tif"
# MapSPAM physical area files: ..._A_<CROP>_<TECH>.tif, where TECH is TA (all ways of farming) in SPAM 2020,
# A in older releases; I, H, L, S, R (TI, TH, ...) are parts of the same area and are not read. Some copies
# leave the TECH part out or name the variable in lower case, so both are taken. Older releases (2000, 2005,
# 2010) are read for their own year, which the name gives (spam2010V2r0_global_A_WHEA_A.tif).
SPAM_TIF = re.compile(r"(?:^|[_\-])A_([A-Za-z]{4})(?:_(T?A))?\.tiff?$", re.I)
SPAM_NOT = {"h", "y", "p", "v", "i", "l", "s", "r", "ti", "th", "tl", "ts", "tr", "harvested", "harv", "production", "prod",
            "yield", "value", "val", "irrigated", "rainfed"}


def spam_file(name: str, context: str = "") -> tuple[str, int] | None:
    """(MapSPAM crop code, year) of a physical area GeoTIFF of all ways of farming, else None. context: the
    name of the zip it came in (spam2000v3.0.7_global_physical-area.geotiff.zip), for the year and the
    variable when the file's own name leaves them out."""
    from worldmodel_contract.crops import SPAM_CROPS

    low, ctx = name.lower(), context.lower()
    if not low.endswith((".tif", ".tiff")) or ("spam" not in low and "spam" not in ctx and not SPAM_TIF.search(name)):
        return None
    toks = re.split(r"[_.\-]+", low.rsplit(".", 1)[0])
    ctoks = re.split(r"[_.\-]+", ctx)
    crops = [t for t in toks if t in SPAM_CROPS]
    if not crops or any(t in SPAM_NOT for t in toks + ctoks):
        return None
    if not ("a" in toks or {"physical", "phys"} & set(toks + ctoks)):
        return None
    y = re.search(r"spam[_-]?((?:19|20)\d\d)", low) or re.search(r"spam[_-]?((?:19|20)\d\d)", ctx)
    return crops[-1], int(y[1]) if y else 2020


def glw_file(name: str) -> tuple[str, int, bool] | None:
    """(animal, year, whether it holds head per km² rather than head a square) of a GLW GeoTIFF, else None.
    GLW 4: GLW4-2020.D-DA.CTL.tif (dasymetric density); GLW 3: 5_Ct_2010_Da.tif (dasymetric, animals a square)."""
    from worldmodel_contract.crops import ANIMALS, GLW3_CODES

    codes = {v[3].lower(): k for k, v in ANIMALS.items()}
    m = re.search(r"(?:GLW4-((?:19|20)\d\d)\.)?D-DA\.([A-Za-z]{3})\.tiff?$", name, re.I)
    if m and m[2].lower() in codes:
        return codes[m[2].lower()], int(m[1]) if m[1] else 2020, True
    m = re.search(r"(?:^|_)([A-Za-z]{2})_((?:19|20)\d\d)_Da\.tiff?$", name, re.I)
    if m and m[1].lower() in GLW3_CODES:
        return GLW3_CODES[m[1].lower()], int(m[2]), False
    return None




def grid_km2():
    """km² of a 5 arc-minute square in each row of the grid (rows from 90°N)."""
    import numpy as np
    from worldmodel_contract.crops import GRID_H

    lat = 90 - (np.arange(GRID_H) + 0.5) * 180 / GRID_H
    side = 2 * math.pi * 6371.0 / 360 * 180 / GRID_H  # km a 1/12 degree of latitude
    return (side * side * np.cos(np.radians(lat))).astype("float64")


def read_grid(path: Path, per_km2: bool = False):
    """A GeoTIFF in degrees on the 5 arc-minute world grid (float64, 0 where there is nothing); per_km2:
    the file holds a density, turned into an amount a square."""
    import numpy as np
    import rasterio
    from worldmodel_contract.crops import GRID_H, GRID_W

    out = np.zeros((GRID_H, GRID_W), dtype="float64")
    with rasterio.open(path) as src:
        t = src.transform
        if abs(abs(t.a) - 360 / GRID_W) > 1e-6 or abs(abs(t.e) - 180 / GRID_H) > 1e-6:
            raise ConnectorError(f"farm_grid: {path.name} is not on a 5 arc-minute grid ({abs(t.a):.5f}°)")
        a = src.read(1).astype("float64")
        if src.nodata is not None:
            a[a == src.nodata] = 0
    a[~np.isfinite(a) | (a < 0) | (a > 1e12)] = 0
    c0, r0 = round((t.c + 180) * GRID_W / 360), round((90 - t.f) * GRID_H / 180)
    rs, cs = max(0, r0), max(0, c0)
    re_, ce = min(GRID_H, r0 + a.shape[0]), min(GRID_W, c0 + a.shape[1])
    if re_ > rs and ce > cs:
        out[rs:re_, cs:ce] = a[rs - r0:re_ - r0, cs - c0:ce - c0]
    if per_km2:
        out *= grid_km2()[:, None]
    return out


def grid_bands(item: str, kind: str, unit: str, values, codes=None) -> list[tuple]:
    """Rows of farm_grids for one item: its bands with anything in them (all-empty bands are left out),
    the density of its busiest squares and its world total. codes: bytes kept as they are (the top-crop
    and top-animal grids) instead of amounts."""
    import zlib

    import numpy as np
    from worldmodel_contract.crops import GRID_BAND, GRID_H, GRID_STEPS, GRID_W

    if codes is None:
        with np.errstate(divide="ignore"):
            c = np.where(values >= 0.1, np.rint((np.log10(np.maximum(values, 0.1)) + 1) * GRID_STEPS) + 1, 0)
        codes = np.clip(c, 0, 255).astype("uint8")
        dens = values / grid_km2()[:, None]
        some = dens[values >= 0.1]
        scale = float(np.percentile(some, 95)) if some.size else 0.0
        total = float(values.sum())
    else:
        scale, total = 0.0, float((codes > 0).sum())
    out = []
    for b in range(GRID_H // GRID_BAND):
        part = codes[b * GRID_BAND:(b + 1) * GRID_BAND]
        if part.any():
            out.append((item, kind, unit, b, GRID_W, GRID_H, GRID_BAND, scale, total, zlib.compress(part.tobytes(), 6)))
    return out


def farm_rows(spam: dict, glw: dict) -> list[tuple]:
    """Every farm_grids row from MapSPAM's crop files and GLW's animal files: spam {year: {crop id: [paths]}} (or
    {crop id: [paths]} for one year), glw {year: {animal: (path, per km²)}} (or {animal: path}, per km²). The
    newest year of each makes the map's grids and the top crop and animal; older years are kept as
    "<item>@<year>" with their totals, for the view over time."""
    import numpy as np
    from worldmodel_contract.crops import ANIMALS, GRID_CROPS, GRID_H, GRID_W, YEAR_SEP

    if spam and not isinstance(next(iter(spam)), int):
        spam = {2020: spam}
    if glw and not isinstance(next(iter(glw)), int):
        glw = {2020: {a: (p, True) for a, p in glw.items()}}
    rows: list[tuple] = []
    for n, year in enumerate(sorted(spam or {}, reverse=True)):
        tag = "" if n == 0 else f"{YEAR_SEP}{year}"
        if tag:
            try:  # an older release on another grid is left out, not the whole source
                read_grid(next(iter(spam[year].values()))[0])
            except ConnectorError as exc:
                log.warning("farm_grid: MapSPAM %s left out: %s", year, exc)
                continue
        best = np.zeros((GRID_H, GRID_W)); top = np.zeros((GRID_H, GRID_W), dtype="uint8"); allc = np.zeros((GRID_H, GRID_W))
        for i, crop in enumerate(GRID_CROPS):
            if crop not in spam[year]:
                continue
            v = sum(read_grid(p) for p in spam[year][crop])
            rows += grid_bands(crop + tag, "crop", "ha", v)
            allc += v
            if not tag:
                more = v > best
                top[more], best[more] = i + 1, v[more]
                del more
            del v
        rows += grid_bands("_all_crops" + tag, "crop", "ha", allc)
        if not tag:
            top[allc < 0.1] = 0
            rows += grid_bands("_top_crop", "crop", "code", None, codes=top)
    for n, year in enumerate(sorted(glw or {}, reverse=True)):
        tag = "" if n == 0 else f"{YEAR_SEP}{year}"
        if tag:
            try:
                read_grid(next(iter(glw[year].values()))[0])
            except ConnectorError as exc:
                log.warning("farm_grid: livestock %s left out: %s", year, exc)
                continue
        best = np.zeros((GRID_H, GRID_W)); top = np.zeros((GRID_H, GRID_W), dtype="uint8"); lu = np.zeros((GRID_H, GRID_W))
        for i, (animal, (_, _, weight, _)) in enumerate(ANIMALS.items()):
            if animal not in glw[year]:
                continue
            path, per_km2 = glw[year][animal]
            v = read_grid(path, per_km2=per_km2)
            rows += grid_bands(animal + tag, "animal", "head", v)
            w = v * weight
            lu += w
            if not tag:
                more = w > best
                top[more], best[more] = i + 1, w[more]
                del more
            del v, w
        rows += grid_bands("_all_animals" + tag, "animal", "lu", lu)
        if not tag:
            top[lu < 0.1] = 0
            rows += grid_bands("_top_animal", "animal", "code", None, codes=top)
    return rows


def _spam_unzip(path: Path, into: Path, seen: list[str], depth: int = 0, context: str = "") -> list[Path]:
    """The MapSPAM crop and GLW animal GeoTIFFs in a zip, wherever they sit in it, also inside a zip in the zip. seen
    gets every file name looked at, for the log when none of them is a crop file."""
    out = []
    with zipfile.ZipFile(path) as zf:
        for n in zf.namelist():
            base = n.rsplit("/", 1)[-1]
            if not base or n.startswith("__MACOSX"):
                continue
            seen.append(base)
            low = base.lower()
            if low.endswith(".zip") and depth < 2:
                inner = into / f"inner{depth}_{len(seen)}.zip"
                with zf.open(n) as src, open(inner, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                sub = into / f"in{depth}_{len(seen)}"
                sub.mkdir(exist_ok=True)
                out += _spam_unzip(inner, sub, seen, depth + 1, f"{context} {path.name} {n}")
                inner.unlink(missing_ok=True)
            else:
                crop = spam_file(base, f"{context} {path.name} {n}")
                if not crop and not glw_file(base):
                    continue
                # crop files under a plain name with their year, so they read the same when they lack one
                t = into / (f"spam{crop[1]}_global_A_{crop[0].upper()}_TA.tif" if crop else base)
                with zf.open(n) as src, open(t, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                out.append(t)
    return out


class FarmGrid(Connector):
    source_id = "farm_grid"
    stage_version = 3  # 2: crop files found under more names (A or TA, .tiff, a zip in the zip); 3: older years (SPAM 2000-2010, GLW 2010/2015)
    switch = "farm_grid_fetch"
    fetch_every_days = 365
    keeps_files = True  # a crop file saved by hand later keeps the animal files fetched before, and the other way round

    def default_release(self, fetched_at: datetime) -> str:
        return "2020"

    def release_from_files(self, files: list[Path]) -> str | None:
        return "2020"

    def download(self, raw_dir: Path, release: str) -> str:
        from worldmodel_contract.crops import ANIMALS

        got, failed = [], []
        for animal, (_, _, _, code) in ANIMALS.items():
            url = GLW_URL.format(code=code)
            try:
                self.get(url, raw_dir / url.rsplit("/", 1)[-1], timeout=900)
                got.append(animal)
            except ConnectorError as exc:
                failed.append(f"{animal} ({exc})")
        if failed:
            log.warning("farm_grid: livestock grids not fetched: %s", "; ".join(failed))
        last = None
        for url in SPAM_URLS:
            name = url.split("?")[0].rsplit("/", 1)[-1]
            try:
                self.get(url, raw_dir / name, timeout=1800)
                got.append("MapSPAM crops")
                break
            except ConnectorError as exc:
                last = exc
        else:
            log.warning("farm_grid: the MapSPAM crop file was not fetched (%s); save "
                        "spam2020V2r2_global_physical_area.geotiff.zip into var\\manual\\farm_grid (see Data status)", last)
        if not got:
            raise ConnectorError("farm_grid: neither the crop nor the livestock grids could be downloaded")
        return "MapSPAM 2020 (Dropbox) and FAO GLW 4 2020: " + ", ".join(got)

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        import shutil

        from worldmodel_contract.crops import SPAM_CROPS

        tmp = Path(tempfile.mkdtemp(prefix="farmgrid_"))
        try:
            # Loose files first, then each zip (V2r2 before V2r0): a crop's file of a year is taken from the first
            # place that has it, so two releases of the same year are not added up.
            places: list[list[Path]] = [[p for p in sorted(raw_dir.iterdir()) if p.suffix.lower() in (".tif", ".tiff")]]
            seen: list[str] = []
            for z in sorted([*raw_dir.glob("*.zip"), *raw_dir.glob("*.ZIP")], key=lambda p: p.name, reverse=True):
                sub = tmp / f"z{len(places)}"
                sub.mkdir()
                places.append(_spam_unzip(z, sub, seen))
            spam_code: dict[tuple[int, str], Path] = {}
            glw_by: dict[int, dict[str, tuple[Path, bool]]] = defaultdict(dict)
            for files in places:
                for p in files:
                    got = spam_file(p.name)
                    if got:
                        spam_code.setdefault((got[1], got[0]), p)
                        continue
                    g = glw_file(p.name)
                    if g:
                        glw_by[g[1]].setdefault(g[0], (p, g[2]))
            spam: dict[int, dict[str, list[Path]]] = defaultdict(lambda: defaultdict(list))
            for (year, code), p in spam_code.items():
                spam[year][SPAM_CROPS[code]].append(p)
            glw = dict(glw_by)
            if not spam:
                names = seen or [p.name for p in raw_dir.iterdir()]
                log.warning("farm_grid: no MapSPAM physical area crop files found (looked at %s%s); the crops "
                            "layer needs spam2020V2r2_global_physical_area.geotiff.zip", ", ".join(names[:8]),
                            f" and {len(names) - 8} more" if len(names) > 8 else "")
            if not spam and not glw:
                raise ConnectorError(f"farm_grid: no MapSPAM physical area or GLW 4 GeoTIFFs in {raw_dir}")
            rows = farm_rows(spam, glw)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        con.execute("""CREATE TABLE fg (item VARCHAR, kind VARCHAR, unit VARCHAR, band INTEGER, width INTEGER, height INTEGER,
                       band_rows INTEGER, scale DOUBLE, total DOUBLE, grid BLOB)""")
        con.executemany("INSERT INTO fg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        self.history_queries = {"farm_grids": "SELECT * FROM fg"}
        log.info("farm_grid: crops for %s, animals for %s (%s bands kept)",
                 ", ".join(f"{y} ({len(c)})" for y, c in sorted(spam.items())) or "no year",
                 ", ".join(f"{y} ({len(a)})" for y, a in sorted(glw.items())) or "no year", len(rows))
        return Rows().stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- Global Forest Watch
# Since 2026 (Global Forest Watch became Global Nature Watch) the file is in a folder per year of
# data: .../download/2025/global.xlsx. The newest years are tried first, then the old names.
GFW_YEARLY = "https://gfw2-data.s3.amazonaws.com/country-pages/country_stats/download/{year}/global.xlsx"
GFW_URLS = [
    "https://gfw2-data.s3.amazonaws.com/country-pages/country_stats/download/global_country_stats.xlsx",
    "https://gfw2-data.s3.amazonaws.com/country-pages/country_stats/download/global_country_stats.zip",
]
GFW_THRESHOLD = 30


def gfw_rows(table: list[list]) -> list[tuple[str, str, int, float]]:
    """(entity, indicator, year, value) from GFW's country tree cover loss sheet at 30% canopy.

    Some countries come in several rows under the same name: GFW splits off disputed areas
    (Kashmir, Arunachal Pradesh, Aksai Chin and others) and labels each with the country that
    holds it, so China, India and Pakistan have 2 to 6 rows each. Their hectares are added up
    and the share is worked out on the added-up land area, one value per country and year."""
    for i, row in enumerate(table[:10]):
        heads = [str(c or "").strip().lower() for c in row]
        if "country" not in heads or "threshold" not in heads:
            continue
        ci, ti = heads.index("country"), heads.index("threshold")
        sums: dict[str, dict[str, float]] = {}
        for r in table[i + 1:]:
            if len(r) <= max(ci, ti) or num(r[ti]) != GFW_THRESHOLD:
                continue
            ent = iso3_of(r[ci])
            if not is_country(ent):
                continue
            acc = sums.setdefault(ent, {})
            for h, v in zip(heads, r):
                if (h in ("area_ha", "extent_2000_ha", "extent_2010_ha") or re.fullmatch(r"tc_loss_ha_\d{4}", h)) \
                        and num(v) is not None:
                    acc[h] = acc.get(h, 0.0) + num(v)
        out = []
        for ent, cells in sums.items():
            area = cells.get("area_ha")
            for y, col in ((2000, "extent_2000_ha"), (2010, "extent_2010_ha")):
                v = cells.get(col)
                if v is not None:
                    out.append((ent, "gfw_tree_cover_ha", y, v))
                    if area:
                        out.append((ent, "gfw_tree_cover_pct", y, v / area * 100))
            for h, v in cells.items():
                m = re.fullmatch(r"tc_loss_ha_(\d{4})", h)
                if m:
                    out.append((ent, "gfw_tree_cover_loss_ha", int(m[1]), v))
        return out
    return []


class GFWTreeCover(Connector):
    source_id = "gfw_treecover"
    stage_version = 2  # 2: countries listed in several rows (disputed areas split off) added up, not repeated
    switch = "land_trees_fetch"
    fetch_every_days = 180

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        last = None
        this_year = date.today().year
        for url in [GFW_YEARLY.format(year=y) for y in range(this_year, this_year - 4, -1)] + GFW_URLS:
            name = url.rsplit("/", 1)[-1]
            try:
                self.get(url, raw_dir / ("global_country_stats.xlsx" if name == "global.xlsx" else name))
                return url
            except ConnectorError as exc:
                last = exc
        raise ConnectorError(f"gfw_treecover: the country statistics file could not be downloaded ({last}); "
                             "save it by hand from https://www.globalforestwatch.org/dashboards/global/ ('Download global statistics by "
                             "country') into var\\manual\\gfw_treecover")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        from worldmodel_data.connectors.tabular import xlsx_sheet_names

        tmp = Path(tempfile.mkdtemp(prefix="gfw_"))
        found = []
        try:
            files = [p for p in raw_dir.iterdir() if p.suffix.lower() in (".xlsx", ".csv")]
            for z in raw_dir.glob("*.zip"):
                files += _unzip(z, (".xlsx", ".csv"), tmp)
            for p in sorted(files, key=lambda f: f.name):
                got = []
                if p.suffix.lower() == ".xlsx":
                    sheets = xlsx_sheet_names(p)
                    pick = [s for s in sheets if "tree cover loss" in s.lower() and "country" in s.lower()] or sheets[:1]
                    for s in pick[:1]:
                        got = gfw_rows(xlsx_rows(p, s))
                else:
                    got = gfw_rows(read_table(p))
                # two copies of the file (a download and one saved by hand) must not give a country twice
                done = {(e, ind, y) for e, ind, y, _ in found}
                found += [x for x in got if x[:3] not in done]
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)
        if not found:
            raise ConnectorError(f"gfw_treecover: no country tree cover rows at {GFW_THRESHOLD}% canopy in {raw_dir}")
        rows = Rows()
        for ent, ind, y, v in found:
            rows.add("iso3", ent, ind, y, v)
        note = "Global Forest Watch (Hansen/UMD/Google/USGS/NASA), trees taller than 5 m covering 30% or more of a 30 m cell."
        self.listed_indicators = [
            indicator("gfw_tree_cover_ha", "Tree cover (Global Forest Watch)", "Area with tree canopy of 30% or more, in 2000 "
                      "and 2010.", "ha", "land", self.source_id, "gfw_tree_cover_ha", decimals=0, bounds=(0, 2e10),
                      aggregation={"method": "sum"}, notes=note),
            indicator("gfw_tree_cover_pct", "Tree cover, share of land (Global Forest Watch)", "Tree cover (30% canopy) as a "
                      "share of the country's land, 2000 and 2010.", "%", "land", self.source_id, "gfw_tree_cover_pct",
                      decimals=1, bounds=(0, 100), notes=note),
            indicator("gfw_tree_cover_loss_ha", "Tree cover lost (Global Forest Watch)", "Tree cover removed or killed in the "
                      "year: logging, fire, clearing for farms, storms. Plantations harvested and replanted count as loss "
                      "too, and regrowth is not netted off.", "ha", "land", self.source_id, "gfw_tree_cover_loss_ha",
                      decimals=0, bounds=(0, 1e8), aggregation={"method": "sum"}, notes=note, default_on=True),
        ]
        return rows.stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- council street trees
def _settings() -> dict:
    from worldmodel_contract.local import load_settings
    from worldmodel_data.config import paths
    return load_settings(paths().home)


PAGE = 2000
MAX_PAGES = 400
SOCRATA_PAGE = 50_000


def tree_records(path: Path) -> list[dict]:
    """Trees from a council list: CSV with columns, or GeoJSON (ArcGIS pages). Each has lon, lat,
    species, common name, planted year and height where given. NZTM coordinates are converted."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    items = []
    if path.suffix.lower() in (".geojson", ".json"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return []
        for f in data.get("features") or []:
            g = f.get("geometry") or {}
            props = {key(k): v for k, v in (f.get("properties") or f.get("attributes") or {}).items()}
            xy = g.get("coordinates") if g.get("type") == "Point" else (g.get("x"), g.get("y")) if "x" in g else None
            if xy and xy[0] is not None:
                props["_x"], props["_y"] = xy[0], xy[1]
            items.append(props)
    else:
        rdr = csv.reader(io.StringIO(text))
        head = [key(h) for h in next(rdr, [])]
        items = [dict(zip(head, r)) for r in rdr]
    out = []
    for p in items:
        x = num(p.get("_x") if p.get("_x") is not None else _pick(p, "longitude", "lon", "long", "x", "easting", "nztmx"))
        y = num(p.get("_y") if p.get("_y") is not None else _pick(p, "latitude", "lat", "y", "northing", "nztmy"))
        if x is None or y is None:
            continue
        if abs(x) > 1000:  # NZTM metres
            x, y = nztm_to_lonlat(x, y)
        if not (-180 <= x <= 180 and -90 <= y <= 90):
            continue
        planted = _pick(p, "yearplanted", "plantedyear", "dateplanted", "planteddate", "dateofplanting", "plantingdate", "planted", "plantdate", "installdate")
        py = None
        if planted not in (None, ""):
            n = num(planted)
            if n is not None and n > 1e11:  # ArcGIS dates in milliseconds
                py = datetime.fromtimestamp(n / 1000, timezone.utc).year
            else:
                m = re.search(r"(1[89]\d\d|20\d\d)", str(planted))
                py = int(m[1]) if m else None
        if str(_pick(p, "status") or "").strip().lower() in ("dead", "stump", "removed"):
            continue
        species = _pick(p, "botanicalname", "species", "scientificname", "speciesname", "botanical", "latinname", "taxon",
                        "genusspecies", "spclatin", "taxonname", "speciesbotanical", "treespecies", "speciesname1")
        common = _pick(p, "commonname", "common", "speciescommonname", "spccommon")
        out.append({"lon": round(x, 6), "lat": round(y, 6), "species": str(species).strip() if species else None,
                    "common": str(common).strip() if common else None, "planted": py,
                    "height": num(_pick(p, "heightm", "height", "treeheight", "heightmetres")),
                    "id": _pick(p, "treeid", "assetid", "comid", "objectid", "id", "fid")})
    return out


def _pick(row: dict, *names: str):
    for n in names:
        if row.get(n) not in (None, ""):
            return row[n]
    return None


class CouncilTrees(Connector):
    source_id = "council_trees"
    switch = "land_trees_fetch"
    keeps_files = True
    fetch_every_days = 180
    stage_version = 2  # 2: every council in COUNCILS, dead trees and stumps left out
    pause_seconds = 1.0

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        """Each council's list in COUNCILS (contract land.py), read slowly. A council whose site
        fails is skipped with a warning (its list from the last fetch, or one saved by hand, is
        kept); the fetch fails only when no council gave any trees."""
        overseas = bool(_settings().get("council_trees_overseas", True))
        got, failed = {}, []
        for cid, c in COUNCILS.items():
            if c["how"] == "manual" or (c.get("overseas") and not overseas):
                continue
            try:
                n = {"hub": self._hub, "layer": self._layer, "socrata": self._socrata, "ods": self._ods}[c["how"]](raw_dir, cid, c)
                got[cid] = n
                log.info("council_trees: %s %s trees", c["name"], f"{n:,}")
            except (ConnectorError, httpx.HTTPError, ValueError) as exc:
                failed.append(f"{c['name']} ({exc})")
                log.warning("council_trees: %s skipped: %s", c["name"], exc)
        if not got:
            raise ConnectorError("council_trees: no council's tree list could be read: " + "; ".join(failed)[:600])
        if failed:
            log.warning("council_trees: not read this time: %s", "; ".join(failed)[:600])
        return ",".join(sorted(got))

    def _hub(self, raw_dir: Path, cid: str, c: dict) -> int:
        """An ArcGIS open data site: the first tree dataset with a map service its search finds."""
        r = self.client.get(c["url"])
        if r.status_code != 200:
            raise ConnectorError(f"open data search answered {r.status_code}")
        for it in (r.json() or {}).get("features") or []:
            props = it.get("properties") or {}
            title, url = str(props.get("title") or ""), str(props.get("url") or "")
            low = title.lower()
            if "tree" in low and "featureserver" in url.lower() and not any(w in low for w in ("notable", "donat", "heritage", "protected", "canopy", "cover")):
                return self._layer(raw_dir, cid, {**c, "url": url if re.search(r"/\d+$", url) else url.rstrip("/") + "/0"})
        raise ConnectorError("open data lists no tree dataset with a map service; save the list by hand (see Data status)")

    def _layer(self, raw_dir: Path, cid: str, c: dict) -> int:
        """An ArcGIS map or feature layer, a page at a time in longitude/latitude (GeoJSON, or
        Esri JSON from servers that can't give GeoJSON)."""
        url, n, fmt = c["url"].rstrip("/"), 0, "geojson"
        for page in range(MAX_PAGES):
            if page:
                time.sleep(self.pause_seconds)
            resp = self.client.get(f"{url}/query", params={"where": "1=1", "outFields": "*", "outSR": 4326, "f": fmt,
                                                          "resultOffset": n, "resultRecordCount": PAGE})
            if resp.status_code != 200:
                if page == 0:
                    raise ConnectorError(f"map service answered {resp.status_code}")
                log.warning("council_trees: %s stopped at page %s (%s)", c["name"], page, resp.status_code)
                break
            body = resp.json() or {}
            if page == 0 and fmt == "geojson" and ("error" in body or "features" not in body):
                fmt = "json"  # older servers: Esri JSON (attributes + x/y)
                resp = self.client.get(f"{url}/query", params={"where": "1=1", "outFields": "*", "outSR": 4326, "f": fmt,
                                                              "resultOffset": 0, "resultRecordCount": PAGE})
                body = resp.json() or {}
            if "error" in body:
                raise ConnectorError(f"map service error: {str(body['error'].get('message', body['error']))[:120]}")
            feats = body.get("features") or []
            if not feats:
                break
            (raw_dir / f"{cid}_{page:03d}.{fmt}").write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
            n += len(feats)
            more = body.get("exceededTransferLimit") or (body.get("properties") or {}).get("exceededTransferLimit")
            if len(feats) < PAGE and not more:
                break
        if not n:
            raise ConnectorError("the tree list is empty")
        return n

    def _socrata(self, raw_dir: Path, cid: str, c: dict) -> int:
        """New York's open data (Socrata): living trees, 50,000 a request, a second apart."""
        n = 0
        for page in range(40):
            if page:
                time.sleep(self.pause_seconds)
            resp = self.client.get(c["url"], params={"$select": "tree_id,spc_latin,spc_common,latitude,longitude,status",
                                                     "$where": "status='Alive'", "$order": "tree_id",
                                                     "$limit": SOCRATA_PAGE, "$offset": n})
            if resp.status_code != 200:
                if page == 0:
                    raise ConnectorError(f"open data answered {resp.status_code}")
                break
            got = resp.json() or []
            if not got:
                break
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["tree_id", "spc_latin", "spc_common", "latitude", "longitude"])
            for t in got:
                w.writerow([t.get(k, "") for k in ("tree_id", "spc_latin", "spc_common", "latitude", "longitude")])
            (raw_dir / f"{cid}_{page:03d}.csv").write_text(buf.getvalue(), encoding="utf-8")
            n += len(got)
            if len(got) < SOCRATA_PAGE:
                break
        if not n:
            raise ConnectorError("the tree list is empty")
        return n

    def _ods(self, raw_dir: Path, cid: str, c: dict) -> int:
        """An Opendatasoft portal's whole-dataset CSV export (one download)."""
        resp = self.client.get(c["url"])
        if resp.status_code != 200:
            raise ConnectorError(f"open data answered {resp.status_code}")
        path = raw_dir / f"{cid}_000.csv"
        path.write_bytes(resp.content)
        n = max(0, resp.content.count(b"\n") - 1)
        if not n:
            raise ConnectorError("the tree list is empty")
        return n

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        geo, counts = [], defaultdict(int)
        for p in sorted(raw_dir.iterdir()):
            if p.suffix.lower() not in (".csv", ".geojson", ".json"):
                continue
            council = re.split(r"[_\-\s.]", p.stem.lower())[0] or "council"
            for i, t in enumerate(tree_records(p)):
                counts[council] += 1
                fid = f"{council}-{t['id'] or f'{p.stem}-{i}'}"
                props = {"council": council, "species": t["species"], "common": t["common"], "planted": t["planted"],
                         "height": t["height"]}
                geo.append(("street_trees", fid, t["common"] or t["species"] or "Tree", 1,
                            {k: v for k, v in props.items() if v is not None}, [(COUNCILS.get(council) or {}).get("country", "")],
                            {"type": "Point", "coordinates": [t["lon"], t["lat"]]}))
        if not geo:
            raise ConnectorError(f"council_trees: no trees with a location in {raw_dir}")
        self.history_queries = {"geo_features": stage_geo(con, geo)}
        log.info("council_trees: %s", ", ".join(f"{c} {n:,}" for c, n in counts.items()))
        return Rows().stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- NZ Land Cover Database
LCDB_CLASS_COL = re.compile(r"^class_?(\d{4})$", re.IGNORECASE)
LCDB_NAME_COL = re.compile(r"^name_?(\d{4})$", re.IGNORECASE)


def _lcdb_year_cols(names: list[str]) -> dict[int, int]:
    """Column index -> survey year: the Class_<year> columns, else (a version that gives only the
    class names) the Name_<year> columns."""
    got = {i: int(m[1]) for i, n in enumerate(names) if (m := LCDB_CLASS_COL.match(n))}
    return got or {i: int(m[1]) for i, n in enumerate(names) if (m := LCDB_NAME_COL.match(n))}


def lcdb_records(raw_dir: Path, tmp: Path):
    """(classes {year: code}, area ha, centroid lon/lat, geometry in lon/lat or None) for each LCDB
    polygon, from a GeoPackage, a zipped or loose shapefile, or a table with an area column."""
    files = list(raw_dir.iterdir())
    for z in [p for p in files if p.suffix.lower() == ".zip"]:
        files += _unzip(z, (".gpkg", ".shp", ".dbf", ".shx", ".prj", ".csv"), tmp)
    gpkgs = [p for p in files if p.suffix.lower() == ".gpkg" and "lcdb" in p.name.lower()]
    shps = [p for p in files if p.suffix.lower() == ".shp" and "lcdb" in p.name.lower()]
    tables = [p for p in files if p.suffix.lower() in (".csv", ".xlsx") and "lcdb" in p.name.lower()]
    if gpkgs:
        for table, info in gpkg_layers(gpkgs[0]).items():
            ycols = {info["columns"][i]: y for i, y in _lcdb_year_cols(info["columns"]).items()}
            if not ycols or not info["geom"]:
                continue
            proj = info["proj"] or nztm_to_lonlat
            for r in gpkg_rows(gpkgs[0], table, list(ycols) + [info["geom"]]):
                g = gpkg_geometry(r[-1])
                if g is None:
                    continue
                yield _lcdb_one(dict(zip(ycols.values(), r[:-1])), g, proj)
        return
    if shps:
        import shapefile
        from shapely.geometry import shape

        with shapefile.Reader(str(shps[0])) as sf:
            names = [f[0] for f in sf.fields[1:]]
            ycols = _lcdb_year_cols(names)
            prj = shps[0].with_suffix(".prj")
            geographic = prj.exists() and "PROJCS" not in prj.read_text(errors="replace")
            proj = None if geographic else nztm_to_lonlat
            for sr in sf.iterShapeRecords():
                g = shape(sr.shape.__geo_interface__)
                yield _lcdb_one({y: sr.record[i] for i, y in ycols.items()}, g, proj)
        return
    for t in tables:
        rows = xlsx_rows(t) if t.suffix.lower() == ".xlsx" else read_table(t)
        head = [key(h) for h in rows[0]] if rows else []
        ycols = ({i: int(m[1]) for i, h in enumerate(head) if (m := re.fullmatch(r"class(\d{4})", h))}
                 or {i: int(m[1]) for i, h in enumerate(head) if (m := re.fullmatch(r"name(\d{4})", h))})
        ai = next((i for i, h in enumerate(head) if h in ("areaha", "area", "hectares", "shapearea")), None)
        if not ycols or ai is None:
            continue
        for r in rows[1:]:
            a = num(r[ai]) if ai < len(r) else None
            if a is None:
                continue
            yield {y: _code(r[i]) for i, y in ycols.items() if i < len(r)}, (a / 1e4 if head[ai] == "shapearea" else a), None, None


def _code(v) -> int | None:
    return lcdb_code(v)


def _lcdb_one(classes: dict, g, proj):
    area_ha = g.area / 1e4 if proj is not None else None  # NZTM metres
    pt = g.representative_point()
    lonlat = proj(pt.x, pt.y) if proj else (pt.x, pt.y)
    if area_ha is None:  # degrees: rough area at this latitude
        area_ha = g.area * (111.32e3 ** 2) * math.cos(math.radians(lonlat[1])) / 1e4
    return {y: _code(c) for y, c in classes.items()}, area_ha, lonlat, (g, proj)


def region_index(raw_dir: Path, tmp: Path):
    """Regional council boundaries saved beside the LCDB (a file with "regional" in its name):
    a function lon/lat -> region entity id, or None when there are none."""
    from shapely.geometry import Point, shape
    from shapely.strtree import STRtree

    polys, ids = [], []
    files = list(raw_dir.iterdir()) + list(tmp.iterdir())
    for p in files:
        n = p.name.lower()
        if "regional" not in n:
            continue
        if p.suffix.lower() == ".gpkg":
            for table, info in gpkg_layers(p).items():
                namec = next((c for c in info["columns"] if re.search(r"(?:REGC\d*_V\d+_\d+_NAME|REGC_NAME|^NAME$)", c, re.IGNORECASE)), None)
                if not namec or not info["geom"]:
                    continue
                for nm, blob in gpkg_rows(p, table, [namec, info["geom"]]):
                    g, ent = gpkg_geometry(blob), nz_region(nm)
                    if g is not None and ent:
                        polys.append(reproject(g, info["proj"]) if info["proj"] else g)
                        ids.append(ent)
        elif p.suffix.lower() in (".geojson", ".json"):
            data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
            for f in data.get("features", []):
                props = f.get("properties") or {}
                nm = next((v for k, v in props.items() if re.search(r"NAME", k, re.IGNORECASE) and isinstance(v, str)), None)
                ent = nz_region(nm)
                if ent and f.get("geometry"):
                    g = shape(f["geometry"])
                    if abs(g.bounds[0]) > 1000:
                        g = reproject(g, nztm_to_lonlat)
                    polys.append(g)
                    ids.append(ent)
    if not polys:
        return None
    tree = STRtree(polys)

    def find(lon: float, lat: float) -> str | None:
        pt = Point(lon, lat)
        for i in tree.query(pt):
            if polys[i].contains(pt):
                return ids[i]
        return None
    return find


def lcdb_grid_rows(records: list, years: list[int]) -> list[tuple]:
    """The LCDB drawn onto 200 m squares in NZTM (contract landuse LCDB grid): rows of land_grids, one
    per survey year and band of rows, one byte a square (the class code, 0 none), zlib-compressed.
    Polygons held in longitude and latitude are turned into NZTM first."""
    import numpy as np
    import shapely
    import zlib
    from rasterio import features
    from rasterio.transform import from_origin
    from worldmodel_contract import landuse as lu

    geoms, ids = [], []
    for i, (_classes, _area, _lonlat, gp) in enumerate(records):
        if gp is None:
            continue
        g, proj = gp
        if proj is None:  # longitude and latitude
            g = shapely.transform(g, lambda xy: np.array([lu.lonlat_to_nztm(x, y) for x, y in xy], dtype=float).reshape(-1, 2))
        elif proj is not nztm_to_lonlat:
            continue  # another projection: not drawn
        geoms.append(g)
        ids.append(i + 1)
    if not geoms:
        return []
    tf = from_origin(lu.LCDB_X0, lu.LCDB_Y1, lu.LCDB_CELL, lu.LCDB_CELL)
    which = features.rasterize(zip(geoms, ids), out_shape=(lu.LCDB_HEIGHT, lu.LCDB_WIDTH), transform=tf, fill=0, dtype="int32")
    rows = []
    for y in years:
        lut = np.zeros(len(records) + 1, dtype=np.uint8)
        for i, (classes, *_rest) in enumerate(records):
            c = classes.get(y)
            if c is not None and 0 < c < 256:
                lut[i + 1] = c
        grid = lut[which]
        for b in range(0, lu.LCDB_HEIGHT, lu.LCDB_BAND_ROWS):
            part = grid[b:b + lu.LCDB_BAND_ROWS]
            if not part.any():
                continue
            rows.append((lu.LCDB_GRID, y, b // lu.LCDB_BAND_ROWS, lu.LCDB_WIDTH, lu.LCDB_HEIGHT, lu.LCDB_BAND_ROWS,
                         lu.LCDB_X0, lu.LCDB_Y1, lu.LCDB_CELL, "EPSG:2193", zlib.compress(part.tobytes(), 6)))
    return rows


class NZLCDB(Connector):
    source_id = "nz_lcdb"
    switch = "land_nz_fetch"
    manual = True
    pack = "nz"

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        m = re.search(r"v(\d+(?:[._]\d+)?)", " ".join(p.name for p in files), re.IGNORECASE)
        return f"v{m[1].replace('_', '.')}" if m else None

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError("nz_lcdb: the LRIS portal needs a free login; save the LCDB by hand (see Data status)")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        import shutil

        tmp = Path(tempfile.mkdtemp(prefix="lcdb_"))
        try:
            records = list(lcdb_records(raw_dir, tmp))
            where = region_index(raw_dir, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if not records:
            raise ConnectorError(f"nz_lcdb: no LCDB polygons or table with Class_<year> columns in {raw_dir}")
        cover: dict[tuple[str, int, int], float] = defaultdict(float)
        change: dict[tuple[str, int, int, int], float] = defaultdict(float)
        years = sorted({y for c, *_ in records for y in c})
        geo = []
        for i, (classes, area, lonlat, gp) in enumerate(records):
            ents = ["NZL"]
            if where and lonlat:
                reg = where(*lonlat)
                if reg:
                    ents.append(reg)
            for y, c in classes.items():
                if c is None:
                    continue
                for e in ents:
                    cover[(e, y, c)] += area
            for y0, y1 in zip(years, years[1:]):
                a, b = classes.get(y0), classes.get(y1)
                if a is None or b is None or a == b:
                    continue
                for e in ents:
                    change[(e, y1, a, b)] += area
                if y1 == years[-1] and gp is not None and area >= 1:
                    g, proj = gp
                    gl = reproject(g, proj) if proj else g
                    gl = gl.simplify(0.0002, preserve_topology=True)
                    geo.append(("nz_land_change", f"{y0}-{y1}-{i}", f"{LCDB_CLASSES.get(a, (str(a),))[0]} to "
                                f"{LCDB_CLASSES.get(b, (str(b),))[0]}", 1 if area >= 20 else 2,
                                {"from": a, "to": b, "y0": y0, "y1": y1, "ha": round(area, 1), "region": ents[-1]},
                                ["NZL"], json.loads(json.dumps(gl.__geo_interface__))))
        rows = Rows()
        for (e, y, c), a in cover.items():
            rows.add("iso3", e, "nz_lcdb_ha", y, a, breakdown=f"class={c}")
        for (e, y, a, b), v in change.items():
            rows.add("iso3", e, "nz_lcdb_change_ha", y, v, breakdown=f"change={a}>{b}")
        hq = {}
        if geo:
            hq["geo_features"] = stage_geo(con, geo)
        grid = lcdb_grid_rows(records, years) if any(r[3] is not None for r in records) else []
        if grid:
            con.execute("""CREATE TABLE lcdb_grid (grid VARCHAR, year INTEGER, band INTEGER, width INTEGER, height INTEGER,
                           band_rows INTEGER, x0 DOUBLE, y1 DOUBLE, cell DOUBLE, crs VARCHAR, data BLOB)""")
            con.executemany("INSERT INTO lcdb_grid VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", grid)
            hq["land_grids"] = "SELECT * FROM lcdb_grid"
        if hq:
            self.history_queries = hq
        self.listed_indicators = [
            indicator("nz_lcdb_ha", "Land cover by class (NZ LCDB)", "Hectares in each Land Cover Database class at each "
                      "survey year (breakdown class=<code>; the Land page groups them into 16 kinds and 7 groups).", "ha",
                      "land", self.source_id, "nz_lcdb_ha", decimals=0, bounds=(0, 3e7), breakdowns=["class"],
                      notes="Manaaki Whenua – Landcare Research, LCDB (CC BY 4.0)."),
            indicator("nz_lcdb_change_ha", "Land cover change between surveys (NZ LCDB)", "Hectares that changed from one "
                      "class to another since the survey before (breakdown change=<from>><to>, dated at the later survey).",
                      "ha", "land", self.source_id, "nz_lcdb_change_ha", decimals=0, bounds=(0, 3e7), breakdowns=["change"],
                      notes="Manaaki Whenua – Landcare Research, LCDB (CC BY 4.0)."),
        ]
        log.info("nz_lcdb: %s polygons, surveys %s, %s changed polygons mapped, %s grid bands%s", len(records), years, len(geo),
                 len(grid), "" if where else " (no regional council file: national totals only)")
        return rows.stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- NZ forestry tables
NZF = {  # indicator -> (name, description, unit, words all in the column heading or file name)
    "nz_new_planting_ha": ("New forest planting (NZ)", "Hectares of new plantation forest planted in the year (MPI).", "ha",
                           ("new", "plant")),
    "nz_replanting_ha": ("Forest replanting (NZ)", "Hectares replanted after harvest (MPI).", "ha", ("replant",)),
    "nz_harvest_area_ha": ("Forest harvested (NZ)", "Hectares of plantation forest harvested (MPI).", "ha", ("harvest",)),
    "nz_plantation_ha": ("Plantation forest area (NZ)", "Net stocked plantation forest at 1 April (MPI National Exotic "
                         "Forest Description).", "ha", ("stocked",)),
    "nz_ets_forest_ha": ("Forest registered in the ETS (NZ)", "Hectares of forest land registered in the Emissions Trading "
                         "Scheme (post-1989 forest).", "ha", ("ets",)),
    "nz_farm_to_forest_ha": ("Farmland sold for forestry (NZ)", "Hectares of whole farms sold to be planted in forest "
                             "(Overseas Investment Office and MPI land-use change figures).", "ha", ("farm", "forest")),
}


def _nzf_match(text: str) -> str | None:
    return next((k for k, (*_, words) in NZF.items() if all(w in text for w in words)), None)


def nzf_figures(table: list[list], fname: str) -> list[tuple[str, str | None, int, float]]:
    """(indicator, region, year, value) from a table with a year column and figure columns, or a
    year per column. Headings (and the file name) pick the indicator."""
    out = []
    for i, row in enumerate(table[:30]):
        heads = [str(c or "").strip() for c in row]
        low = [h.lower() for h in heads]
        yi = next((j for j, h in enumerate(low) if h in ("year", "year ended", "year to march", "year ending", "date")), None)
        ri = next((j for j, h in enumerate(low) if h in ("region", "regional council", "wood supply region")), None)
        if yi is not None:
            for j, h in enumerate(low):
                if j in (yi, ri):
                    continue
                ind = _nzf_match(h) or _nzf_match(f"{h} {fname}")
                if not ind:
                    continue
                for r in table[i + 1:]:
                    if len(r) <= max(j, yi):
                        continue
                    m = re.search(r"(19\d\d|20\d\d)", str(r[yi]))
                    v = num(r[j])
                    if m and v is not None:
                        out.append((ind, nz_region(r[ri]) if ri is not None and ri < len(r) else None, int(m[1]), v))
            if out:
                return out
        ycols = {j: int(m[1]) for j, h in enumerate(heads) if (m := re.fullmatch(r"(19\d\d|20\d\d)(?:\.0)?", h))}
        if len(ycols) >= 2:
            for r in table[i + 1:]:
                label = str(r[0] or "").lower() if r else ""
                ind = _nzf_match(label) or _nzf_match(f"{label} {fname}")
                if not ind:
                    continue
                for j, y in ycols.items():
                    v = num(r[j]) if j < len(r) else None
                    if v is not None:
                        out.append((ind, None, y, v))
            if out:
                return out
    return out


class NZForestry(Connector):
    source_id = "nz_forestry"
    switch = "land_nz_fetch"
    manual = True
    keeps_files = True
    pack = "nz"

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError("nz_forestry: save the MPI forestry tables by hand (see Data status)")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows = Rows()
        for p in sorted(raw_dir.iterdir()):
            if p.suffix.lower() not in (".csv", ".xlsx", ".xlsm"):
                continue
            try:
                table = read_table(p)
            except Exception as exc:  # noqa: BLE001 - one unreadable file should not stop the rest
                log.warning("nz_forestry: %s not read (%s)", p.name, exc)
                continue
            for ind, reg, y, v in nzf_figures(table, p.stem.lower()):
                rows.add("iso3", reg or "NZL", ind, y, v)
        if not len(rows):
            raise ConnectorError(f"nz_forestry: no forestry figures read from {raw_dir}")
        used = {r[2] for r in rows.rows}
        self.listed_indicators = [indicator(i, n, d, u, "land", self.source_id, i, decimals=0, bounds=(0, 1e8),
                                            aggregation={"method": "sum"})
                                  for i, (n, d, u, _) in NZF.items() if i in used]
        return rows.stage(con, self.source_id, vintage)


__all__ = [
    "NZLCDB",
    "CouncilTrees",
    "GFWTreeCover",
    "GHSLPopGrid",
    "GHSLUrbanCentres",
    "HYDELand",
    "NZForestry",
    "gfw_rows",
    "hyde_txt",
    "mollweide_to_lonlat",
    "nzf_figures",
    "nztm_to_lonlat",
    "tree_records",
]
