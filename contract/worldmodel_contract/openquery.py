"""The query builder's query: what it lists, where, which filters, totals and columns.

A query is a small JSON object (the "spec") that the Query page builds from chips and keeps in
its address and in saved queries. Nothing typed by a person reaches SQL: the spec names fields
from fixed lists (an indicator id, a map layer, a column of the item), and `clean` refuses
anything else. The API (worldmodel_api.openquery) runs it; `value_sql` here is the SQL every
reader uses for "one figure per country".

    {"list": "layer:power_plants",                 countries | regions | cities | years | events | layer:<id>
     "level": "",                                  regions only: state, county or region
     "in": ["NZL", "AUS", "GBR"], "not_in": [],    countries and groups (a group: its members)
     "former": false,                              true: former countries (USSR...) count too
     "area": {"kind": "circle", "lon": 174.76, "lat": -36.85, "km": 150, "label": "Auckland"},
     "where": [{"field": {"f": "size"}, "op": ">=", "value": 500},
               {"any": [{"field": {"f": "category"}, "op": "in", "value": ["Gas", "Coal"]}]},
               {"field": {"f": "ind:elec_access"}, "op": "<", "value": 90}],
     "near": {"layer": "volcanoes", "category": [], "km": 30},
     "group": ["country", "category"], "totals": ["count", "sum:size"],
     "worked": [{"name": "MW per million people", "a": "sum:size", "b": "ind:pop_total", "scale": 1e6}],
     "show": [{"f": "name"}, {"f": "prop:owner"}], "sort": {"by": "size", "desc": true},
     "money": {"currency": "USD", "prices": "each"},
     "span": {"from": 1990, "to": 2025}}             years and events: only these years

"years" lists one row per year for each place in "in" (a country, group or region, as it is: a
group is not split into members), so filters ask "which years did NZ inflation pass 5%". Its
indicator fields are that year's figure (chg:N: the change from N years before), and
event:<kind> counts that place's events of the kind going on in the year (an election, a
recession). "events" lists dated events (elections, leaders' terms, wars, coups, disasters...):
category is the kind of event, year the year it began, prop:subkind / deaths / place / detail /
end its own facts, and ind: fields the figures of its country.

Fields ("f"): name, country, size, category, prop:<key> (an item's own figure), lat, lon,
population, capital, admin1 (cities), level, parent (regions), distance (from a circle's
centre), near (the nearest item of the "near" layer), city:<indicator> (a city figure),
ind:<indicator> (a country's or region's figure; for items and cities, the figure of the
country they are in). An indicator field has a year: latest (each its own latest), within:N
(latest, but no older than N years before the newest), y:YYYY (that year), chg:N (change over
the last N years: percent, or points for a percentage).
"""

from __future__ import annotations

import re

SPEC_VERSION = 1
MAX_ROWS = 5000          # rows shown; the CSV has them all
MAX_CONDITIONS = 24
MAX_LIST = 400           # countries in "in"/"not_in", categories in one "in" filter...
SUBJECTS = ("countries", "regions", "cities", "years", "events")
MAX_YEAR_PLACES = 12     # places in a "years" list
REGION_LEVELS = ("", "state", "county", "region")
OPS = (">", ">=", "<", "<=", "=", "!=", "between", "in", "has", "known", "top", "bottom", "top_pct", "bottom_pct")
TOTALS = ("count", "sum", "mean", "median", "min", "max")
CURRENCIES = ("USD", "NZD")
PRICES = ("each", "today")
GROUP_KEYS_COUNTRIES = ("continent", "subregion", "income_group")
OLD_YEARS = 3            # data older than this many years gets an "Old data" note

_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
_FIELD = re.compile(r"^(name|country|size|category|lat|lon|population|capital|admin1|level|parent|distance|near|year|"
                    r"prop:[A-Za-z0-9_]{1,40}|ind:[a-z0-9_]{1,80}|city:[a-z0-9_]{1,80}|event:[a-z_]{1,40})$")
_YEAR = re.compile(r"^(latest|within:\d{1,2}|y:\d{4}|chg:\d{1,2})$")


class SpecError(ValueError):
    """A query that can't run, with what to change."""


def _ids(v, what: str) -> list[str]:
    if v in (None, ""):
        return []
    if isinstance(v, str):
        v = [x for x in v.split(",") if x]
    if not isinstance(v, list) or len(v) > MAX_LIST:
        raise SpecError(f"{what} must be a list of at most {MAX_LIST} ids")
    out = []
    for x in v:
        x = str(x).strip()
        if not _ID.match(x):
            raise SpecError(f"{what}: {x[:40]!r} is not an id")
        if x not in out:
            out.append(x)
    return out


def _num(v, what: str) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise SpecError(f"{what} must be a number") from None
    if f != f or f in (float("inf"), float("-inf")):
        raise SpecError(f"{what} must be a number")
    return f


