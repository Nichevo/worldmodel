"""Sectors: one industry across the globe, stage by stage, and one country's trade by sector.

Definitions come from the contract (sectors.yaml); figures from the warehouse: trade
from CEPII BACI (sx_/sm_ per stage, tgx_/tgm_ per HS chapter), production from FAOSTAT,
USGS, World Mining Data or an indicator already in the catalogue, prices from the World
Bank Pink Sheet. Each function takes `q`, the API's rows(sql, params) helper.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Callable

from worldmodel_contract import sector_measures as sm
from worldmodel_contract import sectors as sec
from worldmodel_contract import sureness

Q = Callable[[str, list], list[dict]]
ROUTES = 40          # routes kept per stage
RANKED = 40          # countries listed per ranking
HIGH_HHI = 2500      # Herfindahl-Hirschman index above which supply counts as highly concentrated
FULL = 0.5           # a newest year with fewer than this share of the usual countries is still coming in
EV_COUNTRIES = ["world", "NZL", "AUS", "CHN", "USA", "eu", "NOR", "GBR", "JPN"]


def _kept_source(q: Q, inds: list[str]) -> dict[str, str]:
    """The one source used for each mineral two sources count in different ways (sureness.yaml, differ: the ore's
    weight or the iron in it): the one with the most figures, or a table would change its way of counting from one
    country or year to the next."""
    mixed = [i for i in inds if i.startswith("sp_") and sureness.differ_why(i)]
    if not mixed:
        return {}
    best: dict[str, tuple[int, str]] = {}
    for r in q(f"""SELECT indicator_id AS i, source_id AS s, count(*) AS n FROM series WHERE indicator_id IN ({', '.join('?' for _ in mixed)})
                   AND breakdown = '' AND variant = 'central' AND freq = 'A' AND status = 'E' GROUP BY 1, 2""", mixed):
        best[r["i"]] = max(best.get(r["i"], (0, "")), (r["n"], r["s"]))
    return {i: src for i, (_, src) in sorted(best.items())}


def _one_way(q: Q, inds: list[str]) -> str:
    """The SQL condition that keeps to those sources."""
    return "".join(f" AND NOT (s.indicator_id = '{i}' AND s.source_id <> '{src}')" for i, src in _kept_source(q, inds).items())


def _counted_note(q: Q, ind: str | None) -> str | None:
    """How such a mineral is counted on its page, and by whom."""
    src = _kept_source(q, [ind] if ind else []).get(ind or "")
    if not src:
        return None
    name = next((r["name"] for r in q("SELECT name FROM sources WHERE source_id = ?", [src])), src)
    return f"{sureness.differ_why(ind)} Every figure here is from one of them: {name}."


def _yearly(q: Q, inds: list[str], entity: str | None = None) -> list[dict]:
    """Yearly country values of some indicators, the best-ranked source each country has."""
    if not inds:
        return []
    ph = ", ".join("?" for _ in inds)
    params = list(inds)
    where = ""
    if entity:
        where, params = " AND s.entity_id = ?", params + [entity]
    return q(f"""
        SELECT s.indicator_id AS ind, s.entity_id AS e, year(s.period_start) AS y, s.value AS v
        FROM series s
        JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
        JOIN entities en ON en.entity_id = s.entity_id
        WHERE s.indicator_id IN ({ph}) AND s.breakdown = '' AND s.variant = 'central' AND s.freq = 'A'
          AND s.status = 'E' AND s.value IS NOT NULL AND en.type IN ('country', 'historical_country'){where}{_one_way(q, inds)}
        QUALIFY row_number() OVER (PARTITION BY s.indicator_id, s.entity_id, s.period_start ORDER BY r.rank) = 1""", params)


def _names(q: Q) -> dict[str, str]:
    return {r["entity_id"]: r["short_name"] or r["name"] for r in q("SELECT entity_id, name, short_name FROM entities", [])}


def _stage_inds(st: dict) -> dict[str, str | None]:
    sid = st["id"]
    return {"exports": f"sx_{sid}", "imports": f"sm_{sid}", "exports_t": f"sxq_{sid}", "imports_t": f"smq_{sid}",
            "production": sec.production_indicator(st), "reserves": f"sr_{sid}" if (st.get("production") or {}).get("usgs") else None}


def _by(data: list[dict]) -> dict[str, dict[int, dict[str, float]]]:
    """indicator -> year -> entity -> value."""
    out: dict = defaultdict(lambda: defaultdict(dict))
    for r in data:
        out[r["ind"]][r["y"]][r["e"]] = r["v"]
    return out


def _full_year(counts: dict[int, int]) -> int:
    """The newest year most countries have a figure for: one with at least half as many countries as
    the fullest of the five years before it. A year only a few have reported would name the wrong leader."""
    for y in sorted(counts, reverse=True):
        if counts[y] and counts[y] >= FULL * max(n for x, n in counts.items() if y - 5 <= x <= y):
            return y
    return max(counts)


def _ranking(year_vals: dict[str, float], names: dict[str, str], n: int = RANKED) -> list[dict]:
    total = sum(v for v in year_vals.values() if v and v > 0)
    ranked = sorted(((e, v) for e, v in year_vals.items() if v and v > 0), key=lambda kv: -kv[1])
    return [{"entity_id": e, "name": names.get(e, e), "value": v, "share": round(100 * v / total, 2) if total else None}
            for e, v in ranked[:n]]


def _measure(series: dict[int, dict[str, float]], names: dict[str, str], year: int | None) -> dict | None:
    """One measure of one stage: the chosen year's ranking, world total and concentration each year."""
    if not series:
        return None
    years = sorted(series)
    if year is None:
        y = _full_year({x: sum(1 for v in series[x].values() if v and v > 0) for x in years})
    else:
        y = max((x for x in years if x <= year), default=years[0])
    return {"year": y, "years": years, "rows": _ranking(series[y], names),
            "total": [[x, sum(v for v in series[x].values() if v and v > 0)] for x in years],
            "concentration": [[x, *(lambda c: [c["top3"], c["hhi"], c["n"]])(sec.concentration(list(series[x].values())))] for x in years],
            "countries": len([v for v in series[y].values() if v and v > 0])}


FUEL_PARTS = ("use", "imports", "exports")


def _fuel(by: dict, inds: dict[str, str], production: str | None, names: dict[str, str], year: int | None, country: str) -> dict:
    """A refined fuel's yearly balance (JODI Oil, tonnes): the biggest users, importers and
    exporters, and the chosen country's output, use, imports and exports over the years."""
    parts = {f: _measure(by.get(i, {}), names, year) for f, i in inds.items()}
    series = {f: [[y, v[country]] for y, v in sorted(by.get(i, {}).items()) if country in v]
              for f, i in [("output", production or ""), *inds.items()]}
    return {**parts, "country": {"entity_id": country, "name": names.get(country, country), "series": series}}


def _reliance(by: dict, inds: dict, y: int | None, names: dict[str, str]) -> list[dict]:
    """How much of each country's use of a stage comes from imports, in tonnes:
    (imports - exports) / (production + imports - exports)."""
    if y is None or not inds["production"]:
        return []
    prod = by.get(inds["production"], {}).get(y, {})
    imp, exp = by.get(inds["imports_t"], {}).get(y, {}), by.get(inds["exports_t"], {}).get(y, {})
    out = []
    for e in set(prod) | set(imp):
        p, i, x = prod.get(e) or 0, imp.get(e) or 0, exp.get(e) or 0
        use = p + i - x
        if use <= 0 or (i == 0 and p == 0):
            continue
        out.append({"entity_id": e, "name": names.get(e, e), "production": p, "imports": i, "exports": x, "use": use,
                    "reliance": round(max(0.0, min(100.0, 100 * (i - x) / use)), 1)})
    out.sort(key=lambda r: -r["use"])
    return out[:RANKED]


def _routes(q: Q, stage_id: str, y: int | None, names: dict[str, str]) -> list[dict]:
    if y is None:
        return []
    got = q(f"""SELECT entity_id AS e, substr(breakdown, {len(sec.PARTNER) + 1}) AS p, value AS v FROM series
                WHERE indicator_id = ? AND breakdown LIKE '{sec.PARTNER}%' AND period_start = make_date(?, 1, 1)
                  AND freq = 'A' AND variant = 'central' ORDER BY value DESC LIMIT {ROUTES}""", [f"sx_{stage_id}", y])
    return [{"from": r["e"], "from_name": names.get(r["e"], r["e"]), "to": r["p"], "to_name": names.get(r["p"], r["p"]),
             "value": r["v"]} for r in got]


