"""One "Projects being built" map layer from every list that says what is under construction
(worldmodel_contract.projects): the 'proj_<list>' layers of connectors/projects.py, the steel,
cement, mine, oil and gas field and LNG terminal layers (their rows whose status says being built),
and OpenStreetMap's roads, rail, sites and towers being built (geo_features layer construction_sites).

A project two lists share is kept once: the same kind of thing within MATCH_KM with a similar name,
or within SAME_KM whatever the names. The first list in SOURCES names and places it; the others are
listed under 'also' and fill in what it lacks. Runs while the build loads its sources, after the
Big mines and Big oil and gas fields merges. The app picks the projects it watches from this layer."""

from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import date

import duckdb
from worldmodel_contract import projects as spec

from worldmodel_data.mines import _km, _words
from worldmodel_data.stepcache import OFF, StepCache, key, rows_hash

log = logging.getLogger(__name__)

STEP = "projects_building"
MATCH_KM = 3.0
SAME_KM = 0.5
# The lists, first ones first: (layer id, short name, kind for its rows (None: the row says), size field and scale).
SOURCES: list[tuple[str, str, str | None, str | None, float]] = [
    ("proj_gem_power", "GEM power", "power", "size", 1.0),
    ("proj_eia_860m", "EIA-860M", "power", "size", 1.0),
    ("proj_uk_repd", "UK REPD", "power", "size", 1.0),
    ("proj_gem_chemicals", "GEM chemicals", "chemicals", "size", 1.0),
    ("steel_plants", "GEM steel", "steel", "capacity", 0.001),  # thousand tonnes to million
    ("cement_plants", "GEM cement", "cement", "capacity", 1.0),
    ("big_mines", "Big mines", "mine", "capacity", 1e-6),  # tonnes to million
    ("big_fields", "Big oil and gas fields", "oil_gas", "reserves_mboe", 1.0),
    ("lng_terminals", "GEM LNG terminals", "lng", "capacity", 1.0),
    ("proj_nz_infra_pipeline", "Te Waihanga", None, None, 1.0),
    ("proj_wikidata_projects", "Wikidata", None, "size", 1.0),
    (spec.SITES, "OpenStreetMap", None, "size", 1.0),
]
STOP = {"the", "of", "and", "project", "phase", "stage", "plant", "power", "station", "solar", "wind", "farm", "park", "unit", "new",
        "construction", "site", "i", "ii", "iii", "1", "2", "3", "4"}
KEEP = ("name", "sub", "owner", "url", "expected", "begun", "opened", "state", "approx", "value_nzd", "on", "pieces", "what", "osm", "height_m", "seats",
        "first", "box_km")


def similar(a: str, b: str) -> bool:
    wa, wb = _words(a) - STOP, _words(b) - STOP
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.5


