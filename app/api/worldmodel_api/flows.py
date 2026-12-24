"""Flows between countries for the map's Flows layer and the country page's Flows card: who sends people,
goods, arms and money where, from figures the app already holds.

Each kind reads one place in the warehouse:

* migrants: UN migrant stock by country of birth (series migrant_stock_by_origin, breakdown origin=<country>);
* refugees: UNHCR refugees by the country they fled (refugees_by_origin, origin=<country>);
* tourists: arrivals by home country, where a tourism source gives them (any arrivals series with origin=);
* arms: SIPRI's arms register (table arms_deals), trend-indicator value delivered in the five years to the year;
* goods: goods trade by partner (CEPII BACI, HS chapters tgx_/tgm_ with partner=; each country's biggest partners);
* power: electricity traded with each neighbour (elec_imports_gwh / elec_exports_gwh, origin=<partner>; Europe);
* nz_trade: New Zealand's goods trade by partner country (table port_goods, Stats NZ; NZ only);
* sanctions: people and firms listed, by who lists them and the country they are linked to (sanction_counts).

"in" is what comes to the country (people born elsewhere living there, arms bought, imports, listings of it);
"out" is what leaves it. Each partner gets a point to draw the arc to: its capital where the cities table has
it, else the map's own country shape.
"""

from __future__ import annotations

from collections.abc import Callable

Rows = Callable[..., list[dict]]

KINDS: dict[str, dict] = {
    "migrants": {"name": "Migrants", "in": "People living here, by where they were born", "out": "People born here, by where they live",
                 "unit": "people", "source": "UN migrant stock"},
    "refugees": {"name": "Refugees", "in": "Refugees living here, by the country they fled", "out": "Refugees from here, by where they live",
                 "unit": "people", "source": "UNHCR"},
    "tourists": {"name": "Tourists", "in": "Visitors arriving, by home country", "out": "Visitors from here, by country visited",
                 "unit": "arrivals", "source": "tourism sources (only countries that give home countries)"},
    "goods": {"name": "Goods trade", "in": "Goods imported, by partner", "out": "Goods exported, by partner",
              "unit": "US$", "source": "CEPII BACI (each country's biggest partners)"},
    "arms": {"name": "Arms deliveries", "in": "Major arms bought, by seller (5 years to the year)", "out": "Major arms sold, by buyer (5 years to the year)",
             "unit": "TIV millions", "source": "SIPRI arms transfers (trend-indicator value: capability, not price)"},
    "power": {"name": "Electricity trade", "in": "Electricity imported, by partner", "out": "Electricity exported, by partner",
              "unit": "GWh", "source": "Eurostat (Europe)"},
    "nz_trade": {"name": "NZ goods trade", "in": "Goods imported, by partner", "out": "Goods exported, by partner",
                 "unit": "NZD", "source": "Stats NZ port goods (New Zealand only)"},
    "sanctions": {"name": "Sanctions", "in": "People and firms linked here, by who lists them", "out": "People and firms this country lists, by where they are linked",
                  "unit": "listed", "source": "OpenSanctions"},
}
SERIES = {"migrants": "migrant_stock_by_origin", "refugees": "refugees_by_origin"}
ARMS_YEARS = 5
TOP_MAX = 50


def _safe(q: Rows, sql: str, params: list | None = None) -> list[dict]:
    try:
        return q(sql, params or [])
    except Exception:  # noqa: BLE001 (an older warehouse without the table)
        return []


def _tourist_indicator(q: Rows) -> str | None:
    got = _safe(q, """SELECT s.indicator_id, count(*) AS n FROM series s JOIN indicators i USING (indicator_id)
        WHERE s.breakdown LIKE 'origin=%' AND i.name ILIKE '%arriv%' AND s.indicator_id NOT IN ('migrant_stock_by_origin', 'refugees_by_origin')
        GROUP BY 1 ORDER BY 2 DESC LIMIT 1""")
    return got[0]["indicator_id"] if got else None


def _by_series(q: Rows, indicator: str, entity: str, direction: str, year: int | None) -> tuple[list[int], int | None, dict[str, float]]:
    """{partner: value} for one series with origin= breakdowns, and the years it has."""
    where = "entity_id = ?" if direction == "in" else "breakdown = ?"
    key = entity if direction == "in" else f"origin={entity}"
    base = f"""FROM series WHERE indicator_id = ? AND {where} AND breakdown LIKE 'origin=%' AND variant = 'central' AND isfinite(value)"""
    years = [r["y"] for r in _safe(q, f"SELECT DISTINCT year(period_start) AS y {base} ORDER BY 1", [indicator, key])]
    if not years:
        return [], None, {}
    y = year if year in years else years[-1]
    got = _safe(q, f"""SELECT entity_id, substr(breakdown, 8) AS origin, max(value) AS v {base} AND year(period_start) = ?
        GROUP BY 1, 2""", [indicator, key, y])
    out: dict[str, float] = {}
    for r in got:
        p = r["origin"] if direction == "in" else r["entity_id"]
        if p and p != entity:
            out[p] = out.get(p, 0.0) + float(r["v"])
    return years, y, out


