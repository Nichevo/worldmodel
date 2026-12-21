"""The Satellite home page: what changed, sorted by the question you came with.

Three ways in, each over the same finds that the satellite watches already worked out and kept
(worthwatch.pool, so nothing is fetched here):

* near: places you watch: New Zealand, your fields, the farming regions, and places you added
  (setting sat_places, name -> [west, south, east, north]);
* news: disasters and events, possible oil slicks, radar ship spots and ships gone silent;
* commodity: finds tied to one commodity: the farming regions' main products, and finds near the
  refineries, LNG terminals and power plants already on the map.

Every find gets how old its picture is, and a "so what": the places the map already knows near it
(layer_items) and the figures it bears on (sector pages, port pressure, the country page). The quiet
rules, your marks and "Not now" apply here as on the Briefing's Worth a look card.
"""

from __future__ import annotations

import math
import os
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, date, datetime

from worldmodel_contract import local
from worldmodel_contract import sectors as sec
from worldmodel_contract.thennow import in_nz

from worldmodel_api import darkships, fieldwatch, regionwatch, worthwatch

Rows = Callable[..., list[dict]]

DOORS = ("near", "news", "commodity")
NEWS_WATCHES = {"event", "slick", "radar", "dark", "meet", "heat"}
NEAR_WATCHES = {"field", "region", "official"}
COMMODITIES = ("wheat", "maize", "rice", "soybeans", "dairy", "oil", "gas", "coal", "copper", "steel", "lithium")
# What each farming region is mostly farmed for (sector ids).
REGION_SECTORS: dict[str, tuple[str, ...]] = {
    "northland": ("dairy", "beef"), "waikato": ("dairy",), "taranaki": ("dairy",), "manawatu": ("dairy", "sheep"),
    "hawkes_bay": ("fruit", "sheep"), "canterbury": ("dairy", "wheat", "sheep"), "otago": ("sheep", "dairy"),
    "southland": ("dairy", "sheep"), "murray_darling": ("wheat", "cotton"), "us_corn_belt": ("maize", "soybeans"),
    "ukraine": ("wheat", "maize", "veg_oils"), "punjab": ("wheat", "rice"),
    "wa_wheatbelt": ("wheat", "barley_feed"), "darling_downs": ("wheat", "cotton", "beef"),
    "us_wheat_plains": ("wheat",), "central_valley": ("fruit", "vegetables", "dairy"), "canada_prairies": ("wheat", "veg_oils"),
    "mato_grosso": ("soybeans", "maize", "cotton"), "parana": ("soybeans", "maize", "wheat"), "pampas": ("soybeans", "maize", "wheat", "beef"),
    "paris_basin": ("wheat", "barley_feed"), "east_anglia": ("wheat", "barley_feed", "sugar"), "south_russia": ("wheat", "veg_oils"),
    "north_kazakhstan": ("wheat",), "punjab_pk": ("wheat", "rice", "cotton"), "uttar_pradesh": ("wheat", "rice", "sugar"),
    "north_china_plain": ("wheat", "maize"), "northeast_china": ("maize", "soybeans", "rice"), "central_thailand": ("rice", "sugar"),
    "mekong_delta": ("rice",), "nile_delta": ("wheat", "rice", "cotton"), "sa_maize_triangle": ("maize", "veg_oils"),
    "mississippi_delta": ("soybeans", "rice", "cotton"), "red_river_valley": ("wheat", "soybeans", "sugar"), "eastern_corn_belt": ("maize", "soybeans"),
    "texas_high_plains": ("cotton", "wheat"), "palouse": ("wheat", "barley_feed"), "nebraska_platte": ("maize", "soybeans", "beef"),
    "bajio": ("maize", "vegetables"), "sinaloa": ("maize", "vegetables"), "rio_grande_do_sul": ("soybeans", "rice", "wheat"), "goias": ("soybeans", "maize", "sugar"),
    "magdeburg_borde": ("wheat", "sugar", "veg_oils"), "poland_central": ("wheat", "maize"), "castile": ("wheat", "barley_feed"),
    "po_valley": ("maize", "rice", "dairy"), "danube_plain": ("wheat", "maize", "veg_oils"), "hungary_plain": ("maize", "wheat", "veg_oils"),
    "denmark_jutland": ("barley_feed", "pork", "dairy"), "anatolia": ("wheat", "barley_feed"), "fergana": ("cotton", "wheat"),
    "madhya_pradesh": ("soybeans", "wheat"), "maharashtra": ("cotton", "soybeans", "sugar"), "godavari_delta": ("rice",), "bangladesh": ("rice",),
    "ayeyarwady": ("rice",), "central_luzon": ("rice",), "java": ("rice",), "yangtze_plain": ("rice", "wheat"), "sichuan_basin": ("rice", "veg_oils", "pork"),
    "xinjiang_cotton": ("cotton", "wheat"), "northern_nigeria": ("maize", "vegetables"), "senegal_groundnut": ("veg_oils",), "mali_cotton": ("cotton", "maize"),
    "ethiopia_arsi": ("wheat", "barley_feed"), "sudan_gezira": ("cotton", "wheat"), "kenya_uasin_gishu": ("maize", "wheat"), "zambia_central": ("maize", "soybeans"),
    "morocco_chaouia": ("wheat", "barley_feed"),
    "bay_of_plenty": ("fruit", "dairy"),
    "marlborough": ("wine", "sheep"),
    "wimmera": ("wheat", "barley_feed", "veg_oils"),
    "sa_yorke": ("wheat", "barley_feed"),
    "nsw_central_west": ("wheat", "veg_oils", "sheep"),
    "gippsland": ("dairy",),
    "burdekin": ("sugar",),
    "illinois": ("maize", "soybeans"),
    "south_dakota": ("maize", "soybeans", "wheat"),
    "montana_triangle": ("wheat", "barley_feed"),
    "oklahoma_wheat": ("wheat", "beef"),
    "georgia_coastal": ("cotton", "veg_oils"),
    "wisconsin": ("dairy", "maize"),
    "idaho_snake": ("vegetables", "wheat", "dairy"),
    "ontario": ("maize", "soybeans"),
    "alberta": ("veg_oils", "wheat", "barley_feed", "beef"),
    "manitoba": ("wheat", "veg_oils", "soybeans"),
    "mato_grosso_do_sul": ("soybeans", "maize", "beef"),
    "matopiba": ("soybeans", "cotton", "maize"),
    "sao_paulo": ("sugar", "fruit"),
    "minas_coffee": ("coffee", "dairy"),
    "cordoba_ar": ("soybeans", "maize", "veg_oils"),
    "uruguay": ("soybeans", "beef", "dairy"),
    "paraguay_east": ("soybeans", "maize"),
    "santa_cruz_bo": ("soybeans", "sugar", "beef"),
    "colombia_coffee": ("coffee",),
    "chile_central": ("fruit", "wine"),
    "aquitaine": ("maize", "wine"),
    "netherlands": ("dairy", "vegetables", "sugar"),
    "ireland_south": ("dairy", "beef"),
    "moravia": ("wheat", "maize", "veg_oils"),
    "vojvodina": ("maize", "wheat", "veg_oils"),
    "black_earth": ("wheat", "sugar", "veg_oils"),
    "volga": ("wheat", "veg_oils"),
    "altai": ("wheat",),
    "ukraine_west": ("maize", "wheat", "veg_oils"),
    "thessaly": ("cotton", "wheat"),
    "andalusia": ("veg_oils", "wheat"),
    "bihar": ("rice", "wheat", "maize"),
    "west_bengal": ("rice",),
    "gujarat": ("cotton", "veg_oils"),
    "cauvery": ("rice",),
    "sindh": ("rice", "cotton", "wheat", "sugar"),
    "sanjiang": ("rice", "soybeans"),
    "inner_mongolia": ("maize", "beef"),
    "hunan": ("rice", "veg_oils"),
    "guangxi": ("sugar",),
    "isan": ("rice", "sugar"),
    "red_river_vn": ("rice",),
    "cambodia": ("rice",),
    "johor": ("palm_oil",),
    "riau": ("palm_oil",),
    "tokachi": ("wheat", "dairy", "sugar"),
    "khuzestan": ("wheat", "maize", "sugar"),
    "tanzania_highlands": ("maize", "tea"),
    "malawi_central": ("maize", "veg_oils"),
    "mashonaland": ("maize", "soybeans"),
    "ivory_coast_cocoa": ("cocoa",),
    "ghana_cocoa": ("cocoa",),
    "uganda_east": ("maize", "coffee", "sugar"),
    "western_cape": ("wheat", "veg_oils", "wine"),
    "tunisia_north": ("wheat", "barley_feed", "veg_oils"),
    "ethiopia_gojjam": ("maize", "wheat"),
}
FUEL_SECTORS = {"coal": "coal", "gas": "gas", "oil": "oil", "petcoke": "oil", "nuclear": "uranium"}
# Places from the map looked for round a find, and how far: land finds, sea finds, events.
NEAR_LAYERS = ("ports", "refineries", "lng_terminals", "power_plants", "airports", "military_bases", "datacentres", "major_cities")
NEAR_KM = {"land": 10.0, "sea": 40.0, "event": 50.0}
ONE = {"ports": ("port", "ports"), "refineries": ("refinery", "refineries"), "lng_terminals": ("LNG terminal", "LNG terminals"),
       "power_plants": ("power plant", "power plants"), "airports": ("airport", "airports"), "military_bases": ("military base", "military bases"),
       "datacentres": ("data centre", "data centres"), "major_cities": ("big city", "big cities")}
