"""Weapons through time (Long history > Weapons, and "Weapons then" on the World map by year).

* overview(): the typed-in catalogue (worldmodel_contract weapons.yaml) with, for each weapon
  Seshat records, how many of the states it has coded had it, and the first year a state in
  each region is coded with it;
* levels(): for every state alive in a year, its level (stone and wood up to nuclear): from
  Seshat where the state is coded, else from its region's dates in the catalogue (marked as
  an estimate), and nuclear powers by Wikidata id;
* forts(): castles against forts built, by century, from the castles layer;
* arms_by_type(): major weapons a country bought and sold since 1950 by kind (SIPRI's deals,
  sorted into kinds by their description), by decade.

Every function answers something sensible on a warehouse without the tables it reads.
"""

from __future__ import annotations

import re
from typing import Callable

from worldmodel_contract import catalogue

Q = Callable[[str, list], list[dict]]

# Seshat variables that set a level (the rest are shown, not used for the colour)
TECH_LEVEL = {"coppers": 2, "bronzes": 2, "irons": 3, "steels": 3, "gunpowder-siege-artilleries": 4, "handheld-firearms": 4}
GUNS = ("gunpowder-siege-artilleries", "handheld-firearms")
MUSKET_AGE = 1550  # a state coded with both guns from here is a "muskets and cannon" state
SESHAT_URL = "https://seshat-db.com/core/polity/"


def _safe(q: Q, sql: str, params: list | None = None) -> list[dict]:
    try:
        return q(sql, params or [])
    except Exception:  # noqa: BLE001 - a warehouse without the table (before 1.18.0)
        return []


def _present(value: str | None) -> bool:
    return bool(value) and value.startswith("present")


def _coded(value: str | None) -> bool:
    return bool(value) and (value.startswith("present") or value.startswith("absent"))


def overview(q: Q) -> dict:
    cat = catalogue.weapons()
    h = catalogue.history()
    regions = [{"id": r["id"], "name": r["name"]} for r in [*h["regions"], h["pacific"]]]
    counts = {r["tech"]: r for r in _safe(q, """
        SELECT tech, count(DISTINCT polity) FILTER (WHERE value LIKE 'present%') AS have,
               count(DISTINCT polity) FILTER (WHERE value LIKE 'present%' OR value LIKE 'absent%') AS coded
        FROM weapon_presence GROUP BY tech""")}
    # The first year a state in each region is coded with each technology (by the region of its borders).
    first: dict[str, dict[str, int]] = {}
    for r in _safe(q, """
        WITH ids AS (SELECT DISTINCT region, trim(unnest(string_split(seshat_id, ';'))) AS sid
                     FROM polities WHERE seshat_id IS NOT NULL AND region IS NOT NULL)
        SELECT w.tech, i.region, min(coalesce(w.year_from, w.polity_from)) AS y
        FROM weapon_presence w JOIN ids i ON i.sid = w.polity
        WHERE w.value LIKE 'present%' AND coalesce(w.year_from, w.polity_from) IS NOT NULL GROUP BY 1, 2"""):
        first.setdefault(r["tech"], {})[r["region"]] = int(r["y"])
    states = _safe(q, "SELECT count(DISTINCT polity) AS n, max(vintage) AS v FROM weapon_presence")
    weapons = []
    for w in cat["weapons"]:
        c = counts.get(w["seshat"] or "")
        weapons.append({**w, "seshat_have": c["have"] if c else None, "seshat_coded": c["coded"] if c else None,
                        "seshat_first": first.get(w["seshat"] or "", {})})
    return {"levels": cat["levels"], "lanes": cat["lanes"], "regions": regions, "region_levels": cat["region_levels"],
            "nuclear": cat["nuclear"], "weapons": weapons, "battles": cat["battles"], "aotearoa": cat["aotearoa"],
            "seshat": {"states": states[0]["n"] if states else 0, "vintage": states[0]["v"] if states else None}}


