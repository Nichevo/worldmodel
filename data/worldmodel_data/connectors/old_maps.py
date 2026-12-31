"""Two more sources for the Map's history mode (Then).

* historical_basemaps: where peoples and cultures lived, for the parts of the past where no state's
  borders are recorded (Aotearoa in 1400, Australia in 1700, most of the Americas and Siberia). From
  aourednik/historical-basemaps (GPL-3.0), one world map a century, about 35 MB to download. Its maps
  hold states and colonies too: peoples.yaml says which names are peoples, and what to call them, and
  the rest is left out (states come from Cliopatria). Stored as geo layer `past_peoples`; which of
  them a year shows, and how faintly, is worked out by the API (app/api past_peoples.py).
      https://github.com/aourednik/historical-basemaps
* itinere_roads: every known road of the Roman Empire (Itiner-e, CC BY 4.0, 78 MB once), main and
  secondary, each marked certain, conjectured or hypothetical. Stored as geo layer `roman_roads`.
      https://zenodo.org/records/17122148
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path

import duckdb
import numpy as np

from worldmodel_contract import catalogue
from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.history import simplify
from worldmodel_data.connectors.networks import dp_line, lines_of, multiline
from worldmodel_data.connectors.transport import stage_geo

log = logging.getLogger(__name__)

BASEMAPS = "https://cdn.jsdelivr.net/gh/aourednik/historical-basemaps@master/geojson/{file}"
PEOPLE_TOL = 0.06  # degrees: the source is drawn for a world map
ROADS = "https://zenodo.org/api/records/17122148/files/itinere_roads.geojson/content"
ROADS_FILE = "itinere_roads.geojson"
ROAD_TOL = 0.004  # degrees, about 400 m
UNKNOWN_DATE = 9999
# Words in a name that say it is a broad group or a culture known from digging, not one people.
_CULTURE = re.compile(r"culture|civili[sz]ation|complex|bronze age|megalith|minoans|jōmon|yayoi|olmec|moche|nazca|paracas|chavín"
                      r"|chinchorro|valdivia|norte chico|hopewell|adena|poverty point|paleo-inuit|dorset|thule", re.I)
_BROAD = re.compile(r"hunter|gatherer|farmers|pastoral|nomads|peoples|foraging|fishers|fishing", re.I)


def map_file(year: int) -> str:
    return f"world_bc{-year}.geojson" if year < 0 else f"world_{year}.geojson"


def unwrapped(geometry: dict) -> dict:
    """Rings that jump across the 180 degree line made continuous (longitudes may pass 180)."""
    polys = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    out = []
    for poly in polys:
        rings = []
        for ring in poly:
            a = np.asarray([p[:2] for p in ring], dtype=float)
            if len(a) > 1 and np.abs(np.diff(a[:, 0])).max() > 180:
                a[:, 0] = np.degrees(np.unwrap(np.radians(a[:, 0])))
                a[:, 0] -= 360 * round(a[:, 0].mean() / 360)
            rings.append(a.tolist())
        out.append(rings)
    return {"type": "MultiPolygon", "coordinates": out}


def people_kind(name: str) -> str:
    """people (a named people), culture (known from what was dug up) or broad (a way of life or a
    family of many peoples)."""
    return "culture" if _CULTURE.search(name) else "broad" if _BROAD.search(name) else "people"


def people_rows(maps: dict[int, list[dict]], cat: dict | None = None) -> list[tuple]:
    """geo_features rows (layer past_peoples) from the source's maps by year. One shape that stays the
    same from map to map is one row, with the years it covers: from its map's year to the year before
    the next map, the last map to `until`."""
    cat = cat or catalogue.peoples()
    years = sorted(maps)
    ends = {y: (years[i + 1] - 1 or -1) if i + 1 < len(years) else cat["until"] for i, y in enumerate(years)}
    rows: dict[tuple[str, str], dict] = {}  # (name, shape) -> its latest row
    out = []
    for y in years:
        for ft in maps[y]:
            raw = str((ft.get("properties") or {}).get("NAME") or "").strip()
            g = ft.get("geometry")
            if raw not in cat["names"] or not g or g.get("type") not in ("Polygon", "MultiPolygon"):
                continue
            g = unwrapped(g)
            small = simplify(g, PEOPLE_TOL) or simplify(g, tol=0)
            if small is None:
                continue
            name = cat["rename"].get(raw, raw)
            key = (name, json.dumps(small["coordinates"]))
            old = rows.get(key)
            if old and old["props"]["to"] == (y - 1 or -1):
                old["props"]["to"] = ends[y]
                continue
            rows[key] = r = {"name": name, "geom": small, "props": {
                "from": y, "to": ends[y], "map": y, "kind": people_kind(name), **({"raw": raw} if raw != name else {})}}
            out.append(r)
    return [("past_peoples", f"{r['props']['map']}_{i}", r["name"], 1, r["props"], [], r["geom"]) for i, r in enumerate(out)]


class HistoricalBasemaps(Connector):
    """Peoples and cultures where no state's borders are recorded (historical-basemaps, GPL-3.0)."""
    source_id = "historical_basemaps"
    switch = "peoples_fetch"
    fetch_every_days = 182
    stage_version = 1

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        for y in catalogue.peoples()["years"]:
            self.get(BASEMAPS.format(file=map_file(y)), raw_dir / map_file(y))
        return "https://github.com/aourednik/historical-basemaps"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        maps = {}
        for y in catalogue.peoples()["years"]:
            path = raw_dir / map_file(y)
            if path.exists():
                maps[y] = json.loads(path.read_text(encoding="utf-8")).get("features") or []
        rows = people_rows(maps)
        if not rows:
            raise ConnectorError(f"historical_basemaps: no peoples read from {raw_dir}")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("historical_basemaps: %s areas of %s peoples and cultures from %s maps", len(rows), len({r[2] for r in rows}), len(maps))
        return EMPTY_OBSERVATIONS


