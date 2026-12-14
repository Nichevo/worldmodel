"""Map layer details and the electricity mix map."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import HTTPException, Query, Request
from fastapi.responses import Response

from worldmodel_api import climate, core, forecast_skill, grid, hazards, layerwin, livekeep, ports, userdata, weather
from worldmodel_api import layer_details as layer_info
from worldmodel_api.core import _has_cities, api, rows
from worldmodel_api.routes.cities import _city_score


# ----------------------------------------------------------------------------- map layer details
def _layer_key() -> str:
    o = core.warehouse.current()
    return f"{o.path}:{o.mtime}"


def _live_layer(layer_id: str) -> dict:
    return json.loads(layer(layer_id).body)


@api.get("/power-sites/status")
def power_sites_status():
    """How far the power plant grounds have got: squares read, outlines stored, last refreshes."""
    from worldmodel_api import site_status
    from worldmodel_api.layer_details import _has
    return site_status.status(rows, lambda t: _has(rows, t))


@api.get("/layer-details")
def layer_details_list():
    """Every map layer the Details page can count, with its items and countries now."""
    return layer_info.overview(rows)


@api.get("/layer-details/country/{entity_id}")
def layer_details_country(entity_id: str):
    """One country's items on each counted map layer, with its rank among countries."""
    return layer_info.country(rows, _layer_key(), entity_id)


@api.get("/layer-details/{layer_id}")
def layer_details(layer_id: str):
    """One map layer by country and by group (count, per million people, per 10,000 km², size total,
    official total and coverage), with the spread of its sizes and categories."""
    got = layer_info.detail(rows, _layer_key(), layer_id, _live_layer, hazards.country_of)
    if "error" in got:
        raise HTTPException(404, got["error"])
    return got


@api.get("/layer-details/{layer_id}/coverage")
def layer_details_coverage(layer_id: str):
    """How complete a layer is in each country: against an official figure, or what countries of a
    similar income have (an estimate); graded good, part or thin."""
    got = layer_info.coverage(rows, _layer_key(), layer_id, _live_layer, hazards.country_of)
    if "error" in got:
        raise HTTPException(404, got["error"])
    return got


@api.get("/layer-details/{layer_id}/gaps")
def layer_details_gaps(layer_id: str, country: str | None = Query(None, description="A country id; all if left out"),
                       limit: int = Query(300, ge=1, le=5000)):
    """Blank spots: towns of 100,000 people or more with none of the layer's items within 25 km."""
    got = layer_info.gaps(rows, _layer_key(), layer_id, country, _live_layer, hazards.country_of, limit)
    if "error" in got:
        raise HTTPException(404, got["error"])
    return got


@api.get("/layer-details/{layer_id}/items")
def layer_details_items(layer_id: str, country: str | None = Query(None, description="A country, council or group id; '-' for none"),
                        q: str | None = None, sort: Literal["size", "name", "date"] = "size",
                        limit: int = Query(200, ge=1, le=5000), offset: int = Query(0, ge=0),
                        min_size: float | None = Query(None, description="Only items at least this big (a magnitude, beds...)"),
                        date_from: str | None = Query(None, description="Only items dated on or after this day (layers with a date)"),
                        date_to: str | None = Query(None, description="Only items dated on or before this day"),
                        box: str | None = Query(None, description="Only items in this map view: west,south,east,north"),
                        category: str | None = Query(None, description="Only items of these categories (fuels...), comma-separated")):
    """A layer's items, biggest first (or by name, or newest first), for one country or group or all,
    or only those in a map view; with how many of each category there are and their size together."""
    return layer_info.list_items(rows, _layer_key(), layer_id, country, q, sort, limit, offset, _live_layer, hazards.country_of,
                                 min_size=min_size, date_from=date_from, date_to=date_to, box=box, category=category)


@api.get("/map/site/{layer_id}")
def map_site_card(layer_id: Literal["big_mines", "big_fields"], lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-540, le=540),
                  name: str | None = Query(None, description="The dot's name, to pick it among close ones")):
    """A big mine's or oil and gas field's fuller card: picture, output over the years and any official
    outlook, share of its country's and the world's output, years from discovery to output, the
    outline's size, and the port, gas flares and fighting or unrest near it. found is false when no
    mine or field sits at the dot."""
    from worldmodel_api import fields

    lon = ((lon + 180) % 360) - 180
    return fields.site(rows, layer_id, lat, lon, name)


