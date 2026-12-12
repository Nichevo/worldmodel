"""Big oil and gas fields (Sectors > Fields, the oil and gas sector pages, a country's Biggest
fields card), how long fields take from discovery to first oil, how fast they run down after their
peak, GEM steel and cement plants, and the fuller map card of a big mine or field.

The fields are the build's merged 'big_fields' map layer (worldmodel_data/fields.py). Output is in
thousand barrels of oil equivalent a day (kboe/d); a field's share of its country's or the world's
oil or gas is its oil (or gas) over the country's (or world's) oil (gas) output in the same year,
both counted in TWh (OWID's energy figures)."""

from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta

from worldmodel_contract import fields as spec
from worldmodel_contract import mines as mine_spec
from worldmodel_contract.geo import km as _km

from worldmodel_api.sectors import _layer_features, _names, _yearly

Q = Callable[..., list[dict]]
OIL_IND, GAS_IND = "oil_production", "gas_production"   # OWID, TWh a year
TWH_PER_KBD_OIL = 365 * 1000 * spec.GJ_PER_BOE / 3.6e6     # a thousand barrels a day for a year, in TWh
COMMONS = "https://commons.wikimedia.org/wiki/Special:FilePath/{f}?width={w}"
COMMONS_PAGE = "https://commons.wikimedia.org/wiki/File:{f}"
PEAK_MIN_KBD = 20        # fields smaller than this at their peak are left out of the run-down curves
DECLINE_YEARS = 25


def _json(v, default):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return default
    return v if v is not None else default


def _props(q: Q, layer: str) -> list[dict]:
    out = []
    for f in _layer_features(q, layer):
        p = dict(f.get("properties") or {})
        c = (f.get("geometry") or {}).get("coordinates") or [None, None]
        p["lon"], p["lat"] = c[0], c[1]
        for k in ("series", "outlook"):
            p[k] = _json(p.get(k), [])
        out.append(p)
    return out


def _twh(oil_kbd: float | None, gas_mcmd: float | None) -> tuple[float | None, float | None]:
    return (oil_kbd * TWH_PER_KBD_OIL if oil_kbd else None, gas_mcmd * 365 / 1000 * spec.TWH_PER_BCM if gas_mcmd else None)


def _national(q: Q) -> tuple[dict[str, dict[str, dict[int, float]]], dict[str, dict[int, float]]]:
    """({indicator: {country: {year: TWh}}}, {indicator: {year: world TWh}})."""
    try:
        got = _yearly(q, [OIL_IND, GAS_IND])
        world_rows = q("""SELECT indicator_id AS i, year(period_start) AS y, max(value) AS v FROM series
                          WHERE indicator_id IN (?, ?) AND entity_id = 'world' AND breakdown = '' AND variant = 'central'
                            AND freq = 'A' AND value > 0 GROUP BY 1, 2""", [OIL_IND, GAS_IND])
    except Exception:  # noqa: BLE001 - no warehouse yet
        return {}, {}
    by: dict = defaultdict(lambda: defaultdict(dict))
    summed: dict = defaultdict(lambda: defaultdict(float))
    for r in got:
        if r["v"] and r["v"] > 0:
            by[r["ind"]][r["e"]][r["y"]] = r["v"]
            summed[r["ind"]][r["y"]] += r["v"]
    world: dict = defaultdict(dict)
    for i, ys in summed.items():
        for y, v in ys.items():
            world[i][y] = v
    for r in world_rows:
        world[r["i"]][r["y"]] = max(r["v"], world[r["i"]].get(r["y"]) or 0)
    return by, world


def _near_year(d: dict[int, float], y: int | None) -> tuple[int, float] | None:
    """The value for year y, or the nearest year within three (OWID lags a year or two)."""
    if not d or not y:
        return None
    best = min(d, key=lambda k: (abs(k - y), -k))
    return (best, d[best]) if abs(best - y) <= 3 else None


