"""Long history: empires, rulers, the world in a year, big cycles."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from typing import Literal
from urllib.parse import unquote

from fastapi import Body, HTTPException, Query
from fastapi.responses import Response

from worldmodel_contract import catalogue
from worldmodel_api import cycles, episodes, history_here, inventions, longhistory, ohm, past_peoples, userdata, weapons, wiki
from worldmodel_api.core import _build_id, _has_cities, _has_table, _lh, api, rows, split
from worldmodel_api.routes.basics import _with_image_urls


# ----------------------------------------------------------------------------- Long history




def _lh_has(name: str) -> bool:
    return _has_table(name)


def _lh_power(power_id: str) -> None:
    if power_id not in catalogue.history_powers():
        raise HTTPException(404, f"no power {power_id}")


@api.get("/long")
def long_overview():
    """The Long history page's set-up: powers with their span and peak, China's dynasties, regions,
    series, the eight factors, the cycle's stages, voyages, and how much is loaded."""
    return _lh(("overview",), lambda: longhistory.overview(rows, _lh_has))


@api.get("/long/sizes")
def long_sizes(powers: str | None = None):
    """Land area over time for powers (comma-separated ids; default all), as steps."""
    ids = split(powers) or list(catalogue.history_powers())
    if not _lh_has("polities"):
        return []
    return _lh(("sizes", tuple(ids)), lambda: longhistory.sizes(rows, ids))


@api.get("/long/power/{power_id}")
def long_power(power_id: str):
    """One power's card: its shapes over time (frames), size, peak, events in its area and
    lifetime, voyages it sponsored and its best-known rulers."""
    _lh_power(power_id)
    min_links = int(userdata.settings().get("history_event_min_links", 5))
    idx = _lh_rulers() if _lh_has("history_rulers") else None
    return _lh(("power", power_id, min_links), lambda: longhistory.power_card(rows, power_id, _lh_has, min_links, idx))


@api.get("/long/shape/{key:path}")
def long_shape(key: str):
    """One state's borders for one stretch of years, as a GeoJSON feature."""
    f = longhistory.shape(rows, key) if _lh_has("polities") else None
    if f is None:
        raise HTTPException(404, f"no shape {key}")
    return Response(json.dumps(f, separators=(",", ":")), media_type="application/json",
                    headers={"Cache-Control": "max-age=86400"})


@api.get("/long/power/{power_id}/expansion")
def long_expansion(power_id: str, most: int = Query(24, ge=2, le=60)):
    """A power's shapes over its life, oldest on top, for the expansion view."""
    _lh_power(power_id)
    if not _lh_has("polities"):
        return {"type": "FeatureCollection", "features": []}
    return _lh(("expansion", power_id, most), lambda: longhistory.expansion(rows, power_id, most))


@api.get("/long/world")
def long_world(year: int = Query(..., ge=longhistory.FIRST_YEAR, le=longhistory.LAST_YEAR), geometry: bool = True):
    """Every state alive in a year, named by the empire it belonged to (the World in year map).
    geometry=false gives the properties only; get the shapes with POST /long/shapes."""
    if not _lh_has("polities"):
        return {"type": "FeatureCollection", "features": [], "year": year}
    idx = _lh_rulers() if _lh_has("history_rulers") else None
    nations = userdata.settings().get("history_map_nations", True) is not False
    data = json.dumps(longhistory.world(rows, year, geometry, idx, nations), separators=(",", ":"))
    return Response(data, media_type="application/json")


@api.post("/long/shapes")
def long_shapes(keys: list[str] = Body(..., embed=True)):
    """Borders for several states at once, by key (at most 2,000)."""
    if not _lh_has("polities"):
        return {}
    return Response(json.dumps(longhistory.shapes(rows, keys[:2000]), separators=(",", ":")), media_type="application/json")


@api.get("/long/weapons")
def long_weapons():
    """Weapons through time: levels, lanes, weapons with first known use and spread (and how many
    of Seshat's coded states had each), turning-point battles, nuclear states and the Aotearoa section."""
    return _lh(("weapons",), lambda: weapons.overview(rows))


@api.get("/long/weapons/levels")
def long_weapon_levels(year: int = Query(..., ge=longhistory.FIRST_YEAR, le=longhistory.LAST_YEAR)):
    """Each state alive in a year with its weapons level (1 stone and wood to 8 nuclear), from Seshat
    where it is coded, else estimated from its region's dates."""
    k = (_build_id(), year)  # its own store: Play asks for many years, which would push other answers out of _lh's
    if k not in _weapon_levels:
        if len(_weapon_levels) > 400:
            _weapon_levels.clear()
        _weapon_levels[k] = weapons.levels(rows, year)
    return _weapon_levels[k]