MOST = 40
FIRST = 10  # cards shown before "Show more"
PER_KIND = 3  # ... and at most this many of one kind among them
# The kind of change each watch finds, as the chips name them (each find has exactly one, so the counts add up).
KINDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "land": ("Land and buildings", ("built", "gone", "bare", "official", "mine")),
    "farm": ("Farms and crops", ("field", "region", "crop")),
    "ship": ("Ships at sea", ("dark", "meet", "radar")),
    "disaster": ("Disasters and spills", ("event", "slick")),
    "plant": ("Plants and lights", ("heat", "lights")),
    "project": ("Projects being built", ("project",)),
    "yard": ("Shipyards", ("yard",)),
    "zone": ("My zones", ("zone",)),
}
KIND_OF = {w: k for k, (_label, ws) in KINDS.items() for w in ws}
# Where each watch's finds come from, said on every card: a picture, or not.
SOURCE: dict[str, tuple[str, str]] = {
    "built": ("sat", "Yearly land map from satellite pictures (Esri 10 m)"), "gone": ("sat", "Yearly land map from satellite pictures (Esri 10 m)"),
    "bare": ("sat", "Yearly land map from satellite pictures (Esri 10 m)"), "mine": ("sat", "Yearly land map from satellite pictures (Esri 10 m)"),
    "official": ("sat", "Yearly land map from satellite pictures, against homes consented"),
    "field": ("sat", "Satellite pictures (Sentinel-2)"), "region": ("sat", "Satellite pictures (Sentinel-2), 12 sample fields"),
    "crop": ("sat", "Satellite index (NOAA vegetation health)"), "zone": ("sat", "Satellite pictures of your zone"),
    "project": ("sat", "Satellite pictures of the project"),
    "yard": ("sat", "Radar satellite picture of the yard (Sentinel-1)"), "heat": ("sat", "Heat seen by satellite (NASA FIRMS)"),
    "lights": ("sat", "Night-light satellite pictures (NASA Black Marble)"), "radar": ("sat", "Radar satellite picture (Sentinel-1, via Global Fishing Watch)"),
    "slick": ("sat", "Radar satellite picture (Sentinel-1, via Cerulean)"), "event": ("report", "Disaster alert (GDACS or Copernicus)"),
    "dark": ("ais", "Ship tracking (AIS position reports), not a picture"), "meet": ("ais", "Ship tracking (AIS, via Global Fishing Watch), not a picture"),
}
GROUP_KM = 30.0  # silent ships closer than this to one another share a card


