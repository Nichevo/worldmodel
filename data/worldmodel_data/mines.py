"""One "Big mines" map layer from several lists (worldmodel_contract.mines): the mines typed in by
hand and each list's 'mines_<list>' layer in src.raw_layers become one 'big_mines' layer, a mine
two lists share kept once. Runs while the build loads its sources, after the hospitals merge
and before the layer details (layer_tables.prepare) count the dots by country.

A dot is the same mine as one already kept when it is within MATCH_KM of it with a similar name,
or within SAME_KM whatever the names, and (when both say) mines the same metal. The first list
names and places it; output comes from the list with the newest year (with that list's yearly
series); owners, opening year, status and the rest from the first list that has them."""

from __future__ import annotations

import json
import logging
import math
import re
import unicodedata
from collections import defaultdict
from datetime import date

import duckdb

from worldmodel_contract import mines as spec
from worldmodel_data.stepcache import OFF, StepCache, key, rows_hash

log = logging.getLogger(__name__)

STOP = {"mine", "mines", "mining", "the", "of", "and", "de", "del", "la", "el", "project", "open", "pit", "underground", "opencast",
        "open-cast", "complex", "operation", "operations", "coal", "gold", "copper", "iron", "ore", "lithium", "nickel", "zinc", "mina",
        "mine's", "colliery", "deposit", "ltd", "co", "company", "jsc", "llc", "plc"}
FILL = ("owners", "operator", "opened", "closed", "status", "kind", "area_km2", "capacity", "note", "wiki", "country", "ore", "image")


def _words(name: str) -> set[str]:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return {w for w in re.findall(r"[a-z0-9]+", s) if w not in STOP and len(w) > 1}


def similar(a: str, b: str) -> bool:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) >= spec.NAME_SIMILAR


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return 6371 * math.hypot(x, math.radians(lat2 - lat1))


def typed_features() -> list[dict]:
    """The mines typed in by hand (contract mines.yaml), as layer features."""
    out = []
    for i, m in enumerate(spec.typed()):
        props = {"id": f"typed-{i}", "name": m["name"], "country": m["c"], "metal": m["metal"],
                 "also": ",".join(m.get("also") or []) or None, "output": m.get("output"), "year": m.get("year"),
                 "owners": m.get("owners"), "opened": m.get("opened"), "closed": m.get("closed"), "status": m.get("status"),
                 "kind": m.get("kind"), "note": m.get("note")}
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [m["lon"], m["lat"]]},
                    "properties": {k: v for k, v in props.items() if v not in (None, "")}})
    return out


def merge(layers: dict[str, list[dict]], this_year: int | None = None) -> list[dict]:
    """The features of each list (keyed by contract SOURCES key), merged in SOURCES order."""
    this_year = this_year or date.today().year
    cell = spec.MATCH_KM / 111.0
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    kept: list[dict] = []
    for src in spec.SOURCES:
        short = spec.SOURCES[src]["short"]
        for f in layers.get(src) or []:
            c = (f.get("geometry") or {}).get("coordinates") or []
            if len(c) < 2:
                continue
            lon, lat = float(c[0]), float(c[1])
            p = dict(f.get("properties") or {})
            name, metal = str(p.get("name") or "Mine"), p.get("metal")
            gy, gx = int(lat // cell), int(lon // (cell / max(0.2, math.cos(math.radians(lat)))))
            match = None
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for i in grid.get((gy + dy, gx + dx), ()):
                        k = kept[i]
                        mk = k["p"].get("metal")
                        if metal and mk and metal != mk and metal not in (k["p"].get("also") or "") and mk not in (p.get("also") or ""):
                            continue
                        d = _km(lat, lon, k["lat"], k["lon"])
                        if d <= spec.SAME_KM or (d <= spec.MATCH_KM and similar(name, k["p"]["name"])):
                            if match is None or d < match[1]:
                                match = (i, d)
            if match is not None:
                k = kept[match[0]]
                if short not in k["found"]:
                    k["found"].append(short)
                kp = k["p"]
                if isinstance(p.get("output"), (int, float)) and (p.get("year") or 0) > (kp.get("year") or 0) \
                        and (kp.get("metal") == metal or not kp.get("output")):
                    kp["output"], kp["year"] = p["output"], p.get("year")
                    if p.get("series"):
                        kp["series"] = p["series"]
                elif p.get("series") and not kp.get("series") and kp.get("metal") == metal:
                    kp["series"] = p["series"]
                for key_ in FILL:
                    if p.get(key_) not in (None, "") and kp.get(key_) in (None, ""):
                        kp[key_] = p[key_]
                if p.get("also"):
                    kp["also"] = ",".join(sorted(set(filter(None, (kp.get("also") or "").split(","))) | set(p["also"].split(",")) - {kp.get("metal")})) or None
                continue
            grid[(gy, gx)].append(len(kept))
            p.pop("found", None)
            kept.append({"lat": lat, "lon": lon, "found": [short], "p": p})
    biggest: dict[str, float] = defaultdict(float)
    for k in kept:
        o = k["p"].get("output")
        if isinstance(o, (int, float)) and o > 0:
            biggest[k["p"].get("metal") or "other"] = max(biggest[k["p"].get("metal") or "other"], o)
    ranks: dict[str, list[tuple[float, int]]] = defaultdict(list)
    for n, k in enumerate(kept):
        o = k["p"].get("output")
        if isinstance(o, (int, float)) and o > 0:
            ranks[k["p"].get("metal") or "other"].append((-o, n))
    rank_of = {n: i + 1 for lst in ranks.values() for i, (_, n) in enumerate(sorted(lst))}
    out = []
    for n, k in enumerate(kept):
        p = k["p"]
        p["metal"] = p.get("metal") if p.get("metal") in spec.METALS else "other"
        o = p.get("output")
        if isinstance(o, (int, float)) and o > 0 and biggest.get(p["metal"]):
            p["size"] = round(math.sqrt(o / biggest[p["metal"]]), 3)  # 1 = the biggest mine of its metal
            p["rank"] = rank_of[n]
        if p.get("opened"):
            end = p.get("closed") if p.get("status") == "closed" or p.get("closed") else this_year
            if end and end >= p["opened"]:
                p["years"] = int(end - p["opened"])
        p["found"] = " + ".join(k["found"])
        p.setdefault("id", f"mine{n}")
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(k["lon"], 5), round(k["lat"], 5)]},
                    "properties": {key_: v for key_, v in p.items() if v not in (None, "")}})
    out.sort(key=lambda f: -(f["properties"].get("size") or 0))
    return out


