"""Power plants and power lines for the map's Energy layers (Settings > Transport and
networks, "Power plants and power lines").

wri_gppd
    WRI's Global Power Plant Database (version 1.3, CC BY 4.0): about 35,000 plants with
    their fuel, capacity (MW), owner and year built, from the CSV on WRI's GitHub. Stored as
    the map layer power_plants. The database stopped being updated in 2021.
gridfinder
    gridfinder (Arderne et al. 2020, CC BY 4.0, Zenodo): high and medium voltage lines,
    those mapped in OpenStreetMap and those predicted from night lights and roads, as one
    GeoPackage of about 700 MB. Read once and kept as lines simplified to about 1 km and
    gathered by 1° square (geo_features layer power_lines), mapped lines rank 1, predicted 2.
osm_power_sites
    The grounds of power plants as OpenStreetMap maps them (power=plant areas, ODbL), with the
    kind of plant, read through Overpass one 20° square at a time (geo_features layer power_sites).
    A busy server (its queue full) is asked again after a wait, then the other public servers.
"""

from __future__ import annotations

import csv
import json
import logging
import re
import sqlite3
import struct
import time
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import duckdb
import numpy as np

from worldmodel_data.connectors.base import Connector, ConnectorError, ConnectorWaiting
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.layers import collection, feature
from worldmodel_data.connectors.networks import dp_line, multiline
from worldmodel_data.connectors.tabular import num
from worldmodel_data.connectors.transport import stage_geo

log = logging.getLogger(__name__)

GPPD_URL = "https://raw.githubusercontent.com/wri/global-power-plant-database/master/output_database/global_power_plant_database.csv"
GRIDFINDER_URL = "https://zenodo.org/records/3628142/files/grid.gpkg?download=1"
LINE_TOL = 0.01  # degrees (about 1 km) when simplifying power lines
FUELS = {"Hydro", "Geothermal", "Wind", "Solar", "Nuclear", "Coal", "Gas", "Oil", "Biomass", "Waste", "Storage", "Wave and Tidal",
         "Cogeneration", "Petcoke", "Other"}


def plant_features(path: Path) -> list[dict]:
    out = []
    with path.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            lat, lon = num(r.get("latitude")), num(r.get("longitude"))
            if lat is None or lon is None:
                continue
            fuel = (r.get("primary_fuel") or "Other").strip()
            year = num(r.get("commissioning_year"))
            out.append(feature({"type": "Point", "coordinates": [lon, lat]}, {
                "name": r.get("name"), "fuel": fuel if fuel in FUELS else "Other", "mw": round(num(r.get("capacity_mw")) or 0, 1) or None,
                "year": int(year) if year else None, "owner": (r.get("owner") or "").strip()[:80] or None, "country": r.get("country"),
            }))
    out.sort(key=lambda f: -(f["properties"].get("mw") or 0))
    return out


class WRIPowerPlants(Connector):
    source_id = "wri_gppd"
    switch = "power_fetch"
    fetch_every_days = 180

    def default_release(self, fetched_at: datetime) -> str:
        return "1.3.0"

    def release_from_files(self, files: list[Path]) -> str | None:
        return "1.3.0"

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(GPPD_URL, raw_dir / "global_power_plant_database.csv")
        return GPPD_URL

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.csv"))
        feats = plant_features(files[0]) if files else []
        if not feats:
            raise ConnectorError(f"wri_gppd: no power plants read in {raw_dir}")
        self.layers = [{"layer_id": "power_plants", "name": "Power plants", "kind": "point", "feature_count": len(feats),
                        "description": "Power plants sized by capacity and coloured by fuel (WRI Global Power Plant Database 1.3, 2021).",
                        "geojson": collection(feats)}]
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- GeoPackage lines
def _gpkg_wkb(blob: bytes) -> bytes:
    """The WKB inside a GeoPackage geometry blob (after its header and envelope)."""
    if blob[:2] != b"GP":
        return blob
    flags = blob[3]
    env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}.get((flags >> 1) & 0x07, 0)
    return blob[8 + env:]


