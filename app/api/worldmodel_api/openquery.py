"""The query builder's engine: runs a query (worldmodel_contract.openquery) against the warehouse.

The rows come from one place (countries, regions, cities or a map layer's items), narrowed to the
countries and groups asked for and to a drawn area; each row then gets the figures the query
needs (its own, or the figures of the country it is in), the filters keep some, and the result is
grouped and added up if asked, worked-out figures added, sorted and cut to MAX_ROWS (the CSV has
them all). Saved queries, areas and the run history live in the user folder."""

from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import statistics
import threading
from collections import defaultdict
from datetime import date
from typing import Callable

from worldmodel_contract import layer_details as layers
from worldmodel_contract import openquery as spec_mod
from worldmodel_contract.openquery import SpecError, key, parse_key
from worldmodel_contract.schema import EVENT_KINDS

from worldmodel_api import hazards, userdata
from worldmodel_api import layer_details as layer_info

Q = Callable[..., list[dict]]
EARTH_KM = 6371.0
GROUP_PREFIX = "my_"
_lock = threading.Lock()


# ----------------------------------------------------------------------------- geometry
def km_between(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def _near_lon(lon: float, lon0: float) -> float:
    while lon - lon0 > 180:
        lon -= 360
    while lon0 - lon > 180:
        lon += 360
    return lon


def area_polygon(area: dict):
    """The area as a shapely polygon in degrees, longitudes kept next to its own centre (so it may
    run past 180°)."""
    from shapely.geometry import Polygon, box
    if area["kind"] == "box":
        w, e = area["w"], area["e"]
        if e < w:
            e += 360
        return box(w, area["s"], e, area["n"])
    if area["kind"] == "shape":
        pts = area["points"]
        lon0 = pts[0][0]
        return Polygon([(_near_lon(x, lon0), y) for x, y in pts]).buffer(0)
    lat, lon, km = area["lat"], area["lon"], area["km"]
    pts = []
    for i in range(72):  # a circle on the ground, point by point (destination formula)
        b = math.radians(i * 5)
        d = km / EARTH_KM
        p1 = math.radians(lat)
        p2 = math.asin(min(1, max(-1, math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))))
        l2 = math.radians(lon) + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
        pts.append((_near_lon(math.degrees(l2), lon), max(-89.9, min(89.9, math.degrees(p2)))))
    return Polygon(pts).buffer(0)


def inside_test(area: dict) -> Callable[[float, float], bool]:
    """A test for a point (lon, lat) inside the area."""
    if area["kind"] == "circle":
        return lambda lon, lat: km_between(area["lat"], area["lon"], lat, lon) <= area["km"]
    if area["kind"] == "box":
        test = layer_info.in_box(f"{area['w']},{area['s']},{area['e']},{area['n']}")
        return test or (lambda lon, lat: False)
    from shapely.geometry import Point
    from shapely.prepared import prep
    poly = area_polygon(area)
    pp = prep(poly)
    lon0 = poly.centroid.x
    return lambda lon, lat: pp.contains(Point(_near_lon(lon, lon0), lat))


def _line_inside(coords: list, inside: Callable[[float, float], bool]) -> tuple[bool, float]:
    """Whether a line crosses the area, and its length inside (km), its segments cut into ~25 km steps."""
    hit, length = False, 0.0
    for a, b in zip(coords, coords[1:]):
        seg = km_between(a[1], a[0], b[1], b[0])
        n = max(1, min(400, int(seg / 25)))
        bx = _near_lon(b[0], a[0])
        for i in range(n):
            t = (i + 0.5) / n
            x, y = a[0] + (bx - a[0]) * t, a[1] + (b[1] - a[1]) * t
            if inside(((x + 180) % 360) - 180, y):
                hit = True
                length += seg / n
    return hit, length


def _lines_of(geometry: dict) -> list[list]:
    t = (geometry or {}).get("type")
    c = (geometry or {}).get("coordinates") or []
    if t == "LineString":
        return [c]
    if t == "MultiLineString":
        return list(c)
    return []


# ----------------------------------------------------------------------------- places and groups
def _types(q: Q) -> dict[str, dict]:
    return {r["entity_id"]: r for r in q("SELECT entity_id, short_name, type FROM entities")}


def expand(q: Q, ids: list[str], on: date, depth: int = 0, build: str = "") -> set[str]:
    """Countries for a list of countries and groups: a group gives its members on that day; one of
    your own groups gives its members as it is saved (live ones run their query again)."""
    out: set[str] = set()
    types = _types(q)
    for i in ids:
        if i.startswith(GROUP_PREFIX):
            out |= set(group_members(q, i, depth + 1, build))
            continue
        t = (types.get(i) or {}).get("type")
        if t in (None, "country", "historical_country", "subnational"):
            out.add(i)
            continue
        out |= {r["member_id"] for r in q("""SELECT member_id FROM memberships WHERE group_id = ?
            AND (valid_from IS NULL OR valid_from <= ?) AND (valid_to IS NULL OR valid_to >= ?)""", [i, on, on])}
    return out


# ----------------------------------------------------------------------------- the rows
def _base(q: Q, sp: dict, build: str, live, country_of) -> tuple[list[dict], dict]:
    """Every row of the thing listed, before any narrowing, and facts about it (labels, source)."""
    subject = sp["list"]
    info: dict = {"kind": subject, "one": "country", "many": "countries", "source": None, "as_of": None, "layer": None}
    if subject == "countries":
        types = ("country", "historical_country") if sp["former"] else ("country",)
        rows = q(f"SELECT entity_id, short_name, type FROM entities WHERE type IN ({', '.join('?' * len(types))})", list(types))
        return [{"_id": r["entity_id"], "name": r["short_name"], "_entity": r["entity_id"], "_country": r["entity_id"],
                 "_lat": None, "_lon": None, "former": r["type"] == "historical_country"} for r in rows], info
    if subject == "regions":
        info.update(one="region", many="regions")
        subs = q("""SELECT s.entity_id, s.parent_id, s.level, e.short_name FROM subdivisions s
                    JOIN entities e USING (entity_id)""") if _has(q, "subdivisions") else []
        parent = {r["entity_id"]: r["parent_id"] for r in subs}
        names = {r["entity_id"]: r["short_name"] for r in q("SELECT entity_id, short_name FROM entities")}
        out = []
        for r in subs:
            if sp["level"] and r["level"] != sp["level"]:
                continue
            chain, top = [], r["parent_id"]
            while top in parent and len(chain) < 5:
                chain.append(top)
                top = parent[top]
            out.append({"_id": r["entity_id"], "name": r["short_name"], "_entity": r["entity_id"], "_country": top,
                        "_up": [r["entity_id"], *chain, top], "level": r["level"],
                        "parent": names.get(r["parent_id"], r["parent_id"]), "_lat": None, "_lon": None})
        return out, info
    if subject == "years":
        return _year_rows(q, sp, info, build)
    if subject == "events":
        return _event_rows(q, sp, info)
    if subject == "cities":
        info.update(one="city", many="cities", source="geonames")
        if not _has(q, "cities"):
            return [], info
        rows = q("SELECT city_id, name, country_id, admin1, lat, lon, population, capital FROM cities")
        return [{"_id": r["city_id"], "name": r["name"], "_entity": r["city_id"], "_country": r["country_id"], "_lat": r["lat"],
                 "_lon": r["lon"], "population": r["population"], "capital": r["capital"] or "", "admin1": r["admin1"]}
                for r in rows], info
    layer_id = subject.split(":", 1)[1]
    d = layers.BY_ID.get(layer_id)
    if d is None or d.kind not in ("stored", "lines", "events"):
        raise SpecError(f"the map layer {layer_id!r} can't be listed here (only layers kept in the warehouse)")
    info.update(one=d.one, many=d.many, layer=d, as_of=d.as_of)
    its = layer_info.items(q, build, d, live, country_of)
    seen: dict[str, dict] = {}
    for i in its:  # one row per item, its countries together (a site shared by two countries)
        r = seen.get(i["item_id"])
        if r is None:
            seen[i["item_id"]] = r = {"_id": i["item_id"], "name": i["name"], "_country": i["entity_id"], "_entity": i["entity_id"],
                                      "_countries": [i["entity_id"]] if i["entity_id"] else [], "_lat": i["lat"], "_lon": i["lon"],
                                      "size": i["size"], "category": i.get("category"), "_props": i.get("props") or {},
                                      "_url": i.get("url")}
        elif i["entity_id"] and i["entity_id"] not in r["_countries"]:
            r["_countries"].append(i["entity_id"])
    if d.kind == "stored" and _has(q, "layer_items"):
        src = q("SELECT any_value(source_id) AS s FROM layer_items WHERE layer_id = ?", [layer_id])
        info["source"] = src[0]["s"] if src else None
    return list(seen.values()), info


