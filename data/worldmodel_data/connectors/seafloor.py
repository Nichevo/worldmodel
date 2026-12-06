"""Named shapes on the sea floor for the map: undersea mountains (seamounts, guyots, knolls),
ridges, rises, trenches, troughs, plateaus, basins, canyons and fracture zones.

gebco_gazetteer
    The IHO-IOC GEBCO Gazetteer of Undersea Feature Names (about 5,400 approved names), kept
    by NOAA's National Centers for Environmental Information. Its map file is one TopoJSON
    of every name: a point to label each, and for many a line (a ridge's crest, a trench's
    axis) or an outline. Kept as the map layer undersea_features, two rows a name (the
    label point, and the line or outline where there is one), ranked so the great ridges
    and trenches show when zoomed out and the small hills and knolls only close in.
    If the download fails, save the file from the address below as gebco_gazetteer.json
    into var\\manual\\gebco_gazetteer.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.networks import dp_line
from worldmodel_data.connectors.transport import stage_geo

log = logging.getLogger(__name__)

GAZETTEER = "https://www.ngdc.noaa.gov/gazetteer/api/v1/feature-topo"
FILE = "gebco_gazetteer.json"
TOL = 0.01  # degrees, about 1 km

# The kind of feature, from the last word of its name ("Kermadec Trench"), and the rank it shows
# from: 1 when zoomed out to the world (the big shapes), 2 an ocean, 3 closer in.
KIND_RANK = {
    "ridge": 1, "rise": 1, "trench": 1, "plateau": 1, "basin": 1, "fracture zone": 1, "zone": 1, "plain": 1,
    "trough": 1, "chain": 1, "province": 1, "fan": 1, "escarpment": 1, "abyssal plain": 1, "seamount chain": 1,
    "seamount": 2, "seamounts": 2, "guyot": 2, "guyots": 2, "bank": 2, "canyon": 2, "canyons": 2, "valley": 2,
    "spur": 2, "terrace": 2, "channel": 2, "seachannel": 2, "gap": 2, "deep": 2, "passage": 2, "saddle": 2,
    "shelf": 2, "slope": 2, "caldera": 2, "peak": 2, "peaks": 2, "sill": 2,
}
TWO_WORD = ("fracture zone", "abyssal plain", "seamount chain")


def kind_of(name: str) -> str:
    """The generic term at the end of a feature's name, lower case ("seamount", "fracture zone")."""
    words = re.findall(r"[A-Za-z\-]+", name or "")
    if not words:
        return ""
    two = " ".join(words[-2:]).lower()
    return two if two in TWO_WORD else words[-1].lower()


def rank_of(kind: str) -> int:
    return KIND_RANK.get(kind, 3)


def _lon(x: float) -> float:
    return ((x + 180) % 360) - 180


