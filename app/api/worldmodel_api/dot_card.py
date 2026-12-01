"""The map's card for a clicked dot of a counted layer (a hospital, power plant, earthquake, fire,
volcano...): where it stands in its country, the country's mix, others close by, and for hazards
the people nearby and what happened here before.

Every layer gets the same parts from its Details items (worldmodel_api.layer_details): its country's
count and rank among countries, per million people against the middle country, the item's size rank
and share in its country, the country's mix by category with this one's marked, and others of the
layer within 10 km. Hazard layers add people within a radius (the GHSL population grid), past
events nearby (NOAA's significant hazards in history_events), quakes since or lately (the
earthquakes layer), and for fires the week against the same week a year before (counts kept daily
by hazards.keep_fire_counts). Each part is left out when its table is missing or holds nothing."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date, timedelta
from typing import Callable

from worldmodel_contract import layer_details as spec

from worldmodel_api import layer_details as details

Q = Callable[..., list[dict]]
NEAR_KM = 10
GRID_COUNTRIES = ("NZL", "AUS", "GBR", "USA")  # Grid now covers these


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(a)))


def _box(lat: float, lon: float, km: float) -> tuple[float, float, float, float]:
    dlat = km / 111.2
    dlon = km / (111.2 * max(0.05, math.cos(math.radians(lat))))
    return lat - dlat, lat + dlat, lon - dlon, lon + dlon


def _n(v: float | None, decimals: int = 0) -> str:
    if v is None:
        return "–"
    a = abs(v)
    if a >= 1e9:
        return f"{v / 1e9:.1f} bn"
    if a >= 1e6:
        return f"{v / 1e6:.1f} m"
    return f"{v:,.{decimals}f}"


def _safe(fn, default):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - an older warehouse, or a part that failed: the rest of the card still shows
        return default


def find(its: list[dict], lat: float, lon: float, name: str | None = None) -> dict | None:
    """The item at a clicked dot: the nearest within about 2 km, the same name first."""
    best, best_d = None, 2.0
    for i in its:
        if i.get("lat") is None or i.get("lon") is None:
            continue
        d = _km(lat, lon, i["lat"], i["lon"])
        if name and i.get("name") == name:
            d -= 1  # a name match wins a near tie
        if d <= best_d:
            best, best_d = i, d
    return best


def people_within(q: Q, lat: float, lon: float, km: float) -> int | None:
    """People living within km, from the population grid's finest squares (0.1°, those of 1,000
    people or more): a slight undercount in thinly settled land. None when no grid is loaded."""
    if not details._has(q, "geo_features"):
        return None
    s, n, w, e = _box(lat, lon, km + 6)
    got = q("""SELECT (south + north) / 2 AS lat, (west + east) / 2 AS lon,
                      TRY_CAST(json_extract_string(props, '$.people') AS DOUBLE) AS people
               FROM geo_features WHERE layer_id = 'pop_grid' AND rank = 3
               AND north >= ? AND south <= ? AND east >= ? AND west <= ?""", [s, n, w, e])
    if not got and not q("SELECT 1 FROM geo_features WHERE layer_id = 'pop_grid' LIMIT 1"):
        return None
    return int(round(sum(r["people"] or 0 for r in got if _km(lat, lon, r["lat"], r["lon"]) <= km), -2))


def history_near(q: Q, kind: str, lat: float, lon: float, km: float, limit: int = 4) -> dict | None:
    """NOAA's significant earthquakes or eruptions within km: how many, deaths, the worst few."""
    if not details._has(q, "history_events"):
        return None
    s, n, w, e = _box(lat, lon, km)
    got = q("""SELECT title, year, month, day, deaths, size, lat, lon FROM history_events
               WHERE kind = ? AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?""", [kind, s, n, w, e])
    got = [r for r in got if r["lat"] is not None and _km(lat, lon, r["lat"], r["lon"]) <= km]
    if not got:
        return None
    worst = sorted(got, key=lambda r: (-(r["deaths"] or 0), -(r["size"] or 0), -(r["year"] or 0)))[:limit]
    return {"count": len(got), "deaths": round(sum(r["deaths"] or 0 for r in got)),
            "first": min(r["year"] for r in got if r["year"] is not None) if any(r["year"] is not None for r in got) else None,
            "worst": [{"year": r["year"], "title": r["title"], "deaths": r["deaths"], "size": r["size"],
                       "km": round(_km(lat, lon, r["lat"], r["lon"]))} for r in worst]}