def listing(q: Q, hidden: list[str]) -> dict:
    """Every sector with its stages and, for each stage, the latest world exports and the
    top exporter and producer: enough for the Sectors page's cards. Countries only (a source's own
    World line would otherwise be the top producer), each from its best-ranked source."""
    names = _names(q)
    one = _one_way(q, [i for _, st in sec.stages() if (i := sec.production_indicator(st))])
    years = q(f"""
        WITH t AS (
            SELECT s.indicator_id AS ind, s.entity_id AS e, year(s.period_start) AS y, arg_min(s.value, coalesce(r.rank, 99)) AS v
            FROM series s
            JOIN entities en ON en.entity_id = s.entity_id
            LEFT JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
            WHERE (s.indicator_id LIKE 'sx\\_%' ESCAPE '\\' OR s.indicator_id LIKE 'sp\\_%' ESCAPE '\\') AND s.breakdown = ''
              AND s.variant = 'central' AND s.freq = 'A' AND s.status = 'E' AND s.value IS NOT NULL
              AND en.type IN ('country', 'historical_country'){one}
            GROUP BY 1, 2, 3)
        SELECT ind, y, count(*) AS n, sum(v) AS total, arg_max(e, v) AS top, max(v) / sum(v) * 100 AS top_share
        FROM t WHERE v > 0 GROUP BY 1, 2""", [])
    by_ind: dict[str, dict[int, dict]] = defaultdict(dict)
    for r in years:
        by_ind[r["ind"]][r["y"]] = r
    found = {ind: ys[_full_year({y: r["n"] for y, r in ys.items()})] for ind, ys in by_ind.items()}
    out = []
    for s in sec.sectors():
        stages = []
        for st in s["stages"]:
            x, p = found.get(f"sx_{st['id']}"), found.get(sec.production_indicator(st) or "")
            stages.append({"id": st["id"], "name": st["name"], "unit": sec.stage_unit(st),
                           "exports": x and {"year": x["y"], "total": x["total"], "top": x["top"], "top_name": names.get(x["top"], x["top"]),
                                             "top_share": round(x["top_share"], 1)},
                           "production": p and {"year": p["y"], "total": p["total"], "top": p["top"], "top_name": names.get(p["top"], p["top"]),
                                                "top_share": round(p["top_share"], 1)}})
        out.append({"id": s["id"], "name": s["name"], "group": s["group"], "kind": s.get("kind", "chain"),
                    "feeds": s.get("feeds", ""), "hidden": s["id"] in hidden, "stages": stages,
                    "nz": any(c.get("nz") for c in s.get("companies", []))})
    return {"groups": sec.groups(), "sectors": out, "has_trade": any(k.startswith("sx_") for k in found)}


def page(q: Q, sector_id: str, year: int | None = None, country: str = "NZL") -> dict | None:
    s = sec.sector(sector_id)
    if s is None:
        return None
    names = _names(q)
    inds = {st["id"]: _stage_inds(st) for st in s["stages"]}
    fuels = {st["id"]: {f: f"fuel_{st['id']}_{f}" for f in FUEL_PARTS} for st in s["stages"] if (st.get("production") or {}).get("jodi")}
    wanted = sorted({i for d in inds.values() for i in d.values() if i} | {i for d in fuels.values() for i in d.values()})
    by = _by(_yearly(q, wanted))
    units = {r["indicator_id"]: r["unit"] for r in q(f"SELECT indicator_id, unit FROM indicators WHERE indicator_id IN ({', '.join('?' for _ in wanted)})", wanted)} if wanted else {}
    stages = []
    for st in s["stages"]:
        d = inds[st["id"]]
        exp, prod = _measure(by.get(d["exports"], {}), names, year), _measure(by.get(d["production"] or "", {}), names, year)
        imp = _measure(by.get(d["imports"], {}), names, year)
        res = _measure(by.get(d["reserves"] or "", {}), names, None)
        exp_t = by.get(d["exports_t"], {})
        mine = {k: [[y, v[country]] for y, v in sorted(by.get(i, {}).items()) if country in v] for k, i in d.items() if i}
        rank = {}
        for k, m in (("exports", exp), ("imports", imp), ("production", prod)):
            if m:
                ids = [r["entity_id"] for r in m["rows"]]
                full = sorted(((e, v) for e, v in by[d[k]][m["year"]].items() if v and v > 0), key=lambda kv: -kv[1])
                pos = next((i + 1 for i, (e, _) in enumerate(full) if e == country), None)
                rank[k] = {"rank": pos, "of": len(full), "listed": country in ids}
        stages.append({
            "id": st["id"], "name": st["name"], "unit": sec.stage_unit(st), "hs": [str(c) for c in st.get("hs", [])],
            "how": st.get("how"), "production_indicator": d["production"],
            "production_note": _counted_note(q, d["production"]),
            "production_unit": units.get(d["production"] or "", sec.stage_unit(st)),
            "exports": exp, "imports": imp, "production": prod, "reserves": res,
            "exports_tonnes": [[y, sum(v for v in vals.values() if v and v > 0)] for y, vals in sorted(exp_t.items())],
            "unit_value": _unit_value(by.get(d["exports"], {}), exp_t),
            "reliance": _reliance(by, d, imp["year"] if imp else None, names) if sec.stage_unit(st) == "tonnes" else [],
            "routes": _routes(q, st["id"], exp["year"] if exp else None, names),
            "country": {"entity_id": country, "name": names.get(country, country), "series": mine, "rank": rank},
            **({"fuel": _fuel(by, fuels[st["id"]], d["production"], names, year, country)} if st["id"] in fuels else {}),
        })
    out = {"id": s["id"], "name": s["name"], "group": s["group"], "group_name": sec.groups().get(s["group"], s["group"]),
           "kind": s.get("kind", "chain"), "feeds": s.get("feeds", ""), "sources": s.get("sources", ""),
           "stages": stages, "prices": _prices(q, sec.price_ids(s)),
           "companies": [{"nz": False, "note": "", **c, "country_name": names.get(c["country"], c["country"]),
                          "step_name": next((st["name"] for st in s["stages"] if st["id"] == c["step"]), c["step"])}
                         for c in s.get("companies", [])],
           "high_hhi": HIGH_HHI, "routes": _with_takes(_with_names(sec.routes(s["id"]), names, q), sec.grades(s["id"])),
           "grades": _grades(q, sec.grades(s["id"]), names),
           "explain": sec.explain(s["id"]), "elements": _elements(q, s["id"]), "nav": _nav(s)}
    from worldmodel_api import mines as mine_cards  # noqa: PLC0415 - mines imports this module

    out["mining"] = mine_cards.for_sector(q, s["id"])
    from worldmodel_api import fields as field_cards  # noqa: PLC0415 - fields imports this module

    out["extraction"] = field_cards.for_sector(q, s["id"])
    if s["id"] == "cars":
        out["electric"] = electric(q, names)
    if s.get("kind") == "batteries":
        out["battery"] = battery(q, names)
    return out


def _elements(q: Q, sector_id: str) -> dict | None:
    """The sector's elements table (sector_elements.yaml), each row with its yearly world price
    where a source has one ([[year, US$ per kg], ...])."""
    e = sec.elements(sector_id)
    if not e:
        return None
    inds = [x["price"] for x in e["elements"] if x.get("price")]
    got: dict[str, list] = defaultdict(list)
    if inds:
        for r in q(f"""
            SELECT s.indicator_id AS ind, year(s.period_start) AS y, s.value AS v
            FROM series s JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
            WHERE s.indicator_id IN ({', '.join('?' for _ in inds)}) AND s.entity_id = 'world' AND s.breakdown = ''
              AND s.variant = 'central' AND s.freq = 'A' AND s.value IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY s.indicator_id, s.period_start ORDER BY r.rank) = 1
            ORDER BY 1, 2""", inds):
            got[r["ind"]].append([r["y"], r["v"]])
    for x in e["elements"]:
        x["prices"] = got.get(x.get("price") or "", [])
    return e


def _nav(s: dict) -> dict:
    """The sectors before and after this one in its group (wrapping round), for next/previous."""
    same = [x for x in sec.sectors() if x["group"] == s["group"]]
    i = next(n for n, x in enumerate(same) if x["id"] == s["id"])
    pick = lambda x: {"id": x["id"], "name": x["name"]}
    return {"prev": pick(same[i - 1]) if len(same) > 1 else None, "next": pick(same[(i + 1) % len(same)]) if len(same) > 1 else None,
            "position": i + 1, "of": len(same)}