# The events list is shaped like a map layer: a kind of event to group by and filter on, and its own facts.
EVENTS_LAYER = layers.LayerDetail("events", "event", "events", "events", "history", None, ("kind", "Kind of event"),
                                  (("subkind", "Detail"), ("deaths", "Deaths"), ("place", "Place"), ("end", "Ended"),
                                   ("measure", "Size"), ("detail", "Note")), indicators=False)
EVENT_WORDS = {k: v for k, v in EVENT_KINDS.items()}


def _year_rows(q: Q, sp: dict, info: dict, build: str) -> tuple[list[dict], dict]:
    """One row per year for each place asked for (a group as itself, not its members)."""
    info.update(one="year", many="years")
    if not sp["in"]:
        raise SpecError("say which place the years are for: “years when New Zealand…”")
    ids: list[str] = []
    for i in sp["in"]:
        ids += sorted(group_members(q, i, 1, build)) if i.startswith(GROUP_PREFIX) else [i]
    ids = list(dict.fromkeys(ids))
    if len(ids) > spec_mod.MAX_YEAR_PLACES:
        raise SpecError(f"a years list covers at most {spec_mod.MAX_YEAR_PLACES} places")
    names = {r["entity_id"]: r["short_name"] for r in q(
        f"SELECT entity_id, short_name FROM entities WHERE entity_id IN ({', '.join('?' * len(ids))})", ids)}
    inds = [f["f"][4:] for f in spec_mod.fields(sp) if f["f"].startswith("ind:")]
    lo, hi = 1960, date.today().year
    if inds:
        got = q(f"""SELECT min(year(period_start)) AS lo, max(year(period_start)) AS hi FROM series
                   WHERE status = 'E' AND entity_id IN ({', '.join('?' * len(ids))})
                   AND indicator_id IN ({', '.join('?' * len(inds))})""", [*ids, *inds])
        if got and got[0]["lo"] is not None:
            lo, hi = got[0]["lo"], got[0]["hi"]
    span = sp.get("span") or {}
    lo = span.get("from") or lo
    hi = span.get("to") or hi
    if hi - lo > 1200:
        lo = hi - 1200
    rows = [{"_id": f"{e}:{y}", "name": names.get(e, e), "_entity": e, "_country": e, "year": y, "_lat": None, "_lon": None}
            for e in ids for y in range(lo, hi + 1)]
    return rows, info


def _event_rows(q: Q, sp: dict, info: dict) -> tuple[list[dict], dict]:
    """Dated events, one row for each country an event belongs to."""
    info.update(one="event", many="events", layer=EVENTS_LAYER)
    if not _has(q, "events"):
        return [], info
    span = sp.get("span") or {}
    where, params = ["start_date IS NOT NULL"], []
    if span.get("from"):  # going on at some point in the years asked for
        where.append("year(coalesce(end_date, start_date)) >= ?")
        params.append(span["from"])
    if span.get("to"):
        where.append("year(start_date) <= ?")
        params.append(span["to"])
    rows = []
    for r in q(f"""SELECT event_id, entity_id, kind, subkind, title, start_date, end_date, deaths, size, size_unit,
                   place, url, detail, source_id FROM events WHERE {' AND '.join(where)}""", params):
        measure = f"{r['size']:g} {r['size_unit'] or ''}".strip() if r["size"] is not None else None
        rows.append({"_id": f"{r['event_id']}|{r['entity_id']}", "name": r["title"] or EVENT_KINDS.get(r["kind"], r["kind"]),
                     "_entity": r["entity_id"], "_country": r["entity_id"], "_lat": None, "_lon": None,
                     "category": EVENT_KINDS.get(r["kind"], r["kind"]), "year": r["start_date"].year, "_url": r["url"],
                     "_source": r["source_id"],
                     "_props": {"subkind": r["subkind"], "deaths": r["deaths"], "place": r["place"], "detail": r["detail"],
                                "end": r["end_date"].year if r["end_date"] else None, "measure": measure,
                                "start": r["start_date"].isoformat()}})
    return rows, info


def _has(q: Q, table: str) -> bool:
    return bool(q("SELECT 1 FROM information_schema.tables WHERE table_name = ? AND table_schema = 'main'", [table]))


# ----------------------------------------------------------------------------- figures
class Figures:
    """Indicator values, loaded once per field: {id: (value, year, base, base_year)}."""

    def __init__(self, q: Q):
        self.q = q
        self._got: dict[str, dict] = {}
        self._meta: dict[str, dict] | None = None

    def meta(self, ind: str) -> dict:
        if self._meta is None:
            self._meta = {r["indicator_id"]: r for r in self.q(
                "SELECT indicator_id, name, unit, decimals FROM indicators")}
        return self._meta.get(ind) or {}

    def city_meta(self, ind: str) -> dict:
        from worldmodel_contract.cities import CITY_INDICATORS
        c = CITY_INDICATORS.get(ind)
        return {"indicator_id": ind, "name": c[0], "unit": c[1], "decimals": c[2]} if c else {}

    def values(self, f: dict) -> dict:
        k = key(f)
        if k not in self._got:
            city = f["f"].startswith("city:")
            ind = f["f"].split(":", 1)[1]
            if city:
                sql, params = spec_mod.value_sql(ind, f.get("year", "latest"), None, "city_series", "city_id")
            else:
                if not self.meta(ind):
                    raise SpecError(f"there is no indicator {ind!r}")
                sql, params = spec_mod.value_sql(ind, f.get("year", "latest"), f.get("source"))
            out = {}
            for r in self.q(sql, params):
                out[r["id"]] = (r["value"], r["year"], r.get("base"), r.get("base_year"))
            self._got[k] = out
        return self._got[k]

    def yearly(self, f: dict) -> dict:
        """Every year's figure: {(id, year): value}."""
        k = "yearly|" + f["f"] + "~" + (f.get("source") or "")
        if k not in self._got:
            ind = f["f"].split(":", 1)[1]
            if not self.meta(ind):
                raise SpecError(f"there is no indicator {ind!r}")
            sql, params = spec_mod.yearly_sql(ind, f.get("source"))
            self._got[k] = {(r["id"], r["year"]): r["value"] for r in self.q(sql, params)}
        return self._got[k]

    def event_years(self, kind: str) -> dict:
        """How many events of a kind each place had going on in each year: {(id, year): n}."""
        k = "events|" + kind
        if k not in self._got:
            out: dict = defaultdict(int)
            if _has(self.q, "events"):
                this = date.today().year
                for r in self.q("""SELECT entity_id, year(start_date) AS a, year(coalesce(end_date, start_date)) AS b,
                                   end_date IS NULL AND kind IN ('leader', 'conflict') AS open FROM events
                                   WHERE kind = ? AND start_date IS NOT NULL""", [kind]):
                    for y in range(r["a"], (this if r["open"] else r["b"]) + 1):
                        out[(r["entity_id"], y)] += 1
            self._got[k] = out
        return self._got[k]

    def source(self, f: dict) -> str | None:
        if f.get("source"):
            return f["source"]
        ind = f["f"].split(":", 1)[1]
        if f["f"].startswith("city:"):
            from worldmodel_contract.cities import CITY_INDICATORS
            c = CITY_INDICATORS.get(ind)
            return c[4] if c else None
        r = self.q("SELECT source_id FROM indicator_sources WHERE indicator_id = ? ORDER BY rank LIMIT 1", [ind])
        return r[0]["source_id"] if r else None


