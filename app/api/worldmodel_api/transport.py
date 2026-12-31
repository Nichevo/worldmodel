"""Transport, tourism and networks: the Transport and Tourism pages, their country cards,
rivers, basins, waterways, cables and pipelines by map window (geo_features), one feature
with what depends on it, chokepoint and port traffic. Each function takes `q`, the API's
rows(sql, params) helper."""

from __future__ import annotations

import json
import re
import threading
from collections import OrderedDict, defaultdict
from datetime import timedelta
from typing import Callable

from worldmodel_contract import catalogue

from worldmodel_api.nature import _events, _latest, _lon, _meta, _present

Q = Callable[[str, list], list[dict]]

TRANSPORT_TABS = {
    "sea": ["liner_shipping_connectivity", "container_port_traffic", "port_calls", "seaborne_imports_t", "seaborne_exports_t"],
    "air": ["air_passengers", "air_departures", "air_freight_tkm"],
    "rivers": ["inland_waterway_freight"],
    "rail": ["rail_freight_tkm", "rail_passenger_km"],
    "safety": ["road_deaths_rate"],
}
TOURISM_TABS = {
    "visitors": ["tourist_arrivals_un", "tourist_arrivals", "unt_arrivals", "unt_nights", "tourist_departures", "unt_departures"],
    "money": ["tourism_receipts_usd", "unt_receipts_usd", "tourism_share_exports", "tourism_spending_abroad_usd",
              "unt_spending_abroad_usd"],
    "standing": ["ttdi_score", "ttdi_rank", "heritage_sites", "heritage_sites_in_danger"],
    "nz": ["nz_visitor_arrivals", "nz_visitor_spend", "nz_tourism_gdp_share", "nz_tourism_jobs"],
}
# visitors from abroad: UN Tourism's own file (saved by hand), the same figures through Our World in Data, the World Bank's copy (to 2020)
ARRIVALS = ("unt_arrivals", "tourist_arrivals_un", "tourist_arrivals")
GEO_LAYERS = {  # layer -> (name, the largest rank shown at each zoom: [(zoom below, rank), ...], rows at most)
    # rank = the flow order a river shows from (well-known rivers sooner): 3 is 1,000 m3/s and up,
    # 4 is 100, 5 is 10, 6 is 1, 7 is 0.1 (New Zealand only)
    "rivers": ("Rivers", [(2, 3), (3.5, 4), (5.5, 5), (6.5, 6), (99, 7)], 8000),
    "river_names": ("River names", [(3, 2), (5, 5), (99, 12)], 1500),
    "basins": ("River basins", [(3, 1), (5, 2), (99, 3)], 1500),
    "waterways": ("Inland waterways", [(4, 1), (99, 3)], 4000),
    "cables": ("Undersea cables", [(99, 9)], 1500),
    "railways": ("Railways", [(3.5, 1), (5, 2), (99, 3)], 3000),
    "roman_roads": ("Roman roads", [(5, 1), (99, 2)], 15000),
    "rail_freight": ("Freight trains (Australia)", [(99, 3)], 4000),
    "gas_pipelines": ("Gas pipelines", [(3, 1), (99, 5)], 4000),
    "oil_pipelines": ("Oil pipelines", [(3, 1), (99, 5)], 4000),
    "urban_centres": ("City outlines", [(3, 1), (5, 2), (99, 3)], 3000),
    "street_trees": ("Street trees", [(12, 0), (99, 1)], 8000),
    "nz_land_change": ("Land cover change (NZ)", [(7, 1), (99, 2)], 6000),
    "power_lines": ("Power lines", [(4, 1), (99, 2)], 6000),
    # rank 1: a square kilometre and more (big solar and wind farms, the biggest stations), 2: 5 ha, 3: the rest
    "power_sites": ("Power plant grounds", [(6, 0), (8, 1), (10, 2), (99, 3)], 5000),
    # field outlines (Norway, UK): rank 1 producing or being built, 2 the rest
    "field_outlines": ("Oil and gas field outlines", [(4, 0), (6, 1), (99, 2)], 3000),
    # mine outlines from satellite pictures: rank 1 a square kilometre and more, 2 10 ha, 3 the rest
    "mine_outlines": ("Mine outlines", [(7, 0), (9, 1), (11, 2), (99, 3)], 5000),
    # steel works, cement works and oil and gas platforms: rank 1 a square kilometre and more, 2 5 ha and platforms, 3 the rest
    "industry_sites": ("Steel, cement and oil and gas grounds", [(6, 0), (8, 1), (10, 2), (99, 3)], 5000),
    "eez_lines": ("Economic zones", [(99, 1)], 6000),
    # rank 1: ridges, rises, trenches, plateaus, basins, fracture zones; 2: seamounts, guyots, banks, canyons; 3: hills, knolls...
    "undersea_features": ("Undersea mountains, ridges and trenches", [(2.5, 1), (4.5, 2), (99, 3)], 4000),
    # rank 1: solar farms of 10 ha and more, squares with 10 turbines or more; 2: the rest
    "renewables": ("Solar farms and wind turbines", [(5, 1), (99, 2)], 8000),
    "airspace": ("Flight information regions", [(3.5, 1), (99, 2)], 3000),
    "timezones": ("Time zones", [(99, 1)], 1000),  # every zone (about 300), simplified to the zoom
    # people in squares: 1° for the world, 0.25° from a region's zoom, 0.1° closer in (only the one grid for a zoom)
    "pop_grid": ("Population grid", [(3, 1), (5.5, 2), (99, 3)], 12000),
    # Natural Earth extras (connector natural_earth). Rank 1 shows on the world map, 4 only close in
    # (from Natural Earth's own zoom levels); roads: 1 main highways, 2 other highways, 3 the rest.
    "ne_disputed": ("Disputed areas", [(99, 1)], 500),
    "ne_subunits": ("Parts of countries", [(3, 1), (4.5, 2), (6, 3), (99, 4)], 800),
    "ne_lat_lines": ("Lines of latitude", [(99, 1)], 20),
    "ne_land_names": ("Land names", [(3, 1), (4.5, 2), (6, 3), (99, 4)], 1500),
    "ne_sea_names": ("Sea names", [(3, 1), (4.5, 2), (6, 3), (99, 4)], 600),
    "ne_peaks": ("Peaks", [(3, 1), (4.5, 2), (6, 3), (99, 4)], 1000),
    "ne_lakes": ("Lakes and reservoirs", [(3, 1), (4.5, 2), (6, 3), (99, 4)], 2000),
    "ne_ice": ("Glaciers and ice shelves", [(3, 1), (4.5, 2), (6, 3), (99, 4)], 2500),
    "ne_reefs": ("Reefs", [(4.5, 2), (6, 3), (99, 4)], 1500),
    "ne_playas": ("Dry salt lakes", [(99, 4)], 200),
    "ne_roads": ("Main roads", [(3.5, 1), (5, 2), (99, 3)], 8000),
    "ne_ferries": ("Ferry routes", [(99, 1)], 400),
    "ne_islands": ("Small islands", [(99, 1)], 4000),
    # First peoples (connectors/first_peoples.py): land handed over 1784-1894 (every cession at every zoom),
    # Native Land Digital's territories, languages and treaties, and today's reservations and reserves
    # (rank 1: 1,000 km² and more, from the world map; 2: the rest, from a region's zoom).
    "land_cessions": ("Native land handed over", [(99, 1)], 2000),
    "native_territories": ("Traditional territories", [(99, 1)], 3000),
    "native_languages": ("Indigenous languages", [(99, 1)], 3000),
    "native_treaties": ("Treaties with Indigenous nations", [(99, 1)], 2000),
    "native_lands": ("Reservations and reserves", [(4, 1), (99, 2)], 5000),
}
# What to do when a layer has nothing loaded at all (shown on the map instead of an empty layer).
NOT_LOADED = {
    "roman_roads": "none loaded yet: a refresh fetches them (Itiner-e, 78 MB; Settings > Long history)",
    "renewables": "none loaded yet: a refresh reads Global Renewables Watch (about 450 MB; Settings > Satellite, 'Solar farms and wind turbines')",
    "gas_pipelines": "none loaded yet: save Global Energy Monitor's gas tracker file into var\\manual\\gem_infrastructure, then run load.bat gem_infrastructure (see Data status)",
    "oil_pipelines": "none loaded yet: save Global Energy Monitor's oil tracker file into var\\manual\\gem_infrastructure, then run load.bat gem_infrastructure (see Data status)",
    "nz_land_change": "none loaded yet: save the LCDB file into var\\manual\\nz_lcdb, then run load.bat nz_lcdb",
    "pop_grid": "none loaded yet: a refresh downloads the GHSL population grid (Settings > Land: Population grid)",
    "rail_freight": "none loaded yet: a refresh reads Australia's freight trains from the National Freight Data Hub (Settings > Transport, tourism and networks: Freight trains in Australia)",
    "undersea_features": "none loaded yet: a refresh reads the GEBCO gazetteer of undersea feature names (about 2 MB; Settings > Transport, tourism and networks)",
    "power_sites": "none loaded yet: a refresh reads them from OpenStreetMap, New Zealand and Australia first (the whole world over about four monthly refreshes)",
    "field_outlines": "none loaded yet: a refresh reads Norway's (Sodir) and the UK's (NSTA) field outlines (Settings > Oil and gas fields)",
    "mine_outlines": "none loaded yet: a refresh reads the mining polygons (Maus et al.) and keeps their outlines",
    "industry_sites": "none loaded yet: a refresh reads them from OpenStreetMap, New Zealand and Australia first (the whole world over a few monthly refreshes)",
    "land_cessions": "none loaded yet: a refresh reads Royce's land cessions from the US Forest Service (Settings > Long history: First peoples)",
    "native_lands": "none loaded yet: a refresh reads US reservations (Census) and Canada's reserves (Settings > Long history: First peoples)",
}
for _id in ("native_territories", "native_languages", "native_treaties"):
    NOT_LOADED[_id] = ("none loaded yet: add a free Native Land Digital key (NATIVE_LAND_API_KEY) in Settings > Keys, then refresh; "
                       "or save its three GeoJSON files into var\\manual\\native_land and run load.bat native_land")
