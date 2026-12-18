"""History here: one answer for the main map's history mode (Then), for the part of the world in
view and one year. It pulls together what the Long history page, the castles layer, Weapons,
Religion and the long-run figures already hold:

* the era (eras.yaml, by the region holding the middle of the view);
* the states and empires in view that year (Cliopatria), each with its life, ruler and weapons level;
* weapons: levels in view, the newest weapons by then, what came next, turning-point battles near;
* castles, forts, palaces and pā standing in view that year, by kind and by century, the best known;
* places to visit today: those standing then that are still there, best known first, with a
  picture, links and whether they can be visited (from the map's tags, never guessed);
* faith: shares by religion for today's countries in view (from 1945), faiths and scripts begun here;
* people: the long-run population and GDP per person of today's countries in view;
* events in view within the window, and links: episodes, voyages, the Musket Wars story.

Each function takes `q`, the API's rows(sql, params) helper. A warehouse without a table gives
that part empty."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from typing import Callable
from urllib.parse import quote

from worldmodel_contract import catalogue

from worldmodel_api import heritage, longhistory, people, weapons

Q = Callable[[str, list], list[dict]]
Has = Callable[[str], bool]

PLACES = heritage.PLACES
RUIN_TODAY = 9998  # ruin_y: a ruin today, the year not known
NZ_STORY = (1790, 1880)  # years the Musket Wars and NZ Wars story fits
VISIT_MOST = 12
BEST_MOST = 8


def _safe(q: Q, sql: str, params: list | None = None) -> list[dict]:
    try:
        return q(sql, params or [])
    except Exception:  # noqa: BLE001 - a warehouse without the table or column
        return []


def _box_overlap(west: float, south: float, east: float, north: float, t: str = "") -> tuple[str, list]:
    where, params = heritage._window(west, south, east, north, t)
    return f"({where}) AND {t}north >= ? AND {t}south <= ?", params


def region_at(lon: float, lat: float, wide: bool = False) -> str:
    """The region holding a point: eras.yaml's own boxes first, then history.yaml's regions and the
    Pacific; "world" for a view wider than a region or a point in none."""
    if wide:
        return "world"
    inside = lambda b: b[0] <= lon <= b[2] and b[1] <= lat <= b[3]  # noqa: E731
    for rid, boxes in catalogue.eras()["boxes"].items():
        if any(inside(b) for b in boxes):
            return rid
    h = catalogue.history()
    for r in [*h["regions"], h["pacific"]]:
        if any(inside(b) for b in r.get("boxes", [])):
            return r["id"]
    return "world"


def era_list(region: str) -> list[dict]:
    e = catalogue.eras()["eras"]
    return e.get(region) or e["world"]


def _weapon_region(region: str) -> str:
    return "pacific" if region == "aotearoa" else region


# ----------------------------------------------------------------------------- states
def states(q: Q, box: tuple[float, float, float, float], year: int, idx: dict | None, levels: dict | None) -> list[dict]:
    """The states alive in a year whose borders reach into the view, one line per empire (its parts
    together), the biggest first, with its whole life, ruler and weapons level."""
    where, params = _box_overlap(*box)
    found = _safe(q, f"""SELECT polity_key, name, member_of, wikidata, area_km2 FROM polities
                         WHERE NOT composite AND from_year <= ? AND to_year >= ? AND {where}
                         ORDER BY area_km2 DESC LIMIT 400""", [year, year, *params])
    wholes: dict[str, dict] = {}
    for r in found:
        whole = longhistory.strip(r["member_of"]) or longhistory.strip(r["name"])
        w = wholes.setdefault(whole, {"name": whole, "area_km2": 0.0, "parts": 0, "names": {whole}, "qids": set(), "keys": []})
        w["area_km2"] += r["area_km2"] or 0
        w["parts"] += 1
        w["names"].add(longhistory.strip(r["name"]))
        if r["wikidata"]:
            w["qids"].add(r["wikidata"])
        w["keys"].append(r["polity_key"])
    if not wholes:
        return []
    names = sorted(wholes)
    life = {}
    for r in _safe(q, f"""SELECT coalesce(nullif(trim(trim(member_of), '() '), ''), trim(trim(name), '() ')) AS whole,
                                 min(from_year) AS f, max(to_year) AS t FROM polities
                          WHERE coalesce(nullif(trim(trim(member_of), '() '), ''), trim(trim(name), '() ')) IN ({', '.join('?' * len(names))})
                          GROUP BY 1""", names):
        life[r["whole"]] = (r["f"], r["t"])
    powers = {p["name"].lower(): pid for pid, p in catalogue.history_powers().items()}
    lv_names = {lv["id"]: lv["name"] for lv in catalogue.weapons()["levels"]}
    out = []
    for w in sorted(wholes.values(), key=lambda w: -w["area_km2"]):
        ruler = None
        if idx:
            rs = longhistory.rulers_of(idx, year, sorted(w["names"]), sorted(w["qids"]))
            if rs:
                ruler = {k: rs[0][k] for k in ("name", "post", "when", "url")}
        lv = None
        if levels:
            got = [levels[k] for k in w["keys"] if k in levels]
            if got:
                best = max(got, key=lambda v: (v["l"], -v["e"]))
                lv = {"level": best["l"], "name": lv_names.get(best["l"], f"Level {best['l']}"), "estimated": bool(best["e"]),
                      "from": best["s"]}
        f, t = life.get(w["name"], (None, None))
        out.append({"name": w["name"], "area_km2": round(w["area_km2"]), "parts": w["parts"], "hue": longhistory._hue(w["name"]),
                    "from": f, "to": t, "age": year - f if f is not None else None, "ruler": ruler, "weapons": lv,
                    "power": powers.get(w["name"].lower())})
    return out


# ----------------------------------------------------------------------------- weapons
def weapons_here(box: tuple[float, float, float, float], year: int, region: str, st: list[dict]) -> dict:
    cat = catalogue.weapons()
    wreg = _weapon_region(region)
    counts: dict[int, int] = defaultdict(int)
    for s in st:
        if s["weapons"]:
            counts[s["weapons"]["level"]] += 1
    est = weapons.region_level(wreg, year) if wreg in cat["region_levels"] else None
    names = {lv["id"]: lv for lv in cat["levels"]}

    def arrived(w: dict) -> int:
        return w["spread"].get(wreg, w["year"])
    by = sorted(cat["weapons"], key=arrived)
    newest = [w for w in by if arrived(w) <= year][-4:][::-1]
    nxt = [w for w in by if arrived(w) > year][:3]
    pick = lambda w: {"id": w["id"], "name": w["name"], "year": w["year"], "here": arrived(w) if arrived(w) != w["year"] else None,  # noqa: E731
                      "what": w.get("what"), "wiki": w.get("wiki"), "place": w.get("place")}
    w, s, e, n = box
    near = [b for b in cat["battles"] if abs(b["year"] - year) <= 150 and _in_box(b.get("lon"), b.get("lat"), box)]
    near.sort(key=lambda b: abs(b["year"] - year))
    return {"levels": [{"level": lv, "name": names[lv]["name"], "note": names[lv].get("note"), "states": c}
                       for lv, c in sorted(counts.items(), reverse=True) if lv in names],
            "estimate": {"level": est, "name": names[est]["name"], "note": names[est].get("note")} if est else None,
            "newest": [pick(x) for x in newest], "next": [pick(x) for x in nxt],
            "battles": [{"id": b["id"], "name": b["name"], "year": b["year"], "lat": b["lat"], "lon": b["lon"],
                         "weapons": b.get("weapons", []), "what": b.get("what"), "wiki": b.get("wiki")} for b in near[:6]]}


def _in_box(lon, lat, box) -> bool:
    if lon is None or lat is None:
        return False
    w, s, e, n = box
    return s <= lat <= n and any(a <= lon <= b for a, b in heritage._spans(w, e))


# ----------------------------------------------------------------------------- castles and places to visit
def places_here(q: Q, box: tuple[float, float, float, float], year: int, min_links: int = 3) -> dict:
    """Castles, forts, palaces and pā in view: standing that year by kind, by century, the best known,
    and the ones still there today to visit."""
    if not _safe(q, "SELECT 1 FROM geo_features WHERE layer_id = ? LIMIT 1", [PLACES]):
        return {"loaded": False, "standing": 0, "ruins": 0, "kinds": {}, "centuries": [], "best": [], "visit": [], "undated": 0}
    where, params = _box_overlap(*box)
    got = _safe(q, f"""SELECT feature_id, name, props, geojson FROM geo_features
                       WHERE layer_id = ? AND {where} LIMIT 40000""", [PLACES, *params])
    standing, ruins, undated = [], 0, 0
    kinds: dict[str, int] = defaultdict(int)
    dated = []
    for r in got:
        p = json.loads(r["props"] or "{}")
        built = p.get("built")
        if built is None:
            undated += 1
            continue
        gone, ruin = p.get("gone_y"), p.get("ruin_y")
        dated.append((built, gone, ruin))
        if built > year or (gone is not None and gone <= year):
            continue
        is_ruin = ruin is not None and ruin != RUIN_TODAY and ruin <= year
        if is_ruin:
            ruins += 1
            kinds["ruin"] += 1
        else:
            kinds[p.get("kind", "building")] += 1
        standing.append((r, p, is_ruin))
    # Standing (and in ruins) by century, or by half century over a short span.
    centuries = []
    if dated:
        first = max(min(b for b, _, _ in dated), longhistory.FIRST_YEAR)
        step = 50 if year - first < 600 and first > 0 else 100
        start = int(math.floor(first / step) * step)
        for c in range(start, 2001, step):
            mid = c + step // 2
            up = sum(1 for b, g, ru in dated if b <= mid and (g is None or g > mid) and not (ru is not None and ru != RUIN_TODAY and ru <= mid))
            down = sum(1 for b, g, ru in dated if b <= mid and (g is None or g > mid) and ru is not None and ru != RUIN_TODAY and ru <= mid)
            if up or down or centuries:
                centuries.append({"from": c, "standing": up, "ruins": down})
        centuries = centuries[-40:]
    standing.sort(key=lambda t: -(t[1].get("links") or 0))
    best = [_place_row(r, p, is_ruin) for r, p, is_ruin in standing[:BEST_MOST]]
    # Still there today: not demolished, best known first, the ones the map says can be visited before the rest.
    today = [(r, p) for r, p, _ in standing if p.get("state") != "gone" and p.get("gone_y") is None
             and ((p.get("links") or 0) >= min_links or p.get("nz"))]
    today = today[:200]
    tags = _outline_tags(q, [r["feature_id"] for r, _ in today])
    rows = []
    for r, p in today:
        v = heritage.visit(tags.get(r["feature_id"], {}), p.get("state"))
        rows.append({**_place_row(r, p, False), "today": p.get("state", "standing"), "visit": v})
    order = {"ok": 0, "partly": 1, "unknown": 2, "no": 3}
    rows.sort(key=lambda x: (order.get(x["visit"]["tone"], 2), -(x["links"] or 0)))
    return {"loaded": True, "standing": len(standing) - ruins, "ruins": ruins, "kinds": dict(kinds), "centuries": centuries,
            "best": best, "visit": rows[:VISIT_MOST], "visit_total": len(rows), "undated": undated}


def _place_row(r: dict, p: dict, ruin: bool) -> dict:
    lon, lat = json.loads(r["geojson"])["coordinates"][:2]
    img = p.get("img")
    return {"id": r["feature_id"], "name": r["name"], "kind": p.get("kind", "building"),
            "kind_word": heritage.KIND_WORD.get(p.get("kind", "building"), "Historic place"), "built": p.get("built"),
            "ruin_then": ruin, "links": p.get("links"), "lon": lon, "lat": lat,
            "img": f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(img.replace(' ', '_'))}?width=320" if img else None,
            "wiki": p.get("wiki"), "nz": f"https://www.heritage.org.nz/list-details/{p['nz']}/" if p.get("nz") else None,
            "voyage": p.get("voyage"), "site": p.get("site")}


def _outline_tags(q: Q, ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    out = {}
    for r in _safe(q, f"""SELECT json_extract_string(props, '$.wd') AS wd, props FROM geo_features
                          WHERE layer_id = ? AND json_extract_string(props, '$.wd') IN (SELECT unnest(?))""",
                   [heritage.OUTLINES, ids]):
        out.setdefault(r["wd"], json.loads(r["props"] or "{}"))
    return out


# ----------------------------------------------------------------------------- today's countries in view
def countries_in(q: Q, box: tuple[float, float, float, float], most: int = 10) -> list[dict]:
    """Today's countries whose capital is in view, the biggest cities first."""
    w, s, e, n = box
    spans = heritage._spans(w, e)
    where = " OR ".join("(c.lon BETWEEN ? AND ?)" for _ in spans)
    return _safe(q, f"""SELECT c.country_id AS entity_id, coalesce(en.short_name, en.name, c.country_id) AS name, c.population
                        FROM cities c LEFT JOIN entities en ON en.entity_id = c.country_id
                        WHERE c.capital = 'national' AND c.lat BETWEEN ? AND ? AND ({where})
                        QUALIFY row_number() OVER (PARTITION BY c.country_id ORDER BY c.population DESC NULLS LAST) = 1
                        ORDER BY c.population DESC NULLS LAST LIMIT ?""", [s, n, *[v for sp in spans for v in sp], most])