_weapon_levels: dict[tuple, dict] = {}


@api.get("/long/weapons/forts")
def long_weapon_forts():
    """Castles, forts and star forts in the castles layer by the century they were built."""
    return _lh(("weapon_forts",), lambda: weapons.forts(rows))


@api.get("/long/here")
def long_here(bbox: str, year: int = Query(..., ge=longhistory.FIRST_YEAR, le=longhistory.LAST_YEAR),
              window: int = Query(25, ge=1, le=500), kind: str | None = None):
    """History here, for the main map's history mode: the era, states and rulers, weapons, castles and
    forts standing, places still there to visit, faith, people and events for the map's view (bbox
    west,south,east,north) in a year, with events from `window` years either side (kinds in `kind`)."""
    try:
        w, s_, e, n = (float(x) for x in bbox.split(","))
    except ValueError:
        raise HTTPException(422, "bbox is west,south,east,north")
    st = userdata.settings()
    links = int(st.get("history_event_min_links", 5))
    place_links = int(st.get("historic_min_links", 3))
    box = tuple(round(v, 1) for v in (w, s_, e, n))
    kinds = split(kind) or None

    def make():
        idx = _lh_rulers() if _lh_has("history_rulers") and _lh_has("polities") else None
        levels = long_weapon_levels(year)["levels"] if _lh_has("polities") else None
        return history_here.here(rows, _lh_has, *box, year, window, kinds, links, idx, levels, place_links)
    return _lh(("here", box, year, window, tuple(kinds or ()), links, place_links), make)


@api.get("/long/ohm/coverage")
def long_ohm_coverage(step: int = Query(10, ge=5, le=100)):
    """How many countries OpenHistoricalMap and Cliopatria each have alive every `step` years
    (1 July), for the history year bar's coverage strip."""
    return _lh(("ohm_coverage", step), lambda: ohm.coverage(rows, _lh_has, step))


@api.get("/long/ohm/state/{osm_id}")
def long_ohm_state(osm_id: int):
    """One OpenHistoricalMap state (a boundary relation): names, exact dates, kind, Wikidata and
    Wikipedia, what began and ended it, the versions just before and after, and the matching
    Cliopatria state."""
    s = _lh(("ohm_state", osm_id), lambda: ohm.state(rows, _lh_has, osm_id))
    if s is None:
        raise HTTPException(404, f"no OpenHistoricalMap state {osm_id}")
    return s


@api.get("/long/ruled")
def long_ruled(step: int = Query(10, ge=5, le=100)):
    """For each region, who held the most land there, period by period."""
    if not _lh_has("polities"):
        return {"step": step, "regions": []}
    return _lh(("ruled", step), lambda: longhistory.ruled(rows, step))


@api.get("/long/series")
def long_series(entities: str = "world", series: str = "population", start: int | None = None, end: int | None = None):
    """Figures over centuries (history.yaml series) for entities, with source and unit."""
    if not _lh_has("long_series"):
        return []
    return longhistory.series(rows, split(entities), split(series), start, end)


@api.get("/long/regions")
def long_regions():
    """People in each of the eight regions (and the Pacific) over time."""
    if not _lh_has("long_series"):
        return []
    return _lh(("regions",), lambda: longhistory.regional_population(rows))


@api.get("/long/events")
def long_events(start: int | None = None, end: int | None = None, kind: str | None = None, min_links: int | None = None,
                region: str | None = None, entity: str | None = None, bbox: str | None = None,
                limit: int = Query(400, ge=1, le=5000)):
    """Events far back: wars, battles, epidemics, famines, treaties, earthquakes, eruptions,
    tsunamis, and things begun: famous buildings, cities founded, religions, writing and
    languages. min_links defaults to the setting (Wikipedias with an article)."""
    links = min_links if min_links is not None else int(userdata.settings().get("history_event_min_links", 5))
    box = None
    if bbox:
        try:
            w, s_, e, n = (float(x) for x in bbox.split(","))
            box = (w, s_, e, n)
        except ValueError:
            raise HTTPException(422, "bbox is west,south,east,north")
    return longhistory.events(rows, start, end, split(kind), links, box, region, entity, limit,
                              has_table=_lh_has("history_events"))


