"""The Long history page: empires' sizes and borders over time, who ruled where, figures
over centuries, events far back, voyages, the eight factors and the big cycle.

Reads the warehouse tables polities, long_series, history_events (schema 1.8.0) and
history_rulers (1.15.0; a warehouse without them gives empty answers), the set-up in the
contract's history.yaml and the beginnings typed in in beginnings.yaml.
Years are whole numbers, negative for BC, with no year 0.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from typing import Callable

from worldmodel_contract import catalogue

Q = Callable[[str, list], list[dict]]

FIRST_YEAR, LAST_YEAR = -3400, 2024
EVENT_KINDS = {"war": "Wars", "battle": "Battles", "siege": "Sieges", "revolution": "Revolutions", "treaty": "Treaties",
               "epidemic": "Epidemics", "famine": "Famines", "earthquake": "Earthquakes", "volcano": "Volcanic eruptions",
               "tsunami": "Tsunamis", "built": "Built (famous buildings and great works)", "city": "Cities founded",
               "religion": "Religions and beliefs", "writing": "Writing", "language": "Languages"}
TYPED_KINDS = ("religion", "writing", "language")  # kinds with typed-in beginnings (beginnings.yaml)


def year_label(y: int | None) -> str:
    if y is None:
        return ""
    return f"{-y:,} BC" if y < 0 else (f"AD {y}" if y < 1000 else str(y))


def strip(name: str | None) -> str:
    return (name or "").strip().strip("()").strip()


# ----------------------------------------------------------------------------- what is loaded
def counts(q: Q, has: Callable[[str], bool]) -> dict:
    out = {}
    for t in ("polities", "long_series", "history_events", "history_rulers"):
        out[t] = q(f"SELECT count(*) AS n FROM {t}", [])[0]["n"] if has(t) else 0
    return out


def overview(q: Q, has: Callable[[str], bool]) -> dict:
    """The page's set-up with each power's span and peak from the borders."""
    h = catalogue.history()
    powers = catalogue.history_powers()
    spans: dict[str, dict] = {}
    if has("polities"):
        for pid, p in powers.items():
            names = p.get("polities") or []
            if not names:
                continue
            r = q(f"""SELECT min(from_year) AS f, max(to_year) AS t, max(area_km2) AS peak,
                         arg_max(from_year, area_km2) AS peak_year FROM polities
                      WHERE name IN ({', '.join('?' * len(names))})""", names)[0]
            if r["f"] is not None:
                spans[pid] = {"from": r["f"], "to": r["t"], "peak_km2": r["peak"], "peak_year": r["peak_year"]}
    out_powers = []
    for pid, p in powers.items():
        out_powers.append({"id": pid, "name": p["name"], "era": p["era"], "group": p.get("group"), "entity": p.get("entity"),
                           "colour": p.get("colour"), "wikipedia": p.get("wikipedia"), "has_borders": pid in spans,
                           **spans.get(pid, {})})
    return {
        "counts": counts(q, has),
        "powers": out_powers,
        "dynasties": [d["id"] for d in h["china_dynasties"]],
        "regions": [{"id": r["id"], "name": r["name"]} for r in h["regions"]],
        "pacific": {"id": h["pacific"]["id"], "name": h["pacific"]["name"], "note": h["pacific"]["note"]},
        "series": h["series"],
        "factors": h["factors"],
        "stages": h["cycle"]["stages"],
        "event_kinds": EVENT_KINDS,
        "voyages": [{"id": v["id"], "name": v["name"], "who": v["who"], "power": v.get("power"),
                     "from": v["stops"][0][0], "to": v["stops"][-1][0]} for v in h["voyages"]],
    }


# ----------------------------------------------------------------------------- sizes and shapes
def _power(pid: str) -> dict:
    p = catalogue.history_powers().get(pid)
    if p is None:
        raise KeyError(pid)
    return p


def _rows_of(q: Q, names: list[str], geo: bool = False) -> list[dict]:
    if not names:
        return []
    cols = "polity_key, name, from_year, to_year, area_km2, composite, member_of, wikipedia, lat, lon, west, south, east, north"
    return q(f"SELECT {cols}{', geojson' if geo else ''} FROM polities WHERE name IN ({', '.join('?' * len(names))}) "
             "ORDER BY from_year, area_km2 DESC", names)


def frames(rows: list[dict]) -> list[dict]:
    """The power's shape over time: for each stretch of years, the largest of its rows alive
    then (a composite where there is one). Neighbouring years with the same row are joined."""
    if not rows:
        return []
    lo, hi = min(r["from_year"] for r in rows), max(r["to_year"] for r in rows)
    out: list[dict] = []
    # Walk the years where something starts or ends; between two such years nothing changes.
    edges = sorted({r["from_year"] for r in rows} | {r["to_year"] + 1 for r in rows})
    for a, b in zip(edges, edges[1:]):
        alive = [r for r in rows if r["from_year"] <= a <= r["to_year"]]
        if not alive:
            continue
        best = max(alive, key=lambda r: r["area_km2"] or 0)
        if out and out[-1]["key"] == best["polity_key"] and out[-1]["to"] == a - 1:
            out[-1]["to"] = b - 1
        else:
            out.append({"key": best["polity_key"], "name": best["name"], "from": a, "to": b - 1,
                        "area_km2": round(best["area_km2"] or 0)})
    return [f for f in out if lo <= f["from"] <= hi]


def sizes(q: Q, ids: list[str]) -> list[dict]:
    """Land area over time for each power: points where it changes (draw as steps)."""
    out = []
    for pid in ids:
        try:
            p = _power(pid)
        except KeyError:
            continue
        fr = frames(_rows_of(q, p.get("polities") or []))
        pts: list[list[float]] = []
        for f in fr:
            if pts and pts[-1][0] < f["from"] - 1:
                pts.append([pts[-1][0] + 1, None])  # a gap: the power did not exist for a while
            pts.append([f["from"], f["area_km2"]])
            pts.append([f["to"], f["area_km2"]])
        out.append({"id": pid, "name": p["name"], "colour": p.get("colour"), "group": p.get("group"), "points": pts})
    return out


def shape(q: Q, key: str) -> dict | None:
    r = q("SELECT polity_key, name, from_year, to_year, area_km2, member_of, wikipedia, geojson FROM polities "
          "WHERE polity_key = ?", [key])
    if not r:
        return None
    r = r[0]
    return {"type": "Feature", "geometry": json.loads(r["geojson"]),
            "properties": {"key": r["polity_key"], "name": strip(r["name"]), "from": r["from_year"], "to": r["to_year"],
                           "area_km2": round(r["area_km2"] or 0),
                           "label": f"<b>{strip(r['name'])}</b><br/>{year_label(r['from_year'])} to {year_label(r['to_year'])}"
                                    f"<br/>{(r['area_km2'] or 0) / 1e6:.2f} million km²"}}


def expansion(q: Q, pid: str, most: int = 24) -> dict:
    """Up to `most` of the power's shapes, evenly spread over its life (its peak always in),
    oldest on top, each coloured on the map by its first year: the land it gained, when."""
    p = _power(pid)
    fr = frames(_rows_of(q, p.get("polities") or []))
    if not fr:
        return {"type": "FeatureCollection", "features": []}
    peak = max(fr, key=lambda f: f["area_km2"])
    if len(fr) > most:
        step = (len(fr) - 1) / (most - 1)
        keep = {fr[round(i * step)]["key"] for i in range(most)} | {peak["key"]}
        fr = [f for f in fr if f["key"] in keep]
    feats = []
    for f in sorted(fr, key=lambda f: -f["from"]):  # newest first, so the oldest is drawn last, on top
        s = shape(q, f["key"])
        if s:
            s["properties"].update({"from": f["from"], "to": f["to"], "sort": -f["from"]})
            feats.append(s)
    return {"type": "FeatureCollection", "features": feats}


def world(q: Q, year: int, geometry: bool = True, idx: dict | None = None, nations: bool = False) -> dict:
    """Every state alive in a year (the parts, not the composites), named by the empire
    they belong to, for the World-in-year map. Without geometry, only the properties (the
    map asks for the shapes it does not have yet with shapes())."""
    found = q(f"""SELECT polity_key, name, member_of, from_year, to_year, area_km2, wikidata{', geojson' if geometry else ''}
                  FROM polities WHERE NOT composite AND from_year <= ? AND to_year >= ? ORDER BY area_km2 DESC""", [year, year])
    # The empires' own Wikidata ids, for their rulers (a part names its empire, not its id).
    whole_ids = {strip(r["name"]): r["wikidata"] for r in q(
        "SELECT name, wikidata FROM polities WHERE composite AND from_year <= ? AND to_year >= ?", [year, year])} if idx else {}
    feats = []
    for r in found:
        whole = strip(r["member_of"]) or strip(r["name"])
        ruler = ""
        if idx:
            rs = rulers_of(idx, year, [strip(r["name"]), whole], [r["wikidata"], whole_ids.get(whole)])
            if rs:
                ruler = f"<br/>Ruler: {_esc(rs[0]['name'])} ({rs[0]['when']})"
        feats.append({"type": "Feature", "geometry": json.loads(r["geojson"]) if geometry else None, "properties": {
            "key": r["polity_key"], "name": strip(r["name"]), "whole": whole, "hue": _hue(whole),
            "label": f"<b>{strip(r['name'])}</b>" + (f"<br/>part of {whole}" if whole != strip(r["name"]) else "")
                     + f"<br/>{year_label(r['from_year'])} to {year_label(r['to_year'])} with these borders"
                     + f"<br/>{(r['area_km2'] or 0) / 1e6:.2f} million km²" + ruler}})
    if nations:
        feats += nation_features(q, year, geometry)
    return {"type": "FeatureCollection", "features": feats, "year": year}


# ----------------------------------------------------------------------------- typed-in nations
NATION = "fp:"  # key prefix of the typed-in North American nations (first_peoples.yaml)


def nation_features(q: Q, year: int, geometry: bool = False) -> list[dict]:
    """The typed-in nations alive in a year, shaped like world()'s states. `approx` marks them, so
    the map draws them paler: their borders were never fixed lines."""
    fp = catalogue.first_peoples()
    out = []
    for n in fp["nations"]:
        if not n["from"] <= year <= n["to"]:
            continue
        fam = fp["families"][n["family"]]["name"]
        out.append({"type": "Feature", "geometry": nation_shape(q, n) if geometry else None, "properties": {
            "key": NATION + n["id"], "name": n["name"], "whole": n["name"], "hue": _hue(n["name"]), "approx": True,
            "label": f"<b>{_esc(n['name'])}</b><br/>about {year_label(n['from'])} to {year_label(n['to'])}"
                     f"<br/>{_esc(fam)} languages; most food from {n['food']}"
                     f"<br/><span style=\"opacity:.7\">Typed in; the area is approximate</span>"}})
    return out


def nation_shape(q: Q, n: dict) -> dict:
    """A typed-in nation's area: the biggest Native Land Digital territory whose name holds one of
    its names, else a circle around its place."""
    for m in n.get("match") or []:
        try:
            got = q("""SELECT geojson FROM geo_features WHERE layer_id = 'native_territories' AND lower(name) LIKE ?
                       ORDER BY TRY_CAST(json_extract_string(props, '$.km2') AS DOUBLE) DESC NULLS LAST LIMIT 1""",
                    [f"%{m.lower()}%"])
        except Exception:  # noqa: BLE001 - a warehouse without geo_features
            got = []
        if got:
            return json.loads(got[0]["geojson"])
    return circle(n["lon"], n["lat"], n["radius_km"])


def circle(lon: float, lat: float, km: float, points: int = 48) -> dict:
    ring = []
    for i in range(points + 1):
        a = 2 * math.pi * (i % points) / points
        dlat = km / 111.32 * math.sin(a)
        dlon = km / (111.32 * max(0.2, math.cos(math.radians(lat)))) * math.cos(a)
        ring.append([round(lon + dlon, 3), round(lat + dlat, 3)])
    return {"type": "Polygon", "coordinates": [ring]}


def _esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def shapes(q: Q, keys: list[str]) -> dict[str, dict]:
    """Geometries by polity key."""
    if not keys:
        return {}
    typed = {n["id"]: n for n in catalogue.first_peoples()["nations"]}
    out = {k: nation_shape(q, typed[k[len(NATION):]]) for k in keys if k.startswith(NATION) and k[len(NATION):] in typed}
    rest = [k for k in keys if not k.startswith(NATION)]
    if rest:
        out.update({r["polity_key"]: json.loads(r["geojson"]) for r in q(
            "SELECT polity_key, geojson FROM polities WHERE polity_key IN (SELECT unnest(?))", [rest])})
    return out


def _hue(name: str) -> int:
    """A steady colour (0-359) per empire name, so one empire keeps its colour from year to year."""
    h = 0
    for ch in name:
        h = (h * 31 + ord(ch)) % 360
    return h


# ----------------------------------------------------------------------------- who ruled where
def ruled(q: Q, step: int = 10) -> dict:
    """For each region (and the Pacific), who held the most land there, period by period."""
    h = catalogue.history()
    regions = [*h["regions"], {**h["pacific"]}]
    found = q(f"""
        WITH years AS (SELECT range AS y FROM range({FIRST_YEAR}, {LAST_YEAR + 1}, ?))
        SELECT region, y, coalesce(nullif(trim(BOTH '()' FROM member_of), ''), name) AS who, sum(area_km2) AS area
        FROM years JOIN polities ON from_year <= y AND to_year >= y
        WHERE NOT composite AND region IS NOT NULL
        GROUP BY ALL""", [step])
    best: dict[tuple[str, int], tuple[str, float]] = {}
    for r in found:
        k = (r["region"], r["y"])
        if k not in best or (r["area"] or 0) > best[k][1]:
            best[k] = (r["who"], r["area"] or 0)
    china = {strip(n) for d in catalogue.history_powers().values() if d.get("group") == "china" for n in d.get("polities") or []}
    out = []
    for reg in regions:
        segs: list[dict] = []
        for y in range(FIRST_YEAR, LAST_YEAR + 1, step):
            b = best.get((reg["id"], y))
            if b is None:
                continue
            if segs and segs[-1]["name"] == b[0] and segs[-1]["to"] >= y - step:
                segs[-1]["to"] = min(y + step - 1, LAST_YEAR)
                segs[-1]["area_km2"] = max(segs[-1]["area_km2"], round(b[1]))
            else:
                segs.append({"name": b[0], "from": y, "to": min(y + step - 1, LAST_YEAR), "area_km2": round(b[1]),
                             "hue": _hue(b[0]), "china": b[0] in china})
        out.append({"id": reg["id"], "name": reg["name"], "note": reg.get("note"), "segments": segs})
    return {"step": step, "regions": out}


# ----------------------------------------------------------------------------- long-run figures
def region_members() -> dict[str, set[str]]:
    """Countries in each region (and the Pacific), from UN M49 groups plus the adds and drops."""
    h = catalogue.history()
    by_group: dict[str, set[str]] = defaultdict(set)
    for m in catalogue.memberships():
        by_group[m["group_id"]].add(m["member_id"])
    out = {}
    for r in [*h["regions"], h["pacific"]]:
        s: set[str] = set()
        for g in r.get("groups", []):
            s |= by_group.get(g, set())
        s |= set(r.get("add", []))
        s -= set(r.get("drop", []))
        out[r["id"]] = s
    return out


def series(q: Q, entities: list[str], series_ids: list[str], start: int | None = None, end: int | None = None) -> list[dict]:
    if not entities or not series_ids:
        return []
    meta = catalogue.history()["series"]
    where, params = ["entity_id IN (SELECT unnest(?))", "series_id IN (SELECT unnest(?))"], [entities, series_ids]
    if start is not None:
        where.append("year >= ?")
        params.append(start)
    if end is not None:
        where.append("year <= ?")
        params.append(end)
    found = q(f"SELECT entity_id, series_id, year, value, source_id FROM long_series WHERE {' AND '.join(where)} "
              "ORDER BY entity_id, series_id, year", params)
    grouped: dict[tuple[str, str], list] = defaultdict(list)
    for r in found:
        grouped[(r["entity_id"], r["series_id"])].append([r["year"], r["value"]])
    names = {e.entity_id: e.short_name or e.name for e in catalogue.entities().values()}
    return [{"entity": e, "entity_name": names.get(e, e), "series": s, "name": meta.get(s, {}).get("name", s),
             "unit": meta.get(s, {}).get("unit", ""), "source": meta.get(s, {}).get("source", ""),
             "note": meta.get(s, {}).get("note"), "points": pts} for (e, s), pts in grouped.items()]


def regional_population(q: Q) -> list[dict]:
    """People in each region over time: the sum of its countries in the years where nearly all
    of them have a figure (HYDE gives every country the same years)."""
    members = region_members()
    names = {r["id"]: r["name"] for r in [*catalogue.history()["regions"], catalogue.history()["pacific"]]}
    found = q("SELECT entity_id, year, value FROM long_series WHERE series_id = 'population'", [])
    by: dict[str, dict[int, list[float]]] = {rid: defaultdict(list) for rid in members}
    of = {e: rid for rid, s in members.items() for e in s}
    for r in found:
        rid = of.get(r["entity_id"])
        if rid:
            by[rid][r["year"]].append(r["value"])
    out = []
    for rid, years in by.items():
        if not years:
            continue
        most = max(len(v) for v in years.values())
        pts = [[y, sum(v)] for y, v in sorted(years.items()) if len(v) >= 0.8 * most]
        out.append({"id": rid, "name": names[rid], "points": pts, "countries": most})
    return out


def events(q: Q, start: int | None = None, end: int | None = None, kinds: list[str] | None = None, min_links: int = 5,
           bbox: tuple[float, float, float, float] | None = None, region: str | None = None, entity: str | None = None,
           limit: int = 400, has_table: bool = True) -> list[dict]:
    """Events and beginnings in a span of years, the best-known first up to the limit, then in
    year order. The typed-in beginnings (religions, writing, languages) are added to what
    the warehouse holds, and win over Wikidata's copy of the same thing; they are left out
    when asking for one country or region (they carry neither)."""
    found: list[dict] = []
    if has_table:
        where, params = ["(links IS NULL OR links >= ?)"], [min_links]
        if start is not None:
            where.append("coalesce(end_year, year) >= ?")
            params.append(start)
        if end is not None:
            where.append("year <= ?")
            params.append(end)
        if kinds:
            where.append("kind IN (SELECT unnest(?))")
            params.append(kinds)
        else:
            where.append("kind <> 'invention'")  # Wikidata's inventions belong on the Inventions page
        if bbox:
            w, s, e, n = bbox
            where.append("lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?")
            params += [w, e, s, n]
        if region:
            where.append("region = ?")
            params.append(region)
        if entity:
            where.append("entity_id = ?")
            params.append(entity)
        # The most notable first: Wikipedias with an article, then deaths (NOAA's have no article count).
        found = q(f"""SELECT event_id, kind, title, year, end_year, month, day, lat, lon, place, entity_id, region, deaths,
                             size, size_unit, links, url, source_id FROM history_events WHERE {' AND '.join(where)}
                      ORDER BY coalesce(links, 0) + coalesce(ln(1 + deaths), 0) * 2 DESC, year LIMIT ?""", [*params, limit])
    typed = [] if region or entity else typed_beginnings(start, end, kinds, bbox)
    if typed:
        dup = {t["wikidata"] for t in typed if t.get("wikidata")}
        found = [r for r in found if r["event_id"].removeprefix("wd:") not in dup]
    out = []
    for r in [*found, *typed]:
        r.pop("wikidata", None)
        r.setdefault("about", False)
        r.setdefault("note", None)
        r["when"] = ("about " if r["about"] else "") + year_label(r["year"]) \
            + (f" to {year_label(r['end_year'])}" if r["end_year"] and r["end_year"] != r["year"] else "")
        out.append(r)
    return sorted(out, key=lambda r: r["year"])


def typed_beginnings(start: int | None = None, end: int | None = None, kinds: list[str] | None = None,
                     bbox: tuple[float, float, float, float] | None = None) -> list[dict]:
    """The beginnings typed in in beginnings.yaml, in the shape of an event."""
    out = []
    for b in catalogue.beginnings()["beginnings"]:
        y, last = int(b["year"]), int(b.get("end_year") or b["year"])
        if (start is not None and last < start) or (end is not None and y > end) or (kinds and b["kind"] not in kinds):
            continue
        if bbox and not (bbox[0] <= b["lon"] <= bbox[2] and bbox[1] <= b["lat"] <= bbox[3]):
            continue
        out.append({"event_id": f"bg:{b['key']}", "kind": b["kind"], "title": b["title"], "year": y,
                    "end_year": b.get("end_year"), "month": None, "day": None, "lat": b["lat"], "lon": b["lon"],
                    "place": b.get("place"), "entity_id": None, "region": None, "deaths": None, "size": None,
                    "size_unit": None, "links": None, "url": f"https://en.wikipedia.org/wiki/{b['wiki']}" if b.get("wiki") else None,
                    "source_id": "typed_in", "about": bool(b.get("about")), "note": b.get("note"),
                    "wikidata": b.get("wikidata")})
    # First peoples of North America (first_peoples.yaml): treaties, battles, massacres and removals typed in
    for e in catalogue.first_peoples()["events"]:
        y, last = int(e["year"]), int(e["end_year"])
        if (start is not None and last < start) or (end is not None and y > end) or (kinds and e["kind"] not in kinds):
            continue
        if bbox and not (bbox[0] <= e["lon"] <= bbox[2] and bbox[1] <= e["lat"] <= bbox[3]):
            continue
        out.append({"event_id": f"fp:{e['id']}", "kind": e["kind"], "title": e["title"], "year": y,
                    "end_year": last if last != y else None, "month": None, "day": None, "lat": e["lat"], "lon": e["lon"],
                    "place": e.get("place"), "entity_id": None, "region": None, "deaths": e.get("deaths"), "size": None,
                    "size_unit": None, "links": None, "url": f"https://en.wikipedia.org/wiki/{e['wiki']}" if e.get("wiki") else None,
                    "source_id": "typed_in", "about": False, "note": None, "wikidata": None})
    return out


# ----------------------------------------------------------------------------- rulers
def ruler_index(q: Q, has: Callable[[str], bool]) -> dict:
    """Every ruler, by the state's Wikidata id and by its name in lower case, for matching to
    the borders (kept by the caller until the build changes)."""
    by_qid: dict[str, list[dict]] = defaultdict(list)
    by_name: dict[str, list[dict]] = defaultdict(list)
    if not has("history_rulers"):
        return {"by_qid": {}, "by_name": {}, "aliases": {}}
    for r in q("""SELECT person, name, post, over_qid, over_name, from_year, to_year, links, url FROM history_rulers
                  ORDER BY from_year""", []):
        by_qid[r["over_qid"]].append(r)
    # A reign with no end runs to the next ruler's start over the same state (or its own year).
    for rows in by_qid.values():
        starts = sorted({r["from_year"] for r in rows})
        for r in rows:
            if r["to_year"] is None:
                later = [y for y in starts if y > r["from_year"]]
                r["to_year"] = later[0] if later and later[0] - r["from_year"] <= 80 else None
                r["open"] = True
            if r["over_name"]:
                by_name[r["over_name"].lower()].append(r)
    # Border names (or ~parts of names) -> the state ids whose rulers count for them.
    aliases: dict[str, list[str]] = defaultdict(list)
    for qid, names in catalogue.beginnings()["ruler_states"].items():
        for n in names:
            aliases[n.lower()].append(qid)
    return {"by_qid": dict(by_qid), "by_name": dict(by_name), "aliases": dict(aliases)}


def _reigning(rows: list[dict], year: int) -> list[dict]:
    """Rulers whose reign takes in the year."""
    out = []
    for r in rows:
        end = r["to_year"] if r["to_year"] is not None else r["from_year"]
        if r["from_year"] <= year <= end:
            out.append(r)
    return out


def _ruler_cands(idx: dict, names: list[str], qids: list[str]) -> list[dict]:
    """Every reign (any year) of a state known by these border names and Wikidata ids, kept on the
    index: the World-in-year map asks for the same states year after year."""
    key = (tuple(n for n in names if n), tuple(x for x in qids if x))
    memo = idx.setdefault("_cands", {})
    got = memo.get(key)
    if got is not None:
        return got
    ids = set(key[1])
    low = [n.lower() for n in key[0]]
    for k, qs in idx["aliases"].items():
        if any((k[1:] in n) if k.startswith("~") else k == n for n in low):
            ids.update(qs)
    cands: list[dict] = []
    for qid in ids:
        cands += idx["by_qid"].get(qid, [])
    # A ruler's state name found whole-word inside a border name: every stretch of the name that
    # starts and ends on a word edge, looked up (as re.search(rf"\b{name}\b") would match, without
    # trying each of the thousands of names in turn).
    found: set[str] = set()
    for n in low:
        if len(n) >= 4 and n in idx["by_name"]:
            found.add(n)
        edges = [m.start() for m in _EDGE.finditer(n)]
        for i, a in enumerate(edges):
            for b in edges[i + 1:]:
                part = n[a:b]
                if len(part) >= 4 and part in idx["by_name"]:
                    found.add(part)
    for over in sorted(found):
        cands += idx["by_name"][over]
    if len(memo) > 20000:
        memo.clear()
    memo[key] = cands
    return cands


_EDGE = re.compile(r"\b")


def rulers_of(idx: dict, year: int, names: list[str], qids: list[str]) -> list[dict]:
    """Rulers in a year of a state known by these border names and Wikidata ids: by the same
    id, by the state's own name inside a border name ("Sweden" in "Kingdom of Sweden"), or by
    beginnings.yaml's ruler_states. The best-known first, one per person."""
    if not idx["by_qid"]:
        return []
    cands = _ruler_cands(idx, names, qids)
    seen, out = set(), []
    # A queen's husband who was king by marriage ("jure uxoris") comes after the queen.
    for r in sorted(_reigning(cands, year), key=lambda r: ("uxoris" in (r["post"] or ""), -(r["links"] or 0))):
        if r["person"] in seen:
            continue
        seen.add(r["person"])
        to = None if r.get("open") else r["to_year"]
        out.append({"name": r["name"], "post": r["post"], "from": r["from_year"], "to": to,
                    "when": ("from " if to is None else "") + year_label(r["from_year"]) + (f" to {year_label(to)}" if to else ""),
                    "url": r["url"], "links": r["links"]})
    return out