def people_here(q: Q, ents: list[dict], year: int) -> dict:
    ids = [c["entity_id"] for c in ents]
    if not ids:
        return {"series": [], "total": None}
    got = _safe(q, """SELECT entity_id, series_id, year, value FROM long_series
                      WHERE entity_id IN (SELECT unnest(?)) AND series_id IN ('population', 'gdp_per_capita') ORDER BY year""", [ids])
    by: dict[tuple[str, str], list] = defaultdict(list)
    for r in got:
        by[(r["entity_id"], r["series_id"])].append((r["year"], r["value"]))
    names = {c["entity_id"]: c["name"] for c in ents}
    out, total, any_pop = [], 0.0, False
    for e in ids:
        pop = by.get((e, "population"), [])
        gdp = by.get((e, "gdp_per_capita"), [])
        if not pop and not gdp:
            continue
        pv = _at(pop, year)
        if pv is not None:
            total += pv
            any_pop = True
        out.append({"entity_id": e, "name": names.get(e, e), "population": pv, "gdp_per_capita": _at(gdp, year),
                    "points": _thin([p for p in pop if p[0] >= -3400]), "gdp_points": _thin(gdp)})
    return {"series": out, "total": total if any_pop else None}


def _at(points: list[tuple[int, float]], year: int) -> float | None:
    """A value in a year: on the line between the known years (on a log scale), none outside them."""
    if not points or year < points[0][0] or year > points[-1][0]:
        return None
    for (a, va), (b, vb) in zip(points, points[1:]):
        if a <= year <= b:
            if va > 0 and vb > 0 and b > a:
                return math.exp(math.log(va) + (math.log(vb) - math.log(va)) * (year - a) / (b - a))
            return va
    return points[-1][1]