def _sector_name(sid: str) -> str:
    s = sec.sector(sid)
    return s["name"] if s else sid.replace("_", " ")


def _link_sector(sid: str, iso: str | None = None) -> dict:
    return {"label": _sector_name(sid), "href": f"/sectors/{sid}" + (f"?country={iso}" if iso else "")}


# ----------------------------------------------------------------------------- how old the picture is
def _days(when: str | None, now: datetime) -> float | None:
    if not when:
        return None
    try:
        t = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
    except ValueError:
        try:
            t = datetime.fromisoformat(str(when)[:10])
        except ValueError:
            return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    return max(0.0, (now - t).total_seconds() / 86400)


def _ago(d: float) -> str:
    if d < 1 / 24:
        return "under an hour"
    if d < 1:
        h = round(d * 24)
        return f"{h} hour{'s' if h != 1 else ''}"
    n = round(d)
    if n < 60:
        return f"{n} day{'s' if n != 1 else ''}"
    m = round(d / 30.4)
    return f"{m} months"


def age(f: dict, now: datetime) -> str | None:
    """How old the picture (or report) behind a find is, in words."""
    kind, when = f.get("when_kind"), f.get("when")
    if kind == "yearly map" and when:
        return f"From the {str(when)[:4]} yearly map"
    if kind == "recent":
        return f"Pictures from the last {f.get('days') or regionwatch.RECENT_DAYS} days"
    d = _days(when, now)
    if d is None:
        return None
    if kind == "alert":
        return f"Alert {_ago(d)} old"
    if kind == "reports":
        return f"Last heard {_ago(d)} ago"
    if kind == "month" and when:
        return f"Monthly picture, {datetime.strptime(str(when)[:7], '%Y-%m'):%B %Y}"
    if kind == "week":
        return f"Weekly reading {_ago(d)} old"
    if kind == "heat":
        return f"Heat last seen {_ago(d)} ago"
    return f"Picture {_ago(d)} old"


# ----------------------------------------------------------------------------- places near a find
_NEAR: OrderedDict = OrderedDict()  # (build, lon, lat, km) -> places near, the last NEAR_KEPT kept
NEAR_KEPT = 3000


def _build(q: Rows) -> str:
    """The build answers from the warehouse's own rows() are kept for; "none" (nothing kept) for any other q."""
    try:
        from worldmodel_api import core

        return core._build_id() if q is core.rows else "none"
    except Exception:  # noqa: BLE001 - no warehouse yet
        return "none"