def _year(v) -> int | None:
    try:
        y = int(float(v))
    except (TypeError, ValueError):
        return None
    return None if y == UNKNOWN_DATE else y


def from_metres(line: list) -> list[list[float]]:
    """Longitude and latitude from World Mercator metres (EPSG:3395, on the WGS 84 ellipsoid), which Itiner-e's file is in."""
    a, e = 6378137.0, 0.0818191908426215
    xy = np.asarray([p[:2] for p in line], dtype=float)
    t = np.exp(-xy[:, 1] / a)
    lat = np.pi / 2 - 2 * np.arctan(t)
    for _ in range(6):
        s = e * np.sin(lat)
        lat = np.pi / 2 - 2 * np.arctan(t * ((1 - s) / (1 + s)) ** (e / 2))
    return np.column_stack([np.degrees(xy[:, 0] / a), np.degrees(lat)]).tolist()


def road_rows(features: list[dict]) -> list[tuple]:
    """geo_features rows (layer roman_roads): rank 1 main roads, 2 the rest."""
    rows = []
    for i, ft in enumerate(features):
        p = {re.sub(r"[^a-z]", "", str(k).lower()): v for k, v in (ft.get("properties") or {}).items()}
        lines = [ln for ln in lines_of(ft.get("geometry")) if ln]
        if any(abs(ln[0][0]) > 360 or abs(ln[0][1]) > 90 for ln in lines):
            lines = [from_metres(ln) for ln in lines]
        lines = [d for d in (dp_line(ln, ROAD_TOL) for ln in lines) if d]
        if not lines:
            continue
        main = "main" in str(p.get("type") or "").lower()
        name = str(p.get("name") or "").strip() or None
        props = {"main": main, "sure": (str(p.get("segments") or p.get("segmentcertainty") or "").strip().lower() or None),
                 "from": _year(p.get("lowerdate")), "to": _year(p.get("upperdate")),
                 "built": (str(p.get("conspere") or "").strip() or None)}
        rows.append(("roman_roads", str(i), name, 1 if main else 2, {k: v for k, v in props.items() if v is not None}, [], multiline(lines)))
    return rows


class ItinereRoads(Connector):
    """The roads of the Roman Empire (Itiner-e, CC BY 4.0): about 300,000 km in 15,000 pieces."""
    source_id = "itinere_roads"
    switch = "roman_roads_fetch"
    fetch_every_days = 365  # one published version; checked yearly
    stage_version = 1

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(ROADS, raw_dir / ROADS_FILE)
        return "https://zenodo.org/records/17122148"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        found = sorted(raw_dir.glob("*roads*.geojson")) or sorted(raw_dir.glob("*.geojson"))
        if not found:
            raise ConnectorError(f"itinere_roads: {ROADS_FILE} missing from {raw_dir}")
        rows = road_rows(json.loads(found[0].read_text(encoding="utf-8")).get("features") or [])
        if not rows:
            raise ConnectorError(f"itinere_roads: no roads read from {found[0].name}")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("itinere_roads: %s pieces of road, %s of them main roads", len(rows), sum(r[3] == 1 for r in rows))
        return EMPTY_OBSERVATIONS