def _thin(points: list[tuple[int, float]], most: int = 80) -> list[list]:
    if len(points) <= most:
        return [list(p) for p in points]
    step = len(points) / most
    keep = [points[int(i * step)] for i in range(most)] + [points[-1]]
    return [list(p) for p in keep]


def faith_here(q: Q, ents: list[dict], year: int, box: tuple[float, float, float, float], min_links: int, has_events: bool) -> dict:
    """Shares by religion for today's countries in view (weighted by people), from the nearest year
    at or before the one shown (Correlates of War from 1945, Pew from 2010), and the faiths, scripts
    and languages begun in view by then."""
    shares, used = None, None
    if year >= 1945 and ents:
        data = people._shares(people._rel_rows(q)) if _safe(q, "SELECT 1 FROM series WHERE indicator_id = 'rel_share' LIMIT 1") else {}
        want = {c["entity_id"] for c in ents}
        rank = lambda s: people.SOURCE_ORDER.index(s) if s in people.SOURCE_ORDER else 9  # noqa: E731
        pick: dict[str, tuple[int, int, dict, str]] = {}
        for (src, e, y), d in data.items():
            if e not in want or y > year or y < year - 10:
                continue
            k = (y, -rank(src))
            if e not in pick or k > pick[e][:2]:
                pick[e] = (y, -rank(src), d, src)
        acc: dict[str, float] = defaultdict(float)
        weight = 0.0
        pops = people._pop(q, sorted({v[0] for v in pick.values()}))
        for e, (y, _, d, src) in pick.items():
            top = {g: v for g, v in d["shares"].items() if "." not in g}
            wgt = sum(v for g, v in d["people"].items() if "." not in g) or pops.get((e, y)) or 1.0
            weight += wgt
            for g, v in top.items():
                acc[g] += v * wgt
        if weight and acc:
            names = dict(people.GROUPS)
            shares = sorted(({"id": g, "name": names.get(g, g), "share": round(v / weight, 1)} for g, v in acc.items()),
                            key=lambda x: -x["share"])
            ys = sorted({v[0] for v in pick.values()})
            srcs = sorted({people.SOURCE_NAMES.get(v[3], v[3]) for v in pick.values()})
            used = {"years": [ys[0], ys[-1]], "sources": srcs, "countries": len(pick)}
    begun = longhistory.events(q, None, year, ["religion", "writing", "language"], min_links, box, limit=200, has_table=has_events)
    begun = [{"title": b["title"], "kind": b["kind"], "year": b["year"], "when": b["when"], "url": b.get("url")}
             for b in sorted(begun, key=lambda b: b["year"])][-10:][::-1]
    return {"shares": shares, "used": used, "begun": begun, "from": 1945}