def near(q: Rows, lon: float, lat: float, km: float) -> list[dict]:
    """Items of the map's place layers within km, nearest first, one row per item. Kept per build: the home page
    asks for every find on each call (some 300 queries, and as many table checks, a call before they were kept)."""
    build = _build(q)
    key = (build, round(lon, 4), round(lat, 4), km)
    hit = _NEAR.get(key) if build != "none" else None
    if hit is not None:
        return list(hit)
    try:
        if not q("SELECT 1 FROM information_schema.tables WHERE table_name = 'layer_items'", []):
            return []
    except Exception:  # noqa: BLE001 - no warehouse yet
        return []
    dlat = km / 111.32
    dlon = km / (111.32 * max(0.05, math.cos(math.radians(lat))))
    got = q("""SELECT layer_id, item_id, any_value(name) AS name, any_value(category) AS category, any_value(size) AS size,
                      any_value(entity_id) AS entity_id, any_value(lat) AS lat, any_value(lon) AS lon
               FROM layer_items WHERE layer_id IN (SELECT unnest(?)) AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?
               GROUP BY layer_id, item_id LIMIT 300""",
            [list(NEAR_LAYERS), lat - dlat, lat + dlat, lon - dlon, lon + dlon])
    out = []
    for r in got:
        r["km"] = round(math.hypot((r["lat"] - lat) * 111.32, (r["lon"] - lon) * 111.32 * math.cos(math.radians(lat))), 1)
        if r["km"] <= km:
            out.append(r)
    out.sort(key=lambda r: r["km"])
    if build != "none":
        _NEAR[key] = out
    while len(_NEAR) > NEAR_KEPT:
        _NEAR.popitem(last=False)
    return list(out)


def _near_sectors(items: list[dict]) -> list[str]:
    out = []
    for r in items:
        if r["layer_id"] == "refineries":
            out.append("oil")
        elif r["layer_id"] == "lng_terminals":
            out.append("gas")
        elif r["layer_id"] == "power_plants":
            s = FUEL_SECTORS.get(str(r.get("category") or "").strip().lower())
            if s:
                out.append(s)
    return list(dict.fromkeys(out))


def _count_words(items: list[dict]) -> str:
    by: dict[str, int] = {}
    mw = 0.0
    for r in items:
        by[r["layer_id"]] = by.get(r["layer_id"], 0) + 1
        if r["layer_id"] == "power_plants" and r.get("size"):
            mw += float(r["size"])
    parts = []
    for lid in NEAR_LAYERS:
        n = by.get(lid)
        if not n:
            continue
        w = f"{n} {ONE[lid][0] if n == 1 else ONE[lid][1]}"
        if lid == "power_plants" and mw >= 1:
            w += f" ({round(mw):,} MW)"
        parts.append(w)
    return ", ".join(parts)


# ----------------------------------------------------------------------------- so what
def _region_of(lon: float | None, lat: float | None) -> dict | None:
    if lon is None or lat is None:
        return None
    for r in regionwatch.REGIONS:
        w, s, e, n = r["box"]
        if w <= lon <= e and s <= lat <= n:
            return r
    return None