def _is_pct(unit: str) -> bool:
    u = (unit or "").lower()
    return "%" in u or "percent" in u


class Money:
    """US dollars shown as NZ dollars and/or at today's prices, year by year."""

    def __init__(self, q: Q, money: dict):
        self.currency, self.prices = money["currency"], money["prices"]
        self.on = self.currency != "USD" or self.prices != "each"
        self.xr: dict[int, float] = {}
        self.index: dict[int, float] = {}
        self.latest = date.today().year
        if not self.on:
            return
        if self.currency == "NZD":
            self.xr = {r["y"]: r["v"] for r in q("""SELECT year(period_start) AS y, avg(value) AS v FROM series
                WHERE indicator_id = 'exchange_rate_usd' AND entity_id = 'NZL' AND status = 'E' AND breakdown = ''
                GROUP BY 1""")}
        if self.prices == "today":
            where = "NZL" if self.currency == "NZD" else "USA"
            # each year from the best-ranked source that has it (the first one may stop years earlier)
            infl = {r["y"]: r["v"] for r in q("""SELECT year(s.period_start) AS y, s.value AS v FROM series s
                JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
                WHERE s.indicator_id = 'inflation' AND s.entity_id = ? AND s.status = 'E' AND s.breakdown = ''
                    AND s.variant = 'central' AND s.freq = 'A'
                QUALIFY row_number() OVER (PARTITION BY year(s.period_start) ORDER BY r.rank) = 1""", [where])}
            if infl:
                self.latest = max(infl)
                level = 1.0
                for y in range(self.latest, min(infl) - 1, -1):  # price level relative to the latest year
                    self.index[y] = level
                    level /= 1 + (infl.get(y) or 0) / 100

    def unit(self, unit: str) -> str:
        if not self.on:
            return unit
        u = re.sub(r"US\$|US dollars?", "NZ$" if self.currency == "NZD" else "US$", unit or "", flags=re.I) or (
            "NZ$" if self.currency == "NZD" else "US$")
        return f"{u}, {self.latest} prices" if self.prices == "today" else u

    def __call__(self, v: float | None, year: int | None) -> float | None:
        if v is None or not self.on:
            return v
        y = year or self.latest
        if self.currency == "NZD":
            if not self.xr:
                return None
            yy = min(self.xr, key=lambda k: abs(k - y))
            v = v * self.xr[yy]
        if self.prices == "today" and self.index:
            yy = min(max(y, min(self.index)), max(self.index))
            v = v / self.index[yy]
        return v


# ----------------------------------------------------------------------------- one query
def run(q: Q, raw: dict, build: str, live=None, country_of=None, everything: bool = False, depth: int = 0) -> dict:
    """Run a query: {columns, rows, total, missing, notes, sources, spec, area_geojson?}."""
    if depth > 3:
        raise SpecError("your groups refer to each other in a circle")
    sp = spec_mod.clean(raw)
    rows, info = _base(q, sp, build, live, country_of)
    if sp["list"] != "countries":
        names = {e["entity_id"]: e["short_name"] for e in q("SELECT entity_id, short_name FROM entities")}
        for r in rows:
            if sp["list"] == "regions":
                r["country"] = r["parent"]
            else:
                r["country"] = ", ".join(names.get(c, c) for c in (r.get("_countries") or [r["_country"]]) if c) or "at sea"
    universe = rows  # before narrowing: "top 10% of the world" ranks among all of these
    notes: list[str] = []
    fig = Figures(q)

    # the day groups are read on: a fixed year asked for, else today
    years = [int(f["year"][2:]) for f in spec_mod.fields(sp) if f.get("year", "").startswith("y:")]
    on = date(years[0], 12, 31) if years else date.today()
    if sp["list"] in ("years", "events") and sp["near"]:
        raise SpecError(f"{info['many'].capitalize()} have no place on the map, so “near” doesn't work for them")
    if sp["list"] in ("years", "events") and sp["area"]:
        raise SpecError(f"{info['many'].capitalize()} have no place on the map to draw round; use “in” with countries instead")
    if sp["in"] and sp["list"] != "years":  # a years list is already the places asked for
        want = expand(q, sp["in"], on, depth, build)
        rows = [r for r in rows if _in(r, want)]
    if sp["not_in"]:
        drop = expand(q, sp["not_in"], on, depth, build)
        rows = [r for r in rows if not _in(r, drop)]

    # the area
    area_note = None
    if sp["area"]:
        rows, area_note = _area_rows(q, sp, info, rows)
        if area_note:
            notes.append(area_note)

    # near another layer
    if sp["near"]:
        rows = _near(q, sp["near"], rows, build, live, country_of)

    # figures for each row
    money = Money(q, sp["money"])
    need = spec_mod.fields(sp)
    labels: dict[str, dict] = {}
    for f in need:
        labels[key(f)] = _label(f, info, fig, money)
    for f in need:
        _fill(f, rows, info, fig, money, labels[key(f)])
    # filters
    checks = [_compile(c, universe, fig, money, info, q, on, (depth, build), labels) for c in sp["where"]]
    kept, missing = [], []
    for r in rows:
        res = [ck(r) for ck in checks]
        if all(x is True for x in res):
            kept.append(r)
        elif not any(x is False for x in res) and sp["list"] != "years":  # a year with no figure is not news
            missing.append(r["name"])
    rows = kept

    # old data
    for f in need:
        if f["f"].startswith(("ind:", "city:")):
            ys = [r["#y:" + key(f)] for r in rows if r.get("#y:" + key(f))]
            if ys and max(ys) < date.today().year - spec_mod.OLD_YEARS:
                notes.append(f"Old data: the newest {labels[key(f)]['label']} here is from {max(ys)}.")
    if info.get("as_of") and info["as_of"] < date.today().year - spec_mod.OLD_YEARS:
        notes.append(f"Old data: the {info['many']} list was last brought up to date in {info['as_of']}, so newer ones are missing.")

    # grouping, totals and worked-out figures
    if sp["group"]:
        out_rows, columns = _grouped(sp, rows, info, labels, q)
    else:
        out_rows, columns = _plain(sp, rows, info, labels)

    total = len(out_rows)
    _sort(sp, out_rows, columns, info)
    shown = out_rows if everything else out_rows[: sp["limit"]]
    if sp["list"] == "events":
        info["source"] = None
        notes_src = sorted({r.get("_source") for r in rows if r.get("_source")})
    else:
        notes_src = []
    sources = sorted({s for s in [info.get("source"), *notes_src, *(fig.source(f) for f in need if f["f"].startswith(("ind:", "city:")))] if s})
    result = {"spec": sp, "columns": columns, "rows": shown, "total": total, "shown": len(shown),
              "missing": {"count": len(missing), "names": sorted(missing)[:30]}, "notes": notes, "sources": sources,
              "what": {"one": info["one"], "many": info["many"], "kind": "items" if sp["list"].startswith("layer:") else sp["list"]},
              "title": describe(sp, info, labels, {e["entity_id"]: e["short_name"] for e in q("SELECT entity_id, short_name FROM entities")}
                                | {g["entity_id"]: g["name"] for g in your_groups()})}
    if sp["area"]:
        result["area_geojson"] = area_geojson(sp["area"])
    return result


