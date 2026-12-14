"""How far by air (Transport > How far by air): the quickest way to fly from one airport to every other,
over the routes actually flown in the last days (flightlists, OpenSky's daily lists).

Each leg takes its great-circle distance at CRUISE_KMH plus LEG_EXTRA_H for take-off, climb, descent and
landing; each change of plane adds CHANGE_H. A route counts when it was flown at least MIN_FLIGHTS times in
the days looked at. The quickest path is found with Dijkstra's method from the starting airport.

Each country gets its quickest airport (its own airports, by the airports layer's country), so the map can
colour countries by hours.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Callable

from worldmodel_contract.geo import km

from worldmodel_api import flightlists

Rows = Callable[..., list[dict]]
CRUISE_KMH = 850.0
LEG_EXTRA_H = 0.5
CHANGE_H = 1.5
MIN_FLIGHTS = 1
DEFAULT_FROM = "NZAA"  # Auckland


def leg_hours(a: dict, b: dict) -> float:
    return km(a["lat"], a["lon"], b["lat"], b["lon"]) / CRUISE_KMH + LEG_EXTRA_H


_last_graph: tuple | None = None


def graph(pairs: dict, aps: dict, min_flights: int = MIN_FLIGHTS) -> dict[str, list[tuple[str, float]]]:
    """{airport: [(next airport, hours)]} from routes flown (both ways). The last one is kept while the same
    routes (flightlists.merged keeps them until a day's file changes) and airports are asked for again."""
    global _last_graph
    hit = _last_graph
    if hit is not None and hit[0] is pairs and hit[1] is aps and hit[2] == min_flights:
        return hit[3]
    g = _graph(pairs, aps, min_flights)
    _last_graph = (pairs, aps, min_flights, g)
    return g


def _graph(pairs: dict, aps: dict, min_flights: int) -> dict[str, list[tuple[str, float]]]:
    g: dict[str, list[tuple[str, float]]] = {}
    for k, v in pairs.items():
        if (v.get("n") or 0) < min_flights or "|" not in k:
            continue
        a, b = k.split("|", 1)
        if a == b or a not in aps or b not in aps:
            continue
        h = leg_hours(aps[a], aps[b])
        g.setdefault(a, []).append((b, h))
        g.setdefault(b, []).append((a, h))
    return g


def quickest(g: dict[str, list[tuple[str, float]]], start: str, change_h: float = CHANGE_H) -> dict[str, tuple[float, str | None, int]]:
    """{airport: (hours, previous airport, changes)} from start."""
    best: dict[str, tuple[float, str | None, int]] = {start: (0.0, None, -1)}
    heap = [(0.0, start)]
    while heap:
        h, a = heapq.heappop(heap)
        if h > best[a][0] + 1e-9:
            continue
        changes = best[a][2]
        for b, leg in g.get(a, []):
            nh = h + leg + (change_h if a != start else 0.0)
            if b not in best or nh < best[b][0] - 1e-9:
                best[b] = (nh, a, changes + 1)
                heapq.heappush(heap, (nh, b))
    return best


def path_of(best: dict, end: str) -> list[str]:
    out = [end]
    while best[out[-1]][1] is not None:
        out.append(best[out[-1]][1])
    return out[::-1]


def bearing(a: dict, b: dict) -> float:
    """Degrees clockwise from north, from a towards b."""
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dl = math.radians(b["lon"] - a["lon"])
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def far(q: Rows, start: str | None = None, days: int = 7, change_h: float = CHANGE_H, limit: int = 3000) -> dict:
    """Hours from the start airport to every airport reached, each with its path, and the quickest per country."""
    aps = flightlists._airports(q)
    code = flightlists.resolve(q, start or DEFAULT_FROM) or DEFAULT_FROM
    have = flightlists.period(days)
    base = {"from": None, "days": have, "airports": [], "countries": [], "change_h": change_h,
            "cruise_kmh": CRUISE_KMH, "leg_extra_h": LEG_EXTRA_H}
    if code not in aps:
        return {**base, "note": f"No airport {start} in the airports layer"}
    if not have:
        return {**base, "from": _ap(aps[code]), "note": "No routes flown saved yet: switch on Settings > Transport: Routes flown, "
                                                        "and the first day is read the next morning"}
    got = flightlists.merged(have, counts_only=True)
    g = graph(got["pairs"], aps)
    best = quickest(g, code, change_h)
    o = aps[code]
    rows = []
    for a, (h, _, ch) in best.items():
        if a == code:
            continue
        ap = aps[a]
        rows.append({**_ap(ap), "hours": round(h, 2), "changes": max(0, ch), "path": path_of(best, a),
                     "km": round(km(o["lat"], o["lon"], ap["lat"], ap["lon"])), "bearing": round(bearing(o, ap), 1)})
    rows.sort(key=lambda r: r["hours"])
    by_country: dict[str, dict] = {}
    for r in rows:
        c = r.get("country")
        if c and (c not in by_country or r["hours"] < by_country[c]["hours"]):
            by_country[c] = {"country": c, "hours": r["hours"], "airport": r["icao"], "name": r["name"], "changes": r["changes"]}
    names = {}
    try:
        names = {x["entity_id"]: x["n"] for x in q("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
            WHERE entity_id IN (SELECT unnest(?))""", [list(by_country)])}
    except Exception:  # noqa: BLE001
        pass
    for c in by_country.values():
        c["country_name"] = names.get(c["country"], c["country"])
    return {**base, "from": _ap(o), "airports": rows[:limit], "reached": len(rows),
            "routes": sum(len(v) for v in g.values()) // 2, "countries": sorted(by_country.values(), key=lambda c: c["hours"])}


def _ap(ap: dict) -> dict:
    return {k: ap.get(k) for k in ("icao", "iata", "name", "city", "country", "lon", "lat")}