def _shares(p: dict, national, world) -> dict:
    """Shares of the country's and the world's oil and gas output, in %."""
    out: dict = {}
    oil, gas = _twh(p.get("oil_kbd"), p.get("gas_mcmd"))
    for key, v, ind in (("oil", oil, OIL_IND), ("gas", gas, GAS_IND)):
        if not v:
            continue
        c = _near_year(national.get(ind, {}).get(p.get("country") or "", {}), p.get("year"))
        w = _near_year(world.get(ind, {}), p.get("year"))
        if c and c[1] > 0 and v <= c[1] * 1.2:
            out[f"{key}_country"] = round(min(100.0, 100 * v / c[1]), 1)
        if w and w[1] > 0:
            out[f"{key}_world"] = round(100 * v / w[1], 2)
        if c or w:
            out[f"{key}_year"] = (c or w)[0]
    return out


def _row(p: dict, names: dict[str, str], shares: dict | None = None) -> dict:
    this_year = date.today().year
    return {"id": p.get("id"), "name": p.get("name"), "country": p.get("country"),
            "country_name": names.get(p.get("country") or "", p.get("country")), "kind": p.get("kind"),
            "kind_name": spec.KINDS.get(p.get("kind") or "", {}).get("name"), "status": p.get("status"), "setting": p.get("setting"),
            "operator": p.get("operator"), "owners": p.get("owners"), "found": p.get("found"), "fid": p.get("fid"),
            "first": p.get("first"), "shut": p.get("shut"), "oil_kbd": p.get("oil_kbd"), "gas_mcmd": p.get("gas_mcmd"),
            "boe_kbd": p.get("boe_kbd"), "year": p.get("year"), "forecast": bool(p.get("forecast")),
            "reserves_mboe": p.get("reserves_mboe"), "reserves_year": p.get("reserves_year"), "years_left": p.get("years_left"),
            "rank": p.get("rank"), "series": p.get("series") or [], "outlook": p.get("outlook") or [], "basin": bool(p.get("basin")),
            "note": p.get("note"), "found_by": p.get("found_by"), "wiki": p.get("wiki"), "page": p.get("page"),
            "grades": [g for g in str(p.get("grades") or "").split(",") if g], "lon": p.get("lon"), "lat": p.get("lat"),
            "stale": bool(p.get("year") and this_year - p["year"] > 3), **(shares or {})}


def kinds_list() -> list[dict]:
    return [{"id": k, **v} for k, v in spec.KINDS.items()]


def fields(q: Q, kind: str | None = None, country: str | None = None, status: str | None = None, text: str | None = None,
           sort: str = "output", limit: int = 200) -> dict:
    """Fields (oil, gas or both), biggest first; with counts by kind and the countries in the list."""
    names = _names(q)
    every = _props(q, spec.LAYER_ID)
    counts: dict[str, int] = defaultdict(int)
    for p in every:
        counts[p.get("kind") or "both"] += 1
    want = spec.SECTOR_KINDS.get(kind or "", (kind,) if kind else None)
    pick = [p for p in every if (not want or p.get("kind") in want)
            and (not country or p.get("country") == country)
            and (not status or (p.get("status") or "producing") == status)
            and (not text or text.lower() in f"{p.get('name')} {p.get('operator')} {p.get('owners')}".lower())]
    national, world = _national(q)
    rows = [_row(p, names, _shares(p, national, world)) for p in pick]
    keys = {"output": lambda r: (r["boe_kbd"] is None, -(r["boe_kbd"] or 0), -(r["reserves_mboe"] or 0)),
            "reserves": lambda r: (r["reserves_mboe"] is None, -(r["reserves_mboe"] or 0)),
            "found": lambda r: (r["found"] is None, r["found"] or 0), "name": lambda r: str(r["name"] or "").lower()}
    rows.sort(key=keys.get(sort, keys["output"]))
    in_list = sorted({r["country"] for r in rows if r["country"]})
    return {"total": len(rows), "rows": rows[:limit], "counts": dict(counts), "kinds": kinds_list(),
            "countries": [{"entity_id": c, "name": names.get(c, c)} for c in in_list], "stored": len(every),
            "sources": [s["short"] for s in spec.SOURCES.values()]}