# ----------------------------------------------------------------------------- read more
def more_here(box: tuple[float, float, float, float], year: int, ents: list[dict]) -> dict:
    ids = {c["entity_id"] for c in ents}
    eps = []
    for e in catalogue.episodes()["episodes"]:
        a, b = int(str(e["start"])[:4]), int(str(e["end"])[:4])
        if a - 2 <= year <= b + 2 and (not ids or ids & set(e.get("countries") or [])):
            eps.append({"id": e["id"], "title": e["title"], "start": a, "end": b})
    voy = []
    for v in catalogue.history()["voyages"]:
        stops = v["stops"]
        first, last = stops[0][0], stops[-1][0]
        if first - 5 <= year <= last + 5 and any(_in_box(s[3], s[2], box) for s in stops):
            voy.append({"id": v["id"], "name": v["name"], "who": v.get("who"), "from": first, "to": last})
    inv = [{"id": i["id"], "name": i["name"], "year": i["year"], "place": i.get("place"), "wiki": i.get("wiki")}
           for i in catalogue.inventions()["inventions"] if abs(i["year"] - year) <= 60]
    inv.sort(key=lambda i: abs(i["year"] - year))
    nz = _in_box(174.8, -41.3, box) or _in_box(174.76, -36.85, box)
    aot = catalogue.weapons()["aotearoa"] if nz and NZ_STORY[0] <= year <= NZ_STORY[1] else None
    return {"episodes": eps[:6], "voyages": voy[:6], "inventions": inv[:6],
            "aotearoa": {"intro": aot.get("intro"), "links": aot.get("links", []),
                         "events": [ev for ev in aot.get("events", []) if abs(ev["year"] - year) <= 40][:8]} if aot else None}


