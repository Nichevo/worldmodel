"""What if it's cut: which countries lean most on a chokepoint, an undersea cable or a pipeline.

Chokepoints: each country's goods trade (CEPII BACI's biggest partners, latest year) that would
pass through it, from the two-sided routes in contract whatif.yaml. Cables: for each landing
country, how many other cables it has left. Pipelines: the countries it runs through and how many
other pipelines of the same kind each has. All rough, and labelled so on the page.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Callable

from worldmodel_contract import catalogue

Q = Callable[..., list[dict]]


def _safe(q: Q, sql: str, params: list | None = None) -> list[dict]:
    try:
        return q(sql, params or [])
    except Exception:  # noqa: BLE001 - a warehouse without the table answers empty
        return []


def _members() -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for m in catalogue.memberships():
        if not m.get("valid_to"):
            out[str(m["group_id"])].add(str(m["member_id"]))
    return out


def side_weights(side: dict, members: dict[str, set[str]]) -> dict[str, float] | None:
    """A route side as country -> weight (None means 'everyone not on the other side')."""
    if side.get("rest"):
        return None
    w: dict[str, float] = {}
    for g, v in (side.get("groups") or {}).items():
        for c in members.get(g, ()):
            w[c] = max(w.get(c, 0.0), float(v))
    for c, v in (side.get("countries") or {}).items():
        w[c] = float(v)   # a country named outright overrides its group
    return w


def through(routes: list[dict], members: dict[str, set[str]]) -> Callable[[str, str], float]:
    """pass(x, p): the share of trade between x and p that goes through the chokepoint."""
    sides = []
    for r in routes:
        a, b = side_weights(r.get("a") or {}, members), side_weights(r.get("b") or {}, members)
        sides.append((a, b))

    def w(side: dict[str, float] | None, other: dict[str, float] | None, c: str) -> float:
        if side is None:
            return 1.0 - (other or {}).get(c, 0.0)
        return side.get(c, 0.0)

    def f(x: str, p: str) -> float:
        tot = 0.0
        for a, b in sides:
            tot += w(a, b, x) * w(b, a, p) + w(b, a, x) * w(a, b, p)
        return min(1.0, tot)
    return f


def trade_pairs(q: Q) -> tuple[int | None, dict[str, dict[str, float]], dict[str, float]]:
    """(year, {country: {partner: exports + imports}}, {country: total trade}) from BACI chapters."""
    yr = _safe(q, """SELECT max(year(period_start)) AS y FROM series WHERE (indicator_id LIKE 'tgx_%' OR indicator_id LIKE 'tgm_%') AND breakdown LIKE 'partner=%'""")
    year = yr[0]["y"] if yr and yr[0].get("y") else None
    if year is None:
        return None, {}, {}
    pairs: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in _safe(q, """SELECT entity_id AS e, substr(breakdown, 9) AS p, sum(value) AS v FROM series
            WHERE (indicator_id LIKE 'tgx_%' OR indicator_id LIKE 'tgm_%') AND breakdown LIKE 'partner=%'
              AND year(period_start) = ? AND variant = 'central' GROUP BY 1, 2""", [year]):
        pairs[r["e"]][r["p"]] += r["v"] or 0
    totals = {r["e"]: r["v"] or 0 for r in _safe(q, """SELECT entity_id AS e, sum(value) AS v FROM series
            WHERE (indicator_id LIKE 'tgx_%' OR indicator_id LIKE 'tgm_%') AND breakdown = ''
              AND year(period_start) = ? AND variant = 'central' GROUP BY 1""", [year])}
    return year, pairs, totals


def _names(q: Q, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    ents = catalogue.entities()
    return {i: (ents[i].short_name or ents[i].name) if i in ents else i for i in ids}


def chokepoint(q: Q, name: str, limit: int = 40, pairs_cache: tuple | None = None) -> dict:
    cfg = catalogue.whatif()
    key = next((k for k in cfg if k.lower() == name.lower()), None)
    if not key:
        return {"kind": "chokepoint", "name": name, "error": f"No trade routes are set for {name}: only {', '.join(cfg)}.", "rows": []}
    year, pairs, totals = pairs_cache or trade_pairs(q)
    if not pairs:
        return {"kind": "chokepoint", "name": key, "rows": [], "error": "No trade by partner loaded yet (CEPII BACI, under Sectors): a refresh fetches it."}
    f = through(cfg[key]["routes"], _members())
    rows = []
    for x, ps in pairs.items():
        if x not in catalogue.entities() or catalogue.entities()[x].type != "country":
            continue
        passing = sum(v * f(x, p) for p, v in ps.items())
        total = totals.get(x) or sum(ps.values())
        if total <= 0 or passing <= 0:
            continue
        top = sorted(((p, v * f(x, p)) for p, v in ps.items()), key=lambda t: -t[1])[:3]
        rows.append({"entity_id": x, "share": round(passing / total, 4), "usd": round(passing), "total_usd": round(total),
                     "partners": [p for p, v in top if v > 0]})
    rows.sort(key=lambda r: -r["share"])
    names = _names(q, [r["entity_id"] for r in rows] + [p for r in rows for p in r["partners"]])
    for r in rows:
        r["name"] = names.get(r["entity_id"], r["entity_id"])
        r["partners"] = [names.get(p, p) for p in r["partners"]]
    return {"kind": "chokepoint", "name": key, "year": year, "count": len(rows), "rows": rows[:limit],
            "world_usd": round(sum(r["usd"] for r in rows) / 2),
            "note": "Share of each country's goods trade (exports and imports, its biggest partners in each product group) on routes through it. "
                    "Rough: land routes, air freight and ships sent round Africa are not counted."}


def network_cut(q: Q, layer: str, feature_id: str) -> dict:
    """A cable or pipeline cut: each country it reaches, and how many others of the same layer it has left."""
    got = _safe(q, "SELECT feature_id, name, countries, props FROM geo_features WHERE layer_id = ?", [layer])
    if not got:
        return {"kind": layer, "id": feature_id, "rows": [], "error": "None loaded yet: a refresh fetches them."}
    import json

    def live(r: dict) -> bool:
        try:
            p = json.loads(r.get("props") or "{}")
        except ValueError:
            p = {}
        return not p.get("planned") and str(p.get("status") or "operating").lower() in ("operating", "", "none", "in service")

    mine = next((r for r in got if r["feature_id"] == feature_id), None)
    if not mine:
        return {"kind": layer, "id": feature_id, "rows": [], "error": f"No {layer.replace('_', ' ')} {feature_id}."}
    per: dict[str, list[str]] = defaultdict(list)
    for r in got:
        if r["feature_id"] != feature_id and live(r):
            for c in (r["countries"] or "").split(","):
                if c:
                    per[c].append(r["name"] or r["feature_id"])
    cs = [c for c in (mine["countries"] or "").split(",") if c]
    names = _names(q, cs)
    rows = [{"entity_id": c, "name": names.get(c, c), "left": len(per.get(c, [])), "had": len(per.get(c, [])) + 1,
             "others": sorted(per.get(c, []))[:8]} for c in cs]
    rows.sort(key=lambda r: (r["left"], r["name"]))
    return {"kind": layer, "id": feature_id, "name": mine["name"], "rows": rows,
            "note": "Counts only; they do not say how much each one carries. Planned ones are left out." if layer == "cables"
                    else "Pipelines of the same kind through each country; they do not say how much each one carries."}


def options(q: Q) -> dict:
    """What can be picked: the chokepoints with routes set, and every cable and pipeline loaded."""
    out = {"chokepoints": list(catalogue.whatif())}
    for layer in ("cables", "gas_pipelines", "oil_pipelines"):
        out[layer] = [{"id": r["feature_id"], "name": r["name"]} for r in
                      _safe(q, "SELECT feature_id, name FROM geo_features WHERE layer_id = ? ORDER BY name", [layer])]
    return out


def country(q: Q, entity: str) -> dict:
    """One country's leaning on every chokepoint, for its card."""
    cache = trade_pairs(q)
    out = []
    for name in catalogue.whatif():
        got = chokepoint(q, name, limit=500, pairs_cache=cache)
        row = next((r for r in got.get("rows") or [] if r["entity_id"] == entity), None)
        out.append({"name": name, "share": row["share"] if row else 0.0, "usd": row["usd"] if row else 0,
                    "rank": (got["rows"].index(row) + 1) if row else None, "of": got.get("count", 0)})
    out.sort(key=lambda r: -r["share"])
    return {"entity": entity, "year": cache[0], "chokepoints": out}