for _id in ("ne_disputed", "ne_subunits", "ne_lat_lines", "ne_land_names", "ne_sea_names", "ne_peaks", "ne_lakes", "ne_ice",
            "ne_reefs", "ne_playas", "ne_roads", "ne_ferries", "ne_islands"):
    NOT_LOADED[_id] = ("none loaded yet: a refresh downloads Natural Earth's extra map sets (about 85 MB; "
                       "Settings > Transport, tourism and networks, 'Natural Earth extras')")
COVID = {"kind": "band", "title": "COVID-19 border closures", "start_date": "2020-03-01", "end_date": "2022-06-30"}


def shore_key(name: str) -> str:
    """A chokepoint name without its kind words, so "Strait of Hormuz" and "Hormuz Strait" match
    (as connectors/transport.py matches them)."""
    words = re.findall(r"[a-z]+", str(name or "").lower().replace("ø", "o"))
    return " ".join(w for w in words if w not in {"strait", "straits", "of", "the", "canal", "channel", "passage", "el"})


def _has(q: Q, table: str) -> bool:
    try:
        q(f"SELECT 1 FROM {table} LIMIT 1", [])
        return True
    except Exception:  # noqa: BLE001 - warehouses before 1.10.0
        return False


def _names(q: Q, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    return {r["entity_id"]: r["short_name"] or r["name"] for r in q(
        f"SELECT entity_id, name, short_name FROM entities WHERE entity_id IN ({', '.join('?' * len(ids))})", list(ids))}


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def _roads_all() -> bool:
    from worldmodel_contract import local
    try:
        return local.load_settings().get("roads_world") == "all"
    except Exception:  # noqa: BLE001
        return False


# ----------------------------------------------------------------------------- geo_features by window
def _spans(west: float, east: float) -> list[tuple[float, float]]:
    if east - west >= 360:
        return [(-180.0, 180.0)]
    w, e = _lon(west), _lon(east)
    return [(w, e)] if w <= e else [(w, 180.0), (-180.0, e)]


SIMPLIFY = {"rivers", "roman_roads", "timezones", "ne_roads", "ne_lakes", "ne_ice", "ne_subunits", "ne_disputed", "ne_reefs",
            "land_cessions", "native_territories", "native_languages", "native_treaties", "native_lands"}


def simplified(geom: dict, tol: float) -> dict:
    """A line or lines (or areas, kept whole) with points closer than tol (degrees) to the straight line dropped."""
    kinds = ("LineString", "MultiLineString", "Polygon", "MultiPolygon")
    if not tol or not geom or geom.get("type") not in kinds:
        return geom
    from shapely.geometry import mapping, shape

    try:
        g = shape(geom).simplify(tol, preserve_topology=geom["type"].endswith("Polygon"))
        if g.is_empty:
            return geom
        out = mapping(g)
        return {"type": out["type"], "coordinates": out["coordinates"]}
    except Exception:  # noqa: BLE001 - an odd line is sent as stored
        return geom


# Simplified shapes kept, by layer, feature and zoom step. Before, every map move simplified every line in
# view again (shapely, one feature at a time), a dozen moves at once, and that took the whole API's CPU.
_SHAPES: OrderedDict[tuple, dict] = OrderedDict()
_SHAPES_MAX = 60_000
_shapes_lock = threading.Lock()
# At most two windows of simplified lines are worked out at once; the rest wait their turn rather than
# fight the others (and every other request) for Python's one interpreter lock.
_simplifying = threading.BoundedSemaphore(2)


def _kept_shape(layer: str, fid: str, text: str, tol: float) -> dict:
    """A feature simplified for a zoom step, kept (most recently used kept, up to _SHAPES_MAX)."""
    if not tol:
        return json.loads(text)
    key = (layer, fid, tol, len(text))
    with _shapes_lock:
        got = _SHAPES.get(key)
        if got is not None:
            _SHAPES.move_to_end(key)
            return got
    got = simplified(json.loads(text), tol)
    with _shapes_lock:
        _SHAPES[key] = got
        while len(_SHAPES) > _SHAPES_MAX:
            _SHAPES.popitem(last=False)
    return got


def _zone_shape(fid: str, text: str, tol: float) -> dict:
    """A time zone simplified for a zoom step, kept."""
    return _kept_shape("timezones", fid, text, tol)


def _step_tol(zoom: float) -> float:
    """About a pixel at the whole zoom step below (so a step's shapes can be kept and reused)."""
    return 360 / (512 * 2 ** int(zoom))


def geo(q: Q, layer: str, west: float, south: float, east: float, north: float, zoom: float = 2,
        status: str | None = None) -> dict:
    """A geo_features layer in a map window as GeoJSON: only the ranks that show at this zoom,
    biggest first."""
    if layer not in GEO_LAYERS or not _has(q, "geo_features"):
        return {"type": "FeatureCollection", "features": [], "loaded": False,
                "note": NOT_LOADED.get(layer, "none loaded yet: a refresh fetches it")}
    _, by_zoom, limit = GEO_LAYERS[layer]
    max_rank = next(r for z, r in by_zoom if zoom < z)
    if layer == "ne_roads" and _roads_all():  # Settings: every road at every zoom
        max_rank = 3
    spans = _spans(west, east)
    where = " OR ".join("(east >= ? AND west <= ?)" for _ in spans)
    extra, params = "", [layer] + [v for sp in spans for v in sp] + [south, north, max_rank]
    if status == "operating":
        extra = " AND rank = 1"
    order = "rank NULLS FIRST, (east - west) * (north - south) DESC"
    if layer == "pop_grid":  # one grid only, most people first
        extra += " AND rank = ?"
        params.append(max_rank)
        order = "TRY_CAST(json_extract_string(props, '$.people') AS DOUBLE) DESC NULLS LAST"
    got = q(f"""SELECT feature_id, name, rank, props, countries, geojson FROM geo_features
                WHERE layer_id = ? AND ({where}) AND north >= ? AND south <= ? AND coalesce(rank, 1) <= ?{extra}
                ORDER BY {order} LIMIT {int(limit)}""", params)
    # Lines simplified to about a pixel when zoomed out (stored at about 1 km)
    # (by whole zoom steps, so the simplified shapes are kept and reused as the map moves)
    tol = _step_tol(zoom) if layer in SIMPLIFY and zoom < 5.5 else 0
    if tol:
        with _simplifying:
            return _geo_feats(q, layer, got, tol)
    return _geo_feats(q, layer, got, tol)


def _geo_feats(q: Q, layer: str, got: list[dict], tol: float) -> dict:
    feats = []
    for r in got:
        props = json.loads(r["props"] or "{}")
        if layer == "basins":  # the card asks for shares; the map needs less
            props = {k: props.get(k) for k in ("area", "flow", "transboundary")}
        elif layer == "cables":
            props = {k: props.get(k) for k in ("color", "rfs", "planned")}
        elif layer == "timezones":
            props = {k: props.get(k) for k in ("tz", "sea")}
        elif layer == "urban_centres":
            props = {k: props.get(k) for k in ("people", "growth", "now", "first", "lat", "lon")}
        geom = _kept_shape(layer, r["feature_id"], r["geojson"], tol)
        label = props.pop("label", None) if layer.startswith("ne_") else None
        base = {"id": r["feature_id"], "name": r["name"], "rank": r["rank"], "layer": layer, "countries": r["countries"] or "", **props}
        feats.append({"type": "Feature", "geometry": geom, "properties": base})
        if label and r["name"]:  # Natural Earth areas: their name at a point inside (the map draws it beside the area)
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": label}, "properties": {**base, "at_label": True}})
    out: dict = {"type": "FeatureCollection", "features": feats}
    if not feats and not q("SELECT 1 FROM geo_features WHERE layer_id = ? LIMIT 1", [layer]):
        out.update(loaded=False, note=NOT_LOADED.get(layer, "none loaded yet: a refresh fetches it"))
    return out


def country_view(q: Q, detail: str = "coarse") -> dict:
    """Every country's outline as the country picked in Settings > Map draws the borders (Natural
    Earth's worldviews), shaped like the app's own countries.json: {view, type, features}. Empty
    (view None) when none is loaded yet, so the app keeps its own outlines."""
    empty = {"type": "FeatureCollection", "features": [], "view": None}
    if not _has(q, "geo_features"):
        return empty
    got = q("""SELECT props, name, geojson FROM geo_features WHERE layer_id = 'ne_worldview'
               AND json_extract_string(props, '$.detail') = ?""", ["fine" if detail == "fine" else "coarse"])
    if not got:
        return empty
    feats, view = [], None
    for r in got:
        p = json.loads(r["props"] or "{}")
        view = view or p.get("view")
        feats.append({"type": "Feature", "properties": {"iso3": p.get("iso3"), "name": r["name"]}, "geometry": json.loads(r["geojson"])})
    return {"type": "FeatureCollection", "features": feats, "view": view}


# Towns and cities of 15,000 people or more (GeoNames, the cities table) for the map: the biggest in view,
# smaller ones as you zoom in.
TOWN_MIN = [(2.5, 300_000), (4, 100_000), (5.5, 40_000), (99, 15_000)]  # (zoom below, fewest people)
TOWN_LIMIT = 5000


def towns(q: Q, west: float, south: float, east: float, north: float, zoom: float = 2) -> dict:
    if not _has(q, "cities"):
        return {"type": "FeatureCollection", "features": [], "loaded": False, "note": "none loaded yet: a refresh fetches GeoNames"}
    least = next(n for z, n in TOWN_MIN if zoom < z)
    spans = _spans(west, east)
    where = " OR ".join("(lon BETWEEN ? AND ?)" for _ in spans)
    got = q(f"""SELECT city_id, name, country_id, lat, lon, population, capital FROM cities
                WHERE ({where}) AND lat BETWEEN ? AND ? AND population >= ?
                ORDER BY population DESC LIMIT {TOWN_LIMIT}""", [v for sp in spans for v in sp] + [south, north, least])
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(r["lon"], 4), round(r["lat"], 4)]},
              "properties": {"city": r["city_id"], "name": r["name"], "country": r["country_id"],
                             "population": round(r["population"] or 0), **({"capital": r["capital"]} if r["capital"] else {})}}
             for r in got]
    return {"type": "FeatureCollection", "features": feats, "least": least}