def _centre(geom: dict) -> tuple[float, float] | None:
    pts: list[tuple[float, float]] = []

    def walk(c):
        if c and isinstance(c[0], (int, float)):
            pts.append((float(c[0]), float(c[1])))
        else:
            for x in c or []:
                walk(x)
    walk((geom or {}).get("coordinates"))
    if not pts:
        return None
    if (geom or {}).get("type") in ("LineString", "MultiLineString"):  # the middle point of a line, so it sits on it
        return pts[len(pts) // 2]
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def row_of(layer: str, short: str, kind: str | None, size_field: str | None, scale: float, f: dict, this_year: int) -> dict | None:
    """A list's feature as a project, or None when it is not being built (or just finished)."""
    p = dict(f.get("properties") or {})
    geom = f.get("geometry") or {}
    at = _centre(geom)
    if not at:
        return None
    st = p.get("status")
    if layer.startswith("proj_") or layer == spec.SITES:
        status = st if st in ("building", "finished", "cancelled") else spec.status_of(st)
    else:
        status = spec.status_of(st)
        if status == "finished":  # an old list's 'operating': only when it opened lately
            opened = p.get("opened") or p.get("start") or p.get("first")
            try:
                if not opened or int(str(opened)[:4]) < this_year - spec.FINISHED_YEARS:
                    return None
            except ValueError:
                return None
    if status not in ("building", "finished"):
        return None
    k = kind or p.get("kind")
    if k not in spec.KINDS:
        return None
    if k == "oil_gas" and "offshore" in str(p.get("setting") or "").lower():
        return None  # at sea: satellite pictures show water, whatever is being built
    size = p.get(size_field) if size_field else p.get("size")
    try:
        size = round(float(size) * scale, 3) if size not in (None, "") else None
    except (TypeError, ValueError):
        size = None
    name = str(p.get("name") or "").strip()
    if not name:
        return None
    out = {"id": str(p.get("id") or f"{layer}:{p.get('osm') or round(at[0], 4)}_{round(at[1], 4)}"), "name": name, "kind": k,
           "size": size, "unit": spec.KINDS[k]["unit"] or (p.get("unit") if size else None), "status": status, "country": p.get("country"), "source": short,
           "lon": round(at[0], 5), "lat": round(at[1], 5)}
    if layer == spec.SITES:
        out["id"] = f"osm:{p.get('osm') or out['id']}"
    if not layer.startswith("proj_") and layer != spec.SITES:
        out["id"] = f"{layer}:{p.get('id') or p.get('name')}"
        p.setdefault("owner", p.get("owners") or p.get("operator"))
        p.setdefault("expected", p.get("start") if status == "building" else None)
        p.setdefault("url", p.get("wiki") or p.get("page"))
    for x in KEEP:
        if p.get(x) not in (None, "", []):
            out[x] = p[x]
    if geom.get("type") != "Point":
        out["shape"] = geom  # lines (routes) and outlines (sites) are watched along their own shape
    return out


def merge(lists: list[tuple[str, list[dict]]]) -> list[dict]:
    """Projects from the lists in order, one per real project."""
    cell = MATCH_KM / 111.0
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    kept: list[dict] = []
    for short, rows in lists:
        for r in rows:
            lon, lat = r["lon"], r["lat"]
            gy, gx = int(lat // cell), int(lon // (cell / max(0.2, math.cos(math.radians(lat)))))
            match = None
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for i in grid.get((gy + dy, gx + dx), []):
                        k = kept[i]
                        if k["kind"] != r["kind"] and {k["kind"], r["kind"]} != {"power", "dam"}:
                            continue
                        d = _km(lat, lon, k["lat"], k["lon"])
                        if d <= SAME_KM or (d <= MATCH_KM and similar(k["name"], r["name"])):
                            match = i
                            break
                    if match is not None:
                        break
                if match is not None:
                    break
            if match is None:
                grid[(gy, gx)].append(len(kept))
                kept.append({**r, "sources": [short], "ids": [r["id"]]})
                continue
            k = kept[match]
            if short not in k["sources"]:
                k["sources"].append(short)
            k["ids"].append(r["id"])
            if r["status"] == "building" and k["status"] == "finished":
                pass  # the first list knows best; the card shows each list's word
            for x, v in r.items():
                if x not in k or k[x] in (None, "", []):
                    k[x] = v
    return kept


def features(projects: list[dict]) -> list[dict]:
    out = []
    for p in projects:
        props = {k: v for k, v in p.items() if k not in ("lon", "lat", "shape") and v not in (None, "", [])}
        if p.get("shape"):
            props["shape"] = json.dumps(p["shape"], separators=(",", ":"))
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [p["lon"], p["lat"]]}, "properties": props})
    return out


