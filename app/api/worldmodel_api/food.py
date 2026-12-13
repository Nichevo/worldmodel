"""Who grows the most of each food (Land > Who grows the most): for every crop, farm animal product, made
food and kind of live animal FAOSTAT counts, the countries that produce or keep the most, who has led over
the years, and where New Zealand stands. Each function takes `q`, the API's rows(sql, params) helper.

Figures: food_prod_t (tonnes) and food_animals_head (animals counted), breakdown item=<FAO CPC code>;
names and kinds come from worldmodel_contract.food.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Callable

from worldmodel_contract import food as fc

Q = Callable[[str, list], list[dict]]
TOP_N = 10
HOME = "NZL"
PER_PERSON_MIN = 1_000_000  # per person rankings leave out countries smaller than this (islands top them otherwise)


def _indicator(kind: str) -> str:
    return fc.ANIMALS_INDICATOR if kind == "live" else fc.PROD_INDICATOR


def _countries(q: Q) -> dict[str, dict]:
    """Countries now: name and region (continents, the Americas split into North and South)."""
    names = {r["entity_id"]: r["name"] for r in q("SELECT entity_id, short_name AS name FROM entities WHERE type = 'country'", [])}
    region: dict[str, str] = {}
    try:
        for r in q("""SELECT m.member_id, g.entity_id AS gid, g.short_name AS name FROM memberships m JOIN entities g ON g.entity_id = m.group_id
                      WHERE m.valid_to IS NULL AND (g.type = 'continent' OR g.entity_id = 'south-america')""", []):
            if r["gid"] == "south-america":
                region[r["member_id"]] = "South America"
            elif r["gid"] == "americas":
                region.setdefault(r["member_id"], "North and Central America")
            else:
                region.setdefault(r["member_id"], r["name"])
    except Exception:  # noqa: BLE001 - a warehouse without memberships
        pass
    return {e: {"name": n, "region": region.get(e, "Other")} for e, n in names.items()}


def _years(q: Q, ind: str) -> list[int]:
    got = q("""SELECT DISTINCT year(period_start) AS y FROM series WHERE indicator_id = ? AND breakdown LIKE 'item=%'
               AND variant = 'central' AND freq = 'A' ORDER BY 1""", [ind])
    return [int(r["y"]) for r in got if r["y"] is not None]


def _population(q: Q, year: int | None) -> dict[str, float]:
    try:
        got = q("""SELECT entity_id, value FROM series WHERE indicator_id = 'pop_total' AND variant = 'central' AND freq = 'A'
                   AND breakdown = '' AND year(period_start) = ?""", [year])
    except Exception:  # noqa: BLE001
        return {}
    return {r["entity_id"]: float(r["value"]) for r in got if r["value"]}


def _latest(q: Q, ind: str, year: int | None, keep: set[str]) -> dict[str, tuple[int, dict[str, float]]]:
    """item -> (year, {country: value}) at the year asked, or each item's own latest year (most foods
    reach the newest year; made foods often one behind)."""
    if year is not None:
        got = q("""SELECT entity_id, substr(breakdown, 6) AS item, year(period_start) AS y, value FROM series
                   WHERE indicator_id = ? AND breakdown LIKE 'item=%' AND variant = 'central' AND freq = 'A' AND value > 0
                   AND year(period_start) = ?""", [ind, year])
    else:
        got = q("""WITH s AS (SELECT entity_id, substr(breakdown, 6) AS item, year(period_start) AS y, value FROM series
                     WHERE indicator_id = ? AND breakdown LIKE 'item=%' AND variant = 'central' AND freq = 'A' AND value > 0
                       AND year(period_start) >= (SELECT max(year(period_start)) - 4 FROM series WHERE indicator_id = ?))
                   SELECT s.* FROM s JOIN (SELECT item, max(y) AS y FROM s GROUP BY item) m USING (item, y)""", [ind, ind])
    out: dict[str, tuple[int, dict[str, float]]] = {}
    for r in got:
        if r["entity_id"] not in keep:
            continue
        y, vals = out.setdefault(r["item"], (int(r["y"]), {}))
        vals[r["entity_id"]] = vals.get(r["entity_id"], 0.0) + float(r["value"])
    return out


def leaders(q: Q, kind: str = "crop", year: int | None = None, per: str = "total") -> dict:
    """Every item of a kind (crop, animal, made, live, or all foods) with its top producers, world total,
    how many countries produce it and New Zealand's place; plus each country's name and region.
    per=person ranks animals (and foods) per person, among countries of a million people or more."""
    if kind not in (*fc.KINDS, "all"):
        raise ValueError(f"unknown kind {kind!r}; one of {', '.join([*fc.KINDS, 'all'])}")
    ind = _indicator(kind)
    countries = _countries(q)
    years = _years(q, ind)
    if year is not None and year not in years:
        year = None
    pop = _population(q, year or (years[-1] if years else None)) if per == "person" else {}
    items = []
    for item, (y, vals) in _latest(q, ind, year, set(countries)).items():
        live = kind == "live"
        k = fc.kind(item, live)
        if kind != "all" and k != kind:
            continue
        if kind == "all" and k == "live":
            continue
        world = sum(vals.values())
        if world <= 0:
            continue
        if per == "person":
            ranked_vals = {e: v / pop[e] for e, v in vals.items() if pop.get(e, 0) >= PER_PERSON_MIN}
        else:
            ranked_vals = vals
        ranked = sorted(ranked_vals.items(), key=lambda kv: -kv[1])
        if not ranked:
            continue
        home = next(((i + 1, v) for i, (e, v) in enumerate(ranked) if e == HOME), None)
        fam = fc.family(item, live)
        items.append({"id": item, "name": fc.name(item), "family": fam, "kind": k, "year": y, "world": world, "count": len(vals),
                      "top": [{"id": e, "value": v, "total": vals[e]} for e, v in ranked[:TOP_N]],
                      "home": {"rank": home[0], "value": home[1], "total": vals[HOME]} if home else None})
    items.sort(key=lambda i: -i["world"])
    used = {t["id"] for i in items for t in i["top"]} | {HOME}
    fams = {f: {"name": n, "colour": c, "kind": k} for f, (k, n, c) in fc.FAMILIES.items() if any(i["family"] == f for i in items)}
    return {"kind": kind, "per": per, "year": year, "years": years, "unit": "head" if kind == "live" else "t",
            "per_unit": ("head per person" if kind == "live" else "t per person") if per == "person" else None,
            "home": HOME, "items": items, "families": fams,
            "countries": {e: countries[e] for e in used if e in countries},
            "source": "FAOSTAT (FAO), production of crops and livestock products; live animals (Stocks)."}


def podium(q: Q, top: int = 5) -> dict:
    """Every food or kind of animal where New Zealand is in the world's top five, latest year."""
    countries = _countries(q)
    out = []
    for ind, live in ((fc.PROD_INDICATOR, False), (fc.ANIMALS_INDICATOR, True)):
        for item, (y, vals) in _latest(q, ind, None, set(countries)).items():
            if HOME not in vals:
                continue
            rank = 1 + sum(1 for v in vals.values() if v > vals[HOME])
            if rank <= top:
                out.append({"id": item, "name": fc.name(item), "kind": fc.kind(item, live), "family": fc.family(item, live), "year": y,
                            "rank": rank, "value": vals[HOME], "share": vals[HOME] / sum(vals.values()) * 100,
                            "unit": "head" if live else "t"})
    out.sort(key=lambda r: (r["rank"], -r["share"]))
    return {"home": HOME, "name": countries.get(HOME, {}).get("name", HOME), "rows": out}