def feature(q: Q, layer: str, feature_id: str) -> dict | None:
    """One river, basin, waterway, cable or pipeline with everything known about it and the
    countries that depend on it: for a basin, its country split with roughly how many people
    live in its part of each country (population times the share of the country's land in it)."""
    if not _has(q, "geo_features"):
        return None
    got = q("SELECT layer_id, feature_id, name, rank, props, countries, source_id, vintage FROM geo_features "
            "WHERE layer_id = ? AND feature_id = ?", [layer, feature_id])
    if not got:
        return None
    r = got[0]
    props = json.loads(r["props"] or "{}")
    countries = [c for c in (r["countries"] or "").split(",") if c]
    names = _names(q, countries)
    out = {"layer": layer, "id": feature_id, "name": r["name"], "props": props, "source_id": r["source_id"],
           "vintage": r["vintage"], "countries": [{"id": c, "name": names.get(c, c)} for c in countries]}
    if layer == "basins":
        of = props.get("of_country") or {}
        pop = _latest_many(q, "pop_total", list(of))
        split = []
        for c, share in (props.get("shares") or {}).items():
            people = pop.get(c) * of[c] if pop.get(c) is not None and c in of else None
            split.append({"id": c, "name": names.get(c, c), "share": share, "of_country": of.get(c),
                          "people": round(people) if people is not None else None})
        out["split"] = split
        out["people"] = round(sum(s["people"] for s in split if s["people"])) or None
    if layer in ("cables", "gas_pipelines", "oil_pipelines"):
        from worldmodel_api import whatif
        try:  # if it were cut: what each country it reaches has left (the What if page's answer, inline)
            cut = whatif.network_cut(q, layer, feature_id)
            out["cut"] = [{"id": r["entity_id"], "name": r["name"], "left": r["left"]} for r in cut.get("rows") or []]
        except Exception:  # noqa: BLE001 - the card still shows without it
            out["cut"] = None
    return out


