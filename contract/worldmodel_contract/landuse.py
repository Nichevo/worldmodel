"""Land use in view: the kinds of land use the map draws, and how New Zealand's Land Cover Database
is kept as a grid for counting any area over the survey years.

KINDS
    The 15 kinds of the map's "Land use (from the map)" layer (web lib/siteOutlines.ts LAND_USE keeps
    the same ids, colours and map classes), in the order a place is given to when two kinds overlap:
    the more exact kind first (a hospital inside a park counts as the hospital, a forest inside a
    reserve as forest). Protected areas and parks come last because they are drawn over other land.
LCDB_GROUPS
    LCDB classes grouped to the nearest land use kinds, for the panel's Over time tab.
LCDB grid
    The NZ Land Cover Database drawn onto 200 m squares in NZTM2000 (EPSG:2193), one byte a square
    (the class code, 0 none) for each survey year, kept in bands of rows (table land_grids, grid
    "nz_lcdb"). lonlat_to_nztm and nztm_to_lonlat turn places into squares and back.
OSM_HISTORY
    The OpenStreetMap tags counted for "how much has been drawn over the years" (ohsome API), by kind.
"""

from __future__ import annotations

import math

# id -> (label, colour, map classes); order = who keeps a place when kinds overlap
KINDS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "health": ("Hospitals", "#e03131", ("hospital",)),
    "schools": ("Schools and universities", "#9c36b5", ("school", "kindergarten", "college", "university", "library")),
    "cemetery": ("Cemeteries", "#6c757d", ("cemetery", "grave_yard")),
    "military": ("Military", "#5f3dc4", ("military", "naval_base")),
    "transport": ("Airports and railway land", "#495057", ("aerodrome", "railway", "bus_station", "pier")),
    "sport": ("Sport and play", "#94d82d", ("pitch", "stadium", "track", "sports_centre", "playground", "golf_course",
                                            "theme_park", "zoo")),
    "shops": ("Shops and offices", "#e8590c", ("commercial", "retail")),
    "industry": ("Industry and ports", "#8d6e63", ("industrial", "port", "harbour", "quarry", "landfill", "brownfield")),
    "homes": ("Homes", "#f2c14e", ("residential", "garages")),
    "wet": ("Wetland", "#4dabf7", ("wetland", "marsh", "swamp", "bog")),
    "bare": ("Sand, rock and ice", "#ced4da", ("sand", "beach", "rock", "bare_rock", "scree", "glacier", "ice")),
    "forest": ("Forest", "#1b5e20", ("wood", "forest")),
    "farms": ("Farms", "#d4b483", ("farmland", "farm", "farmyard", "orchard", "vineyard", "allotments", "meadow")),
    "grass": ("Grass and scrub", "#a9d18e", ("grass", "grassland", "scrub", "heath")),
    "parks": ("Parks and reserves", "#2f9e44", ("park", "national_park", "nature_reserve", "protected_area", "garden", "dog_park")),
}
KIND_OF_CLASS: dict[str, str] = {c: k for k, (_, _, cs) in KINDS.items() for c in cs}
# The map detail's layers that hold land use areas (OpenMapTiles: landuse, landcover, park, aeroway;
# Protomaps: landuse, landcover, natural). A feature's class is class, else kind, else subclass.
SOURCE_LAYERS = ("landcover", "landuse", "park", "natural", "aeroway")


def kind_of(props: dict) -> str | None:
    """The kind a map feature belongs to, from its class (or kind, or subclass), or None."""
    for key in ("class", "kind", "subclass"):
        v = props.get(key)
        if isinstance(v, str) and v in KIND_OF_CLASS:
            return KIND_OF_CLASS[v]
        if isinstance(v, str) and v:
            break
    v = props.get("subclass")
    return KIND_OF_CLASS.get(v) if isinstance(v, str) else None


def class_of(props: dict) -> str:
    for key in ("class", "kind", "subclass"):
        v = props.get(key)
        if isinstance(v, str) and v:
            return v
    return ""


# ----------------------------------------------------------------------------- LCDB grouped to kinds
# group id -> (label, colour, LCDB class codes)
LCDB_GROUPS: dict[str, tuple[str, str, tuple[int, ...]]] = {
    "built": ("Built-up (homes, shops, industry)", "#f2c14e", (1, 5)),
    "mines": ("Mines and dumps", "#8d6e63", (6,)),
    "parks": ("Parks and sports fields", "#94d82d", (2,)),
    "farms": ("Farms (pasture, crops, orchards)", "#d4b483", (30, 33, 40, 41)),
    "planted": ("Planted forest", "#6b8e23", (64, 68, 71)),
    "native": ("Native forest", "#1b5e20", (69,)),
    "scrub": ("Scrub", "#a9d18e", (50, 51, 52, 54, 55, 56, 58, 80, 81)),
    "tussock": ("Tussock and alpine", "#c9b458", (15, 43, 44)),
    "wet": ("Wetland and mangroves", "#4dabf7", (45, 46, 47, 70)),
    "bare": ("Sand, rock and ice", "#ced4da", (10, 12, 14, 16)),
    "water": ("Lakes and rivers", "#1c7ed6", (20, 21, 22)),
}
LCDB_GROUP_OF: dict[int, str] = {c: g for g, (_, _, cs) in LCDB_GROUPS.items() for c in cs}