def so_what(f: dict, items: list[dict]) -> dict:
    """{"text", "links": [{label, href}], "sectors": [sector ids]} for one find."""
    w, lon, lat = f["watch"], f.get("lon"), f.get("lat")
    iso = f.get("country") or next((r["entity_id"] for r in items if r.get("entity_id")), None)
    links: list[dict] = []
    sectors: list[str] = []
    text = ""
    nearest = items[0] if items else None
    if w == "region":
        sectors = list(REGION_SECTORS.get(f.get("region") or "", ()))
        names = [_sector_name(s).lower() for s in sectors]
        text = (f"Farmed mostly for {' and '.join(names)}. A greener or browner season here shows up months later in "
                "production, exports and prices.") if names else "A greener or browner season shows up later in farm output."
        links = [_link_sector(s, iso) for s in sectors]
    elif w == "field":
        reg = _region_of(lon, lat)
        text = "Your own field."
        if reg:
            sectors = list(REGION_SECTORS.get(reg["id"], ()))
            text += f" Compare it with the {reg['name']} region line: if the region moved the same way, it is the season, not the field."
            links.append({"label": f"{reg['name']} region line", "href": f"/spotting?tab=regions&region={reg['id']}"})
    elif w == "official":
        text = ("Land newly built on, from the yearly map, against homes consented. When they differ, building is either "
                "running ahead of consents or consented homes are not being built yet.")
        links.append({"label": "New Zealand", "href": "/entity/NZL"})
    elif w in ("built", "gone", "bare"):
        lead = {"built": "Land newly built on", "gone": "Built-up land that went back to fields or bush",
                "bare": "New bare ground: often a mine, quarry or building site"}[w]
        where = f"; nearest known place: {nearest['name']} ({ONE[nearest['layer_id']][0]}, {nearest['km']} km)" if nearest else ""
        text = lead + where + "."
        sectors = _near_sectors(items)
    elif w in ("radar", "dark", "slick"):
        port = next((r for r in items if r["layer_id"] == "ports"), None)
        sectors = _near_sectors(items)
        if w == "slick":
            sectors = list(dict.fromkeys(["oil", *sectors]))
        bits = []
        if port:
            bits.append(f"{port['km']} km from the port of {port['name']}")
            links.append({"label": f"{port['name']}: ships against normal", "href": f"/transport?tab=pressure&place=port:{port['item_id']}"})
        else:
            bits.append("away from any port the app knows")
        if w == "radar":
            bits.append("a ship seen on radar that sent no position report: a fishing boat, a ship hiding where it goes, or a false echo")
        elif w == "dark":
            bits.append("a ship that stopped reporting at sea; ships sometimes do this to hide a meeting or a port call")
        else:
            bits.append("a dark streak on radar, which can be spilt oil, a natural seep or calm water")
        text = bits[0][0].upper() + bits[0][1:] + "; " + bits[1] + "."
    elif w == "meet":
        port = next((r for r in items if r["layer_id"] == "ports"), None)
        sectors = [f["sector"]] if f.get("sector") else []
        text = ("Two ships side by side for hours far from port: catch, cargo or fuel can change hands out of sight of any port. "
                + {"oil": "A tanker was one of them, so this may be oil moved ship to ship, a way round sanctions and port checks.",
                   "fish": "A fishing boat was one of them, so this may be catch handed to a carrier, which lets boats stay out longer."}
                .get(f.get("sector") or "", "")).strip()
        if port:
            links.append({"label": f"{port['name']}: ships against normal", "href": f"/transport?tab=pressure&place=port:{port['item_id']}"})
        links.append({"label": "Meetings and fishing", "href": "/spotting?tab=meetings"})
    elif w == "heat":
        sectors = [f["sector"]] if f.get("sector") else []
        text = ("Heat seen from space at a plant follows whether it is running: a refinery or plant that goes quiet may be shut "
                "for repairs or by an outage, which can move fuel and power prices; one newly hot may be starting up. "
                "Cloud can hide heat for days, so check the next clear days.")
        links.append({"label": "All plants watched", "href": f"/spotting?tab=home&door=commodity&pick=commodity:{f.get('sector') or 'oil'}"})
    elif w == "lights":
        if str(f.get("mark_id") or "").startswith("event:"):
            text = ("Lights going out after a disaster mean power cut or people gone; how fast they come back shows how fast the place "
                    "recovers. Clouds hide nights, so it counts clear nights only.")
            links.append({"label": "The event", "href": f.get("open") or "/spotting?tab=events"})
        else:
            text = ("Light at night follows people and work: a town growing, a plant or mine opening or shutting, a place in trouble. "
                    "Against the same month a year before, so the season does not count.")
            port = next((r for r in items if r["layer_id"] == "ports"), None)
            if port:
                links.append({"label": f"{port['name']}: ships against normal", "href": f"/transport?tab=pressure&place=port:{port['item_id']}"})
        links.append({"label": "Night lights", "href": "/spotting?tab=lights"})
        sectors = _near_sectors(items)
    elif w == "mine":
        sectors = []
        text = ("A mine whose bare ground keeps growing is digging new pits or piling more waste, so it is likely producing more; one "
                "shrinking may be worked out, closed or being planted over. The outlines do not say what is mined: check the pictures "
                "and the places nearby.")
        links.append({"label": "Flares and mines", "href": "/spotting?tab=extract"})
    elif w == "crop":
        sectors = [f["sector"]] if f.get("sector") else []
        text = ("Crops under stress now show up as smaller harvests months later, then in exports and prices. "
                "The index compares each week with the same week of every year since 1982.")
        links.append({"label": "Every grower", "href": f.get("open") or "/spotting?tab=home&door=commodity"})
    elif w == "event" and f.get("inside"):
        ins = f["inside"]
        text = ins["words"]
        sectors = [s_["id"] for s_ in ins.get("sectors") or [] if s_["id"] != "ports"]
        port = next(iter(((ins.get("places") or {}).get("ports") or {}).get("items") or []), None)
        if port:
            links.append({"label": f"{port['name']}: ships against normal", "href": f"/transport?tab=pressure&place=port:{port['id']}"})
        links.append({"label": "Everything inside", "href": f"/spotting?tab=events&event={f.get('mark_id') or ''}"})
    elif w == "event":
        cw = _count_words(items)
        text = f"Within {NEAR_KM['event']:.0f} km: {cw}." if cw else f"No ports, plants or big cities the app knows within {NEAR_KM['event']:.0f} km."
        sectors = _near_sectors(items)
        port = next((r for r in items if r["layer_id"] == "ports"), None)
        if port:
            links.append({"label": f"{port['name']}: ships against normal", "href": f"/transport?tab=pressure&place=port:{port['item_id']}"})
    if w not in ("region", "field"):
        links += [_link_sector(s, iso) for s in sectors if all(x["href"].split("?")[0] != f"/sectors/{s}" for x in links)]
    if iso and w not in ("official", "field") and len(iso) == 3:
        links.append({"label": "The country", "href": f"/entity/{iso}"})
    return {"text": text, "links": links[:5], "sectors": sectors}


