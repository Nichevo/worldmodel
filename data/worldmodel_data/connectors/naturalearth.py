"""Natural Earth's extra map sets (public domain): names of land and sea, peaks, lakes, ice,
reefs, dry salt lakes, roads and ferries, disputed ground, parts of countries, lines of
latitude, small islands, and country borders as a chosen country draws them.

natural_earth
    Thirteen GeoJSON files at 1:10 million from Natural Earth's GitHub copy (about 85 MB),
    read once a year. Each becomes a geo_features layer the map asks for by window:
      ne_disputed     disputed, breakaway, claimed and leased areas, and disputed border lines
      ne_subunits     parts of countries (Scotland, Greenland, Svalbard, the Chathams...)
      ne_lat_lines    the equator, the tropics, the polar circles and the date line
      ne_land_names   mountain ranges, deserts, plains, peninsulas, islands... (a label point)
      ne_sea_names    oceans, seas, gulfs, bays, straits (a label point)
      ne_peaks        named summits and spot heights, with their heights
      ne_lakes        lakes, reservoirs and salt lakes, with their area
      ne_ice          glaciers and Antarctic ice shelves, with their area
      ne_reefs        reefs
      ne_playas       dry salt lakes and salt flats
      ne_roads        main roads, gathered by 1° square, rank and country, with their length
      ne_ferries      ferry routes
      ne_islands      small islands missing from the country outlines, each with the nearest
                      country, merged into the country shapes by the app
    With the setting map_worldview set to a country's code, that country's own view of the
    world's borders is fetched too (about 13 MB) and kept as layer ne_worldview: every
    country's outline, simplified twice (world zoom and close in).
    If a download fails, save the files from the addresses below into var\\manual\\natural_earth.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import duckdb
import numpy as np

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.networks import Grids, countries_file, dp_line, entity_ids, get_countries, lines_of, multiline
from worldmodel_data.connectors.transport import iso3_of, stage_geo

log = logging.getLogger(__name__)

NE_BASE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
PAGE = "https://www.naturalearthdata.com/downloads/10m-physical-vectors/"
FILES = {  # key -> Natural Earth file (1:10 million)
    "disputed": "ne_10m_admin_0_disputed_areas",
    "disputed_lines": "ne_10m_admin_0_boundary_lines_disputed_areas",
    "subunits": "ne_10m_admin_0_map_subunits",
    "lat_lines": "ne_10m_geographic_lines",
    "land_names": "ne_10m_geography_regions_polys",
    "sea_names": "ne_10m_geography_marine_polys",
    "peaks": "ne_10m_geography_regions_elevation_points",
    "lakes": "ne_10m_lakes",
    "glaciers": "ne_10m_glaciated_areas",
    "ice_shelves": "ne_10m_antarctic_ice_shelves_polys",
    "reefs": "ne_10m_reefs",
    "playas": "ne_10m_playas",
    "roads": "ne_10m_roads",
    "islands": "ne_10m_minor_islands",
}
# The countries whose own view of the borders Natural Earth publishes (ne_10m_admin_0_countries_<code>);
# "iso" is the view of the ISO 3166 list. "default" is Natural Earth's own (who controls the ground).
WORLDVIEWS = ("arg", "bdg", "bra", "chn", "deu", "egy", "esp", "fra", "gbr", "grc", "idn", "ind", "iso", "isr", "ita", "jpn",
              "kor", "mar", "nep", "nld", "pak", "pol", "prt", "pse", "rus", "sau", "swe", "tur", "twn", "ukr", "usa", "vnm")
CODE_FIXES = {"KOS": "XKX", "SDS": "SSD", "SAH": "ESH", "PSX": "PSE"}  # as scripts/bootstrap/slim_geojson.py
TOL = 0.01          # degrees, about 1 km, for outlines and lines kept
TOL_ROADS = 0.02    # roads, about 2 km
COARSE, FINE = 0.05, 0.01  # border view outlines: world zoom and close in
ISLAND_REACH = 40   # grid cells (0.1°, about 450 km) searched for the nearest country of a small island
KM_PER_DEG = 111.32


def url_of(name: str) -> str:
    return f"{NE_BASE}{name}.geojson"


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _p(props: dict, *keys: str):
    """The first property present under any of the keys, in any letter case (Natural Earth mixes them)."""
    low = {k.lower(): v for k, v in props.items()}
    for k in keys:
        v = low.get(k.lower())
        if v not in (None, "", -99, "-99"):
            return v
    return None


def rank_of(props: dict) -> int:
    """1 shows on the world map, 4 only close in: from Natural Earth's own zoom level for the
    feature (min_zoom, or min_label), else its scale rank."""
    z = _num(_p(props, "min_zoom", "min_label"))
    if z is not None and z > 0:
        return 1 if z < 3 else 2 if z < 4.5 else 3 if z < 6 else 4
    s = _num(_p(props, "scalerank"))
    if s is None:
        return 3
    return 1 if s <= 2 else 2 if s <= 4 else 3 if s <= 6 else 4


def _lon(x: float) -> float:
    return ((x + 180) % 360) - 180


# ----------------------------------------------------------------------------- geometry
def polys_of(geom: dict) -> list[list[list[list[float]]]]:
    if not geom:
        return []
    if geom.get("type") == "Polygon":
        return [geom["coordinates"]]
    if geom.get("type") == "MultiPolygon":
        return list(geom["coordinates"])
    return []


def thin_area(geom: dict, tol: float = TOL, places: int = 3) -> dict | None:
    """A polygon or polygons thinned and rounded; rings that thin away to nothing are dropped."""
    polys = []
    for poly in polys_of(geom):
        rings = [r for r in (dp_line(x, tol, places) for x in poly) if len(r) >= 4]
        if rings:
            polys.append(rings)
    if not polys:  # too small to thin: kept as given, rounded
        polys = [[[[round(x, places), round(y, places)] for x, y, *_ in r] for r in poly] for poly in polys_of(geom)]
        polys = [p for p in polys if p and len(p[0]) >= 4]
    if not polys:
        return None
    return {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {"type": "MultiPolygon", "coordinates": polys}


def thin_lines(geom: dict, tol: float = TOL) -> dict | None:
    return multiline([ln for ln in (dp_line(x, tol, 3) for x in lines_of(geom)) if len(ln) >= 2])


def ring_area_km2(ring: list) -> float:
    """A ring's area in square kilometres (degrees scaled by the cosine of its middle latitude)."""
    a = np.asarray(ring, dtype=float)[:, :2]
    if len(a) < 3:
        return 0.0
    x, y = a[:, 0], a[:, 1]
    deg2 = abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2
    return float(deg2 * KM_PER_DEG ** 2 * math.cos(math.radians(float(y.mean()))))


