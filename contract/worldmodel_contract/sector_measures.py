"""Sector figures as map indicators, worked out when asked for (no stored rows of their own).

An id says what to show, with parts joined by double underscores:

    sec__<item>__<measure>__<show as>

item     s_<sector>  every stage of a sector added up (production: its first stage with figures)
         t_<stage>   one stage
         h_<cc>      one HS chapter (a kind of goods)
measure  x exports, m imports, net (exports minus imports), p production
show as  world  share of the world's total that year (%)
         own    share of the country's own goods exports or imports (%)
         usd    US dollars;  t  tonnes;  unit  production in the stage's own unit
         pp     per person
         chg    change over ten years (%)
         ppt    price per tonne (US dollars a tonne: value / tonnes)

They read the stored stage indicators (sx_, sm_, sxq_, smq_, sp_ and tgx_/tgm_, see sectors.py)
and population (pop_total). `series_sql` swaps one of these ids for `measure_sql`, so the map,
tables, charts and popups all work with them like any other indicator.
"""

from __future__ import annotations

from functools import lru_cache

from worldmodel_contract import sectors as sec

PREFIX = "sec__"
MEASURES = {"x": "exports", "m": "imports", "net": "net trade", "p": "production"}
SHOW = {
    "world": "share of world", "own": "share of its own goods {side}", "usd": "US dollars", "t": "tonnes",
    "unit": "in its own unit", "pp": "per person", "chg": "change over 10 years", "ppt": "price per tonne",
}
GOODS = "Kinds of goods (HS chapters)"
SOURCE_NOTE = "Worked out here from CEPII BACI trade (HS 1992){prod} when asked for; not stored as figures of their own."


def is_measure(indicator_id: str) -> bool:
    return indicator_id.startswith(PREFIX)


def make_id(item: str, measure: str = "x", show: str = "world") -> str:
    return f"{PREFIX}{item}__{measure}__{show}"


@lru_cache(maxsize=4096)
def parse(indicator_id: str) -> dict | None:
    """What an id means: item kind and id, its stages, measure and show-as, or None if it is not valid."""
    if not is_measure(indicator_id):
        return None
    parts = indicator_id[len(PREFIX):].split("__")
    if len(parts) != 3:
        return None
    item, measure, show = parts
    kind, _, key = item.partition("_")
    if kind == "s":
        s = sec.sector(key)
        if not s:
            return None
        stages, label, group = s["stages"], s["name"], sec.groups().get(s["group"], s["group"])
        sector_id = s["id"]
    elif kind == "t":
        found = sec.stage(key)
        if not found:
            return None
        s, st = found
        stages, label, group, sector_id = [st], f"{s['name']}: {st['name']}", sec.groups().get(s["group"], s["group"]), s["id"]
    elif kind == "h":
        chapters = sec.chapters()
        if key not in chapters:
            return None
        stages, label, group, sector_id = [], f"{chapters[key]} (HS {key})", None, None
    else:
        return None
    out = {"id": indicator_id, "item": item, "kind": kind, "key": key, "label": label, "group": group,
           "sector": sector_id, "stages": [st["id"] for st in stages], "measure": measure, "show": show}
    if show not in options(out).get(measure, []):
        return None
    return out


def production_stage(p: dict) -> dict | None:
    """The stage whose production a sector or stage item shows: its own, or the sector's first with figures."""
    for sid in p["stages"]:
        found = sec.stage(sid)
        if found and sec.production_indicator(found[1]):
            return found[1]
    return None


def options(p: dict) -> dict[str, list[str]]:
    """Measure -> the ways it can be shown, for an item (tonnes and price per tonne only for one stage)."""
    one = p["kind"] == "h" or len(p["stages"]) == 1
    trade = ["world", "own", "usd", "pp", "chg"] + (["t", "ppt"] if one else [])
    out = {"x": trade, "m": list(trade), "net": ["usd", "pp"]}
    if p["kind"] != "h" and production_stage(p):
        out["p"] = ["world", "unit", "pp", "chg"]
    return out


