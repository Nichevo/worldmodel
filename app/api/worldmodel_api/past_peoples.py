"""Peoples and cultures on the history maps (geo layer past_peoples, connectors/old_maps.py), the old
trade routes and the war campaigns.

Peoples are drawn only where no state is: in each year every people's area is held against the states
alive then. Mostly inside a state, it is left out, because the state is drawn. Mostly inside a state that
came from elsewhere after 1500 (peoples.yaml `newcomers`), it stays, faint: the people were still there.
The typed-in North American nations (first_peoples.yaml) win over the same people here."""

from __future__ import annotations

import json
import re
import threading
from collections import OrderedDict
from typing import Callable

from worldmodel_contract import catalogue
from worldmodel_api import longhistory

Q = Callable[[str, list], list[dict]]

COVERED = 0.5  # the share of a people's area inside states from which the states are drawn instead
_COARSE = 0.25  # degrees: the shapes compared are simplified to this
_LAYER = "past_peoples"
_lock = threading.Lock()
_index: dict = {}  # {"key": build, "rows": [...], "geoms": {key: shape}, "states": {polity_key: shape}}
_shares: OrderedDict[tuple[str, str], float] = OrderedDict()  # (people's key, state's key) -> the share of the people's area in it
_SHARES_MAX = 200_000


def _shape(text: str, tol: float = _COARSE):
    from shapely.geometry import shape

    g = shape(json.loads(text)).simplify(tol)
    return g if g.is_valid else g.buffer(0)


def _label(g) -> dict:
    """Where a people's name goes (inside its biggest piece) and how big that piece is, in square degrees."""
    big = max(getattr(g, "geoms", [g]), key=lambda x: x.area)
    pt = big.representative_point() if not big.contains(big.centroid) else big.centroid
    lon = (pt.x + 180) % 360 - 180
    return {"at": [round(lon, 2), round(pt.y, 2)], "size": round(big.area, 2)}


def _load(q: Q, build: str) -> dict:
    if _index.get("key") != build:
        rows = q("""SELECT feature_id, name, props, geojson FROM geo_features WHERE layer_id = ?""", [_LAYER])
        _index.clear()
        _shares.clear()
        geoms = {r["feature_id"]: _shape(r["geojson"]) for r in rows}
        _index.update(key=build, geoms=geoms, states={}, rows=[
            {"key": r["feature_id"], "name": r["name"], **json.loads(r["props"] or "{}"), **_label(geoms[r["feature_id"]])}
            for r in rows if not geoms[r["feature_id"]].is_empty])
    return _index


def _words(name: str) -> set[str]:
    return {w for w in re.findall(r"[^\W\d_]{4,}", name.lower())}


def _typed(year: int) -> set[str]:
    """The names of the typed-in nations alive in a year."""
    out: set[str] = set()
    for n in catalogue.first_peoples()["nations"]:
        if n["from"] <= year <= n["to"]:
            out |= {w for m in [n["name"], *n["match"]] for w in _words(m)}
    return out - {"confederacy", "nation", "after", "revolt", "mississippians"}


def in_year(q: Q, build: str, year: int, nations: bool = True) -> dict:
    """The peoples to draw in a year: [{key, name, kind, at, size, faint}]; shapes with shapes()."""
    from shapely.strtree import STRtree

    cat = catalogue.peoples()
    with _lock:
        ix = _load(q, build)
        alive = [r for r in ix["rows"] if r["from"] <= year <= r["to"]]
        if not alive:
            return {"year": year, "loaded": bool(ix["rows"]), "peoples": []}
        states = q("SELECT polity_key, name, member_of FROM polities WHERE NOT composite AND from_year <= ? AND to_year >= ?", [year, year])
        missing = [s["polity_key"] for s in states if s["polity_key"] not in ix["states"]]
        for i in range(0, len(missing), 500):
            for r in q("SELECT polity_key, geojson FROM polities WHERE polity_key IN (SELECT unnest(?))", [missing[i:i + 500]]):
                ix["states"][r["polity_key"]] = _shape(r["geojson"])
        shapes = [ix["states"][s["polity_key"]] for s in states]
        tree = STRtree(shapes) if shapes else None
        typed = _typed(year) if nations else set()
        out = []
        for p in alive:
            if p["kind"] == "people" and typed & _words(p["name"]):
                continue
            g = ix["geoms"][p["key"]]
            old = new = 0.0
            for i in (tree.query(g) if tree is not None else ()):
                s = states[i]
                k = (p["key"], s["polity_key"])
                share = _shares.get(k)
                if share is None:
                    share = _shares[k] = g.intersection(shapes[i]).area / g.area if g.area else 0.0
                    if len(_shares) > _SHARES_MAX:
                        _shares.popitem(last=False)
                names = (longhistory.strip(s["name"]), longhistory.strip(s["member_of"]))
                if year >= cat["newcomers_from"] and any(n and n.startswith(cat["newcomers"]) for n in names):
                    new += share
                else:
                    old += share
            if old >= COVERED:
                continue
            out.append({"key": p["key"], "name": p["name"], "kind": p["kind"], "map": p["map"], "at": p["at"], "size": p["size"], "faint": old + new >= COVERED,
                        **({"raw": p["raw"]} if p.get("raw") else {})})
    return {"year": year, "loaded": True, "peoples": out}


def shapes(q: Q, keys: list[str]) -> dict[str, dict]:
    if not keys:
        return {}
    return {r["feature_id"]: json.loads(r["geojson"]) for r in q(
        "SELECT feature_id, geojson FROM geo_features WHERE layer_id = ? AND feature_id IN (SELECT unnest(?))", [_LAYER, keys])}


# ----------------------------------------------------------------------------- war campaigns
def split_lands(q: Q, war: dict) -> list[dict | None]:
    """For a war told by its front line (campaigns.yaml): at each step with one, the land of each side, as
    {a: geometry, b: geometry}. The land is that of the war's `split` states that year, or, where no state's
    borders are recorded (`ground`), a rounded box (the map cuts it to the coast)."""
    from shapely.geometry import LineString, Polygon, box, mapping, shape
    from shapely.ops import unary_union

    names, ground = war.get("split"), war.get("ground")
    if not names and not ground:
        return [None] * len(war["steps"])

    def land_in(year: int):
        if ground:
            w, s, e, n = ground
            soft = min(e - w, n - s) * 0.2
            return box(w + soft, s + soft, e - soft, n - soft).buffer(soft)
        found = q("SELECT geojson FROM polities WHERE NOT composite AND name IN (SELECT unnest(?)) AND from_year <= ? AND to_year >= ?",
                  [names, year, year])
        return unary_union([shape(json.loads(r["geojson"])).buffer(0) for r in found]) if found else None

    lands: dict = {}
    out: list[dict | None] = []
    for st in war["steps"]:
        if st.get("front") and st["year"] not in lands:
            lands[st["year"]] = land_in(st["year"])
        land = lands.get(st["year"])
        if not st.get("front") or land is None:
            out.append(None)
            continue
        line = LineString(st["front"])
        (w, _), (e, _) = line.coords[0], line.coords[-1]
        north = Polygon([*line.coords, (e, 85), (w, 85)]).buffer(0)
        up, down = land.intersection(north), land.difference(north)
        a, b = (up, down) if war.get("north") == "a" else (down, up)
        out.append({"a": mapping(a), "b": mapping(b)})
    return out