# ----------------------------------------------------------------------------- which way in
def _in_box(lon: float | None, lat: float | None, b: list[float]) -> bool:
    return lon is not None and lat is not None and b[0] <= lon <= b[2] and b[1] <= lat <= b[3]


def tags(f: dict, places: dict[str, list[float]]) -> dict:
    """The ways in a find shows under, and the chips it counts for."""
    lon, lat = f.get("lon"), f.get("lat")
    doors, picks = set(), set()
    nz = f.get("place") == 2 or (lon is not None and lat is not None and in_nz(lon, lat))
    if nz:
        doors.add("near")
        picks.add("nz")
    if f["watch"] in NEAR_WATCHES:
        doors.add("near")
        if f["watch"] == "field":
            picks.add("fields")
        if f.get("region"):
            picks.add(f"region:{f['region']}")
    for name, b in places.items():
        if _in_box(lon, lat, b):
            doors.add("near")
            picks.add(f"place:{name}")
    if f["watch"] == "lights" and str(f.get("mark_id") or "").startswith("event:"):
        doors.add("news")
        picks.add("events")
    if f["watch"] in NEWS_WATCHES:
        doors.add("news")
        picks.add({"event": "events", "slick": "spills", "radar": "ships", "dark": "ships", "meet": "ships", "heat": "plants"}[f["watch"]])
    for s in f.get("so_what", {}).get("sectors") or []:
        if s in COMMODITIES:
            doors.add("commodity")
            picks.add(f"commodity:{s}")
    return {"doors": sorted(doors), "picks": sorted(picks)}


# ----------------------------------------------------------------------------- what to set up
def setup(s: dict, counts: dict[str, int]) -> list[dict]:
    """Short "get more from it" hints: watches switched off, keys missing, nothing added yet."""
    out = []
    if s.get("watch_dark_ships", True) and not (os.environ.get("GFW_API_TOKEN") or "").strip():
        out.append({"text": "Radar ship spots, ships meeting at sea and fishing by sea zone need a free Global Fishing Watch key (GFW_API_TOKEN).",
                    "label": "Keys you can add", "href": "/data#keys"})
    if s.get("watch_night_lights", True) and not (os.environ.get("EARTHDATA_TOKEN") or "").strip():
        out.append({"text": "Night lights (places brighter or darker than a year before, lights out after a disaster) need a free NASA Earthdata token (EARTHDATA_TOKEN).",
                    "label": "Keys you can add", "href": "/data#keys"})
    if s.get("watch_fields", True) and not counts.get("fields"):
        out.append({"text": "No fields watched yet: click the middle of a field you care about and the app reads how green it is every few days.",
                    "label": "Add a field", "href": "/spotting?tab=fields"})
    off = [label for key, label in (("watch_disasters", "disasters and events"), ("watch_slicks", "oil slicks"), ("watch_dark_ships", "dark ships"),
                                    ("watch_buildings", "buildings and land"), ("watch_fields", "field watch"), ("watch_regions", "farming regions"),
                                    ("watch_consents", "homes consented"), ("watch_plant_heat", "plants running"),
                                    ("watch_meetings", "ships meeting at sea"), ("watch_night_lights", "night lights"),
                                    ("watch_crop_health", "crop health"), ("watch_mines", "mine activity")) if not s.get(key, True)]
    if off:
        out.append({"text": f"Switched off: {', '.join(off)}.", "label": "Settings > Satellite", "href": "/settings#spotting"})
    return out


# ----------------------------------------------------------------------------- the page
def group_ships(finds: list[dict], q: Rows | None = None) -> list[dict]:
    """Silent ships close together become one card: "5 ships went quiet near Auckland", with each one
    listed. Lone ones stay as they are. Keeps the order of the first of each group."""
    dark = [f for f in finds if f["watch"] == "dark" and f.get("lon") is not None]
    if len(dark) < 2:
        return finds
    groups: list[list[dict]] = []
    for f in dark:
        home_g = next((g for g in groups if any(_km(f, m) <= GROUP_KM for m in g)), None)
        if home_g is None:
            groups.append([f])
        else:
            home_g.append(f)
    first = {}
    for g in groups:
        if len(g) < 2:
            continue
        lon = sum(m["lon"] for m in g) / len(g)
        lat = sum(m["lat"] for m in g) / len(g)
        place = None
        if q is not None:
            try:
                place = next((r for r in near(q, lon, lat, 80) if r["layer_id"] in ("ports", "major_cities")), None)
            except Exception:  # noqa: BLE001
                place = None
        where = f"near {place['name']}" if place else "at sea"
        best = max(g, key=lambda m: (worthwatch.RANK.get(m.get("confidence"), 0), m.get("size") or 0))
        hours = sorted(m["size"] or 0 for m in g)
        grp = {**best, "id": "group:" + "|".join(sorted(m["id"] for m in g))[:300], "title": f"{len(g)} ships went quiet {where}",
               "why": (f"each moving at sea, then silent for {hours[0]:.0f} to {hours[-1]:.0f} hours while other ships nearby were still "
                       "heard; ships close together often go quiet for the same dull reason (a gap in reception), so look at them together"),
               "lon": round(lon, 4), "lat": round(lat, 4), "size": hours[-1], "ship": None,
               "members": [{"id": m["id"], "mark_kind": m.get("mark_kind") or "dark", "mark_id": m.get("mark_id") or m["id"],
                            "title": m["title"], "confidence": m.get("confidence"), "lon": m["lon"], "lat": m["lat"], "open": m.get("open"),
                            "jump_km": (m.get("ship") or {}).get("jump_km"), "when": m.get("when")} for m in g],
               "open": f"/?at={lon:.4f},{lat:.4f},8&show=went_dark", "open_label": "Where they went quiet"}
        for m in g:
            first[m["id"]] = grp
    out, done = [], set()
    for f in finds:
        g = first.get(f["id"])
        if g is None:
            out.append(f)
        elif g["id"] not in done:
            done.add(g["id"])
            out.append(g)
    return out