def _power(q: Rows, entity: str, direction: str, year: int | None) -> tuple[list[int], int | None, dict[str, float]]:
    ind = "elec_imports_gwh" if direction == "in" else "elec_exports_gwh"
    return _by_series(q, ind, entity, "in", year)  # the country's own imports (exports) by partner


def _arms(q: Rows, entity: str, direction: str, year: int | None) -> tuple[list[int], int | None, dict[str, float]]:
    me, other = ("recipient", "supplier") if direction == "in" else ("supplier", "recipient")
    span = _safe(q, f"""SELECT min(coalesce(delivered_from, ordered)) AS a, max(coalesce(delivered_to, ordered)) AS b
        FROM arms_deals WHERE {me} = ?""", [entity])
    if not span or span[0]["a"] is None:
        return [], None, {}
    years = list(range(int(span[0]["a"]) + ARMS_YEARS - 1, int(span[0]["b"]) + 1)) or [int(span[0]["b"])]
    y = year if year in years else years[-1]
    # each deal's value spread evenly over its delivery years, counting the years inside the window
    got = _safe(q, f"""SELECT {other} AS p, sum(coalesce(tiv, 0) * (least(coalesce(delivered_to, ordered), ?) - greatest(coalesce(delivered_from, ordered), ?) + 1)
            / (coalesce(delivered_to, ordered) - coalesce(delivered_from, ordered) + 1)) AS v
        FROM arms_deals WHERE {me} = ? AND coalesce(delivered_to, ordered) >= ? AND coalesce(delivered_from, ordered) <= ?
        GROUP BY 1""", [y, y - ARMS_YEARS + 1, entity, y - ARMS_YEARS + 1, y])
    return years, y, {r["p"]: float(r["v"]) for r in got if r["p"] and r["p"] != entity and r["v"]}


def _goods(q: Rows, entity: str, direction: str, year: int | None) -> tuple[list[int], int | None, dict[str, float]]:
    base = """FROM series WHERE entity_id = ? AND indicator_id LIKE ? AND breakdown LIKE 'partner=%' AND freq = 'A'
        AND variant = 'central' AND isfinite(value)"""
    args = [entity, "tgm\\_%" if direction == "in" else "tgx\\_%"]
    base = base.replace("LIKE ?", "LIKE ? ESCAPE '\\'")
    years = [r["y"] for r in _safe(q, f"SELECT DISTINCT year(period_start) AS y {base} ORDER BY 1", args)]
    if not years:
        return [], None, {}
    y = year if year in years else years[-1]
    got = _safe(q, f"SELECT substr(breakdown, 9) AS p, sum(value) AS v {base} AND year(period_start) = ? GROUP BY 1", [*args, y])
    return years, y, {r["p"]: float(r["v"]) for r in got if r["p"] and r["p"] != entity and r["v"]}


def _nz_trade(q: Rows, entity: str, direction: str, year: int | None) -> tuple[list[int], int | None, dict[str, float]]:
    if entity != "NZL":
        return [], None, {}
    base = """FROM port_goods WHERE direction = ? AND coalesce(partner_id, '') <> '' AND goods = 'TOTAL'
        AND freq IN ('M', 'Q') AND isfinite(value)"""
    d = "in" if direction == "in" else "out"
    years = [r["y"] for r in _safe(q, f"SELECT DISTINCT year(period) AS y {base} ORDER BY 1", [d])]
    if not years:
        return [], None, {}
    y = year if year in years else years[-1]
    got = _safe(q, f"SELECT partner_id AS p, sum(value) AS v {base} AND year(period) = ? GROUP BY 1", [d, y])
    return years, y, {r["p"]: float(r["v"]) for r in got if r["p"] != "NZL"}


def _sanctions(q: Rows, entity: str, direction: str, year: int | None) -> tuple[list[int], int | None, dict[str, float]]:
    if direction == "in":
        got = _safe(q, "SELECT authority AS p, sum(listed) AS v FROM sanction_counts WHERE target = ? GROUP BY 1", [entity])
    else:
        got = _safe(q, "SELECT target AS p, sum(listed) AS v FROM sanction_counts WHERE authority = ? GROUP BY 1", [entity])
    out = {r["p"]: float(r["v"]) for r in got if r["p"] and len(r["p"]) == 3 and r["p"].isupper() and r["p"] != entity and r["v"]}
    return ([], None, out)