def find(text: str, limit: int = 40) -> dict:
    """Search sectors and what is inside them: stages, ways of making things, methods still
    being researched and the expected inventions they link to. Every word must appear."""
    words = [w for w in text.lower().split() if w]
    if not words:
        return {"sectors": [], "methods": [], "research": [], "inventions": []}
    hit = lambda *parts: all(w in " ".join(p or "" for p in parts).lower() for w in words)
    out: dict[str, list] = {"sectors": [], "methods": [], "research": [], "inventions": []}
    seen_inv = set()
    groups = sec.groups()
    for s in sec.sectors():
        stages = {st["id"]: st["name"] for st in s["stages"]}
        if hit(s["name"], s.get("feeds"), " ".join(stages.values())):
            out["sectors"].append({"sector": s["id"], "name": s["name"], "group": groups.get(s["group"], s["group"])})
        for r in sec.routes(s["id"]):
            at = r.get("at")
            for m in r.get("list", []):
                if hit(m.get("name"), m.get("aka"), m.get("short"), m.get("line")):
                    out["methods"].append({"sector": s["id"], "sector_name": s["name"], "stage": at, "name": m.get("name"),
                                           "note": m.get("share") or ""})
            for x in r.get("research", []):
                if hit(x.get("name"), x.get("aka"), x.get("line"), x.get("who")):
                    out["research"].append({"sector": s["id"], "sector_name": s["name"], "stage": at, "name": x["name"], "ready": x["ready"]})
                for v in x.get("inventions", []):
                    if v["id"] not in seen_inv and (hit(v["name"]) or hit(x.get("name"), x.get("line"))):
                        seen_inv.add(v["id"])
                        out["inventions"].append(v)
    return {k: v[:limit] for k, v in out.items()}


def _with_names(sets: list[dict], names: dict[str, str], q: Q | None = None) -> list[dict]:
    """Route sets with country names on their "who uses which way" rows, the rows taken from
    the warehouse where the set names indicators for its parts and they are newer than the
    hand-written ones."""
    out = []
    for r in sets:
        c = r.get("countries")
        if c:
            c = (_split_from_data(q, c) if q else None) or c
            r = {**r, "countries": {**c, "rows": [{**row, "name": names.get(row["c"], row["c"])} for row in c.get("rows", [])]}}
        out.append(r)
    return out


def _with_takes(sets: list[dict], grades: list[dict]) -> list[dict]:
    """Each way of making it that a grade set's plant names gets what it can take: the grades
    inside the plant's box (named), with the set's noun ("crude") and where the card lives."""
    by_route = {p["route"]: (g, p) for g in grades for p in g["plants"] if p.get("route")}
    if not by_route:
        return sets
    out = []
    for r in sets:
        items = []
        for m in r.get("list", []):
            hit = by_route.get(m["id"])
            if hit:
                g, p = hit
                names = {x["id"]: x["name"] for x in g["grades"]}
                m = {**m, "takes": {"noun": g.get("noun", "grade"), "at": g["at"], "why": p.get("why", ""),
                                    "grades": [names[i] for i in p["takes"]], "of": len(g["grades"])}}
            items.append(m)
        out.append({**r, "list": items})
    return out


def _layer_features(q: Q, layer_id: str) -> list[dict]:
    try:
        got = q("SELECT geojson FROM layers WHERE layer_id = ?", [layer_id])
    except Exception:  # noqa: BLE001 - no layers table yet
        return []
    if not got:
        return []
    data = got[0]["geojson"]
    return (json.loads(data) if isinstance(data, str) else data).get("features") or []


def refinery_cargoes(q: Q) -> dict | None:
    """US refineries with the barrel-weighted grade of the crude they imported (EIA company
    imports) and their kind from their units (EIA capacity report): the real-world check that
    refineries with a coker buy heavy, sour crude."""
    rows = []
    for f in _layer_features(q, "refineries"):
        p = f.get("properties") or {}
        if p.get("country") != "USA" or p.get("imports_api") is None:
            continue
        rows.append({"name": p.get("name"), "state": p.get("state"), "kind": p.get("kind"), "kbd": p.get("kbd"),
                     "imports_kbd": p.get("imports_kbd"), "api": p["imports_api"], "sulfur": p.get("imports_sulfur"),
                     "from": p.get("imports_from") or [], "year": p.get("imports_year"), "note": p.get("note")})
    if not rows:
        return None
    rows.sort(key=lambda r: -(r["imports_kbd"] or 0))
    kinds = {}
    for k in sec.REFINERY_KINDS:
        mine = [r for r in rows if r["kind"] == k]
        kb = sum(r["imports_kbd"] or 0 for r in mine)
        if kb:
            kinds[k] = {"count": len(mine), "api": round(sum(r["api"] * (r["imports_kbd"] or 0) for r in mine) / kb, 1),
                        "sulfur": round(sum((r["sulfur"] or 0) * (r["imports_kbd"] or 0) for r in mine) / kb, 2)}
    return {"year": max((r["year"] or 0) for r in rows) or None, "rows": rows, "kinds": kinds}


def _grades(q: Q, sets: list[dict], names: dict[str, str]) -> list[dict]:
    """Grade sets with country names, and for a set with `evidence: us_refineries` the US
    refinery cargo check (None until the eia_refineries source is read)."""
    out = []
    for g in sets:
        g = {**g, "grades": [{**x, "where_names": [names.get(c, c) for c in x.get("where", [])]} for x in g["grades"]]}
        if g.get("countries"):
            c = g["countries"]
            g["countries"] = {**c, "rows": [{**row, "name": names.get(row["c"], row["c"])} for row in c["rows"]]}
        if g.get("evidence") == "us_refineries":
            g["cargoes"] = refinery_cargoes(q)
        out.append(g)
    return out


SPLIT_MIN = 10  # countries a year needs before it replaces the hand-written split


def _split_from_data(q: Q, c: dict) -> dict | None:
    """A "who uses which way" split from indicators (steel_bof_share, steel_eaf_share...): every
    country with figures in the latest year that has enough of them, biggest first. A part
    without an indicator is the rest. Hand-written notes are kept. None when the warehouse has
    nothing newer than the hand-written rows."""
    parts = c.get("parts", [])
    inds = [p["data"] for p in parts if p.get("data")]
    if not inds:
        return None
    size = (c.get("size") or {}).get("data")
    by = _by(_yearly(q, inds + ([size] if size else [])))
    years = [y for y, v in by.get(inds[-1], {}).items() if len(v) >= SPLIT_MIN]
    if not years or max(years) < c.get("year", 0):
        return None
    y = max(years)
    per = (c.get("size") or {}).get("per") or 1
    sizes = by.get(size, {}).get(y, {}) if size else {}
    notes = {row["c"]: row.get("note") for row in c.get("rows", [])}
    rows = []
    for e in by[inds[-1]][y]:
        got = [by.get(p["data"], {}).get(y, {}).get(e) if p.get("data") else None for p in parts]
        known = [i for i, p in enumerate(parts) if p.get("data")]
        missing = [i for i in known if got[i] is None]
        if len(missing) > 1:
            continue
        if missing:  # an older build has only the electric share: the other one is the rest
            got[missing[0]] = max(0.0, 100 - sum(v for v in got if v is not None))
        rest = max(0.0, 100 - sum(v for v in got if v is not None))
        split = [round(v if v is not None else rest, 1) for v in got]
        row = {"c": e, "split": _whole(split)}
        if e in sizes:
            row["size"] = round(sizes[e] / per, 1 if sizes[e] / per < 10 else 0)
        if notes.get(e):
            row["note"] = notes[e]
        rows.append(row)
    rows.sort(key=lambda r: (-(r.get("size") or 0), r["c"]))
    return {**c, "year": y, "rows": rows, "from_data": True}


def _whole(split: list[float]) -> list[int]:
    """Whole percentages adding up to 100 (largest remainders get the spare points)."""
    total = sum(split) or 1
    exact = [100 * v / total for v in split]
    out = [int(v) for v in exact]
    for i in sorted(range(len(exact)), key=lambda i: -(exact[i] - out[i]))[:100 - sum(out)]:
        out[i] += 1
    return out


def _unit_value(exp: dict[int, dict[str, float]], exp_t: dict[int, dict[str, float]]) -> list[list]:
    """World exports' average value per tonne each year (US$ / tonne): a price the trade itself shows."""
    out = []
    for y in sorted(set(exp) & set(exp_t)):
        both = [(v, exp_t[y].get(e)) for e, v in exp[y].items() if v and exp_t[y].get(e)]
        usd, t = sum(a for a, _ in both), sum(b for _, b in both)
        if t > 0:
            out.append([y, round(usd / t, 2)])
    return out


def _prices(q: Q, inds: list[str]) -> list[dict]:
    """Monthly price series (indicator ids: price_*, pindex_*, ffpi_*, anz_*) with their names and units."""
    if not inds:
        return []
    meta = _price_meta(q, inds)
    by = _monthly(q, inds)
    return [{"id": i, "name": meta[i]["name"], "unit": meta[i]["unit"], "points": by[i]} for i in inds if i in meta and by.get(i)]


# ----------------------------------------------------------------------------- prices and the overview
PRICE_PREFIXES = ("price_", "pindex_", "ffpi_", "anz_")
SPARK_MONTHS = 60


def _price_meta(q: Q, inds: list[str]) -> dict[str, dict]:
    if not inds:
        return {}
    ph = ", ".join("?" for _ in inds)
    return {r["indicator_id"]: r for r in q(f"""SELECT i.indicator_id, i.name, i.unit, i.decimals,
                                                 (SELECT min(source_id) FROM indicator_sources s WHERE s.indicator_id = i.indicator_id) AS source_id
                                               FROM indicators i WHERE i.indicator_id IN ({ph})""", inds)}