def _latest_many(q: Q, indicator: str, ids: list[str]) -> dict[str, float]:
    if not ids:
        return {}
    got = q(f"""SELECT entity_id, value FROM series WHERE indicator_id = ? AND entity_id IN ({', '.join('?' * len(ids))})
                AND breakdown = '' AND variant = 'central' AND status = 'E'
                QUALIFY row_number() OVER (PARTITION BY entity_id ORDER BY period_start DESC) = 1""", [indicator] + ids)
    return {r["entity_id"]: r["value"] for r in got}


def depends(q: Q, kind: str, ident: str) -> dict:
    """The countries that rely on a cable, pipeline, chokepoint or basin, for the map to highlight."""
    if kind == "chokepoints":
        shores = catalogue.transport().get("chokepoints") or {}
        ids = next((v for k, v in shores.items() if shore_key(k) == shore_key(ident)), [])
        return {"kind": kind, "id": ident, "countries": [{"id": c, "name": n} for c, n in _names(q, ids).items()],
                "note": "Countries on its shores. Ships through it carry trade for many more."}
    f = feature(q, kind, ident)
    return {"kind": kind, "id": ident, "countries": f["countries"] if f else [], "name": f["name"] if f else None}


# ----------------------------------------------------------------------------- chokepoints and ports
def chokepoints(q: Q) -> list[dict]:
    """Each chokepoint's ships a day over the last 30 days against the same 30 days a year before."""
    if not _has(q, "chokepoint_traffic"):
        return []
    last = q("SELECT max(day) AS d FROM chokepoint_traffic", [])[0]["d"]
    if not last:
        return []
    a, b = last - timedelta(days=29), last - timedelta(days=365)
    got = q("""SELECT chokepoint_id AS id, any_value(name) AS name,
                      avg(transits) FILTER (WHERE day >= ?) AS now,
                      avg(transits) FILTER (WHERE day BETWEEN ? AND ?) AS year_before,
                      avg(capacity) FILTER (WHERE day >= ?) AS capacity
               FROM chokepoint_traffic GROUP BY 1 ORDER BY now DESC NULLS LAST""", [a, b - timedelta(days=29), b, a])
    for g in got:
        g["change"] = round(100 * (g["now"] / g["year_before"] - 1), 1) if g["now"] and g["year_before"] else None
        g["now"] = round(g["now"], 1) if g["now"] is not None else None
        g["year_before"] = round(g["year_before"], 1) if g["year_before"] is not None else None
    return [{**g, "as_of": last.isoformat()} for g in got]


