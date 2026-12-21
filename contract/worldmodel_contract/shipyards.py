"""Shipyards: who builds the world's ships, and the big yards watched from space.

Shared by the data side (the sources below) and the app (Sectors > Shipyards, the Shipyards map
layer, Satellite > Things I watch > Shipyards):

- the indicators the sources fill (country figures by year, and the monthly output indexes);
- the hand-typed big yards and China's own yearly figures (catalogues/shipyards.yaml);
- the OpenStreetMap shipyard outlines' geo layer, and what counts as a big one;
- the colours of the country groups on the map.
"""

from __future__ import annotations

import math

from worldmodel_contract import catalogue

OSM_LAYER = "shipyards_osm"       # geo_features layer: OpenStreetMap shipyard outlines (industrial=shipyard)
OSM_MIN_HA = 50                   # outlines at least this big are watched (setting shipyards_osm_min_ha)
OSM_ANY_SIZE = ("NZL", "AUS")     # ... and every outline here, whatever its size

# Country figures by year (UNCTAD) and the monthly output indexes, by source.
BUILT_GT = "ships_built_gt"
BUILT_SHARE = "ships_built_share"
RECYCLED_GT = "ships_recycled_gt"
RECYCLED_SHARE = "ships_recycled_share"
MONTHLY = {
    "fred_shipbuilding": ("ship_output_us", "United States: ship and boat building output", "index, 2017 = 100"),
    "eurostat_shipbuilding": ("ship_output_eu", "Europe: ship and boat building output", "index, 2021 = 100"),
    "nbs_transport_equipment": ("ship_output_cn_growth", "China: railway, ship and aircraft making, growth on a year before", "% on a year before"),
}

# Map colours: the three big builders, then the app's fixed colours for the key countries.
COLOURS = {"CHN": "#d9480f", "KOR": "#0b7285", "JPN": "#9c36b5", "USA": "#1f5fbf", "GBR": "#c92a2a", "AUS": "#c99a06", "NZL": "#000000"}
OTHER_COLOUR = "#495057"

# The satellite watch
EVERY = {"monthly": 30, "fortnightly": 14}
HULL_MIN_M = 60          # a bright shape at least this long over the yard's water counts as a hull
BRIGHT = 0.25            # radar brightness (VV, linear) above which a pixel looks like steel
WATER = 0.03             # ... and below which it looks like calm water
MASK_SCENES = 6          # radar pictures over the past months that make the yard's water mask
MOVED_M = 150            # a hull this far from every hull of the last check counts as new


def colour(iso3: str | None) -> str:
    return COLOURS.get(iso3 or "", OTHER_COLOUR)


def _cat() -> dict:
    return catalogue._yaml_copy("shipyards.yaml") or {}


def typed() -> list[dict]:
    """The big yards typed in by hand."""
    return list(_cat().get("yards", []))


def near_km() -> float:
    return float(_cat().get("near_km", 4))


def china_miit() -> list[dict]:
    """China's own yearly completions, new orders and order book (MIIT), oldest first."""
    return sorted(_cat().get("china_miit", []), key=lambda r: r["year"])


def square(lon: float, lat: float, km: float) -> list[float]:
    """[west, south, east, north] of a square km wide round a point."""
    dy = km / 2 / 110.574
    dx = km / 2 / (111.32 * max(0.1, math.cos(math.radians(lat))))
    return [round(lon - dx, 5), round(lat - dy, 5), round(lon + dx, 5), round(lat + dy, 5)]


def km_between(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return 6371 * math.hypot(x, math.radians(lat2 - lat1))


def validate() -> list[str]:
    """Problems in the typed yards and China's figures (run by the tests)."""
    problems = []
    codes = {c["code"] for c in catalogue.entity_codes() if c["scheme"] == "iso3"}
    ids = set()
    for y in typed():
        n = y.get("id", "?")
        if n in ids:
            problems.append(f"shipyards.yaml: {n} twice")
        ids.add(n)
        for k in ("id", "name", "c", "lat", "lon", "km", "builds"):
            if y.get(k) in (None, ""):
                problems.append(f"shipyards.yaml: {n} has no {k}")
        if y.get("c") not in codes:
            problems.append(f"shipyards.yaml: {n} country {y.get('c')} unknown")
        if not (-90 <= float(y.get("lat", 99)) <= 90 and -180 <= float(y.get("lon", 999)) <= 180):
            problems.append(f"shipyards.yaml: {n} lat/lon out of range")
        if not (0.5 <= float(y.get("km", 0)) <= 20):
            problems.append(f"shipyards.yaml: {n} km should be 0.5 to 20")
    years = [r.get("year") for r in china_miit()]
    if len(years) != len(set(years)):
        problems.append("shipyards.yaml: china_miit has a year twice")
    for r in china_miit():
        for k in ("completed", "ordered", "on_order"):
            if not isinstance(r.get(k), (int, float)):
                problems.append(f"shipyards.yaml: china_miit {r.get('year')} has no {k}")
            s = r.get(f"{k}_share")
            if s is not None and not (0 < s <= 100):
                problems.append(f"shipyards.yaml: china_miit {r.get('year')} {k}_share out of range")
    return problems