def _monthly(q: Q, inds: list[str]) -> dict[str, list[list]]:
    """Monthly values ("YYYY-MM", value) of price series, on the World or New Zealand, oldest first."""
    if not inds:
        return {}
    ph = ", ".join("?" for _ in inds)
    pts = q(f"""SELECT indicator_id AS i, strftime(period_start, '%Y-%m') AS d, value AS v FROM series
                WHERE indicator_id IN ({ph}) AND entity_id IN ('world', 'NZL') AND breakdown = '' AND variant = 'central'
                  AND freq = 'M' AND value IS NOT NULL
                QUALIFY row_number() OVER (PARTITION BY indicator_id, period_start ORDER BY entity_id = 'world' DESC, source_id) = 1
                ORDER BY period_start""", inds)
    by: dict = defaultdict(list)
    for p in pts:
        by[p["i"]].append([p["d"], p["v"]])
    return dict(by)


def _shift(ym: str, months: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    k = y * 12 + (m - 1) - months
    return f"{k // 12:04d}-{k % 12 + 1:02d}"


def _change(now: float, then: float | None) -> float | None:
    return round(100 * (now / then - 1), 1) if then else None


def price_stats(points: list[list], deflator: dict[int, float] | None = None) -> dict | None:
    """The latest month of a price with its change over a month, a year and five years, where it
    sits between its ten-year low (0) and high (100), the last five years for a sparkline, and
    (given US consumer prices) how it compares with 1980 after inflation."""
    if not points:
        return None
    at = {d: v for d, v in points}
    last_d, last = points[-1]
    ten = [v for d, v in points if d > _shift(last_d, 120)]
    lo, hi = min(ten), max(ten)
    out = {"date": last_d, "value": last, "m1": _change(last, at.get(_shift(last_d, 1))),
           "y1": _change(last, at.get(_shift(last_d, 12))), "y5": _change(last, at.get(_shift(last_d, 60))),
           "y10": _change(last, at.get(_shift(last_d, 120))),
           "low10": lo, "high10": hi, "pos10": round(100 * (last - lo) / (hi - lo)) if hi > lo else 50,
           "spark": [round(v, 4) for d, v in points if d > _shift(last_d, SPARK_MONTHS)], "first": points[0][0]}
    if deflator:
        then = [v for d, v in points if d.startswith("1980")]
        ly = int(last_d[:4])
        cpi_now = deflator.get(ly) or deflator.get(max(deflator))
        if then and deflator.get(1980) and cpi_now:
            out["real_vs_1980"] = round((last / cpi_now) / ((sum(then) / len(then)) / deflator[1980]), 2)
    return out


def us_prices(q: Q) -> dict[int, float]:
    """US consumer prices as a level (each year's inflation compounded, 1980 = 1), for prices after inflation."""
    got = q("""SELECT year(s.period_start) AS y, s.value AS v FROM series s
               LEFT JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
               WHERE s.indicator_id = 'inflation' AND s.entity_id = 'USA' AND s.breakdown = '' AND s.variant = 'central'
                 AND s.freq = 'A' AND s.status = 'E' AND s.value IS NOT NULL
               QUALIFY row_number() OVER (PARTITION BY s.period_start ORDER BY r.rank NULLS LAST) = 1
               ORDER BY 1""", [])
    if not got:
        return {}
    level, out = 1.0, {}
    for r in got:
        level *= 1 + r["v"] / 100
        out[r["y"]] = level
    base = out.get(1980) or next(iter(out.values()))
    return {y: v / base for y, v in out.items()}


def _price_sectors() -> dict[str, list[dict]]:
    """price indicator -> the sectors that list it."""
    out: dict = defaultdict(list)
    for s in sec.sectors():
        for i in sec.price_ids(s):
            out[i].append({"id": s["id"], "name": s["name"]})
    return out


def _all_price_ids(q: Q) -> list[str]:
    return [r["indicator_id"] for r in q("""SELECT indicator_id FROM indicators WHERE frequency = 'M' AND (indicator_id LIKE 'price\\_%' ESCAPE '\\'
              OR indicator_id LIKE 'pindex\\_%' ESCAPE '\\' OR indicator_id LIKE 'ffpi\\_%' ESCAPE '\\' OR indicator_id LIKE 'anz\\_%' ESCAPE '\\')
              ORDER BY indicator_id""", [])]


def _board_group(pid: str) -> str:
    for g in sec.price_board():
        if pid == g.get("index") or pid in [f"price_{p}" for p in g.get("prices", [])] or pid in g.get("series", []):
            return g["id"]
    if pid.startswith("anz_"):
        return "nz"
    if pid.startswith("pindex_"):
        return "index"
    return "other"


def prices_table(q: Q) -> dict:
    """Every monthly price series with its latest month and changes: the Commodity prices tab's table."""
    ids = _all_price_ids(q)
    meta, series, cpi, used = _price_meta(q, ids), _monthly(q, ids), us_prices(q), _price_sectors()
    names = {g["id"]: g["name"] for g in sec.price_board()} | {"index": "Group indexes", "other": "Other"}
    items = []
    for i in ids:
        st = price_stats(series.get(i, []), cpi)
        if not st or i not in meta:
            continue
        st.pop("spark")
        g = _board_group(i)
        items.append({"id": i, "name": meta[i]["name"], "unit": meta[i]["unit"], "decimals": meta[i]["decimals"],
                      "source_id": meta[i]["source_id"], "group": g, "group_name": names.get(g, g),
                      "sectors": used.get(i, []), **st})
    order = [g["id"] for g in sec.price_board()] + ["index", "other"]
    items.sort(key=lambda r: (order.index(r["group"]) if r["group"] in order else 99, r["name"]))
    return {"items": items, "groups": [{"id": g, "name": names[g]} for g in order if any(r["group"] == g for r in items)],
            "deflator": [[y, round(v, 4)] for y, v in sorted(cpi.items())]}


def price_series(q: Q, ids: list[str]) -> dict:
    ids = [i for i in ids if i.startswith(PRICE_PREFIXES)][:12]
    return {"series": _prices(q, ids), "deflator": [[y, round(v, 4)] for y, v in sorted(us_prices(q).items())]}


def _quoted_stages(pid: str) -> list[tuple[dict, str]]:
    """The stages a price could be quoted for, each with its sector: all of the sectors listing it, or
    listing the group it is a local price of."""
    listed = _price_sectors()
    also = [f"price_{p}" for p in ((sec.local_group(pid) or {}).get("also") or [])]
    near = next((listed[i] for i in [pid, *(i for i, _ in _local_ids(pid)), *also] if listed.get(i)), [])
    return [(st, s["id"]) for s in (sec.sector(n["id"]) for n in near) if s for st in s["stages"]]


def _quoted(pid: str, worth: dict[str, float]) -> tuple[dict, str] | None:
    """The stage a price is quoted for, and its sector, of those traded (`worth`: stage -> what the world
    sold of it): the one named like it (crude_oil, aluminium, urea), else a refined or metal stage named
    after it (copper_refined, not copper_ore), else the most traded."""
    traded = [(st, s) for st, s in _quoted_stages(pid) if worth.get(st["id"])]
    if not traded:
        return None
    word = pid.split("_", 1)[1] if pid.startswith("price_") else ""
    return (next((x for x in traded if x[0]["id"] == word), None)
            or next((x for x in traded if word and x[0]["id"].startswith(word) and not x[0]["id"].endswith("_ore")), None)
            or max(traded, key=lambda x: worth[x[0]["id"]]))


def _price_stage(q: Q, pid: str) -> tuple[dict, str, dict] | None:
    """The traded stage a price is quoted for, its sector, and its sectors' trade by stage
    (indicator -> year -> entity)."""
    ids = [st["id"] for st, _ in _quoted_stages(pid)]
    if not ids:
        return None
    by = _by(_yearly(q, [f"sx_{i}" for i in ids] + [f"sm_{i}" for i in ids]))
    got = _quoted(pid, {i: sum(by[f"sx_{i}"][max(by[f"sx_{i}"])].values()) for i in ids if by.get(f"sx_{i}")})
    return (*got, by) if got else None


def price_trade(q: Q, pid: str) -> dict | None:
    """Who gains and who pays when a price moves: for the stage the price belongs to (the most
    traded stage of the sectors listing it), the biggest sellers and buyers, their share of world
    trade, and how much of each country's own goods exports or imports it is."""
    got = _price_stage(q, pid)
    if not got:
        return None
    best, sector_id, by = got
    names = _names(q)
    out = {"stage": best["id"], "stage_name": best["name"], "sector": sector_id}
    for side, ind, tot in (("sellers", f"sx_{best['id']}", "tgx_"), ("buyers", f"sm_{best['id']}", "tgm_")):
        series = by.get(ind, {})
        if not series:
            out[side] = []
            continue
        y = max(series)
        rows = _ranking(series[y], names, 8)
        ids = [r["entity_id"] for r in rows]
        totals = {}
        if ids:
            ph = ", ".join("?" for _ in ids)
            for r in q(f"""SELECT entity_id AS e, sum(value) AS v FROM series WHERE indicator_id LIKE '{tot}%' AND breakdown = ''
                           AND variant = 'central' AND freq = 'A' AND period_start = make_date(?, 1, 1) AND entity_id IN ({ph})
                           GROUP BY 1""", [y, *ids]):
                totals[r["e"]] = r["v"]
        for r in rows:
            r["of_own"] = round(100 * r["value"] / totals[r["entity_id"]], 1) if totals.get(r["entity_id"]) else None
        out[side], out[f"{side}_year"] = rows, y
    return out


# ----------------------------------------------------------------------------- local prices
LOCAL_MONTHS = 120   # the drill-down's chart: the last ten years
SELLERS = 12         # the drill-down's per-tonne bars: the biggest sellers by value


def _local_ids(pid: str) -> list[tuple[str, str]]:
    """The same thing priced in different places, as (indicator id, place): a Pink Sheet group from
    the contract, or ANZ's world price with its NZ dollar twin. Empty when the price has none."""
    if pid.startswith("anz_"):
        base = pid.removesuffix("_nzd")
        return [(base, "World price"), (base + "_nzd", "In NZ dollars")]
    g = sec.local_group(pid) if pid.startswith("price_") else None
    return [(f"price_{p}", place) for p, place in g["places"].items()] if g else []


def local_places(pid: str, series: dict[str, list]) -> list[str]:
    """The places a price row has a local price for (two or more, else none), given the monthly series held."""
    got = [place for i, place in _local_ids(pid) if series.get(i)]
    return got if len(got) >= 2 else []


def _gap(lines: list[dict], ref_id: str) -> dict | None:
    """How the row's own price (or the first place) compares with each other place: this month and
    usually (the median over the chart's months both have), as a difference, or as a ratio when one
    is usually more than half as much again as the other. For ANZ: the change on a year in each currency."""
    ref = next((x for x in lines if x["id"] == ref_id), lines[0])
    if ref["id"].startswith("anz_"):
        w = next((x for x in lines if not x["id"].endswith("_nzd")), None)
        n = next((x for x in lines if x["id"].endswith("_nzd")), None)
        if not (w and n):
            return None
        common = set(dict(w["points"])) & set(dict(n["points"]))  # the same months in both, so the year is the same
        sw = price_stats([p for p in w["points"] if p[0] in common])
        sn = price_stats([p for p in n["points"] if p[0] in common])
        if not (sw and sn) or sw["y1"] is None or sn["y1"] is None:
            return None
        return {"mode": "currency", "date": sn["date"], "world_y1": sw["y1"], "nzd_y1": sn["y1"]}
    at = dict(ref["points"])
    out = []
    for x in lines:
        if x is ref:
            continue
        both = [(d, at[d], v) for d, v in x["points"] if at.get(d) is not None and v]
        if not both:
            continue
        ratios = sorted(a / b for _, a, b in both)
        diffs = sorted(a - b for _, a, b in both)
        mid = ratios[len(ratios) // 2]
        d, a, b = both[-1]
        if mid > 1.5 or mid < 1 / 1.5:
            out.append({"mode": "ratio", "place": ref["place"], "other": x["place"], "date": d, "now": round(a / b, 2), "usual": round(mid, 2)})
        else:
            out.append({"mode": "diff", "place": ref["place"], "other": x["place"], "date": d, "now": round(a - b, 6),
                        "usual": round(diffs[len(diffs) // 2], 6), "unit": ref["unit"]})
    return {"mode": "places", "rows": out} if out else None


def _per_tonne(q: Q, pid: str, side: str = "x", year: int | None = None) -> dict | None:
    """What each seller gets (side x: export value per tonne by exporter) or what each buyer pays
    (side m: import value per tonne by importer), for the stage the price is quoted for, in the
    year asked (else the latest with both value and tonnes): the biggest by value, New Zealand
    always, and the world average (all their value over all their tonnes). `years` lists the
    years with figures, for the year slider."""
    got = _price_stage(q, pid)
    if not got:
        return None
    best, sector_id, _ = got
    x, t = f"s{side}_{best['id']}", f"s{side}q_{best['id']}"
    by = _by(_yearly(q, [x, t]))
    years = sorted(set(by.get(x, {})) & set(by.get(t, {})))
    if not years:
        return None
    y = year if year in years else years[-1]
    pairs = {e: (v, by[t][y].get(e)) for e, v in by[x][y].items() if v and v > 0 and by[t][y].get(e)}
    if not pairs:
        return None
    names = _names(q)
    top = sorted(pairs, key=lambda e: -pairs[e][0])[:SELLERS]
    if "NZL" in pairs and "NZL" not in top:
        top.append("NZL")
    rows = [{"entity_id": e, "name": names.get(e, e), "value": round(pairs[e][0] / pairs[e][1], 2),
             "trade": pairs[e][0], "tonnes": pairs[e][1]} for e in top]
    rows.sort(key=lambda r: -r["value"])
    world = sum(v for v, _ in pairs.values()) / sum(tt for _, tt in pairs.values())
    return {"side": side, "stage": best["id"], "stage_name": best["name"], "sector": sector_id, "year": y, "years": years,
            "unit": "US$ a tonne", "world": round(world, 2), "count": len(pairs), "rows": rows,
            "map": sm.make_id(f"t_{best['id']}", side, "ppt")}


def price_drill(q: Q, pid: str, year: int | None = None) -> dict | None:
    """The fold-out under a price row on the Sectors overview: the same thing priced in different
    places (the last ten years, with the gap now and usually), and what each seller gets and each
    buyer pays per tonne (in `year`, else the latest)."""
    if not pid.startswith(PRICE_PREFIXES):
        return None
    out: dict = {"id": pid}
    loc = _local_ids(pid)
    if loc:
        ids = [i for i, _ in loc]
        meta, series = _price_meta(q, ids), _monthly(q, ids)
        lines = [{"id": i, "place": place, "name": meta[i]["name"], "unit": meta[i]["unit"], "points": series[i][-LOCAL_MONTHS:]}
                 for i, place in loc if i in meta and series.get(i)]
        if len(lines) >= 2:
            group = sec.local_group(pid)
            out["local"] = {"name": group["name"] if group else "World price and NZ dollar price", "lines": lines, "gap": _gap(lines, pid)}
    out["sellers"] = _per_tonne(q, pid, "x", year)
    out["buyers"] = _per_tonne(q, pid, "m", year)
    return out if out.get("local") or out["sellers"] or out["buyers"] else None


def overview(q: Q) -> dict:
    """The Sectors front page: headline figures, the price board, world trade by sector group,
    where New Zealand counts, and per sector its trade, price and biggest makers."""
    names = _names(q)
    board = sec.price_board()
    sector_prices = {s["id"]: sec.price_ids(s) for s in sec.sectors()}
    ids = sorted({g["index"] for g in board if g.get("index")} | {f"price_{p}" for g in board for p in g.get("prices", [])}
                 | {i for g in board for i in g.get("series", [])} | {v[0] for v in sector_prices.values() if v})
    local = sorted({i for b in ids for i, _ in _local_ids(b)} - set(ids))
    meta, series = _price_meta(q, ids), _monthly(q, ids + local)
    stats = {i: price_stats(series.get(i, [])) for i in ids}

    def item(i: str) -> dict | None:
        st = stats.get(i)
        return st and i in meta and {"id": i, "name": meta[i]["name"], "unit": meta[i]["unit"], "decimals": meta[i]["decimals"],
                                     "places": local_places(i, series), **st}

    groups = []
    for g in board:
        items = [x for x in (item(f"price_{p}") for p in g.get("prices", [])) if x] + [x for x in (item(i) for i in g.get("series", [])) if x]
        if items:
            groups.append({"id": g["id"], "name": g["name"], "sector_group": g.get("sector_group"),
                           "index": item(g["index"]) if g.get("index") else None, "items": items})
    moved = [x for g in groups for x in g["items"] if x.get("y1") is not None and x["id"].startswith(("price_", "ffpi_"))]
    moved.sort(key=lambda x: x["y1"])

    # trade by stage and year (countries only), summed by sector and by group
    totals = q("""SELECT s.indicator_id AS i, year(s.period_start) AS y, sum(s.value) AS v FROM series s JOIN entities e USING (entity_id)
                  WHERE (s.indicator_id LIKE 'sx\\_%' ESCAPE '\\' OR s.indicator_id LIKE 'tgx\\_%' ESCAPE '\\') AND s.breakdown = ''
                    AND s.variant = 'central' AND s.freq = 'A' AND s.value > 0 AND e.type IN ('country', 'historical_country')
                  GROUP BY 1, 2""", [])
    tot: dict = defaultdict(dict)
    for r in totals:
        tot[r["i"]][r["y"]] = r["v"]
    world: dict[int, float] = defaultdict(float)
    for i, ys in tot.items():
        if i.startswith("tgx_"):
            for y, v in ys.items():
                world[y] += v
    last_y = max(world) if world else None

    def sum_at(inds: list[str], y: int | None) -> float:
        return sum(tot.get(i, {}).get(y, 0) for i in inds) if y else 0

    per_sector = {}
    for s in sec.sectors():
        inds = [f"sx_{st['id']}" for st in s["stages"]]
        ys = sorted({y for i in inds for y in tot.get(i, {})})
        if not ys:
            continue
        y = ys[-1]
        then = max((x for x in ys if x <= y - 10), default=ys[0])
        per_sector[s["id"]] = {"year": y, "value": sum_at(inds, y), "since": then, "then": sum_at(inds, then)}
    trade_groups = []
    for g, gname in sec.groups().items():
        ss = [s for s in sec.sectors() if s["group"] == g]
        inds = [f"sx_{st['id']}" for s in ss for st in s["stages"]]
        ys = sorted({y for i in inds for y in tot.get(i, {})})
        if not ys:
            continue
        y = ys[-1]
        then = max((x for x in ys if x <= y - 10), default=ys[0])
        trade_groups.append({"id": g, "name": gname, "year": y, "value": sum_at(inds, y), "since": then, "then": sum_at(inds, then),
                             "sectors": len(ss)})
    trade_groups.sort(key=lambda r: -r["value"])
    if trade_groups:
        _top_sellers(q, trade_groups, names)

    # the biggest makers of each sector's first stage with production figures
    prod = {s["id"]: next((st for st in s["stages"] if sec.production_indicator(st)), None) for s in sec.sectors()}
    pinds = sorted({sec.production_indicator(st) for st in prod.values() if st})
    makers = _top_makers(q, pinds, names)
    nz_rows = _country_stages(q, "NZL", None, names)
    nz_best: dict = {}
    for r in nz_rows:
        for k in ("exports", "production"):
            m = r.get(k)
            if m and m.get("share") and (r["sector"] not in nz_best or m["share"] > nz_best[r["sector"]]["share"]):
                nz_best[r["sector"]] = {"stage": r["name"], "what": k, "share": m["share"], "rank": m["rank"], "of": m["of"], "year": m["year"]}
    conc = []
    sectors_out = {}
    for s in sec.sectors():
        st = prod.get(s["id"])
        mk = makers.get(sec.production_indicator(st)) if st else None
        pid = (sector_prices.get(s["id"]) or [None])[0]
        sectors_out[s["id"]] = {"trade": per_sector.get(s["id"]), "price": item(pid) if pid else None,
                                "makers": mk and {"stage": st["name"], **mk}, "nz": nz_best.get(s["id"])}
        if mk and mk["rows"]:
            conc.append({"sector": s["id"], "name": s["name"], "stage": st["name"], "top": mk["rows"][0]})
    conc.sort(key=lambda r: -(r["top"]["share"] or 0))
    nz = sorted(({"sector": k, "name": sec.sector(k)["name"], **v,
                  "price_y1": (sectors_out[k]["price"] or {}).get("y1")} for k, v in nz_best.items() if v["what"] == "exports"),
                key=lambda r: -r["share"])[:8]
    heads = {"world_trade": last_y and {"year": last_y, "value": world[last_y],
                                        "then_year": max((x for x in world if x <= last_y - 10), default=min(world)),
                                        "then": world[max((x for x in world if x <= last_y - 10), default=min(world))]},
             "rises": moved[::-1][:3], "falls": moved[:3], "concentrated": conc[:3]}
    return {"heads": heads, "board": groups, "trade_groups": trade_groups, "nz": nz, "sectors": sectors_out}


def _top_sellers(q: Q, groups: list[dict], names: dict[str, str]) -> None:
    """The three biggest sellers in each sector group's latest year, all its stages together."""
    stage_group = {st["id"]: s["group"] for s, st in sec.stages()}
    years = {g["id"]: g["year"] for g in groups}
    got = q("""SELECT substr(s.indicator_id, 4) AS st, s.entity_id AS e, year(s.period_start) AS y, s.value AS v
               FROM series s JOIN entities en USING (entity_id)
               WHERE s.indicator_id LIKE 'sx\\_%' ESCAPE '\\' AND s.breakdown = '' AND s.variant = 'central' AND s.freq = 'A'
                 AND s.value > 0 AND en.type IN ('country', 'historical_country')
                 AND year(s.period_start) = (SELECT max(year(period_start)) FROM series WHERE indicator_id LIKE 'sx\\_%' ESCAPE '\\')""", [])
    by: dict = defaultdict(lambda: defaultdict(float))
    for r in got:
        g = stage_group.get(r["st"])
        if g and years.get(g) == r["y"]:
            by[g][r["e"]] += r["v"]
    for g in groups:
        vals = by.get(g["id"], {})
        total = sum(vals.values())
        g["top"] = [{"entity_id": e, "name": names.get(e, e), "share": round(100 * v / total, 1)}
                    for e, v in sorted(vals.items(), key=lambda kv: -kv[1])[:3]] if total else []


def _top_makers(q: Q, inds: list[str], names: dict[str, str]) -> dict[str, dict]:
    """The three biggest producers (with shares) in the newest full year of each production indicator."""
    if not inds:
        return {}
    ph = ", ".join("?" for _ in inds)
    got = q(f"""
        WITH t AS (
            SELECT s.indicator_id AS i, s.entity_id AS e, year(s.period_start) AS y, s.value AS v
            FROM series s JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
            JOIN entities en ON en.entity_id = s.entity_id
            WHERE s.indicator_id IN ({ph}) AND s.breakdown = '' AND s.variant = 'central' AND s.freq = 'A' AND s.status = 'E'
              AND s.value > 0 AND en.type IN ('country', 'historical_country'){_one_way(q, inds)}
            QUALIFY row_number() OVER (PARTITION BY s.indicator_id, s.entity_id, s.period_start ORDER BY r.rank) = 1),
        years AS (SELECT i, y, count(*) AS n FROM t GROUP BY 1, 2),
        spans AS (SELECT i, y, n, max(n) OVER (PARTITION BY i ORDER BY y RANGE BETWEEN 5 PRECEDING AND CURRENT ROW) AS most FROM years),
        latest AS (SELECT i, max(y) AS y FROM spans WHERE n >= {FULL} * most GROUP BY 1),
        ranked AS (SELECT t.*, sum(v) OVER (PARTITION BY t.i) AS total, row_number() OVER (PARTITION BY t.i ORDER BY v DESC) AS pos
                   FROM t JOIN latest USING (i, y))
        SELECT i, e, y, v, total, pos FROM ranked WHERE pos <= 3 ORDER BY i, pos""", inds)
    out: dict = {}
    for r in got:
        m = out.setdefault(r["i"], {"year": r["y"], "rows": []})
        m["rows"].append({"entity_id": r["e"], "name": names.get(r["e"], r["e"]), "share": round(100 * r["v"] / r["total"], 1) if r["total"] else None})
    return out


LEAD_THEN = 5      # years back for "it was N% in ..."
LEAD_MIN = 2       # countries a year needs before it counts as the latest


def leaders(q: Q, every: bool = False, year: int | None = None) -> dict:
    """Who leads each mineral: for each mineral (the hand-picked critical list, or every
    mined and refined stage), the country with the biggest share of world output in the
    latest year (or the chosen one), the next two, and the leader's share five years before.
    Shares are of USGS's own world total where it has one (so the countries it lumps into
    "other" still count), otherwise of the countries listed."""
    names = _names(q)
    picks = [m for m in sec.mineral_leaders(every) if sec.production_indicator(sec.stage(m["stage"])[1])]
    inds = sorted({sec.production_indicator(sec.stage(m["stage"])[1]) for m in picks})
    by = _by(_yearly(q, inds))
    world: dict = defaultdict(dict)
    if inds:
        ph = ", ".join("?" for _ in inds)
        for r in q(f"""SELECT indicator_id AS i, year(period_start) AS y, max(value) AS v FROM series
                       WHERE indicator_id IN ({ph}) AND entity_id = 'world' AND breakdown = '' AND variant = 'central'
                         AND freq = 'A' AND value > 0 GROUP BY 1, 2""", inds):
            world[r["i"]][r["y"]] = r["v"]
    out, years = [], set()

    def shares(i: str, y: int) -> tuple[list[tuple[str, float]], float, str]:
        vals = {e: v for e, v in by[i][y].items() if v and v > 0}
        listed = sum(vals.values())
        w = world[i].get(y)
        total, basis = (w, "world") if w and w >= max(vals.values(), default=0) and w >= 0.8 * listed else (listed, "listed")
        return sorted(vals.items(), key=lambda kv: -kv[1]), total, basis

    for m in picks:
        st = sec.stage(m["stage"])[1]
        i = sec.production_indicator(st)
        ys = sorted(y for y, v in by.get(i, {}).items() if len([x for x in v.values() if x and x > 0]) >= LEAD_MIN)
        y = max((x for x in ys if year is None or x <= year), default=None)
        if y is None:
            out.append({**m, "indicator": i, "unit": sec.stage_unit(st), "year": None, "leader": None, "next": [], "then": None})
            continue
        years.update(ys)
        ranked, total, basis = shares(i, y)
        row = lambda e, v: {"entity_id": e, "name": names.get(e, e), "value": v, "share": round(min(100.0, 100 * v / total), 1)}
        lead = ranked[0][0]
        then = None
        ty = max((x for x in ys if x <= y - LEAD_THEN), default=None)
        if ty is not None:
            r_then, t_then, _ = shares(i, ty)
            v_then = dict(r_then).get(lead)
            then = {"year": ty, "share": round(min(100.0, 100 * v_then / t_then), 1) if v_then else 0.0,
                    "leader": {"entity_id": r_then[0][0], "name": names.get(r_then[0][0], r_then[0][0])}}
        out.append({**m, "indicator": i, "unit": sec.stage_unit(st), "year": y, "basis": basis, "total": total,
                    "countries": len(ranked), "leader": row(*ranked[0]), "next": [row(e, v) for e, v in ranked[1:3]], "then": then})
    shown = [r for r in out if r["leader"]]
    shown.sort(key=lambda r: (not r["critical"], -r["leader"]["share"]))
    count: dict = defaultdict(int)
    for r in shown:
        count[r["leader"]["entity_id"]] += 1
    tally = sorted(({"entity_id": e, "name": names.get(e, e), "leads": n} for e, n in count.items()), key=lambda t: -t["leads"])
    return {"minerals": shown, "missing": [r["name"] for r in out if not r["leader"]], "tally": tally,
            "half": sum(1 for r in shown if r["leader"]["share"] >= 50), "years": sorted(years), "every": every}


def electric(q: Q, names: dict[str, str]) -> dict:
    """The shift to electric cars: share of new car sales by country (IEA)."""
    rows = q("""SELECT indicator_id AS ind, entity_id AS e, year(period_start) AS y, value AS v FROM series
                WHERE indicator_id IN ('ev_sales_share', 'ev_stock_share') AND breakdown = '' AND variant = 'central'
                ORDER BY y""", [])
    series: dict = defaultdict(lambda: defaultdict(list))
    latest: dict = {}
    for r in rows:
        if r["e"] in EV_COUNTRIES:
            series[r["ind"]][r["e"]].append([r["y"], r["v"]])
        if r["ind"] == "ev_sales_share" and r["e"] not in ("world", "eu"):
            if r["e"] not in latest or latest[r["e"]][0] < r["y"]:
                latest[r["e"]] = (r["y"], r["v"])
    ranked = sorted(({"entity_id": e, "name": names.get(e, e), "year": y, "value": v} for e, (y, v) in latest.items()),
                    key=lambda r: -r["value"])
    return {"sales_share": {e: series["ev_sales_share"][e] for e in EV_COUNTRIES if e in series["ev_sales_share"]},
            "stock_share": {e: series["ev_stock_share"][e] for e in EV_COUNTRIES if e in series["ev_stock_share"]},
            "names": {e: names.get(e, e) for e in EV_COUNTRIES}, "ranking": ranked[:RANKED]}


def battery(q: Q, names: dict[str, str]) -> dict:
    """What goes into a battery pack and how concentrated each material's mining and
    refining is, with the export limits and rules that bear on them."""
    b = sec.battery()
    mats = []
    for mat, sid in b["sectors"].items():
        s = sec.sector(sid)
        if s is None:
            continue
        steps = []
        for st in s["stages"]:
            pi = sec.production_indicator(st)
            if not pi:
                continue
            by = _by(_yearly(q, [pi]))
            m = _measure(by.get(pi, {}), names, None)
            if m and m["rows"]:
                c = m["concentration"][-1]
                steps.append({"stage": st["id"], "name": st["name"], "year": m["year"], "top": m["rows"][:3],
                              "top3": c[1], "hhi": c[2], "high": (c[2] or 0) > HIGH_HHI})
        mats.append({"material": mat, "sector": sid, "name": s["name"], "steps": steps})
    return {"chemistries": b["materials"], "materials": mats,
            "rules": [{**r, "name": names.get(r["country"], r["country"])} for r in b["rules"]], "high_hhi": HIGH_HHI}


def by_country(q: Q, country: str, year: int | None = None, since: int | None = None) -> dict:
    """One country's trade by HS chapter (exports, imports, the balance, change since a
    year, top partners) and where it stands in each sector stage."""
    names = _names(q)
    chapters = sec.chapters()
    inds = [f"tg{d}_{cc}" for cc in chapters for d in ("x", "m")]
    by = _by(_yearly(q, inds, country))
    years = sorted({y for i in by.values() for y in i})
    y = max((x for x in years if year is None or x <= year), default=None)
    s_year = since if since in years else (max((x for x in years if y and x <= y - 5), default=years[0]) if years else None)
    partners = defaultdict(list)
    if y:
        for r in q(f"""SELECT indicator_id AS i, substr(breakdown, {len(sec.PARTNER) + 1}) AS p, value AS v FROM series
                      WHERE entity_id = ? AND (indicator_id LIKE 'tgx\\_%' ESCAPE '\\' OR indicator_id LIKE 'tgm\\_%' ESCAPE '\\')
                        AND breakdown LIKE '{sec.PARTNER}%' AND period_start = make_date(?, 1, 1) AND variant = 'central'
                      ORDER BY value DESC""", [country, y]):
            partners[r["i"]].append({"entity_id": r["p"], "name": names.get(r["p"], r["p"]), "value": r["v"]})
    rows = []
    for cc, name in chapters.items():
        x, m = by.get(f"tgx_{cc}", {}), by.get(f"tgm_{cc}", {})
        xv, mv = (x.get(y) or {}).get(country), (m.get(y) or {}).get(country)
        if xv is None and mv is None:
            continue
        xs, ms = (x.get(s_year) or {}).get(country), (m.get(s_year) or {}).get(country)
        rows.append({"chapter": cc, "name": name, "exports": xv, "imports": mv, "balance": (xv or 0) - (mv or 0),
                     "exports_since": xs, "imports_since": ms,
                     "exports_change": round(100 * (xv / xs - 1), 1) if xv and xs else None,
                     "imports_change": round(100 * (mv / ms - 1), 1) if mv and ms else None,
                     "export_partners": partners.get(f"tgx_{cc}", [])[:5], "import_partners": partners.get(f"tgm_{cc}", [])[:5]})
    totals = [[yr, sum((by.get(f"tgx_{cc}", {}).get(yr) or {}).get(country) or 0 for cc in chapters),
               sum((by.get(f"tgm_{cc}", {}).get(yr) or {}).get(country) or 0 for cc in chapters)] for yr in years]
    return {"country": country, "name": names.get(country, country), "year": y, "since": s_year, "years": years,
            "chapters": rows, "totals": totals, "stages": _country_stages(q, country, y, names),
            "economy": _economy(q, country)}


def _country_stages(q: Q, country: str, y: int | None, names: dict[str, str]) -> list[dict]:
    """The country's exports, imports and production in each sector stage, with its world rank, in its
    newest year that most countries have reported (a rank of 1 of 1 says nothing)."""
    want = {}
    for s, st in sec.stages():
        for k, i in (("exports", f"sx_{st['id']}"), ("imports", f"sm_{st['id']}"), ("production", sec.production_indicator(st))):
            if i:
                want[i] = (s, st, k)
    if not want:
        return []
    ph = ", ".join("?" for _ in want)
    got = q(f"""
        WITH t AS (
            SELECT s.indicator_id, s.entity_id, year(s.period_start) AS y, s.value
            FROM series s JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
            JOIN entities en ON en.entity_id = s.entity_id
            WHERE s.indicator_id IN ({ph}) AND s.breakdown = '' AND s.variant = 'central' AND s.freq = 'A' AND s.value > 0
              AND en.type IN ('country', 'historical_country'){_one_way(q, list(want))}
            QUALIFY row_number() OVER (PARTITION BY s.indicator_id, s.entity_id, s.period_start ORDER BY r.rank) = 1),
        years AS (SELECT indicator_id, y, count(*) AS n, bool_or(entity_id = ?) AS has FROM t GROUP BY 1, 2),
        spans AS (SELECT *, max(n) OVER (PARTITION BY indicator_id ORDER BY y RANGE BETWEEN 5 PRECEDING AND CURRENT ROW) AS most FROM years),
        latest AS (SELECT indicator_id, max(y) AS y FROM spans WHERE has AND n >= {FULL} * most GROUP BY 1),
        ranked AS (SELECT t.*, rank() OVER (PARTITION BY t.indicator_id ORDER BY t.value DESC) AS pos,
                          count(*) OVER (PARTITION BY t.indicator_id) AS n, sum(t.value) OVER (PARTITION BY t.indicator_id) AS total
                   FROM t JOIN latest USING (indicator_id, y))
        SELECT indicator_id AS i, y, value AS v, pos, n, total FROM ranked WHERE entity_id = ?""", list(want) + [country, country])
    out: dict = {}
    for r in got:
        s, st, k = want[r["i"]]
        row = out.setdefault(st["id"], {"sector": s["id"], "sector_name": s["name"], "group": s["group"], "stage": st["id"],
                                        "name": st["name"], "unit": sec.stage_unit(st)})
        row[k] = {"year": r["y"], "value": r["v"], "rank": r["pos"], "of": r["n"], "share": round(100 * r["v"] / r["total"], 2) if r["total"] else None}
    return sorted(out.values(), key=lambda r: -max((r.get(k) or {}).get("share") or 0 for k in ("exports", "production", "imports")))


ECONOMY = [("agriculture_share_gdp", "Farming, forestry and fishing"), ("industry_share_gdp", "Industry (with building)"),
           ("manufacturing_share_gdp", "Manufacturing"), ("services_share_gdp", "Services")]


def _economy(q: Q, country: str) -> list[dict]:
    """The economy at home: value added by broad sector, % of GDP (World Bank)."""
    ids = [i for i, _ in ECONOMY]
    got = _yearly(q, ids, country)
    out = []
    for i, label in ECONOMY:
        pts = sorted([r["y"], r["v"]] for r in got if r["ind"] == i)
        if pts:
            out.append({"id": i, "name": label, "points": pts})
    return out


# ----------------------------------------------------------------------------- sector figures on the map
MAP_ROUTES = 30  # routes drawn on the map


def measure_routes(q: Q, indicator_id: str, year: int | None, entity: str | None = None) -> dict | None:
    """The biggest trade routes behind a sector map figure (sector_measures.py) in a year (the
    latest with routes at or before it): every stage added up, exporter -> importer, US dollars.
    With `entity`, only that country's routes, both ways. HS chapters keep each country's top
    five partners only, so their routes are those."""
    p = sm.parse(indicator_id)
    if not p:
        return None
    inds = [f"tgx_{p['key']}"] if p["kind"] == "h" else [f"sx_{s}" for s in p["stages"]]
    ph = ", ".join("?" for _ in inds)
    years = [r["y"] for r in q(f"""SELECT DISTINCT year(period_start) AS y FROM series WHERE indicator_id IN ({ph})
                                   AND breakdown LIKE 'partner=%' ORDER BY 1""", inds)]
    if not years:
        return {"indicator": indicator_id, "year": None, "routes": []}
    y = max((x for x in years if year is None or x <= year), default=years[0])
    who = ""
    params: list = [*inds, y]
    if entity:
        who = " AND (s.entity_id = ? OR substr(s.breakdown, 9) = ?)"
        params += [entity, entity]
    got = q(f"""SELECT s.entity_id AS f, substr(s.breakdown, 9) AS t, sum(s.value) AS v FROM series s
                JOIN entities a ON a.entity_id = s.entity_id JOIN entities b ON b.entity_id = substr(s.breakdown, 9)
                WHERE s.indicator_id IN ({ph}) AND year(s.period_start) = ? AND s.breakdown LIKE 'partner=%' AND s.variant = 'central'
                  AND a.type IN ('country', 'historical_country') AND b.type IN ('country', 'historical_country'){who}
                GROUP BY 1, 2 ORDER BY v DESC LIMIT {MAP_ROUTES}""", params)
    names = _names(q)
    return {"indicator": indicator_id, "year": y, "entity": entity,
            "routes": [{"from": r["f"], "from_name": names.get(r["f"], r["f"]), "to": r["t"], "to_name": names.get(r["t"], r["t"]),
                        "value": r["v"]} for r in got]}


def _annual_price(q: Q, pid: str) -> tuple[str | None, list[list]]:
    """A monthly price as yearly averages (years with at least six months, and the latest), for the
    world, else the one place it is for (ANZ's are New Zealand's)."""
    got = q("""SELECT entity_id AS e, year(period_start) AS y, avg(value) AS v, count(*) AS n FROM series
               WHERE indicator_id = ? AND breakdown = '' AND variant = 'central' GROUP BY 1, 2 ORDER BY 1, 2""", [pid])
    places = sorted({r["e"] for r in got}, key=lambda e: e != "world")
    if not places:
        return None, []
    rs = [r for r in got if r["e"] == places[0]]
    return places[0], [[r["y"], r["v"]] for r in rs if r["n"] >= 6 or r["y"] == rs[-1]["y"]]


def measure_popup(q: Q, indicator_id: str, entity: str) -> dict | None:
    """What a country's popup adds for a sector map figure: the sector's world price (yearly
    average of the months), the country's exports and imports in US dollars and tonnes (the
    stage it trades most when a sector has several), its production, and its biggest buyers
    and sellers in the latest year."""
    p = sm.parse(indicator_id)
    if not p:
        return None
    names = _names(q)
    price = None
    if p["sector"]:
        s = sec.sector(p["sector"])
        # the first of the sector's prices with figures, world prices before one country's (ANZ's are New Zealand's)
        found = [(pid, *_annual_price(q, pid)) for pid in sec.price_ids(s)]
        found = sorted((f for f in found if f[2]), key=lambda f: f[1] != "world")
        if found:
            pid, place, pts = found[0]
            meta = q("SELECT name, unit FROM indicators WHERE indicator_id = ?", [pid])
            price = {"id": pid, "name": meta[0]["name"] if meta else pid, "unit": meta[0]["unit"] if meta else "",
                     "place": place, "points": pts}
    if p["kind"] == "h":
        stage_id, label = None, p["label"]
        x_inds, m_inds, xq, mq = [f"tgx_{p['key']}"], [f"tgm_{p['key']}"], [], []
    else:
        # the stage this country trades most (US dollars, both ways, latest year), for tonnes
        two = [f"sx_{x}" for x in p["stages"]] + [f"sm_{x}" for x in p["stages"]]
        ph2 = ", ".join("?" for _ in two)
        vals = q(f"""SELECT substr(indicator_id, 4) AS st, sum(value) AS v FROM series WHERE entity_id = ? AND breakdown = ''
                     AND indicator_id IN ({ph2})
                     AND period_start = (SELECT max(period_start) FROM series WHERE entity_id = ? AND indicator_id IN ({ph2}))
                     GROUP BY 1 ORDER BY v DESC""",
                 [entity, *two, entity, *two])
        stage_id = vals[0]["st"] if vals else p["stages"][0]
        label = sec.stage(stage_id)[1]["name"] if sec.stage(stage_id) else stage_id
        x_inds, m_inds = [f"sx_{x}" for x in p["stages"]], [f"sm_{x}" for x in p["stages"]]
        xq, mq = [f"sxq_{stage_id}"], [f"smq_{stage_id}"]
    st = sm.production_stage(p) if p["kind"] != "h" else None
    pind = sec.production_indicator(st) if st else None
    data = _yearly(q, x_inds + m_inds + xq + mq + ([pind] if pind else []), entity)
    by: dict = defaultdict(lambda: defaultdict(float))
    for r in data:
        key = ("x" if r["ind"] in x_inds else "m" if r["ind"] in m_inds else "xq" if r["ind"] in xq
               else "mq" if r["ind"] in mq else "p")
        by[key][r["y"]] += r["v"]
    series = {k: [[y, v] for y, v in sorted(by[k].items())] for k in ("x", "m", "xq", "mq", "p")}
    partners = {}
    if p["kind"] != "h":
        phx = ", ".join("?" for _ in x_inds)
        for side, col_own, col_other in (("buyers", "s.entity_id", "substr(s.breakdown, 9)"), ("sellers", "substr(s.breakdown, 9)", "s.entity_id")):
            got = q(f"""SELECT {col_other} AS o, sum(s.value) AS v, year(s.period_start) AS y FROM series s
                        WHERE s.indicator_id IN ({phx}) AND s.breakdown LIKE 'partner=%' AND {col_own} = ?
                          AND year(s.period_start) = (SELECT max(year(period_start)) FROM series WHERE indicator_id IN ({phx})
                                                      AND breakdown LIKE 'partner=%')
                        GROUP BY 1, 3 ORDER BY v DESC LIMIT 3""", [*x_inds, entity, *x_inds])
            partners[side] = [{"entity_id": r["o"], "name": names.get(r["o"], r["o"]), "value": r["v"], "year": r["y"]} for r in got]
    return {"indicator": indicator_id, "entity": entity, "name": names.get(entity, entity), "sector": p["sector"],
            "label": p["label"], "tonnes_of": label, "production_of": st["name"] if st else None,
            "production_unit": sec.stage_unit(st) if st else None, "price": price, "series": series, "partners": partners}