def _km(a: dict, b: dict) -> float:
    return math.hypot((a["lat"] - b["lat"]) * 111.32, (a["lon"] - b["lon"]) * 111.32 * math.cos(math.radians(a["lat"])))


def first_few(finds: list[dict], most: int = FIRST, per_kind: int = PER_KIND) -> list[dict]:
    """The cards shown first: the surest of each kind in turn (so one kind cannot fill the list), at most
    per_kind of one kind, then the rest in their order."""
    by: dict[str, list[dict]] = {}
    for f in finds:
        by.setdefault(f.get("kind_of") or "", []).append(f)
    order = sorted(by, key=lambda k: finds.index(by[k][0]))
    chosen: list[dict] = []
    for r in range(per_kind):
        for k in order:
            if len(chosen) < most and r < len(by[k]):
                chosen.append(by[k][r])
    ids = {id(f) for f in chosen}
    return chosen + [f for f in finds if id(f) not in ids]


def home(q: Rows, door: str = "near", pick: str | None = None, today: date | None = None, now: datetime | None = None,
         kind: str = "all", more: bool = False, sure: bool = True) -> dict:
    door = door if door in DOORS else "near"
    now = now or datetime.now(UTC)
    s = local.load_settings()
    places = s.get("sat_places") or {}
    st = worthwatch.state()
    levels = {r["watch"]: r["lets"] for r in worthwatch.rules(levels=st["levels"])}
    marks = darkships.marks()
    iso_now = now.isoformat(timespec="seconds")
    finds = []
    held_back = 0
    for f in worthwatch.pool(today, now.timestamp()):
        h = st["hidden"].get(f["id"])
        if h and h.get("until", "") > iso_now and not ((f.get("size") or 0) >= (h.get("size") or 0) * 1.5 and (f.get("size") or 0) > 0):
            continue
        if f"{f.get('mark_kind') or f['watch']}|{f.get('mark_id') or f['id']}" in marks:
            continue
        if not worthwatch.lets_through(levels.get(f["watch"], "medium"), f.get("confidence")):
            held_back += 1
            if sure:
                continue
            f = {**f, "less_sure": True}
        finds.append(dict(f))
    finds.sort(key=worthwatch.sort_key)
    for f in finds[:400]:
        lon, lat = f.get("lon"), f.get("lat")
        reach = NEAR_KM["event"] if f["watch"] == "event" else NEAR_KM["sea"] if f.get("sea") else NEAR_KM["land"]
        items = near(q, lon, lat, reach) if lon is not None and lat is not None else []
        f["near"] = [{"layer": r["layer_id"], "name": r["name"], "km": r["km"]} for r in items[:6]]
        if f["watch"] == "event" and lon is not None and lat is not None:
            f["inside"] = _inside(q, f)
        f["so_what"] = so_what(f, items)
        f["age"] = age(f, now)
        f.update(tags(f, places))
    finds = group_ships(finds[:400], q)
    for f in finds:
        f["kind_of"] = KIND_OF.get(f["watch"], "land")
        f["source"] = SOURCE.get(f["watch"], ("sat", "Satellite pictures"))[1]
        f["source_kind"] = SOURCE.get(f["watch"], ("sat", ""))[0]
    count_doors = {d: sum(1 for f in finds if d in f["doors"]) for d in DOORS}
    count_picks: dict[str, int] = {"all": count_doors[door]}
    for f in finds:
        if door in f["doors"]:
            for p in f["picks"]:
                count_picks[p] = count_picks.get(p, 0) + 1
    chips = _chips(door, places, count_picks)
    ids = {c["id"] for c in chips}
    if door == "commodity" and pick not in ids:
        pick = next((c["id"] for c in chips if c["count"]), chips[0]["id"] if chips else None)
    pick = pick if pick in ids else "all"
    here = [f for f in finds if door in f["doors"] and (pick == "all" or pick in f["picks"])]
    kinds = [{"id": k, "label": label, "count": sum(1 for f in here if f["kind_of"] == k)} for k, (label, _w) in KINDS.items()]
    kinds = [{"id": "all", "label": "All", "count": len(here)}] + [k for k in kinds if k["count"]]
    kind = kind if kind in {k["id"] for k in kinds} else "all"
    shown = [f for f in here if kind == "all" or f["kind_of"] == kind]
    if kind == "all" and not more:
        shown = first_few(shown)
    limit = MOST if more else FIRST
    hidden_kinds: dict[str, int] = {}
    for f in shown[limit:]:
        hidden_kinds[f["kind_of"]] = hidden_kinds.get(f["kind_of"], 0) + 1
    try:
        n_fields = len(fieldwatch.fields())
    except Exception:  # noqa: BLE001
        n_fields = 0
    notes = []
    if door == "commodity":
        notes.append("A find counts for a commodity when it is in a farming region that grows it, or near a refinery, LNG terminal "
                     "or power plant that uses it. Mines are not on the map yet, so metals have few finds.")
    return {"door": door, "pick": pick, "kind": kind, "kinds": kinds, "doors": count_doors, "chips": chips, "finds": shown[:limit],
            "more": max(0, len(shown) - limit), "more_kinds": [{"id": k, "label": KINDS[k][0], "count": n} for k, n in hidden_kinds.items()],
            "held_back": held_back, "sure": sure,
            "setup": setup(s, {"fields": n_fields}), "notes": notes, "places": places,
            "commodity": _commodity(q, pick, today) if door == "commodity" and pick and pick.startswith("commodity:") else None}