def _lh_rulers() -> dict:
    return _lh(("ruler_index",), lambda: longhistory.ruler_index(rows, _lh_has))


@api.get("/long/rulers")
def long_rulers(year: int = Query(..., ge=longhistory.FIRST_YEAR, le=longhistory.LAST_YEAR), most: int = Query(6, ge=1, le=30),
                states: str | None = None):
    """The rulers of the biggest states alive in a year (and of any states named), from
    Wikidata, for the strip under the World-in-year map."""
    if not _lh_has("polities") or not _lh_has("history_rulers"):
        return []
    return longhistory.rulers_in(rows, _lh_rulers(), year, most, split(states))


@api.get("/long/voyages")
def long_voyages(power: str | None = None):
    """Voyages of exploration as dated stops (rough: straight lines between them)."""
    return longhistory.voyages(power)


@api.get("/long/peoples")
def long_peoples(year: int = Query(..., ge=longhistory.FIRST_YEAR, le=longhistory.LAST_YEAR)):
    """Peoples and cultures to draw in a year, where no state's borders are recorded (or, faint, under
    a colony): key, name, kind (people, culture or broad) and faint. Shapes with POST /long/peoples/shapes."""
    if not _lh_has("geo_features") or not _lh_has("polities"):
        return {"year": year, "loaded": False, "peoples": []}
    nations = userdata.settings().get("history_map_nations", True) is not False
    k = (_build_id(), year, nations)  # its own store, like the weapon levels: Play asks for many years
    if k not in _peoples_years:
        if len(_peoples_years) > 400:
            _peoples_years.clear()
        _peoples_years[k] = past_peoples.in_year(rows, str(_build_id()), year, nations)
    return _peoples_years[k]


_peoples_years: dict[tuple, dict] = {}


@api.post("/long/peoples/shapes")
def long_people_shapes(keys: list[str] = Body(..., embed=True)):
    """Areas of several peoples at once, by key (at most 2,000)."""
    if not _lh_has("geo_features"):
        return {}
    return Response(json.dumps(past_peoples.shapes(rows, keys[:2000]), separators=(",", ":")), media_type="application/json")


@api.get("/long/trade-routes")
def long_trade_routes():
    """Old trade routes (trade_routes.yaml) with the years each was in use, and whether the real Roman
    roads (geo layer roman_roads) are loaded."""
    roads = bool(_lh_has("geo_features") and rows("SELECT 1 FROM geo_features WHERE layer_id = 'roman_roads' LIMIT 1", []))
    return {"routes": catalogue.trade_routes(), "loaded": {"roman_roads": roads}}


@api.get("/long/campaigns")
def long_campaigns():
    """Past wars told step by step (campaigns.yaml): sides, the states on each, moves, battles, front lines."""
    return catalogue.campaigns()


@api.get("/long/campaigns/{war_id}/lands")
def long_campaign_lands(war_id: str):
    """For wars drawn by their front line (Korea, Waikato): the land each side held at each step, else nulls."""
    war = next((w for w in catalogue.campaigns() if w["id"] == war_id), None)
    if war is None:
        raise HTTPException(404, f"no war {war_id}")
    if not _lh_has("polities"):
        return [None] * len(war["steps"])
    return _lh(("campaign_lands", war_id), lambda: past_peoples.split_lands(rows, war))


@api.get("/long/thenandnow")
def long_then_and_now(measure: Literal["output", "people", "land"] = "output", powers: str | None = None):
    """Each power's share of the world over time (output, people or land), with its peak."""
    ids = split(powers) or [p["id"] for p in catalogue.history()["powers"]]
    table = "polities" if measure == "land" else "long_series"
    if not _lh_has(table):
        return {"measure": measure, "name": longhistory.MEASURES[measure], "lines": [], "note": None}
    return _lh(("thenandnow", measure, tuple(ids)), lambda: longhistory.then_and_now(rows, measure, ids))


@api.get("/long/factors")
def long_factors(start: int = Query(1500, ge=-500, le=2000), step: int = Query(10, ge=1, le=50)):
    """The eight factors, rebuilt from free data, and their index."""
    if not _lh_has("long_series"):
        return {"countries": [], "years": [], "factors": [], "index": [], "note": None}
    return _lh(("factors", start, step), lambda: longhistory.factors(rows, start, step))