def _in(r: dict, want: set[str]) -> bool:
    if "_up" in r:
        return any(x in want for x in r["_up"])
    if "_countries" in r:
        return any(c in want for c in r["_countries"])
    return r["_country"] in want or r["_entity"] in want


def _area_rows(q: Q, sp: dict, info: dict, rows: list[dict]) -> tuple[list[dict], str | None]:
    area = sp["area"]
    inside = inside_test(area)
    if sp["list"] == "countries":
        return _countries_in(area, rows), None
    if sp["list"] == "regions":
        raise SpecError("areas work with map items, cities and countries; regions have no outlines here yet")
    d = info.get("layer")
    if d is not None and d.kind == "lines":
        geo = {r["feature_id"]: json.loads(r["geojson"] or "null") for r in q(
            "SELECT feature_id, geojson FROM geo_features WHERE layer_id = ?", [d.id])}
        out = []
        for r in rows:
            length, hit = 0.0, False
            for line in _lines_of(geo.get(r["_id"]) or {}):
                h, ln = _line_inside(line, inside)
                hit, length = hit or h, length + ln
            if hit:
                r["inside_km"] = round(length, 1)
                out.append(r)
        return out, None
    out = []
    for r in rows:
        if r["_lat"] is None or r["_lon"] is None or not inside(r["_lon"], r["_lat"]):
            continue
        if area["kind"] == "circle":
            r["distance"] = round(km_between(area["lat"], area["lon"], r["_lat"], r["_lon"]), 1)
        out.append(r)
    return out, None


def _countries_in(area: dict, rows: list[dict]) -> list[dict]:
    """Countries the area touches, with the share of each country inside (by area on the map)."""
    polys, ids = hazards.country_shapes()
    if not polys:
        raise SpecError("the country outlines are missing, so countries in an area can't be found")
    from shapely.affinity import translate
    a = area_polygon(area)
    shifted = [a, translate(a, 360), translate(a, -360)]
    share: dict[str, float] = defaultdict(float)
    for p, iso in zip(polys, ids):
        if not iso:
            continue
        whole = p.area
        if whole <= 0:
            continue
        got = sum(p.intersection(s).area for s in shifted if p.intersects(s))
        if got > 0:
            share[iso] += got / whole
    out = []
    for r in rows:
        if share.get(r["_entity"], 0) > 0:
            r["share_inside"] = round(min(100.0, share[r["_entity"]] * 100), 1)
            out.append(r)
    return out


def _near(q: Q, near: dict, rows: list[dict], build: str, live, country_of) -> list[dict]:
    d = layers.BY_ID.get(near["layer"])
    if d is None or d.kind not in ("stored", "events"):
        raise SpecError(f"'near' needs a map layer of dots; {near['layer']!r} isn't one")
    cats = {c.lower() for c in near["category"]}
    others = [i for i in layer_info.items(q, build, d, live, country_of)
              if i["lat"] is not None and i["lon"] is not None and (not cats or str(i.get("category") or "").lower() in cats)]
    cell: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for o in others:
        cell[(int(math.floor(o["lat"])), int(math.floor(o["lon"])))].append(o)
    km = near["km"]
    dlat = int(math.ceil(km / 111.0)) + 1
    out = []
    for r in rows:
        if r["_lat"] is None or r["_lon"] is None:
            continue
        lat0, lon0 = int(math.floor(r["_lat"])), int(math.floor(r["_lon"]))
        dlon = min(180, int(math.ceil(km / max(1.0, 111.0 * math.cos(math.radians(min(89.0, abs(r["_lat"]))))))) + 1)
        best, best_km = None, None
        for y in range(lat0 - dlat, lat0 + dlat + 1):
            for x in range(lon0 - dlon, lon0 + dlon + 1):
                for o in cell.get((y, ((x + 180) % 360) - 180), ()):
                    if o["item_id"] == r["_id"]:
                        continue
                    dist = km_between(r["_lat"], r["_lon"], o["lat"], o["lon"])
                    if dist <= km and (best_km is None or dist < best_km):
                        best, best_km = o, dist
        if best is not None:
            r["near"] = best["name"]
            r["near_km"] = round(best_km, 1)
            out.append(r)
    return out


def _label(f: dict, info: dict, fig: Figures, money: Money) -> dict:
    """How a field shows as a column: label, unit, decimals, and whether it is money."""
    name = f["f"]
    d = info.get("layer")
    if name.startswith(("ind:", "city:")):
        ind = name.split(":", 1)[1]
        m = fig.city_meta(ind) if name.startswith("city:") else fig.meta(ind)
        if not m:
            raise SpecError(f"there is no {'city figure' if name.startswith('city:') else 'indicator'} {ind!r}")
        label, unit, dec = m["name"], m["unit"] or "", m["decimals"] if m["decimals"] is not None else 1
        is_money = spec_mod.is_money(unit, label)
        y = f.get("year", "latest")
        if y.startswith("y:"):
            label += f", {y[2:]}"
        elif y.startswith("chg:"):
            label += f", change over {y[4:]} years"
            unit, dec, is_money = ("points" if _is_pct(unit) else "%"), 1, False
        elif y.startswith("within:"):
            label += f" (no older than {y[7:]} years)"
        if name.startswith("ind:") and info["kind"] not in ("countries", "regions", "years"):
            label += " (country)"
        if f.get("source"):
            label += f" [{f['source']}]"
        return {"label": label, "unit": money.unit(unit) if is_money else unit, "decimals": dec, "money": is_money, "kind": "num"}
    if name.startswith("event:"):
        kind = name[6:]
        if kind not in EVENT_KINDS:
            raise SpecError(f"there is no kind of event {kind!r}")
        if info["kind"] != "years":
            raise SpecError("counting events works in a years list (“years when New Zealand had a recession”)")
        return {"label": EVENT_KINDS[kind], "unit": "", "decimals": 0, "kind": "num"}
    if name == "size":
        s = d.size if d else None
        if s is None:
            raise SpecError(f"{info['many']} have no size figure")
        is_money = spec_mod.is_money(s.unit, s.label)
        return {"label": s.label, "unit": money.unit(s.unit) if is_money else s.unit, "decimals": s.decimals, "money": is_money, "kind": "num"}
    if name == "category":
        return {"label": d.category[1] if d and d.category else "Kind", "unit": "", "kind": "text"}
    if name.startswith("prop:"):
        p = name[5:]
        lab = dict(d.fields).get(p) if d else None
        return {"label": lab or p.replace("_", " ").capitalize(), "unit": "", "kind": "auto"}
    fixed = {"name": ("Name", "text"), "country": ("Country", "text"), "lat": ("Latitude", "num"), "lon": ("Longitude", "num"),
             "population": ("People", "num"), "capital": ("Capital", "text"), "admin1": ("State or region", "text"),
             "level": ("Kind of region", "text"), "parent": ("Part of", "text"), "distance": ("From the centre", "num"),
             "near": ("Nearest", "text"), "year": ("Year", "num")}
    lab, kind = fixed.get(name, (name, "text"))
    return {"label": lab, "unit": "km" if name == "distance" else "", "kind": kind, "decimals": 1 if name in ("distance", "lat", "lon") else 0}


