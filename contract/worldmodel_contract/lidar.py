"""New Zealand laser (LiDAR) surveys: what the app reads and how it names what it finds.

Toitū Te Whenua LINZ keeps every publicly funded LiDAR survey of New Zealand (most paid for by councils and
regional councils, some by NIWA and others) as two 1 m height grids per survey, free on AWS (CC BY 4.0, no key):

    DEM  the bare ground, with trees and buildings taken off
    DSM  the top of everything: tree tops, roofs, bridges

From the two, and from two surveys of the same place, the app works out (app/api/worldmodel_api/lidar.py):

    trees       height of everything standing on the ground (DSM - DEM): tree canopy by height band,
                scrub, likely buildings (flat tops), hedges and shelterbelts
    ground      steepness, height above the sea (low ground), shaded relief that shows old earthworks
    over time   between one survey and the next: trees cut and grown, growth, ground that fell (slips, scour,
                digging) or rose (debris, fill), new buildings, and the whole area moving (a quake)

Heights are good to about 0.1-0.2 m, so a change under CHANGE_M is not counted.
"""

from __future__ import annotations

import re

ROOT = "https://nz-elevation.s3.ap-southeast-2.amazonaws.com/"
CATALOG = ROOT + "catalog.json"
ATTRIBUTION = "LiDAR heights: Toitū Te Whenua LINZ and the councils that paid for each survey (CC BY 4.0)"
NZTM = "EPSG:2193"
KINDS = ("dem", "dsm")
# <region>/<survey>/<dem_1m|dsm_1m>/2193/collection.json; the national mosaics under new-zealand/ mix years, so are left out.
COLLECTION_RE = re.compile(r"^\./(?P<region>[a-z0-9-]+)/(?P<survey>[a-z0-9_.-]+)/(?P<kind>dem|dsm)_1m/2193/collection\.json$")
LEFT_OUT_REGIONS = ("new-zealand",)
NZ_BOX = (165.8, -47.6, 179.0, -34.0)    # main islands and close ones
CHATHAMS = (-176.9, -44.4, -176.1, -43.6)

# Measuring grid: at most this many cells (about 3,000 x 3,000), so a big zone is read coarser.
MAX_CELLS = 9_000_000
CELL_STEPS = (1, 2, 3, 4, 5, 8, 10, 15, 20, 30)
BUILDINGS_UP_TO_M = 4      # buildings and roofs are only looked for on grids this fine or finer
ROOFS_UP_TO_M = 2          # which way roofs face (sun on them) only this fine or finer

# Height bands of what stands on the ground (m), lowest first: (key, label, lower bound, colour).
BANDS = (
    ("bare", "Under 0.5 m (grass, crops, bare)", 0.0, "#ebe8de"),
    ("low", "0.5-2 m (scrub, low bush, crops)", 0.5, "#e6eec8"),
    ("small", "2-5 m (young trees, tall scrub)", 2.0, "#d6e6aa"),
    ("mid", "5-15 m (trees)", 5.0, "#96c86e"),
    ("tall", "15-30 m (tall trees)", 15.0, "#469646"),
    ("giant", "Over 30 m (very tall trees)", 30.0, "#145a28"),
)
TREE_M = 5.0               # "trees" in the headline figures: over this
CLEARED_BELOW_M = 2.0      # a tree is gone when what was over TREE_M is now under this
SLOPE_BANDS = ((0, "flat (under 5°)"), (5, "gentle (5-15°)"), (15, "moderate (15-25°)"), (25, "steep (25-35°)"), (35, "very steep (over 35°)"))
SLOPE_COLOURS = ("#f1f3f5", "#ffe8a1", "#ffc078", "#f76707", "#a61e4d")
LOW_BANDS = (1.0, 2.0, 3.0, 5.0)  # ground this many metres above the sea or less (NZVD2016, about mean sea level)
LOW_COLOURS = ("#08306b", "#2171b5", "#6baed6", "#c6dbef")
CHANGE_M = 0.5             # ground change counted from this much up or down
MIN_PATCH_HA = 0.25        # a changed patch smaller than this is not listed
MOST_PATCHES = 60
SLIP_SLOPE = 15            # ground that fell on slopes steeper than this (degrees) is a possible slip
HEDGE_WIDE_M = 15          # a line of trees at most this wide and ...
HEDGE_LONG_M = 60          # ... at least this long counts as a hedge or shelterbelt