def rulers_in(q: Q, idx: dict, year: int, most: int = 6, names: list[str] | None = None) -> list[dict]:
    """The rulers of the biggest states alive in a year (by the land of all their parts), and
    of any states asked for by name, for the strip under the World-in-year map."""
    rows = q("""SELECT name, member_of, wikidata, area_km2 FROM polities
                WHERE from_year <= ? AND to_year >= ? ORDER BY area_km2 DESC""", [year, year])
    wholes: dict[str, dict] = {}
    for r in rows:
        whole = strip(r["member_of"]) if not r["name"].startswith("(") and r["member_of"] else strip(r["name"])
        w = wholes.setdefault(whole, {"state": whole, "area_km2": 0.0, "names": set(), "qids": set()})
        if not r["name"].startswith("("):
            w["area_km2"] += r["area_km2"] or 0
        w["names"].update({strip(r["name"]), whole})
        w["qids"].add(r["wikidata"])
    want = {n.lower() for n in names or []}
    out = []
    for w in sorted(wholes.values(), key=lambda w: -w["area_km2"]):
        picked = w["state"].lower() in want
        if len(out) >= most and not picked:
            continue
        rs = rulers_of(idx, year, sorted(w["names"]), sorted(x for x in w["qids"] if x))
        if rs:
            out.append({"state": w["state"], "area_km2": w["area_km2"], "hue": _hue(w["state"]), "rulers": rs[:2]})
    return out