# ----------------------------------------------------------------------------- the LCDB grid
LCDB_GRID = "nz_lcdb"
LCDB_CELL = 200.0                 # metres a square
LCDB_X0, LCDB_Y1 = 1_060_000.0, 6_240_000.0   # NZTM west edge and north edge of the grid
LCDB_WIDTH, LCDB_HEIGHT = 5400, 7550          # 1,080 km x 1,510 km: the mainland, Stewart Island and nearby islands
LCDB_BAND_ROWS = 250

_A, _F = 6378137.0, 1 / 298.257222101
_K0, _LON0, _FE, _FN = 0.9996, math.radians(173.0), 1_600_000.0, 10_000_000.0


def lonlat_to_nztm(lon: float, lat: float) -> tuple[float, float]:
    """Longitude and latitude to NZTM2000 easting and northing (GRS80, Snyder's forward series)."""
    e2 = _F * (2 - _F)
    ep2 = e2 / (1 - e2)
    phi, lam = math.radians(lat), math.radians(lon)
    n = _A / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    t = math.tan(phi) ** 2
    c = ep2 * math.cos(phi) ** 2
    a = math.cos(phi) * (lam - _LON0)
    m = _A * ((1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256) * phi - (3 * e2 / 8 + 3 * e2 ** 2 / 32 + 45 * e2 ** 3 / 1024) * math.sin(2 * phi)
              + (15 * e2 ** 2 / 256 + 45 * e2 ** 3 / 1024) * math.sin(4 * phi) - (35 * e2 ** 3 / 3072) * math.sin(6 * phi))
    x = _K0 * n * (a + (1 - t + c) * a ** 3 / 6 + (5 - 18 * t + t ** 2 + 72 * c - 58 * ep2) * a ** 5 / 120)
    y = _K0 * (m + n * math.tan(phi) * (a ** 2 / 2 + (5 - t + 9 * c + 4 * c ** 2) * a ** 4 / 24
                                        + (61 - 58 * t + t ** 2 + 600 * c - 330 * ep2) * a ** 6 / 720))
    return _FE + x, _FN + y


def nztm_to_lonlat(e: float, n: float) -> tuple[float, float]:
    """NZTM2000 easting and northing to longitude and latitude (GRS80, Snyder's inverse)."""
    e2 = _F * (2 - _F)
    ep2 = e2 / (1 - e2)
    m = (n - _FN) / _K0
    mu = m / (_A * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    c1 = ep2 * math.cos(p1) ** 2
    t1 = math.tan(p1) ** 2
    n1 = _A / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    r1 = _A * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    d = (e - _FE) / (n1 * _K0)
    lat = p1 - (n1 * math.tan(p1) / r1) * (d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
                                           + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720)
    lon = _LON0 + (d - (1 + 2 * t1 + c1) * d ** 3 / 6 + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120) / math.cos(p1)
    return math.degrees(lon), math.degrees(lat)


# ----------------------------------------------------------------------------- OSM history (ohsome)
# kind -> (OSM key, values); counted as drawn area per year
OSM_HISTORY: dict[str, tuple[str, tuple[str, ...]]] = {
    "homes": ("landuse", ("residential", "garages")),
    "shops": ("landuse", ("commercial", "retail")),
    "industry": ("landuse", ("industrial", "port", "quarry", "landfill", "brownfield")),
    "farms": ("landuse", ("farmland", "farmyard", "orchard", "vineyard", "allotments", "meadow")),
    "forest": ("landuse", ("forest",)),
    "cemetery": ("landuse", ("cemetery",)),
    "military": ("landuse", ("military",)),
    "transport": ("landuse", ("railway",)),
    "parks": ("leisure", ("park", "nature_reserve", "garden")),
    "sport": ("leisure", ("pitch", "stadium", "track", "sports_centre", "playground", "golf_course")),
    "wood": ("natural", ("wood",)),
    "grass": ("natural", ("grassland", "scrub", "heath")),
    "wet": ("natural", ("wetland",)),
    "bare": ("natural", ("sand", "beach", "bare_rock", "scree", "glacier")),
    "schools": ("amenity", ("school", "kindergarten", "college", "university")),
    "health": ("amenity", ("hospital",)),
}
