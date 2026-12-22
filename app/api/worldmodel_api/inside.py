"""What is inside a disaster: the people, farming and places the app already holds inside an event's
area, and the commodities and countries that makes it matter to.

The area is the Copernicus EMS activation's box when there is one, else a box round the GDACS
point sized by the kind of event (RADIUS_KM). Inside it:

* people: the GHSL population grid (geo_features layer pop_grid, the finest grid kept);
* crops and farm animals: the map's crops and animals grids (farm.view), with each one's share of
  the world's total, so "0.4% of the world's maize" says how much it matters;
* places: ports, airports, power plants (MW by fuel), refineries, LNG terminals, hospitals, data
  centres and big cities from layer_items.

A box is wider than the real flood or storm track, so every count is "up to": the words say so.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable

from worldmodel_contract import sectors as sec

Rows = Callable[..., list[dict]]

RADIUS_KM = {"EQ": 100, "TC": 150, "FL": 75, "WF": 30, "VO": 30, "TS": 100, "DR": 200}
DEFAULT_KM = 50
EMS_KINDS = {"flood": "FL", "earthquake": "EQ", "storm": "TC", "wildfire": "WF", "fire": "WF", "volcano": "VO", "tsunami": "TS", "drought": "DR"}
PLACE_LAYERS = ("ports", "airports", "power_plants", "refineries", "lng_terminals", "hospitals", "datacentres", "major_cities")
ONE = {"ports": ("port", "ports"), "airports": ("airport", "airports"), "power_plants": ("power plant", "power plants"),
       "refineries": ("refinery", "refineries"), "lng_terminals": ("LNG terminal", "LNG terminals"), "hospitals": ("hospital", "hospitals"),
       "datacentres": ("data centre", "data centres"), "major_cities": ("city of a million or more", "cities of a million or more")}
# Crops and animals of the farm grids -> the sector they feed.
FARM_SECTORS = {"wheat": "wheat", "rice": "rice", "maize": "maize", "soybeans": "soybeans", "oil_palm": "palm_oil",
                "sugar_cane": "sugar", "sugar_beet": "sugar", "cotton": "cotton", "coffee": "coffee", "cocoa": "cocoa",
                "tea": "tea", "rubber": "rubber", "barley": "barley_feed", "cattle": "beef", "sheep": "sheep", "pigs": "pork",
                "chickens": "poultry", "goats": "sheep"}
FUEL_SECTORS = {"coal": "coal", "gas": "gas", "oil": "oil", "nuclear": "uranium", "hydro": "electricity", "solar": "electricity",
                "wind": "electricity"}
WORLD_SHARE_MIN = 0.001  # a crop or animal counts as "matters" when the box holds this share of the world's


def box_round(lon: float, lat: float, km: float) -> list[float]:
    dlat = km / 111.32
    dlon = km / (111.32 * max(0.05, math.cos(math.radians(lat))))
    return [round(lon - dlon, 4), round(max(-90, lat - dlat), 4), round(lon + dlon, 4), round(min(90, lat + dlat), 4)]


def area_of(event: dict, ems: dict | None = None) -> tuple[list[float], str]:
    """The box to count in, and how it was chosen (for the words)."""
    b = (ems or {}).get("bbox")
    if b and len(b) == 4 and b[0] < b[2] and b[1] < b[3]:
        return [float(x) for x in b], "the area Copernicus EMS mapped"
    k = str(event.get("kind") or "")
    km = RADIUS_KM.get(EMS_KINDS.get(k.lower(), k.upper()), DEFAULT_KM)
    return box_round(float(event["lon"]), float(event["lat"]), km), f"within about {km} km of the event"


_KEPT: dict = {}  # (build, what) -> answer, for the warehouse's own rows(): asked once per event, the same for all


def _kept(q: Rows, what: str, fn):
    try:
        from worldmodel_api import core

        build = core._build_id() if q is core.rows else None
    except Exception:  # noqa: BLE001 - no warehouse yet
        build = None
    if build is None:
        return fn()
    k = (build, what)
    if k not in _KEPT:
        if len(_KEPT) > 50:
            _KEPT.clear()
        _KEPT[k] = fn()
    return _KEPT[k]


def _has(q: Rows, table: str) -> bool:
    def ask() -> bool:
        try:
            return bool(q("SELECT 1 FROM information_schema.tables WHERE table_name = ?", [table]))
        except Exception:  # noqa: BLE001
            return False
    return _kept(q, f"has:{table}", ask)


def people(q: Rows, box: list[float]) -> int | None:
    """People living in the box, from the finest population grid kept; None when none is loaded."""
    if not _has(q, "geo_features"):
        return None
    w, s, e, n = box
    finest = _kept(q, "pop_grid_rank", lambda: q("SELECT max(rank) AS r FROM geo_features WHERE layer_id = 'pop_grid'", []))
    r = finest[0]["r"] if finest else None
    if r is None:
        return None
    got = q("""SELECT sum(TRY_CAST(json_extract_string(props, '$.people') AS DOUBLE)) AS p FROM geo_features
               WHERE layer_id = 'pop_grid' AND rank = ? AND (west + east) / 2 BETWEEN ? AND ? AND (south + north) / 2 BETWEEN ? AND ?""",
            [r, w, e, s, n])
    v = got[0]["p"] if got else None
    return int(round(v)) if v else 0


def places(q: Rows, box: list[float]) -> dict:
    """Places in the box by layer: count, names of the biggest, and power plant MW by fuel."""
    if not _has(q, "layer_items"):
        return {}
    w, s, e, n = box
    got = q("""SELECT layer_id, item_id, any_value(name) AS name, any_value(category) AS category, any_value(size) AS size,
                      any_value(entity_id) AS entity_id
               FROM layer_items WHERE layer_id IN (SELECT unnest(?)) AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?
               GROUP BY layer_id, item_id""", [list(PLACE_LAYERS), s, n, w, e])
    out: dict = {}
    for r in got:
        o = out.setdefault(r["layer_id"], {"count": 0, "items": [], "mw_by_fuel": {}})
        o["count"] += 1
        o["items"].append({"id": r["item_id"], "name": r["name"], "size": r["size"], "category": r["category"], "country": r["entity_id"]})
        if r["layer_id"] == "power_plants" and r["size"]:
            f = str(r["category"] or "Other")
            o["mw_by_fuel"][f] = o["mw_by_fuel"].get(f, 0) + float(r["size"])
    for o in out.values():
        o["items"].sort(key=lambda x: -(x["size"] or 0))
        o["items"] = o["items"][:8]
        o["mw_by_fuel"] = {k: round(v) for k, v in sorted(o["mw_by_fuel"].items(), key=lambda kv: -kv[1])}
    return out


def farming(q: Rows, build: str, box: list[float]) -> dict | None:
    if not _has(q, "farm_grids"):
        return None
    from worldmodel_api import farm

    try:
        v = farm.view(q, build, *box)
    except Exception:  # noqa: BLE001 - farming left out
        return None
    if not v.get("loaded"):
        return None
    keep = lambda rows: [{k: r.get(k) for k in ("id", "name", "amount", "unit", "of_world", "share")} for r in rows[:8]]  # noqa: E731
    return {"crop_land_ha": v.get("crop_land_ha"), "crops": keep(v.get("crops") or []), "animals": keep(v.get("animals") or [])}


def sectors_hit(pl: dict, farm_: dict | None) -> list[dict]:
    """The commodities this area matters to, and why, most first."""
    out: dict[str, dict] = {}

    def add(sid: str, why: str, weight: float) -> None:
        s = sec.sector(sid)
        if not s:
            return
        o = out.setdefault(sid, {"id": sid, "name": s["name"], "why": [], "weight": 0.0})
        o["why"].append(why)
        o["weight"] += weight
    for r in (farm_ or {}).get("crops", []) + (farm_ or {}).get("animals", []):
        sid = FARM_SECTORS.get(r["id"])
        share = r.get("of_world") or 0
        if sid and share >= WORLD_SHARE_MIN:
            add(sid, f"{share * 100:.1f}% of the world's {r['name'].lower()}", share * 100)
    if pl.get("refineries"):
        add("oil", f"{pl['refineries']['count']} refiner{'y' if pl['refineries']['count'] == 1 else 'ies'}", pl["refineries"]["count"])
    if pl.get("lng_terminals"):
        add("gas", f"{pl['lng_terminals']['count']} LNG terminal{'s' if pl['lng_terminals']['count'] != 1 else ''}", pl["lng_terminals"]["count"])
    for fuel, mw in (pl.get("power_plants") or {}).get("mw_by_fuel", {}).items():
        sid = FUEL_SECTORS.get(fuel.lower())
        if sid and mw >= 100:
            add(sid, f"{mw:,} MW of {fuel.lower()} power plants", mw / 1000)
    if pl.get("ports"):
        add("ports", f"{pl['ports']['count']} port{'s' if pl['ports']['count'] != 1 else ''}", pl["ports"]["count"])
    return sorted(out.values(), key=lambda o: -o["weight"])


def words(p: int | None, pl: dict, farm_: dict | None, how: str) -> str:
    """One line: up to N people, the biggest places and crops, for a card."""
    bits = []
    if p:
        bits.append(f"up to {p:,} people")
    for lid in ("major_cities", "ports", "airports", "power_plants", "refineries", "lng_terminals", "hospitals"):
        o = pl.get(lid)
        if not o:
            continue
        w_ = f"{o['count']} {ONE[lid][0] if o['count'] == 1 else ONE[lid][1]}"
        if lid == "power_plants":
            mw = sum(o["mw_by_fuel"].values())
            if mw:
                w_ += f" ({mw:,} MW)"
        bits.append(w_)
    crops = [c for c in (farm_ or {}).get("crops", []) if (c.get("of_world") or 0) >= WORLD_SHARE_MIN][:3]
    if crops:
        bits.append(", ".join(f"{c['of_world'] * 100:.1f}% of the world's {c['name'].lower()}" for c in crops))
    if not bits:
        return f"Nothing the app holds {how}."
    return f"Inside {how}: " + "; ".join(bits) + "."


def inside(q: Rows, build: str, box: list[float], how: str) -> dict:
    p = people(q, box)
    pl = places(q, box)
    fm = farming(q, build, box)
    return {"box": box, "how": how, "people": p, "places": pl, "farming": fm, "sectors": sectors_hit(pl, fm),
            "words": words(p, pl, fm, how),
            "notes": ["Counts are for a box round the event, wider than the real flood, storm track or fire, so read them as 'up to'."]
            + ([] if p is not None else ["The population grid is not loaded yet (a refresh downloads it)."])
            + ([] if fm is not None else ["The crops and animals grids are not loaded yet (a refresh downloads them)."])}


def for_event(q: Rows, build: str, event: dict, ems: dict | None = None) -> dict:
    box, how = area_of(event, ems)
    return {"event": {k: event.get(k) for k in ("id", "name", "kind", "when", "lon", "lat", "country")}, **inside(q, build, box, how)}


def dumps(d: dict) -> str:
    return json.dumps(d)