def chokepoint(q: Q, ident: str, start: int | None = None) -> dict:
    """One chokepoint's ships a day by type (a week's average) since `start`."""
    if not _has(q, "chokepoint_traffic"):
        return {"id": ident, "points": []}
    got = q("""SELECT date_trunc('week', day) AS w, any_value(name) AS name, avg(transits) AS transits, avg(tankers) AS tankers,
                      avg(container) AS container, avg(dry_bulk) AS dry_bulk, avg(cargo) AS cargo, avg(capacity) AS capacity
               FROM chokepoint_traffic WHERE chokepoint_id = ? AND year(day) >= ? GROUP BY 1 ORDER BY 1""",
            [ident, start or 2019])
    name = got[0]["name"] if got else ident
    return {"id": ident, "name": name, "points": [{**{k: (round(v, 2) if isinstance(v, float) else v) for k, v in g.items()
                                                       if k not in ("w", "name")}, "week": g["w"].isoformat()} for g in got],
            "depends": depends(q, "chokepoints", name)["countries"]}


def port(q: Q, ident: str) -> dict:
    if not _has(q, "port_traffic"):
        return {"id": ident, "months": []}
    got = q("SELECT year, month, calls, import_t, export_t, entity_id FROM port_traffic WHERE port_id = ? ORDER BY 1, 2", [ident])
    return {"id": ident, "entity_id": got[0]["entity_id"] if got else None, "months": got}


def top_ports(q: Q, entity: str | None = None, limit: int = 15) -> list[dict]:
    if not _has(q, "port_traffic"):
        return []
    full = q("""SELECT year FROM port_traffic GROUP BY year HAVING count(DISTINCT month) = 12 ORDER BY year DESC LIMIT 1""", [])
    if not full:
        return []
    year = full[0]["year"]
    where, params = "year = ?", [year]
    if entity:
        where += " AND entity_id = ?"
        params.append(entity)
    got = q(f"""SELECT port_id, any_value(entity_id) AS entity_id, sum(calls) AS calls, sum(import_t) AS import_t,
                       sum(export_t) AS export_t FROM port_traffic WHERE {where} GROUP BY 1 ORDER BY calls DESC LIMIT {int(limit)}""", params)
    names = _port_names(q)
    return [{**g, "name": names.get(g["port_id"], g["port_id"]), "year": year} for g in got]


def _port_names(q: Q) -> dict[str, str]:
    try:
        row = q("SELECT geojson FROM layers WHERE layer_id = 'ports'", [])
    except Exception:  # noqa: BLE001
        return {}
    if not row:
        return {}
    return {f["properties"].get("id"): f["properties"].get("name") for f in json.loads(row[0]["geojson"])["features"]}


def _airport_names(q: Q) -> dict[str, dict]:
    """OurAirports' name, IATA code and city by ICAO code (the airports map layer); empty when not loaded."""
    try:
        from worldmodel_api.flightlists import _airports
        return _airports(q)
    except Exception:  # noqa: BLE001 - no airports layer: Eurostat's own names are used
        return {}


def top_airports(q: Q, entity: str | None = None, limit: int = 15) -> list[dict]:
    if not _has(q, "airport_traffic"):
        return []
    where, params = "passengers > 0", []
    if entity:
        where += " AND entity_id = ?"
        params.append(entity)
    got = q(f"""SELECT airport, any_value(name) AS name, any_value(entity_id) AS entity_id, max(year) AS year,
                       arg_max(passengers, year) AS passengers, arg_max(freight_t, year) AS freight_t
                FROM airport_traffic WHERE {where} GROUP BY 1 ORDER BY 5 DESC LIMIT {int(limit)}""", params)
    names = _airport_names(q)
    for r in got:
        ap = names.get(str(r["airport"]).upper())
        if ap and ap.get("name"):
            r["name"] = ap["name"]
    return got


AIRPORT_SORTS = {"passengers": "passengers", "freight": "freight_t", "flights": "flights", "growth": "change",
                 "recovery": "vs_2019", "international": "intl_share"}
AIRPORT_SIZES = {"any": 0, "1m": 1e6, "5m": 5e6, "10m": 1e7, "25m": 2.5e7, "50m": 5e7}


def _place_members(q: Q, place: str) -> list[str]:
    """A country, or the countries in a group (continent, region, bloc...), as entity ids."""
    got = q("""WITH RECURSIVE m(id, depth) AS (SELECT ?::VARCHAR, 0
                 UNION SELECT s.member_id, m.depth + 1 FROM memberships s JOIN m ON s.group_id = m.id
                 WHERE s.valid_to IS NULL AND m.depth < 3)
               SELECT DISTINCT id FROM m""", [place]) if _has(q, "memberships") else [{"id": place}]
    return [r["id"] for r in got]