# ----------------------------------------------------------------------------- TopoJSON
class Topo:
    """Reads TopoJSON geometries back into GeoJSON coordinates (arcs delta-encoded when there is a transform)."""

    def __init__(self, topo: dict):
        t = topo.get("transform") or {}
        self.sx, self.sy = (t.get("scale") or [1, 1])[:2]
        self.tx, self.ty = (t.get("translate") or [0, 0])[:2]
        self.quantised = bool(t)
        self.arcs = [self._decode(a) for a in topo.get("arcs") or []]

    def _decode(self, arc: list) -> list[list[float]]:
        out, x, y = [], 0, 0
        for p in arc:
            if self.quantised:
                x, y = x + p[0], y + p[1]
                out.append([x * self.sx + self.tx, y * self.sy + self.ty])
            else:
                out.append([float(p[0]), float(p[1])])
        return out

    def point(self, p: list) -> list[float]:
        return [p[0] * self.sx + self.tx, p[1] * self.sy + self.ty] if self.quantised else [float(p[0]), float(p[1])]

    def line(self, arcs: list[int]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in arcs:
            pts = self.arcs[~i][::-1] if i < 0 else self.arcs[i]
            out.extend(pts[1:] if out else pts)
        return out

    def geometry(self, g: dict) -> dict | None:
        kind, a = g.get("type"), g.get("arcs")
        if kind == "Point":
            return {"type": "Point", "coordinates": self.point(g["coordinates"])}
        if kind == "MultiPoint" and g.get("coordinates"):
            return {"type": "Point", "coordinates": self.point(g["coordinates"][0])}
        if kind == "LineString":
            return {"type": "LineString", "coordinates": self.line(a)}
        if kind == "MultiLineString":
            return {"type": "MultiLineString", "coordinates": [self.line(x) for x in a]}
        if kind == "Polygon":
            return {"type": "Polygon", "coordinates": [self.line(r) for r in a]}
        if kind == "MultiPolygon":
            return {"type": "MultiPolygon", "coordinates": [[self.line(r) for r in poly] for poly in a]}
        return None


def _simplified(geom: dict) -> dict | None:
    """Lines and outlines thinned to about a kilometre, rounded to 3 places."""
    kind, c = geom["type"], geom["coordinates"]
    if kind == "LineString":
        ln = dp_line(c, TOL, 3)
        return {"type": kind, "coordinates": ln} if len(ln) >= 2 else None
    if kind == "MultiLineString":
        lines = [ln for ln in (dp_line(x, TOL, 3) for x in c) if len(ln) >= 2]
        return {"type": kind, "coordinates": lines} if lines else None
    if kind == "Polygon":
        rings = [r for r in (dp_line(x, TOL, 3) for x in c) if len(r) >= 4]
        return {"type": kind, "coordinates": rings} if rings else None
    if kind == "MultiPolygon":
        polys = [p for p in ([r for r in (dp_line(x, TOL, 3) for x in poly) if len(r) >= 4] for poly in c) if p]
        return {"type": kind, "coordinates": polys} if polys else None
    return None


def feature_rows(topo: dict) -> list[tuple]:
    """geo_features rows (layer undersea_features): for each name its label point (feature id = the
    gazetteer's id) and its line or outline where it has one (id + ":shape"), both with the same rank."""
    t = Topo(topo)
    rows = []
    for oid, obj in (topo.get("objects") or {}).items():
        name = str((obj.get("properties") or {}).get("name") or "").strip()
        if not name:
            continue
        kind = kind_of(name)
        rank = rank_of(kind)
        geoms = [x for x in (t.geometry(g) for g in obj.get("geometries") or [obj]) if x]
        point = next((g for g in geoms if g["type"] == "Point"), None)
        shapes = [s for s in (_simplified(g) for g in geoms if g["type"] != "Point") if s]
        if point is None and shapes:  # no label point given: the shape's first point
            first = shapes[0]["coordinates"]
            while isinstance(first[0], list):
                first = first[0]
            point = {"type": "Point", "coordinates": first}
        if point is None:
            continue
        x, y = point["coordinates"]
        point = {"type": "Point", "coordinates": [round(_lon(x), 4), round(y, 4)]}
        fid = str(obj.get("id") or oid)
        props = {"kind": kind, "shape": "line" if any("Line" in s["type"] for s in shapes) else "area" if shapes else "point"}
        rows.append(("undersea_features", fid, name, rank, props, [], point))
        for i, s in enumerate(shapes):
            rows.append(("undersea_features", f"{fid}:shape{i or ''}", name, rank, {**props, "outline": True}, [], s))
    return rows


class GEBCOGazetteer(Connector):
    source_id = "gebco_gazetteer"
    switch = "undersea_names_fetch"
    fetch_every_days = 180  # new names are approved at a meeting or two a year

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(GAZETTEER, raw_dir / FILE)
        return GAZETTEER

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows: list[tuple] = []
        for f in sorted(x for x in raw_dir.iterdir() if x.suffix.lower() in (".json", ".topojson")):
            try:
                topo = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as e:
                log.warning("gebco_gazetteer: could not read %s (%s)", f.name, e)
                continue
            if isinstance(topo, dict) and topo.get("type") == "Topology":
                rows = feature_rows(topo)
                if rows:
                    break
        if not rows:
            raise ConnectorError(f"gebco_gazetteer: no undersea feature names read from {raw_dir}")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("gebco_gazetteer: %s names, %s lines or outlines",
                 sum(":shape" not in r[1] for r in rows), sum(":shape" in r[1] for r in rows))
        return EMPTY_OBSERVATIONS
