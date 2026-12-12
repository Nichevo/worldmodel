"""One "Big oil and gas fields" map layer from several lists (worldmodel_contract.fields): the
fields typed in by hand and each list's 'fields_<list>' layer in src.raw_layers become one
'big_fields' layer, a field two lists share kept once. Runs while the build loads its sources,
beside the Big mines merge and before the layer details count the dots by country.

A dot is the same field as one already kept when it is within MATCH_KM of it with a similar name,
or within SAME_KM whatever the names. The first list names and places it; output comes from the
list with the newest year (an official list wins a tie), with that list's yearly series; the
outlook (a forecast) from the list that has one; operator, owners, years, status and the rest
from the first list that has them."""

from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import date

import duckdb
from worldmodel_contract import fields as spec

from worldmodel_data.mines import _km, _words
from worldmodel_data.stepcache import OFF, StepCache, key, rows_hash

log = logging.getLogger(__name__)

STOP = {"field", "fields", "oil", "gas", "oilfield", "gasfield", "the", "of", "and", "complex", "unit", "area", "project", "phase",
        "development", "basin", "greater", "west", "east", "north", "south", "deep", "deepwater", "offshore", "onshore", "block",
        "condensate", "nord", "sud", "campo", "de", "del", "la", "el", "al", "1", "2", "3", "i", "ii", "iii"}
FILL = ("country", "kind", "status", "setting", "operator", "owners", "found", "fid", "first", "shut", "reserves_mboe",
        "reserves_year", "recoverable_mboe", "basin", "image", "wiki", "page", "note", "grade", "basin_play")


def similar(a: str, b: str) -> bool:
    wa, wb = _words(a) - STOP, _words(b) - STOP
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) >= spec.NAME_SIMILAR


def typed_features() -> list[dict]:
    """The fields typed in by hand (contract oil_gas_fields.yaml), as layer features."""
    out = []
    for i, f in enumerate(spec.typed()):
        oil, gas = f.get("oil_kbd"), f.get("gas_mcmd")
        props = {"id": f"typed-{i}", "name": f["name"], "country": f["c"], "kind": f["kind"], "setting": f.get("setting"),
                 "status": f.get("status") or ("shut" if f.get("shut") else "producing"), "operator": f.get("operator"),
                 "owners": f.get("owners"), "found": f.get("found"), "fid": f.get("fid"), "first": f.get("first"), "shut": f.get("shut"),
                 "oil_kbd": oil, "gas_mcmd": gas, "boe_kbd": spec.boe_kbd(oil, gas), "year": f.get("year"),
                 "grade": f.get("grade"), "basin_play": True if f.get("basin") else None, "note": f.get("note"),
                 "aka": "|".join(f.get("aka") or []) or None}
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [f["lon"], f["lat"]]},
                    "properties": {k: v for k, v in props.items() if v not in (None, "")}})
    return out


def _names(p: dict) -> list[str]:
    return [str(p.get("name") or "")] + [n for n in str(p.get("aka") or "").split("|") if n]