@api.get("/long/cycle")
def long_cycle(entities: str | None = None):
    """Where countries might be in the big cycle's six stages, with the reasons."""
    ids = split(entities) or catalogue.history()["cycle"]["countries"]
    return {"stages": catalogue.history()["cycle"]["stages"], "countries": longhistory.cycle(rows, ids, date.today().year)}


@api.get("/long/arcs")
def long_arcs(start: int = Query(1500, ge=1000, le=1900)):
    """Big cycles: each power's eight-factor index split into rise, top and decline, with crises and big wars."""
    if not _lh_has("long_series"):
        return {"lines": [], "note": None, "how": None}
    return _lh(("arcs", start), lambda: cycles.arcs(rows, start))


@api.get("/long/stages")
def long_stages(entities: str | None = None, start: int = Query(1950, ge=1900, le=2020)):
    """Big cycles: the cycle's stage decade by decade, by the same rules as today's placing."""
    ids = split(entities) or catalogue.history()["cycle"]["countries"]
    return _lh(("stages", tuple(ids), start), lambda: cycles.stages_over_time(rows, ids, start, date.today().year))


@api.get("/cycles/debt/{entity_id}")
def cycles_debt(entity_id: str):
    """The long-term debt cycle for one country: government debt since 1800, crises, wars, real rates."""
    return cycles.debt_cycle(rows, entity_id, date.today().year)


@api.get("/cycles/clock")
def cycles_clock(entities: str | None = None):
    """The short-term debt cycle clock: each country's phase from its latest figures, with the reasons."""
    ids = split(entities) or list(episodes.KEY)
    return cycles.clock(rows, ids, date.today().year)


@api.get("/cycles/short/{entity_id}")
def cycles_short(entity_id: str, start: int = Query(1960, ge=1900, le=2020)):
    """The short-term debt cycle over time: growth, private credit, the central bank rate and recessions."""
    return cycles.short_cycle(rows, entity_id, start, date.today().year)


@api.get("/episodes")
def episodes_list():
    """The typed-in big episodes, newest first, with how far output fell in the worst-hit country."""
    return _lh(("episodes",), lambda: episodes.listing(rows, date.today().year))


@api.get("/inventions")
def inventions_list():
    """Inventions over time: the typed-in list with categories, the series their cards chart, and
    extra inventions from Wikidata."""
    return _lh(("inventions",), lambda: inventions.listing(rows))


@api.get("/inventions/along")
def inventions_along(series: str, entities: str | None = None, categories: str | None = None):
    """One series (an indicator id or long:<id>) with the typed-in inventions along it."""
    return inventions.along(rows, series, split(entities) or None, split(categories) or None)


@api.get("/inventions/future")
def inventions_future():
    """Expected inventions: year ranges from named sources, what might follow, and matching
    crowd forecasts where they are loaded."""
    year = date.today().year
    return _lh(("inventions_future", year), lambda: inventions.future_listing(rows, year, _crowd_pool()))


def _crowd_pool() -> list[dict]:
    """The open crowd questions the expected inventions match: crowd tables only change with a build."""
    return _lh(("inventions_crowd",), lambda: inventions.crowd_pool(rows))


@api.get("/inventions/future/{future_id}")
def invention_future_card(future_id: str, entities: str | None = None):
    """One expected invention: its range and sources, what it might lead to, the crowd's view
    and today's figures for the things it might change."""
    got = inventions.future_card(rows, future_id, date.today().year, split(entities) or None, _crowd_pool())
    if got is None:
        raise HTTPException(404, f"no expected invention {future_id}")
    return got


@api.get("/inventions/{invention_id}")
def invention_card(invention_id: str, entities: str | None = None):
    """One invention: what, when and where, how it spread and the changes seen around it."""
    got = inventions.card(rows, invention_id, split(entities) or None)
    if got is None:
        raise HTTPException(404, f"no invention {invention_id}")
    return got


@api.get("/episodes/found")
def episodes_found(entity: str | None = None, kinds: str | None = None, limit: int = Query(600, ge=1, le=5000)):
    """Recessions, booms, inflation spikes, debt surges and crises the app finds in the data, and the years
    when many countries were hit together."""
    if not _has_table("events"):
        return {"events": [], "waves": [], "note": "No events loaded yet (run .\\refresh.bat)."}
    return episodes.found(rows, entity, split(kinds), limit)


@api.get("/episodes/{episode_id}")
def episode_page(episode_id: str):
    """One episode: timeline, charts, who was hit, before/during/after, and does today look like it."""
    got = _lh(("episode", episode_id), lambda: episodes.page(rows, episode_id, date.today().year))
    if got is None:
        raise HTTPException(404, f"no episode {episode_id}")
    return got