def clean_field(f) -> dict:
    """{"f": ..., "year": ..., "source": ...}, with year only on indicator fields."""
    if isinstance(f, str):
        f = parse_key(f)
    if not isinstance(f, dict) or not isinstance(f.get("f"), str) or not _FIELD.match(f["f"]):
        raise SpecError(f"unknown field {str((f or {}).get('f') if isinstance(f, dict) else f)[:60]!r}")
    out = {"f": f["f"]}
    if f["f"].startswith(("ind:", "city:")):
        year = str(f.get("year") or "latest")
        if not _YEAR.match(year):
            raise SpecError(f"year {year!r}: use latest, within:N, y:YYYY or chg:N")
        out["year"] = year
        if f.get("source"):
            out["source"] = _ids([f["source"]], "source")[0]
    return out


def key(f: dict) -> str:
    """A field's name in rows and sort: ind:gdp_usd, ind:gdp_usd@y:2022, ind:gdp_usd~imf_weo."""
    k = f["f"]
    if f.get("year", "latest") != "latest":
        k += "@" + f["year"]
    if f.get("source"):
        k += "~" + f["source"]
    return k


def parse_key(k: str) -> dict:
    """The field behind a key (the reverse of `key`)."""
    out: dict = {}
    if "~" in k:
        k, out["source"] = k.split("~", 1)
    if "@" in k:
        k, out["year"] = k.split("@", 1)
    out["f"] = k
    return out


def _cond(c, depth: int = 0) -> dict:
    if not isinstance(c, dict):
        raise SpecError("each filter must be an object")
    if "any" in c:
        if depth or not isinstance(c["any"], list) or not 1 <= len(c["any"]) <= 8:
            raise SpecError("an 'or' group holds 1 to 8 filters (and no group inside a group)")
        return {"any": [_cond(x, 1) for x in c["any"]]}
    op = str(c.get("op") or "")
    if op not in OPS:
        raise SpecError(f"unknown comparison {op[:20]!r}")
    out: dict = {"field": clean_field(c.get("field")), "op": op}
    v = c.get("value")
    if op == "in":
        vals = v if isinstance(v, list) else [v]
        if not vals or len(vals) > MAX_LIST:
            raise SpecError("'is one of' needs 1 to 400 values")
        out["value"] = [str(x)[:120] for x in vals]
    elif op == "has":
        out["value"] = str(v or "")[:120]
    elif op == "known":
        pass
    elif op in ("top", "bottom"):
        out["value"] = max(1, min(10000, int(_num(v, "top N"))))
    elif op in ("top_pct", "bottom_pct"):
        out["value"] = max(0.1, min(100.0, _num(v, "top %")))
    elif op in ("=", "!=") and isinstance(v, str) and not re.fullmatch(r"-?[\d.]+(e-?\d+)?", v.strip()):
        out["value"] = v[:120]
    elif c.get("vs"):
        vs = c["vs"]
        kind = next((k for k in ("avg", "median", "entity") if isinstance(vs, dict) and vs.get(k)), None)
        if kind is None:
            raise SpecError("compare with {'avg': group}, {'median': group} or {'entity': country}")
        out["vs"] = {kind: _ids([vs[kind]], "compared with")[0]}
        if vs.get("times") not in (None, ""):
            out["vs"]["times"] = _num(vs["times"], "times")
    else:
        out["value"] = _num(v, "value")
        if op == "between":
            out["value2"] = _num(c.get("value2"), "second value")
            if out["value2"] < out["value"]:
                out["value"], out["value2"] = out["value2"], out["value"]
    if c.get("not"):
        out["not"] = True
    return out


def _area(a) -> dict | None:
    if not a:
        return None
    if not isinstance(a, dict):
        raise SpecError("area must be an object")
    kind = a.get("kind")
    label = str(a.get("label") or "")[:80]
    if kind == "circle":
        lon, lat, km = _num(a.get("lon"), "longitude"), _num(a.get("lat"), "latitude"), _num(a.get("km"), "radius")
        if not -90 <= lat <= 90 or not 0 < km <= 5000:
            raise SpecError("a circle needs a latitude between -90 and 90 and a radius of up to 5,000 km")
        return {"kind": "circle", "lon": ((lon + 180) % 360) - 180, "lat": lat, "km": km, "label": label}
    if kind == "box":
        w, s, e, n = (_num(a.get(k), k) for k in ("w", "s", "e", "n"))
        if not -90 <= s < n <= 90:
            raise SpecError("a box needs its south edge below its north edge")
        return {"kind": "box", "w": w, "s": s, "e": e, "n": n, "label": label}
    if kind == "shape":
        pts = a.get("points")
        if not isinstance(pts, list) or not 3 <= len(pts) <= 500:
            raise SpecError("a drawn shape needs 3 to 500 points")
        out = []
        for p in pts:
            if not isinstance(p, (list, tuple)) or len(p) != 2:
                raise SpecError("each point of a shape is [longitude, latitude]")
            out.append([round(_num(p[0], "longitude"), 5), round(_num(p[1], "latitude"), 5)])
        return {"kind": "shape", "points": out, "label": label}
    raise SpecError("an area is a circle, a box or a shape")