def _fill(f: dict, rows: list[dict], info: dict, fig: Figures, money: Money, lab: dict) -> None:
    """Put the field's value (and year) on each row under its key."""
    k, name = key(f), f["f"]
    if name.startswith("ind:") and info["kind"] == "years":
        vals = fig.yearly(f)
        pct = _is_pct(fig.meta(name[4:]).get("unit", ""))
        y = f.get("year", "latest")
        back = int(y[4:]) if y.startswith("chg:") else None
        for r in rows:
            v = vals.get((r["_entity"], r["year"]))
            if v is not None and back is not None:
                base = vals.get((r["_entity"], r["year"] - back))
                v = None if base is None else (v - base if pct else ((v / base - 1) * 100 if base else None))
            elif v is not None and lab.get("money"):
                v = money(v, r["year"])
            r[k] = v
        return
    if name.startswith("event:"):
        counts = fig.event_years(name[6:])
        for r in rows:
            r[k] = counts.get((r["_entity"], r.get("year")), 0)
        return
    if name.startswith(("ind:", "city:")):
        vals = fig.values(f)
        pct = _is_pct(fig.meta(name[4:]).get("unit", "")) if name.startswith("ind:") else False
        chg = f.get("year", "").startswith("chg:")
        for r in rows:
            ent = r["_entity"] if (name.startswith("city:") or info["kind"] in ("countries", "regions")) else r["_country"]
            got = vals.get(ent)
            if got is None:
                r[k] = None
                continue
            v, y, base, _ = got
            if chg:
                if base is None:
                    v = None
                elif pct:
                    v = v - base
                else:
                    v = (v / base - 1) * 100 if base else None
            elif lab.get("money"):
                v = money(v, y)
            r[k], r["#y:" + k] = v, y
        return
    if name == "size":
        for r in rows:
            r[k] = money(r.get("size"), None) if lab.get("money") else r.get("size")
        return
    if name.startswith("prop:"):
        p = name[5:]
        for r in rows:
            r[k] = (r.get("_props") or {}).get(p)
        return
    if name == "lat":
        for r in rows:
            r[k] = r["_lat"]
    elif name == "lon":
        for r in rows:
            r[k] = r["_lon"]
    # name, country, category, population... are already on the rows


def _num(v) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if v == v else None
    s = str(v).replace(",", "").strip()
    m = re.match(r"^-?\d+(\.\d+)?", s)
    return float(m.group(0)) if m else None


def _value(r: dict, f: dict, names: dict | None = None):
    k = key(f)
    if f["f"] == "country":
        return r.get("country") or (names or {}).get(r["_country"]) or r["_country"]
    return r.get(k)


def _compile(c: dict, universe: list[dict], fig: Figures, money: Money, info: dict, q: Q, on: date, depth: int,
             labels: dict) -> Callable[[dict], bool | None]:
    """A filter as a test on a row: True (keep), False (drop) or None (no figure to test)."""
    if "any" in c:
        parts = [_compile(x, universe, fig, money, info, q, on, depth, labels) for x in c["any"]]

        def any_of(r):
            res = [p(r) for p in parts]
            if any(x is True for x in res):
                return True
            return None if any(x is None for x in res) else False
        return any_of
    f, op = c["field"], c["op"]
    k = key(f)
    text = labels.get(k, {}).get("kind") == "text" or f["f"] in ("name", "country", "category", "capital", "admin1", "level", "parent", "near")
    names = {e["entity_id"]: e["short_name"] for e in q("SELECT entity_id, short_name FROM entities")} if f["f"] == "country" else None

    def get(r):
        v = _value(r, f, names)
        return v if text else _num(v)

    test: Callable[[object], bool]
    if op == "known":
        test = lambda v: True  # noqa: E731
    elif op == "in":
        want = {str(x).lower() for x in c["value"]}
        test = lambda v: str(v).lower() in want  # noqa: E731
    elif op == "has":
        t = c["value"].lower()
        test = lambda v: t in str(v).lower()  # noqa: E731
    elif op in ("top", "bottom", "top_pct", "bottom_pct"):
        test = _rank_test(f, op, c["value"], universe, fig, money, info, labels)
    elif op in ("=", "!=") and isinstance(c.get("value"), str):
        t = c["value"].lower()
        test = (lambda v: str(v).lower() == t) if op == "=" else (lambda v: str(v).lower() != t)
    else:
        lo = c.get("value")
        if c.get("vs") and info["kind"] == "years":
            return _year_vs(c, get, fig, money, q, on, depth, labels)
        if c.get("vs"):
            lo = _threshold(c["vs"], f, fig, money, info, q, on, depth, labels)
            if lo is None:
                return lambda r: None
        hi = c.get("value2")
        cmp = {">": lambda v: v > lo, ">=": lambda v: v >= lo, "<": lambda v: v < lo, "<=": lambda v: v <= lo,
               "=": lambda v: v == lo, "!=": lambda v: v != lo, "between": lambda v: lo <= v <= hi}
        test = cmp[op]
    flip = bool(c.get("not"))

    def check(r):
        v = get(r)
        if v is None or v == "":
            return None
        ok = bool(test(v))
        return (not ok) if flip else ok
    return check


def _year_vs(c: dict, get, fig: Figures, money: Money, q: Q, on: date, depth, labels: dict):
    """In a years list, "above Australia" or "above the OECD average" is that same year's figure."""
    f, vs, op = c["field"], c["vs"], c["op"]
    if not f["f"].startswith("ind:") or f.get("year", "latest").startswith("chg:"):
        raise SpecError("in a years list, compare a figure itself with another place's")
    vals = fig.yearly(f)
    times = vs.get("times", 1.0)
    money_on = labels.get(key(f), {}).get("money")
    if "entity" in vs:
        def at(y):
            v = vals.get((vs["entity"], y))
            return None if v is None else (money(v, y) if money_on else v) * times
    else:
        gid = vs.get("avg") or vs.get("median")
        members = expand(q, [gid], on, *depth) if gid != "WLD" else {r["entity_id"] for r in q("SELECT entity_id FROM entities WHERE type = 'country'")}
        by_year: dict[int, list[float]] = defaultdict(list)
        for (e, y), v in vals.items():
            if e in members and v is not None:
                by_year[y].append(v)

        def at(y):
            got = by_year.get(y)
            if not got:
                return None
            v = statistics.fmean(got) if "avg" in vs else statistics.median(got)
            return (money(v, y) if money_on else v) * times
    cmp = {">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
           "=": lambda a, b: a == b, "!=": lambda a, b: a != b}[op]
    flip = bool(c.get("not"))

    def check(r):
        v, t = get(r), at(r["year"])
        if v is None or t is None:
            return None
        ok = cmp(v, t)
        return (not ok) if flip else ok
    return check


def _threshold(vs: dict, f: dict, fig: Figures, money: Money, info: dict, q: Q, on: date, depth: int, labels: dict) -> float | None:
    """The number a "compared with" filter means: a group's average or median, or one country's figure."""
    if not f["f"].startswith("ind:"):
        raise SpecError("comparing with a group or a country works for country figures")
    vals = fig.values(f)
    lab = labels.get(key(f), {})

    def val(e):
        got = vals.get(e)
        if not got:
            return None
        v = got[0]
        return money(v, got[1]) if lab.get("money") else v
    times = vs.get("times", 1.0)
    if "entity" in vs:
        v = val(vs["entity"])
        return None if v is None else v * times
    gid = vs.get("avg") or vs.get("median")
    members = expand(q, [gid], on, *depth) if gid != "WLD" else {r["entity_id"] for r in q("SELECT entity_id FROM entities WHERE type = 'country'")}
    got = [v for v in (val(m) for m in members) if v is not None]
    if not got:
        return None
    return (statistics.fmean(got) if "avg" in vs else statistics.median(got)) * times


