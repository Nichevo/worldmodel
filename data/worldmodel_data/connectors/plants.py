"""Steel and cement plants, and the grounds of big works seen in OpenStreetMap.

gem_steel_plants
    Global Energy Monitor's Global Iron and Steel Tracker (CC BY 4.0): about 1,200 steel plants
    worldwide with their owner and parent, status, start year and capacity by route (blast furnace
    and oxygen converter, electric arc, direct reduction). Map layer steel_plants.

gem_cement_plants
    Global Energy Monitor's Global Cement and Concrete Tracker (CC BY 4.0): about 3,000 cement
    plants with owner, status, start year, cement and clinker capacity and kind (integrated, or
    grinding only). Map layer cement_plants.

Both are handed out through a form, so they are saved by hand into var\\manual\\<source>; the
columns are found by their headings, from whichever sheets hold them (the plants and their
capacities can be on separate sheets, joined by the plant id).

osm_industry_sites
    The grounds of steel works, cement works and oil and gas sites (platforms, terminals, gas
    plants) as mapped in OpenStreetMap, read through Overpass like the power plant grounds: one
    10° square at a time, slowly, resuming where it stopped. geo_features layer industry_sites.
"""

from __future__ import annotations

import csv
import logging
import re
from datetime import datetime
from pathlib import Path

import duckdb
from worldmodel_contract import fields as spec

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.layers import collection, feature
from worldmodel_data.connectors.power import (
    SITE_MIN_M2,
    OSMPowerSites,
    element_polygons,
)
from worldmodel_data.connectors.transport import iso3_of

log = logging.getLogger(__name__)

PAGES = {"gem_steel_plants": "https://globalenergymonitor.org/projects/global-iron-and-steel-tracker/",
         "gem_cement_plants": "https://globalenergymonitor.org/projects/global-cement-and-concrete-tracker/"}


def _norm(v) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).strip()


def _f(v) -> float | None:
    if v is None or v == "" or str(v).strip() in ("-", "N/A", "unknown", ">0"):
        return None
    try:
        x = float(str(v).replace(",", "").strip())
    except ValueError:
        return None
    return x if x == x else None


def _year(v) -> int | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.year
    m = re.search(r"(1[89]\d\d|20\d\d)", str(v))
    return int(m.group(1)) if m else None


# Heading words for each column: the first heading containing all the words of any option wins.
FIELDS = {
    "id": (("plant", "id"), ("gem", "plant", "id"), ("gem", "id"), ("asset", "id")),
    "name": (("plant", "name", "english"), ("asset", "name", "english"), ("plant", "name"), ("asset", "name"), ("name",)),
    "country": (("country",),),
    "coords": (("coordinates",),),
    "lat": (("latitude",),),
    "lon": (("longitude",),),
    "status": (("operating", "status"), ("status",)),
    "start": (("start", "date"), ("start", "year"), ("start",)),
    "owner": (("owner", "name", "english"), ("owner",)),
    "parent": (("parent",),),
    "steel": (("crude", "steel", "capacity"),),
    "bof": (("bof", "steel", "capacity"), ("bof", "capacity")),
    "eaf": (("eaf", "steel", "capacity"), ("eaf", "capacity")),
    "dri": (("dri", "capacity"),),
    "bf": (("bf", "capacity"),),
    "cement": (("cement", "capacity"),),
    "clinker": (("clinker", "capacity"),),
    "equipment": (("main", "production", "equipment"), ("equipment",)),
    "plant_type": (("plant", "type"), ("production", "type")),
    "wiki": (("wiki",),),
}


# Headings that hold one of the words but are something else (GEM's 'SOE status' is state ownership).
NOT = {"status": ("soe", "detail", "year"), "start": ("age",), "owner": ("soe", "share"), "parent": ("soe", "share")}
# Sheets that are not plant tables: notes, and yearly output by kind of product.
SKIP_SHEETS = ("about", "metadata", "readme", "read me", "production", "change log")