def _median(xs: list[float]) -> float | None:
    return round(statistics.median(xs), 1) if xs else None


def lead_times(q: Q) -> dict:
    """Years from discovery to the go-ahead (FID) and to first output, from the fields with those
    years: by setting (onshore, offshore, deep water), by decade found, and the fields still waiting."""
    names = _names(q)
    every = _props(q, spec.LAYER_ID)
    this_year = date.today().year
    with_years = [p for p in every if p.get("found") and p.get("first") and p["first"] >= p["found"] and not p.get("basin")]

    def group(ps: list[dict]) -> dict:
        tf = [p["first"] - p["found"] for p in ps]
        fid = [p["fid"] - p["found"] for p in ps if p.get("fid") and p["fid"] >= p["found"] and p["fid"] <= p["first"]]
        build = [p["first"] - p["fid"] for p in ps if p.get("fid") and p["fid"] >= p["found"] and p["fid"] <= p["first"]]
        return {"n": len(ps), "to_first": _median(tf), "to_fid": _median(fid), "fid_to_first": _median(build), "n_fid": len(fid),
                "q1": round(statistics.quantiles(tf, n=4)[0], 1) if len(tf) >= 4 else None,
                "q3": round(statistics.quantiles(tf, n=4)[2], 1) if len(tf) >= 4 else None}

    by_setting = []
    for s in spec.SETTINGS:
        ps = [p for p in with_years if p.get("setting") == s]
        if ps:
            by_setting.append({"setting": s, "name": s.capitalize(), **group(ps)})
    by_decade = []
    decades: dict[int, list[dict]] = defaultdict(list)
    for p in with_years:
        decades[p["found"] // 10 * 10].append(p)
    for d in sorted(decades):
        if d >= 1900 and len(decades[d]) >= 3:
            by_decade.append({"decade": d, **group(decades[d])})
    by_kind = [{"kind": k, "name": spec.KINDS[k]["name"], **group([p for p in with_years if p.get("kind") == k])}
               for k in spec.KINDS if any(p.get("kind") == k for p in with_years)]
    waiting = sorted((p for p in every if p.get("found") and not p.get("first") and p.get("status") in ("found", "being built")),
                     key=lambda p: -(p.get("reserves_mboe") or 0))[:25]
    examples = sorted((p for p in with_years if p.get("boe_kbd") or p.get("reserves_mboe")),
                      key=lambda p: -((p.get("boe_kbd") or 0) * 365 / 1000 + (p.get("reserves_mboe") or 0) / 10))[:30]
    return {"all": group(with_years) if with_years else None, "by_setting": by_setting, "by_decade": by_decade, "by_kind": by_kind,
            "examples": [{**_row(p, names), "to_first": p["first"] - p["found"]} for p in examples],
            "waiting": [{**_row(p, names), "waiting_so_far": this_year - p["found"]} for p in waiting]}


def decline(q: Q, country: str | None = None) -> dict:
    """How fields run down after their peak: each field's output as % of its peak by years since the
    peak, the middle field's curve, and the yearly drop that curve shows. Only fields with yearly
    output (Norway, the UK, some others) that peaked at least three years before their last year."""
    names = _names(q)
    curves = []
    for p in _props(q, spec.LAYER_ID):
        s = [(int(y), float(v)) for y, v in p.get("series") or [] if v is not None]
        if len(s) < 6 or (country and p.get("country") != country):
            continue
        peak_y, peak = max(s, key=lambda x: x[1])
        last_y = s[-1][0]
        if peak < PEAK_MIN_KBD or last_y - peak_y < 3:
            continue
        pts = [[y - peak_y, round(100 * v / peak, 1)] for y, v in s if 0 <= y - peak_y <= DECLINE_YEARS]
        curves.append({"id": p.get("id"), "name": p.get("name"), "country": p.get("country"),
                       "country_name": names.get(p.get("country") or "", p.get("country")), "kind": p.get("kind"),
                       "peak": round(peak, 1), "peak_year": peak_y, "first": p.get("first") or s[0][0], "points": pts})
    by_t: dict[int, list[float]] = defaultdict(list)
    for c in curves:
        for t, v in c["points"]:
            by_t[t].append(v)
    middle = [[t, round(statistics.median(v), 1), len(v)] for t, v in sorted(by_t.items()) if len(v) >= 5]
    drop = None
    if len(middle) >= 6:
        a, b = middle[1][1], middle[min(len(middle) - 1, 10)][1]
        n = middle[min(len(middle) - 1, 10)][0] - middle[1][0]
        if a > 0 and b > 0 and n > 0:
            drop = round(100 * (1 - (b / a) ** (1 / n)), 1)
    curves.sort(key=lambda c: -c["peak"])
    return {"fields": len(curves), "middle": middle, "drop_per_year": drop, "biggest": curves[:12],
            "peak_min": PEAK_MIN_KBD, "countries": sorted({c["country"] for c in curves if c["country"]})}


def outlook(q: Q, country: str = "NZL") -> dict | None:
    """A country's expected output by field from its official outlook (MBIE's for New Zealand)."""
    names = _names(q)
    rows = []
    for p in _props(q, spec.LAYER_ID):
        if p.get("country") == country and p.get("outlook"):
            rows.append({"name": p.get("name"), "kind": p.get("kind"), "points": p["outlook"],
                         "reserves_mboe": p.get("reserves_mboe"), "reserves_year": p.get("reserves_year")})
    if not rows:
        return None
    total: dict[int, float] = defaultdict(float)
    for r in rows:
        for y, v in r["points"]:
            total[int(y)] += v or 0
    rows.sort(key=lambda r: -sum(v or 0 for _, v in r["points"]))
    return {"country": country, "country_name": names.get(country, country), "fields": rows,
            "total": [[y, round(v, 1)] for y, v in sorted(total.items())]}


def plants(q: Q, kind: str, country: str | None = None, status: str | None = None, text: str | None = None, limit: int = 200) -> dict:
    """GEM steel or cement plants, biggest first, with counts by route and by country."""
    info = spec.PLANTS.get(kind)
    if not info:
        return {"total": 0, "rows": [], "stored": 0}
    names = _names(q)
    every = _props(q, info["layer"])
    pick = [p for p in every if (not country or p.get("country") == country)
            and (not status or (p.get("status") or "operating") == status)
            and (not text or text.lower() in f"{p.get('name')} {p.get('owners')}".lower())]
    pick.sort(key=lambda p: (p.get("capacity") is None, -(p.get("capacity") or 0)))
    by_route: dict[str, int] = defaultdict(int)
    by_country: dict[str, float] = defaultdict(float)
    for p in pick:
        by_route[p.get("route") or "other"] += 1
        if p.get("country") and (p.get("status") or "operating") == "operating":
            by_country[p["country"]] += p.get("capacity") or 0
    top = sorted(by_country.items(), key=lambda kv: -kv[1])[:15]
    rows = [{k: p.get(k) for k in ("id", "name", "country", "status", "route", "capacity", "iron", "clinker", "owners", "opened", "wiki", "lat", "lon", "rank")}
            | {"country_name": names.get(p.get("country") or "", p.get("country"))} for p in pick[:limit]]
    return {"kind": kind, "name": info["name"], "unit": info["unit"], "total": len(pick), "stored": len(every), "rows": rows,
            "routes": dict(by_route), "route_words": {k: {"name": v["name"], "colour": v["colour"]} for k, v in spec.STEEL_ROUTES.items()} if kind == "steel" else None,
            "by_country": [{"entity_id": c, "name": names.get(c, c), "capacity": round(v, 2)} for c, v in top]}


def for_sector(q: Q, sector_id: str, top: int = 10) -> dict | None:
    """The sector page's cards: the biggest fields (oil, gas) with lead times and run-down, or the
    biggest plants (steel, cement)."""
    if sector_id in spec.SECTOR_KINDS:
        got = fields(q, kind=sector_id, limit=top)
        if not got["stored"]:
            return {"kind": "fields", "sector": sector_id, "fields": [], "total": 0, "stored": 0}
        lt = lead_times(q)
        return {"kind": "fields", "sector": sector_id, "fields": got["rows"], "total": got["total"], "stored": got["stored"],
                "lead": lt["by_setting"], "all": lt["all"], "decline": {k: v for k, v in decline(q).items() if k != "biggest"}}
    for k, info in spec.PLANTS.items():
        if info["sector"] == sector_id:
            got = plants(q, k, limit=top)
            return {**got, "kind": "plants", "sector": sector_id, "plant": k}
    return None


def country(q: Q, iso3: str, top: int = 8) -> dict | None:
    """A country's biggest oil and gas fields with their share of its output, and its steel and cement plants."""
    got = fields(q, country=iso3, limit=top)
    out: dict = {"country": iso3, "fields": got["rows"], "total": got["total"]}
    listed = [r for r in _props(q, spec.LAYER_ID) if r.get("country") == iso3]
    if listed:
        national, _ = _national(q)
        oil = sum(_twh(p.get("oil_kbd"), None)[0] or 0 for p in listed if p.get("year"))
        gas = sum(_twh(None, p.get("gas_mcmd"))[1] or 0 for p in listed if p.get("year"))
        year = max((p.get("year") or 0 for p in listed), default=0) or None
        c_oil = _near_year(national.get(OIL_IND, {}).get(iso3, {}), year)
        c_gas = _near_year(national.get(GAS_IND, {}).get(iso3, {}), year)
        out["covered"] = {"oil": round(min(100.0, 100 * oil / c_oil[1]), 0) if c_oil and c_oil[1] > 0 and oil else None,
                          "gas": round(min(100.0, 100 * gas / c_gas[1]), 0) if c_gas and c_gas[1] > 0 and gas else None}
    out["outlook"] = outlook(q, iso3)
    out["plants"] = {k: {"count": p["total"], "capacity": round(sum(r.get("capacity") or 0 for r in p["rows"] if (r.get("status") or "operating") == "operating"), 2),
                         "unit": p["unit"], "top": p["rows"][:3]} for k in spec.PLANTS if (p := plants(q, k, country=iso3, limit=500))["total"]}
    if not out["fields"] and not out["plants"]:
        return None
    return out


# ----------------------------------------------------------------------------- the map card of a big mine or field
SITE_LAYERS = {"big_mines", spec.LAYER_ID}


def _find(items: list[dict], lat: float, lon: float, name: str | None) -> dict | None:
    best, best_d = None, 3.0
    for p in items:
        if p.get("lat") is None or p.get("lon") is None:
            continue
        d = _km(lat, lon, p["lat"], p["lon"]) - (1.5 if name and p.get("name") == name else 0)
        if d <= best_d:
            best, best_d = p, d
    return best


def _box(lat: float, lon: float, km: float) -> tuple[float, float, float, float]:
    dlat = km / 111.2
    dlon = km / (111.2 * max(0.05, math.cos(math.radians(lat))))
    return lat - dlat, lat + dlat, lon - dlon, lon + dlon


def _has(q: Q, table: str) -> bool:
    try:
        return bool(q("SELECT 1 FROM information_schema.tables WHERE table_name = ? AND table_schema = 'main'", [table]))
    except Exception:  # noqa: BLE001
        return False


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - one part failing leaves the rest of the card
        return default


def image_of(p: dict) -> dict | None:
    f = str(p.get("image") or "").strip()
    if not f:
        return None
    from urllib.parse import quote

    e = quote(f.replace(" ", "_"))
    return {"src": COMMONS.format(f=e, w=480), "big": COMMONS.format(f=e, w=1600), "href": COMMONS_PAGE.format(f=e),
            "caption": "Picture: Wikimedia Commons (see its page for the author and licence)"}


def _outline_area(q: Q, layer: str, lat: float, lon: float, km: float, name: str | None = None) -> dict | None:
    if not _has(q, "geo_features"):
        return None
    s, n, w, e = _box(lat, lon, km)
    got = q("""SELECT name, TRY_CAST(json_extract_string(props, '$.ha') AS DOUBLE) AS ha, (south + north) / 2 AS lat, (west + east) / 2 AS lon
               FROM geo_features WHERE layer_id = ? AND north >= ? AND south <= ? AND east >= ? AND west <= ?""", [layer, s, n, w, e])
    near = [r for r in got if r["lat"] is not None and _km(lat, lon, r["lat"], r["lon"]) <= km]
    if name:
        named = [r for r in near if str(r.get("name") or "").lower() == name.lower()]
        near = named or near
    if not near:
        return None
    ha = sum(r["ha"] or 0 for r in near)
    return {"shapes": len(near), "ha": round(ha, 0) if ha else None, "km": km}


def _nearby(q: Q, lat: float, lon: float) -> dict:
    out: dict = {}
    from worldmodel_api import ports

    port = _safe(lambda: ports.near(q, lat, lon, 150.0))
    if port:
        out["port"] = port
    flares = []
    for f in _safe(lambda: _layer_features(q, "gas_flares"), []) or []:
        c = (f.get("geometry") or {}).get("coordinates") or []
        if len(c) >= 2 and abs(c[1] - lat) < 0.2 and _km(lat, lon, c[1], c[0]) <= 15:
            flares.append((f.get("properties") or {}).get("bcm") or 0)
    if flares:
        out["flares"] = {"count": len(flares), "bcm": round(sum(flares), 3), "km": 15}
    if _has(q, "conflict_events"):
        s, n, w, e = _box(lat, lon, 50)
        since = (date.today() - timedelta(days=365)).isoformat()
        got = _safe(lambda: q("SELECT lat, lon FROM conflict_events WHERE day >= ? AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
                              [since, s, n, w, e]), []) or []
        hits = sum(1 for r in got if _km(lat, lon, r["lat"], r["lon"]) <= 50)
        if hits:
            out["unrest"] = {"count": hits, "km": 50, "days": 365}
    return out


def _mine_shares(q: Q, p: dict) -> dict:
    from worldmodel_contract import sectors as sec

    from worldmodel_api import mines as mine_api

    out: dict = {}
    metal, out_t, y = p.get("metal"), p.get("output"), p.get("year")
    if not metal or not isinstance(out_t, (int, float)) or not y:
        return out
    world = mine_api._world(q, {metal}).get(metal, {})
    if world.get(y) and out_t <= world[y]:
        out["world"] = round(100 * out_t / world[y], 2)
    m = mine_spec.METALS.get(metal) or {}
    found = sec.stage(m["stage"]) if m.get("stage") and metal in mine_api.SHARE_OK else None
    ind = sec.production_indicator(found[1]) if found else None
    if ind and p.get("country"):
        unit = (q("SELECT unit FROM indicators WHERE indicator_id = ?", [ind]) or [{}])[0].get("unit")
        per = mine_api.TONNES.get(str(unit or "").strip().lower())
        vals = {r["y"]: r["v"] for r in _yearly(q, [ind], p["country"])}
        c = _near_year(vals, y)
        if per and c and c[0] == y and c[1] > 0 and out_t <= c[1] * per * 1.05:
            out["country"] = round(min(100.0, 100 * out_t / (c[1] * per)), 1)
    return out


def site(q: Q, layer: str, lat: float, lon: float, name: str | None = None) -> dict:
    """A big mine's or field's fuller card: its picture, output over the years (with any official
    outlook), share of its country's and the world's output, the years from discovery to output,
    the outline's size, and what is near it (port, gas flares, fighting or unrest)."""
    if layer not in SITE_LAYERS:
        return {"layer": layer, "found": False}
    items = _props(q, layer)
    p = _find(items, lat, lon, name)
    if not p:
        return {"layer": layer, "found": False}
    names = _names(q)
    out: dict = {"layer": layer, "found": True, "name": p.get("name"), "country": p.get("country"),
                 "country_name": names.get(p.get("country") or "", p.get("country")), "image": image_of(p),
                 "lat": p["lat"], "lon": p["lon"], "series": p.get("series") or [], "outlook": p.get("outlook") or [],
                 "status": p.get("status"), "owners": p.get("owners"), "operator": p.get("operator"), "found_by": p.get("found_by") or p.get("found"),
                 "note": p.get("note"), "wiki": p.get("wiki"), "page": p.get("page")}
    if layer == "big_mines":
        m = mine_spec.METALS.get(p.get("metal") or "other", mine_spec.METALS["other"])
        out.update(kind="mine", metal=p.get("metal"), metal_name=m["name"], unit=m["unit"], output=p.get("output"), year=p.get("year"),
                   opened=p.get("opened"), closed=p.get("closed"), years=p.get("years"), grade=p.get("grade"),
                   share=_safe(lambda: _mine_shares(q, p), {}),
                   timeline=[x for x in (("Found", p.get("discovered")), ("Opened", p.get("opened")), ("Closed", p.get("closed"))) if x[1]])
        out["outline"] = _safe(lambda: _outline_area(q, spec.MINE_OUTLINES, p["lat"], p["lon"], 5.0))
        same = [x for x in items if x.get("metal") == p.get("metal") and isinstance(x.get("output"), (int, float))]
        out["rank"] = {"n": len(same), "of": m["name"].lower(), "at": p.get("rank")}
    else:
        national, world = _safe(lambda: _national(q), ({}, {}))
        out.update(kind="field", field_kind=p.get("kind"), kind_name=spec.KINDS.get(p.get("kind") or "", {}).get("name"),
                   setting=p.get("setting"), oil_kbd=p.get("oil_kbd"), gas_mcmd=p.get("gas_mcmd"), boe_kbd=p.get("boe_kbd"),
                   year=p.get("year"), forecast=bool(p.get("forecast")), reserves_mboe=p.get("reserves_mboe"),
                   reserves_year=p.get("reserves_year"), years_left=p.get("years_left"), unit="thousand boe a day",
                   share=_shares(p, national, world), basin=bool(p.get("basin")),
                   grades=[g for g in str(p.get("grades") or "").split(",") if g],
                   timeline=[x for x in (("Found", p.get("found")), ("Go-ahead (FID)", p.get("fid")), ("First output", p.get("first")),
                                         ("Shut", p.get("shut"))) if x[1]])
        out["outline"] = _safe(lambda: _outline_area(q, spec.OUTLINES, p["lat"], p["lon"], 30.0, p.get("name")))
        lt = _safe(lambda: lead_times(q), None)
        if lt and p.get("found") and p.get("first"):
            typical = next((r for r in lt["by_setting"] if r["setting"] == p.get("setting")), None) or lt.get("all")
            out["lead"] = {"years": p["first"] - p["found"], "typical": (typical or {}).get("to_first"),
                           "setting_name": p.get("setting")}
        ranked = [x for x in items if x.get("boe_kbd")]
        out["rank"] = {"n": len(ranked), "of": "fields", "at": p.get("rank")}
    out["nearby"] = _safe(lambda: _nearby(q, p["lat"], p["lon"]), {})
    return out
