"""Suburbs inside a city: where their outlines and figures come from, and which figures are shown.

New Zealand: Statistics New Zealand's 2023 Census map services (ArcGIS Online, keyless, CC BY 4.0), one
row per Statistical Area 2 (SA2, a suburb or part of one: about 2,400 in the country). Each service
names its columns VAR_x_y and says what they hold only in the column's alias ("Subject pop: ...,
Year: 2023, Measure: Median, Var1: Age (Median)"), so figures are found by matching the alias, not by
column name, and survive Stats NZ renumbering a service.

England and Wales: the ONS 2021 middle layer super output areas (MSOA, about 1,000 in London) for
outlines, with people from the 2021 Census through Nomis (table TS001).

A city's suburbs are those whose middle lies within radius_km() of the city's centre: a box is asked
for, then trimmed to the circle.
"""

from __future__ import annotations

import math

STATSNZ = "https://services2.arcgis.com/vKb0s8tBIA3bdocZ/ArcGIS/rest/services"
ONS = "https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services"
NOMIS = "https://www.nomisweb.co.uk/api/v01/dataset/NM_2021_1.data.csv"

# layer key -> (path under STATSNZ, whether its outlines are the ones drawn). The first is asked for by box and
# gives the outlines (clipped to the coast); the others are asked for by the SA2 codes found. Part 2's clipped layer
# (FeatureServer/2) answers every column empty (checked December 2026), so its unclipped twin (3) is read.
NZ_LAYERS: dict[str, tuple[str, bool]] = {
    "people": ("2023_Census_totals_by_topic_for_individuals_by_SA2/FeatureServer/0", True),
    "work": ("2023_Census_totals_by_topic_for_individuals_by_SA2/FeatureServer/3", False),
    "homes": ("2023_Census_housing_data_by_SA2/FeatureServer/0", False),
}
NZ_CODE, NZ_NAME, NZ_LAND = "SA22023_V1_00", "SA22023_V1_00_NAME", "LAND_AREA_SQ_KM"

# Each figure: id -> (name, unit, decimals, what it is, layer, alias pattern, divide by (alias pattern) or None).
# Patterns are matched against the alias after "Year: "; a figure with a divisor is a share in per cent.
NZ_MEASURES: dict[str, tuple[str, str, int, str, str, str, str | None]] = {
    "people": ("People", "people", 0, "People usually living there on census night 2023.",
               "people", r"^2023, Measure: Count, Var1: Census usually resident population count \(Total\)", None),
    "people_2018": ("People in 2018", "people", 0, "People usually living there at the 2018 census.",
                    "people", r"^2018, Measure: Count, Var1: Census usually resident population count \(Total\)", None),
    "median_age": ("Median age", "years", 1, "Half the people are older than this (2023).",
                   "people", r"^2023, Measure: Median, Var1: Age \(Median\)", None),
    "over_65": ("Aged 65 and over", "%", 1, "Share of people aged 65 and over (2023).",
                "people", r"^2023, Measure: Count, Var1: Age \(life cycle groups - 65 years and over\)",
                r"^2023, Measure: Count, Var1: Age \(life cycle groups - Total\)"),
    "born_overseas": ("Born overseas", "%", 1, "Share of people born outside New Zealand, of those who said (2023).",
                      "people", r"^2023, Measure: Count, Var1: Birthplace \(Overseas born\)",
                      r"^2023, Measure: Count, Var1: Birthplace \(Total stated\)"),
    "median_income": ("Median personal income", "NZ$", 0, "Half of people 15 and over had a yearly income above this (2023).",
                      "work", r"^2023, Measure: Median, Var1: Total personal income \(Median \(\$\)\)", None),
    "degree": ("Bachelor's degree or higher", "%", 1, "Share of people 15 and over whose highest qualification is a bachelor's degree or level 7 (2023).",
               "work", r"^2023, Measure: Count, Var1: Highest qualification \(Bachelor degree and Level 7 qualification\)",
               r"^2023, Measure: Count, Var1: Highest qualification \(Total stated\)"),
    "unemployed": ("Unemployed", "%", 1, "Share of people 15 and over who were unemployed and looking for work (2023).",
                   "work", r"^2023, Measure: Count, Var1: Work and labour force status \(Unemployed\)",
                   r"^2023, Measure: Count, Var1: Work and labour force status \(Total stated\)"),
    "home_owned": ("Homes owned", "%", 1, "Share of households owning their home or holding it in a family trust (2023).",
                   "homes", r"^2023, Measure: Percent, Var1: Tenure of household \(Owned or in a family trust\)", None),
    "damp": ("Damp homes", "%", 1, "Share of occupied homes that are always or sometimes damp (2023).",
             "homes", r"^2023, Measure: Percent, Var1: Dwelling dampness \(Total damp - always and sometimes\)", None),
    "dwellings": ("Dwellings", "homes", 0, "Private dwellings, lived in or not (2023).",
                  "homes", r"^2023, Measure: Count, Var1: Dwelling occupancy status \(Total\)", None),
}
# Worked out from the others after they are read.
DERIVED: dict[str, tuple[str, str, int, str]] = {
    "density": ("People per km²", "people/km²", 0, "People for each km² of land (2023)."),
    "growth": ("Growth since 2018", "%", 1, "Change in people between the 2018 and 2023 censuses."),
}

ONS_MSOA = "MSOA_2021_EW_BSC_V3_RUC/FeatureServer/0"
GB_MEASURES: dict[str, tuple[str, str, int, str]] = {
    "people": ("People", "people", 0, "People usually living there at the 2021 census (England and Wales)."),
    "density": DERIVED["density"],
}

KEEP_DAYS = 90  # a city's suburbs are read again after this many days (census figures change every five years)


def measures(country: str) -> dict[str, tuple[str, str, int, str]]:
    """The figures a country's suburbs carry: id -> (name, unit, decimals, what it is)."""
    if country == "NZL":
        out = {k: v[:4] for k, v in NZ_MEASURES.items() if k != "people_2018"}
        out.update(DERIVED)
        return out
    if country == "GBR":
        return dict(GB_MEASURES)
    return {}


def covered(country: str) -> bool:
    return country in ("NZL", "GBR")


def radius_km(population: float | None) -> float:
    """How far from the centre a city's suburbs reach: about 20 km for Auckland, 9 for Wellington,
    4 for a town of 15,000."""
    p = max(float(population or 0), 0.0)
    return round(min(30.0, max(4.0, 3.5 + 13 * math.sqrt(p / 1e6))), 1)


def box(lat: float, lon: float, km: float) -> tuple[float, float, float, float]:
    """(west, south, east, north) round a point."""
    dlat = km / 110.574
    dlon = km / (111.320 * max(math.cos(math.radians(lat)), 0.05))
    return (lon - dlon, lat - dlat, lon + dlon, lat + dlat)


def km_between(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a = math.sin(math.radians(lat2 - lat1) / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) \
        * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(a)))