def merge(layers: dict[str, list[dict]], this_year: int | None = None) -> list[dict]:
    """The features of each list (keyed by contract SOURCES key), merged in SOURCES order."""
    this_year = this_year or date.today().year
    cell = spec.MATCH_KM / 111.0
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    kept: list[dict] = []
    for src in spec.SOURCES:
        short = spec.SOURCES[src]["short"]
        official = src in spec.OFFICIAL
        for f in layers.get(src) or []:
            c = (f.get("geometry") or {}).get("coordinates") or []
            if len(c) < 2:
                continue
            lon, lat = float(c[0]), float(c[1])
            p = dict(f.get("properties") or {})
            p.pop("found_by", None)
            gy, gx = int(lat // cell), int(lon // (cell / max(0.2, math.cos(math.radians(lat)))))
            match = None
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for i in grid.get((gy + dy, gx + dx), ()):
                        k = kept[i]
                        if p.get("country") and k["p"].get("country") and p["country"] != k["p"]["country"]:
                            continue
                        d = _km(lat, lon, k["lat"], k["lon"])
                        named = any(similar(a, b) for a in _names(p) for b in _names(k["p"]))
                        if d <= spec.SAME_KM and not (k["p"].get("basin_play") or p.get("basin_play")) or (d <= spec.MATCH_KM and named) \
                                or (named and k["p"].get("basin_play") and d <= 4 * spec.MATCH_KM):
                            if match is None or d < match[1]:
                                match = (i, d)
            if match is not None:
                k = kept[match[0]]
                if short not in k["found"]:
                    k["found"].append(short)
                kp = k["p"]
                y, ky = p.get("year") or 0, kp.get("year") or 0
                newer = isinstance(p.get("boe_kbd"), (int, float)) and (y > ky or (y == ky and official and not k.get("official")))
                if newer:
                    for key_ in ("oil_kbd", "gas_mcmd", "boe_kbd", "year", "forecast"):
                        kp[key_] = p.get(key_)
                    k["official"] = official
                if p.get("series") and (not kp.get("series") or official):
                    kp["series"] = p["series"]
                if p.get("outlook") and not kp.get("outlook"):
                    kp["outlook"] = p["outlook"]
                if official:  # an official list's status, operator and reserves are newer than a typed or tracker one
                    for key_ in ("status", "operator", "reserves_mboe", "reserves_year", "recoverable_mboe", "page"):
                        if p.get(key_) not in (None, ""):
                            kp[key_] = p[key_]
                for key_ in FILL:
                    if p.get(key_) not in (None, "") and kp.get(key_) in (None, ""):
                        kp[key_] = p[key_]
                continue
            grid[(gy, gx)].append(len(kept))
            kept.append({"lat": lat, "lon": lon, "found": [short], "p": p, "official": official})
    biggest = max((k["p"].get("boe_kbd") or 0 for k in kept), default=0)
    ranked = sorted((n for n, k in enumerate(kept) if (k["p"].get("boe_kbd") or 0) > 0), key=lambda n: -kept[n]["p"]["boe_kbd"])
    rank_of = {n: i + 1 for i, n in enumerate(ranked)}
    out = []
    for n, k in enumerate(kept):
        p = k["p"]
        p["kind"] = p.get("kind") if p.get("kind") in spec.KINDS else spec.kind_from_output(p.get("oil_kbd"), p.get("gas_mcmd")) or "oil"
        if (p.get("boe_kbd") or 0) > 0 and biggest:
            p["size"] = round(math.sqrt(p["boe_kbd"] / biggest), 3)  # 1 = the biggest field
            p["rank"] = rank_of[n]
        if p.get("first"):
            end = p.get("shut") if p.get("status") == "shut" and p.get("shut") else this_year
            if end and end >= p["first"]:
                p["years"] = int(end - p["first"])
        if p.get("reserves_mboe") and (p.get("boe_kbd") or 0) > 0 and p.get("status") != "shut":
            p["years_left"] = round(p["reserves_mboe"] * 1000 / (p["boe_kbd"] * 365), 1)
        p["found_by"] = " + ".join(k["found"])
        p.pop("aka", None)
        p.setdefault("id", f"field{n}")
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(k["lon"], 5), round(k["lat"], 5)]},
                    "properties": {key_: v for key_, v in p.items() if v not in (None, "")}})
    out.sort(key=lambda f: -(f["properties"].get("size") or 0))
    return out


STEP = "big_fields"


def prepare(con: duckdb.DuckDBPyConnection, cache: StepCache = OFF) -> int:
    """Replace the fields_<list> layers in src.raw_layers with the one merged 'big_fields' layer.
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
        log.info("big fields: lists unchanged since the last build; reused the %s merged fields", n)
        return n
    rows = con.execute(latest, ids).fetchall()
    layers: dict[str, list[dict]] = {"typed": typed}
    base = None
    for layer_id, geojson, source_id, vintage in rows:
        try:
            layers[spec.source_of_layer(layer_id)] = json.loads(geojson or "{}").get("features") or []
        except json.JSONDecodeError:
            log.warning("big fields: %s is not GeoJSON; left out", layer_id)
        if base is None or source_id == "gem_oil_gas_fields":
            base = (source_id, vintage)
    con.execute(f"DELETE FROM src.raw_layers WHERE layer_id IN ({marks})", ids)
    if not rows:  # nothing read from the web yet (the first refresh reads Norway, the UK, NZ and Wikidata)
        return 0
    feats = merge(layers)
    lists = [spec.SOURCES[k]["short"] for k in spec.SOURCES if layers.get(k)]
    cols = [c[0] for c in con.execute("SELECT * FROM src.raw_layers LIMIT 0").description]
    vals = {"layer_id": spec.LAYER_ID, "name": "Big oil and gas fields", "kind": "point", "feature_count": len(feats),
            "description": f"Named oil and gas fields, sized by output, from {', '.join(lists)}; each field counted once where lists share it.",
            "source_id": base[0], "vintage": base[1],
            "geojson": json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":"), ensure_ascii=False)}
    use = [c for c in cols if c in vals]
    con.execute(f"INSERT INTO src.raw_layers ({', '.join(use)}) VALUES ({', '.join('?' * len(use))})", [vals[c] for c in use])
    log.info("big fields: %s fields from %s", len(feats), ", ".join(f"{spec.SOURCES[k]['short']} {len(v)}" for k, v in layers.items() if k))
    cache.note_worked(STEP)
    cache.save(con, STEP, ck, {"layer": f"SELECT * FROM src.raw_layers WHERE layer_id = '{spec.LAYER_ID}'"})
    return len(feats)