def power_rulers(q: Q, idx: dict, pid: str, most: int = 80) -> list[dict]:
    """Every known ruler of a power's states over its years, in order (the best-known when
    there are more than `most`)."""
    names = _power(pid).get("polities") or []
    if not names or not idx["by_qid"]:
        return []
    rows = q(f"""SELECT name, wikidata, from_year, to_year FROM polities WHERE name IN ({', '.join('?' * len(names))})""", names)
    if not rows:
        return []
    seen: dict[str, dict] = {}
    spans = sorted({(r["from_year"], r["to_year"], r["name"], r["wikidata"]) for r in rows})
    for f, t, name, qid in spans:
        for y in range(f, t + 1, max(1, (t - f) // 40 or 1)):
            for r in rulers_of(idx, y, [name], [qid]):
                seen.setdefault(f"{r['name']}|{r['from']}", r)
    out = sorted(seen.values(), key=lambda r: -(r["links"] or 0))[:most]
    return sorted(out, key=lambda r: r["from"])


def voyages(power: str | None = None) -> list[dict]:
    out = []
    for v in catalogue.history()["voyages"]:
        if power and v.get("power") != power:
            continue
        out.append({**v, "stops": [{"year": s[0], "place": s[1], "lat": s[2], "lon": s[3]} for s in v["stops"]]})
    return out


def power_card(q: Q, pid: str, has: Callable[[str], bool], min_links: int = 5, idx: dict | None = None) -> dict:
    p = _power(pid)
    rows = _rows_of(q, p.get("polities") or []) if has("polities") else []
    fr = frames(rows)
    box = None
    if rows:
        box = [min(r["west"] for r in rows), min(r["south"] for r in rows), max(r["east"] for r in rows),
               max(r["north"] for r in rows)]
    span = (fr[0]["from"], fr[-1]["to"]) if fr else (None, None)
    ev = []
    if box and has("history_events"):
        ev = events(q, span[0], span[1], None, min_links, tuple(box), limit=120)  # type: ignore[arg-type]
    rulers = power_rulers(q, idx, pid) if idx and rows else []
    peak = max(fr, key=lambda f: f["area_km2"]) if fr else None
    return {"id": pid, "name": p["name"], "era": p["era"], "group": p.get("group"), "entity": p.get("entity"),
            "colour": p.get("colour"), "wikipedia": p.get("wikipedia"), "frames": fr, "bbox": box,
            "from": span[0], "to": span[1], "peak": peak, "events": ev, "voyages": voyages(pid),
            "sizes": sizes(q, [pid])[0]["points"] if fr else [], "rulers": rulers}


def ruled_here(q: Q, lat: float, lon: float) -> list[dict]:
    """The states whose borders held a point (a capital), in time order: one line per state
    and stretch of years."""
    cands = q("""SELECT polity_key, name, member_of, from_year, to_year, geojson FROM polities
                 WHERE NOT composite AND west <= ? AND east >= ? AND south <= ? AND north >= ? ORDER BY from_year""",
              [lon, lon, lat, lat])
    spans: list[dict] = []
    for r in cands:
        if not _inside(json.loads(r["geojson"]), lon, lat):
            continue
        who = strip(r["member_of"]) or strip(r["name"])
        if spans and spans[-1]["name"] == who and spans[-1]["to"] >= r["from_year"] - 1:
            spans[-1]["to"] = max(spans[-1]["to"], r["to_year"])
        else:
            spans.append({"name": who, "part": strip(r["name"]), "from": r["from_year"], "to": r["to_year"], "hue": _hue(who)})
    return spans


def _inside(geometry: dict, x: float, y: float) -> bool:
    polys = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    for poly in polys:
        if _in_ring(poly[0], x, y) and not any(_in_ring(h, x, y) for h in poly[1:]):
            return True
    return False


def _in_ring(ring: list, x: float, y: float) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


# ----------------------------------------------------------------------------- then and now
WORLD_LAND_KM2 = 134_000_000  # the world's land without Antarctica
MEASURES = {"output": "Share of world output", "people": "Share of world people", "land": "Share of the world's land"}


def then_and_now(q: Q, measure: str, ids: list[str]) -> dict:
    """Each power's share of the world (%) over time, with its peak: output and people from
    its core country's long-run figures (Maddison, HYDE), land from its borders."""
    powers = catalogue.history_powers()
    ids = [i for i in ids if i in powers]
    out = []
    if measure == "land":
        for s in sizes(q, ids):
            pts = [[y, round(100 * v / WORLD_LAND_KM2, 2) if v is not None else None] for y, v in s["points"]]
            out.append({"id": s["id"], "points": pts})
    else:
        ents = sorted({powers[i]["entity"] for i in ids if powers[i].get("entity")} | {"world"})
        need = ["population"] if measure == "people" else ["population", "gdp_per_capita"]
        found = q("SELECT entity_id, series_id, year, value FROM long_series WHERE entity_id IN (SELECT unnest(?)) "
                  "AND series_id IN (SELECT unnest(?)) ORDER BY year", [ents, need])
        pts: dict[tuple[str, str], list[tuple[int, float]]] = defaultdict(list)
        for r in found:
            pts[(r["entity_id"], r["series_id"])].append((r["year"], r["value"]))

        def amount(e: str, y: int) -> float | None:
            vals = [_interp(pts.get((e, s), []), y) for s in need]
            return math.prod(vals) if all(v is not None for v in vals) else None  # type: ignore[arg-type]

        for i in ids:
            e = powers[i].get("entity")
            if not e:
                continue
            own = pts.get((e, need[-1]), [])
            line = []
            for y, _ in own:
                a, w = amount(e, y), amount("world", y)
                if a is not None and w:
                    line.append([y, round(100 * a / w, 2)])
            out.append({"id": i, "points": line})
    for line in out:
        good = [p for p in line["points"] if p[1] is not None]
        line["peak"] = max(good, key=lambda p: p[1]) if good else None
        line["name"] = powers[line["id"]]["name"]
        line["colour"] = powers[line["id"]].get("colour")
    return {"measure": measure, "name": MEASURES.get(measure, measure), "lines": out,
            "note": ("Output and people are the core country's figures (Britain for the British Empire, Italy for Rome), "
                     "so an empire's colonies are not in them; land ruled is from the borders and includes them.")}


# ----------------------------------------------------------------------------- the eight factors
def _interp(points: list[tuple[int, float]], year: int) -> float | None:
    """The value in a year, drawn straight between known years; none outside them."""
    if not points or year < points[0][0] or year > points[-1][0]:
        return None
    for (y0, v0), (y1, v1) in zip(points, points[1:]):
        if y0 <= year <= y1:
            return v0 if y1 == y0 else v0 + (v1 - v0) * (year - y0) / (y1 - y0)
    return points[-1][1] if points[-1][0] == year else None


def _complete_to(counts: dict[int, int], slack: int = 0, back: int = 60) -> int | None:
    """The last year with as many parts as the fullest year of the last `back` years, less `slack`. A later year has only some
    of them, so a share or an average of them would jump for no reason in the world."""
    if not counts:
        return None
    last = max(counts)
    full = max(n for y, n in counts.items() if y >= last - back)
    return max(y for y, n in counts.items() if n >= full - slack)


def factors(q: Q, start: int = 1500, step: int = 10) -> dict:
    """Each factor as each country's share of the group's total (0-1), and the index: the
    average of the factors a country has that year (at least three). Each line ends at the last year with every country,
    the index at the last with all its factors but one: only three of the seven have figures for the newest years."""
    h = catalogue.history()
    countries = h["factor_countries"]
    need = sorted({s for f in h["factors"] for s in f.get("series", [])})
    found = q("""SELECT entity_id, series_id, year, value FROM long_series
                 WHERE entity_id IN (SELECT unnest(?)) AND series_id IN (SELECT unnest(?)) AND year >= ? ORDER BY year""",
              [countries, need, start - 200])
    pts: dict[tuple[str, str], list[tuple[int, float]]] = defaultdict(list)
    last_year = start
    for r in found:
        pts[(r["entity_id"], r["series_id"])].append((r["year"], r["value"]))
        last_year = max(last_year, r["year"])
    years = list(range(start, last_year + 1, step))
    if years and years[-1] != last_year:
        years.append(last_year)
    shares: dict[str, dict[str, dict[int, float]]] = {}
    for f in h["factors"]:
        per: dict[str, dict[int, float]] = defaultdict(dict)
        if f.get("periods"):
            for y in years:
                got = {c: 0.0 for c in countries}
                for p in h[f["periods"]]:
                    if p["from"] <= y <= p["to"] and p["entity"] in got:
                        got[p["entity"]] += (1.0 if p["rank"] == 1 else 0.5) * p.get("weight", 1)
                total = sum(got.values())
                if total:
                    for c, v in got.items():
                        per[c][y] = v / total
        elif f.get("series"):
            raws: dict[int, dict[str, float]] = {}
            for y in years:
                raw = {}
                for c in countries:
                    vals = [_interp(pts.get((c, s), []), y) for s in f["series"]]
                    if all(v is not None for v in vals):
                        raw[c] = math.prod(vals)  # type: ignore[arg-type]
                if len(raw) >= 3 and sum(raw.values()) > 0:
                    raws[y] = raw
            to = _complete_to({y: len(raw) for y, raw in raws.items()})
            for y, raw in raws.items():
                if y <= to:
                    total = sum(raw.values())
                    for c, v in raw.items():
                        per[c][y] = v / total
        shares[f["id"]] = per
    counts = {y: n for y in years if (n := sum(any(y in d for d in shares[f].values()) for f in shares)) >= 3}
    index_to = _complete_to(counts, slack=1)
    index: dict[str, dict[int, float]] = defaultdict(dict)
    for c in countries:
        for y in counts:
            vals = [shares[f][c][y] for f in shares if y in shares[f].get(c, {})]
            if len(vals) >= 3 and y <= index_to:
                index[c][y] = sum(vals) / len(vals)
    names = {e.entity_id: e.short_name or e.name for e in catalogue.entities().values()}

    def lines(d: dict[str, dict[int, float]]) -> list[dict]:
        return [{"entity": c, "name": names.get(c, c), "points": [[y, round(v, 4)] for y, v in sorted(d[c].items())]}
                for c in countries if d.get(c)]

    return {"countries": countries, "years": years,
            "factors": [{**{k: f[k] for k in ("id", "name", "how")}, "lines": lines(shares[f["id"]])} for f in h["factors"]],
            "index": lines(index), "index_to": index_to,
            "note": "Rebuilt from free data: a copy of Ray Dalio's eight measures of a country's strength, not his own figures."
                    + (f" The index stops at {index_to}: after that too few of the factors have figures." if index_to and index_to < years[-1] else "")}


# ----------------------------------------------------------------------------- the big cycle
CYCLE_INDICATORS = {"debt": "govt_debt_gdp", "growth": "gdp_growth", "inflation": "inflation", "top10": "wid_income_top10"}


def cycle(q: Q, entities: list[str], this_year: int) -> list[dict]:
    """A rough placing of each country in the six stages, by simple rules on its latest
    figures, with the reasons. Not Dalio's own placing."""
    h = catalogue.history()["cycle"]
    names = {e.entity_id: e.short_name or e.name for e in catalogue.entities().values()}
    out = []
    # every country and figure in one query, from each figure's first-ranked source only (one query per country
    # and figure before, mixing sources, so a year could be counted twice in the five-year average)
    by: dict[tuple[str, str], list[dict]] = {}
    if entities:
        for r in q("""WITH first AS (SELECT indicator_id, arg_min(source_id, rank) AS src FROM indicator_sources GROUP BY 1)
                      SELECT s.entity_id AS e, s.indicator_id AS i, year(s.period_start) AS y, s.value
                      FROM series s JOIN first f ON f.indicator_id = s.indicator_id AND f.src = s.source_id
                      WHERE s.entity_id IN (SELECT unnest(?)) AND s.indicator_id IN (SELECT unnest(?)) AND s.breakdown = ''
                        AND s.variant = 'central' AND s.freq = 'A' AND s.status = 'E' AND s.value IS NOT NULL
                      ORDER BY s.period_start""", [list(entities), list(CYCLE_INDICATORS.values())]):
            by.setdefault((r["e"], r["i"]), []).append(r)
    for ent in entities:
        figs: dict[str, dict] = {}
        for key, ind in CYCLE_INDICATORS.items():
            found = by.get((ent, ind))
            if found:
                figs[key] = {"latest": found[-1]["value"], "year": found[-1]["y"],
                             "avg5": sum(r["value"] for r in found[-5:]) / len(found[-5:]),
                             "ten_ago": next((r["value"] for r in found if r["y"] == found[-1]["y"] - 10), None)}
        began = h["order_began"].get(ent)
        stage, reasons = place(figs, (this_year - began) if began else None)
        out.append({"entity": ent, "name": names.get(ent, ent), "stage": stage, "reasons": reasons, "order_began": began,
                    "figures": {k: {"value": round(v["latest"], 1), "year": v["year"], "avg5": round(v["avg5"], 1)}
                                for k, v in figs.items()}})
    return out


def place(figs: dict[str, dict], age: int | None) -> tuple[int | None, list[str]]:
    """Points towards the later stages from debt, its rise, slow growth, high inflation and a
    wide income gap; the stage follows from the points and the age of the order."""
    if not figs:
        return None, ["No recent figures for debt, growth, inflation or the income gap."]
    reasons, pts = [], 0
    debt, growth, infl, top = (figs.get(k) for k in ("debt", "growth", "inflation", "top10"))
    if debt:
        d = debt["latest"]
        if d >= 100:
            pts += 2
            reasons.append(f"Government debt is {d:.0f}% of GDP ({debt['year']}): heavy.")
        elif d >= 70:
            pts += 1
            reasons.append(f"Government debt is {d:.0f}% of GDP ({debt['year']}): high.")
        else:
            reasons.append(f"Government debt is {d:.0f}% of GDP ({debt['year']}): moderate.")
        if debt["ten_ago"] is not None and d - debt["ten_ago"] >= 20:
            pts += 1
            reasons.append(f"Debt rose {d - debt['ten_ago']:.0f} points of GDP in ten years.")
    if growth:
        g = growth["avg5"]
        if g < 1.5:
            pts += 1
            reasons.append(f"Growth averaged {g:.1f}% a year over the last five years: slow.")
        elif g >= 5:
            pts -= 1
            reasons.append(f"Growth averaged {g:.1f}% a year over the last five years: fast.")
        else:
            reasons.append(f"Growth averaged {g:.1f}% a year over the last five years.")
    if infl and infl["avg5"] >= 10:
        pts += 1
        reasons.append(f"Inflation averaged {infl['avg5']:.0f}% a year over five years.")
    if top:
        t = top["latest"] * (100 if top["latest"] <= 1 else 1)
        if t >= 45:
            pts += 1
            reasons.append(f"The richest tenth get {t:.0f}% of income ({top['year']}): a wide gap.")
        else:
            reasons.append(f"The richest tenth get {t:.0f}% of income ({top['year']}).")
    if age is not None:
        reasons.append(f"The present order is {age} years old.")
    if age is not None and age < 10:
        stage = 1
    elif age is not None and age < 30 and pts <= 1:
        stage = 2
    elif pts <= 1:
        stage = 3
    elif pts <= 3:
        stage = 4
    else:
        stage = 5
    return stage, reasons