# ----------------------------------------------------------------------------- land and treaties
def land_here(q: Q, box: tuple[float, float, float, float], year: int) -> dict:
    """First peoples' land in view: the US land cessions signed by that year (Royce), the most recent
    first, with the area handed over by decade, and the typed-in nations alive that year."""
    fp = catalogue.first_peoples()
    nations = [{"id": n["id"], "name": n["name"], "from": n["from"], "to": n["to"], "note": n.get("note"), "wiki": n.get("wiki"),
                "family": fp["families"][n["family"]]["name"], "food": n["food"]}
               for n in fp["nations"] if n["from"] <= year <= n["to"] and _in_box(n["lon"], n["lat"], box)]
    where, params = _box_overlap(*box)
    got = _safe(q, f"""SELECT feature_id, name, props FROM geo_features WHERE layer_id = 'land_cessions' AND {where}""", params)
    if not got and not _safe(q, "SELECT 1 FROM geo_features WHERE layer_id = 'land_cessions' LIMIT 1"):
        return {"loaded": False, "nations": nations}
    rows = []
    for r in got:
        p = json.loads(r["props"] or "{}")
        if isinstance(p.get("year"), int):
            rows.append({"id": r["feature_id"], "name": r["name"], "year": p["year"], "date": p.get("date"), "tribes": p.get("tribes"),
                         "states": p.get("states"), "km2": p.get("km2") or 0, "treaty": p.get("treaty") or None})
    done = [r for r in rows if r["year"] <= year]
    decades: dict[int, float] = defaultdict(float)
    for r in done:
        decades[r["year"] // 10 * 10] += r["km2"]
    return {"loaded": True, "nations": nations, "in_view": len(rows), "signed": len(done), "km2": round(sum(r["km2"] for r in done)),
            "km2_all": round(sum(r["km2"] for r in rows)), "first": min((r["year"] for r in rows), default=None),
            "last": max((r["year"] for r in rows), default=None),
            "decades": [{"decade": d, "km2": round(v)} for d, v in sorted(decades.items())],
            "latest": sorted(done, key=lambda r: (-r["year"], -r["km2"]))[:12]}


# ----------------------------------------------------------------------------- all together
def here(q: Q, has: Has, west: float, south: float, east: float, north: float, year: int, win: int = 25,
         kinds: list[str] | None = None, min_links: int = 5, idx: dict | None = None, levels: dict | None = None,
         place_links: int = 3) -> dict:
    south, north = max(-90.0, south), min(90.0, north)
    wide = (east - west) > 120 or (north - south) > 80
    box = (west, south, east, north)
    lon = ((west + east) / 2 + 180) % 360 - 180
    region = region_at(lon, (south + north) / 2, wide)
    eras = era_list(region)
    era = next((e for e in eras if e["from"] <= year < e["to"]), eras[-1])
    st = states(q, box, year, idx, levels) if has("polities") else []
    ents = countries_in(q, box)
    ev_box = box if west <= east else None  # events by box only for a view not across the date line
    ev = longhistory.events(q, year - win, year + win, kinds, min_links, ev_box, limit=120, has_table=has("history_events"))
    if ev_box is None:
        ev = [x for x in ev if _in_box(x.get("lon"), x.get("lat"), box)]
    ev = sorted(ev, key=lambda x: (abs(x["year"] - year), -(x.get("links") or 0)))[:60]
    return {
        "year": year, "window": win, "box": list(box), "region": region, "wide": wide, "era": era, "eras": eras,
        "states": st[:25], "states_total": len(st),
        "weapons": weapons_here(box, year, region, st),
        "places": places_here(q, box, year, place_links) if has("geo_features") else {"loaded": False},
        "countries": ents,
        "people": people_here(q, ents, year) if has("long_series") else {"series": [], "total": None},
        "faith": faith_here(q, ents, year, box, min_links, has("history_events")),
        "events": [{k: x.get(k) for k in ("event_id", "kind", "title", "year", "when", "lat", "lon", "place", "url", "links", "deaths")}
                   for x in ev],
        "more": more_here(box, year, ents),
        "land": land_here(q, box, year) if has("geo_features") else {"loaded": False, "nations": []},
    }