def prepare(con: duckdb.DuckDBPyConnection, cache: StepCache = OFF, this_year: int | None = None) -> int:
    """Add the one 'projects_building' layer to src.raw_layers (the proj_* lists go; the others stay,
    they are map layers of their own). Returns its projects."""
    this_year = this_year or date.today().year
    ids = [s[0] for s in SOURCES if s[0] != spec.SITES]
    marks = ", ".join("?" * len(ids))
    latest = f"""SELECT layer_id, geojson, source_id, vintage FROM src.raw_layers WHERE layer_id IN ({marks})
                 QUALIFY row_number() OVER (PARTITION BY layer_id ORDER BY vintage DESC) = 1"""
    has_geo = bool(con.execute("SELECT 1 FROM information_schema.tables WHERE table_schema = 'src' AND table_name = 'raw_geo_features'").fetchall())
    geo_sql = """SELECT feature_id, name, props, geojson, countries FROM src.raw_geo_features WHERE layer_id = ?
                 QUALIFY row_number() OVER (PARTITION BY feature_id ORDER BY vintage DESC) = 1"""
    typed = spec.typed_factories()
    ck = key(STEP, rows_hash(con, latest, ids), rows_hash(con, geo_sql, [spec.SITES]) if has_geo else "", str(this_year),
             json.dumps(typed, sort_keys=True))
    proj = [i for i in ids if i.startswith("proj_")]
    pm = ", ".join("?" * len(proj))
    if cache.load(con, STEP, ck, {"layer": "src.raw_layers"}, first=[(f"DELETE FROM src.raw_layers WHERE layer_id IN ({pm})", proj)]):
        n = con.execute("SELECT coalesce(max(feature_count), 0) FROM src.raw_layers WHERE layer_id = ?", [spec.LAYER_ID]).fetchone()[0]
        log.info("projects being built: lists unchanged since the last build; reused the %s projects", n)
        return n
    got = {r[0]: (r[1], r[2], r[3]) for r in con.execute(latest, ids).fetchall()}
    geo = con.execute(geo_sql, [spec.SITES]).fetchall() if has_geo else []
    con.execute(f"DELETE FROM src.raw_layers WHERE layer_id IN ({pm})", proj)
    lists: list[tuple[str, list[dict]]] = []
    base = None
    # the hand-typed big plants come first, so they name and place the project where a list shares it
    rows = [r for r in (row_of("proj_typed", spec.TYPED, "factory", None, 1.0, f, this_year) for f in typed) if r]
    if rows:
        lists.append((spec.TYPED, rows))
    for layer, short, kind, size_field, scale in SOURCES:
        if layer == spec.SITES:
            feats = []
            for fid, name, props, gj, countries in geo:
                try:
                    p = json.loads(props or "{}")
                    country = (countries or "").split(",")[0] or None
                    feats.append({"geometry": json.loads(gj), "properties": {**p, "name": p.get("name") or name, "osm": p.get("osm") or fid,
                                                                             "country": p.get("country") or country}})
                except (TypeError, ValueError):
                    continue
        elif layer in got:
            try:
                feats = json.loads(got[layer][0] or "{}").get("features") or []
            except json.JSONDecodeError:
                log.warning("projects being built: %s is not GeoJSON; left out", layer)
                continue
            if base is None:
                base = (got[layer][1], got[layer][2])
        else:
            continue
        rows = [r for r in (row_of(layer, short, kind, size_field, scale, f, this_year) for f in feats) if r]
        if rows:
            lists.append((short, rows))
    if not lists:
        return 0
    projects = merge(lists)
    feats = features(projects)
    cols = [c[0] for c in con.execute("SELECT * FROM src.raw_layers LIMIT 0").description]
    vals = {"layer_id": spec.LAYER_ID, "name": "Projects being built", "kind": "point", "feature_count": len(feats),
            "description": f"Big projects under construction (and just finished) from {', '.join(s for s, _ in lists)}; each counted once where lists share it.",
            "source_id": base[0] if base else "osm_construction", "vintage": base[1] if base else str(this_year),
            "geojson": json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":"), ensure_ascii=False)}
    use = [c for c in cols if c in vals]
    con.execute(f"INSERT INTO src.raw_layers ({', '.join(use)}) VALUES ({', '.join('?' * len(use))})", [vals[c] for c in use])
    log.info("projects being built: %s projects from %s", len(feats), ", ".join(f"{s} {len(r)}" for s, r in lists))
    cache.note_worked(STEP)
    cache.save(con, STEP, ck, {"layer": f"SELECT * FROM src.raw_layers WHERE layer_id = '{spec.LAYER_ID}'"})
    return len(feats)