@api.get("/map/card/{layer_id}")
def map_dot_card(layer_id: str, lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-540, le=540),
                 name: str | None = Query(None, description="The dot's name, to pick it among close ones")):
    """A clicked dot's card on the main map: its country's count and rank, per million people, its size
    rank and share, the country's mix, others within 10 km; for earthquakes, volcanoes and fires the
    people nearby and what happened here before. found is false when no item sits at the dot."""
    from worldmodel_api import dot_card

    lon = ((lon + 180) % 360) - 180
    return dot_card.card(rows, _layer_key(), layer_id, lat, lon, name, _live_layer, hazards.country_of, hazards.fire_counts)


@api.get("/weather/status")
def weather_status(waves: bool = False):
    """The forecast run the weather layers draw (its steps, colours and keys), and a look for a newer
    run in the background when one is due (Settings > Climate > Weather). waves=true: a wave layer is
    on, so the wave model is looked for too."""
    return weather.status(userdata.settings(), waves=waves)


@api.get("/weather/tiles/{field}/{run}/{step}/{z}/{x}/{y}.png")
def weather_tile(field: str, run: str, step: int, z: int, x: int, y: int):
    """A 256-pixel tile of one forecast field (temp, rain, cloud, wind, pressure) for one run and hour."""
    if not run.isdigit() or len(run) != 10:
        raise HTTPException(404, "no such run")
    try:
        png = weather.tile(userdata.settings(), field, run, step, z, x, y)
    except ImportError:
        raise HTTPException(503, "The eccodes package is missing: run update.bat to install it.") from None
    except weather.BadStep as exc:
        raise HTTPException(404, str(exc)) from None
    if png is None:
        raise HTTPException(404, "no such forecast step on this PC (a newer run may have replaced it)")
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=21600"})


@api.get("/weather/at")
def weather_at(lat: float, lon: float, step: int = 0, wave_step: int | None = None):
    """Every forecast field's value at a point for one step (the line under the map pointer); wave_step
    adds the wave model's values."""
    try:
        return weather.at(userdata.settings(), lat, lon, step, wave_step)
    except ImportError:
        return {"step": step, "values": {}, "note": "The eccodes package is missing: run update.bat to install it."}
    except weather.BadStep as exc:
        return {"step": step, "values": {}, "note": str(exc)}


@api.get("/weather/wind/{run}/{step}")
def weather_wind(run: str, step: int):
    """The forecast wind on a 1° grid for the map's moving wind lines (u and v, base64 int16 tenths of m/s)."""
    if not run.isdigit() or len(run) != 10:
        raise HTTPException(404, "no such run")
    try:
        got = weather.wind_grid(userdata.settings(), run, step)
    except ImportError:
        raise HTTPException(503, "The eccodes package is missing: run update.bat to install it.") from None
    except weather.BadStep as exc:
        raise HTTPException(404, str(exc)) from None
    if got is None:
        raise HTTPException(404, "no such forecast step on this PC (a newer run may have replaced it)")
    return Response(json.dumps(got, separators=(",", ":")), media_type="application/json", headers={"Cache-Control": "max-age=21600"})


@api.get("/weather/air")
def weather_air(lat: float, lon: float):
    """A place's air quality now and the worst hour of the next days (Open-Meteo, CAMS)."""
    s = userdata.settings()
    if not s.get("weather_maps", True):
        return {"error": "Weather is switched off in Settings > Climate."}
    return weather.air_point(s, lat, lon)


@api.get("/weather/models")
def weather_models(lat: float, lon: float):
    """Today's and tomorrow's high and rain from six models side by side, and whether they agree."""
    s = userdata.settings()
    if not s.get("weather_maps", True):
        return {"error": "Weather is switched off in Settings > Climate."}
    return weather.models_point(s, lat, lon)


@api.get("/weather/skill")
def weather_skill(lead: Literal["day1", "day2"] = "day1"):
    """Forecast accuracy: every scored city's models ranked (temperature and wind error, rain score)
    over the last 60 days, its best model, and how often each model is best in each region."""
    return forecast_skill.table(lead)


@api.get("/weather/skill/near")
def weather_skill_near(lat: float, lon: float, lead: Literal["day1", "day2"] = "day1"):
    """The nearest scored city (within 600 km) and the model that has been most right there."""
    return forecast_skill.near(lat, lon, lead)


@api.get("/weather/skill/status")
def weather_skill_status():
    """When forecasts were last recorded for scoring, and for how many days."""
    return {**forecast_skill.status(), "on": bool(userdata.settings().get("weather_skill", True))}