def region_level(region: str | None, year: int, at_least: int = 1) -> int:
    """The level a region's states had reached by a year (the catalogue's estimate), from at_least up."""
    dates = catalogue.weapons()["region_levels"].get(region or "", {})
    got = [lv for lv, y in dates.items() if y <= year and lv >= at_least]
    return max(got, default=1 if at_least <= 1 else 0)


def nuclear_by_qid(year: int) -> dict[str, str]:
    return {n["wikidata"]: n["name"] for n in catalogue.weapons()["nuclear"]
            if n["from"] <= year and (n["to"] is None or year <= n["to"])}


def seshat_level(rows: list[dict], year: int) -> tuple[int, list[str]] | None:
    """A state's level from its Seshat records that hold in a year, with the technologies it had;
    None when Seshat has none of the level-setting ones coded for it."""
    hold = [r for r in rows if (r["year_from"] is None or r["year_from"] <= year) and (r["year_to"] is None or year <= r["year_to"])]
    if not any(_coded(r["value"]) and r["tech"] in TECH_LEVEL for r in hold):
        return None
    have = sorted({r["tech"] for r in hold if _present(r["value"])})
    level = max([1, *(TECH_LEVEL[t] for t in have if t in TECH_LEVEL)])
    if all(g in have for g in GUNS) and year >= MUSKET_AGE:
        level = 5
    return level, have


def levels(q: Q, year: int) -> dict:
    """Each state alive in a year (by polity key) with its level: {"l": level, "e": 1 when an
    estimate, "s": where it comes from, "t": the Seshat technologies it had}."""
    sql = """SELECT polity_key, name, region, wikidata, {sid} AS seshat_id FROM polities
             WHERE NOT composite AND from_year <= ? AND to_year >= ?"""
    try:
        shapes = q(sql.format(sid="seshat_id"), [year, year])
    except Exception:  # noqa: BLE001 - borders from before 1.18.0 have no Seshat ids: every state estimated
        shapes = _safe(q, sql.format(sid="NULL"), [year, year])
    ids = sorted({s.strip() for r in shapes if r.get("seshat_id") for s in r["seshat_id"].split(";") if s.strip()})
    by_polity: dict[str, list[dict]] = {}
    if ids:
        for r in _safe(q, """SELECT polity, polity_name, tech, value, year_from, year_to FROM weapon_presence
                              WHERE polity IN (SELECT unnest(?))""", [ids]):
            by_polity.setdefault(r["polity"], []).append(r)
    nukes = nuclear_by_qid(year)
    out: dict[str, dict] = {}
    for r in shapes:
        if r.get("wikidata") in nukes:
            out[r["polity_key"]] = {"l": 8, "e": 0, "s": "nuclear"}
            continue
        best: tuple[int, list[str], str] | None = None
        for sid in (s.strip() for s in (r.get("seshat_id") or "").split(";") if s.strip()):
            got = seshat_level(by_polity.get(sid, []), year)
            if got and (best is None or got[0] > best[0]):
                best = (got[0], got[1], sid)
        later = region_level(r["region"], year, at_least=6)  # Seshat stops before the machine age
        if best and best[0] >= later:
            out[r["polity_key"]] = {"l": best[0], "e": 0, "s": "seshat", "t": best[1], "id": best[2]}
        elif best:
            out[r["polity_key"]] = {"l": later, "e": 1, "s": "region", "t": best[1], "id": best[2]}
        else:
            out[r["polity_key"]] = {"l": region_level(r["region"], year), "e": 1, "s": "region"}
    counts: dict[int, int] = {}
    for v in out.values():
        counts[v["l"]] = counts.get(v["l"], 0) + 1
    return {"year": year, "levels": out, "counts": counts, "seshat_url": SESHAT_URL,
            "coded": sum(1 for v in out.values() if v["s"] != "region"), "total": len(out)}