def area_km2(geom: dict) -> float:
    return sum(ring_area_km2(p[0]) - sum(ring_area_km2(h) for h in p[1:]) for p in polys_of(geom))


def line_km(lines: list) -> float:
    km = 0.0
    for ln in lines:
        a = np.asarray(ln, dtype=float)[:, :2]
        if len(a) < 2:
            continue
        d = np.diff(a, axis=0)
        d[:, 0] = (d[:, 0] + 180) % 360 - 180
        lat = np.radians((a[:-1, 1] + a[1:, 1]) / 2)
        km += float(np.sum(np.hypot(d[:, 0] * np.cos(lat), d[:, 1])) * KM_PER_DEG)
    return km


def label_point(geom: dict) -> list[float] | None:
    """A point inside the biggest part of an area (where its name goes)."""
    polys = polys_of(geom)
    if not polys:
        return None
    big = max(polys, key=lambda p: ring_area_km2(p[0]))
    try:
        from shapely.geometry import Polygon
        pt = Polygon(big[0], big[1:]).representative_point()
        return [round(_lon(pt.x), 4), round(pt.y, 4)]
    except Exception:  # noqa: BLE001 - an odd ring: the middle of its box
        a = np.asarray(big[0], dtype=float)[:, :2]
        lo, hi = a.min(0), a.max(0)
        return [round(_lon(float(lo[0] + hi[0]) / 2), 4), round(float(lo[1] + hi[1]) / 2, 4)]


def point(xy) -> dict:
    return {"type": "Point", "coordinates": [round(_lon(float(xy[0])), 4), round(float(xy[1]), 4)]}