def _rank_test(f: dict, op: str, n, universe: list[dict], fig: Figures, money: Money, info: dict, labels: dict):
    """Top or bottom N (or N%) among all of the kind: all countries for a country figure, all items of
    the layer for an item's own figure."""
    k = key(f)
    if f["f"].startswith("ind:") and info["kind"] not in ("countries", "regions", "years"):
        countries = {r["entity_id"] for r in fig.q("SELECT entity_id FROM entities WHERE type = 'country'")}
        pool = [got[0] for e, got in fig.values(f).items() if e in countries and got[0] is not None]
    else:
        tmp = [dict(r) for r in universe]
        _fill(f, tmp, info, fig, money, labels.get(k, {}))
        pool = [_num(r.get(k)) for r in tmp]
        pool = [v for v in pool if v is not None]
    if not pool:
        return lambda v: False
    pool.sort(reverse=op.startswith("top"))
    count = int(n) if op in ("top", "bottom") else max(1, int(math.ceil(len(pool) * float(n) / 100)))
    edge = pool[min(count, len(pool)) - 1]
    return (lambda v: v >= edge) if op.startswith("top") else (lambda v: v <= edge)


# ----------------------------------------------------------------------------- shaping the table
def _name_cols(sp: dict, info: dict) -> list[dict]:
    if sp["list"] == "years":
        return [{"key": "name", "label": "Place", "kind": "name"}, {"key": "year", "label": "Year", "kind": "text"}]
    cols = [{"key": "name", "label": "Name" if sp["list"].startswith("layer:") else info["one"].capitalize(), "kind": "name"}]
    if sp["list"] != "countries":
        cols.append({"key": "country", "label": "Country" if sp["list"] != "regions" else "Part of", "kind": "entity"})
    return cols


def _plain(sp: dict, rows: list[dict], info: dict, labels: dict) -> tuple[list[dict], list[dict]]:
    cols = _name_cols(sp, info)
    shown = {"name", "country"}
    d = info.get("layer")
    if d is not None:
        if d.category:
            cols.append({"key": "category", "label": d.category[1], "kind": "text"})
            shown.add("category")
        if d.size:
            cols.append({"key": "size", **labels.get("size", {"label": d.size.label, "unit": d.size.unit,
                                                             "decimals": d.size.decimals, "kind": "num"})})
            shown.add("size")
    if sp["list"] == "cities":
        cols.append({"key": "population", "label": "People", "kind": "num", "decimals": 0})
        shown.add("population")
    if sp["list"] == "regions":
        cols.append({"key": "level", "label": "Kind", "kind": "text"})
        shown.add("level")
    if sp["list"] == "events":
        cols.append({"key": "year", "label": "Year", "kind": "text"})
        shown.add("year")
    if sp["list"] == "years":
        shown.add("year")
    for f in spec_mod.fields(sp):
        k = key(f)
        if k in shown or f["f"] in ("name", "country"):
            continue
        shown.add(k)
        cols.append({"key": k, **labels[k]})
    if sp["area"] and sp["area"]["kind"] == "circle" and sp["list"] not in ("countries",):
        cols.append({"key": "distance", "label": "From the centre", "unit": "km", "kind": "num", "decimals": 0})
    if sp["area"] and sp["list"] == "countries":
        cols.append({"key": "share_inside", "label": "Share of the country inside", "unit": "%", "kind": "num", "decimals": 1})
    if d is not None and d.kind == "lines" and sp["area"]:
        cols.append({"key": "inside_km", "label": "Length inside", "unit": "km", "kind": "num", "decimals": 0})
    if sp["near"]:
        cols.append({"key": "near", "label": f"Nearest {layers.BY_ID[sp['near']['layer']].one}", "kind": "text"})
        cols.append({"key": "near_km", "label": "Distance", "unit": "km", "kind": "num", "decimals": 1})
    for w in sp["worked"]:
        cols.append({"key": "w:" + w["name"], "label": w["name"], "kind": "num", "decimals": 2, "unit": ""})
    out = []
    for r in rows:
        o = {c["key"]: r.get(c["key"]) for c in cols}
        for c in cols:
            if "#y:" + c["key"] in r:
                o["#y:" + c["key"]] = r["#y:" + c["key"]]
        for w in sp["worked"]:
            a, b = _num(r.get(w["a"])), _num(r.get(w["b"]))
            o["w:" + w["name"]] = a / b * w["scale"] if a is not None and b else None
        o.update({"_id": r["_id"], "_entity": r["_entity"], "_country": r.get("_countries") or ([r["_country"]] if r["_country"] else []),
                  "_lat": r["_lat"], "_lon": r["_lon"], "_url": r.get("_url")})
        out.append(o)
    return out, cols


def _group_names(q: Q, kind: str) -> dict[str, str]:
    return {r["member_id"]: r["name"] for r in q("""SELECT m.member_id, any_value(g.short_name) AS name FROM memberships m
        JOIN entities g ON g.entity_id = m.group_id WHERE g.type = ? AND (m.valid_to IS NULL OR m.valid_to >= current_date)
        GROUP BY 1""", [kind])}


def _grouped(sp: dict, rows: list[dict], info: dict, labels: dict, q: Q) -> tuple[list[dict], list[dict]]:
    names = {e["entity_id"]: e["short_name"] for e in q("SELECT entity_id, short_name FROM entities")}
    getters = []
    cols: list[dict] = []
    for g in sp["group"]:
        if g == "country":
            if sp["list"] == "countries":
                raise SpecError("countries can be grouped by continent, region or income group")
            getters.append(lambda r: r["_country"] or "")
            cols.append({"key": "g:country", "label": "Country", "kind": "entity"})
        elif g == "category":
            d = info.get("layer")
            if d is None or not d.category:
                raise SpecError(f"{info['many']} have no kind to group by")
            getters.append(lambda r: r.get("category") or "")
            cols.append({"key": "g:category", "label": d.category[1], "kind": "text"})
        elif g == "parent":
            getters.append(lambda r: r.get("parent") or "")
            cols.append({"key": "g:parent", "label": "Part of", "kind": "text"})
        elif g.startswith("prop:"):
            getters.append(lambda r, p=g: str(r.get(p) if r.get(p) is not None else ""))
            cols.append({"key": "g:" + g, "label": labels.get(g, {}).get("label", g[5:]), "kind": "text"})
        else:
            of = _group_names(q, g)
            getters.append(lambda r, of=of: of.get(r["_country"], "Other"))
            cols.append({"key": "g:" + g, "label": {"continent": "Continent", "subregion": "Region",
                                                    "income_group": "Income group"}[g], "kind": "text"})
    # totals, and any total a worked-out figure divides
    wanted = list(sp["totals"])
    for w in sp["worked"]:
        for part in (w["a"], w["b"]):
            if (part == "count" or part.split(":")[0] in spec_mod.TOTALS) and part not in wanted:
                wanted.append(part)
    buckets: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        buckets[tuple(g(r) for g in getters)].append(r)
    # fields that are the same for every row of a group (the country's figures, grouped by country)
    constants = [key(f) for f in spec_mod.fields(sp) if f["f"].startswith("ind:") and sp["group"][0] == "country"]
    for t in wanted:
        how, _, k = t.partition(":")
        if t == "count":
            cols.append({"key": "t:count", "label": f"Number of {info['many']}", "kind": "num", "decimals": 0})
        else:
            lab = labels.get(k, {"label": k, "unit": ""})
            word = {"sum": "Total", "mean": "Average", "median": "Middle", "min": "Smallest", "max": "Largest"}[how]
            cols.append({"key": "t:" + t, "label": f"{word} {lab['label'].lower()}", "unit": lab.get("unit", ""),
                         "kind": "num", "decimals": lab.get("decimals", 1)})
    for k in constants:
        if not any(c["key"] == k for c in cols):
            cols.append({"key": k, **labels[k]})
    for w in sp["worked"]:
        cols.append({"key": "w:" + w["name"], "label": w["name"], "kind": "num", "decimals": 2, "unit": ""})
    out = []
    for gk, its in buckets.items():
        o: dict = {}
        for c, v in zip(cols, gk):
            o[c["key"]] = names.get(v, v) if c["kind"] == "entity" else (v or "–")
        if sp["group"][0] == "country":
            o["_entity"] = gk[0]
        for t in wanted:
            how, _, k = t.partition(":")
            if t == "count":
                o["t:count"] = len(its)
                continue
            vals = [v for v in (_num(r.get(k)) for r in its) if v is not None]
            o["t:" + t] = (sum(vals) if how == "sum" else statistics.fmean(vals) if how == "mean" else
                           statistics.median(vals) if how == "median" else min(vals) if how == "min" else max(vals)) if vals else None
        for k in constants:
            o[k] = its[0].get(k)
            if "#y:" + k in its[0]:
                o["#y:" + k] = its[0]["#y:" + k]
        for w in sp["worked"]:
            a = o.get("t:" + w["a"]) if ("t:" + w["a"]) in o else _num(its[0].get(w["a"]))
            b = o.get("t:" + w["b"]) if ("t:" + w["b"]) in o else _num(its[0].get(w["b"]))
            o["w:" + w["name"]] = a / b * w["scale"] if a is not None and b else None
        o["_id"] = "|".join(gk)
        out.append(o)
    return out, cols