@api.get("/long/wikipedia/{power_id}")
def long_wikipedia(power_id: str, fetch: bool = True):
    """The Wikipedia introduction for an empire, dynasty or voyage (its own daily limit in Settings)."""
    p = catalogue.history_powers().get(power_id)
    v = next((v for v in catalogue.history()["voyages"] if v["id"] == power_id), None)
    if p is None and v is None:
        raise HTTPException(404, f"no power or voyage {power_id}")
    item = p or v
    target = {"name": item["name"], "type": "empire", "article": item.get("wikipedia") or item["name"]}
    res = wiki.page(f"long_{power_id}", target, fetch, kind="empires")
    return {**res, "page": _with_image_urls(res["page"])}


@api.get("/long/event-wikipedia")
def long_event_wikipedia(url: str, fetch: bool = True):
    """The Wikipedia introduction for an event or beginning on the World-in-year map, from its
    English article's address (shares the empires' daily limit in Settings)."""
    m = re.match(r"^https://en\.wikipedia\.org/wiki/([^?#]+)$", url)
    if not m:
        raise HTTPException(422, "url must be an English Wikipedia article")
    title = unquote(m.group(1)).replace("_", " ")
    key = "ev_" + hashlib.sha1(title.encode("utf-8")).hexdigest()[:16]
    res = wiki.page(key, {"name": title, "type": "event", "article": title}, fetch, kind="empires")
    return {**res, "page": _with_image_urls(res["page"])}


@api.get("/long/country/{entity_id}")
def long_country(entity_id: str):
    """A country's long view: its long-run figures, who ruled the place where its capital is,
    and the best-known events there."""
    names = rows("SELECT coalesce(short_name, name) AS name FROM entities WHERE entity_id = ?", [entity_id])
    if not names:
        raise HTTPException(404, f"no entity {entity_id}")
    meta = catalogue.history()["series"]
    out = {"entity_id": entity_id, "name": names[0]["name"], "series": [], "capital": None, "ruled": [], "events": []}
    if _lh_has("long_series"):
        out["series"] = longhistory.series(rows, [entity_id], list(meta))
    if _lh_has("polities") and _has_cities():
        cap = rows("SELECT name, lat, lon FROM cities WHERE country_id = ? AND capital = 'national' "
                   "ORDER BY population DESC LIMIT 1", [entity_id])
        if cap:
            out["capital"] = cap[0]
            out["ruled"] = _lh(("ruled_here", entity_id), lambda: longhistory.ruled_here(rows, cap[0]["lat"], cap[0]["lon"]))
    if _lh_has("history_events"):
        links = int(userdata.settings().get("history_event_min_links", 5))
        out["events"] = longhistory.events(rows, None, None, None, links, None, None, entity_id, 30)
    return out


# ----------------------------------------------------------------------------- first peoples
@api.get("/first-peoples")
def first_peoples():
    """First peoples of North America: the typed-in nations, events, population (estimates and US
    census counts) and four countries' shares, with the US land handed over by decade (Royce's
    cessions) and how many of each first-peoples layer are loaded."""
    def build():
        fp = catalogue.first_peoples()
        out = {**fp, "decades": [], "cessions": 0, "cession_km2": 0, "loaded": {}}
        if not _has_table("geo_features"):
            return out
        counts = {r["layer_id"]: r["n"] for r in rows(
            """SELECT layer_id, count(*) AS n FROM geo_features WHERE layer_id IN
               ('land_cessions', 'native_territories', 'native_languages', 'native_treaties', 'native_lands') GROUP BY 1""", [])}
        out["loaded"] = counts
        dec = rows("""SELECT TRY_CAST(json_extract(props, '$.year') AS INTEGER) // 10 * 10 AS decade, count(*) AS n,
                             sum(TRY_CAST(json_extract(props, '$.km2') AS DOUBLE)) AS km2
                      FROM geo_features WHERE layer_id = 'land_cessions' GROUP BY 1 HAVING decade IS NOT NULL ORDER BY 1""", [])
        out["decades"] = [{"decade": d["decade"], "n": d["n"], "km2": round(d["km2"] or 0)} for d in dec]
        out["cessions"] = sum(d["n"] for d in dec)
        out["cession_km2"] = sum(d["km2"] for d in out["decades"])
        return out
    return _lh(("first_peoples",), build)