# ----------------------------------------------------------------------------- countries
class Where:
    """Which countries a feature touches, from Natural Earth's countries on a 0.1° grid."""

    def __init__(self, countries: Path | None):
        self.grids = Grids(countries) if countries else None

    def of_points(self, pts, every: int = 1) -> list[str]:
        if self.grids is None:
            return []
        return entity_ids(self.grids.along([pts], every=every))

    def of_area(self, geom: dict) -> list[str]:
        """Countries under an area: its outline's points and its label point, most first."""
        pts = [p for poly in polys_of(geom) for p in poly[0]]
        lp = label_point(geom)
        if lp:
            pts = [lp, *pts]
        return self.of_points(pts, every=max(1, len(pts) // 200))

    def nearest(self, lon: float, lat: float) -> str | None:
        """The country at a point, else the nearest one within ISLAND_REACH grid cells."""
        if self.grids is None:
            return None
        g = self.grids
        here = g.at(lon, lat)
        if here:
            return iso3_of(here)
        r0, c0 = g.rc(lon, lat)
        rows, cols = g.grid.shape
        for k in range(1, ISLAND_REACH + 1):
            r1, r2 = max(0, r0 - k), min(rows - 1, r0 + k)
            cs = np.arange(c0 - k, c0 + k + 1) % cols
            block = g.grid[r1:r2 + 1][:, cs]
            hit = np.argwhere(block > 0)
            if len(hit):
                # the nearest filled cell in this ring of cells
                rr, cc = hit[:, 0] + r1 - r0, hit[:, 1] - k
                i = int(np.argmin(rr ** 2 + (cc * math.cos(math.radians(lat))) ** 2))
                n = int(block[hit[i][0], hit[i][1]])
                return iso3_of(g.codes[n - 1])
        return None


def country_code(props: dict) -> str | None:
    code = next((c for c in (props.get("ISO_A3"), props.get("ISO_A3_EH"), props.get("ADM0_A3")) if c and c != "-99"), None)
    return CODE_FIXES.get(code, code)


# ----------------------------------------------------------------------------- the layers
DISPUTE_KIND = {"Admin-0 claim area": "claim", "Admin-0 breakaway and disputed": "breakaway",
                "Admin-0 indeterminant": "unclear", "Admin-0 lease": "lease", "Admin-0 overlay": "overlay"}
LINE_KIND = {"Claim boundary": "claim", "Breakaway": "breakaway", "Reference line": "reference", "Elusive frontier": "unclear"}


def disputed_rows(feats: list[dict], lines: list[dict], where: Where) -> list[tuple]:
    rows = []
    for n, f in enumerate(feats):
        p = f.get("properties") or {}
        g = thin_area(f.get("geometry"))
        if not g:
            continue
        name = _p(p, "BRK_NAME", "NAME_EN", "NAME") or "Disputed area"
        props = {"kind": DISPUTE_KIND.get(p.get("featurecla"), "claim"), "note": _p(p, "NOTE_BRK"),
                 "held_by": _p(p, "ADMIN", "SOVEREIGNT"), "area_km2": round(area_km2(g)), "label": label_point(g)}
        held = iso3_of(_p(p, "ADM0_A3"))
        countries = list(dict.fromkeys([c for c in [held, *where.of_area(g)] if c]))
        rows.append(("ne_disputed", f"area{n}", str(name).replace("﻿", ""), 1, props, countries, g))
    for n, f in enumerate(lines):
        p = f.get("properties") or {}
        g = thin_lines(f.get("geometry"))
        if not g:
            continue
        sides = [_p(p, "ADM0_LEFT"), _p(p, "ADM0_RIGHT")]
        props = {"kind": LINE_KIND.get(_p(p, "FEATURECLA"), "claim"), "line": True,
                 "between": " and ".join(dict.fromkeys(s for s in sides if s))}
        countries = entity_ids([c for c in (_p(p, "ADM0_A3_L"), _p(p, "ADM0_A3_R")) if c])
        rows.append(("ne_disputed", f"line{n}", _p(p, "NAME") or "Disputed border", 1, props, countries, g))
    return rows


def subunit_rows(feats: list[dict]) -> list[tuple]:
    """Parts of countries, only for countries with more than one part (else the part is the country)."""
    parts = defaultdict(list)
    for f in feats:
        parts[_p(f.get("properties") or {}, "ADM0_A3")].append(f)
    rows = []
    for adm, fs in parts.items():
        if len(fs) < 2:
            continue
        for f in fs:
            p = f.get("properties") or {}
            g = thin_area(f.get("geometry"), 0.02)
            if not g:
                continue
            props = {"country": _p(p, "ADMIN", "SOVEREIGNT"), "kind": _p(p, "TYPE"), "area_km2": round(area_km2(g)),
                     "label": label_point(g)}
            ent = iso3_of(country_code(p) or adm)
            rows.append(("ne_subunits", str(_p(p, "SU_A3") or _p(p, "SUBUNIT")), _p(p, "SUBUNIT", "NAME") or "",
                         rank_of(p), props, [ent] if ent else [], g))
    return rows


def lat_line_rows(feats: list[dict]) -> list[tuple]:
    rows = []
    for n, f in enumerate(feats):
        p = f.get("properties") or {}
        g = thin_lines(f.get("geometry"), 0.05)
        if g:
            rows.append(("ne_lat_lines", f"line{n}", _p(p, "name_long", "name") or "", 1,
                         {"kind": "date" if _p(p, "featurecla") == "Date line" else "latitude", "note": _p(p, "note")}, [], g))
    return rows


LAND_KIND = {"Range/mtn": "range", "Island group": "islands", "Pen/cape": "cape", "Geoarea": "area", "Isthmus": "isthmus",
             "Tundra": "tundra", "Wetlands": "wetland", "Foothills": "foothills", "Lowland": "lowland"}


def name_rows(feats: list[dict], layer: str, where: Where) -> list[tuple]:
    """Land or sea names: a label point for each named area, with its kind and its countries."""
    rows = []
    for n, f in enumerate(feats):
        p = f.get("properties") or {}
        name = str(_p(p, "NAME_EN", "name_en", "NAME", "name") or "")
        if name.isupper():  # "SOUTHERN ALPS" as Natural Earth sets its labels
            name = name.title()
        g = f.get("geometry")
        lp = label_point(g)
        if not name or not lp:
            continue
        cls = str(_p(p, "FEATURECLA", "featurecla") or "")
        kind = LAND_KIND.get(cls, cls.lower()) if layer == "ne_land_names" else cls.lower()
        props = {"kind": kind, "region": _p(p, "REGION", "SUBREGION")}
        countries = where.of_area(g) if layer == "ne_land_names" else []
        rows.append((layer, f"{layer[3:]}{n}", str(name), rank_of(p), props, countries, point(lp)))
    return rows


def peak_rank(elev: float | None, props: dict) -> int:
    """Peaks by height (Natural Earth's own zoom levels hide nearly all of them until street zoom):
    1 the 7,000 m giants, 2 from 5,000 m, 3 from 2,500 m, 4 the rest."""
    s = _num(_p(props, "scalerank"))
    if s is not None and s <= 1:
        return 1
    e = abs(elev or 0)
    return 1 if e >= 7000 else 2 if e >= 5000 else 3 if e >= 2500 else 4


def peak_rows(feats: list[dict], where: Where) -> list[tuple]:
    rows = []
    for n, f in enumerate(feats):
        p = f.get("properties") or {}
        c = (f.get("geometry") or {}).get("coordinates")
        name = _p(p, "name", "name_en")
        if not c or not name:
            continue
        elev = _num(_p(p, "elevation"))
        props = {"kind": _p(p, "featurecla") or "mountain", "elevation": round(elev) if elev is not None else None,
                 "region": _p(p, "region")}
        rows.append(("ne_peaks", f"peak{n}", str(name), peak_rank(elev, p), props, where.of_points([c]), point(c)))
    return rows


def area_rows(feats: list[dict], layer: str, where: Where, kind_of=None, prefix: str = "") -> list[tuple]:
    """Lakes, ice, salt lakes: each area thinned, with its area, kind, label point and countries."""
    rows = []
    for n, f in enumerate(feats):
        p = f.get("properties") or {}
        g = thin_area(f.get("geometry"))
        if not g:
            continue
        name = _p(p, "name", "name_en")
        props = {"kind": kind_of(p) if kind_of else None, "area_km2": round(area_km2(g), 1),
                 "label": label_point(g) if name else None}
        rows.append((layer, f"{prefix}{n}", str(name or ""), rank_of(p), props, where.of_area(g), g))
    return rows


def lake_kind(p: dict) -> str:
    return {"Reservoir": "reservoir", "Alkaline Lake": "salt lake"}.get(_p(p, "featurecla"), "lake")


def reef_rows(feats: list[dict], where: Where) -> list[tuple]:
    rows = []
    for n, f in enumerate(feats):
        g = thin_lines(f.get("geometry"))
        if g:
            lines = lines_of(g)
            rows.append(("ne_reefs", f"reef{n}", "", rank_of(f.get("properties") or {}),
                         {"length_km": round(line_km(lines), 1)}, where.of_points([p for ln in lines for p in ln], 4), g))
    return rows


def road_rank(p: dict) -> int:
    """1: the main highways (shown on the world map), 2: other highways, 3: the rest."""
    s = _num(p.get("scalerank")) or 9
    if str(p.get("type")) in ("Major Highway", "Beltway") and s <= 6:
        return 1 if s <= 4 else 2
    return 2 if s <= 5 else 3


def road_rows(feats: list[dict], where: Where) -> list[tuple]:
    """Roads gathered by 1° square, rank and country (each stretch counts for the country its middle
    is in), with their length in km; ferry routes one row each."""
    squares: dict[tuple, list] = defaultdict(list)
    kinds: dict[tuple, set] = defaultdict(set)
    rows = []
    for n, f in enumerate(feats):
        p = f.get("properties") or {}
        if str(p.get("featurecla")) == "Ferry":
            g = thin_lines(f.get("geometry"))
            if g:
                lines = lines_of(g)
                pts = [q for ln in lines for q in ln]
                label = str(_p(p, "name", "label") or "")
                label = f"Ferry route {label}" if label.isdigit() else label or "Ferry route"
                rows.append(("ne_ferries", f"ferry{n}", label, 1,
                             {"seasonal": "seasonal" in str(p.get("type")).lower(), "length_km": round(line_km(lines), 1)},
                             where.of_points([pts[0], pts[-1]]), g))
            continue
        rank = road_rank(p)
        for ln in lines_of(f.get("geometry")):
            d = dp_line(ln, TOL_ROADS, 3)
            if not d:
                continue
            mid = d[len(d) // 2]
            ent = (where.of_points([mid]) or [""])[0]
            key = (int(d[0][0] // 1), int(d[0][1] // 1), rank, ent)
            squares[key].append(d)
            kinds[key].add(str(p.get("type") or "Road"))
    for (x, y, rank, ent), lines in squares.items():
        props = {"rank": rank, "length_km": round(line_km(lines), 1), "kinds": ", ".join(sorted(kinds[(x, y, rank, ent)]))}
        rows.append(("ne_roads", f"{x}_{y}_{rank}_{ent or 'sea'}", "Roads", rank, props, [ent] if ent else [], multiline(lines)))
    return rows


def island_rows(feats: list[dict], where: Where) -> list[tuple]:
    rows = []
    for n, f in enumerate(feats):
        g = thin_area(f.get("geometry"), 0.005, 3)
        if not g:
            continue
        lp = label_point(g) or [0, 0]
        ent = where.nearest(lp[0], lp[1])
        rows.append(("ne_islands", f"island{n}", "", 1, {"iso3": ent, "area_km2": round(area_km2(g), 2)}, [ent] if ent else [], g))
    return rows


def worldview_rows(feats: list[dict], view: str) -> list[tuple]:
    """Every country's outline as `view` draws it, simplified for world zoom and for close in, the
    pieces that share a code joined (as scripts/bootstrap/fine_geojson.py makes the app's own)."""
    import shapely
    from shapely.geometry import mapping, shape

    codes, names, geoms = [], [], []
    for f in feats:
        p = f.get("properties") or {}
        try:
            g = shape(f["geometry"])
        except Exception:  # noqa: BLE001
            continue
        codes.append(country_code(p))
        names.append(p.get("NAME"))
        geoms.append(g if g.is_valid else g.buffer(0))
    rows = []
    for detail, tol, places in (("coarse", COARSE, 2), ("fine", FINE, 3)):
        try:
            simple = list(shapely.coverage_simplify(geoms, tol, simplify_boundary=True))
        except Exception:  # noqa: BLE001 - shapely before 2.1, or a coverage it can't take: each on its own
            simple = [g.simplify(tol, preserve_topology=True) for g in geoms]
        joined: dict[str, tuple[str, list]] = {}
        for code, name, g in zip(codes, names, simple):
            if not code or g.is_empty:
                continue
            joined.setdefault(code, (name, []))[1].append(g)
        for code, (name, parts) in joined.items():
            g = parts[0] if len(parts) == 1 else shapely.union_all(parts)
            geom = json.loads(re.sub(r"(-?\d+\.\d{%d})\d+" % places, r"\1", json.dumps(mapping(g))))
            ent = iso3_of(code)
            rows.append(("ne_worldview", f"{detail}:{code}", name or code, 1 if detail == "coarse" else 2,
                         {"view": view, "detail": detail, "iso3": code}, [ent] if ent else [], geom))
    return rows


# ----------------------------------------------------------------------------- connector
def _settings() -> dict:
    from worldmodel_contract.local import load_settings
    from worldmodel_data.config import paths
    return load_settings(paths().home)


def worldview_wanted() -> str:
    v = str(_settings().get("map_worldview") or "default").lower()
    return v if v in WORLDVIEWS else "default"


def _read(path: Path) -> list[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("features") or []
    except (OSError, json.JSONDecodeError) as e:
        log.warning("natural_earth: could not read %s (%s)", path.name, e)
        return []


class NaturalEarth(Connector):
    """Natural Earth's extra map sets (public domain), at about 1:10 million."""
    source_id = "natural_earth"
    switch = "natural_earth_fetch"
    fetch_every_days = 365  # Natural Earth changes rarely

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        get_countries(raw_dir, self)
        failed = []
        for name in FILES.values():
            try:
                self.get(url_of(name), raw_dir / f"{name}.geojson")
            except Exception as e:  # noqa: BLE001 - one missing file leaves one layer empty, not all of them
                log.warning("natural_earth: %s not downloaded (%s)", name, e)
                failed.append(name)
        view = worldview_wanted()
        if view != "default":
            try:
                self.get(url_of(f"ne_10m_admin_0_countries_{view}"), raw_dir / f"ne_10m_admin_0_countries_{view}.geojson")
            except Exception as e:  # noqa: BLE001
                log.warning("natural_earth: borders as %s sees them not downloaded (%s)", view.upper(), e)
        if len(failed) == len(FILES):
            raise ConnectorError("natural_earth: none of the files downloaded")
        return PAGE

    def _file(self, raw_dir: Path, name: str) -> Path | None:
        p = raw_dir / f"{name}.geojson"
        return p if p.exists() else self.earlier_copy(raw_dir, f"{name}.geojson")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        feats = {k: (_read(p) if (p := self._file(raw_dir, name)) else []) for k, name in FILES.items()}
        if not any(feats.values()):
            raise ConnectorError(f"natural_earth: no Natural Earth files in {raw_dir}")
        where = Where(countries_file(raw_dir, self))
        rows = [
            *disputed_rows(feats["disputed"], feats["disputed_lines"], where),
            *subunit_rows(feats["subunits"]),
            *lat_line_rows(feats["lat_lines"]),
            *name_rows(feats["land_names"], "ne_land_names", where),
            *name_rows(feats["sea_names"], "ne_sea_names", where),
            *peak_rows(feats["peaks"], where),
            *area_rows(feats["lakes"], "ne_lakes", where, lake_kind, "lake"),
            *area_rows(feats["glaciers"], "ne_ice", where, lambda p: "glacier", "glacier"),
            *area_rows(feats["ice_shelves"], "ne_ice", where, lambda p: "ice shelf", "shelf"),
            *reef_rows(feats["reefs"], where),
            *area_rows(feats["playas"], "ne_playas", where, lambda p: "salt flat", "playa"),
            *road_rows(feats["roads"], where),
            *island_rows(feats["islands"], where),
        ]
        view = worldview_wanted()
        if view != "default":
            p = self._file(raw_dir, f"ne_10m_admin_0_countries_{view}")
            if p:
                rows += worldview_rows(_read(p), view)
            else:
                log.warning("natural_earth: no file for borders as %s sees them yet; the app keeps its own", view.upper())
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        counts = defaultdict(int)
        for r in rows:
            counts[r[0]] += 1
        log.info("natural_earth: %s", ", ".join(f"{k[3:]} {v}" for k, v in sorted(counts.items())))
        return EMPTY_OBSERVATIONS
