"""Where the sea ice was each month, for the map's Sea ice layer.

nsidc_ice_edges
    The Sea Ice Index (NSIDC G02135, version 4) also puts out the outline of the ice each
    month as a shapefile, in the NSIDC polar stereographic grid (25 km cells):
        https://noaadata.apps.nsidc.org/NOAA/G02135/<north|south>/monthly/shapefiles/shp_extent/<MM>_<Mon>/extent_<N|S>_<YYYYMM>_polygon_v4.0.zip
    and the middle (median) ice edge of each month over 1981-2010 as a line:
        https://noaadata.apps.nsidc.org/NOAA/G02135/<north|south>/monthly/shapefiles/shp_median/median_extent_<N|S>_<MM>_1981-2010_polyline_v4.0.zip
    Every month since November 1978 is fetched once (about 2,300 small files the first
    time, with a short pause between them) and kept from vintage to vintage; each later
    refresh only asks for new months and the last two again. The outlines are turned into
    longitude and latitude here (the inverse of the polar stereographic projection on the
    Hughes 1980 ellipsoid, as in Snyder's Map Projections: A Working Manual), simplified to
    about 8 km and cut into four quarters of longitude so no piece holds the pole or
    crosses 180°. Kept as the map layers sea_ice (one row per hemisphere and month) and
    sea_ice_median (one row per hemisphere and month of the year). If NSIDC cannot be
    reached, the zips can be saved by hand into var\\manual\\nsidc_ice_edges.
"""

from __future__ import annotations

import io
import logging
import math
import re
import shutil
import time
import zipfile
from datetime import date, datetime
from pathlib import Path

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.transport import stage_geo

log = logging.getLogger(__name__)

BASE = "https://noaadata.apps.nsidc.org/NOAA/G02135/{hemi}/monthly/shapefiles/"
EXTENT = BASE + "shp_extent/{mm:02d}_{mon}/extent_{H}_{y}{mm:02d}_polygon_v4.0.zip"
MEDIAN = BASE + "shp_median/median_extent_{H}_{mm:02d}_1981-2010_polyline_v4.0.zip"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
HEMIS = (("north", "N"), ("south", "S"))
FIRST = (1978, 11)
SIMPLIFY_M = 8000  # metres in the polar grid
PAUSE = 0.3  # seconds between files: polite to NSIDC's server
EXTENT_NAME = re.compile(r"extent_([NS])_(\d{4})(\d{2})_polygon", re.I)
MEDIAN_NAME = re.compile(r"median_extent_([NS])_(\d{2})_", re.I)

# NSIDC Sea Ice Polar Stereographic: Hughes 1980 ellipsoid, true scale at 70°, centred on 45°W (north) or 0° (south)
A = 6378273.0
F = 1 / 298.279411123064
E2 = 2 * F - F * F
E = math.sqrt(E2)
LAT_TS = math.radians(70)
LON0 = {"N": -45.0, "S": 0.0}


def _t(phi: float) -> float:
    s = E * math.sin(phi)
    return math.tan(math.pi / 4 - phi / 2) / ((1 - s) / (1 + s)) ** (E / 2)


_MC = math.cos(LAT_TS) / math.sqrt(1 - E2 * math.sin(LAT_TS) ** 2)
_TC = _t(LAT_TS)
_K = (E2 / 2 + 5 * E2**2 / 24 + E2**3 / 12 + 13 * E2**4 / 360,
      7 * E2**2 / 48 + 29 * E2**3 / 240 + 811 * E2**4 / 11520,
      7 * E2**3 / 120 + 81 * E2**4 / 1120,
      4279 * E2**4 / 161280)


def to_lonlat(x: float, y: float, hemi: str) -> tuple[float, float]:
    """Polar stereographic metres to (longitude, latitude) in degrees (Snyder, equations 21-38 to 21-40)."""
    if hemi == "S":  # the south pole's formulas are the north's with x, y and the answer turned over
        lon, lat = to_lonlat(-x, -y, "N")
        lon = -(lon - LON0["N"]) + LON0["S"]
        return ((lon + 180) % 360 - 180, -lat)
    rho = math.hypot(x, y)
    if rho == 0:
        return (LON0["N"], 90.0)
    t = rho * _TC / (A * _MC)
    chi = math.pi / 2 - 2 * math.atan(t)
    phi = chi + sum(k * math.sin(2 * (i + 1) * chi) for i, k in enumerate(_K))
    lon = LON0["N"] + math.degrees(math.atan2(x, -y))
    return ((lon + 180) % 360 - 180, math.degrees(phi))