def airports_table(q: Q, place: str | None = None, year: int | None = None, sort: str = "passengers",
                   size: str = "any", limit: int = 50, flights_now: Callable[[], dict[str, float]] | None = None) -> dict:
    """The busiest airports, with filters: a country or group (place), one year or each airport's
    latest (year), what to rank by (sort: passengers, freight, flights, growth on the year before,
    recovery against 2019, international share), a smallest size in passengers a year (size).
    Each row: name, IATA, city, country, year, passengers, change on the year before and on 2019,
    international share, freight, passenger flights a day and passengers a flight (where the
    source gives flights), and flights a day now from OpenSky's daily lists (flights_now)."""
    empty = {"rows": [], "years": [], "places": [], "total": 0, "sort": sort, "size": size, "year": year, "place": place,
             "has": {}}
    if not _has(q, "airport_traffic"):
        return empty
    where, params = ["passengers > 0"], []
    if place:
        members = _place_members(q, place)
        where.append(f"entity_id IN ({', '.join('?' * len(members))})")
        params += members
    if year:
        where.append("year = ?")
        params.append(int(year))
    min_pax = AIRPORT_SIZES.get(size, 0)
    order = AIRPORT_SORTS.get(sort, "passengers")
    base = f"""WITH t AS (SELECT * FROM airport_traffic WHERE passengers > 0),
        pick AS (SELECT * FROM t WHERE {' AND '.join(where)}
                 QUALIFY row_number() OVER (PARTITION BY airport ORDER BY year DESC) = 1),
        r AS (SELECT p.airport, p.name, p.entity_id, p.year, p.passengers, p.freight_t, p.flights,
                     p.intl_passengers / p.passengers AS intl_share,
                     p.passengers / b.passengers - 1 AS change, p.passengers / c.passengers - 1 AS vs_2019
              FROM pick p
              LEFT JOIN t b ON b.airport = p.airport AND b.year = p.year - 1
              LEFT JOIN t c ON c.airport = p.airport AND c.year = 2019 AND p.year > 2019
              WHERE p.passengers >= ?)"""
    got = q(f"""{base} SELECT r.*, e.short_name AS country, count(*) OVER () AS total FROM r
                LEFT JOIN entities e ON e.entity_id = r.entity_id
                ORDER BY {order} DESC NULLS LAST, passengers DESC LIMIT {int(limit)}""", params + [min_pax])
    names = _airport_names(q)
    now = {}
    if flights_now:
        try:
            now = flights_now() or {}
        except Exception:  # noqa: BLE001 - no OpenSky lists saved
            now = {}
    rows = []
    for r in got:
        ap = names.get(str(r["airport"]).upper()) or {}
        fl = r["flights"]
        rows.append({"airport": r["airport"], "iata": ap.get("iata"), "name": ap.get("name") or r["name"] or r["airport"],
                     "city": ap.get("city"), "entity_id": r["entity_id"], "country": r["country"], "year": r["year"],
                     "passengers": r["passengers"], "change": r["change"], "vs_2019": r["vs_2019"], "intl_share": r["intl_share"],
                     "freight_t": r["freight_t"], "flights_day": fl / 365 if fl else None,
                     "per_flight": r["passengers"] / fl if fl else None,
                     "now_day": now.get(str(r["airport"]).upper())})
    years = [r["year"] for r in q("SELECT DISTINCT year FROM airport_traffic WHERE passengers > 0 ORDER BY year DESC", [])]
    places = q("""WITH c AS (SELECT entity_id, count(DISTINCT airport) AS n FROM airport_traffic
                             WHERE passengers > 0 AND entity_id IS NOT NULL GROUP BY 1)
                  SELECT c.entity_id AS id, e.short_name AS name, 'country' AS type, c.n FROM c JOIN entities e USING (entity_id)
                  UNION ALL
                  SELECT m.group_id, any_value(g.short_name), any_value(g.type), sum(c.n) FROM c
                  JOIN memberships m ON m.member_id = c.entity_id AND m.valid_to IS NULL
                  JOIN entities g ON g.entity_id = m.group_id AND g.type IN ('continent', 'subregion', 'intermediate_region', 'bloc', 'alliance', 'group')
                  GROUP BY 1 ORDER BY 3, 2""", []) if _has(q, "memberships") else []
    has = {k: any(r[k] is not None for r in rows) for k in ("freight_t", "flights_day", "intl_share", "change", "vs_2019", "now_day")}
    return {"rows": rows, "years": years, "places": places, "total": got[0]["total"] if got else 0, "sort": sort,
            "size": size, "year": year, "place": place, "has": has}


def _geo_counts(q: Q) -> dict[str, int]:
    if not _has(q, "geo_features"):
        return {}
    return {r["layer_id"]: r["n"] for r in q("SELECT layer_id, count(*) AS n FROM geo_features GROUP BY 1", [])}


def _layer_counts(q: Q, ids: list[str]) -> dict[str, int]:
    got = q(f"SELECT layer_id, feature_count FROM layers WHERE layer_id IN ({', '.join('?' * len(ids))})", ids)
    out = {r["layer_id"]: r["feature_count"] for r in got}
    if _has(q, "traffic_weekly"):  # the 'Ports against normal' layer is worked out, not stored
        out["port_pressure"] = q("SELECT count(DISTINCT place_id) AS n FROM traffic_weekly WHERE place_kind = 'port'", [])[0]["n"]
    return out


# ----------------------------------------------------------------------------- pages and cards
def transport(q: Q, min_deaths: int = 10) -> dict:
    tabs = {k: _present(q, v) for k, v in TRANSPORT_TABS.items()}
    ids = [i for v in tabs.values() for i in v]
    accidents = [e for e in _accidents(q, None, min_deaths, 300)]
    cps = chokepoints(q)
    return {"tabs": tabs, "names": _meta(q, ids), "chokepoints": cps, "choke_finding": choke_finding(cps), "ports": top_ports(q),
            "airports": top_airports(q), "infrastructure": _events(q, ["infrastructure"], None, 300),
            "accidents": accidents, "min_deaths": min_deaths,
            "loaded": {**_geo_counts(q), **_layer_counts(q, ["ports", "chokepoints", "ports_all", "airports", "shipping_lanes",
                                                               "cable_landings", "lng_terminals"])},
            "chokepoint_shores": catalogue.transport().get("chokepoints") or {}}


def _accidents(q: Q, entity: str | None, min_deaths: int, limit: int) -> list[dict]:
    where = "kind = 'transport' AND coalesce(deaths, 0) >= ?" + (" AND entity_id = ?" if entity else "")
    got = q(f"""SELECT subkind, title, start_date, place, url, detail, max(deaths) AS deaths,
                       list(DISTINCT entity_id ORDER BY entity_id) AS entities
                FROM events WHERE {where} GROUP BY subkind, title, start_date, place, url, detail
                ORDER BY start_date DESC LIMIT {int(limit)}""", [min_deaths] + ([entity] if entity else []))
    return [{**e, "start_date": _iso(e["start_date"])} for e in got]