def _chips(door: str, places: dict, counts: dict[str, int]) -> list[dict]:
    def c(i: str, label: str) -> dict:
        return {"id": i, "label": label, "count": counts.get(i, 0)}
    if door == "near":
        out = [c("all", "Everything near me"), c("nz", "New Zealand"), c("fields", "My fields")]
        out += [c(f"region:{r['id']}", r["name"]) for r in regionwatch.REGIONS if counts.get(f"region:{r['id']}")]
        out += [c(f"place:{n}", n) for n in places]
        return out
    if door == "news":
        return [c("all", "Everything in the news"), c("events", "Disasters and events"), c("spills", "Oil slicks"), c("ships", "Ships"),
                c("plants", "Plants running or not")]
    return [c(f"commodity:{s}", _sector_name(s)) for s in COMMODITIES]


_INSIDE: dict = {}


def _inside(q: Rows, f: dict) -> dict | None:
    """What is inside an event's area (kept per build and event, since it does not change)."""
    from worldmodel_api import inside

    try:
        from worldmodel_api.core import _build_id

        build = _build_id()
    except Exception:  # noqa: BLE001 - tests and no warehouse
        build = "none"
    key = (build, f["id"])
    if key not in _INSIDE:
        if len(_INSIDE) > 300:
            _INSIDE.clear()
        try:
            got = inside.for_event(q, build, {"id": f.get("mark_id"), "kind": f.get("kind"), "lon": f["lon"], "lat": f["lat"]})
            _INSIDE[key] = {k: got[k] for k in ("words", "people", "places", "sectors", "how", "box")}
        except Exception:  # noqa: BLE001 - falls back to places near
            _INSIDE[key] = None
    return _INSIDE[key]


PLANT_SECTORS = {"oil", "gas", "coal"}


def _commodity(q: Rows, pick: str, today: date | None = None) -> dict | None:
    """One commodity's watch: its prices, the farming regions that grow it with their season so far,
    and the plants that use or make it with whether they are running."""
    sid = pick.split(":", 1)[1]
    s = sec.sector(sid)
    if not s:
        return None
    regions = []
    for r in regionwatch.REGIONS:
        if sid not in REGION_SECTORS.get(r["id"], ()):
            continue
        try:
            sig = regionwatch.signal(r["id"], today)
        except Exception:  # noqa: BLE001 - not read yet
            sig = {}
        regions.append({"id": r["id"], "name": r["name"], "country": r["country"], "verdict": sig.get("verdict"),
                        "diff": sig.get("diff"), "href": f"/spotting?tab=regions&region={r['id']}"})
    plants = None
    if sid in PLANT_SECTORS:
        from worldmodel_api import plantheat

        try:
            d = plantheat.kept()
            plants = {"rows": plantheat.table(q, sid, today, most=15), "days_kept": len(d["read"]),
                      "last_read": d["read"][-1] if d["read"] else None}
        except Exception:  # noqa: BLE001
            plants = None
    crops = None
    from worldmodel_api import crophealth

    if sid in crophealth.WATCH:
        try:
            crops = crophealth.board(sid)
        except Exception:  # noqa: BLE001
            crops = []
    return {"id": sid, "name": s["name"], "href": f"/sectors/{sid}", "prices": sec.price_ids(s), "regions": regions, "plants": plants,
            "crops": crops, "crop_page": crophealth.PAGE if crops is not None else None}