def _in_country(d: spec.LayerDetail, its: list[dict], me: dict, pop: dict[str, float]) -> dict | None:
    """The item's country: count and rank among countries, per million against the middle country,
    the item's size rank and share, and the mix by category with the item's own marked."""
    ent = me.get("entity_id")
    if not ent:
        return None
    by: dict[str, dict[str, dict]] = defaultdict(dict)
    for i in its:
        if i.get("entity_id"):
            by[i["entity_id"]][i["item_id"]] = i
    mine = list(by.get(ent, {}).values())
    counts = sorted(((k, len(v)) for k, v in by.items()), key=lambda kv: -kv[1])
    rank = next(n for n, (k, _) in enumerate(counts, 1) if k == ent)
    per_m = {k: c / pop[k] * 1e6 for k, c in counts if pop.get(k, 0) >= 1e6}
    out = {"entity_id": ent, "count": len(mine), "rank": rank, "of": len(counts),
           "per_m": per_m.get(ent), "per_m_mid": statistics.median(per_m.values()) if per_m else None,
           "per_m_rank": (sorted(per_m.values(), reverse=True).index(per_m[ent]) + 1) if ent in per_m else None,
           "per_m_of": len(per_m)}
    if d.size and me.get("size") is not None:
        sized = sorted((i for i in mine if i.get("size") is not None), key=lambda i: -i["size"])
        out["size_rank"] = next(n for n, i in enumerate(sized, 1) if i["item_id"] == me["item_id"])
        out["size_of"] = len(sized)
        if d.size.total == "sum":
            tot = sum(i["size"] for i in sized)
            out["size_share"] = round(100 * me["size"] / tot, 1) if tot else None
            out["size_total"] = tot
    if d.category and d.id != "hospitals":  # a hospital's category is the list it came from: no mix worth showing
        mix: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
        for i in mine:
            c = i.get("category") or "Other"
            mix[c][0] += 1
            mix[c][1] += i.get("size") or 0
        by_size = bool(d.size and d.size.total == "sum" and any(v[1] for v in mix.values()))
        rows = sorted(({"name": k, "count": v[0], "size": v[1] if by_size else None} for k, v in mix.items()),
                      key=lambda r: -(r["size"] if by_size else r["count"]))
        top = rows[:6]
        if me.get("category") and not any(r["name"] == me["category"] for r in top):
            top.append(next(r for r in rows if r["name"] == me["category"]))
        whole = sum((r["size"] if by_size else r["count"]) or 0 for r in rows) or None
        for r in top:
            r["share"] = round(100 * ((r["size"] if by_size else r["count"]) or 0) / whole, 1) if whole else None
            r["mine"] = r["name"] == (me.get("category") or "Other")
        out["mix"] = {"label": d.category[1], "by": d.size.unit if by_size else "count", "rows": top, "kinds": len(rows)}
        if d.id == "power_plants" and me.get("category"):  # its age against plants of the same fuel
            same = [i for i in mine if i.get("category") == me["category"]]
            years = [y for y in (_year(i["props"].get("year")) for i in same) if y]
            if years and _year(me["props"].get("year")):
                out["same_kind"] = {"count": len(same), "built_mid": round(statistics.median(years))}
    return out


def _year(v) -> int | None:
    try:
        y = int(float(str(v)[:4]))
    except (TypeError, ValueError):
        return None
    return y if 1000 < y < 2100 else None


def _nearby(its: list[dict], me: dict, km: float = NEAR_KM, limit: int = 4) -> dict | None:
    seen, near = {me["item_id"]}, []
    for i in its:
        if i["item_id"] in seen or i.get("lat") is None:
            continue
        seen.add(i["item_id"])
        d = _km(me["lat"], me["lon"], i["lat"], i["lon"])
        if d <= km:
            near.append({"name": i["name"], "km": round(d, 1), "size": i.get("size")})
    if not near:
        return None
    near.sort(key=lambda r: r["km"])
    return {"km": km, "count": len(near), "rows": near[:limit]}


def _brief(i: dict) -> dict:
    return {"name": i["name"], "size": i["size"], "date": str(i["props"].get("date") or "")[:10]}


def _quake_extra(q: Q, quakes: list[dict], me: dict) -> dict:
    lat, lon = me["lat"], me["lon"]
    when = str(me["props"].get("date") or "")[:10]
    after = [i for i in quakes if str(i["props"].get("date") or "")[:10] > when and i["item_id"] != me["item_id"]
             and _km(lat, lon, i["lat"], i["lon"]) <= 100] if when else []
    big = [i for i in quakes if (i.get("size") or 0) >= 6 and _km(lat, lon, i["lat"], i["lon"]) <= 200]
    return {
        "people": {"km": [50, 100], "count": [people_within(q, lat, lon, 50), people_within(q, lat, lon, 100)]},
        "since": {"count": len(after), "km": 100, "from": when, "biggest": _brief(max(after, key=lambda i: i.get("size") or 0))
                  if after else None} if when else None,
        "big_near": {"count": len(big), "km": 200, "min": 6},
        "history": _safe(lambda: history_near(q, "earthquake", lat, lon, 200), None),
    }