def transport_country(q: Q, entity: str, min_deaths: int = 10) -> dict:
    tabs = {k: _present(q, v) for k, v in TRANSPORT_TABS.items()}
    ids = [i for v in tabs.values() for i in v]
    out = {"entity": entity, "tabs": tabs, "names": _meta(q, ids), "latest": _latest(q, ids, entity),
           "ports": top_ports(q, entity, 8), "airports": top_airports(q, entity, 8),
           "accidents": _accidents(q, entity, min_deaths, 20), "infrastructure": _events(q, ["infrastructure"], entity, 20)}
    if _has(q, "geo_features"):
        like = f"%{entity}%"
        got = q("""SELECT layer_id, feature_id, name, props FROM geo_features
                   WHERE layer_id IN ('cables', 'gas_pipelines', 'oil_pipelines', 'basins') AND countries LIKE ?""", [like])
        by: dict[str, list] = defaultdict(list)
        for g in got:
            p = json.loads(g["props"] or "{}")
            item = {"id": g["feature_id"], "name": g["name"]}
            if g["layer_id"] == "basins":
                share = (p.get("shares") or {}).get(entity)
                if not share or share < 0.01 and (p.get("of_country") or {}).get(entity, 0) < 0.05:
                    continue
                item.update(area=p.get("area"), share=share, of_country=(p.get("of_country") or {}).get(entity),
                            transboundary=p.get("transboundary"), countries=len(p.get("shares") or {}))
            elif g["layer_id"] == "cables":
                item.update(rfs=p.get("rfs"), planned=p.get("planned"))
            else:
                item.update(status=p.get("status"))
            by[g["layer_id"]].append(item)
        by["basins"].sort(key=lambda b: -(b.get("of_country") or 0))
        out["networks"] = {k: v[:40] for k, v in by.items()}
        out["counts"] = {k: len(v) for k, v in by.items()}
    return out


def tourism(q: Q) -> dict:
    tabs = {k: _present(q, v) for k, v in TOURISM_TABS.items()}
    ids = [i for v in tabs.values() for i in v]
    top: list[dict] = []
    for ind in ARRIVALS:  # the source whose newest full year is the latest; the first of them when level
        if ind not in ids:
            continue
        # one year for everyone, the newest nearly all report: each country's own latest set 2019 beside 2020, when borders closed
        got = q("""WITH v AS (SELECT s.entity_id, e.short_name AS name, year(s.period_start) AS year, max(s.value) AS value
                              FROM series s JOIN entities e USING (entity_id)
                              WHERE s.indicator_id = ? AND s.breakdown = '' AND s.variant = 'central' AND e.type = 'country' GROUP BY 1, 2, 3),
                        n AS (SELECT year, count(*) AS n FROM v GROUP BY 1)
                   SELECT * FROM v WHERE year = (SELECT max(year) FROM n WHERE n >= 0.9 * (SELECT max(n) FROM n))
                   ORDER BY value DESC LIMIT 20""", [ind])
        if got and (not top or got[0]["year"] > top[0]["year"]):
            top = [{**t, "indicator": ind} for t in got]
    return {"tabs": tabs, "names": _meta(q, ids), "top": top, "covid": COVID,
            "loaded": _layer_counts(q, ["heritage_sites", "visited_sites", "airports"])}


def tourism_country(q: Q, entity: str) -> dict:
    tabs = {k: _present(q, v) for k, v in TOURISM_TABS.items()}
    ids = [i for v in tabs.values() for i in v]
    origins = []
    for ind in ("nz_visitor_arrivals", "unt_arrivals"):
        if ind not in ids:
            continue
        got = q("""SELECT breakdown, year(period_start) AS year, value FROM series
                   WHERE indicator_id = ? AND entity_id = ? AND breakdown LIKE 'origin=%' AND variant = 'central'
                   QUALIFY row_number() OVER (PARTITION BY breakdown ORDER BY period_start DESC) = 1
                   ORDER BY value DESC LIMIT 10""", [ind, entity])
        if got:
            names = _names(q, [g["breakdown"][7:] for g in got])
            origins = [{"id": g["breakdown"][7:], "name": names.get(g["breakdown"][7:], g["breakdown"][7:]), "year": g["year"],
                        "value": g["value"], "indicator": ind} for g in got]
            break
    sites = []
    try:
        row = q("SELECT geojson FROM layers WHERE layer_id = 'heritage_sites'", [])
        if row:
            sites = [f["properties"] for f in json.loads(row[0]["geojson"])["features"]
                     if entity in str(f["properties"].get("countries") or "").split(",")]
    except Exception:  # noqa: BLE001
        sites = []
    sites.sort(key=lambda s: s.get("year") or 0)
    return {"entity": entity, "tabs": tabs, "names": _meta(q, ids), "latest": _latest(q, ids, entity),
            "origins": origins, "sites": sites, "covid": COVID}



# ----------------------------------------------------------------------------- the page's headline strip and findings
def _pct(a, b) -> float | None:
    return round(100 * (a / b - 1), 1) if a is not None and b else None


def choke_finding(rows: list[dict]) -> str:
    """The biggest fall and the biggest rise against a year before, as a sentence."""
    moved = [r for r in rows if r.get("change") is not None and abs(r["change"]) >= 10 and (r.get("year_before") or 0) >= 2]
    if not moved:
        return "Ships through the main straits and canals much as a year before" if rows else ""
    down = min(moved, key=lambda r: r["change"])
    up = max(moved, key=lambda r: r["change"])
    parts = []
    if down["change"] < 0:
        parts.append(f"{down['name']} traffic {abs(down['change']):.0f}% below a year before")
    if up["change"] > 0:
        parts.append(f"{up['name']} up {up['change']:.0f}%")
    return "; ".join(parts)