def _inds(p: dict, what: str) -> list[str]:
    """The stored indicators summed for one part: x, m, xq, mq or p."""
    if p["kind"] == "h":
        return {"x": [f"tgx_{p['key']}"], "m": [f"tgm_{p['key']}"]}.get(what, [])
    if what == "p":
        st = production_stage(p)
        return [sec.production_indicator(st)] if st else []
    pre = {"x": "sx", "m": "sm", "xq": "sxq", "mq": "smq"}[what]
    return [f"{pre}_{s}" for s in p["stages"]]


def base_indicators(p: dict) -> list[str]:
    """The stored indicators an item's figures come from (for credits and years)."""
    m = p["measure"]
    if m == "net":
        return _inds(p, "x") + _inds(p, "m")
    if m == "p":
        return _inds(p, "p")
    out = _inds(p, m)
    if p["show"] in ("t", "ppt"):
        out = out + _inds(p, m + "q")
    return out


def describe(indicator_id: str) -> dict | None:
    """Name, unit, decimals, domain and words for an id (the parts of an indicator row the app shows)."""
    p = parse(indicator_id)
    if not p:
        return None
    m, show = p["measure"], p["show"]
    side = "imports" if m == "m" else "exports"
    st = production_stage(p) if m == "p" else None
    punit = sec.stage_unit(st) if st else "tonnes"
    unit = {"world": "% of world", "own": f"% of goods {side}", "usd": "US dollars", "t": "tonnes", "unit": punit,
            "pp": f"{punit} per person" if m == "p" else "US dollars per person", "chg": "% change over 10 years",
            "ppt": "US dollars per tonne"}[show]
    decimals = {"world": 2, "own": 2, "usd": 0, "t": 0, "unit": 0, "pp": 3 if m == "p" else 2, "chg": 0, "ppt": 0}[show]
    what = MEASURES[m]
    if m == "p" and st and p["kind"] == "s" and len(p["stages"]) > 1:
        what = f"production ({st['name'].lower()})"
    name = f"{p['label']}: {what}, {SHOW[show].format(side=side)}"
    desc = {
        "world": f"Each country's share of the world's {what} that year (countries added up).",
        "own": f"How much of the country's own goods {side} this is: a high share means it depends on it.",
        "usd": f"{what.capitalize()} in US dollars." + (" Exports minus imports: above zero sells more than it buys." if m == "net" else ""),
        "t": f"{what.capitalize()} in tonnes.",
        "unit": f"Production, in {punit}.",
        "pp": f"{what.capitalize()} per person living in the country.",
        "chg": f"How much {what} changed over the ten years to this one, in per cent.",
        "ppt": f"Average value of a tonne of {side}: what the country {'paid' if m == 'm' else 'got'}, US dollars a tonne. "
               "Mixes of grades and products differ between countries.",
    }[show]
    if p["kind"] == "s" and len(p["stages"]) > 1 and m != "p":
        desc += " Every stage of the sector added up (ore and metal both count)."
    kind = {"world": "rate", "own": "rate", "usd": "money", "t": "level", "unit": "level", "pp": "per_person",
            "chg": "rate", "ppt": "money"}[show]
    words = [p["label"], what, *(sec.stage(s)[1]["name"] for s in p["stages"] if sec.stage(s))]
    return {"indicator_id": indicator_id, "name": name, "description": desc, "unit": unit, "decimals": decimals,
            "domain": f"Sectors: {p['group'].lower()}" if p["group"] else GOODS, "type": kind,
            "diverging": m == "net" or show == "chg", "synonyms": words, "parsed": p,
            "notes": SOURCE_NOTE.format(prod=" and production figures" if m == "p" else "")}


def menu_ids() -> list[str]:
    """The ids the drop-downs list: one per sector and one per HS chapter, as exports, share of world."""
    return [make_id(f"s_{s['id']}") for s in sec.sectors()] + [make_id(f"h_{cc}") for cc in sec.chapters()]


# ----------------------------------------------------------------------------- SQL
def _q(n: int) -> str:
    return ", ".join("?" * n)