def _ray(hemi: str, lon: float, r: float = 2e7) -> tuple[float, float]:
    """A point far out along a meridian in the polar grid."""
    th = math.radians(lon - LON0["N"]) if hemi == "N" else math.radians(-(lon - LON0["S"]))
    x, y = r * math.sin(th), -r * math.cos(th)
    return (x, y) if hemi == "N" else (-x, -y)


def _wedge(hemi: str, w: float):
    """The quarter of the polar grid between meridians w and w + 90."""
    from shapely.geometry import Polygon

    return Polygon([(0, 0), _ray(hemi, w), _ray(hemi, w + 45), _ray(hemi, w + 90)])


def _ring(coords, hemi: str, w: float) -> list[list[float]]:
    pts = []
    for x, y, *_ in coords:
        if abs(x) < 1 and abs(y) < 1:
            pts.append(None)  # the pole: filled in below
            continue
        lon, lat = to_lonlat(x, y, hemi)
        if lon < w - 1:
            lon += 360
        elif lon > w + 91:
            lon -= 360
        pts.append([round(min(max(lon, w), w + 90), 3), round(lat, 3)])
    # The pole: two corners at the pole's latitude, under the points before and after it, so the edge
    # runs along the top of the map instead of cutting across the ice.
    pole = 90.0 if hemi == "N" else -90.0
    out: list[list[float]] = []
    n = len(pts)
    for i, p in enumerate(pts):
        if p is not None:
            out.append(p)
            continue
        prev = next((pts[(i - k) % n] for k in range(1, n) if pts[(i - k) % n] is not None), [w, pole])
        nxt = next((pts[(i + k) % n] for k in range(1, n) if pts[(i + k) % n] is not None), [w + 90, pole])
        out += [[prev[0], pole], [nxt[0], pole]]
    pts = [p for i, p in enumerate(out) if i == 0 or p != out[i - 1]]
    if len(pts) >= 4 and pts[0] != pts[-1]:
        pts.append(pts[0])
    return pts if len(pts) >= 4 else []


def ice_geometry(shapes: list, hemi: str, tol: float = SIMPLIFY_M) -> dict | None:
    """The month's ice (shapely shapes in polar metres) as a MultiPolygon in degrees, in four quarters."""
    from shapely.ops import unary_union

    shapes = [s if s.is_valid else s.buffer(0) for s in shapes if not s.is_empty]
    if not shapes:
        return None
    ice = unary_union(shapes).simplify(tol, preserve_topology=True)
    polys = []
    for w in (-180.0, -90.0, 0.0, 90.0):
        part = ice.intersection(_wedge(hemi, w))
        for p in getattr(part, "geoms", [part]):
            if p.geom_type != "Polygon" or p.is_empty or p.area < tol * tol:
                continue
            rings = [_ring(p.exterior.coords, hemi, w)] + [_ring(i.coords, hemi, w) for i in p.interiors]
            if rings[0]:
                polys.append([r for r in rings if r])
    if not polys:
        return None
    return {"type": "MultiPolygon", "coordinates": polys}


def edge_geometry(lines: list, hemi: str, tol: float = SIMPLIFY_M / 2) -> dict | None:
    """The median ice edge (lines in polar metres) as a MultiLineString in degrees, split where it crosses 180°."""
    out = []
    for ln in lines:
        ln = ln.simplify(tol)
        for part in getattr(ln, "geoms", [ln]):
            cur: list[list[float]] = []
            for x, y, *_ in part.coords:
                lon, lat = to_lonlat(x, y, hemi)
                pt = [round(lon, 3), round(lat, 3)]
                if cur and abs(pt[0] - cur[-1][0]) > 180:
                    if len(cur) >= 2:
                        out.append(cur)
                    cur = []
                cur.append(pt)
            if len(cur) >= 2:
                out.append(cur)
    return {"type": "MultiLineString", "coordinates": out} if out else None


def read_shapes(path: Path) -> list:
    """The shapes of a zipped shapefile, as shapely geometries in the file's own (polar) metres."""
    import shapefile
    from shapely.geometry import shape

    try:
        with zipfile.ZipFile(path) as z:
            names = {n.rsplit(".", 1)[-1].lower(): n for n in z.namelist() if "." in n and not n.startswith("__MACOSX")}
            if "shp" not in names:
                return []
            parts = {k: io.BytesIO(z.read(names[k])) for k in ("shp", "shx", "dbf") if k in names}
        r = shapefile.Reader(**parts)
        out = []
        for s in r.shapes():
            if not s.points:
                continue
            try:
                out.append(shape(s.__geo_interface__))
            except Exception:  # noqa: BLE001 - a broken shape is skipped
                continue
        return out
    except (OSError, ValueError, zipfile.BadZipFile, shapefile.ShapefileException) as e:
        log.info("nsidc_ice_edges: could not read %s (%s)", path.name, e)
        return []


