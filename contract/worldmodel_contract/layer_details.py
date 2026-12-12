"""Map layer details: which map layers can be counted by country, and what each item's size
and category are. Shared by the data side (layer_tables.py: the layer_items table and the
map_layers indicators) and the app (the Details page behind every map layer).

Only figures the layer's source carries are used. A layer with no size figure says so
(size is None), and its page shows counts and categories only.

kind:
  stored  a dot layer in the warehouse's layers table: the build lists every item in layer_items,
          with a country from the item itself or, where the source gives none, from where it sits
  lines   a geo_features layer (cables, pipelines): each line lists the countries it touches
  shapes  a geo_features layer of areas or named points (lakes, ice, peaks, disputed areas): each lists
          the countries it touches
  trees   street trees (geo_features), counted by council instead of by country
  live    worked out when the page is opened (fires, heatwaves, City stress), not kept
  events  located fighting and unrest (conflict_events), over the last twelve months"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SOURCE_ID = "map_layers"  # the source of the layers' indicators (worked out by the build)


@dataclass(frozen=True)
class Size:
    prop: str            # the item's property holding the figure
    label: str           # "Beds"
    unit: str            # "beds"
    decimals: int = 0
    total: Literal["sum", "mean", "max"] = "sum"  # how a country's items add up
    bands: tuple[float, ...] = ()  # edges of the Sizes tab's bands; empty: no bands


@dataclass(frozen=True)
class Official:
    """An official total to compare the layer with, to show how complete it is."""
    indicator: str
    label: str
    # how the official figure becomes the same thing the layer adds up:
    # per1000 / per100k: per 1,000 or 100,000 people (times population); kw_to_mw: kilowatts; count: as is
    as_total: Literal["per1000", "per100k", "kw_to_mw", "count"]
    of: Literal["size", "count"]  # compared with the layer's size total, or its count
    coverage: bool = True  # False: shown beside as a reference only (it counts something wider)


@dataclass(frozen=True)
class LayerDetail:
    id: str
    one: str                     # "hospital"
    many: str                    # "hospitals"
    kind: Literal["stored", "lines", "shapes", "trees", "live", "events"]
    domain: str
    size: Size | None = None
    category: tuple[str, str] | None = None   # (prop, label)
    fields: tuple[tuple[str, str], ...] = ()  # more columns for the item list: (prop, label)
    official: tuple[Official, ...] = ()
    note: str = ""               # what the source leaves out, shown at the top of the page
    country_from: str = "item"   # "item": the source says; "place": worked out from where it sits; "mixed"
    indicators: bool = True      # count, per million people and the size total as indicators
    by_country: bool = True      # False: listed only (chokepoints)
    # A layer of dated events (earthquakes): its count indicator is per year, from the item's date
    # property `yearly`, counting only items whose size is at least `yearly_min` (and no per million one).
    yearly: str = ""
    yearly_min: float | None = None
    yearly_name: str = ""        # "Earthquakes of magnitude 6 or more"
    as_of: int | None = None     # the year the source was last brought up to date, where it lags (the Query page warns)


BEDS = Size("beds", "Beds", "beds", bands=(200, 500, 1000, 2000))
LAYERS: tuple[LayerDetail, ...] = (
    LayerDetail("hospitals", "hospital", "hospitals", "stored", "health", BEDS, ("found", "Listed by"),
                (("tier", "Likely kind"), ("kind", "Kind"), ("list", "Official list")),
                official=(Official("hospitals_official", "Official hospitals (national statistics)", "count", "count"),
                          Official("who_hospitals_per_100k", "Official hospitals (WHO, 2013)", "per100k", "count"),
                          Official("hospital_beds_per_1000", "Official beds (World Bank)", "per1000", "size")),
                note="Hospitals from Wikidata, OpenStreetMap, Overture (chosen countries) and official lists, each counted "
                     "once where lists share it. Many have no bed count, so bed totals are what is listed, not every bed "
                     "in the country; compare the hospital counts instead."),
    LayerDetail("military_bases", "base", "military bases", "stored", "military", None, ("type", "Kind"),
                (("operator", "Run by"),),
                note="No size figure: Wikidata gives each base's kind and who runs it, and has the well-known bases only."),
    LayerDetail("ports", "port", "ports (by ship calls)", "stored", "transport",
                Size("calls", "Ship calls a year", "calls", bands=(500, 2000, 5000, 20000)), ("top", "Main trade"),
                (("imp_share", "Share of sea imports"), ("exp_share", "Share of sea exports"), ("year", "Year")),
                (Official("gfp_ports", "Ports and terminals (Global Firepower)", "count", "count", coverage=False),)),
    LayerDetail("ports_all", "port", "ports (World Port Index)", "stored", "transport", None, ("size", "Harbour size"),
                (("type", "Harbour type"), ("depth", "Channel depth (m)"), ("locode", "UN code")),
                (Official("gfp_ports", "Ports and terminals (Global Firepower)", "count", "count", coverage=False),),
                note="Harbour size is the World Port Index's grade (very small to large), not a measured figure."),
    LayerDetail("airports", "airport", "airports", "stored", "transport", None, ("size", "Size"),
                (("iata", "IATA"), ("city", "City")),
                (Official("gfp_airports", "All airports (Global Firepower)", "count", "count", coverage=False),),
                note="Large and medium airports with scheduled flights only (OurAirports grades them; no passenger figures "
                     "on the map)."),
    LayerDetail("power_plants", "power plant", "power plants", "stored", "energy",
                Size("mw", "Capacity", "MW", 0, bands=(10, 100, 500, 1000)), ("fuel", "Fuel"),
                (("year", "Built"), ("owner", "Owner")),
                (Official("fb_elec_capacity", "Generating capacity (Factbook)", "kw_to_mw", "size"),),
                note="WRI's Global Power Plant Database, last updated 2021: newer plants are missing.", as_of=2021),
    LayerDetail("lng_terminals", "LNG terminal", "LNG terminals", "stored", "energy",
                Size("capacity", "Capacity", "Mt a year", 1, bands=(1, 5, 10, 20)), ("status", "Status"),
                (("facility", "Import or export"), ("owner", "Owner"), ("start", "Start"))),
    LayerDetail("refineries", "oil refinery", "oil refineries", "stored", "energy",
                Size("kbd", "Crude capacity", "thousand barrels a day", 0, bands=(50, 150, 300, 500)), ("kind", "Kind"),
                (("status", "Status"), ("imports_api", "Crude imported, API"), ("imports_sulfur", "Crude imported, sulfur %")),
                indicators=False,
                note="Every US refinery (EIA), but only the biggest elsewhere (hand-checked): counts outside the US are a starting list, not all."),
    LayerDetail("gas_flares", "gas flare", "gas flares", "stored", "energy",
                Size("bcm", "Gas flared", "billion m³ a year", 3, bands=(0.01, 0.05, 0.2, 0.5)), ("kind", "Kind"),
                (("year", "Year"), ("bcm_before", "Year before (bcm)"), ("first_year", "First seen")),
                (Official("flare_bcm", "Gas flared (World Bank, by country)", "count", "size"),),
                note="Flares seen by the VIIRS satellites (World Bank Global Gas Flaring Tracker). Small flares and ones hidden by "
                     "cloud all year are missed, and the newest year is usually a year behind."),
    LayerDetail("mines", "mine", "mines", "stored", "resources",
                Size("km2", "Area", "km²", 2, bands=(0.5, 2, 10, 50)), None, (("ha", "Hectares"),), as_of=2019,
                note="Mines outlined by hand from satellite pictures of about 2019 (Maus et al. 2022). The outlines say nothing "
                     "of what is mined, and underground mines show only their surface works."),
    LayerDetail("big_mines", "big mine", "big mines", "stored", "resources", None, ("metal", "Main metal"),
                (("output", "Output (tonnes, in its metal's unit)"), ("year", "Output year"), ("owners", "Owners"),
                 ("opened", "Opened"), ("years", "Years running"), ("status", "Status"), ("found", "Listed by")),
                note="Named mines from the open mine production database (big mines, output to 2021), GEM's iron ore and coal "
                     "trackers where saved, Wikidata and a typed-in list (New Zealand, lithium, newer big mines). Output is "
                     "counted in each metal's own unit, so there is no size total; small and Chinese state mines are thin."),
    LayerDetail("big_fields", "oil or gas field", "oil and gas fields", "stored", "energy",
                Size("boe_kbd", "Output", "thousand barrels of oil equivalent a day", 0, bands=(10, 50, 200, 1000)), ("kind", "Oil or gas"),
                (("status", "Status"), ("setting", "Onshore or offshore"), ("operator", "Operator"), ("year", "Output year"),
                 ("oil_kbd", "Oil (thousand bbl/day)"), ("gas_mcmd", "Gas (million m³/day)"), ("reserves_mboe", "Reserves left (million boe)"),
                 ("found", "Found"), ("first", "First output"), ("found_by", "Listed by")),
                note="Named oil and gas fields from Norway's and the UK's official field lists, MBIE's New Zealand reserves, GEM's "
                     "extraction tracker where saved, Wikidata and a typed-in list of the giants. Output is oil plus gas counted as "
                     "barrels of oil equivalent; most fields outside Norway, the UK and New Zealand have no yearly output."),
    LayerDetail("steel_plants", "steel plant", "steel plants", "stored", "resources",
                Size("capacity", "Capacity", "thousand tonnes of crude steel a year", 0, bands=(500, 2000, 5000, 10000)), ("route", "How it makes steel"),
                (("status", "Status"), ("owners", "Owners"), ("iron", "Ironmaking (kt/yr)"), ("opened", "Opened")),
                note="Steel plants from Global Energy Monitor's Global Iron and Steel Tracker (plants of 0.5 million tonnes a year "
                     "and up), saved by hand."),
    LayerDetail("cement_plants", "cement plant", "cement plants", "stored", "resources",
                Size("capacity", "Capacity", "million tonnes of cement a year", 2, bands=(0.5, 1, 3, 6)), ("route", "Kind"),
                (("status", "Status"), ("owners", "Owners"), ("clinker", "Clinker (Mt/yr)"), ("opened", "Opened")),
                note="Cement plants from Global Energy Monitor's Global Cement and Concrete Tracker, saved by hand. Grinding-only "
                     "plants make no clinker of their own."),
    LayerDetail("datacentres", "data centre", "data centres", "stored", "economy", None, ("operator", "Operator"),
                (("website", "Website"),), country_from="place",
                note="Only the data centres mapped in OpenStreetMap (tagged telecom or building = data_center): many are missing, "
                     "and sizes are rarely mapped, so this counts places, not capacity."),
    LayerDetail("universities", "university", "universities", "stored", "education",
                Size("students", "Students", "students", bands=(5000, 20000, 50000, 100000)),
                country_from="place", note="Universities with articles in three or more Wikipedias; students where given."),
    LayerDetail("companies", "company", "big company head offices", "stored", "economy",
                Size("revenue_usd", "Revenue", "US$", bands=(1e9, 1e10, 5e10, 1e11)), ("industry", "Industry"),
                country_from="place", note="Revenue in US dollars at that year's exchange rate."),
    LayerDetail("major_cities", "city", "cities of a million or more", "stored", "population",
                Size("population", "People", "people", bands=(1e6, 2e6, 5e6, 1e7)), ("capital", "Capital"),
                country_from="place"),
    LayerDetail("transit_stations", "station", "metro and rail stations", "stored", "transport", None, ("system", "System"),
                country_from="place", note="No size figure for stations."),
    LayerDetail("heritage_sites", "site", "World Heritage sites", "stored", "culture", None, ("type", "Type"),
                (("year", "Listed"), ("danger", "In danger")),
                (Official("heritage_sites", "UNESCO's own count", "count", "count"),),
                note="A site shared by several countries counts once for each."),
    LayerDetail("visited_sites", "place", "most visited places", "stored", "culture",
                Size("visitors", "Visitors a year", "visitors", bands=(2e6, 5e6, 1e7, 2e7)), fields=(("year", "Year"),)),
    LayerDetail("volcanoes", "volcano", "volcanoes", "stored", "hazards", None, ("type", "Type"),
                (("last", "Last eruption"), ("elevation", "Height (m)"))),
    LayerDetail("earthquakes", "earthquake", "earthquakes", "stored", "hazards",
                Size("mag", "Magnitude", "", 1, "max", (4, 5, 6, 6.5, 7, 7.5, 8)), fields=(("date", "Date"), ("depth", "Depth (km)")),
                country_from="place", yearly="date", yearly_min=6, yearly_name="Earthquakes of magnitude 6 or more",
                note="Magnitude 6 or more since 1900 and 4.5 or more since 2016 (USGS); around New Zealand 3 or more since 2016 "
                     "(GeoNet). Offshore quakes count for the nearest country within about 20 km; the rest are listed as at sea. "
                     "The indicator counts magnitude 6 or more in each year."),
    LayerDetail("tide_gauges", "tide gauge", "tide gauges", "stored", "climate",
                Size("trend", "Sea level trend", "mm a year", 1, "mean"), fields=(("trend30", "Last 30 years"), ("years", "Years"))),
    LayerDetail("antarctic_stations", "station", "Antarctic research stations", "stored", "polar", None,
                fields=(("operator", "Run by"), ("opened", "Opened")), note="Counted by the country that runs each station."),
    LayerDetail("cable_landings", "landing point", "cable landing points", "stored", "transport", None,
                note="No size figure for landing points."),
    LayerDetail("chokepoints", "chokepoint", "shipping chokepoints", "stored", "transport",
                Size("daily", "Ships a day", "ships", 0), fields=(("year", "Year"),), indicators=False, by_country=False),
    LayerDetail("cables", "cable", "undersea cables", "lines", "transport", Size("length_km", "Length", "km"),
                fields=(("rfs", "Ready"), ("owners", "Owners")), indicators=False,
                note="A cable counts for every country it lands in; its full length is shown, not the part near each country."),
    LayerDetail("gas_pipelines", "pipeline", "gas pipelines", "lines", "energy", Size("length_km", "Length", "km"),
                ("status", "Status"), (("capacity", "Capacity"), ("capacity_unit", "Unit"), ("owner", "Owner")), indicators=False,
                note="A pipeline counts for every country it crosses; its full length is shown."),
    LayerDetail("oil_pipelines", "pipeline", "oil pipelines", "lines", "energy", Size("length_km", "Length", "km"),
                ("status", "Status"), (("capacity", "Capacity"), ("capacity_unit", "Unit"), ("owner", "Owner")), indicators=False,
                note="A pipeline counts for every country it crosses; its full length is shown."),
    # Natural Earth extras (connector natural_earth): listed and counted by country, no indicators
    LayerDetail("ne_disputed", "area", "disputed areas and borders", "shapes", "conflict", Size("area_km2", "Area", "km²"),
                ("kind", "Kind"), (("note", "Held and claimed"), ("held_by", "Held by"), ("between", "Between")), indicators=False,
                note="Natural Earth's disputed, breakaway, claimed and leased areas, and disputed border lines. An area counts "
                     "for the country holding it and every country it touches."),
    LayerDetail("ne_subunits", "part", "parts of countries", "shapes", "nature", Size("area_km2", "Area", "km²"),
                ("kind", "Kind"), (("country", "Country"),), indicators=False,
                note="Only countries Natural Earth splits into more than one part (the UK's nations, Greenland, Svalbard, the Chathams...)."),
    LayerDetail("ne_land_names", "name", "named land areas", "shapes", "nature", None, ("kind", "Kind"),
                (("region", "Region"),), indicators=False,
                note="Natural Earth's names for mountain ranges, deserts, plains, plateaus, peninsulas, islands and more. "
                     "A name counts for every country under it."),
    LayerDetail("ne_peaks", "peak", "peaks", "shapes", "nature", Size("elevation", "Height", "m", 0, "max"), ("kind", "Kind"),
                (("region", "Region"),), indicators=False,
                note="Natural Earth's named summits, spot heights, depressions and passes (about 700, the well-known ones, not every peak)."),
    LayerDetail("ne_lakes", "lake", "lakes and reservoirs", "shapes", "nature", Size("area_km2", "Area", "km²", 1,
                bands=(10, 100, 1000, 10000)), ("kind", "Kind"), indicators=False,
                note="Natural Earth's lakes at about 1:10 million, so small lakes are left out. A lake on a border counts its "
                     "whole area for each country."),
    LayerDetail("ne_ice", "ice area", "glaciers and ice shelves", "shapes", "climate", Size("area_km2", "Area", "km²", 1),
                ("kind", "Kind"), indicators=False, note="Natural Earth's glaciated areas and Antarctic ice shelves (about 1:10 million)."),
    LayerDetail("ne_playas", "salt flat", "dry salt lakes", "shapes", "nature", Size("area_km2", "Area", "km²", 1), indicators=False),
    LayerDetail("ne_reefs", "reef", "reefs", "lines", "nature", Size("length_km", "Length", "km", 1), indicators=False,
                note="Natural Earth's reefs drawn as lines (about 1:10 million)."),
    LayerDetail("ne_roads", "stretch", "main road stretches", "lines", "transport", Size("length_km", "Length", "km", 0),
                ("kinds", "Kinds of road"), indicators=False,
                note="Natural Earth's main roads (about 1:10 million: highways and main roads, not every street), gathered "
                     "by map square and country; the length total is the useful figure."),
    LayerDetail("ne_ferries", "ferry route", "ferry routes", "lines", "transport", Size("length_km", "Length", "km", 1),
                indicators=False, note="Natural Earth's ferry routes. A route counts for the countries at both ends."),
    LayerDetail("street_trees", "tree", "street trees", "trees", "nature", Size("height", "Height", "m", 1, "mean"),
                ("common", "Kind"), (("species", "Species"), ("planted", "Planted")), indicators=False,
                note="Counted by council, from the councils' own tree lists."),
    LayerDetail("fires_now", "fire", "fires in the last 24 hours", "live", "hazards",
                Size("frp", "Fire power", "MW", 0), indicators=False, country_from="place",
                note="Worked out when you open this page from NASA FIRMS; nearby fires are grouped into one dot."),
    LayerDetail("fires_week", "fire", "fires in the last 7 days", "live", "hazards",
                Size("frp", "Fire power", "MW", 0), indicators=False, country_from="place",
                note="Worked out when you open this page from NASA FIRMS; nearby fires are grouped into one dot."),
    LayerDetail("heat_now", "city", "cities facing a heatwave", "live", "climate",
                Size("peak", "Hottest day", "°C", 1, "max"), indicators=False, country_from="place"),
    LayerDetail("air_now", "city", "cities with an air quality reading", "live", "climate",
                Size("us_aqi", "US air quality index", "AQI", 0, "max"), indicators=False, country_from="place",
                note="Worked out when you open this page from Open-Meteo's air quality forecast (CAMS) for big cities."),
    LayerDetail("city_stress", "city", "cities with a stress score", "live", "population",
                Size("score", "Stress score", "0 to 10", 1, "mean"), indicators=False),
    LayerDetail("conflict_events", "event", "fighting and unrest events (last 12 months)", "events", "conflict",
                Size("deaths", "Deaths", "deaths", bands=(1, 10, 100, 1000)), ("kind", "Kind"), (("day", "Date"), ("place", "Place")),
                indicators=False, note="UCDP and ACLED events of the last twelve months; War trackers has the full history."),
)
BY_ID = {d.id: d for d in LAYERS}
NOT_COUNTED = {
    "live_planes": "Planes are fetched only for the area in view, so they can't be counted by country.",
    "live_ships": "Ships are fetched only for the area in view, so they can't be counted by country.",
    "live_military": "Military planes are fetched only for the area in view, so they can't be counted by country.",
    "live_trains": "Trains are fetched only for the area in view; Transport > Congestion has lateness by line.",
    "road_traffic": "Live traffic is a picture from TomTom, so it can't be counted; Transport > Congestion has the counting sites.",
    "count_sites": "Road counting sites are listed on Transport > Congestion with their vehicles a day.",
    "airport_busy": "Busy hours are listed by airport on Transport > Congestion.",
}


def indicator_ids(d: LayerDetail) -> dict[str, str]:
    """The indicators a layer gives: count, per million people and, if it has one, its size total."""
    if not d.indicators or d.kind != "stored":
        return {}
    if d.yearly:
        return {"count": f"map_{d.id}_count"}
    out = {"count": f"map_{d.id}_count", "per_m": f"map_{d.id}_per_m"}
    if d.size and d.size.total == "sum":
        out["size"] = f"map_{d.id}_{d.size.prop}"
    return out


def indicators(found: set[str] | None = None) -> list[dict]:
    """Catalogue-shaped indicators for the layers in `found` (all if None)."""
    out = []
    for d in LAYERS:
        if found is not None and d.id not in found:
            continue
        ids = indicator_ids(d)
        if not ids:
            continue
        if d.yearly:
            out.append(_ind(ids["count"], f"{d.yearly_name} (a year)",
                            f"{d.yearly_name} each year in the country or within about 20 km of its coast, from the map layer.",
                            d.many, d.domain, {"method": "sum"}, 0, (0, 1e5)))
            continue
        many = d.many[0].upper() + d.many[1:]
        listed = "as listed on the map (only what the map layer's source has, so lower than the real total where it is patchy)"
        out.append(_ind(ids["count"], f"{many} on the map", f"Number of {d.many} in the country {listed}.",
                        d.many, d.domain, {"method": "sum"}, 0, (0, 1e7)))
        out.append(_ind(ids["per_m"], f"{many} on the map per million people", f"Number of {d.many} per million people, {listed}.",
                        "per million people", d.domain,
                        {"method": "ratio", "numerator": ids["count"], "denominator": "pop_total", "multiplier": 1e6}, 2, (0, 1e6)))
        if "size" in ids:
            s = d.size
            out.append(_ind(ids["size"], f"{s.label} of {d.many} on the map", f"{s.label} ({s.unit}) of all {d.many} {listed}.",
                            s.unit, d.domain, {"method": "sum"}, s.decimals, (0, 1e15)))
    return out


def _ind(id: str, name: str, description: str, unit: str, domain: str, agg: dict, decimals: int, bounds) -> dict:
    return {"id": id, "name": name, "description": description, "domain": domain, "unit": unit, "decimals": decimals,
            "frequency": "A", "aggregation": agg, "bounds": list(bounds), "breakdowns": [], "synonyms": ["map layer"],
            "sources": [{"source_id": SOURCE_ID, "series": id, "scale": 1.0, "notes": ""}], "default_on": True,
            "definition": "exploratory"}