def _total(t: str) -> str:
    t = str(t)
    if t == "count":
        return t
    how, _, f = t.partition(":")
    if how not in TOTALS or how == "count":
        raise SpecError(f"unknown total {t[:40]!r}")
    return f"{how}:{key(clean_field(f))}"


def clean(spec) -> dict:
    """The query checked and in its one normal form; SpecError says what is wrong."""
    if not isinstance(spec, dict):
        raise SpecError("the query must be an object")
    subject = str(spec.get("list") or "countries")
    if subject not in SUBJECTS and not re.fullmatch(r"layer:[a-z0-9_]{1,40}", subject):
        raise SpecError(f"can't list {subject[:40]!r}")
    level = str(spec.get("level") or "")
    if level not in REGION_LEVELS:
        raise SpecError(f"unknown kind of region {level!r}")
    where = spec.get("where") or []
    if not isinstance(where, list) or len(where) > MAX_CONDITIONS:
        raise SpecError(f"at most {MAX_CONDITIONS} filters")
    near = spec.get("near")
    if near:
        if not isinstance(near, dict) or not re.fullmatch(r"[a-z0-9_]{1,40}", str(near.get("layer") or "")):
            raise SpecError("'near' needs a map layer")
        km = _num(near.get("km", 10), "distance")
        if not 0 < km <= 2000:
            raise SpecError("'near' works up to 2,000 km")
        near = {"layer": near["layer"], "category": [str(x)[:80] for x in (near.get("category") or [])][:20], "km": km,
                "label": str(near.get("label") or "")[:80]}
    group = spec.get("group") or []
    if not isinstance(group, list) or len(group) > 2:
        raise SpecError("group by at most two things")
    for g in group:
        if g not in ("country", "category", "parent", *GROUP_KEYS_COUNTRIES) and not re.fullmatch(r"prop:[A-Za-z0-9_]{1,40}", str(g)):
            raise SpecError(f"can't group by {str(g)[:40]!r}")
    totals = [_total(t) for t in (spec.get("totals") or [])][:8]
    if group and not totals:
        totals = ["count"]
    worked = []
    for w in (spec.get("worked") or [])[:6]:
        if not isinstance(w, dict) or not w.get("a") or not w.get("b"):
            raise SpecError("a worked-out figure needs two figures to divide")
        part = lambda x: _total(x) if str(x).split(":")[0] in TOTALS else key(clean_field(x))  # noqa: E731
        worked.append({"name": str(w.get("name") or "Worked out")[:60], "a": part(w["a"]), "b": part(w["b"]),
                       "scale": _num(w.get("scale", 1), "scale")})
    sort = spec.get("sort") or {}
    if sort and (not isinstance(sort, dict) or not isinstance(sort.get("by"), str) or len(sort["by"]) > 120):
        raise SpecError("sort needs a column")
    money = spec.get("money") or {}
    currency = money.get("currency", "USD") if isinstance(money, dict) else "USD"
    prices = money.get("prices", "each") if isinstance(money, dict) else "each"
    if currency not in CURRENCIES or prices not in PRICES:
        raise SpecError("money is shown in USD or NZD, at each year's prices or today's")
    limit = int(_num(spec.get("limit", MAX_ROWS), "limit"))
    span = spec.get("span") or None
    if span:
        if not isinstance(span, dict):
            raise SpecError("span is {from, to}")
        lo = int(_num(span.get("from", 1000), "first year")) if span.get("from") not in (None, "") else None
        hi = int(_num(span.get("to", 2200), "last year")) if span.get("to") not in (None, "") else None
        if (lo is not None and not 1000 <= lo <= 2200) or (hi is not None and not 1000 <= hi <= 2200):
            raise SpecError("years run from 1000 to 2200")
        if lo is not None and hi is not None and hi < lo:
            lo, hi = hi, lo
        span = {"from": lo, "to": hi} if lo is not None or hi is not None else None
    return {
        "v": SPEC_VERSION, "list": subject, "level": level,
        "in": _ids(spec.get("in"), "in"), "not_in": _ids(spec.get("not_in"), "not in"),
        "former": bool(spec.get("former")), "area": _area(spec.get("area")),
        "where": [_cond(c) for c in where], "near": near or None, "group": list(group), "totals": totals,
        "worked": worked, "show": [clean_field(f) for f in (spec.get("show") or [])][:24],
        "sort": {"by": sort["by"], "desc": bool(sort.get("desc", True))} if sort else None,
        "money": {"currency": currency, "prices": prices},
        "limit": max(1, min(MAX_ROWS, limit)),
        "span": span,
    }