def _base(inds: list[str], like: str | None = None) -> tuple[str, list]:
    """entity_id, period_start, v (summed over the indicators), agg. Each country takes each
    indicator from its best-ranked source that has it, as the sector pages do."""
    cond, params = (("s.indicator_id LIKE ? ESCAPE '\\'", [like]) if like else (f"s.indicator_id IN ({_q(len(inds))})", list(inds)))
    sql = ("SELECT entity_id, period_start, sum(v) AS v, bool_or(agg) AS agg FROM ("
           "SELECT s.entity_id, s.period_start, s.value AS v, s.is_aggregate AS agg FROM series s "
           "JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id "
           f"WHERE {cond} AND s.breakdown = '' AND s.variant = 'central' AND s.freq = 'A' AND s.value IS NOT NULL "
           "QUALIFY row_number() OVER (PARTITION BY s.indicator_id, s.entity_id, s.period_start ORDER BY r.rank) = 1"
           ") GROUP BY 1, 2")
    return sql, params


def _div(a: tuple[str, list], b: tuple[str, list], mult: float = 1.0) -> tuple[str, list]:
    sql = (f"SELECT a.entity_id, a.period_start, {mult} * a.v / b.v AS v, a.agg FROM ({a[0]}) a "
           f"JOIN ({b[0]}) b ON b.entity_id = a.entity_id AND b.period_start = a.period_start WHERE b.v > 0")
    return sql, a[1] + b[1]


def measure_sql(indicator_id: str) -> tuple[str, list]:
    """SQL giving the same columns as the `series` table for one of these ids."""
    p = parse(indicator_id)
    if not p:
        return ("SELECT NULL::VARCHAR AS entity_id, NULL::VARCHAR AS indicator_id, NULL::DATE AS period_start, "
                "NULL::VARCHAR AS freq, NULL::VARCHAR AS breakdown, NULL::VARCHAR AS variant, NULL::VARCHAR AS source_id, "
                "NULL::VARCHAR AS vintage, NULL::DOUBLE AS value, NULL::VARCHAR AS status, false AS is_aggregate, "
                "NULL::DOUBLE AS coverage WHERE false"), []
    m, show = p["measure"], p["show"]
    if m == "net":
        a, b = _base(_inds(p, "x")), _base(_inds(p, "m"))
        core = (f"SELECT coalesce(a.entity_id, b.entity_id) AS entity_id, coalesce(a.period_start, b.period_start) AS period_start, "
                f"coalesce(a.v, 0) - coalesce(b.v, 0) AS v, coalesce(a.agg, b.agg) AS agg FROM ({a[0]}) a "
                f"FULL JOIN ({b[0]}) b ON b.entity_id = a.entity_id AND b.period_start = a.period_start")
        core = (core, a[1] + b[1])
    elif show == "t":
        core = _base(_inds(p, m + "q"))
    elif show == "ppt":
        core = _div(_base(_inds(p, m)), _base(_inds(p, m + "q")))
    else:
        core = _base(_inds(p, m))
    if show == "own":
        core = _div(core, _base([], like=("tgm\\_%" if m == "m" else "tgx\\_%")), 100.0)
    elif show == "pp":
        core = _div(core, _base(["pop_total"]))
    elif show == "chg":
        sql = (f"SELECT a.entity_id, a.period_start, 100.0 * (a.v / b.v - 1) AS v, a.agg FROM ({core[0]}) a "
               f"JOIN ({core[0]}) b ON b.entity_id = a.entity_id AND b.period_start = a.period_start - INTERVAL 10 YEAR WHERE b.v > 0")
        core = (sql, core[1] + core[1])
    elif show == "world":
        sql = (f"SELECT c.entity_id, c.period_start, 100.0 * c.v / sum(CASE WHEN e.type IN ('country', 'historical_country') "
               f"AND NOT c.agg THEN c.v END) OVER (PARTITION BY c.period_start) AS v, c.agg FROM ({core[0]}) c "
               f"JOIN entities e ON e.entity_id = c.entity_id")
        core = (sql, core[1])
    src = base_indicators(p)[0] if base_indicators(p) else ""
    sql = (f"SELECT d.entity_id, ? AS indicator_id, d.period_start, 'A' AS freq, '' AS breakdown, 'central' AS variant, "
           f"coalesce((SELECT arg_min(source_id, rank) FROM indicator_sources WHERE indicator_id = ?), 'baci') AS source_id, "
           f"'' AS vintage, d.v AS value, 'E' AS status, coalesce(d.agg, false) AS is_aggregate, NULL::DOUBLE AS coverage "
           f"FROM ({core[0]}) d WHERE d.v IS NOT NULL AND isfinite(d.v)")
    return sql, [indicator_id, src] + core[1]