def forts(q: Q) -> dict:
    """Castles, forts and star forts in the castles layer by the century they were built."""
    got = _safe(q, """SELECT json_extract_string(props, '$.kind') AS kind, lower(coalesce(json_extract_string(props, '$.cls'), '')) AS cls,
                             TRY_CAST(json_extract(props, '$.built') AS INTEGER) AS built
                      FROM geo_features WHERE layer_id = 'historic_places'
                        AND json_extract_string(props, '$.kind') IN ('castle', 'fort', 'pa')""")
    rows: dict[int, dict[str, int]] = {}
    undated = 0
    for r in got:
        if r["built"] is None:
            undated += 1
            continue
        c = (r["built"] // 100) * 100
        if c < 800 or c > 1900:
            continue
        kind = "star" if re.search(r"star fort|bastion|artillery fort", r["cls"]) else "castle" if r["kind"] == "castle" else "fort"
        rows.setdefault(c, {"castle": 0, "fort": 0, "star": 0})[kind] += 1
    return {"centuries": [{"century": c, **v} for c, v in sorted(rows.items())], "undated": undated, "total": len(got)}


# SIPRI's descriptions sorted into kinds of weapon, tried in this order.
ARMS_KINDS = (
    ("sensors", "Radars and sensors", r"radar|sonar|sensor|fire control|\bew\b|satellite|reconnaissance system"),
    ("engines", "Engines", r"engine|turbofan|turbojet|turboprop|turboshaft"),
    ("missiles", "Missiles and rockets", r"missile|\bsam\b|\bssm\b|\baam\b|\basm\b|atgw|\batm\b|rocket|torpedo"),
    ("ships", "Ships and submarines", r"frigate|corvette|destroyer|submarine|ship|patrol|vessel|boat|carrier|mine|landing craft|\bopv\b|tanker"),
    ("aircraft", "Aircraft and drones", r"aircraft|helicopter|\buav\b|\bucav\b|drone|\bac\b|airship|fighter|bomber|trainer"),
    ("armour", "Tanks and armoured vehicles", r"tank|\bapc\b|\bifv\b|armoured|armored|\bafv\b|\bmrap\b|vehicle"),
    ("artillery", "Guns and artillery", r"gun|howitzer|mortar|artillery|\bmrl\b|cannon"),
)


def arms_kind(description: str | None, weapon: str | None = None) -> str:
    text = f"{description or ''} {weapon or ''}".lower()
    for kid, _, pat in ARMS_KINDS:
        if re.search(pat, text):
            return kid
    return "other"


def arms_by_type(q: Q, entity: str) -> dict:
    """Major weapons a country bought and sold, by kind and decade of delivery (SIPRI trend-indicator values)."""
    got = _safe(q, """SELECT supplier, recipient, description, weapon, coalesce(delivered_from, ordered) AS y, coalesce(tiv, 0) AS tiv
                      FROM arms_deals WHERE (supplier = ? OR recipient = ?) AND coalesce(delivered_from, ordered) IS NOT NULL""",
                [entity, entity])
    out = {"bought": {}, "sold": {}}
    for r in got:
        side = "bought" if r["recipient"] == entity else "sold"
        dec = (int(r["y"]) // 10) * 10
        k = arms_kind(r["description"], r["weapon"])
        cell = out[side].setdefault(dec, {})
        cell[k] = cell.get(k, 0) + float(r["tiv"] or 0)
    kinds = [{"id": k, "name": n} for k, n, _ in ARMS_KINDS] + [{"id": "other", "name": "Other"}]
    return {"entity_id": entity, "kinds": kinds, "deals": len(got),
            "bought": [{"decade": d, **{k: round(v, 1) for k, v in c.items()}} for d, c in sorted(out["bought"].items())],
            "sold": [{"decade": d, **{k: round(v, 1) for k, v in c.items()}} for d, c in sorted(out["sold"].items())]}