def _volcano_extra(q: Q, quakes: list[dict], me: dict) -> dict:
    lat, lon = me["lat"], me["lon"]
    since = (date.today() - timedelta(days=30)).isoformat()
    lately = [i for i in quakes if str(i["props"].get("date") or "")[:10] >= since and _km(lat, lon, i["lat"], i["lon"]) <= 20]
    return {
        "people": {"km": [10, 30], "count": [people_within(q, lat, lon, 10), people_within(q, lat, lon, 30)]},
        "quakes_lately": {"count": len(lately), "km": 20, "days": 30,
                          "biggest": max((i.get("size") or 0 for i in lately), default=None) if lately else None},
        "history": _safe(lambda: history_near(q, "volcano", lat, lon, 20), None),
    }


def _fire_extra(q: Q, me: dict, week: dict | None, kept: dict[str, dict[str, int]]) -> dict:
    lat, lon, ent = me["lat"], me["lon"], me.get("entity_id")
    out: dict = {"people": {"km": [25], "count": [people_within(q, lat, lon, 25)]}}
    if ent and week:
        out["week"] = {"count": (week.get("countries") or {}).get(ent),
                       "rank": next((n for n, k in enumerate(sorted(week.get("countries") or {}, key=lambda k: -week["countries"][k]), 1)
                                     if k == ent), None),
                       "of": len(week.get("countries") or {})}
    if ent:
        days = sorted(kept)
        if days:
            last = date.fromisoformat(days[-1])
            this = [(last - timedelta(days=n)).isoformat() for n in range(7)]
            before = [(last - timedelta(days=365 + n)).isoformat() for n in range(7)]
            out["kept"] = {"from": days[0], "days": len(days),
                           "this_week": sum((kept.get(x) or {}).get(ent, 0) for x in this) if all(x in kept for x in this) else None,
                           "year_before": sum((kept.get(x) or {}).get(ent, 0) for x in before) if all(x in kept for x in before) else None,
                           "year_from": (date.fromisoformat(days[0]) + timedelta(days=371)).isoformat()}
    if details._has(q, "conflict_events"):
        s, n, w, e = _box(lat, lon, 25)
        since = (date.today() - timedelta(days=60)).isoformat()
        got = q("""SELECT lat, lon FROM conflict_events WHERE day >= ? AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?""",
                [since, s, n, w, e])
        hits = sum(1 for r in got if _km(lat, lon, r["lat"], r["lon"]) <= 25)
        if hits:
            out["fighting"] = {"count": hits, "km": 25, "days": 60}
    return out


def card(q: Q, key: str, layer: str, lat: float, lon: float, name: str | None = None,
         live: Callable[[str], dict] | None = None, country_of=None, fire_counts: Callable[[], dict] | None = None) -> dict:
    """A clicked dot's card. {found: False} when the dot is not among the layer's items."""
    d = spec.BY_ID.get(layer)
    if d is None or d.kind not in ("stored", "live"):
        return {"layer": layer, "found": False}
    its = details.items(q, key, d, live, country_of)
    me = find(its, lat, lon, name)
    if not me:
        return {"layer": layer, "found": False}
    names = details._names(q)
    pop = _safe(lambda: details._latest(q, "pop_total"), {})
    out = {"layer": layer, "found": True, "one": d.one, "many": d.many, "name": me["name"], "item_id": me["item_id"],
           "lat": me["lat"], "lon": me["lon"], "size": me.get("size"), "category": me.get("category"),
           "size_label": d.size.label if d.size else None, "unit": d.size.unit if d.size else None,
           "decimals": d.size.decimals if d.size else 0, "as_of": d.as_of,
           "country": {"id": me["entity_id"], "name": (names.get(me["entity_id"]) or {}).get("name") or me["entity_id"]}
           if me.get("entity_id") else None}
    hazard = layer in ("earthquakes", "fires_now", "fires_week")
    if d.by_country and not hazard:
        out["in_country"] = _safe(lambda: _in_country(d, its, me, pop), None)
    if not hazard:
        out["nearby"] = _nearby(its, me)
    if layer in ("earthquakes", "volcanoes"):
        quakes = its if layer == "earthquakes" else details.items(q, key, spec.BY_ID["earthquakes"], live, country_of)
        out["hazard"] = (_quake_extra if layer == "earthquakes" else _volcano_extra)(q, quakes, me)
    elif layer.startswith("fires"):
        week = _safe(lambda: live("fires_week"), None) if live else None
        out["hazard"] = _fire_extra(q, me, week, _safe(fire_counts, {}) if fire_counts else {})
    if layer == "power_plants" and me.get("entity_id") in GRID_COUNTRIES:
        out["grid_now"] = me["entity_id"]
    return out