@api.get("/weather/clouds/{z}/{x}/{y}.png")
def weather_clouds(z: int, x: int, y: int):
    """The latest satellite infrared (Himawari, GOES East and West) as see-through clouds."""
    if not (0 <= z <= 10) or not (0 <= y < 2 ** z) or not userdata.settings().get("weather_maps", True):
        raise HTTPException(404, "no such tile")
    return Response(weather.clouds_tile(z, x, y), media_type="image/png", headers={"Cache-Control": "max-age=600"})


@api.get("/weather/point")
def weather_point(lat: float, lon: float):
    """A place's weather now and hourly forecast (Open-Meteo or MET Norway, Settings > Climate > Weather)."""
    s = userdata.settings()
    if not s.get("weather_maps", True):
        return {"lat": lat, "lon": lon, "error": "Weather is switched off in Settings > Climate."}
    return weather.point(s, lat, lon)


@api.get("/map/big-layers")
def map_big_layers():
    """The stored dot layers big enough (over 5 MB) that the map asks for the area in view instead of all of them."""
    return {"build": core._build_id(), "big_mb": layerwin.BIG_MB, "cap": layerwin.CAP, "world_cap": layerwin.WORLD_CAP,
            "layers": layerwin.big(rows)}


@api.get("/layers/{layer_id}/window")
def layer_window(layer_id: str, request: Request, west: float = -180, south: float = -90, east: float = 180, north: float = 90,
                 zoom: float = 2, cap: int = Query(layerwin.CAP, ge=100, le=100_000),
                 start: str | None = Query(None, max_length=32, description="Dated layers: only items on or after this date"),
                 end: str | None = Query(None, max_length=32, description="Dated layers: only items on or before this date")):
    """One big stored dot layer's dots in a map window, biggest first, at most cap (with how many in view)."""
    d = layerwin.load(rows, core._build_id(), layer_id)
    if d is None:
        raise HTTPException(404, f"no map layer {layer_id}; a refresh loads the map layers")
    body = layerwin.window(d, west, south, east, north, cap, start, end)
    if len(body) > 200_000 and "gzip" in (request.headers.get("accept-encoding") or ""):
        # the whole world's 20,000 biggest hospitals are about 5 MB; gzipped a fifth of that (quicker over the LAN)
        import gzip
        return Response(gzip.compress(body.encode("utf-8"), compresslevel=1), media_type="application/geo+json",
                        headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    return Response(body, media_type="application/geo+json")


@api.get("/layers/{layer_id}/count")
def layer_count(layer_id: str, start: str | None = Query(None, max_length=32), end: str | None = Query(None, max_length=32),
                min: float = Query(0.0, ge=0, le=100)):
    """How many of a big stored dot layer's dots are dated in a time window, in all and of at least `min` in size
    (earthquakes: magnitude), and the newest date stored: the Layers panel's count, without sending the layer."""
    d = layerwin.load(rows, core._build_id(), layer_id)
    if d is None:
        raise HTTPException(404, f"no map layer {layer_id}; a refresh loads the map layers")
    return layerwin.count(d, start, end, min)


@api.get("/layers/{layer_id}")
def layer(layer_id: str, request: Request):
    """One overlay's features, as GeoJSON. storms_active is read live from NOAA (kept an hour)."""
    if layer_id == "air_now":
        s = userdata.settings()
        on = bool(s.get("weather_maps", True) and s.get("weather_air", True))
        data = (livekeep.KEEPER.get("air_now", lambda: hazards.air(_hazard_cities(), True), hazards.KEEP["air"]) if on
                else hazards.air([], False))
        return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json",
                        headers={"Cache-Control": "max-age=900"})
    if layer_id == "forecast_skill":
        return Response(forecast_skill.dumps(forecast_skill.layer()), media_type="application/geo+json",
                        headers={"Cache-Control": "max-age=900"})
    if layer_id in ("fires_now", "fires_week", "heat_now", "coral_alerts"):
        on = bool(userdata.settings().get("hazards_live", True))
        make = ((lambda: hazards.fires("7d" if layer_id == "fires_week" else "24h", True)) if layer_id.startswith("fires")
                else (lambda: hazards.heat(_hazard_cities(), True)) if layer_id == "heat_now" else (lambda: hazards.coral(True)))
        keep = hazards.KEEP["fires" if layer_id.startswith("fires") else "heat" if layer_id == "heat_now" else "coral"]
        # the last copy at once, a new one fetched behind (livekeep): NOAA's coral took 31 s on every tick
        data = livekeep.KEEPER.get(layer_id, make, keep) if on else hazards.fires("24h", False)
        return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json",
                        headers={"Cache-Control": "max-age=900"})
    if layer_id == "city_stress":
        got = _city_score("stress", None)
        data = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
             "properties": {"city": r["city_id"], "name": r["name"], "country": r["country"], "score": r["score"],
                            "rank": r["rank"], "of": len(got["rows"]), "parts": r["n_parts"]}}
            for r in got["rows"] if r["lat"] is not None and r["lon"] is not None]}
        return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json")
    if layer_id == "port_pressure":
        data = ports.layer(rows)
        return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json")
    if layer_id == "power_links":
        data = grid.power_links(rows)
        return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json")
    if layer_id == "storms_active":
        on = bool(userdata.settings().get("climate_live_map", True))
        data = livekeep.KEEPER.get("storms_active", lambda: climate.active_storms(True), 3600) if on else climate.active_storms(False)
        return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json",
                        headers={"Cache-Control": "max-age=900"})
    found = rows("SELECT geojson FROM layers WHERE layer_id = ?", [layer_id])
    if not found:
        raise HTTPException(404, f"no map layer {layer_id}; a refresh loads the map layers")
    body = found[0]["geojson"]
    if len(body) > 200_000 and "gzip" in (request.headers.get("accept-encoding") or ""):
        # Big dot layers (every hospital from every list) go a fifth the size over the network.
        return Response(_gzipped(layer_id, body), media_type="application/geo+json",
                        headers={"Cache-Control": "max-age=3600", "Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    return Response(body, media_type="application/geo+json", headers={"Cache-Control": "max-age=3600"})


_gz: dict[str, tuple[int, bytes]] = {}


def _gzipped(layer_id: str, body: str) -> bytes:
    """A layer's GeoJSON gzipped, kept until the layer changes."""
    import gzip
    key = hash(body)
    hit = _gz.get(layer_id)
    if hit and hit[0] == key:
        return hit[1]
    data = gzip.compress(body.encode("utf-8"), compresslevel=5)
    _gz[layer_id] = (key, data)
    return data


def _hazard_cities() -> list[dict]:
    """The big cities the heat layer checks: a million people or more, biggest first (at most 600)."""
    if not _has_cities():
        return []
    return [{"name": r["name"], "country": r["country_id"], "lon": r["lon"], "lat": r["lat"]} for r in rows(
        "SELECT name, country_id, lat, lon FROM cities WHERE population >= 1000000 AND lat IS NOT NULL ORDER BY population DESC LIMIT 600")]


# ----------------------------------------------------------------------------- electricity mix map
ELEC_MIX = {"coal": ["coal_electricity"], "gas": ["gas_electricity"], "oil": ["oil_electricity"],
            "nuclear": ["nuclear_electricity"], "hydro": ["hydro_electricity"], "wind": ["wind_electricity"],
            "solar": ["solar_electricity"], "bio": ["biofuel_electricity"], "other": ["other_renewable_exc_biofuel_electricity"]}


@api.get("/energy/electricity-mix")
def electricity_mix(back: int = Query(10, ge=1, le=40, description="Years before the latest to compare with")):
    """Each country's electricity generation by source in its latest year and `back` years before, as
    shares (%), with the total in TWh; also the world and each continent (countries added up). For the
    electricity map on the Energy topic page."""
    ids = [i for v in ELEC_MIX.values() for i in v]
    got = rows("""SELECT s.entity_id, s.indicator_id, year(s.period_start) AS y, s.value FROM series s
        JOIN entities e ON e.entity_id = s.entity_id
        WHERE s.indicator_id IN (SELECT unnest(?)) AND s.breakdown = '' AND s.variant = 'central' AND s.status = 'E'
          AND s.value IS NOT NULL AND e.type IN ('country', 'world')
        QUALIFY row_number() OVER (PARTITION BY s.entity_id, s.indicator_id, s.period_start ORDER BY s.source_id) = 1""", [ids])
    kind = {i: k for k, v in ELEC_MIX.items() for i in v}
    by: dict[str, dict[int, dict[str, float]]] = {}
    for r in got:
        d = by.setdefault(r["entity_id"], {}).setdefault(r["y"], {})
        d[kind[r["indicator_id"]]] = d.get(kind[r["indicator_id"]], 0.0) + max(0.0, float(r["value"]))
    cont = {r["member_id"]: (r["group_id"], r["name"]) for r in rows("""SELECT m.member_id, m.group_id, g.short_name AS name
        FROM memberships m JOIN entities g ON g.entity_id = m.group_id WHERE g.type = 'continent' AND m.valid_to IS NULL""")}
    names = {r["entity_id"]: r["short_name"] for r in rows("SELECT entity_id, short_name FROM entities WHERE type IN ('country', 'world', 'continent')")}
    # a group's figures: its countries added up, in years when nearly all of its generation has reported
    groups: dict[str, dict[int, dict[str, float]]] = {}
    for e, years in by.items():
        if e in cont:
            for y, d in years.items():
                g = groups.setdefault(cont[e][0], {}).setdefault(y, {})
                for k, v in d.items():
                    g[k] = g.get(k, 0.0) + v
        if e != "world" and "world" not in by:
            for y, d in years.items():
                g = groups.setdefault("world", {}).setdefault(y, {})
                for k, v in d.items():
                    g[k] = g.get(k, 0.0) + v

    def one(e: str, years: dict[int, dict[str, float]], level: str) -> dict | None:
        full = {y: d for y, d in years.items() if sum(d.values()) > 0 and len(d) >= 5}
        if not full:
            return None
        if level != "country":  # a group's newest year is the newest most of its countries have reported
            tot = {y: sum(d.values()) for y, d in full.items()}
            best = max(tot.values())
            full = {y: d for y, d in full.items() if tot[y] >= 0.9 * best} or full
        y = max(full)
        d = full[y]
        t = sum(d.values())
        b = full.get(y - back) or years.get(y - back)
        tb = sum(b.values()) if b else 0
        share = {k: round(100 * d.get(k, 0) / t, 1) for k in ELEC_MIX}
        return {"id": e, "name": names.get(e, e), "level": level, "year": y, "twh": round(t, 1),
                "share": share, "before_year": y - back if tb else None,
                "before": {k: round(100 * b.get(k, 0) / tb, 1) for k in ELEC_MIX} if tb else None,
                "top": max(share, key=lambda k: share[k])}

    out = []
    for e, years in by.items():
        if e == "world":
            continue
        if (x := one(e, years, "country")):
            out.append(x)
    for g, years in groups.items():
        if g != "world" and (x := one(g, years, "continent")):
            out.append(x)
    w = one("world", by.get("world") or groups.get("world", {}), "world")
    return {"world": w, "rows": out, "kinds": list(ELEC_MIX), "back": back,
            "source": "Energy Institute and Ember, via Our World in Data"}


# ----------------------------------------------------------------------------- layers that follow a month
def _geojson(data: dict) -> Response:
    return Response(json.dumps(data, separators=(",", ":")), media_type="application/geo+json")


@api.get("/map/borders")
def map_borders(month: str | None = None, zoom: float = 2):
    """Every state's outline in a month (YYYY-MM; CShapes 2.0, 1886-2019, the 2019 borders after),
    with the entity of the time."""
    from worldmodel_api import mapmonth
    return _geojson(mapmonth.borders(rows, _layer_key(), month, zoom))


@api.get("/map/blocs")
def map_blocs(groups: str = "nato", month: str | None = None):
    """Who belonged to each group (comma-separated ids, up to eight) in a month: in, suspended (with
    why) or the stronger tier; with the groups the map offers first and their colours."""
    from worldmodel_api import mapmonth
    return mapmonth.blocs([g for g in groups.split(",") if g][:8], month)


@api.get("/map/sea-ice")
def map_sea_ice(month: str | None = None):
    """Each hemisphere's sea ice outline in a month (NSIDC; the newest month before it within three
    when that month is not out yet) and the 1981-2010 middle ice edge for that month of the year."""
    from worldmodel_api import mapmonth
    return _geojson(mapmonth.sea_ice(rows, month))


@api.get("/map/country-shapes")
def map_country_shapes(detail: str = "coarse"):
    """Every country's outline as the country picked in Settings (Borders as seen by) draws them, for
    world zoom (detail=coarse) or close in (fine); no features until a refresh has loaded that view."""
    from worldmodel_api import transport
    return _geojson(transport.country_view(rows, detail))


@api.get("/map/arctic-routes")
def map_arctic_routes():
    """The Northern Sea Route, the Northwest Passage and the Transpolar route, with when they are open."""
    from worldmodel_api import mapmonth
    return _geojson(mapmonth.arctic_routes())