def _sort(sp: dict, rows: list[dict], cols: list[dict], info: dict) -> None:
    keys = [c["key"] for c in cols]
    by = sp["sort"]["by"] if sp["sort"] else None
    if by and by not in keys:  # a field's key, as the rows hold it: the same; a total: "t:..."
        by = next((k for k in keys if k.endswith(by)), None)
    desc = sp["sort"]["desc"] if sp["sort"] else True
    if by is None:
        if sp["group"]:
            by = next((k for k in keys if k.startswith("t:")), keys[0])
        elif sp["list"].startswith("layer:") and "size" in keys:
            by = "size"
        elif sp["list"] == "cities":
            by = "population"
        elif sp["list"] in ("years", "events"):
            by, desc = "year", sp["list"] == "events"
        else:
            nums = [c["key"] for c in cols if c.get("kind") == "num"]
            by = nums[0] if nums else "name"
            desc = by != "name"
    kind = next((c.get("kind") for c in cols if c["key"] == by), "text")
    if kind == "num":
        rows.sort(key=lambda r: (_num(r.get(by)) is None, -(_num(r.get(by)) or 0) if desc else (_num(r.get(by)) or 0)))
    else:
        rows.sort(key=lambda r: str(r.get(by) or "").lower(), reverse=desc and by != "name")


def area_geojson(area: dict) -> dict:
    """The area as GeoJSON, for drawing it on the page's map."""
    if area["kind"] == "box":
        w, s, e, n = area["w"], area["s"], area["e"], area["n"]
        if e < w:
            e += 360
        ring = [[w, s], [e, s], [e, n], [w, n], [w, s]]
    elif area["kind"] == "shape":
        lon0 = area["points"][0][0]
        ring = [[_near_lon(x, lon0), y] for x, y in area["points"]] + [[area["points"][0][0], area["points"][0][1]]]
    else:
        ring = [list(p) for p in area_polygon(area).exterior.coords]
    return {"type": "Feature", "properties": {"label": area.get("label") or ""}, "geometry": {"type": "Polygon", "coordinates": [ring]}}


def describe(sp: dict, info: dict, labels: dict, names: dict | None = None) -> str:
    """The query in a line of words, for titles and the saved list."""
    names = names or {}
    what = info["many"].capitalize()
    bits = []
    where = list(sp["where"])
    if sp["list"] == "events":  # "Elections in New Zealand", not "Events … kind of event is Elections"
        kinds = next((c for c in where if c.get("field", {}).get("f") == "category" and c.get("op") == "in" and not c.get("not")), None)
        if kinds and len(kinds["value"]) <= 3:
            what = " and ".join(v if i == 0 else v[:1].lower() + v[1:] for i, v in enumerate(kinds["value"]))
            where.remove(kinds)
    if sp["in"]:
        bits.append("in " + ", ".join(names.get(i, i) for i in sp["in"][:6]) + ("…" if len(sp["in"]) > 6 else ""))
    if sp["not_in"]:
        bits.append("not in " + ", ".join(names.get(i, i) for i in sp["not_in"][:4]))
    if sp["area"]:
        a = sp["area"]
        bits.append(f"within {a['km']:g} km of {a['label'] or 'a point'}" if a["kind"] == "circle" else f"in {a['label'] or 'a drawn area'}")
    from worldmodel_api.querywords import OP_WORDS, fmt
    span = sp.get("span") or {}
    if span.get("from") and span.get("to"):
        bits.append(f"{span['from']} to {span['to']}")
    elif span.get("from"):
        bits.append(f"since {span['from']}")
    elif span.get("to"):
        bits.append(f"up to {span['to']}")
    for n, c in enumerate(where[:4]):
        parts = []
        for x in c.get("any", [c])[:3]:
            lab = str(labels.get(key(x["field"]), {}).get("label", x["field"]["f"]))
            lab = lab[:1].lower() + lab[1:] if lab[1:2].islower() else lab  # "capacity", but "GDP per person"
            v = x.get("value")
            if isinstance(v, list):
                parts.append(f"{lab} is {' or '.join(v[:4])}")
            elif x["op"] == "known":
                parts.append(f"{lab} known")
            elif x.get("vs"):
                vs = x["vs"]
                g = vs.get("avg") or vs.get("median")
                against = names.get(vs["entity"], vs["entity"]) if vs.get("entity") else \
                    f"the {names.get(g, 'world' if g == 'WLD' else g)} {'average' if 'avg' in vs else 'median'}"
                parts.append(f"{lab} {OP_WORDS.get(x['op'], x['op'])} {against}")
            elif x["field"]["f"].startswith("event:") and x["op"] in (">", ">=") and v in (0, 1):
                parts.append(f"{lab.lower()} going on")
            elif isinstance(v, (int, float)):
                unit = labels.get(key(x["field"]), {}).get("unit") or ""
                unit = f" {unit}" if unit and len(unit) <= 6 and x["op"] not in ("top", "bottom") else ""
                shown = f"{fmt(v)}%" if x["op"].endswith("_pct") else fmt(v) + ("" if "value2" in x else unit)
                parts.append(f"{lab} {OP_WORDS.get(x['op'], x['op'])} {shown}" + (f" and {fmt(x['value2'])}{unit}" if "value2" in x else ""))
            else:
                parts.append(f"{lab} {OP_WORDS.get(x['op'], x['op'])} {v}")
        neg = ("no " if all(x["field"]["f"].startswith("event:") for x in c.get("any", [c])) else "not ") if c.get("not") else ""
        bits.append(("with " if n == 0 else "") + neg + " or ".join(parts))
    if sp["near"]:
        bits.append(f"near {layers.BY_ID[sp['near']['layer']].many}")
    if sp["group"]:
        d = info.get("layer")
        cat = d.category[1] if d is not None and getattr(d, "category", None) else "kind"
        bits.append("by " + " and ".join(str(cat if g == "category" else labels.get(g, {}).get("label") or
                                             g.replace("prop:", "").replace("_", " ")).lower() for g in sp["group"]))
    return (what + " " + ", ".join(bits)).strip()