PATCH_KINDS = {
    "slip": ("Possible slip (ground fell on a slope)", "#c92a2a"),
    "debris": ("Possible slip debris or deposit (ground rose on a slope)", "#e67700"),
    "dug": ("Ground lowered on flat land (digging, quarry, river or coast scour)", "#862e9c"),
    "filled": ("Ground raised on flat land (fill, gravel, landfill, new banks)", "#1971c2"),
    "cut_ground": ("Ground changed where trees were cut (logging tracks and landings, slash, or slips)", "#a61e4d"),
    "trees_cut": ("Trees cut or fallen (ground unchanged)", "#d9480f"),
    "trees_new": ("New trees over 5 m", "#2b8a3e"),
    "building_new": ("Possible new building", "#5f3dc4"),
    "building_gone": ("Possible building gone", "#868e96"),
}

# Ready-made places in New Zealand worked out without being asked (Settings > Satellite > Laser surveys):
# a box around each main city's middle. (id, name, west, south, east, north)
PLACES = (
    ("auckland", "Auckland central", 174.70, -36.92, 174.81, -36.83),
    ("hamilton", "Hamilton", 175.22, -37.82, 175.32, -37.74),
    ("tauranga", "Tauranga", 176.10, -37.74, 176.22, -37.64),
    ("napier", "Napier", 176.84, -39.53, 176.93, -39.46),
    ("gisborne", "Gisborne", 177.97, -38.70, 178.05, -38.63),
    ("palmerston-north", "Palmerston North", 175.57, -40.39, 175.66, -40.32),
    ("wellington", "Wellington", 174.74, -41.33, 174.81, -41.26),
    ("nelson", "Nelson", 173.22, -41.31, 173.31, -41.25),
    ("christchurch", "Christchurch central", 172.58, -43.56, 172.69, -43.49),
    ("dunedin", "Dunedin", 170.46, -45.91, 170.55, -45.84),
)


def in_nz(lon: float, lat: float) -> bool:
    return (NZ_BOX[0] <= lon <= NZ_BOX[2] and NZ_BOX[1] <= lat <= NZ_BOX[3]) or (CHATHAMS[0] <= lon <= CHATHAMS[2] and CHATHAMS[1] <= lat <= CHATHAMS[3])


def box_in_nz(b) -> bool:
    """Whether a box (west, south, east, north) touches New Zealand at all."""
    for z in (NZ_BOX, CHATHAMS):
        if not (b[2] < z[0] or b[0] > z[2] or b[3] < z[1] or b[1] > z[3]):
            return True
    return False


def cell_m(area_m2: float, cap: int = MAX_CELLS, finest: int = 1) -> int:
    """The measuring grid's cell size (m) for an area: the finest step that keeps the grid under cap cells."""
    for m in CELL_STEPS:
        if m >= finest and area_m2 / (m * m) <= cap:
            return m
    return CELL_STEPS[-1]


def survey_key(region: str, survey: str) -> str:
    return f"{region}/{survey}"


def key_ok(key: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9-]{2,40}/[a-z0-9_.-]{2,80}", key or "")) and ".." not in key


def years_of(start: str | None, end: str | None) -> str:
    """'2023' or '2018-2020' from a survey's first and last days."""
    a, b = (start or "")[:4], (end or start or "")[:4]
    return a if a == b or not b else f"{a}-{b}"


def mid_year(start: str | None, end: str | None) -> float:
    """A survey's middle as a year with a fraction (for growth per year)."""
    def frac(s: str) -> float:
        y, m = int(s[:4]), int(s[5:7] or 6)
        return y + (m - 0.5) / 12
    if not start:
        return 0.0
    return round((frac(start) + frac(end or start)) / 2, 2)


def patch_kind(fell: bool, slope_deg: float) -> str:
    """What a patch of ground that fell or rose most likely is, by how steep the ground was."""
    if fell:
        return "slip" if slope_deg >= SLIP_SLOPE else "dug"
    return "debris" if slope_deg >= SLIP_SLOPE else "filled"


def band_of(h: float) -> str:
    out = BANDS[0][0]
    for k, _, lo, _ in BANDS:
        if h >= lo:
            out = k
    return out