def fields(spec: dict) -> list[dict]:
    """Every field the query reads, once each: filters, columns, sorting, totals, worked-out figures."""
    out: dict[str, dict] = {}

    def add(f: dict) -> None:
        out.setdefault(key(f), f)

    for c in spec["where"]:
        for x in c.get("any", [c]):
            add(x["field"])
    for f in spec["show"]:
        add(f)
    for t in spec["totals"]:
        if t != "count":
            add(parse_key(t.split(":", 1)[1]))
    for w in spec["worked"]:
        for part in (w["a"], w["b"]):
            if part != "count":
                add(parse_key(part.split(":", 1)[1] if part.split(":")[0] in TOTALS else part))
    for g in spec["group"]:
        if g.startswith("prop:"):
            add({"f": g})
    return list(out.values())


# ----------------------------------------------------------------------------- SQL
def value_sql(indicator_id: str, year: str = "latest", source_id: str | None = None,
              table: str = "series", entity_col: str = "entity_id") -> tuple[str, list]:
    """One figure for every entity (or city, with table city_series and entity_col city_id):
    rows of id, value, year, and for chg:N also base (the value N years before) and base_year.
    Published estimates only (no projections), central variant, no breakdowns; the indicator's
    first-ranked source unless one is named. Yearly figures win over monthly ones of the same year."""
    city = table == "city_series"
    params: list = [indicator_id]
    if city:
        src = ""
        extra = ""
    else:
        if source_id:
            src = "AND source_id = ?"
            params.append(source_id)
        else:
            src = ("AND source_id = (SELECT source_id FROM indicator_sources WHERE indicator_id = ? ORDER BY rank LIMIT 1)")
            params.append(indicator_id)
        extra = "AND breakdown = '' AND variant = 'central'"
    freq = "true" if city else "freq = 'A'"
    base = (f"SELECT {entity_col} AS id, year(period_start) AS y, value, {freq} AS annual, period_start FROM {table} "
            f"WHERE indicator_id = ? {src} {extra} AND status = 'E' AND value IS NOT NULL")
    one = "QUALIFY row_number() OVER (PARTITION BY id, y ORDER BY annual DESC, period_start DESC) = 1"
    kind, _, arg = year.partition(":")
    if kind == "y":
        sql = f"SELECT id, value, y AS year FROM ({base}) WHERE y = ? {one}"
        return sql, [*params, int(arg)]
    yearly = f"SELECT id, y, value FROM ({base}) {one}"
    if kind == "within":
        sql = (f"WITH v AS ({yearly}) SELECT id, arg_max(value, y) AS value, max(y) AS year FROM v "
               f"WHERE y >= (SELECT max(y) FROM v) - ? GROUP BY id")
        return sql, [*params, int(arg)]
    if kind == "chg":
        sql = (f"WITH v AS ({yearly}), last AS (SELECT id, arg_max(value, y) AS value, max(y) AS year FROM v GROUP BY id) "
               f"SELECT l.id, l.value, l.year, b.value AS base, b.y AS base_year FROM last l "
               f"JOIN v b ON b.id = l.id AND b.y = l.year - ?")
        return sql, [*params, int(arg)]
    sql = f"WITH v AS ({yearly}) SELECT id, arg_max(value, y) AS value, max(y) AS year FROM v GROUP BY id"
    return sql, params


def yearly_sql(indicator_id: str, source_id: str | None = None) -> tuple[str, list]:
    """Every year's figure for every entity: rows of id, year, value (the rules of `value_sql`)."""
    params: list = [indicator_id]
    if source_id:
        src = "AND source_id = ?"
        params.append(source_id)
    else:
        src = "AND source_id = (SELECT source_id FROM indicator_sources WHERE indicator_id = ? ORDER BY rank LIMIT 1)"
        params.append(indicator_id)
    sql = (f"SELECT entity_id AS id, year(period_start) AS year, value FROM series WHERE indicator_id = ? {src} "
           f"AND breakdown = '' AND variant = 'central' AND status = 'E' AND value IS NOT NULL "
           f"QUALIFY row_number() OVER (PARTITION BY entity_id, year(period_start) ORDER BY freq = 'A' DESC, period_start DESC) = 1")
    return sql, params


def is_money(unit: str | None, name: str | None = "") -> bool:
    """A figure in US dollars at market rates (not PPP, not a rate or share), which can show in NZ dollars."""
    u, n = (unit or "").lower(), (name or "").lower()
    if not ("us$" in u or "us dollar" in u) or "lcu" in u or "%" in u or "per us$" in u:
        return False
    return "ppp" not in n and "purchasing power" not in n and "international" not in u