def ice_rows(files: list[Path]) -> list[tuple]:
    """geo_features rows: sea_ice per hemisphere and month, sea_ice_median per hemisphere and month of the year."""
    rows = []
    for f in sorted(files):
        m = EXTENT_NAME.search(f.name)
        if m:
            h, y, mm = m.group(1).upper(), int(m.group(2)), int(m.group(3))
            geom = ice_geometry(read_shapes(f), h)
            if geom:
                rows.append(("sea_ice", f"{h}-{y}{mm:02d}", f"Sea ice {MONTHS[mm - 1]} {y}", 1,
                             {"hemi": h, "month": f"{y}-{mm:02d}"}, [], geom))
            continue
        m = MEDIAN_NAME.search(f.name)
        if m:
            h, mm = m.group(1).upper(), int(m.group(2))
            geom = edge_geometry(read_shapes(f), h)
            if geom:
                rows.append(("sea_ice_median", f"{h}-{mm:02d}", f"Middle ice edge {MONTHS[mm - 1]} 1981-2010", 1,
                             {"hemi": h, "mm": mm}, [], geom))
    return rows


def months_between(first: tuple[int, int], last: tuple[int, int]) -> list[tuple[int, int]]:
    y, m = first
    out = []
    while (y, m) <= last:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


class NSIDCIceEdges(Connector):
    source_id = "nsidc_ice_edges"
    alongside = "nsidc"  # NSIDC, one zip per month
    switch = "sea_ice_map_fetch"
    fetch_every_days = 25  # a month's outline comes out early in the next month
    keeps_files = True  # months already fetched are carried from vintage to vintage
    keep_vintages = 2  # each vintage carries every month, so older ones are not needed
    pause_seconds = PAUSE

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        last = self.last_vintage_dir(raw_dir)
        have = {p.name for p in last.iterdir()} if last else set()
        today = date.today()
        end = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
        months = months_between(FIRST, end)
        recent = set(months[-2:])
        got = tried = 0
        for hemi, h in HEMIS:
            for mm in range(1, 13):
                name = f"median_extent_{h}_{mm:02d}_1981-2010_polyline_v4.0.zip"
                if name not in have:
                    got += self._fetch(MEDIAN.format(hemi=hemi, H=h, mm=mm), raw_dir / name)
                    tried += 1
            for y, mm in months:
                name = f"extent_{h}_{y}{mm:02d}_polygon_v4.0.zip"
                if name in have and (y, mm) not in recent:
                    continue
                got += self._fetch(EXTENT.format(hemi=hemi, H=h, y=y, mm=mm, mon=MONTHS[mm - 1]), raw_dir / name)
                tried += 1
        if tried and not got and not have:
            raise ConnectorError("nsidc_ice_edges: no sea ice outline could be downloaded from NSIDC")
        if not got and last:  # nothing new: one kept file so the fetch is not empty (the rest are carried over)
            keep = next((p for p in sorted(last.iterdir()) if p.suffix.lower() == ".zip"), None)
            if keep:
                shutil.copy2(keep, raw_dir / keep.name)
        return f"NSIDC Sea Ice Index v4.0 outlines, {got} new files"

    def _fetch(self, url: str, dest: Path) -> int:
        if self.downloaded_bytes or self.fetched_urls:
            time.sleep(self.pause_seconds)
        try:
            self.get(url, dest)
            return 1
        except ConnectorError as exc:
            log.info("nsidc_ice_edges: %s not there (%s)", url.rsplit("/", 1)[-1], exc)
            dest.unlink(missing_ok=True)
            return 0

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows = ice_rows([p for p in raw_dir.iterdir() if p.suffix.lower() == ".zip"])
        if not rows:
            raise ConnectorError(f"nsidc_ice_edges: no sea ice outlines read from {raw_dir}")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("nsidc_ice_edges: %s monthly outlines, %s median edges",
                 sum(r[0] == "sea_ice" for r in rows), sum(r[0] == "sea_ice_median" for r in rows))
        return EMPTY_OBSERVATIONS