# ----------------------------------------------------------------------------- CSV
def csv_text(result: dict) -> str:
    from io import StringIO
    import csv
    buf = StringIO()
    w = csv.writer(buf)
    cols = result["columns"]
    head = []
    for c in cols:
        head.append(c["label"] + (f" ({c['unit']})" if c.get("unit") else ""))
        if any("#y:" + c["key"] in r for r in result["rows"][:200]):
            head.append(c["label"] + " (year)")
    w.writerow(head)
    for r in result["rows"]:
        line = []
        for c in cols:
            line.append("" if r.get(c["key"]) is None else r.get(c["key"]))
            if any("#y:" + c["key"] in x for x in result["rows"][:200]):
                line.append(r.get("#y:" + c["key"], ""))
        w.writerow(line)
    return buf.getvalue()


# ----------------------------------------------------------------------------- saved queries, areas, history
def _store(name: str) -> list[dict]:
    got = userdata._read_json(name, [])
    return got if isinstance(got, list) else []


def saved() -> list[dict]:
    return _store("queries.json")


def _slug(text: str) -> str:
    return (re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "group")[:40]


def save(data: dict, query_id: str | None = None) -> dict:
    """Keep a query (new, or a change to a kept one): {name, text, spec, group?: {"live": bool}}."""
    name = str(data.get("name") or "").strip()[:80]
    if not name:
        raise SpecError("give the query a name")
    sp = spec_mod.clean(data.get("spec") or {})
    with _lock:
        items = saved()
        old = next((x for x in items if x["id"] == query_id), None) if query_id else None
        if query_id and old is None:
            raise KeyError(query_id)
        item = old or {"id": secrets.token_hex(6), "saved_at": userdata.now(), "seen": None}
        item.update({"name": name, "text": str(data.get("text") or "")[:400], "spec": sp, "changed_at": userdata.now(),
                     "alert": bool(data.get("alert", (old or {}).get("alert", False)))})
        g = data.get("group", old.get("group") if old else None)
        if g:
            if sp["list"] != "countries" or sp["group"]:
                raise SpecError("only a list of countries (not grouped) can be a group")
            gid = (old or {}).get("group", {}).get("id") if old and old.get("group") else None
            taken = {x.get("group", {}).get("id") for x in items if x.get("group")}
            if not gid:
                gid = GROUP_PREFIX + _slug(name)
                n = 2
                while gid in taken:
                    gid = f"{GROUP_PREFIX}{_slug(name)}_{n}"
                    n += 1
            item["group"] = {"id": gid, "live": bool(g.get("live", True)), "members": list(g.get("members") or [])[:400]}
        elif "group" in data and not data["group"]:
            item.pop("group", None)
        if old is None:
            items.append(item)
        userdata._write_json("queries.json", items[-300:])
        return item


def set_alert(query_id: str, on: bool) -> dict:
    """Switch a saved query's Briefing alert on or off."""
    with _lock:
        items = saved()
        item = next((x for x in items if x["id"] == query_id), None)
        if item is None:
            raise KeyError(query_id)
        item["alert"] = bool(on)
        userdata._write_json("queries.json", items)
        return item


_alert_cache: dict = {}


def alert_changes(run_one: Callable[[dict], dict], build: str) -> list[dict]:
    """For each saved query with its alert on: what came and went since you last looked at it.
    Worked out once per build and look (the Briefing asks often); a query never looked at gets its
    first look here, quietly."""
    out = []
    for item in [x for x in saved() if x.get("alert")][:30]:
        seen = item.get("seen")
        ck = (build, item["id"], json.dumps(item["spec"], sort_keys=True), (seen or {}).get("at"), hash(tuple((seen or {}).get("ids") or [])))
        if ck not in _alert_cache:
            try:
                got = run_one(item["spec"])
            except SpecError as exc:
                _alert_cache[ck] = {"error": str(exc)}
            else:
                ids = [str(r.get("_id")) for r in got["rows"]]
                names = {str(r.get("_id")): str(r.get("name") or r.get("g:country") or r.get("_id")) for r in got["rows"]}
                if seen is None:
                    mark_seen(item["id"], ids)
                    _alert_cache[ck] = {"added": [], "removed": []}
                else:
                    before, now_ids = set(seen["ids"]), set(ids)
                    _alert_cache[ck] = {"added": [names[i] for i in ids if i not in before][:30],
                                        "removed": sorted(before - now_ids)[:30], "rows": len(ids), "what": got["what"]["many"]}
        got = _alert_cache[ck]
        if got.get("added") or got.get("removed") or got.get("error"):
            out.append({"id": item["id"], "name": item["name"], **got})
    if len(_alert_cache) > 500:
        _alert_cache.clear()
    return out


def delete(query_id: str) -> bool:
    with _lock:
        items = saved()
        keep = [x for x in items if x["id"] != query_id]
        if len(keep) == len(items):
            return False
        userdata._write_json("queries.json", keep)
        return True


def mark_seen(query_id: str, ids: list[str]) -> dict | None:
    """Remember what a saved query listed when you last looked, and say what changed since."""
    with _lock:
        items = saved()
        item = next((x for x in items if x["id"] == query_id), None)
        if item is None:
            return None
        before = (item.get("seen") or {}).get("ids")
        item["seen"] = {"at": userdata.now(), "ids": ids[:5000], "count": len(ids)}
        userdata._write_json("queries.json", items)
    if before is None:
        return {"added": [], "removed": [], "first": True}
    b, n = set(before), set(ids)
    return {"added": sorted(n - b)[:50], "removed": sorted(b - n)[:50], "first": False}


def your_groups() -> list[dict]:
    return [{"entity_id": x["group"]["id"], "name": x["name"], "short_name": x["name"], "type": "my_group", "iso3": None,
             "iso2": None, "valid_from": None, "valid_to": None, "live": x["group"]["live"], "query_id": x["id"]}
            for x in saved() if x.get("group")]


def group_members(q: Q, group_id: str, depth: int = 1, build: str = "") -> list[str]:
    """The countries in one of your groups: a live group runs its query again, a frozen one keeps its list."""
    item = next((x for x in saved() if (x.get("group") or {}).get("id") == group_id), None)
    if item is None:
        return []
    g = item["group"]
    if not g["live"]:
        return list(g["members"])
    try:
        got = run(q, item["spec"], build, everything=True, depth=depth)
    except SpecError:
        return list(g.get("members") or [])
    return [r["_entity"] for r in got["rows"] if r.get("_entity")]


def areas() -> list[dict]:
    return _store("query_areas.json")


def save_area(name: str, area: dict) -> dict:
    name = name.strip()[:80]
    if not name:
        raise SpecError("give the area a name")
    a = spec_mod._area(area)
    with _lock:
        items = [x for x in areas() if x["name"].lower() != name.lower()]
        item = {"id": secrets.token_hex(5), "name": name, "area": {**a, "label": name}, "saved_at": userdata.now()}
        items.append(item)
        userdata._write_json("query_areas.json", items[-200:])
        return item


def delete_area(area_id: str) -> bool:
    with _lock:
        items = areas()
        keep = [x for x in items if x["id"] != area_id]
        userdata._write_json("query_areas.json", keep)
        return len(keep) != len(items)


HISTORY_MAX = 50


def history() -> list[dict]:
    return _store("query_history.json")


def remember(text: str, sp: dict, rows: int, title: str) -> None:
    """The last 50 queries run, newest last; running the same one again moves it to the end."""
    h = hashlib.sha1(json.dumps(sp, sort_keys=True).encode()).hexdigest()[:12]
    with _lock:
        items = [x for x in history() if x.get("hash") != h]
        items.append({"hash": h, "at": userdata.now(), "text": text[:400], "title": title[:200], "spec": sp, "rows": rows})
        userdata._write_json("query_history.json", items[-HISTORY_MAX:])
