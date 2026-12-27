"""Relationships, climate, page summaries, nature, transport, markets, sectors, religion, laws, topics and countries like this one."""

from __future__ import annotations

import json
import re
import time
from datetime import date
from typing import Literal

from fastapi import Body, HTTPException, Query
from fastapi.responses import Response

from worldmodel_contract import catalogue, local
from worldmodel_contract import relations as relterms
from worldmodel_contract import sectors as sector_defs
from worldmodel_api import climate, crises, heritage, look, markets, nature, osint, people, port_goods, ports, relationships, sectors, transport, userdata
from worldmodel_api import regions as region_tools
from worldmodel_api import religion_links, religion_scan
from worldmodel_api.core import _build_id, _has_cities, _has_table, api, rows, split
from worldmodel_api.routes.indicators import _indicator_rows
from worldmodel_api.routes.disease import events


# ----------------------------------------------------------------------------- relationship scan


@api.get("/relationships")
def relationships_list(label: str | None = None, domain: str | None = None, group: str | None = None,
                       q: str | None = None, indicator: str | None = None, drivers: bool = False,
                       hide_same: bool = True, first: bool = False, hide_same_source: bool = False,
                       built: str = Query("last", pattern="^(last|hide|only|mixed)$"),
                       lag: int | None = Query(None, ge=1, le=relterms.MAX_LAG),
                       limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    """Pairs of indicators the relationship scan found worth a look, best first. Each
    carries its evidence labels (move together, one tends to come first, holds after
    allowing for income and time); nothing is called cause and effect. Filters: label,
    topic (domain), country group (pairs whose link also shows within that group),
    words, one indicator, pairs in the forecast model's driver list, pairs where one
    comes first by a given number of years (`lag`, 1-5). Pairs where one
    figure is made from the other (a total and the same per person, a level and its
    growth, a ratio and its parts) carry `built_from` with the reason; `built` lists
    them last (default), hides them, shows only them, or mixes them in. `scan` is null
    until the first scan has run (after a refresh)."""
    if label and label not in relterms.LABELS:
        raise HTTPException(422, f"label must be one of {', '.join(relterms.LABELS)}")
    out = relationships.pairs(_build_id(), label, domain, group, q, indicator, drivers, hide_same, first,
                              hide_same_source, limit, offset, built, lag)
    mine = {d["id"] for d in userdata.drivers()}
    for r in out["rows"]:
        r["saved_driver"] = f"{r['x']}__{r['y']}" in mine or f"{r['y']}__{r['x']}" in mine
    return out


@api.get("/relationships/pair")
def relationships_pair(x: str, y: str):
    """One pair: the scan's figures (lag chart, per-group correlations, note) and every
    country-year's changes of both, for the scatter chart."""
    bid = _build_id()
    found = relationships.one(bid, x, y)
    kx, ky = relationships.kind_of(bid, x), relationships.kind_of(bid, y)
    if kx is None or ky is None:
        raise HTTPException(404, "the last scan did not include both indicators")
    pts = rows(relationships.scatter_sql(kx, ky), [x, y, x, y])
    names = {r["entity_id"]: r["name"] for r in rows("SELECT entity_id, coalesce(short_name, name) AS name FROM entities WHERE type = 'country'")}
    return {"pair": found, "x": x, "y": y, "kind_x": kx, "kind_y": ky,
            "points": [[p["entity_id"], p["y"], round(p["dx"], 4), round(p["dy"], 4)] for p in pts
                       if p["dx"] is not None and p["dy"] is not None],
            "names": names}


@api.get("/relationships/fair")
def relationships_fair(x: str, y: str, account: str | None = None, lo: int = Query(1990, ge=1900, le=2100),
                       hi: int = Query(2023, ge=1900, le=2100)):
    """Two figures compared across countries (each country's average over lo-hi), plain and with
    income, temperature, region or other factors in `account` held level, and within countries
    over time: the same ladder as the Religion page's Links tab, for any pair."""
    return religion_links.page(rows, _rel_known(x, "figure"), _rel_known(y, "figure"), _rel_factors(account),
                               min(lo, hi), max(lo, hi))


@api.get("/relationships/events")
def relationships_events(kind: str | None = None, indicator: str | None = None, significant: bool = True,
                         built_in: bool = False, diverging: bool = False):
    """Before and after events: how each indicator changed in countries after an event
    of a kind (from the year before to 3 years after, and the path from 3 years before
    to 5 after), less the change in countries of the same income group without one.
    `built_in` also lists links that hold by definition (a recession lowering GDP);
    `diverging` also lists those where the countries were already moving apart before."""
    return relationships.events(_build_id(), kind, indicator, significant, not built_in, not diverging)


@api.get("/drivers")
def drivers_list():
    """Pairs you kept from the Relationships page as what-if drivers for the Forecasts page."""
    return userdata.drivers()


@api.post("/drivers")
def drivers_add(body: dict = Body(..., examples=[{"driver": "urban_share", "target": "gdp_per_capita_growth"}])):
    """Keep a scanned pair as a what-if driver: the driver's extra change moves the
    target by the size the scan estimated (after income and time), after its lag."""
    driver, target = str(body.get("driver") or ""), str(body.get("target") or "")
    found = relationships.one(_build_id(), driver, target)
    if found is None:
        raise HTTPException(404, "the last scan has no such pair")
    if found["slope"] is None or "holds" not in found["labels"]:
        raise HTTPException(422, "only pairs that hold after allowing for income and time have a size to use")
    # the scan's slope is y on x; for the other way round, invert it (a rough reading)
    slope = found["slope"] if not found["flipped"] else (1 / found["slope"] if found["slope"] else None)
    lag = found["best_lag"] if found["first"] in ("x" if not found["flipped"] else "y", "both") else 0
    side_d, side_t = ("x", "y") if not found["flipped"] else ("y", "x")
    try:
        return userdata.add_driver({"driver": driver, "target": target, "slope": slope, "lag": lag,
                                    "driver_name": found[f"{side_d}_name"], "target_name": found[f"{side_t}_name"],
                                    "driver_unit": found[f"{side_d}_unit"], "target_unit": found[f"{side_t}_unit"],
                                    "target_kind": relationships.kind_of(_build_id(), target)})
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@api.delete("/drivers/{driver_id}")
def drivers_delete(driver_id: str):
    if not userdata.delete_driver(driver_id):
        raise HTTPException(404, "no such driver")
    return {"deleted": driver_id}


@api.get("/keys")
def keys_list():
    """The API keys the app can use: what each unlocks, where to get it, and whether it
    is set in the .env file (never the key itself)."""
    return relationships.keys()


# ----------------------------------------------------------------------------- climate
@api.get("/climate")
def climate_overview():
    """The world's vital signs: temperature against normal, CO2, methane and nitrous oxide in
    the air, sea level, ocean heat, glaciers, sea ice and ice sheets, world emissions, the
    current El Niño phase, and the indicators the emissions map can show."""
    return climate.overview(rows)


@api.get("/climate/headlines")
def climate_headlines(keys: str = Query("NZL,AUS,GBR,USA", description="Comma-separated key countries, the first is home; at most 4"),
                      more: str = Query("", alias="with", description="Extra countries for the side-by-side card only; at most 16")):
    """The Climate page's headline strip (world temperature, CO2, Arctic sea ice, the home country,
    El Niño), records and firsts in the latest figures, and the key countries (plus any extra ones) side by side."""
    return climate.headlines(rows, split(keys)[:4], split(more)[:climate.MAX_EXTRA])


# ----------------------------------------------------------------------------- page summaries
@api.get("/look/ranked/{indicator}")
def look_ranked(indicator: str, keys: str = Query("NZL,AUS,GBR,USA", description="Key countries, the first is home")):
    """Where the key countries and the world sit on a figure among all countries, with the home
    country's line ("4th lowest of 190") and a guideline or target where there is one."""
    r = look.ranked(rows, indicator, split(keys)[:6])
    if r is None:
        raise HTTPException(404, f"no country figures for {indicator}")
    return r


@api.get("/look/recovery/{indicator}")
def look_recovery(indicator: str, keys: str = Query("NZL,AUS,GBR,USA"), base: int = 2019, since: int = 2000):
    """Each key country's figure since `since` and its latest as a share of `base`."""
    return look.recovery(rows, indicator, split(keys)[:6], base, since)


@api.get("/look/land-cover/{entity}")
def look_land_cover(entity: str):
    """A country's land cover by year (ESA satellite maps via FAOSTAT, 1992 on) and its biggest moves."""
    return look.land_cover(rows, entity) or {"entity": entity, "parts": []}


@api.get("/look/land-mix/{entity}")
def look_land_mix(entity: str, since: int = 1990):
    """A country's land by use in its latest year as shares of its land area, and the change in each since `since`."""
    return look.land_mix(rows, entity, since)


@api.get("/climate/country/{entity}")
def climate_country(entity: str):
    """One country's climate: temperature against normal, emissions by gas and by sector,
    emissions counted where goods are used, net zero target, carbon price, area burned,
    projections to 2100 (four scenarios, with ranges), its largest disasters, and how its
    temperature has moved with El Niño."""
    return climate.country(rows, entity)


@api.get("/climate/normals")
def climate_normals(entities: str = Query("NZL", description="Comma-separated country ids, at most 8")):
    """The year's weather for each country: the 1991-2020 average of each month (average, daytime high and
    night-time low temperature, and rainfall), with its year in a few figures."""
    return climate.normals(rows, split(entities)[:8])


@api.get("/climate/sea-ice")
def climate_sea_ice(pole: str = Query("arctic", description="arctic or ATA (Antarctic)")):
    """Sea ice through each year since 1978: every year's days, the 1981-2010 median and band, and each
    year's lowest and highest day (the yearly circle on Climate > Sea ice)."""
    return climate.sea_ice(rows, pole)


@api.get("/climate/enso")
def climate_enso():
    """El Niño and La Niña: the index, the Indian Ocean Dipole and the Southern Annular Mode
    by month, past episodes, the current phase, notes on what each phase means for some
    countries, and how strongly each country's temperature has moved with El Niño."""
    return climate.enso(rows)


@api.get("/climate/storms")
def climate_storms():
    """Tropical storms per year and basin, and the strong ones (category 3 or more), from the storm tracks layer."""
    return climate.storms(rows)


@api.get("/climate/live")
def climate_live():
    """Storms, floods, droughts, fires and earthquakes happening now (GDACS), asked for when the
    page opens and kept 15 minutes. Off with Settings: Climate, live map."""
    return climate.live(bool(userdata.settings().get("climate_live_map", True)))


@api.get("/climate/policy")
def climate_policy():
    """Each country's net zero target year and how firm it is, its carbon price, when it
    joined the Paris Agreement, and its share of world CO2 and emissions per person."""
    return climate.policy(rows)


# ----------------------------------------------------------------------------- climate zones, pollution, nature
def _zones_scenario(scenario: str | None) -> str:
    s = scenario or str(userdata.settings().get("zones_scenario", "ssp245"))
    return s if s in nature.SCENARIOS else "ssp245"


@api.get("/climatezones")
def zones_overview():
    """The Köppen-Geiger zones: legend (30 zones in five groups, with colours), the emissions
    paths, and which periods are loaded."""
    have = nature.periods(rows) if _has_table("zone_grids") else []
    return {**nature.legend(), "periods": have, "scenario": _zones_scenario(None)}


@api.get("/climatezones/tiles/{period}/{scenario}/{z}/{x}/{y}.png")
def zones_tile(period: str, scenario: str, z: int, x: int, y: int, groups: bool = False):
    """A 256-pixel map tile of the climate zones (Web Mercator), the six groups if groups=true.
    Periods up to 2020 use scenario historical whatever is asked."""
    if not re.fullmatch(r"\d{4}-\d{4}", period) or not (0 <= z <= 10) or not (0 <= y < 2 ** z) or not _has_table("zone_grids"):
        raise HTTPException(404, "no such tile")
    scen = "historical" if int(period[:4]) <= 2020 else _zones_scenario(scenario)
    png = nature.tile_png(rows, _build_id(), period, scen, z, x, y, groups)
    if png is None:
        raise HTTPException(404, f"no climate zone grid for {period} {scen}; a refresh loads them")
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@api.get("/climatezones/country/{entity}")
def zones_country(entity: str, scenario: str | None = None):
    """A country's land in each zone and group per period (and each path ahead), the share of its
    city dwellers in each zone now, and its big cities' climate twins in 2071-2099."""
    if not _has_table("zone_grids"):
        return {"entity": entity, "zones": {}, "groups": {}, "people": {}, "twins": [], "legend": nature.legend()}
    return nature.country(rows, _build_id(), entity, _zones_scenario(scenario))


@api.get("/climatezones/city/{city_id}")
def zones_city(city_id: str, scenario: str | None = None):
    """One city's zone now and in 2041-2070 and 2071-2099, with its rough climate twin for each."""
    found = rows("SELECT city_id, name, country_id, lat, lon, population FROM cities WHERE city_id = ?", [city_id]) if _has_cities() else []
    if not found or not _has_table("zone_grids"):
        raise HTTPException(404, f"no city {city_id} or no climate zones loaded")
    scen = _zones_scenario(scenario)
    return {"scenario": scen, "periods": {p: (nature.twins(rows, _build_id(), found, scen, p) or [None])[0]
                                          for p in ("2041-2070", "2071-2099")}}


@api.get("/climate/pledges/{entity}")
def climate_pledges(entity: str, indicator: str = "ghg_total_gcp"):
    """A country's climate pledges (NDCs) as points for its emissions chart."""
    return nature.pledges(rows, entity, indicator)


@api.get("/pollution")
def pollution_overview():
    """The Pollution page: the indicators on each tab (air, water, ocean, across borders) and
    pollution disasters and smoke across borders as events."""
    return nature.pollution(rows)


@api.get("/pollution/country/{entity}")
def pollution_country(entity: str):
    """One country's latest pollution figures by tab and its pollution events."""
    return nature.pollution_country(rows, entity)


@api.get("/nature")
def nature_overview():
    """The Nature tab: indicators of nature being lost, invasive species and disease, and
    recovery; animal disease and pest events; the pest watch list with how many countries
    have each; species comebacks and restoration projects; protected areas loaded."""
    return nature.nature(rows)


@api.get("/nature/country/{entity}")
def nature_country(entity: str):
    """One country's nature figures, species by name (where loaded), pests, events, comebacks
    and restoration."""
    return nature.nature_country(rows, entity)


@api.get("/nature/protected")
def nature_protected(west: float = -180, south: float = -90, east: float = 180, north: float = 90,
                     limit: int = Query(1500, le=5000)):
    """Protected areas in a map window (WDPA), largest first, as GeoJSON."""
    data = nature.protected(rows, west, south, east, north, limit) if _has_table("protected_areas") else \
        {"type": "FeatureCollection", "features": []}
    return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json")


# ----------------------------------------------------------------------------- transport, tourism and networks
def _min_deaths() -> int:
    try:
        return int(local.load_settings().get("transport_min_deaths", 10))
    except (TypeError, ValueError):
        return 10


@api.get("/transport")
def transport_overview():
    """The Transport page: indicators by tab (sea, air, land, safety), chokepoints with ships a
    day now against a year before, the busiest ports and airports, cable, pipeline and canal
    events, air, sea and rail accidents (from Settings > Transport's deaths), and what is loaded."""
    return transport.transport(rows, _min_deaths())


@api.get("/transport/heads")
def transport_heads(home: str = "NZL"):
    """The Transport page's headline strip: ships through the chokepoints, world air passengers,
    the home country's ship calls and cables or pipelines cut in the last 12 months."""
    return transport.heads(rows, home)


@api.get("/transport/ports/{entity}")
def transport_country_ports(entity: str, n: int = Query(6, ge=1, le=20)):
    """A country's busiest ports: ship calls a month for three years, the last 12 months against the 12 before."""
    return transport.country_ports(rows, entity, n)


@api.get("/transport/country/{entity}")
def transport_country(entity: str):
    """A country's transport figures, ports, airports, accidents, cables, pipelines and river basins."""
    return transport.transport_country(rows, entity, _min_deaths())


@api.get("/transport/chokepoint/{ident}")
def transport_chokepoint(ident: str, start: int | None = None):
    """Ships through one chokepoint a day by type (weekly averages) and the countries on its shores."""
    return transport.chokepoint(rows, ident, start)


@api.get("/transport/pressure/map")
def transport_pressure_map(end: date | None = Query(None, description="look back: the weeks ending with the week holding this day"),
                           weeks: int = Query(4, ge=1, le=26)):
    """The 'Ports against normal' map layer at any week since 2019 (GeoJSON), and the weeks stored."""
    data = {**ports.layer(rows, end, weeks), **{"span": ports.weeks_span(rows)}}
    return Response(json.dumps(data, separators=(",", ":"), default=str), media_type="application/geo+json")


def _flights_now() -> dict[str, float]:
    """Flights a day (take-offs and landings) at each airport over the last 7 days saved from OpenSky."""
    from worldmodel_api import flightlists
    span = flightlists.period(7)
    if not span:
        return {}
    got = flightlists.merged(span)["airports"]
    return {k: round(((c.get("dep") or 0) + (c.get("arr") or 0)) / len(span), 1) for k, c in got.items()}


@api.get("/transport/airports")
def transport_airports(place: str | None = Query(None, description="a country or group entity id"),
                       year: int | None = Query(None, description="one year; empty for each airport's latest"),
                       sort: Literal["passengers", "freight", "flights", "growth", "recovery", "international"] = "passengers",
                       size: Literal["any", "1m", "5m", "10m", "25m", "50m"] = "any",
                       limit: int = Query(50, ge=1, le=500)):
    """The busiest airports with filters: passengers, change on the year before and on 2019,
    international share, freight, passenger flights a day, and flights a day now (OpenSky)."""
    return transport.airports_table(rows, place, year, sort, size, limit, _flights_now)


@api.get("/transport/airport")
def transport_airport(code: list[str] = Query(..., description="the airport's ICAO and IATA codes")):
    """One airport's passengers and freight each year (for the map's airport card)."""
    return transport.airport(rows, code)


@api.get("/transport/port-near")
def transport_port_near(lat: float, lon: float, km: float = Query(8.0, gt=0, le=50)):
    """The PortWatch port nearest a place, within km (a World Port Index dot's weekly figures)."""
    return ports.near(rows, lat, lon, km)


@api.get("/transport/pressure/places")
def transport_pressure_places(entity: str | None = None,
                              end: date | None = Query(None, description="look back: the weeks ending with the week holding this day"),
                              weeks: int = Query(4, ge=1, le=26)):
    """Every port and chokepoint with weekly figures: ships a week, and the last four weeks (or the weeks asked for) against normal."""
    return ports.places(rows, entity, end, weeks)


@api.get("/transport/pressure/span")
def transport_pressure_span():
    """The first and last weeks stored, for the page's week slider."""
    return ports.weeks_span(rows)


@api.get("/transport/pressure/causes")
def transport_pressure_causes(ports_: list[str] | None = Query(None, alias="port", description="PortWatch port ids"),
                              entity: str | None = None, years: int = Query(3, ge=1, le=8)):
    """Calls lost against normal by cause (strike, storm, weather, holiday, not explained) for each port,
    and what a day of each cause usually costs."""
    from worldmodel_api import port_causes

    return {**port_causes.causes(rows, ports_, entity, years), "costs": port_causes.costs(rows)}


@api.get("/transport/watch")
def transport_watch(kind: Literal["port", "chokepoint"] = "port",
                    view: Literal["top", "mine", "below", "risky", "main", "all"] = "top",
                    region: str | None = None, size: int | None = Query(None, ge=1, le=5000),
                    limit: int = Query(10, ge=1, le=5000), offset: int = Query(0, ge=0)):
    """Port watch (kind port) and Sea lane watch (kind chokepoint): where each stands now, a rough
    chance of a disrupted week (ships 25% under normal) in the next 30 days with the parts it is
    made of, and what one would likely cost. Forecasts and storm alerts are read live and kept a while."""
    from worldmodel_api import risk_watch

    return risk_watch.watch(rows, kind, view, region, size, limit, offset, local.load_settings(), build=_build_id())


@api.get("/transport/strike-watch")
def transport_strike_watch():
    """Port labour agreements soonest-ending first, signs of trouble and a rough strike chance, and past port strikes."""
    from worldmodel_api import port_causes

    return port_causes.strike_watch(rows)


def _port_live(card: dict) -> dict | None:
    """The live part of a port's card: the port list or AIS calls kept for it (matched by UN/LOCODE)."""
    from worldmodel_api import live, port_card, schedules

    lat, lon = card.get("lat"), card.get("lon")
    loc = None
    if lat is not None and lon is not None:
        near = [x for x in schedules.PORT_LISTS.values() if port_card._km(lat, lon, x["lat"], x["lon"]) <= 15]
        if near:
            loc = near[0]["locode"]
    loc = loc or (card.get("limits") or {}).get("locode")
    if not loc:
        return None
    try:
        ships = {m: {"name": d.get("name"), "imo": d.get("imo"), "kind": d.get("kind")} for m, d in list(live.SHIPS.store.details.items())}
        return port_card.live_part(live.SHIPS.schedules.port_history(schedules._key(loc), 90, ships))
    except Exception:  # noqa: BLE001 - live ships off or not started: the card shows without it
        return None


@api.get("/transport/card/port/{ident}")
def transport_card_port(ident: str):
    """A clicked port's map card in one answer: against normal, causes, goods, ships due, strike watch, size limits."""
    from worldmodel_api import port_card

    card = port_card.port(rows, ident)
    card["live"] = _port_live(card)
    return card


@api.get("/transport/card/near")
def transport_card_near(lat: float, lon: float, km: float = Query(8.0, gt=0, le=50)):
    """The map card of the PortWatch port nearest a place (a World Port Index dot, or where a ship is going);
    null when none is within km."""
    from worldmodel_api import port_card

    n = ports.near(rows, lat, lon, km)
    if not n:
        return None
    card = port_card.port(rows, n["id"])
    card["live"] = _port_live(card)
    return {**card, "km": n["km"]}


@api.get("/transport/card/chokepoint/{ident}")
def transport_card_chokepoint(ident: str, name: str | None = None):
    """A clicked chokepoint's map card: ships a day by kind against a year before, biggest hit, who leans on it."""
    from worldmodel_api import port_card

    return port_card.chokepoint(rows, ident, name)


@api.get("/transport/card/airport")
def transport_card_airport(code: str = Query(..., description="the airport's ICAO and IATA codes, comma-separated"),
                           lat: float | None = None, lon: float | None = None):
    """A clicked airport's map card in one answer: busy hours, where its flights go, passengers each year,
    lateness of flights looked up here, and the weather model most right nearby."""
    from worldmodel_api import live, place_cards

    store = getattr(getattr(live, "PLANES", None), "store", None)
    return place_cards.airport(rows, split(code), lat, lon, local.load_settings(), store)


@api.get("/transport/pressure/{kind}/{ident}")
def transport_pressure(kind: Literal["port", "chokepoint"], ident: str, start: int = Query(2019, ge=2019, le=2100),
                       event: str | None = Query(None, description="an impact_id: adds how the connected ports fared")):
    """One port or chokepoint each week against normal, its events and their impacts, ship types and connections."""
    return ports.place(rows, kind, ident, start, event)


@api.get("/transport/impacts")
def transport_impacts(entity: str | None = None, hazard: str | None = None, since: int | None = None,
                      kind: Literal["port", "chokepoint"] | None = None, clear: bool = True,
                      limit: int = Query(200, ge=1, le=2000)):
    """The biggest hits: what events did to ports and chokepoints, most ship calls lost first."""
    return ports.impacts(rows, entity, hazard, since, kind, clear, limit)


@api.get("/transport/patterns")
def transport_patterns():
    """What usually happens to ships after each kind of event, and how fast each port gets back."""
    return ports.patterns(rows)


@api.get("/transport/pressure-country/{entity}")
def transport_pressure_country(entity: str):
    """A country's busiest ports over the last 26 weeks against normal, and the events that hit them."""
    return ports.country(rows, entity)


@api.get("/transport/goods/countries")
def transport_goods_countries():
    """Countries with goods by port: how many ports, from which sources, up to when."""
    return port_goods.countries(rows)


@api.get("/transport/goods/ports/{entity}")
def transport_goods_ports(entity: str):
    """A country's ports with the last year of goods in and out, busiest first."""
    return port_goods.ports_of(rows, entity)


@api.get("/transport/goods/for/{port_id}")
def transport_goods_for(port_id: str):
    """The goods-by-port keys tied to an IMF PortWatch port."""
    return port_goods.for_port_id(rows, port_id)


@api.get("/transport/goods/port/{key}")
def transport_goods_port(key: str):
    """One port: totals year by year, last year's goods and partners in and out, biggest goods by year."""
    d = port_goods.port(rows, key)
    if d is None:
        raise HTTPException(404, f"No goods stored for port {key}")
    return d


@api.get("/transport/port/{ident}")
def transport_port(ident: str):
    """One port's ship calls and estimated tonnes in and out a month (IMF PortWatch)."""
    return transport.port(rows, ident)


@api.get("/geo/{layer}")
def geo_layer(layer: str, west: float = -180, south: float = -90, east: float = 180, north: float = 90,
              zoom: float = 2, status: str | None = None):
    """Rivers, river_names, basins, waterways, cables, gas_pipelines or oil_pipelines in a map
    window as GeoJSON, with the detail that suits the zoom."""
    if layer == heritage.PLACES:
        min_links = int(local.load_settings().get("historic_min_links", 3) or 0)
        data = heritage.places(rows, west, south, east, north, zoom, min_links)
        return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json")
    if layer == heritage.OUTLINES:
        data = heritage.outlines(rows, west, south, east, north, zoom)
        return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json")
    if layer == "towns":
        data = transport.towns(rows, west, south, east, north, zoom)
        return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json")
    if layer not in transport.GEO_LAYERS:
        raise HTTPException(404, f"no geo layer {layer}; one of {', '.join(transport.GEO_LAYERS)}")
    data = transport.geo(rows, layer, west, south, east, north, zoom, status)
    return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json")


@api.get("/heritage/place/{ident}")
def heritage_place(ident: str):
    """A castle, fort, palace, pā or other historic place: when built (Wikidata and
    OpenStreetMap), its state, heritage listing, whether it can be visited, and links."""
    found = heritage.place(rows, ident)
    if not found:
        raise HTTPException(404, f"no historic place {ident}")
    return found


@api.get("/heritage/photos/{ident}")
def heritage_photos(ident: str):
    """A historic place's photos from Wikimedia Commons by the date taken (then and now),
    read when first asked for and kept 30 days."""
    return heritage.photos(rows, ident)


@api.get("/heritage/outline/{ident}")
def heritage_outline(ident: str):
    """A historic place's outline from the OpenStreetMap API when the refresh has not read it yet."""
    return {"geometry": heritage.osm_outline(rows, ident)}


@api.get("/geo/{layer}/{feature_id}")
def geo_feature(layer: str, feature_id: str):
    """One feature's card: what it is, and the countries that depend on it (for a basin, its
    split by country with roughly how many people live in each part)."""
    found = transport.feature(rows, layer, feature_id)
    if not found:
        raise HTTPException(404, f"no {layer} {feature_id}")
    return found


@api.get("/whatif/options")
def whatif_options():
    """What 'What if it's cut' can take: chokepoints with trade routes set, and every cable and pipeline loaded."""
    from worldmodel_api import whatif

    return whatif.options(rows)


@api.get("/whatif/chokepoint/{name}")
def whatif_chokepoint(name: str, limit: int = Query(40, ge=1, le=300)):
    """If a chokepoint closed: each country's share of goods trade on routes through it (rough; contract whatif.yaml)."""
    from worldmodel_api import whatif

    return whatif.chokepoint(rows, name, limit)


@api.get("/whatif/country/{entity}")
def whatif_country(entity: str):
    """A country's share of goods trade through each chokepoint with routes set."""
    from worldmodel_api import whatif

    return whatif.country(rows, entity.upper())


@api.get("/whatif/{layer}/{ident}")
def whatif_network(layer: Literal["cables", "gas_pipelines", "oil_pipelines"], ident: str):
    """If a cable or pipeline were cut: each country it reaches and how many others of the kind it has left."""
    from worldmodel_api import whatif

    return whatif.network_cut(rows, layer, ident)


@api.get("/depends/{kind}/{ident}")
def depends_on(kind: str, ident: str):
    """The countries that rely on a cable, pipeline, chokepoint (by name) or basin, to highlight on the map."""
    return transport.depends(rows, kind, ident)


@api.get("/tourism")
def tourism_overview():
    """The Tourism page: indicators by tab, the most visited countries, the COVID band, layers loaded."""
    return transport.tourism(rows)


@api.get("/tourism/country/{entity}")
def tourism_country(entity: str):
    """A country's tourism figures, where its visitors come from, and its World Heritage sites."""
    return transport.tourism_country(rows, entity)


@api.get("/live/planes")
def live_planes(west: float, south: float, east: float, north: float, at: float | None = None, wait: bool = False):
    """Planes in the air in a map window now (OpenSky Network; at most one request a minute), or
    with `at` (seconds since 1970) where the saved planes were then. A new OpenSky request runs in
    the background: the answer comes at once with the planes already known, marked `updating`
    (with `retry_in` seconds), unless `wait` is set."""
    from worldmodel_api import live

    if at is not None:
        return live.PLANES.saved_at(at, west, south, east, north)
    if not local.load_settings().get("live_planes", True):
        return {"type": "FeatureCollection", "features": [], "error": "Planes now is switched off in Settings > Transport."}
    return live.PLANES.get(west, south, east, north, wait=wait)


@api.get("/live/ships")
def live_ships(west: float, south: float, east: float, north: float, at: float | None = None, zoom: float | None = None,
               too_big: str = ""):
    """Ships' latest positions in a map window (aisstream.io, needs AISSTREAM_API_KEY), or with `at`
    (seconds since 1970) where they were then, from the positions saved while collecting. With the map's
    `zoom`, zoomed out, one ship per small square (Settings > Transport: Thin out ships when zoomed out).
    `too_big` keeps only ships over a canal's limits (panama_new, panama_old, suez, malacca, kiel,
    seaway) or a port's (port:NZAKL), by their length, beam and draught now; no thinning then."""
    from worldmodel_api import journeys, live, shipsize

    if not local.load_settings().get("live_ships", True):
        return {"type": "FeatureCollection", "features": [], "error": "Ships now is switched off in Settings > Transport."}
    banned = osint.sanctioned_ship_ids(rows)
    if not too_big:
        return live.SHIPS.get(west, south, east, north, at, zoom=zoom, banned=banned)
    if not too_big.startswith("port:") and too_big not in shipsize.CANAL_BY_ID:
        raise HTTPException(400, f"too_big must be one of {', '.join(shipsize.CANAL_BY_ID)} or port:<UN/LOCODE>")
    got = live.SHIPS.get(west, south, east, north, at, zoom=None, banned=banned)
    codes = journeys.ports(rows).get("code") or {} if too_big.startswith("port:") else None
    details = live.SHIPS.store.details
    keep = []
    for f in got.get("features") or []:
        p = f.get("properties") or {}
        d = details.get(p.get("id")) or {}
        ship = {"length_m": p.get("length_m") or d.get("length_m"), "width_m": d.get("width_m"), "draught_m": d.get("draught_m")}
        if shipsize.too_big(ship, too_big, codes):
            keep.append(f)
    return {**got, "features": keep, "count": len(keep), "too_big": too_big}


@api.get("/live/ships/status")
def live_ships_status():
    """The ship collector: on or off, its area, and the days, size and time span of the saved positions."""
    from worldmodel_api import live

    return live.SHIPS.status()


@api.get("/live/ships/table")
def live_ships_table(q: str = "", group: str = "", flag: str = "", sort: str = "last_seen",
                     limit: int = Query(200, ge=1, le=2000), offset: int = Query(0, ge=0), hours: float = Query(0, ge=0),
                     to: str = "", came: str = "", ontime: str = "", from_country: str = "", to_country: str = "", box: str = ""):
    """Every ship seen: name, MMSI, IMO, call sign, flag, type, size, destination (matched to a port)
    and where it was last; `to` keeps ships going to a port, code or country containing it. Cargo
    ships also get on_time (on_time, early, slipping, late, none) and late_h; `ontime` keeps one state
    (any: every cargo ship with one)."""
    from worldmodel_api import journeys, live

    ix = journeys.ports(rows)
    now = time.time()
    fn = (lambda m: _schedule_of(m, ix, now)) if live.SHIPS.settings().get("ship_schedules", True) else None
    out = live.SHIPS.table(q, group, flag, sort, limit, offset, hours, to=to, ports=ix, came=came, schedule_fn=fn, ontime=ontime,
                              from_country=from_country, to_country=to_country, box=box)
    banned = osint.sanctioned_ship_ids(rows)
    for r in out["rows"]:
        r["sanctioned"] = bool(banned and (str(r["id"]) in banned or (r.get("imo") and str(r["imo"]) in banned)))
    return out


@api.get("/live/ships/stats")
def live_ships_stats(hours: float = Query(24, ge=0, le=24 * 400), top: int = Query(25, ge=0, le=100_000),
                     group: str = "", flag: str = "", q: str = "", to: str = "", came: str = "", box: str = ""):
    """Counts of the ships heard in the last `hours` (0: every ship kept): by kind, flag, where from, where to and more.
    The same filters as the ships table narrow what is counted."""
    from worldmodel_api import journeys, live, livestats

    found = live.SHIPS.table(q=q, group=group, flag_code=flag, limit=10**9, hours=hours, to=to, ports=journeys.ports(rows), came=came, box=box)["rows"]
    return {**livestats.ships(found, {}, top), "hours": hours, "top": top}


@api.get("/live/planes/stats")
def live_planes_stats(hours: float = Query(24, ge=0.1, le=24 * 7), top: int = Query(25, ge=0, le=100_000),
                      group: str = "", airline: str = "", flag: str = "", q: str = "", frm: str = Query("", alias="from"), to: str = "",
                      box: str = ""):
    """Counts of the planes heard in the last `hours`: by kind, airline, country, from, to, route, aircraft and height.
    group, airline (name, or - for none), flag (two letters), from, to and q (any text) narrow what is counted."""
    from worldmodel_api import live, livestats

    found = livestats.filter_planes(live.PLANES.table(hours)["planes"], group=group, airline=airline, flag=flag, q=q, frm=frm, to=to, box=box)
    return {**livestats.planes(found, {}, top), "hours": hours, "top": top}


@api.get("/live/ships/detail/{mmsi}")
def live_ship_detail(mmsi: int):
    """One ship's details (the ships table's pop-up)."""
    from worldmodel_api import live

    got = live.SHIPS.detail(mmsi)
    if got is None:
        raise HTTPException(404, "no ship with that MMSI seen")
    banned = osint.sanctioned_ship_ids(rows)
    got["sanctioned"] = bool(banned and (str(mmsi) in banned or (got.get("imo") and str(got["imo"]) in banned)))
    return got


@api.get("/live/ships/owner/{mmsi}")
def live_ship_owner(mmsi: int):
    """Who owns, runs and built a ship: Global Fishing Watch (with a token), Wikidata by IMO, an Equasis link."""
    from worldmodel_api import live, shipowners

    got = live.SHIPS.detail(mmsi)
    if got is None:
        raise HTTPException(404, "no ship with that MMSI seen")
    return shipowners.owner(_ship_owners(), mmsi, got, live.SHIPS.settings())


_SHIP_OWNERS = None
_KNOWN_TEU = None


def _ship_owners():
    from worldmodel_api import live, shipowners

    global _SHIP_OWNERS
    if _SHIP_OWNERS is None or _SHIP_OWNERS.file.parent != live.SHIPS.store.folder:
        _SHIP_OWNERS = shipowners.Owners(live.SHIPS.store.folder)
    return _SHIP_OWNERS


def _known_teu():
    from worldmodel_api import shipsize

    global _KNOWN_TEU
    folder = local.home() / "manual" / "ship_teu"
    if _KNOWN_TEU is None or _KNOWN_TEU.folder != folder:
        _KNOWN_TEU = shipsize.KnownTeu(folder)
    return _KNOWN_TEU


def _ship_size(mmsi: int, d: dict, ports: dict, now: float | None = None) -> dict:
    """A ship's TEU (exact or estimated) and whether it fits each canal and its next port."""
    from worldmodel_api import journeys, live, shipsize

    now = now or time.time()
    wd = _ship_owners().peek(str(d.get("imo")), "wikidata") if d.get("imo") else None
    wd = wd if isinstance(wd, dict) else {}
    size = {"length_m": d.get("length_m") or wd.get("length_m"), "width_m": d.get("width_m") or wd.get("beam_m"),
            "draught_m": d.get("draught_m")}
    book = live.SHIPS.schedules.booking_for(d.get("imo"), d.get("name"), now) if d.get("name") or d.get("imo") else None
    container = shipsize.looks_container(d.get("name"), [book.get("cargo")] if book else None)
    teu = shipsize.teu_of(size, _known_teu().get(d.get("imo")), wd.get("teu"), container)
    port = journeys.going_to(d, ports, book, now)["port"]
    out = shipsize.fits(size, port)
    if out["port"] is None and port:
        out["port"] = {"name": port.get("name"), "ok": None, "why": [], "checked": 0, "limits": {},
                       "note": "The World Port Index lists no size limits for this port.", "source": "NGA World Port Index"}
    return {"id": mmsi, "teu": teu, "size": size, "draught_from": "AIS (as it sits now)" if d.get("draught_m") else None,
            "full_draught_m": wd.get("draught_m"), **out}


@api.get("/live/ships/size/{mmsi}")
def live_ship_size(mmsi: int):
    """How many containers a ship carries (exact where known, else estimated from its size) and
    which canals, straits and its next port it is too big for."""
    from worldmodel_api import journeys, live

    got = live.SHIPS.detail(mmsi)
    if got is None:
        raise HTTPException(404, "no ship with that MMSI seen")
    return _ship_size(mmsi, got, journeys.ports(rows))


@api.get("/live/ships/limits")
def live_ship_limits():
    """The canals and straits ships can be checked against (Map > Ships now: Too big for…)."""
    from worldmodel_api import shipsize

    return {"canals": shipsize.CANALS}


@api.get("/live/ships/limits/ports")
def live_ship_port_limits():
    """Ports whose largest ship (or channel depth) is known, for the same check, by country and name."""
    from worldmodel_api import journeys, shipsize

    out = []
    for code, port in (journeys.ports(rows).get("code") or {}).items():
        lim = shipsize.port_limit(port)
        if lim:
            out.append({"code": code, "name": port.get("name") or code, "country": port.get("country"),
                        **{k: lim[k] for k in ("length", "beam", "draught", "note")}})
    return {"ports": sorted(out, key=lambda p: (p["country"] or "~", p["name"]))}


@api.get("/live/ships/journey/{mmsi}")
def live_ship_journey(mmsi: int, hours: float = Query(72, gt=0, le=24 * 400), past: bool = False):
    """Where a ship has been (its saved path, or with `past` its path from Open Waters' history, up to a
    year) and where it says it is going (its destination, matched to a port)."""
    from worldmodel_api import journeys, live

    return journeys.ship_journey(rows, live.SHIPS, mmsi, hours, past=past)


def _schedule_of(mmsi: int, ports: dict, now: float | None = None) -> dict | None:
    """A cargo ship's on-time state (schedules.py), or None for other ships."""
    from worldmodel_api import journeys, live
    from worldmodel_api.schedules import is_cargo

    d = live.SHIPS.store.details.get(mmsi) or {}
    here = live.SHIPS.ships.get(mmsi) or {}
    if not is_cargo(d.get("kind") or here.get("kind")):
        return None
    to = journeys.going_to({**d, **{k: here[k] for k in ("speed_kn",) if k in here}}, ports)["port"]
    return {**live.SHIPS.schedules.status(mmsi, {**d, "imo": d.get("imo") or here.get("imo"), "name": d.get("name") or here.get("name")}, here, to, now),
            "going": (to or {}).get("locode")}


@api.get("/live/ships/schedule/{mmsi}")
def live_ship_schedule(mmsi: int):
    """A cargo ship's schedule: on time or late (against its line's schedule, the port's booking or its
    own first ETA), our estimate of its arrival, its ETA over time, its port calls and its learned route,
    and each call's arrival and departure against what was first booked (punctuality)."""
    from worldmodel_api import journeys, live
    from worldmodel_api.schedules import line_of

    sch = live.SHIPS.schedules
    st = _schedule_of(mmsi, journeys.ports(rows))
    if st is None:
        raise HTTPException(404, "schedules are kept for cargo and container ships only")
    d = live.SHIPS.store.details.get(mmsi) or {}
    ln = line_of(d.get("name"))
    return {**st, "id": mmsi, "name": d.get("name"), "imo": d.get("imo"), "line": ln[0] if ln else None,
            "voyages": sch.voyages(mmsi)[-5:], "calls": sch.calls.get(mmsi, [])[-15:], "route": sch.route(mmsi),
            "punctuality": sch.punctuality(mmsi, d.get("imo"), d.get("name")),
            "on": live.SHIPS.schedules_on()}


def _port_only_state(b: dict, arr: float, first: float) -> str:
    """On time by the port's booking alone (a ship we haven't heard from, or a call after its next one): late or early
    once the booking has moved more than a day, slipping from 12 hours; arrived near its booking counts as on time;
    otherwise "not_tracked", since a booking that hasn't moved says nothing about where the ship is."""
    from worldmodel_api.schedules import ON_TIME_H, SLIP_H

    moved = ((b.get("arrived_at") or arr) - first) / 3600
    if abs(moved) > ON_TIME_H:
        return "late" if moved > 0 else "early"
    if b.get("arrived_at"):
        return "on_time"
    return "slipping" if moved >= SLIP_H else "not_tracked"


@api.get("/live/schedules")
def live_schedules(port: str = "", days: float = Query(7, gt=0, le=60)):
    """The ports' arrival lists (Auckland, Tauranga, NSW ports, Melbourne, Singapore) as a board: each ship's booked arrival, how often
    the booking moved, its own ETA, our estimate and whether it is on time. `port` keeps one port. A ship booked into
    several ports has its ETA, estimate and lateness beside the call they are about, not every one."""
    from worldmodel_api import journeys, live
    from worldmodel_api.portwords import cargo, place
    from worldmodel_api.schedules import PORT_LISTS, line_of

    sch, now = live.SHIPS.schedules, time.time()
    by_imo = {d.get("imo"): m for m, d in live.SHIPS.store.details.items() if d.get("imo")}
    ports_ix = journeys.ports(rows)
    status: dict[int, dict] = {}  # each ship's own state, worked out once however many calls it has booked
    out = []
    for calls in list(sch.bookings.values()):
        for b in calls:
            if port and port.lower() not in (b["port"].lower(), b["locode"].lower()):
                continue
            arr = b.get("arrival") or b["first"][1]
            if b.get("departed_at") or b.get("over") or arr < now - 2 * 86400 or arr > now + days * 86400:
                continue
            mmsi = by_imo.get(b.get("imo"))
            if mmsi and mmsi not in status:
                status[mmsi] = _schedule_of(mmsi, ports_ix, now) or {}
            st = status.get(mmsi, {}) if mmsi else {}
            mine = st.get("booking") is b  # the call the ship's own state is about
            coming = journeys.same_port({"locode": st["going"]}, {"locode": b["locode"]}) if st.get("going") else mine
            first = b["versions"][0][1] if b.get("versions") else b["first"][1]
            ln = line_of(b["name"])
            out.append({"name": b["name"], "imo": b.get("imo"), "id": mmsi, "port": b["port"], "booked": arr, "first_booked": first,
                        "moved_h": round((arr - first) / 3600, 1), "changes": max(0, len(b.get("versions") or []) - 1),
                        "own_eta": (st.get("voyage") or {}).get("eta") if coming else None, "estimate": (st.get("estimate") or {}).get("at") if coming else None,
                        "arrived_at": b.get("arrived_at") or (st.get("arrived_at") if mine else None), "in_port": b.get("state") == "in_port",
                        "state": st["state"] if mine else _port_only_state(b, arr, first),
                        "late_h": st.get("late_h") if mine and st.get("measured_by") else round(((b.get("arrived_at") or arr) - first) / 3600, 1),
                        "measured_by": (st.get("measured_by") if mine else None) or "port", "prev": place(b.get("prev")), "next": place(b.get("next")),
                        "cargo": cargo(b.get("cargo")), "voyage": b.get("voyage"), "line": ln[0] if ln else None})
    out.sort(key=lambda r: r["booked"])
    home = ("New Zealand", "Australia")  # their ports first
    ports = sorted(PORT_LISTS.values(), key=lambda p: home.index(p["country"]) if p["country"] in home else len(home))
    return {"rows": out, "ports": [{"name": p["name"], "country": p["country"]} for p in ports], "notes": dict(sch.notes),
            "on": live.SHIPS.schedules_on(), "lists_on": bool(live.SHIPS.settings().get("port_lists_fetch", True))}


@api.get("/live/schedules/reliability")
def live_schedules_reliability(days: float = Query(30, gt=0, le=400)):
    """Share of calls on time (within a day of the first booking) by line and by port, from the
    bookings whose arrival we saw in the last `days`. Our own small sample, not an industry table."""
    from worldmodel_api import live
    from worldmodel_api.schedules import ON_TIME_H, line_of

    sch, now = live.SHIPS.schedules, time.time()
    by_imo = {d.get("imo"): m for m, d in live.SHIPS.store.details.items() if d.get("imo")}
    tally: dict[tuple[str, str], list[int]] = {}
    for calls in list(sch.bookings.values()):
        for b in calls:
            first = b["versions"][0][1] if b.get("versions") else b["first"][1]
            mmsi = by_imo.get(b.get("imo"))
            got = b.get("arrived_at") or (sch._arrived(mmsi, b["locode"], first) if mmsi else None)
            if not got or got < now - days * 86400:
                continue
            ok = abs(got - first) / 3600 <= ON_TIME_H
            ln = line_of(b["name"])
            for key in (("line", ln[0] if ln else "Other or not told"), ("port", b["port"])):
                t = tally.setdefault(key, [0, 0, 0])
                t[0] += 1
                t[1] += ok
                t[2] += max(0, got - first)
    def part(kind):
        rows_ = [{"name": k[1], "calls": v[0], "on_time": v[1], "share": v[1] / v[0], "avg_late_h": round(v[2] / v[0] / 3600, 1)}
                 for k, v in tally.items() if k[0] == kind]
        return sorted(rows_, key=lambda r: -r["calls"])
    return {"days": days, "lines": part("line"), "ports": part("port")}


@api.get("/live/ports")
def live_ports(days: float = Query(400, gt=0, le=3650)):
    """The ports where we saw cargo ships stop, or a port's own list booked them, busiest first."""
    from worldmodel_api import live

    return {"ports": live.SHIPS.schedules.ports_seen(days), "on": live.SHIPS.schedules_on()}


@api.get("/live/ports/{pid}")
def live_port_history(pid: str, days: float = Query(90, gt=0, le=3650)):
    """One port's history from the cargo ships we followed there: each call's arrival and departure
    against what was first booked, how long it stayed, and late against on time week by week, by line
    and by the port before."""
    from worldmodel_api import live

    if not re.fullmatch(r"[A-Za-z0-9]{2,40}", pid):
        raise HTTPException(400, "a port id is its UN/LOCODE (like NZAKL), or N and its name")
    ships = {m: {"name": d.get("name"), "imo": d.get("imo"), "kind": d.get("kind")} for m, d in list(live.SHIPS.store.details.items())}
    got = live.SHIPS.schedules.port_history(pid, days, ships)
    if got["port"] is None:
        raise HTTPException(404, "no calls kept for that port")
    sv = live.SHIPS.services.at_port(got["port"]["id"]) if live.SHIPS.services.services else None
    return {**got, "on": live.SHIPS.schedules_on(), "weather": _port_ship_weather(got), "services": sv}


def _services_on() -> bool:
    from worldmodel_api import live

    return live.SHIPS.schedules_on() and bool(live.SHIPS.settings().get("ship_services", True))


@api.get("/live/services")
def live_services(q: str = "", grade: Literal["", "Weak", "Fair", "Strong"] = "", old: bool = False):
    """The liner services learned from the port calls we saw (shipservices.py): each loop of ports in
    order, how often a ship comes, the typical stay in each port and days between them, the ships on
    it and a strict grade (Strong, Fair, Weak). `grade` keeps that grade and better; `old` adds the
    services no ship has sailed lately."""
    from worldmodel_api import live

    return {**live.SHIPS.services.table(q, grade, old), "on": _services_on()}


@api.get("/live/services/{sid}")
def live_service(sid: str):
    """One learned service, with the way by sea round its loop for the map."""
    from worldmodel_api import live
    from worldmodel_api.seapath import sea_path

    if not re.fullmatch(r"S[0-9A-F]{8}", sid):
        raise HTTPException(400, "a service id is S and 8 letters or digits")
    book = live.SHIPS.services
    s = book.services.get(sid)
    if not s:
        raise HTTPException(404, "no such service learned (yet)")
    out = book.public(s)
    lines = []
    ps = [p for p in out["ports"] if p.get("lon") is not None]
    for a, b in zip(ps, ps[1:] + ps[:1]):
        sp = sea_path(a["lon"], a["lat"], b["lon"], b["lat"]) if a is not b else None
        lines.append(sp["coords"] if sp else [[a["lon"], a["lat"]], [b["lon"], b["lat"]]])
    return {**out, "lines": lines}


@api.get("/live/ships/services/{mmsi}")
def live_ship_services(mmsi: int):
    """A cargo ship's learned service, the calls it probably made where we didn't hear it, and its
    likely next calls: all estimated, each with a chance."""
    from worldmodel_api import live

    return {**live.SHIPS.services.ship(mmsi), "on": _services_on()}


@api.post("/live/services/learn")
def live_services_learn():
    """Learn the services again now from the calls kept (it runs by itself every 6 hours)."""
    from worldmodel_api import live

    if not _services_on():
        raise HTTPException(409, "Ship services are off, or ships or schedules aren't being kept (Settings > Transport).")
    sh = live.SHIPS
    book = sh.services
    with sh.schedules.lock:
        calls = {m: [dict(c) for c in v] for m, v in sh.schedules.calls.items()}
    added = book.take_calls(calls, sh.port_xy)
    book.forget_old(int(sh.settings().get("services_keep_days") or 1095))
    details = {m: {"name": d.get("name"), "imo": d.get("imo")} for m, d in list(sh.store.details.items()) if m in book.log}
    got = book.learn(details, dict(sh.schedules.carrier))
    book.save()
    return {**got, "added": added}


def _port_ship_weather(got: dict) -> dict | None:
    """Ships at this port on gale and strike days against calmer days (port_causes.ship_days)."""
    from worldmodel_api import journeys, port_causes, schedules

    try:
        p = got["port"]
        place = next((x for x in schedules.PORT_LISTS.values() if x["locode"] == p.get("locode")), None)
        if not place:
            idx = journeys.ports(rows)
            place = idx["code"].get(journeys._key(p.get("locode"))) or idx["name"].get(journeys._key(p.get("name")))
        if not place:
            return None
        return port_causes.ship_days(rows, place.get("lat"), place.get("lon"), got["calls"], schedules.ON_TIME_H)
    except Exception:  # noqa: BLE001 - warehouses before 1.19.0, or no ports layer
        return None


@api.get("/live/planes/journey/{icao24}")
def live_plane_journey(icao24: str, callsign: str | None = None, lat: float | None = None, lon: float | None = None):
    """A plane's path this flight (OpenSky), its route by callsign and its registration and type (adsb.lol)."""
    from worldmodel_api import journeys, live

    if not re.fullmatch(r"[0-9a-fA-F]{6}", icao24):
        raise HTTPException(400, "icao24 is six hex digits")
    return journeys.plane_journey(rows, live.PLANES._auth, icao24, callsign, lat, lon, store=live.PLANES.store)


@api.get("/live/planes/photos/{icao24}")
def live_plane_photos(icao24: str, reg: str | None = None):
    """Photos of a plane (planespotters.net by hex or registration, else Wikimedia Commons), with credits; kept 30 days."""
    from worldmodel_api import journeys, live

    if not re.fullmatch(r"[0-9a-fA-F]{6}", icao24):
        raise HTTPException(400, "icao24 is six hex digits")
    if reg is not None and not re.fullmatch(r"[A-Za-z0-9-]{1,10}", reg):
        raise HTTPException(400, "reg is a registration like ZK-OKP")
    if not local.load_settings().get("plane_photos", True):
        return {"photos": [], "note": "Plane photos are switched off in Settings > Transport."}
    return journeys.plane_photos(icao24, reg, store=live.PLANES.store)


@api.get("/live/planes/schedule/{icao24}")
def live_plane_schedule(icao24: str, callsign: str | None = None):
    """The published schedule of the flight a plane is flying (AeroDataBox, free key): scheduled,
    revised and actual times, status, terminal and gate. Asked only when a plane's card is opened."""
    from worldmodel_api import flightinfo, live

    if not re.fullmatch(r"[0-9a-fA-F]{6}", icao24):
        raise HTTPException(400, "icao24 is six hex digits")
    return flightinfo.schedule(live.PLANES.store, icao24, callsign, local.load_settings())


@api.get("/live/planes/fares")
def live_plane_fares(frm: str = Query(..., alias="from", min_length=3, max_length=3), to: str = Query(..., min_length=3, max_length=3),
                     date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"), airline: str | None = None, number: str | None = None):
    """Fares people found lately for a route (Travelpayouts, free token) in the month of `date`,
    plus links to check fares by hand. Airports are IATA codes (AKL, SYD)."""
    from worldmodel_api import flightinfo, live

    if not (frm.isalpha() and to.isalpha()):
        raise HTTPException(400, "from and to are three-letter IATA codes")
    return flightinfo.fares(live.PLANES.store, frm, to, date, airline, number, local.load_settings())


@api.get("/live/planes/flight-history")
def live_plane_flight_history(number: str | None = None, frm: str | None = Query(None, alias="from"), to: str | None = None,
                              days: float = Query(365, gt=0, le=36500)):
    """Schedules and fares saved from plane cards: one row per date a flight number (or callsign)
    was looked up, with its lateness, and each time fares for a route were asked."""
    from worldmodel_api import flightinfo, live

    return flightinfo.history(live.PLANES.store, number, frm, to, days)


PLANE_SORTS = {"callsign", "airline", "model", "reg", "country", "altitude_m", "speed_kmh", "climb_ms", "squawk", "seen"}


@api.get("/live/planes/table")
def live_planes_table(hours: float = Query(1, ge=0, le=24 * 7), q: str = "", group: str = "", airline: str = "",
                      frm: str = Query("", alias="from"), to: str = "", mins: float = Query(0, ge=0, le=24 * 60 * 7),
                      sort: str = "", limit: int = Query(0, ge=0, le=100_000), from_country: str = "", to_country: str = "",
                      box: str = ""):
    """The planes from the last OpenSky request, and those saved in the last `hours` (the planes table).
    Filters as on the Live page (q any text, group, airline name or - for none, from, to, heard in the
    last `mins`), sorted by `sort` (numbers largest first); `limit` rows (0: all), with `total` matching
    and `airlines` (every airline in the table, most planes first) for the drop-down."""
    from worldmodel_api import live, livestats

    out = live.PLANES.table(hours)
    every = out["planes"]
    places: dict[str, dict[str, int]] = {"from": {}, "to": {}}  # countries flown from and to, for the filters' lists
    for p in every:
        for end in ("from", "to"):
            c = livestats.airport_country(p.get(end))
            if c:
                places[end][c] = places[end].get(c, 0) + 1
    countries = {k: sorted(v.items(), key=lambda kv: (-kv[1], kv[0])) for k, v in places.items()}
    if not (q or group or airline or frm or to or mins or sort or limit or from_country or to_country or box):
        return {**out, "countries": countries}
    rows = livestats.filter_planes(every, group=group, airline=airline, q=q, frm=frm, to=to, from_country=from_country, to_country=to_country, box=box)
    if mins:
        since = time.time() - mins * 60
        rows = [p for p in rows if (p.get("seen") or 0) >= since]
    if sort in ("altitude_m", "speed_kmh", "climb_ms", "seen"):  # largest first, the unknown last
        rows = sorted(rows, key=lambda p: -p[sort] if isinstance(p.get(sort), (int, float)) else float("inf"))
    elif sort in PLANE_SORTS:
        rows = sorted(rows, key=lambda p: (p.get(sort) in (None, ""), str(p.get(sort) or "").lower()))
    counts: dict[str, int] = {}
    for p in every:
        if p.get("airline"):
            counts[p["airline"]] = counts.get(p["airline"], 0) + 1
    airlines = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return {**out, "planes": rows[:limit] if limit else rows, "total": len(rows), "all": len(every), "airlines": airlines,
            "countries": countries}


@api.get("/live/planes/status")
def live_planes_status():
    """How many planes are saved, from when to when (the map's time slider)."""
    from worldmodel_api import live

    return live.PLANES.status()


@api.get("/live/ships/sweeps")
def live_ship_sweeps(days: float = Query(7, ge=0.1, le=400)):
    """Each whole-world snapshot (finished or cut short, reports, new ships) and each dropped connection."""
    from worldmodel_api import live

    return live.SHIPS.sweeps(days)


@api.get("/live/planes/flights")
def live_plane_flights(icao: str | None = None, callsign: str | None = None, days: float = Query(30, ge=0.1, le=3650)):
    """Flights saved for one aircraft (icao) or every aircraft that flew a callsign, newest first."""
    from worldmodel_api import live

    if not (icao or callsign):
        raise HTTPException(400, "Give icao or callsign.")
    return live.PLANES.flights(icao, callsign, days)


@api.get("/live/planes/logo/{code}")
def live_plane_logo(code: str):
    """An airline's logo by its ICAO code (Settings > Transport: Airline logos), kept on disk once fetched."""
    from worldmodel_api import aircraftdb, live

    if not local.load_settings().get("planes_logos", True):
        raise HTTPException(404, "Airline logos are off (Settings > Transport).")
    png = aircraftdb.logo(live.PLANES.store.folder / "logos", code)
    if not png:
        raise HTTPException(404, f"No logo for {code}.")
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=604800"})


@api.get("/live/ships/track/{mmsi}")
def live_ship_track(mmsi: int, hours: float = Query(24, gt=0, le=24 * 400), end: float | None = None, past: bool = False):
    """One ship's saved path over the hours before `end` (default now), as GeoJSON; with `past`, from
    Open Waters' history (up to a year back)."""
    from worldmodel_api import live

    return live.SHIPS.track(mmsi, hours, end, past=past)


@api.post("/live/ships/fill-history")
def live_ship_fill_history(ships: int = Query(5, ge=1, le=50)):
    """Fill in a few ships' history from Open Waters now (Settings > Transport), beside the slow
    background filling (one ship a minute). Returns how many positions each brought."""
    from worldmodel_api import live

    if not live.SHIPS.ow_history_on():
        raise HTTPException(400, "Filling in ship history needs Open Waters and Collect ships switched on (Settings > Transport).")
    got = []
    for _ in range(ships):
        n = live.SHIPS.fill_one()
        if n is None:
            break
        got.append(n)
    return {"ships": len(got), "positions": sum(got), **live.SHIPS.fill_status()}


@api.get("/live/military-planes")
def live_military_planes(west: float, south: float, east: float, north: float, wait: bool = False):
    """Military planes in the air in a map window now, from adsb.lol's volunteer receivers (no key; one
    request a minute at most). Only planes that broadcast their position show: many military flights do not."""
    from worldmodel_api import live

    if not local.load_settings().get("live_military_planes", True):
        return {"type": "FeatureCollection", "features": [], "error": "Military planes are switched off in Settings > Transport."}
    return live.MIL_PLANES.get(west, south, east, north, wait=wait)


@api.get("/live/cameras")
def live_cameras(west: float, south: float, east: float, north: float):
    """Public cameras in a map window: road agencies' traffic cameras (NZ, Queensland, NSW, London,
    California, Finland) and, with a free Windy key, webcams worldwide (beaches, surf, harbours, cities).
    Each agency's list is read only when the view reaches it and kept six hours; nothing is saved."""
    from worldmodel_api import cameras

    if not local.load_settings().get("live_cameras", True):
        return {"type": "FeatureCollection", "features": [], "error": "Cameras are switched off in Settings > Transport."}
    return cameras.CAMERAS.get(west, south, east, north)


@api.get("/live/warnings")
def live_warnings(west: float, south: float, east: float, north: float):
    """Severe weather warnings now whose area reaches into a map window: MetService for New Zealand,
    and every weather service that sends its warnings to the WMO (at or above the severity picked
    in Settings > Climate). Read every 15 minutes while asked for, in the background."""
    from worldmodel_api import wxwarnings

    s = local.load_settings()
    return wxwarnings.WARNINGS.get(west, south, east, north, on=bool(s.get("weather_warnings", True)),
                                   min_level=wxwarnings.MIN_LEVEL.get(str(s.get("weather_warnings_min", "severe")), 3))


@api.get("/live/emergencies")
def live_emergencies(days: float = Query(7, gt=0, le=400)):
    """Planes heard squawking 7700, 7600 or 7500 in the last days (each plane and code once), newest
    first, each with its second-opinion check, the country it was over, what became of it (marked
    estimated, record or report) and links to look it up."""
    import os

    from worldmodel_api import emergencies, emergency_outcomes, journeys, live

    s = local.load_settings()
    store = getattr(getattr(live, "PLANES", None), "store", None)

    def type_of(icao: str):
        return (live.PLANES.aircraft.find(icao) or {}).get("type")

    found = emergency_outcomes.build(emergencies.LOG.recent(days), store, journeys.airports(rows), type_of)
    ck = emergencies.CHECKER
    return {"on": bool(s.get("plane_emergencies", True)), "checks_on": bool(s.get("emergency_checks", True)), "days": days,
            "codes": emergencies.CODES, "rows": found,
            "check_error": ck.error, "reports_error": emergency_outcomes.REPORTS.error,
            "reports_read_at": emergency_outcomes.REPORTS.read_at,
            "opensky_client": bool(os.environ.get("OPENSKY_CLIENT_ID") and os.environ.get("OPENSKY_CLIENT_SECRET"))}


@api.get("/live/gpsjam")
def live_gpsjam(west: float, south: float, east: float, north: float, day: str | None = None):
    """GPS interference: hexagons coloured by the share of planes reporting poor position accuracy
    on a UTC day (today by default), counted from adsb.lol every half hour (gpsjam.org's method)."""
    from worldmodel_api import gpsjam

    return gpsjam.JAM.get(west, south, east, north, day=day, on=bool(local.load_settings().get("gps_jamming", True)))


@api.get("/live/gpsjam/cell/{key}")
def live_gpsjam_cell(key: str, days: int = Query(7, ge=1, le=30)):
    """One hexagon's last days: planes counted and how many reported poor accuracy."""
    from worldmodel_api import gpsjam

    return gpsjam.JAM.cell(key, days)


@api.get("/live/street-photos")
def live_street_photos(west: float, south: float, east: float, north: float):
    """Street-level photos in a small map window (about a town): Panoramax, and Mapillary with MAPILLARY_TOKEN."""
    from worldmodel_api import lookcloser

    return lookcloser.PHOTOS.get(west, south, east, north, on=bool(local.load_settings().get("street_photos", True)))


@api.get("/live/wildlife")
def live_wildlife(west: float, south: float, east: float, north: float):
    """iNaturalist sightings with a photo in a map window: the last 48 hours (whales and dolphins 7 days)."""
    from worldmodel_api import lookcloser

    s = local.load_settings()
    return lookcloser.WILDLIFE.get(west, south, east, north, on=bool(s.get("wildlife_live", True)), plants=bool(s.get("wildlife_plants", False)))


@api.get("/live/radio")
def live_radio(west: float, south: float, east: float, north: float):
    """Radio stations with a place in a map window (Radio Browser, read weekly), the best liked first."""
    from worldmodel_api import lookcloser

    return lookcloser.RADIO.get(west, south, east, north, on=bool(local.load_settings().get("radio_on", True)))


@api.get("/live/satellites")
def live_satellites(west: float, south: float, east: float, north: float, groups: str | None = None):
    """Satellites over a map window now (CelesTrak elements, SGP4): space stations, navigation, weather,
    Earth imaging, and Starlink when switched on."""
    from worldmodel_api import satellites

    s = local.load_settings()
    if not s.get("satellites_on", True):
        return {"type": "FeatureCollection", "features": [], "error": "Satellites are switched off in Settings > Map."}
    want = [g for g in (groups.split(",") if groups else satellites.GROUPS) if g in satellites.GROUPS and not g.startswith("by_")]
    if not s.get("satellites_starlink", False):
        want = [g for g in want if g != "starlink"]
    if not s.get("satellites_debris", False):
        want = [g for g in want if not g.startswith("debris_")]
    if not s.get("satellites_all", False):
        want = [g for g in want if g != "active"]
    return satellites.SATS.now(want, west, south, east, north)


@api.get("/advisories")
def advisories_all():
    """Every country's travel advisory level from New Zealand, Australia, the UK and the US on one
    1-4 scale, with each register's own words; read at most once a day in the background."""
    from worldmodel_api import advisories

    return advisories.ADVISORIES.world(bool(local.load_settings().get("advisories_on", True)))


@api.get("/advisories/{entity}")
def advisories_one(entity: str):
    """One country's four advisories side by side and the level changes saved for it."""
    from worldmodel_api import advisories

    return advisories.ADVISORIES.country(entity.upper(), bool(local.load_settings().get("advisories_on", True)))


@api.get("/live/cameras/windy/{webcam_id}")
def live_camera_windy(webcam_id: int):
    """A fresh picture and live player link for one Windy webcam (its picture links last ten minutes)."""
    from worldmodel_api import cameras

    if not local.load_settings().get("live_cameras", True):
        return {"error": "Cameras are switched off in Settings > Transport."}
    return cameras.CAMERAS.windy_one(webcam_id)


# ----------------------------------------------------------------------------- markets and regions
@api.get("/fx/{entity}")
def fx(entity: str, partners: str | None = Query(None, description="Comma-separated entity ids; default: saved, else top trading partners"),
       start: int | None = None, end: int | None = None, mode: Literal["rate", "index"] = "rate"):
    """The country's currency against its partners' currencies, day by day (week or month over
    longer spans): units of the partner's currency one unit buys, or indexed to 100 at the start;
    with the BIS trade-weighted index each month."""
    saved = (local.load_settings().get("fx_partners") or {}).get(entity)
    return markets.fx(rows, entity, split(partners) or None, start, end, mode, split(saved) or None)


@api.get("/storage-levels")
def storage_list():
    """The storage series held: European gas and LNG (daily), US stocks (weekly), JODI stocks by country (monthly)."""
    return markets.storage_list(rows)


@api.get("/storage-levels/{indicator}/totals")
def storage_totals(indicator: str, by: str = Query("region", pattern="^(region|subregion|country)$"), group: str | None = None,
                   step: str = Query("year", pattern="^(year|month)$"), top: int = Query(10, ge=3, le=30)):
    """A stock added up over countries, year by year (or month by month): split by continent,
    subregion, or by country within a continent or subregion. Shares and days of cover are not added up."""
    out = markets.storage_totals(rows, indicator, by, group, step, top)
    if out is None:
        raise HTTPException(404, f"no totals for {indicator}")
    return out


@api.get("/storage-levels/{indicator}/{entity}")
def storage_series(indicator: str, entity: str, years: int | None = Query(None, ge=2, le=15)):
    """One storage series: this year against the band and average of the years before (Settings: storage_years)."""
    out = markets.storage(rows, indicator, entity, years or int(local.load_settings().get("storage_years", 5)))
    if out is None:
        raise HTTPException(404, f"no storage series {indicator} for {entity}")
    return out


@api.get("/regions/{country}")
def regions(country: str, level: str | None = None, indicator: str | None = None):
    """The regions inside a country or state (New Zealand's 16, the US states, a state's counties)
    with every figure held for them, by year; level=county under USA for every county, and
    indicator=... to send only that figure's values."""
    return markets.regions(rows, country, level, indicator)


@api.get("/region-countries")
def region_countries():
    """Countries whose regions the app holds (the US, New Zealand), with how many."""
    return region_tools.countries(rows)


@api.get("/region-shapes/{parent}")
def region_shapes(parent: str, level: str | None = None):
    """Outlines of the regions inside a country or state, for the "Regions inside a country" maps;
    level=county under USA gives every county."""
    return region_tools.shapes(rows, parent, level)


@api.get("/region-facts/{entity_id}")
def region_facts(entity_id: str):
    """A region's figures, each with its rank among the regions beside it (#n of N) and their middle value."""
    return region_tools.facts(rows, entity_id)


# ----------------------------------------------------------------------------- sectors
@api.get("/sectors")
def sectors_list():
    """Every sector (one industry followed stage by stage: ore, refined, metal, products),
    grouped, with each stage's latest world exports and production and who leads them.
    Sectors hidden in Settings carry hidden: true."""
    hidden = split(userdata.settings().get("sectors_hidden"))
    return sectors.listing(rows, hidden)


@api.get("/sectors/by-country")
def sectors_by_country(country: str = "NZL", year: int | None = None, since: int | None = None):
    """One country's goods trade by HS chapter (exports, imports, balance, change since a
    year, top five partners each way), its place in every sector stage, and its economy
    by broad sector (value added, % of GDP)."""
    return sectors.by_country(rows, country, year, since)


@api.get("/sectors/overview")
def sectors_overview():
    """The Sectors front page: headline figures, this month's price board (grouped, with
    changes, ten-year range and a five-year sparkline), world trade by sector group, where
    New Zealand counts, and for each sector its trade, price and three biggest makers."""
    return sectors.overview(rows)


@api.get("/sectors/leaders")
def sectors_leaders(every: bool = False, year: int | None = Query(None, ge=1900, le=2100)):
    """Who leads each mineral: for each critical mineral (or, with every=true, each mined
    and refined stage), the country with the biggest share of world mine, smelter or
    refinery output, the next two, the leader's share five years before, and how many
    minerals each country leads."""
    return sectors.leaders(rows, every, year)


@api.get("/sectors/mines")
def sectors_mines(metal: str | None = None, country: str | None = None, status: str | None = None, q: str | None = None,
                  sort: str = Query("output", pattern="^(output|opened|years|name)$"), limit: int = Query(200, ge=1, le=5000)):
    """Named mines (the Big mines map layer): for one metal or all, biggest first, with output,
    share of world mine output, owners, opening year, years running and status; counts by metal."""
    from worldmodel_api import mines
    return mines.mines(rows, metal, country, status, q, sort, limit)


@api.get("/sectors/mine-lead-times")
def sectors_mine_lead_times():
    """How long new mines take from discovery to production: by metal (finding and studies, waiting
    after feasibility, building), by period, by country and named examples, each with its source."""
    from worldmodel_api import mines
    return mines.lead_times(rows)


@api.get("/sectors/shipyards")
def sectors_shipyards():
    """Ships built and broken up by country by year (UNCTAD), the monthly yard output series (US,
    Europe, China), China's own yearly figures (MIIT) and the big yards typed in."""
    from worldmodel_api import yardwatch
    return yardwatch.sector(rows)


@api.get("/sectors/fields")
def sectors_fields(kind: str | None = Query(None, pattern="^(oil|gas|both)$"), country: str | None = None, status: str | None = None,
                   q: str | None = None, sort: str = Query("output", pattern="^(output|reserves|found|name)$"),
                   limit: int = Query(200, ge=1, le=5000)):
    """Named oil and gas fields (the Big oil and gas fields map layer): biggest first, with output in
    thousand barrels of oil equivalent a day, shares of the country's and world's oil and gas,
    reserves left, owners and the years found, given the go-ahead and first producing."""
    from worldmodel_api import fields
    return fields.fields(rows, kind, country, status, q, sort, limit)


@api.get("/sectors/field-lead-times")
def sectors_field_lead_times():
    """Years from discovery to the go-ahead (FID) and to first output: by onshore, offshore and deep
    water, by decade found, named examples, and big fields found but not yet producing."""
    from worldmodel_api import fields
    return fields.lead_times(rows)


@api.get("/sectors/field-decline")
def sectors_field_decline(country: str | None = Query(None, pattern=r"^[A-Z]{3}$")):
    """How fields run down after their peak: output as % of peak by years since, the middle field's
    curve and the yearly drop, from fields with yearly output (mostly Norway and the UK)."""
    from worldmodel_api import fields
    return fields.decline(rows, country)


@api.get("/sectors/field-outlook/{country}")
def sectors_field_outlook(country: str):
    """A country's expected oil and gas output by field (MBIE's outlook for New Zealand)."""
    from worldmodel_api import fields
    return fields.outlook(rows, country.upper()) or {"country": country.upper(), "fields": [], "total": []}


@api.get("/sectors/plants/{kind}")
def sectors_plants(kind: Literal["steel", "cement"], country: str | None = None, status: str | None = None, q: str | None = None,
                   limit: int = Query(200, ge=1, le=5000)):
    """GEM steel or cement plants, biggest first, with counts by route and capacity by country."""
    from worldmodel_api import fields
    return fields.plants(rows, kind, country, status, q, limit)


@api.get("/entities/{entity_id}/fields")
def entity_fields(entity_id: str):
    """A country's biggest oil and gas fields with their shares of its output, how much of its output
    the listed fields cover, its official outlook, and its steel and cement plants."""
    from worldmodel_api import fields
    return fields.country(rows, entity_id.upper()) or {"country": entity_id.upper(), "fields": [], "total": 0, "plants": {}}


@api.get("/sectors/prices")
def sectors_prices():
    """Every monthly commodity price and price index with its latest month, changes over a
    month, a year, five and ten years, ten-year range and (US consumer prices) against 1980."""
    return sectors.prices_table(rows)


@api.get("/sectors/prices/series")
def sectors_price_series(ids: str):
    """Monthly values of up to 12 price series (comma-separated ids), with US consumer prices
    as a yearly level (1980 = 1) for showing them after inflation."""
    return sectors.price_series(rows, split(ids))


@api.get("/sectors/prices/{price_id}/drill")
def sectors_price_drill(price_id: str, year: int | None = None):
    """The fold-out under a price row on the Sectors overview: the same thing priced in different
    places over ten years (with the gap now and usually), and value per tonne by seller and by
    buyer (in `year`, else the latest year with figures)."""
    out = sectors.price_drill(rows, price_id, year)
    if out is None:
        raise HTTPException(404, f"no local prices or traded stage for {price_id}")
    return out


@api.get("/sectors/prices/{price_id}/trade")
def sectors_price_trade(price_id: str):
    """Who gains and who pays when a price moves: the biggest sellers and buyers of the stage
    it prices, with their share of world trade and of their own goods trade."""
    out = sectors.price_trade(rows, price_id)
    if out is None:
        raise HTTPException(404, f"no traded stage for {price_id}")
    return out


@api.get("/sectors/measure/choices")
def sector_measure_choices():
    """What the map's sector bar offers: sector groups, each sector with its stages (and whether
    a stage has production figures), and the HS chapters (kinds of goods)."""
    sec = sector_defs
    return {"groups": sec.groups(), "chapters": sec.chapters(),
            "sectors": [{"id": s["id"], "name": s["name"], "group": s["group"],
                         "stages": [{"id": st["id"], "name": st["name"], "production": bool(sec.production_indicator(st))}
                                    for st in s["stages"]]} for s in sec.sectors()]}


@api.get("/sectors/measure/routes")
def sector_measure_routes(indicator: str, year: int | None = None, entity: str | None = None):
    """The biggest trade routes behind a sector map figure (ids sec__item__measure__show): up to
    30 exporter-to-importer lines in US dollars, every stage added up; with `entity`, only its own."""
    out = sectors.measure_routes(rows, indicator, year, entity)
    if out is None:
        raise HTTPException(404, f"no sector figure {indicator}")
    return out


@api.get("/sectors/measure/popup")
def sector_measure_popup(indicator: str, entity: str):
    """A country's sector figures for its map popup: the sector's world price by year, its
    exports and imports (US dollars and tonnes), production, and biggest buyers and sellers."""
    out = sectors.measure_popup(rows, indicator, entity)
    if out is None:
        raise HTTPException(404, f"no sector figure {indicator}")
    return out


@api.get("/sectors/glossary")
def sectors_glossary():
    """Words used across the sector pages, each with a plain meaning, A to Z."""
    return sorted(sectors.sec.glossary(), key=lambda t: t["term"].lower())


@api.get("/sectors/find")
def sectors_find(q: str = ""):
    """Search sectors, their stages, ways of making things, methods still being researched and
    the expected inventions those link to."""
    return sectors.find(q)


@api.get("/sectors/{sector_id}")
def sector_page(sector_id: str, year: int | None = None, country: str = "NZL"):
    """One sector: for each stage, production and exports by country (ranking, world
    total and concentration each year), imports, reserves, import reliance, the biggest
    routes, and one country's figures; prices, key companies, and for cars the shift to
    electric, for EV batteries the materials and how concentrated their supply is."""
    out = sectors.page(rows, sector_id, year, country)
    if out is None:
        raise HTTPException(404, f"no sector {sector_id}")
    return out


# ----------------------------------------------------------------------------- religion and languages
@api.get("/religion")
def religion_page(year: int | None = None, group: str = "christian", since: int | None = None):
    """Each religion's share of the world over time by source (Correlates of War 1945-2010, Pew
    2010-2050 with projections), and a map year: each country's largest religion, the share of
    `group`, and its change since `since`."""
    if group not in people.GROUP_IDS and group not in people.SMALL_NAMES:
        raise HTTPException(422, f"group must be one of {', '.join([*people.GROUP_IDS, *people.SMALL_NAMES])}")
    return people.religion(rows, year, group, since)


def _rel_factors(account: str | None) -> list[str]:
    if account is None:
        return list(religion_links.DEFAULT_FACTORS)
    got = [f for f in (a.strip() for a in account.split(",")) if f]
    bad = [f for f in got if f not in religion_links.FACTORS]
    if bad:
        raise HTTPException(422, f"account must be among {', '.join(religion_links.FACTORS)}")
    return list(dict.fromkeys(got))


def _rel_known(i: str, what: str) -> str:
    from worldmodel_api.core import indicator_known

    if i in religion_links.MEASURES or i in religion_links.OUTCOMES or indicator_known(i):
        return i
    raise HTTPException(404, f"no {what} {i}")


@api.get("/religion/links/meta")
def religion_links_meta():
    """What the Links tab offers: religion measures, quick outcomes, factors to take into account, regions."""
    return religion_links.meta()


@api.get("/religion/links")
def religion_links_page(measure: str = "rel:muslim", outcome: str = "fighting_deaths_100k",
                        account: str | None = None, lo: int = Query(1990, ge=1900, le=2100),
                        hi: int = Query(2023, ge=1900, le=2100)):
    """One religion measure against one outcome, country by country (averages over lo-hi): the link
    plain, with each factor in `account` (comma list; default income, temp, region) held level and with
    all of them, and within countries over time; what each factor explains; the dots plain and left
    over; countries alike on the factors but far apart on the measure. Standardised slopes with 90%
    ranges from re-sampling countries."""
    return religion_links.page(rows, _rel_known(measure, "measure"), _rel_known(outcome, "outcome"),
                               _rel_factors(account), min(lo, hi), max(lo, hi))


@api.get("/religion/links/grid")
def religion_links_grid(account: str | None = None, lo: int = Query(1990, ge=1900, le=2100),
                        hi: int = Query(2023, ge=1900, le=2100), outcomes: str | None = None):
    """Every religion measure against every outcome in the short list (or the figures in `outcomes`,
    a comma list of up to 10): plain and after the factors."""
    outs = [_rel_known(o, "outcome") for o in dict.fromkeys(o.strip() for o in (outcomes or "").split(",") if o.strip())]
    if len(outs) > 10:
        raise HTTPException(422, "outcomes: at most 10")
    return religion_links.grid(rows, _rel_factors(account), min(lo, hi), max(lo, hi), outs or None)


def _scan_years(lo: int | None, hi: int | None) -> tuple[int, int]:
    dlo, dhi = religion_scan.default_years()
    lo, hi = lo or dlo, hi or dhi
    return min(lo, hi), max(lo, hi)


@api.get("/religion/scan")
def religion_scan_page(measure: str = "rel:none", account: str | None = None,
                       lo: int | None = Query(None, ge=1900, le=2100), hi: int | None = Query(None, ge=1900, le=2100)):
    """Lines up with: one religion measure against every switched-on figure that is a rate, share or
    per-person value, each country averaged over lo-hi (default the last ten years), plain and with the
    factors in `account` held level; graded, with a false discovery rate over the list, what each factor
    alone takes away, and a check without the country furthest out on the measure."""
    if measure not in religion_links.MEASURES:
        raise HTTPException(404, f"no religion measure {measure}")
    return religion_scan.scan(rows, measure, _rel_factors(account), *_scan_years(lo, hi))


@api.get("/religion/scan/figure")
def religion_scan_figure(indicator: str, account: str | None = None,
                         lo: int | None = Query(None, ge=1900, le=2100), hi: int | None = Query(None, ge=1900, le=2100)):
    """One figure against each religion measure (shares of the main groups, the religious mix, how
    important religion is, Pew's scores), plain and after the factors: the card on figure pages."""
    return religion_scan.figure(rows, _rel_known(indicator, "figure"), _rel_factors(account), *_scan_years(lo, hi))


@api.get("/religion/links/splits")
def religion_links_splits(measure: str = "rel:muslim", account: str | None = None,
                          lo: int = Query(1990, ge=1900, le=2100), hi: int = Query(2023, ge=1900, le=2100)):
    """For one measure, how much of the difference between countries in each short-list outcome
    religion, each factor, the factors together and nothing explain."""
    return religion_links.splits(rows, _rel_known(measure, "measure"), _rel_factors(account), min(lo, hi), max(lo, hi))


@api.get("/religion/conflicts")
def religion_conflicts():
    """Armed conflicts each year 1975-2015 and how many were over religious claims or between sides
    of different religions (RELAC), plus UCDP conflict ids with religious claims."""
    return {"years": religion_links.share_by_year(rows), "claims": religion_links.religious_claims(rows)}


@api.get("/entities/{entity_id}/religion-fighting")
def entity_religion_fighting(entity_id: str):
    """A country's years of armed conflict, the ones over religious claims, its religious mix over
    time and Pew's restrictions and hostilities scores."""
    return religion_links.religion_fighting(rows, entity_id)


@api.get("/entities/{entity_id}/religion")
def entity_religion(entity_id: str):
    """One country's religious mix over time from each source, including the percentages read
    from each CIA Factbook edition's Religions line (exploratory)."""
    return people.religion_country(rows, entity_id)


@api.get("/languages")
def languages_page(lang: str | None = None, top: int = Query(25, ge=1, le=200)):
    """The most spoken languages in the world (first and second language together, CLDR), where
    `lang` is spoken and official, each country's main language, and how many languages are
    spoken and endangered in each (Glottolog)."""
    return people.languages(rows, lang, top)


@api.get("/crises")
def crises_page(kind: list[str] = Query(None), start: int = Query(1800, ge=1500, le=2100), end: int | None = None,
                entity: list[str] = Query(None)):
    """Two centuries of financial crises (Reinhart and Rogoff): for each year the share of
    countries with data in each kind of crisis, and each country's crisis spells as a strip,
    most crisis years first (countries in `entity` first)."""
    bad = [k for k in kind or [] if k not in crises.KINDS]
    if bad:
        raise HTTPException(422, f"kind must be among {', '.join(crises.KINDS)}")
    return crises.crises(rows, kind, start, end, entity)


@api.get("/entities/{entity_id}/languages")
def entity_languages(entity_id: str):
    """One country's languages: share speaking each and official status (CLDR), counts and the
    endangered ones by name (Glottolog), and the latest Factbook line."""
    return people.languages_country(rows, entity_id)


# ----------------------------------------------------------------------------- laws and society
LAW_DOMAINS = ("laws", "crime")


@api.get("/laws")
def laws():
    """The rules and crime figures stored: one row per indicator, with how many countries and which years."""
    return rows("""SELECT i.indicator_id, i.name, i.description, i.unit, i.decimals, i.domain,
            count(DISTINCT s.entity_id) AS countries, min(year(s.period_start)) AS first, max(year(s.period_start)) AS last
        FROM indicators i JOIN series s ON s.indicator_id = i.indicator_id AND s.breakdown = '' AND s.variant = 'central'
          AND NOT s.is_aggregate
        WHERE i.domain IN (SELECT unnest(?)) GROUP BY ALL ORDER BY i.domain DESC, i.name""", [list(LAW_DOMAINS)])


@api.get("/laws/{indicator_id}")
def law_map(indicator_id: str, year: int | None = Query(None, description="Default: the latest year")):
    """One rule in one year for every country, with the year its current value began (since)."""
    ind = rows("SELECT indicator_id, name, description, unit, decimals FROM indicators WHERE indicator_id = ?", [indicator_id])
    if not ind:
        raise HTTPException(404, f"no indicator {indicator_id}")
    years = [r["y"] for r in rows("""SELECT DISTINCT year(period_start) AS y FROM series WHERE indicator_id = ?
        AND breakdown = '' AND variant = 'central' AND NOT is_aggregate ORDER BY 1""", [indicator_id])]
    if not years:
        return {"indicator": ind[0], "years": [], "year": None, "rows": []}
    if year not in years:
        year = max((y for y in years if y <= (year or years[-1])), default=years[-1])
    data = rows("""WITH s AS (SELECT entity_id, year(period_start) AS y, value FROM series WHERE indicator_id = ?
            AND breakdown = '' AND variant = 'central' AND NOT is_aggregate AND year(period_start) <= ?
            QUALIFY row_number() OVER (PARTITION BY entity_id, period_start ORDER BY source_id) = 1),
        cur AS (SELECT entity_id, value FROM s WHERE y = ?),
        changed AS (SELECT s.entity_id, max(s.y) AS last_other FROM s JOIN cur USING (entity_id) WHERE s.value <> cur.value GROUP BY 1)
        SELECT cur.entity_id, coalesce(e.short_name, cur.entity_id) AS name, cur.value,
            (SELECT min(y) FROM s WHERE s.entity_id = cur.entity_id AND s.y > coalesce(c.last_other, -9999)) AS since
        FROM cur LEFT JOIN changed c USING (entity_id) LEFT JOIN entities e USING (entity_id)
        ORDER BY cur.value DESC, name""", [indicator_id, year, year])
    return {"indicator": ind[0], "years": years, "year": year, "rows": data}


@api.get("/entities/{entity_id}/laws")
def entity_laws(entity_id: str):
    """The country's rules: the latest value of each, the year it began, and the changes over time."""
    data = rows("""WITH s AS (SELECT i.indicator_id, i.name, i.unit, i.decimals, i.domain, year(s.period_start) AS y, s.value, s.source_id
            FROM series s JOIN indicators i USING (indicator_id)
            WHERE s.entity_id = ? AND i.domain = 'laws' AND s.breakdown = '' AND s.variant = 'central'),
        latest AS (SELECT * FROM s QUALIFY row_number() OVER (PARTITION BY indicator_id ORDER BY y DESC) = 1),
        other AS (SELECT s.indicator_id, max(s.y) AS last_other FROM s JOIN latest l USING (indicator_id)
            WHERE s.value <> l.value GROUP BY 1)
        SELECT l.indicator_id, l.name, l.unit, l.decimals, l.y AS year, l.value, l.source_id,
            (SELECT min(y) FROM s WHERE s.indicator_id = l.indicator_id AND s.y > coalesce(o.last_other, -9999)) AS since,
            o.last_other IS NOT NULL AS changed
        FROM latest l LEFT JOIN other o USING (indicator_id) ORDER BY l.name""", [entity_id])
    changes = events(entities=entity_id, members=False, kinds="law", sources=None, start=None, end=None, min_size=None,
                     q=None, limit=2000)
    return {"entity": entity_id, "rules": data, "changes": changes}


# ----------------------------------------------------------------------------- topics
@api.get("/topics")
def topics():
    """Topic pages: each with its introduction and the indicators that are loaded, in order."""
    have = {f["indicator_id"] for f in _indicator_rows() if f.get("countries")}
    return [{**t, "indicators": [i for i in t["indicators"] if i in have],
             "missing": [i for i in t["indicators"] if i not in have]} for t in catalogue.topics()]


@api.get("/topics/{topic_id}")
def topic(topic_id: str):
    for t in topics():
        if t["id"] == topic_id:
            return t
    raise HTTPException(404, f"no topic {topic_id}")


@api.get("/indicators/{indicator_id}/ranking")
def indicator_ranking(indicator_id: str, year: int | None = None):
    """Every country's value in one year (by default the indicator's main year: the latest
    with good coverage), highest first, with its rank, the change over ten years, and the
    world value. For the indicator page."""
    meta = next((f for f in _indicator_rows() if f["indicator_id"] == indicator_id), None)
    if meta is None:
        raise HTTPException(404, f"no indicator {indicator_id}")
    y = year or meta.get("main_year") or meta.get("last_estimate_year")
    if y is None:
        return {"indicator": indicator_id, "year": None, "rows": [], "world": None}
    # Monthly and quarterly figures: each country's latest period in the year (one row per country,
    # so the map gets one value each), against the same period ten years before.
    data = rows("""WITH s AS (SELECT s.entity_id, e.short_name AS name, s.value, s.status, s.source_id, s.period_start
            FROM series s JOIN entities e ON e.entity_id = s.entity_id
            WHERE s.indicator_id = ? AND year(s.period_start) = ? AND s.breakdown = '' AND s.variant = 'central'
                AND s.source_id = (SELECT source_id FROM indicator_sources WHERE indicator_id = ? ORDER BY rank LIMIT 1)
                AND e.type IN ('country', 'world')
            QUALIFY row_number() OVER (PARTITION BY s.entity_id ORDER BY s.period_start DESC) = 1)
        SELECT s.entity_id, s.name, s.value, s.status, s.source_id,
            (SELECT p.value FROM series p WHERE p.entity_id = s.entity_id AND p.indicator_id = ?
                AND p.source_id = s.source_id AND p.breakdown = '' AND p.variant = 'central'
                AND year(p.period_start) = ? - 10 AND p.period_start <= s.period_start - INTERVAL 10 YEAR
                ORDER BY p.period_start DESC LIMIT 1) AS ten_years_before
        FROM s ORDER BY s.value DESC""", [indicator_id, y, indicator_id, indicator_id, y])
    world = next((r for r in data if r["entity_id"] == "world"), None)
    ranked = [r for r in data if r["entity_id"] != "world"]
    where = _ranking_continents()
    for i, r in enumerate(ranked):
        r["rank"] = i + 1
        r["continent"] = where.get(r["entity_id"])
    return {"indicator": indicator_id, "year": y, "rows": ranked, "world": world}


@api.get("/indicators/{indicator_id}/change")
def indicator_change(indicator_id: str, start: int | None = None, end: int | None = None,
                     among: str | None = None, min_people: float = 0, keep: str | None = None):
    """Each country's change in an indicator between two years (projections allowed), as a number
    and per cent, highest per cent first; plus the world and every group with both years. For each
    place the best-ranked source that has both years. `among` (comma-separated country or group ids)
    keeps only those countries and the current members of those groups; `min_people` drops countries
    with fewer people than that in the start year; countries in `keep` stay whatever their size.
    For the change bars on the indicator page."""
    meta = next((f for f in _indicator_rows() if f["indicator_id"] == indicator_id), None)
    if meta is None:
        raise HTTPException(404, f"no indicator {indicator_id}")
    last_est = meta.get("last_estimate_year") or meta.get("last_year")
    last = meta.get("last_year") or last_est
    if last is None:
        return {"indicator": indicator_id, "start": None, "end": None, "rows": [], "groups": [], "world": None, "years": []}
    start = start or (last_est if last and last_est and last > last_est else (last_est or last) - 10)
    end = end or (min(last, start + 25) if last > last_est else last)
    if start == end:
        raise HTTPException(422, "pick two different years")
    # Monthly and quarterly figures: the latest period in the end year against the same month or
    # quarter in the start year (else the start year's latest). Yearly figures when there are any.
    freqs = rows("""SELECT freq, count(*) AS n FROM series WHERE indicator_id = ? AND breakdown = '' AND variant = 'central'
        GROUP BY 1 ORDER BY (freq = 'A') DESC, n DESC""", [indicator_id])
    freq = freqs[0]["freq"] if freqs else "A"
    years = [r["y"] for r in rows("""SELECT DISTINCT year(s.period_start) AS y FROM series s
        JOIN entities e ON e.entity_id = s.entity_id AND e.type = 'country'
        WHERE s.indicator_id = ? AND s.freq = ? AND s.breakdown = '' AND s.variant = 'central' ORDER BY 1""", [indicator_id, freq])]
    data = rows("""WITH s AS (SELECT entity_id, source_id, period_start, value, status FROM series
            WHERE indicator_id = ? AND freq = ? AND breakdown = '' AND variant = 'central'),
        b AS (SELECT * FROM s WHERE year(period_start) = ?
            QUALIFY row_number() OVER (PARTITION BY entity_id, source_id ORDER BY period_start DESC) = 1),
        a AS (SELECT * FROM s WHERE year(period_start) = ?)
        SELECT b.entity_id, coalesce(e.short_name, e.name) AS name, e.type, a.value AS a, b.value AS b,
            b.status AS status, b.source_id, strftime(a.period_start, '%Y-%m') AS from_period, strftime(b.period_start, '%Y-%m') AS to_period
        FROM b JOIN a ON a.entity_id = b.entity_id AND a.source_id = b.source_id
        JOIN entities e ON e.entity_id = b.entity_id
        JOIN indicator_sources i ON i.indicator_id = ? AND i.source_id = b.source_id
        WHERE e.type NOT IN ('subnational', 'historical_country')
        QUALIFY row_number() OVER (PARTITION BY b.entity_id ORDER BY i.rank,
            (month(a.period_start) = month(b.period_start)) DESC, a.period_start DESC) = 1""",
                [indicator_id, freq, end, start, indicator_id])
    size_ok = set(split(keep)) if keep else None
    keep: set[str] | None = None
    if among:
        ids = split(among)
        keep = set(ids) | {r["m"] for r in rows(f"""SELECT member_id AS m FROM memberships WHERE valid_to IS NULL
                AND group_id IN ({",".join("?" * len(ids))})""", ids)}
    if min_people > 0:
        big = {r["e"] for r in rows("""SELECT entity_id AS e FROM series WHERE indicator_id = 'pop_total' AND variant = 'central'
                AND breakdown = '' AND year(period_start) = ? GROUP BY 1 HAVING max(value) >= ?""", [start, min_people])}
        big |= size_ok or set()
        keep = big if keep is None else keep & big
    where = _ranking_continents()
    out, groups, world = [], [], None
    for r in data:
        a, b = r.pop("a"), r.pop("b")
        r.update({"from": a, "to": b, "change": b - a, "pct": (b / a - 1) * 100 if a else None,
                  "projected": r["status"] == "P"})
        if r["type"] == "world":
            world = r
        elif r["type"] == "country":
            if keep is None or r["entity_id"] in keep:
                r["continent"] = where.get(r["entity_id"])
                out.append(r)
        else:
            groups.append(r)
    key = lambda r: (r["pct"] is None, -(r["pct"] or 0), -r["change"])  # noqa: E731
    out.sort(key=key)
    groups.sort(key=key)
    return {"indicator": indicator_id, "start": start, "end": end, "last_estimate_year": last_est, "last_year": last,
            "freq": freq, "years": years, "suggest": None if data else _change_suggest(indicator_id, freq, years, start, end),
            "rows": out, "groups": groups, "world": world,
            "growing": sum(1 for r in out if r["change"] > 0), "shrinking": sum(1 for r in out if r["change"] < 0)}


def _change_suggest(indicator_id: str, freq: str, years: list[int], start: int, end: int) -> dict | None:
    """When no country has figures in both years asked for: the nearest pair that has some, keeping
    the gap between them where it can (else the widest pair), with how many countries share it."""
    if len(years) < 2:
        return None
    per = {r["y"]: set(r["ids"]) for r in rows("""SELECT year(period_start) AS y, list(DISTINCT entity_id) AS ids FROM series
        WHERE indicator_id = ? AND freq = ? AND breakdown = '' AND variant = 'central' GROUP BY 1""", [indicator_id, freq])}
    best = None
    for a in years:
        for b in years:
            if (b - a) * (end - start) <= 0:
                continue
            n = len(per.get(a, set()) & per.get(b, set()))
            if n == 0:
                continue
            cost = abs(a - start) + abs(b - end)
            if best is None or (cost, -n) < (best[0], -best[3]):
                best = (cost, a, b, n)
    return {"start": best[1], "end": best[2], "countries": best[3]} if best else None


def _ranking_continents() -> dict[str, str]:
    """Each country's continent for the value-band and share-of-world pictures, with the
    Americas split into North America (with Central America and the Caribbean) and South America."""
    out: dict[str, str] = {}
    for r in rows("""SELECT m.member_id, g.entity_id AS gid, g.short_name AS name FROM memberships m
            JOIN entities g ON g.entity_id = m.group_id
            WHERE m.valid_to IS NULL AND (g.type = 'continent' OR g.entity_id = 'south-america')"""):
        if r["gid"] == "south-america":
            out[r["member_id"]] = "South America"
        elif r["gid"] == "americas":
            out.setdefault(r["member_id"], "North America")
        else:
            out.setdefault(r["member_id"], r["name"])
    return out


# ----------------------------------------------------------------------------- countries like this one, synthetic comparison
def _country_names() -> dict[str, str]:
    return {r["entity_id"]: r["name"] for r in rows("SELECT entity_id, coalesce(short_name, name) AS name FROM entities")}


def _alike_indicators(preset: str | None, indicators: str | None) -> list[str]:
    from worldmodel_api import similar
    ids = split(indicators)
    if ids:
        return ids[:30]
    key = preset or "everything"
    if key not in similar.PRESETS:
        raise HTTPException(422, f"preset must be one of {', '.join(similar.PRESETS)}")
    return similar.PRESETS[key][1]


@api.get("/peers/{entity_id}")
def peers_view(entity_id: str, group: str | None = None, measures: str | None = None, countries: str | None = None):
    """How a country ranks among a group (neighbours, like, a group's id, world, or custom with `countries`): for each
    measure the best, this country with its rank, the group's middle and the worst. `measures` is comma-separated
    indicator ids, each optionally :higher or :lower (which way is better); default a quality-of-life set."""
    from worldmodel_api import peers, similar
    groups = peers.groups_of(rows, entity_id)
    if group is None:  # a club it belongs to, else its part of the world if that has a few countries, else neighbours
        sizes = {g["id"]: g.get("n", 0) for g in groups}
        group = next((g for g in ("oecd", "eu", "asean") if g in sizes), None) or next(
            (g["id"] for g in groups if g["type"] == "subregion" and sizes[g["id"]] >= 5), "neighbours")
    wanted = []
    for m in split(measures) or [m for m, _ in peers.MEASURES]:
        ind, _, way = m.partition(":")
        way = way or peers.BETTER.get(ind) or (userdata.settings().get("discover_better") or {}).get(ind) or "higher"
        wanted.append((ind, "lower" if way == "lower" else "higher"))

    def like() -> list[str]:
        got = similar.like(rows, _country_names(), entity_id, similar.PRESETS["everything"][1], date.today().year - 2, 15)
        return [r["entity_id"] for r in got.get("nearest", [])]

    ids = peers.members(rows, entity_id, group, like, split(countries))
    if group != "custom":  # specks such as Christmas Island or Heard Island crowd out real neighbours
        big = {r["e"] for r in rows("""SELECT entity_id AS e FROM series WHERE indicator_id = 'pop_total' AND variant = 'central'
                   AND breakdown = '' GROUP BY 1 HAVING max(value) >= ?""", [peers.MIN_PEOPLE])}
        ids = [c for c in ids if c == entity_id or c in big] if big else ids
    names = {r["e"]: r["n"] for r in rows("SELECT entity_id AS e, coalesce(short_name, name) AS n FROM entities")}
    near = {}
    if group == "neighbours":
        all_c = frozenset(ids)
        near = dict(peers.neighbours(entity_id, all_c))
    return {"entity_id": entity_id, "name": names.get(entity_id, entity_id), "group": group, "groups": groups,
            "members": [{"entity_id": c, "name": names.get(c, c), "km": near.get(c)} for c in ids if c != entity_id],
            "rows": peers.rank(rows, entity_id, ids, wanted),
            "default_measures": [{"indicator_id": m, "better": b} for m, b in peers.MEASURES]}


@api.get("/scorecard")
def scorecard_view(countries: str | None = None):
    """Life in the countries picked (comma-separated entity ids, up to 12; default the six biggest economies):
    the Scorecard's measures in groups, each country's latest figure, its rank among them, the best starred,
    and how many measures each country is best at. Measures with no figures loaded are listed under `missing`
    with the source to refresh or file to save."""
    from worldmodel_api import scorecard
    card = catalogue.scorecard()
    names = {r["e"]: r["n"] for r in rows("SELECT entity_id AS e, coalesce(short_name, name) AS n FROM entities")}
    lower = {k.lower(): k for k in names}
    ids = [c for c in dict.fromkeys(lower.get(x.lower()) for x in split(countries)) if c][:12]
    if not ids:
        ids = [c for c in card.get("default_countries") or [] if c in names]
    return scorecard.build(rows, card, ids, names)


@api.get("/alike/presets")
def alike_presets():
    """The ready-made indicator sets for countries like this one."""
    from worldmodel_api import similar
    return [{"id": k, "name": n, "indicators": ids} for k, (n, ids) in similar.PRESETS.items()]


@api.get("/alike")
def alike(entity: str, preset: str | None = None, indicators: str | None = None, year: int | None = None,
          n: int = Query(10, ge=1, le=40), decades: bool = False):
    """The countries most like this one in a year, on the indicators of a preset (or the ones given):
    each indicator on one scale across countries (logged when it spans more than a hundredfold), then the
    average distance over the indicators both have. With `decades`, the five nearest every ten years."""
    from worldmodel_api import similar
    ids = _alike_indicators(preset, indicators)
    year = year or date.today().year - 2
    names = _country_names()
    out = similar.like(rows, names, entity, ids, year, n)
    out["indicator_names"] = {r["indicator_id"]: r["name"] for r in
                              rows("SELECT indicator_id, name FROM indicators WHERE indicator_id IN (SELECT unnest(?))", [ids])}
    if decades:
        out["decades"] = similar.like_by_decade(rows, names, entity, ids, list(range(1960, year + 1, 10)))
    return out


@api.get("/alike/move")
def alike_move(indicator: str = "gdp_growth", start: int = Query(1990, ge=1800), end: int | None = None,
               groups: int = Query(6, ge=2, le=12)):
    """Groups of countries whose yearly changes in one indicator go up and down together."""
    from worldmodel_api import similar
    end = end or date.today().year - 1
    if end - start < 12:
        raise HTTPException(422, "choose at least 12 years")
    return similar.move_alike(rows, _country_names(), indicator, start, end, groups)


@api.get("/synthetic")
def synthetic_view(entity: str, indicator: str, year: int, pool: str | None = None, start: int | None = None,
                   end: int | None = None, placebos: bool = True):
    """Synthetic comparison: the mix of other countries that tracked this one best before the event year,
    the gap after it, and placebo runs on the pool countries to say whether that gap is unusual."""
    from worldmodel_api import similar
    out = similar.synthetic(rows, _country_names(), entity, indicator, year, split(pool) or None, start, end, placebos)
    if "error" in out:
        raise HTTPException(422, out["error"])
    return out


# ----------------------------------------------------------------------------- Economy now and the World grid
@api.get("/economy/now")
def economy_now(entity: str):
    """A country's latest economic figures in groups (GDP, labour, prices, money, trade, currency, government,
    business, consumer, housing): each with its period, the one before, the change, a year before, the last
    24 points and the next release date. Monthly sources first; yearly ones fill in."""
    from worldmodel_api import economy
    if not rows("SELECT 1 FROM entities WHERE entity_id = ?", [entity]):
        raise HTTPException(404, f"no entity {entity}")
    return economy.now(rows, entity)


@api.get("/economy/grid")
def economy_grid(set: str | None = Query(None, description="A set from economy_now.yaml, e.g. 'G20 and key'"),
                 countries: str | None = Query(None, description="Comma-separated entity ids, in place of a set"),
                 figures: str | None = Query(None, description="Comma-separated figure ids (columns); default the grid ones")):
    """Every country of a set against the chosen figures: each cell the latest value with its period."""
    from worldmodel_api import economy
    return economy.grid(rows, set, split(countries) or None, split(figures) or None)


# ----------------------------------------------------------------------------- Markets, Currencies, commodity links
@api.get("/economy/world")
def economy_world():
    """The Economy hub's World now page: headline tiles, the latest figures out for the key countries,
    central bank moves in the last six months and what is coming up."""
    from worldmodel_api import econ_hub
    return econ_hub.world(rows)


@api.get("/economy/country/{entity_id}")
def economy_country(entity_id: str):
    """A full economy page for one country: the Economy now groups with findings, ranks among peers and links."""
    from worldmodel_api import econ_hub
    if not rows("SELECT 1 FROM entities WHERE entity_id = ?", [entity_id]):
        raise HTTPException(404, f"no entity {entity_id}")
    return econ_hub.country(rows, entity_id)


@api.get("/economy/board/{figure}")
def economy_board(figure: str, set: str | None = Query(None, description="A set from economy_now.yaml"),
                  periods: int = Query(24, ge=4, le=120), line: float | None = Query(None, description="The line for 'share above'")):
    """One figure for every country of a set: last periods, share above a line over time, biggest moves on a year."""
    from worldmodel_api import econ_hub
    out = econ_hub.board(rows, figure, set, periods, line)
    if out is None:
        raise HTTPException(404, f"no figure {figure} in economy_now.yaml")
    return out


@api.get("/economy/central-banks")
def economy_central_banks():
    """Every central bank's policy rate (BIS monthly): last move, change on a year, real rate, next decision,
    and how many banks cut or raised in each month of the last ten years."""
    from worldmodel_api import econ_trackers
    return econ_trackers.central_banks(rows)


@api.get("/economy/cycles")
def economy_cycles():
    """The OECD leading indicator clock (expansion, slowdown, contraction, recovery) and yield curves."""
    from worldmodel_api import econ_trackers
    return econ_trackers.cycles(rows)


@api.get("/economy/revisions/{entity_id}")
def economy_revisions(entity_id: str):
    """A country's GDP, inflation and jobs figures as first published against today's, from the stored vintages."""
    from worldmodel_api import econ_trackers
    return econ_trackers.revisions(rows, entity_id)


@api.get("/economy/markets")
def economy_markets():
    """The Markets tab: bond yields, currencies, share prices and main commodities, each with its latest
    level, the change on the week, month and year, and a one-year line. Daily where a free daily source has it."""
    from worldmodel_api import econ_links
    return econ_links.markets(rows)


@api.get("/economy/currencies")
def economy_currencies(base: str = Query("NZD", description="The currency everything is priced in")):
    """Every currency priced in the base: day, month and year changes, the BIS real trade-weighted index, cheap
    or dear against its ten-year average, the policy-rate gap and the commodity its country sells that it has
    followed most closely."""
    from worldmodel_api import econ_links
    return econ_links.currencies(rows, base.upper(), key=_build_id())


@api.get("/economy/links/{entity_id}")
def economy_links(entity_id: str):
    """A country's own commodity export and import price indexes (BACI weights times Pink Sheet prices; ANZ's index for
    New Zealand), in US dollars and its own money, its commodity terms of trade, and its currency against the
    commodity it is tied to."""
    from worldmodel_api import econ_links
    if not rows("SELECT 1 FROM entities WHERE entity_id = ?", [entity_id]):
        raise HTTPException(404, f"no entity {entity_id}")
    return econ_links.links(rows, entity_id, _build_id())


@api.get("/economy/matters/{price_id}")
def economy_matters(price_id: str):
    """Who a commodity price matters to: the biggest sellers, its share of their exports and GDP, their
    currency's change on the year and their growth now."""
    from worldmodel_api import econ_links
    out = econ_links.matters(rows, price_id)
    if out is None:
        raise HTTPException(404, f"no trade found for {price_id}")
    return out


@api.get("/marketmonitor/symbols")
def marketmonitor_symbols():
    """The market symbols matched to the app's figures (market_symbols.yaml). Currency pairs such as NZDUSD=X
    work without being listed."""
    from worldmodel_api import marketmonitor
    return {"symbols": marketmonitor.symbols()}


@api.get("/marketmonitor/symbol/{symbol}")
def marketmonitor_symbol(symbol: str, days: int = Query(366, ge=7, le=3660, description="How far back the points go")):
    """What the app knows about one market symbol (Yahoo style: NZDUSD=X, ^GSPC, GC=F, BTC-USD, bank:RBNZ,
    data:NZ-CPI): the figure with its month and year change and points, related country figures, who a
    commodity matters to, the app's 30-day range with how often such ranges held, and the next releases."""
    from worldmodel_api import marketmonitor
    out = marketmonitor.symbol(rows, symbol, days=days)
    if out is None:
        raise HTTPException(404, f"{symbol} is not matched to any figure (add it to market_symbols.yaml)")
    return out


@api.get("/economy/alerts")
def economy_alerts():
    """The figures you asked to hear about, and those with a new period this week."""
    from worldmodel_api import econ_links
    return {"alerts": econ_links.alerts(), "news": econ_links.alert_news(rows)}


@api.post("/economy/alerts")
def economy_alert_set(body: dict = Body(...)):
    """Switch an alert on or off: {entity, figure, on}. Switching it on remembers the latest period, so the
    alert tells you about the next one."""
    from worldmodel_api import economy, econ_links
    entity, figure = str(body.get("entity") or ""), str(body.get("figure") or "")
    fig = next((f for f in economy.figures() if f["id"] == figure), None)
    if not entity or not fig:
        raise HTTPException(400, "entity and a figure id from economy_now.yaml are needed")
    period = None
    if body.get("on"):
        from datetime import date as _d
        pts = economy._points(rows, fig["use"], [entity], _d.today())
        got = economy._pick(fig, pts, entity, _d.today())
        period = got[1][-1]["p"] if got else None
    return {"alerts": econ_links.set_alert(entity, figure, bool(body.get("on")), period)}