def item(q: Q, cpc: str, live: bool = False) -> dict:
    """One food or animal over the years: the top producer each year with its share, New Zealand's figure
    and place each year, and the world total."""
    ind = fc.ANIMALS_INDICATOR if live else fc.PROD_INDICATOR
    countries = _countries(q)
    got = q("""SELECT entity_id, year(period_start) AS y, value FROM series WHERE indicator_id = ? AND breakdown = ?
               AND variant = 'central' AND freq = 'A' AND value > 0 ORDER BY 2""", [ind, f"item={cpc}"])
    by: dict[int, dict[str, float]] = defaultdict(dict)
    for r in got:
        if r["entity_id"] in countries:
            by[int(r["y"])][r["entity_id"]] = float(r["value"])
    years, runs = [], []
    for y in sorted(by):
        vals = by[y]
        world = sum(vals.values())
        lead = max(vals, key=vals.get)
        home = vals.get(HOME)
        years.append({"year": y, "world": world, "leader": lead, "leader_share": vals[lead] / world * 100 if world else None,
                      "home": home, "home_rank": 1 + sum(1 for v in vals.values() if v > home) if home else None})
        if not runs or runs[-1]["id"] != lead:
            runs.append({"id": lead, "from": y, "to": y})
        else:
            runs[-1]["to"] = y
    used = {r["id"] for r in runs} | {HOME}
    return {"id": cpc, "name": fc.name(cpc), "family": fc.family(cpc, live), "kind": fc.kind(cpc, live), "unit": "head" if live else "t",
            "years": years, "runs": runs, "countries": {e: countries[e] for e in used if e in countries}}