def values(q: Rows, kind: str, entity: str, direction: str, year: int | None = None) -> tuple[list[int], int | None, dict[str, float]]:
    """The years there are, the year used, and {partner country: value}."""
    if kind in SERIES:
        return _by_series(q, SERIES[kind], entity, direction, year)
    if kind == "tourists":
        ind = _tourist_indicator(q)
        return _by_series(q, ind, entity, direction, year) if ind else ([], None, {})
    if kind == "power":
        return _power(q, entity, direction, year)
    if kind == "arms":
        return _arms(q, entity, direction, year)
    if kind == "goods":
        return _goods(q, entity, direction, year)
    if kind == "nz_trade":
        return _nz_trade(q, entity, direction, year)
    if kind == "sanctions":
        return _sanctions(q, entity, direction, year)
    raise ValueError(f"kind is one of {', '.join(KINDS)}")


# ----------------------------------------------------------------------------- where to draw
_points: dict[str, tuple[float, float]] = {}


def points(q: Rows, ids: list[str]) -> dict[str, tuple[float, float]]:
    """(lon, lat) to draw each country at: its capital, else a point inside the map's own shape of it."""
    want = [i for i in ids if i not in _points]
    if want:
        for r in _safe(q, """SELECT country_id AS e, any_value(lon) AS lon, any_value(lat) AS lat FROM cities
                WHERE capital = 'national' AND country_id IN (SELECT unnest(?)) GROUP BY 1""", [want]):
            if r["lon"] is not None:
                _points[r["e"]] = (float(r["lon"]), float(r["lat"]))
        from worldmodel_api.grid import CAPITALS
        for e in want:
            if e not in _points and e in CAPITALS:
                _points[e] = CAPITALS[e]
        missing = [e for e in want if e not in _points]
        if missing:
            from worldmodel_api import hazards
            polys, codes = hazards.country_shapes()
            for p, code in zip(polys, codes):
                if code in missing and code not in _points:
                    big = max(getattr(p, "geoms", [p]), key=lambda g: g.area)
                    pt = big.representative_point()
                    _points[code] = (round(pt.x, 3), round(pt.y, 3))
    return {i: _points[i] for i in ids if i in _points}


def flows(q: Rows, kind: str, entity: str, direction: str = "in", year: int | None = None, top: int = 15) -> dict:
    """One country's flows of one kind: the top partners with a point each, the total, and the years there are."""
    if kind not in KINDS:
        raise ValueError(f"kind is one of {', '.join(KINDS)}")
    if direction not in ("in", "out"):
        raise ValueError("direction is in or out")
    years, y, vals = values(q, kind, entity, direction, year)
    ranked = sorted(vals.items(), key=lambda kv: -kv[1])
    top = max(1, min(TOP_MAX, top))
    pick = ranked[:top]
    ids = [entity] + [p for p, _ in pick]
    pts = points(q, ids)
    names = {r["entity_id"]: r["n"] for r in _safe(q, """SELECT entity_id, coalesce(short_name, name) AS n FROM entities
        WHERE entity_id IN (SELECT unnest(?))""", [ids])}
    total = sum(vals.values())
    k = KINDS[kind]
    return {
        "kind": kind, "entity": entity, "name": names.get(entity, entity), "direction": direction, "year": y, "years": years,
        "title": k[direction], "unit": k["unit"], "source": k["source"], "total": total, "partners": len(vals),
        "at": pts.get(entity),
        "items": [{"entity_id": p, "name": names.get(p, p), "value": v, "share": v / total if total else None,
                   "at": pts.get(p)} for p, v in pick],
    }


def card(q: Rows, entity: str, n: int = 5) -> list[dict]:
    """The country page's Flows card: for each kind with figures, the top few in and out."""
    out = []
    for kind in KINDS:
        if kind == "nz_trade" and entity != "NZL":
            continue
        row: dict = {"kind": kind, "name": KINDS[kind]["name"], "unit": KINDS[kind]["unit"]}
        for d in ("in", "out"):
            _, y, vals = values(q, kind, entity, d)
            if vals:
                row[d] = {"year": y, "total": sum(vals.values()), "top": sorted(vals.items(), key=lambda kv: -kv[1])[:n]}
        if "in" in row or "out" in row:
            out.append(row)
    ids = sorted({p for r in out for d in ("in", "out") if d in r for p, _ in r[d]["top"]})
    names = {r["entity_id"]: r["n"] for r in _safe(q, """SELECT entity_id, coalesce(short_name, name) AS n FROM entities
        WHERE entity_id IN (SELECT unnest(?))""", [ids])}
    for r in out:
        for d in ("in", "out"):
            if d in r:
                r[d]["top"] = [{"entity_id": p, "name": names.get(p, p), "value": v} for p, v in r[d]["top"]]
    return out