def country_ports(q: Q, entity: str, n: int = 6, months: int = 36) -> dict:
    """A country's busiest ports: ship calls each month for the last few years, the last 12
    months against the 12 before, and the finding."""
    if not _has(q, "port_traffic"):
        return {"entity": entity, "ports": [], "finding": ""}
    got = q("""SELECT port_id, year, month, calls FROM port_traffic WHERE entity_id = ? AND calls IS NOT NULL
               ORDER BY year, month""", [entity])
    if not got:
        return {"entity": entity, "ports": [], "finding": ""}
    by: dict = defaultdict(list)
    for g in got:
        by[g["port_id"]].append((g["year"] * 12 + g["month"] - 1, g["calls"]))
    last = max(k for pts in by.values() for k, _ in pts)
    names = _port_names(q)
    out = []
    for pid, pts in by.items():
        d = dict(pts)
        now = round(sum(d.get(k, 0) for k in range(last - 11, last + 1)))
        before = sum(d.get(k, 0) for k in range(last - 23, last - 11))
        out.append({"port_id": pid, "name": names.get(pid, pid), "calls_12m": now, "change": _pct(now, before),
                    "months": [[f"{k // 12}-{k % 12 + 1:02d}", d.get(k, 0)] for k in range(last - months + 1, last + 1)]})
    out.sort(key=lambda p: -p["calls_12m"])
    top = out[:n]
    finding = ""
    if top:
        finding = f"{top[0]['name']} the busiest, {top[0]['calls_12m']:,.0f} ship calls in the last 12 months"
        rise = max((p for p in top[1:] if p["change"] is not None), key=lambda p: abs(p["change"]), default=None)
        if rise and abs(rise["change"]) >= 3:
            finding += f"; {rise['name']} {'up' if rise['change'] > 0 else 'down'} {abs(rise['change']):.0f}% on a year"
    to = f"{last // 12}-{last % 12 + 1:02d}"
    return {"entity": entity, "to": to, "ports": top, "finding": finding,
            "total_12m": sum(p["calls_12m"] for p in out), "change": _pct(sum(p["calls_12m"] for p in out),
                                                                           sum(sum(dict(by[p["port_id"]]).get(k, 0) for k in range(last - 23, last - 11)) for p in out))}


def heads(q: Q, home: str = "NZL") -> list[dict]:
    """The Transport page's strip: ships through the chokepoints, world air passengers, the home
    country's ship calls, and the cables and pipelines the app's own list has cut in the last 12 months."""
    out = []
    cps = chokepoints(q)
    now = sum(c["now"] or 0 for c in cps)
    before = sum(c["year_before"] or 0 for c in cps if c["now"] is not None)
    if now:
        ch = _pct(now, before)
        out.append({"id": "chokepoints", "label": "Ships through chokepoints", "value": f"{now:,.0f} a day", "tab": "sea",
                    "note": (f"{'▲' if ch >= 0 else '▼'} {abs(ch):.0f}% on a year before" if ch is not None else "") + f" ({len(cps)} straits and canals)",
                    "tone": "good" if (ch or 0) >= 0 else "bad"})
    air = q("""SELECT year(period_start) AS y, value AS v FROM series WHERE indicator_id = 'air_passengers' AND entity_id = 'world'
               AND breakdown = '' AND variant = 'central' AND status = 'E' ORDER BY period_start DESC LIMIT 2""", [])
    if air:
        ch = _pct(air[0]["v"], air[1]["v"]) if len(air) > 1 else None
        out.append({"id": "air", "label": "World air passengers", "value": f"{air[0]['v'] / 1e9:.1f} bn" if air[0]["v"] >= 1e9 else f"{air[0]['v'] / 1e6:.0f} m",
                    "tab": "air", "note": (f"{'▲' if ch >= 0 else '▼'} {abs(ch):.0f}% on a year " if ch is not None else "") + f"({air[0]['y']})",
                    "tone": "good" if (ch or 0) >= 0 else "bad"})
    cp = country_ports(q, home, 50, 1)
    if cp["ports"]:
        name = _names(q, [home]).get(home, home)
        ch = cp["change"]
        out.append({"id": "ports", "label": f"{name}: ship calls", "value": f"{cp['total_12m'] / 12:,.0f} a month", "tab": "sea",
                    "note": (f"{'▲' if ch >= 0 else '▼'} {abs(ch):.0f}% on a year, " if ch is not None else "") + f"12 months to {cp['to']}",
                    "tone": "good" if (ch or 0) >= 0 else "bad"})
    # a hand-checked list with one row per country: an empty year means nothing has been added, not that nothing was cut
    cuts = q("""SELECT DISTINCT title, start_date AS day, start_date >= current_date - INTERVAL 365 DAY AS new FROM events
                WHERE kind = 'infrastructure' AND subkind IN ('cable', 'power_cable', 'pipeline', 'oil', 'gas') ORDER BY day DESC, title""", [])
    new = [c for c in cuts if c["new"]]
    if cuts:
        out.append({"id": "cuts", "label": "Cables and pipelines cut", "value": str(len(new)) if new else "none listed", "tab": "networks",
                    "note": f"in the last 12 months; latest: {new[0]['title']} ({new[0]['day']:%b %Y})" if new
                    else f"since {cuts[0]['day']:%B %Y}, the newest on the app's own list", "tone": "bad" if new else "neutral"})
    return out


def airport(q: Q, codes: list[str]) -> dict:
    """One airport's passengers and freight each year, by any of its codes (ICAO or IATA), from
    the yearly airport figures kept (Eurostat for Europe; files saved by hand for NZ, Australia,
    the UK and the US)."""
    codes = [c.strip().upper() for c in codes if c and c.strip()]
    if not codes or not _has(q, "airport_traffic"):
        return {"years": [], "name": None}
    got = q(f"""SELECT year, max(passengers) AS passengers, max(freight_t) AS freight_t, any_value(name) AS name
                FROM airport_traffic WHERE upper(airport) IN ({', '.join('?' * len(codes))})
                GROUP BY year ORDER BY year""", codes)
    return {"years": [{"year": r["year"], "passengers": r["passengers"], "freight_t": r["freight_t"]} for r in got],
            "name": next((r["name"] for r in got if r["name"]), None)}