def _wkb_lines(b: bytes) -> list[list[list[float]]]:
    """Lines from a WKB LineString or MultiLineString (2D, or with Z/M dropped)."""
    out: list = []

    def read(i: int) -> int:
        order = "<" if b[i] == 1 else ">"
        (t,) = struct.unpack_from(order + "I", b, i + 1)
        dims = 3 if (t // 1000) in (1, 2) or t & 0x80000000 or t & 0x40000000 else 4 if t // 1000 == 3 else 2
        base = (t & 0xFFFF) % 1000
        i += 5
        if base == 2:
            (n,) = struct.unpack_from(order + "I", b, i)
            i += 4
            pts = struct.unpack_from(order + "d" * (n * dims), b, i)
            out.append([[pts[k], pts[k + 1]] for k in range(0, len(pts), dims)])
            return i + 8 * n * dims
        if base in (5, 7):  # MultiLineString, GeometryCollection
            (n,) = struct.unpack_from(order + "I", b, i)
            i += 4
            for _ in range(n):
                i = read(i)
            return i
        raise ValueError(f"geometry type {t}")
    read(0)
    return out


def grid_rows(path: Path, tol: float = LINE_TOL) -> list[tuple]:
    """geo_features rows: power lines simplified and gathered by 1° square and by mapped or predicted."""
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        tables = con.execute("SELECT table_name, column_name FROM gpkg_geometry_columns").fetchall()
        if not tables:
            raise ConnectorError(f"gridfinder: no geometry table in {path.name}")
        table, gcol = tables[0]
        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{table}")').fetchall()]
        src = "source" if "source" in cols else None
        squares: dict[tuple[int, int, int], list] = defaultdict(list)
        for g, s in con.execute(f'SELECT "{gcol}", {f"{src}" if src else "NULL"} FROM "{table}"'):
            if not g:
                continue
            rank = 1 if s and "osm" in str(s).lower() else 2
            try:
                lines = _wkb_lines(_gpkg_wkb(bytes(g)))
            except (ValueError, struct.error):
                continue
            for ln in lines:
                if len(ln) < 2:
                    continue
                d = dp_line(ln, tol, 3)
                if not d:
                    continue
                squares[(int(d[0][0] // 1), int(d[0][1] // 1), rank)].append(d)
    finally:
        con.close()
    rows = []
    for (x, y, rank), lines in squares.items():
        rows.append(("power_lines", f"{x}_{y}_{rank}", "Power lines (mapped)" if rank == 1 else "Power lines (predicted)", rank,
                     {"rank": rank}, [], multiline(lines)))
    return rows


class Gridfinder(Connector):
    source_id = "gridfinder"
    switch = "power_fetch"
    fetch_every_days = 3650  # a 2020 release that is not updated: read once
    keeps_files = True

    def default_release(self, fetched_at: datetime) -> str:
        return "1.1.1"

    def release_from_files(self, files: list[Path]) -> str | None:
        return "1.1.1"

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(GRIDFINDER_URL, raw_dir / "grid.gpkg")
        return GRIDFINDER_URL

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.gpkg"))
        if not files:
            raise ConnectorError(f"gridfinder: grid.gpkg missing from {raw_dir}")
        rows = grid_rows(files[0])
        if not rows:
            raise ConnectorError(f"gridfinder: no power lines read in {files[0].name}")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("gridfinder: %s squares of power lines", len(rows))
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- plant grounds (OpenStreetMap)
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# The main Overpass server turns queries away when its queue is full ("at capacity", 429/502/503/504);
# then each square is asked again after a wait, and of the other public Overpass servers in turn.
# Checked 15 December 2026 from a home PC in New Zealand: overpass-api.de could not be reached at all
# (no HTTPS connection to any of its addresses, though it answers pings: it blocks some addresses);
# VK's server (maps.mail.ru) answered a 10° square in 45 s with current data; private.coffee answered
# every query at once with an error page saying its database was missing ("open64: 2 No such file or
# directory /opt/osm/db//osm3s_osm_base"); kumi.systems answered, slowly, with data six months old (last).
OVERPASS_URLS = [OVERPASS_URL, "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
                 "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
BUSY_WAITS = (30,)      # seconds before asking a busy server once more, then the next server
# A server that turns this address away (403/406: asking again only gets it banned sooner) or that is
# broken (unreachable, its database missing) is left alone for the rest of the run, not asked per square.
REFUSED_CODES = (401, 403, 406, 451)
DOWN_REMARKS = (b"No such file or directory", b"Unix_Socket", b"Connection refused", b"database")
WAIT_DAYS = 7           # busy servers with a square read within this many days: noted as waiting, not a Problem
BOX_DEG = 10            # the world read in 10° squares (504 over land and sea); small queries get a slot sooner
BOXES_A_RUN = 200       # at most this many squares in one refresh...
RUN_MINUTES = 20        # ...and no more than this long; the rest the next time, starting where this one stopped
ASK_TIMEOUT = 240       # seconds to wait for one answer (the query itself may run 180)
FAILS_IN_A_ROW = 3      # squares in a row that get no usable answer before the run stops (one bad square is skipped)
SKIP_DAYS = 7           # a square that got no usable answer goes to the back of the queue for this long
# Overpass answers 200 with a "runtime error" remark both when a query is too big (split the square)
# and when the server is busy or this address has used its quota (wait, then the next server).
BUSY_REMARKS = (b"rate_limited", b"too busy", b"Dispatcher_Client", b"at capacity")
TOO_BIG_REMARKS = (b"timed out", b"Timeout", b"out of memory", b"run out of memory")
SITE_TOL = 0.00003      # degrees (about 3 m) when simplifying an outline
SITE_MIN_M2 = 1000      # smaller grounds (a plant that is one building) are left out
# The squares read first: the key countries (west, south, east, north), each listed in the status
KEY_AREAS = {"New Zealand": (166, -48, 179, -34), "Australia": (112, -44, 154, -10), "United Kingdom": (-9, 49, 2, 61),
             "United States": (-125, 24, -66, 50)}
# OpenStreetMap's plant:source values as the power plant layer's fuels
OSM_FUEL = {
    "coal": "Coal", "lignite": "Coal", "gas": "Gas", "natural_gas": "Gas", "lng": "Gas", "biogas": "Biomass", "oil": "Oil",
    "diesel": "Oil", "gasoline": "Oil", "fuel_oil": "Oil", "nuclear": "Nuclear", "hydro": "Hydro", "water": "Hydro",
    "wind": "Wind", "solar": "Solar", "photovoltaic": "Solar", "biomass": "Biomass", "biofuel": "Biomass", "wood": "Biomass",
    "waste": "Waste", "geothermal": "Geothermal", "tidal": "Wave and Tidal", "wave": "Wave and Tidal", "battery": "Storage",
}


def overpass_remark(content: bytes) -> bytes | None:
    """Overpass's own error text in an answer, or None. With [out:json] it is a "remark" at the end of
    the JSON, but an error before any output starts (a query that ran out of time or memory, a busy
    server) comes as an XHTML page with HTTP 200 instead: "<p><strong ...>Error</strong>: runtime
    error: ...</p>". Both are read, so a square too big is split and a busy server is passed over
    whichever way the error came."""
    remark = re.search(rb'"remark"\s*:\s*"((?:[^"\\]|\\.)*)"', content[-2000:])
    if remark:
        return remark.group(1)
    head = content[:400].lstrip().lower()
    if not (head.startswith(b"<?xml") or head.startswith(b"<!doctype html") or head.startswith(b"<html")):
        return None
    errors = re.findall(rb"<strong[^>]*>\s*Error\s*</strong>\s*:?\s*(.*?)</p>", content, re.S | re.I)
    text = b" ".join(errors) if errors else re.sub(rb"<[^>]+>", b" ", re.sub(rb"(?is)<head.*?</head>", b"", content))
    text = re.sub(rb"&lt;", b"<", re.sub(rb"&gt;", b">", re.sub(rb"&quot;", b'"', re.sub(rb"&amp;", b"&", text))))
    return b" ".join(text.split())[:1000] or b"an error page with no text"


def area_boxes(w: float, s: float, e: float, n: float) -> list[tuple[int, int]]:
    """The squares (south-west corners) that cover a box."""
    lo = lambda v, base: int((v - base) // BOX_DEG) * BOX_DEG + base  # noqa: E731
    return [(x, y) for x in range(lo(w, -180), int(e), BOX_DEG) for y in range(lo(s, -60), int(n), BOX_DEG)]


def site_boxes() -> list[tuple[int, int]]:
    """The squares' south-west corners, the key countries' squares first."""
    boxes = [(w, s) for s in range(-60, 80, BOX_DEG) for w in range(-180, 180, BOX_DEG)]
    first = []
    for box in KEY_AREAS.values():
        first += [b for b in area_boxes(*box) if b not in first]
    return first + [b for b in boxes if b not in first]


def site_query(w: float, s: float, size: float) -> str:
    return (f'[out:json][timeout:180][maxsize:268435456];(way["power"="plant"]({s},{w},{s + size},{w + size});'
            f'relation["power"="plant"]({s},{w},{s + size},{w + size}););out body geom;')  # body: a relation's members too


def osm_fuel(tags: dict) -> str:
    raw = str(tags.get("plant:source") or tags.get("generator:source") or "").lower()
    for part in re.split(r"[;,]", raw):
        f = OSM_FUEL.get(part.strip())
        if f:
            return f
    if tags.get("plant:method") == "photovoltaic":
        return "Solar"
    return "Other"


def osm_mw(tags: dict) -> float | None:
    """'850 MW', '1.2 GW', '500 kW', '850' (MW): megawatts."""
    m = re.match(r"\s*([\d.]+(?:,\d{3})*)\s*([kKmMgG]?)\s*[wW]?[pP]?", str(tags.get("plant:output:electricity") or ""))
    if not m:
        return None
    try:
        v = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    unit = m.group(2).lower()
    v = v / 1000 if unit == "k" else v * 1000 if unit == "g" else v
    return round(v, 1) if v > 0 else None


def _join_rings(parts: list[list[list[float]]]) -> list[list[list[float]]]:
    """Ways joined end to end into closed rings (a relation's outer or inner members)."""
    rings, open_ = [], []
    for p in parts:
        if len(p) >= 4 and p[0] == p[-1]:
            rings.append(p)
        elif len(p) >= 2:
            open_.append(list(p))
    while open_:
        cur = open_.pop()
        grew = True
        while grew and cur[0] != cur[-1]:
            grew = False
            for i, p in enumerate(open_):
                if p[0] == cur[-1]:
                    cur += p[1:]
                elif p[-1] == cur[-1]:
                    cur += p[::-1][1:]
                elif p[-1] == cur[0]:
                    cur = p[:-1] + cur
                elif p[0] == cur[0]:
                    cur = p[::-1][:-1] + cur
                else:
                    continue
                open_.pop(i)
                grew = True
                break
        if len(cur) >= 4 and cur[0] == cur[-1]:
            rings.append(cur)
    return rings


def _hull(pts: list[list[float]]) -> list[list[float]]:
    """The convex hull of points as a closed ring (monotone chain)."""
    p = sorted(set(map(tuple, pts)))
    if len(p) < 3:
        return []

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for q in p:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], q) <= 0:
            lower.pop()
        lower.append(q)
    for q in reversed(p):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], q) <= 0:
            upper.pop()
        upper.append(q)
    ring = [list(q) for q in lower[:-1] + upper[:-1]]
    return ring + [ring[0]] if len(ring) >= 3 else []


def _inside(pt: list[float], ring: list[list[float]]) -> bool:
    x, y = pt
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def ring_m2(ring: list[list[float]]) -> float:
    """A ring's area in square metres (flat, scaled by latitude: fine at a plant's size)."""
    if len(ring) < 4:
        return 0.0
    lat = sum(p[1] for p in ring) / len(ring)
    kx, ky = 111_320 * np.cos(np.radians(lat)), 110_540
    a = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:]))
    return abs(a) / 2 * kx * ky