def _columns(header: list) -> dict[str, int]:
    heads = [_norm(h) for h in header]
    out = {}
    for field, options in FIELDS.items():
        bad = NOT.get(field, ())
        for words in options:
            hit = next((i for i, h in enumerate(heads) if h and all(w in h.split() for w in words) and i not in out.values()
                        and not any(x in h.split() for x in bad)), None)
            if hit is not None:
                out[field] = hit
                break
    return out


def _tables(path: Path) -> list[tuple[dict[str, int], list[list]]]:
    """Every sheet's (columns, rows after the heading) whose heading row names a plant id or name."""
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = [r for r in csv.reader(f)]
        sheets = [rows]
    else:
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        sheets = [[list(r) for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets
                  if not any(w in ws.title.lower() for w in SKIP_SHEETS)]
        wb.close()
    out = []
    for rows in sheets:
        for i, r in enumerate(rows[:15]):
            c = _columns(r)
            if "id" in c and len(c) >= 3:
                out.append((c, rows[i + 1:]))
                break
    return out


def _latlon(c: dict, r: list) -> tuple[float, float] | None:
    g = lambda k: r[c[k]] if k in c and c[k] < len(r) else None
    lat, lon = _f(g("lat")), _f(g("lon"))
    if (lat is None or lon is None) and g("coords"):
        nums = re.findall(r"-?\d+(?:\.\d+)?", str(g("coords")))
        if len(nums) >= 2:
            lat, lon = float(nums[0]), float(nums[1])
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return lat, lon


MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def gem_release(files: list[Path]) -> str | None:
    """'2026-09' from a GEM file name: 'September 2026', 'March-2026', '2026-10' or a year alone."""
    for f in files:
        n = f.name.lower()
        m = re.search(r"\b(" + "|".join(MONTHS) + r")[a-z]*[-_ ,]*(20\d\d)", n)
        if m:
            return f"{m.group(2)}-{MONTHS.index(m.group(1)) + 1:02d}"
        m = re.search(r"(20\d\d)[-_ ]?(0[1-9]|1[0-2])?(?!\d)", n)
        if m:
            return f"{m.group(1)}-{m.group(2) or '01'}"
    return None


def owners_text(*cells) -> str:
    """'Owner / Parent' without GEM's share marks ([100.0%]) and without saying one name twice."""
    names: list[str] = []
    for cell in cells:
        for part in re.split(r";", str(cell or "")):
            n = re.sub(r"\s*\[[^\]]*%\]", "", part).strip(" ,")
            if n and n.lower() not in ("-", "unknown", "n/a") and n not in names:
                names.append(n)
    return " / ".join(names)


def plant_status(text) -> str | None:
    t = str(text or "").lower()
    if not t:
        return None
    if any(w in t for w in ("retired", "closed", "mothball", "idle", "cancel", "shelved")):
        return "closed" if "retired" in t or "closed" in t else "idle" if "idle" in t or "mothball" in t else "cancelled"
    if any(w in t for w in ("construction",)):
        return "being built"
    if any(w in t for w in ("announced", "proposed", "pre-permit", "permitted")):
        return "planned"
    if "operat" in t:
        return "operating"
    return t[:30]


def steel_route(caps: dict[str, float | None], equipment: str) -> str:
    """bf, dri, eaf or other: the route with the most capacity, else from the equipment words."""
    by = {"bf": max(caps.get("bof") or 0, caps.get("bf") or 0), "eaf": caps.get("eaf") or 0, "dri": caps.get("dri") or 0}
    best = max(by, key=lambda k: by[k])
    if by[best] > 0:
        return best
    t = equipment.lower()
    for k, r in spec.STEEL_ROUTES.items():
        if any(w in t for w in r["words"]):
            return k
    return "other"


def read_plants(path: Path, kind: str) -> list[dict]:
    """Plants from a GEM steel or cement tracker file. Capacities: steel in thousand tonnes a
    year, cement in million tonnes a year (as GEM gives them; a heading in other units is scaled)."""
    tables = _tables(path)
    plants: dict[str, dict] = {}
    extra: dict[str, dict] = {}
    for c, rows in tables:
        place = "coords" in c or ("lat" in c and "lon" in c)
        g = lambda r, k: r[c[k]] if k in c and c[k] < len(r) else None
        for r in rows:
            pid = str(g(r, "id") or "").strip()
            if not pid:
                continue
            caps = {k: _f(g(r, k)) for k in ("steel", "bof", "eaf", "dri", "bf", "cement", "clinker") if k in c}
            more = {"status": g(r, "status"), "start": g(r, "start"), "equipment": g(r, "equipment"), "plant_type": g(r, "plant_type")}
            e = extra.setdefault(pid, {})
            for k, v in {**caps, **more}.items():
                if v not in (None, "") and e.get(k) in (None, ""):
                    e[k] = v
                elif isinstance(v, (int, float)) and k in caps and isinstance(e.get(k), (int, float)) and not place:
                    e[k] = e[k] + v  # a capacities sheet with one row per unit: add the units up
            if place and pid not in plants:
                at = _latlon(c, r)
                name = re.sub(r"\s+", " ", str(g(r, "name") or "")).strip()
                if at and name:
                    owner = owners_text(g(r, "owner"), g(r, "parent"))
                    plants[pid] = {"id": pid, "name": name, "lat": round(at[0], 5), "lon": round(at[1], 5),
                                   "country": iso3_of(g(r, "country")), "owners": owner or None,
                                   "wiki": str(g(r, "wiki") or "").strip() or None}
    out = []
    for pid, p in plants.items():
        e = extra.get(pid, {})
        p["status"] = plant_status(e.get("status"))
        p["opened"] = _year(e.get("start"))
        if kind == "steel":
            cap = e.get("steel") or ((e.get("bof") or 0) + (e.get("eaf") or 0)) or None
            p["capacity"] = round(cap, 0) if cap else None
            p["iron"] = round(max(e.get("bf") or 0, e.get("dri") or 0), 0) or None
            p["route"] = steel_route(e, str(e.get("equipment") or ""))
        else:
            p["capacity"] = round(e["cement"], 3) if e.get("cement") else None
            p["clinker"] = round(e["clinker"], 3) if e.get("clinker") else None
            t = str(e.get("plant_type") or "").lower()
            p["route"] = "grinding" if "grind" in t else "integrated" if "integr" in t or p["clinker"] else None
        out.append(p)
    return out


def plant_feature(p: dict) -> dict:
    return feature({"type": "Point", "coordinates": [p["lon"], p["lat"]]}, {k: v for k, v in p.items() if k not in ("lat", "lon") and v not in (None, "")})


class _GEMPlants(Connector):
    manual = True
    keeps_files = False
    switch = "plants_fetch"
    kind = ""

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return gem_release(files)

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError(f"{self.source_id}: Global Energy Monitor hands this file out through a form: download it from "
                             f"{PAGES[self.source_id]} and save it into var\\manual\\{self.source_id}, then run load.bat {self.source_id}")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = [f for f in sorted(raw_dir.iterdir()) if f.suffix.lower() in (".xlsx", ".xlsm", ".csv")]
        if not files:
            raise ConnectorError(f"{self.source_id}: no .xlsx in {raw_dir} (download the tracker from {PAGES[self.source_id]} "
                                 f"and save it into var\\manual\\{self.source_id}, then run load.bat {self.source_id})")
        plants = [p for f in files for p in read_plants(f, self.kind)]
        if not plants:
            raise ConnectorError(f"{self.source_id}: no plants with a position found in {', '.join(f.name for f in files)}")
        biggest = max((p["capacity"] or 0 for p in plants), default=0)
        ranked = sorted((p for p in plants if p.get("capacity")), key=lambda p: -p["capacity"])
        for i, p in enumerate(ranked):
            p["rank"] = i + 1
        for p in plants:
            if p.get("capacity") and biggest:
                p["size"] = round((p["capacity"] / biggest) ** 0.5, 3)
        info = spec.PLANTS[self.kind]
        feats = sorted((plant_feature(p) for p in plants), key=lambda f: -(f["properties"].get("size") or 0))
        self.layers = [{"layer_id": info["layer"], "name": info["name"], "kind": "point", "feature_count": len(feats),
                        "description": f"{info['name']} from Global Energy Monitor's tracker (CC BY 4.0), sized by capacity ({info['unit']}).",
                        "geojson": collection(feats)}]
        log.info("%s: %s plants, %s with a capacity", self.source_id, len(plants), len(ranked))
        return EMPTY_OBSERVATIONS


class GEMSteelPlants(_GEMPlants):
    source_id = "gem_steel_plants"
    kind = "steel"


class GEMCementPlants(_GEMPlants):
    source_id = "gem_cement_plants"
    kind = "cement"


# ----------------------------------------------------------------------------- OpenStreetMap grounds
def industry_query(w: float, s: float, size: float) -> str:
    b = f"({s},{w},{s + size},{w + size})"
    return ("[out:json][timeout:180][maxsize:268435456];("
            f'way["man_made"="works"]["product"~"steel|iron|cement|clinker",i]{b};'
            f'relation["man_made"="works"]["product"~"steel|iron|cement|clinker",i]{b};'
            f'way["industrial"~"^(steelmaker|steel_mill|iron_works|cement|oil|gas|refinery|petroleum_terminal)$"]{b};'
            f'relation["industrial"~"^(steelmaker|steel_mill|iron_works|cement|oil|gas)$"]{b};'
            f'way["man_made"~"^(offshore_platform|petroleum_well)$"]{b};'
            f'node["man_made"="offshore_platform"]{b};'
            ");out body geom;")


def site_kind(t: dict) -> str | None:
    words = " ".join(str(t.get(k) or "") for k in ("product", "industrial", "man_made", "name")).lower()
    if t.get("man_made") in ("offshore_platform", "petroleum_well") or any(w in words for w in ("oil", "gas", "petroleum", "refinery")):
        return "oil and gas"
    if "cement" in words or "clinker" in words:
        return "cement"
    if any(w in words for w in ("steel", "iron")):
        return "steel"
    return None


def industry_rows(body: dict) -> list[tuple]:
    """geo_features rows (layer industry_sites): works grounds (rank 1 for a square kilometre and
    more, 2 for 5 ha, else 3) and offshore platforms (rank 2 points)."""
    rows = []
    for el in body.get("elements") or []:
        t = el.get("tags") or {}
        kind = site_kind(t)
        if not kind:
            continue
        name = t.get("name:en") or t.get("name")
        if el.get("type") == "node":
            if "lon" not in el:
                continue
            geom, area = {"type": "Point", "coordinates": [round(el["lon"], 6), round(el["lat"], 6)]}, 0.0
            rank = 2
        else:
            geom, area = element_polygons(el)
            if not geom or area < SITE_MIN_M2:
                continue
            rank = 1 if area >= 1e6 else 2 if area >= 5e4 else 3
        props = {"name": name, "kind": kind, "operator": (t.get("operator") or "")[:80] or None,
                 "platform": t.get("man_made") == "offshore_platform" or None, "ha": round(area / 1e4, 1) if area else None,
                 "osm": f"{el['type']}/{el['id']}"}
        rows.append((spec.SITES, f"{el['type'][0]}{el['id']}", name or f"{kind.capitalize()} site", rank,
                     {k: v for k, v in props.items() if v is not None}, [], geom))
    return rows


class OSMIndustrySites(OSMPowerSites):
    """Steel works, cement works and oil and gas sites from OpenStreetMap, read like the power plant
    grounds: one 10° square at a time through Overpass, New Zealand and Australia first, at most 20
    minutes a refresh, resuming where it stopped; each square again after a year."""

    source_id = "osm_industry_sites"
    switch = "industry_sites_fetch"
    file_prefix = "osm_industry"
    stage_version = 1
    fetch_version = 1

    def query(self, w: float, s: float, size: float) -> str:
        return industry_query(w, s, size)

    def rows(self, body: dict) -> list[tuple]:
        return industry_rows(body)