STEP = "big_mines"


def prepare(con: duckdb.DuckDBPyConnection, cache: StepCache = OFF) -> int:
    """Replace the mines_<list> layers in src.raw_layers with the one merged 'big_mines' layer.
    Returns its dots. When the lists (and the typed ones) are the same as at the last build, the
    merged layer saved then is used."""
    ids = [s["layer"] for s in spec.SOURCES.values() if s["layer"]]
    marks = ", ".join("?" * len(ids))
    latest = f"""SELECT layer_id, geojson, source_id, vintage FROM src.raw_layers WHERE layer_id IN ({marks})
                 QUALIFY row_number() OVER (PARTITION BY layer_id ORDER BY vintage DESC) = 1"""
    typed = typed_features()
    ck = key(STEP, rows_hash(con, latest, ids), json.dumps(typed, sort_keys=True), str(date.today().year))
    if cache.load(con, STEP, ck, {"layer": "src.raw_layers"}, first=[(f"DELETE FROM src.raw_layers WHERE layer_id IN ({marks})", ids)]):
        n = con.execute("SELECT coalesce(max(feature_count), 0) FROM src.raw_layers WHERE layer_id = ?", [spec.LAYER_ID]).fetchone()[0]
        log.info("big mines: lists unchanged since the last build; reused the %s merged mines", n)
        return n
    rows = con.execute(latest, ids).fetchall()
    layers: dict[str, list[dict]] = {"typed": typed}
    base = None
    for layer_id, geojson, source_id, vintage in rows:
        try:
            layers[spec.source_of_layer(layer_id)] = json.loads(geojson or "{}").get("features") or []
        except json.JSONDecodeError:
            log.warning("big mines: %s is not GeoJSON; left out", layer_id)
        if base is None or source_id == "mine_production":
            base = (source_id, vintage)
    con.execute(f"DELETE FROM src.raw_layers WHERE layer_id IN ({marks})", ids)
    if not rows:  # nothing read from the web yet: the typed mines alone are not worth a layer
        return 0
    feats = merge(layers)
    lists = [spec.SOURCES[k]["short"] for k in spec.SOURCES if layers.get(k)]
    cols = [c[0] for c in con.execute("SELECT * FROM src.raw_layers LIMIT 0").description]
    vals = {"layer_id": spec.LAYER_ID, "name": "Big mines", "kind": "point", "feature_count": len(feats),
            "description": f"Named mines by metal, sized by output, from {', '.join(lists)}; each mine counted once where lists share it.",
            "source_id": base[0], "vintage": base[1],
            "geojson": json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":"), ensure_ascii=False)}
    use = [c for c in cols if c in vals]
    con.execute(f"INSERT INTO src.raw_layers ({', '.join(use)}) VALUES ({', '.join('?' * len(use))})", [vals[c] for c in use])
    log.info("big mines: %s mines from %s", len(feats), ", ".join(f"{spec.SOURCES[k]['short']} {len(v)}" for k, v in layers.items() if k))
    cache.note_worked(STEP)
    cache.save(con, STEP, ck, {"layer": f"SELECT * FROM src.raw_layers WHERE layer_id = '{spec.LAYER_ID}'"})
    return len(feats)