def _simple_ring(ring: list[list[float]]) -> list[list[float]]:
    pts = dp_line(ring[:-1] if ring[0] == ring[-1] else ring, SITE_TOL, places=5)  # open: the ends are the same point
    if len(pts) < 3:
        return []
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    return pts if len(pts) >= 4 else []


def element_polygons(el: dict, hull_nodes: bool = True) -> tuple[dict | None, float]:
    """An Overpass way or relation (answered with 'out body geom') as a Polygon or MultiPolygon
    and its area in square metres; (None, 0) when it holds no area."""
    t = el.get("tags") or {}
    pt = lambda g: [[round(p["lon"], 6), round(p["lat"], 6)] for p in g if "lon" in p]  # noqa: E731
    if el.get("type") == "way":
        outers, inners = _join_rings([pt(el.get("geometry") or [])]), []
    elif el.get("type") == "relation":
        mem = [m for m in el.get("members") or [] if m.get("type") == "way" and m.get("geometry")]
        if t.get("type") == "multipolygon":  # outer and inner rings, each perhaps drawn as several ways
            outers = _join_rings([pt(m["geometry"]) for m in mem if m.get("role") in ("outer", "")])
            inners = _join_rings([pt(m["geometry"]) for m in mem if m.get("role") == "inner"])
        else:  # a site (a hydro scheme: powerhouse, dam, switchyard...): each closed area it holds
            outers = _join_rings([g for g in (pt(m["geometry"]) for m in mem) if len(g) >= 4 and g[0] == g[-1]])
            inners = []
            dots = [[round(m["lon"], 6), round(m["lat"], 6)] for m in el.get("members") or []
                    if m.get("type") == "node" and "lon" in m]
            if hull_nodes and not outers and len(dots) >= 3:  # a wind farm drawn as its turbines: the ground they stand on
                hull = _hull(dots)
                outers = [hull] if len(hull) >= 4 else []
    else:
        return None, 0.0
    polys = []
    for o in outers:
        so = _simple_ring(o)
        if not so:
            continue
        holes = [h for h in (_simple_ring(i) for i in inners if _inside(i[0], o)) if h]
        polys.append([so, *holes])
    if not polys:
        return None, 0.0
    area = sum(ring_m2(p[0]) - sum(ring_m2(h) for h in p[1:]) for p in polys)
    geom = {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {"type": "MultiPolygon", "coordinates": polys}
    return geom, area


def site_rows(body: dict) -> list[tuple]:
    """geo_features rows (layer power_sites) from an Overpass answer: each plant's grounds with its
    fuel, capacity and operator; rank 1 for a square kilometre and more, 2 for 5 ha, else 3."""
    rows = []
    for el in body.get("elements") or []:
        t = el.get("tags") or {}
        geom, area = element_polygons(el)
        if not geom or area < SITE_MIN_M2:
            continue
        name = t.get("name:en") or t.get("name")
        fuel = osm_fuel(t)
        rank = 1 if area >= 1e6 else 2 if area >= 5e4 else 3
        props = {"name": name, "fuel": fuel, "mw": osm_mw(t), "operator": (t.get("operator") or "")[:80] or None,
                 "ha": round(area / 1e4, 1), "osm": f"{el['type']}/{el['id']}"}
        rows.append(("power_sites", f"{el['type'][0]}{el['id']}", name or f"{fuel} power plant", rank, props, [], geom))
    return rows


class OSMPowerSites(Connector):
    """The grounds of power plants as mapped in OpenStreetMap (power=plant areas), each with its
    kind of plant (plant:source), for the map's power plant grounds. Read through Overpass, one
    10° square at a time, ten seconds apart, for at most 20 minutes a refresh (the key countries
    first, the world over a few refreshes, then each square again after a year), stopping when the
    servers stay busy. Run at every refresh until every square is read, then monthly (squares
    read in the last 330 days are not asked again). progress.json says how far it has got, for
    the status in the app."""

    source_id = "osm_power_sites"
    alongside = "overpass"  # the Overpass servers, one square at a time
    switch = "power_sites_fetch"
    file_prefix = "osm_power"  # each square's answer: <file_prefix>_<w>_<s>_<size>.json
    fetch_every_days = 30  # and at every refresh while squares are still to read (more_due)
    keeps_files = True
    gap = 10.0  # Overpass is shared by everyone: one query at a time, well apart
    stage_version = 2  # 2: site relations' areas
    fetch_version = 6  # 6: VK's Overpass server; servers that refuse or are broken left alone for the run; busy runs wait
    # 5: a square with no usable answer is skipped (not the whole run); busy remarks wait; slot cooldown
    # 2: busy servers asked again, then the other public Overpass servers; relations with their members
    # 3: 10° squares with lighter queries, 20 minutes a refresh at most, progress kept after each square
    # 4: checked every refresh (not monthly) until every square is read; key countries whole first; progress.json
    _server = 0  # the Overpass server that answered last
    again_days = 330  # a square read this lately is not asked again

    # What is asked of each square and what is kept from the answer (other OpenStreetMap
    # outlines read the same way override these).
    def query(self, w: float, s: float, size: float) -> str:
        return site_query(w, s, size)

    def rows(self, body: dict) -> list[tuple]:
        return site_rows(body)

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        prev = self.last_vintage_dir(raw_dir)
        done: dict[str, str] = {}
        if prev and (prev / "fetched.json").exists():
            try:
                done = json.loads((prev / "fetched.json").read_text(encoding="utf-8"))
            except ValueError:
                done = {}
        skipped: dict[str, dict] = {}
        if prev and (prev / "skipped.json").exists():
            try:
                skipped = json.loads((prev / "skipped.json").read_text(encoding="utf-8"))
            except ValueError:
                skipped = {}
        today = date.today()
        due, later = [], []
        for w, s in site_boxes():
            k = f"{BOX_DEG}:{w}_{s}"
            last = done.get(k)
            if last and (today - datetime.strptime(last, "%Y-%m-%d").date()).days < self.again_days:
                continue
            bad = skipped.get(k, {}).get("on")
            recent = bad and (today - datetime.strptime(bad, "%Y-%m-%d").date()).days < SKIP_DAYS
            (later if recent else due).append((w, s))
        due += later  # squares that failed lately are tried after the others, so one cannot hold the rest up
        self._skipped = skipped
        got = fails = 0
        self._remark = ""
        self._until = time.monotonic() + RUN_MINUTES * 60
        self._why = "done" if not due else "limit"
        for w, s in due[:BOXES_A_RUN]:
            if time.monotonic() >= self._until:
                self._why = "time"
                log.info("%s: %s minutes used; the rest waits for the next refresh", self.source_id, RUN_MINUTES)
                break
            ok = self._read_box(raw_dir, w, s, BOX_DEG)
            if ok is None:
                break  # busy or out of time: the rest waits for the next refresh
            k = f"{BOX_DEG}:{w}_{s}"
            if ok is False:  # this square got no usable answer: skip it, go on with the next
                skipped[k] = {"on": today.isoformat(), "why": self._remark[:300]}
                fails += 1
                self._save(raw_dir, done, got, len(due))
                if fails >= FAILS_IN_A_ROW:
                    break
                continue
            fails = 0
            skipped.pop(k, None)
            done[k] = today.isoformat()
            got += 1
            # kept after each square, so a refresh that is stopped part way resumes where it was
            self._save(raw_dir, done, got, len(due))
        else:
            if got == len(due):
                self._why = "done"
        self._save(raw_dir, done, got, len(due))
        log.info("%s: %s of %s squares due read this time", self.source_id, got, len(due))
        if due and not got:
            why = {"busy": "the Overpass servers were all busy", "time": "it ran out of time",
                   "refused": "no Overpass server would take queries from this computer"}.get(self._why, f"Overpass {self._why}")
            if self._remark and self._why not in ("busy", "time"):
                why += f": {self._remark[:160]}"
            said = self._servers_said()
            if said:
                why += f": {said}"
            last = max(done.values(), default=None)
            days = (today - datetime.strptime(last, "%Y-%m-%d").date()).days if last else None
            refused = any(v[0] == "refused" for v in getattr(self, "_servers", {}).values())
            if self._why in ("busy", "time") and days is not None and days <= WAIT_DAYS and not refused:
                # Still getting somewhere (a square read lately): a busy spell, not something to fix.
                raise ConnectorWaiting(f"{self.source_id}: waiting for a free Overpass server ({why}); {len(due)} of "
                                       f"{len(site_boxes())} squares still to read, the last read on {last}. "
                                       "Nothing is lost; the next refresh carries on")
            since = f"; no square read since {last}" if last else "; no square read yet"
            raise ConnectorError(f"{self.source_id}: nothing read this time ({why}){since}; {len(due)} of {len(site_boxes())} "
                                 "squares still to read. The outlines already stored are kept; the next refresh tries again")
        return OVERPASS_URL

    @classmethod
    def more_due(cls, raw_dir: Path) -> bool:
        """Squares still to read after the stored vintage in raw_dir: refresh runs it again."""
        try:
            p = json.loads((raw_dir / "progress.json").read_text(encoding="utf-8"))
            return p.get("square_deg") != BOX_DEG or p["read"] < p["squares"]
        except (OSError, ValueError, KeyError):
            return True

    def _save(self, raw_dir: Path, done: dict, got: int, due: int) -> None:
        """fetched.json (each square's last reading) and progress.json (how far it has got)."""
        (raw_dir / "fetched.json").write_text(json.dumps(done, sort_keys=True), encoding="utf-8")
        (raw_dir / "skipped.json").write_text(json.dumps(getattr(self, "_skipped", {}), sort_keys=True, indent=1),
                                              encoding="utf-8")
        today = date.today()
        fresh = {k for k, v in done.items() if k.startswith(f"{BOX_DEG}:")
                 and (today - datetime.strptime(v, "%Y-%m-%d").date()).days < self.again_days}
        areas = {}
        for name, box in KEY_AREAS.items():
            sq = area_boxes(*box)
            areas[name] = {"read": sum(f"{BOX_DEG}:{w}_{s}" in fresh for w, s in sq), "of": len(sq)}
        (raw_dir / "progress.json").write_text(json.dumps({
            "last_read": max(done.values(), default=None), "square_deg": BOX_DEG,
            "squares": len(site_boxes()), "read": len(fresh), "this_run": got, "due_at_start": due,
            "stopped": getattr(self, "_why", ""), "minutes": RUN_MINUTES, "areas": areas,
            "skipped": len(getattr(self, "_skipped", {})), "last_remark": getattr(self, "_remark", "")[:300],
            "servers": {h: {"state": v[0], "said": v[1]} for h, v in getattr(self, "_servers", {}).items()}},
            indent=1), encoding="utf-8")

    def _ask(self, query: str):
        """An Overpass answer to a query: the server that answered last first, a busy one asked
        again after a wait, then the next. A server that turns us away or is broken is left alone
        for the rest of the run. None when none would answer."""
        states = self.__dict__.setdefault("_servers", {})
        order = OVERPASS_URLS[self._server:] + OVERPASS_URLS[:self._server]
        for url in order:
            host = url.split("/")[2]
            if states.get(host, ("",))[0] in ("refused", "down"):
                continue
            for wait in (0, *BUSY_WAITS):
                if time.monotonic() + wait > getattr(self, "_until", float("inf")):
                    self._why = "time"
                    return None  # out of time for this refresh
                if wait:
                    time.sleep(wait)
                started = time.monotonic()
                try:
                    r = self.client.post(url, data={"data": query}, timeout=ASK_TIMEOUT)
                except Exception as exc:  # noqa: BLE001
                    log.warning("%s: %s did not answer (%s)", self.source_id, host, exc)
                    states[host] = ("down", f"did not answer ({type(exc).__name__})")
                    break  # unreachable: try the next server
                self._took = time.monotonic() - started
                remark = overpass_remark(r.content) or b""
                said = " ".join(remark.decode("utf-8", "replace").split())[:160]
                if r.status_code in REFUSED_CODES:
                    log.warning("%s: %s turned this computer away (HTTP %s)", self.source_id, host, r.status_code)
                    states[host] = ("refused", f"turned us away (HTTP {r.status_code})")
                    break
                ends = r.content[:600] + r.content[-2000:] + remark
                page = r.status_code == 200 and remark and not r.content.lstrip().startswith(b"{") \
                    and not any(b in remark for b in TOO_BIG_REMARKS)
                if page and any(b in remark for b in DOWN_REMARKS) and not any(b in remark for b in BUSY_REMARKS):
                    log.warning("%s: %s is not working (%s)", self.source_id, host, said)
                    states[host] = ("down", f"not working ({said[:80]})")
                    break
                # Any other error page (HTML, not the JSON asked for) that does not say the square is too
                # big is this server's trouble: asked again after a wait, then the next server.
                busy = r.status_code in (429, 500, 502, 503, 504) or page or any(b in ends for b in BUSY_REMARKS)
                if not busy:
                    self._server = OVERPASS_URLS.index(url)
                    states[host] = ("ok", "answered")
                    return r
                states[host] = ("busy", f"busy (HTTP {r.status_code}{': ' + said[:60] if said else ''})")
                log.info("%s: %s is busy (%s%s)%s", self.source_id, host, r.status_code, f": {said}" if said else "",
                         "; asking again shortly" if wait != BUSY_WAITS[-1] else "")
        left = [h for h in (u.split("/")[2] for u in OVERPASS_URLS) if states.get(h, ("",))[0] not in ("refused", "down")]
        self._why = "busy" if left else "refused"  # refused: every server turned us away or is broken
        return None

    def _servers_said(self) -> str:
        """What each Overpass server last said this run, for the status and the failure message."""
        states = getattr(self, "_servers", {})
        return "; ".join(f"{h} {states[h][1]}" for h in (u.split("/")[2] for u in OVERPASS_URLS) if h in states)

    def _read_box(self, raw_dir: Path, w: float, s: float, size: float, depth: int = 0) -> bool | None:
        """One square into osm_power_<w>_<s>_<size>.json; a square too big to answer in time is
        read as four smaller ones (down to 1.25°). None: no Overpass server would answer, stop;
        False: this square got no usable answer (skipped, the run goes on)."""
        r = self._ask(self.query(w, s, size))
        if r is None:
            log.warning("%s: no Overpass server would answer for the square at %s,%s; "
                        "the rest waits for the next refresh", self.source_id, w, s)
            return None
        # Overpass gives each address a slot back about as long after a query as the query ran:
        # wait that long on top of the usual gap, so the next query is not turned away.
        time.sleep(self.gap + min(getattr(self, "_took", 0.0), 180.0))
        remark = overpass_remark(r.content)
        too_big = r.status_code == 200 and remark is not None and any(b in remark for b in TOO_BIG_REMARKS)
        if too_big and depth < 3:
            half = size / 2
            parts = [self._read_box(raw_dir, w + dw, s + ds, half, depth + 1)
                     for dw, ds in ((0, 0), (half, 0), (0, half), (half, half))]
            if None in parts:
                return None
            return all(parts)
        if r.status_code != 200 or remark is not None or not r.content.lstrip().startswith(b"{"):
            text = remark if remark else r.content[:300]
            self._remark = " ".join(text.decode("utf-8", "replace").split())
            log.warning("%s: Overpass answered %s for the square at %s,%s (%s); skipped this time",
                        self.source_id, r.status_code, w, s, self._remark[:160])
            self._why = f"refused ({r.status_code})"
            return False
        (raw_dir / f"{self.file_prefix}_{w:g}_{s:g}_{size:g}.json").write_bytes(r.content)
        return True

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows, seen = [], set()
        files = sorted(raw_dir.glob(f"{self.file_prefix}_*.json"))
        for f in files:
            try:
                body = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                log.warning("%s: %s is not a whole answer; skipped", self.source_id, f.name)
                continue
            for row in self.rows(body):
                if row[1] not in seen:  # a plant across two squares comes twice
                    seen.add(row[1])
                    rows.append(row)
        if not files:
            raise ConnectorError(f"{self.source_id}: no Overpass answers ({self.file_prefix}_*.json) in {raw_dir}")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("%s: %s outlines from %s squares", self.source_id, len(rows), len(files))
        return EMPTY_OBSERVATIONS
