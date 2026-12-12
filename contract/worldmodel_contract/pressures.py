"""What comes before fighting: the pressures and conditions the app lines up against fighting.

A pressure changes month to month (a drought, a jump in bread prices, fighting next door). Each is
turned into the same monthly score for each country: how unusual it is for that country (0 = its
usual level, 2 = well above it, capped at 4), so pressures can be shown side by side, counted and
tested against later fighting. A pressure is "high" in a month when its score is at least HIGH.

A condition changes slowly (how many people farm, whether groups are shut out of power). The
studies say pressures matter more under some conditions, so conditions split the checks and sit
beside the watch list as plain values; they are never scored.

`research` is the place key of the pressure in the research notes (catalogues/research.yaml).
"""

from __future__ import annotations

HIGH = 1.5      # a score at or above this is "high" (about the top 7% of a country's own months)
CAP = 4.0       # scores are capped here, so one wild month cannot swamp a check
FROM_YEAR = 1989  # the fighting record (UCDP) starts here

# kind: how the score is made
#   std     the value is already standardised (SPEI): score = -value (dry is positive)
#   own     robust z-score against the country's own months (median and spread), higher = more pressure
#   event   present in the month (or the window): score 2 (3 when big)
#   worked  worked out from other figures in the app (see the API's pressures.py)
PRESSURES: list[dict] = [
    {"id": "drought", "group": "weather", "label": "Drought", "kind": "std",
     "measure": "SPEI on farmland over 3 months (all land where farmland is not known); below -1 is drought",
     "freq": "M", "data": "new", "inputs": ["pr_spei3_farm", "pr_spei3_land"]},
    {"id": "heat", "group": "weather", "label": "Heat", "kind": "own",
     "measure": "Temperature against the usual for that month (1991-2020), over the country's land",
     "freq": "M", "data": "new", "inputs": ["pr_temp_anom"]},
    {"id": "floods", "group": "weather", "label": "Floods and storms", "kind": "event",
     "measure": "A flood or storm that month that the app holds (EM-DAT, GDACS); big when it killed 100 or more",
     "freq": "M", "data": "have", "inputs": []},
    {"id": "quakes", "group": "weather", "label": "Earthquakes", "kind": "event",
     "measure": "An earthquake of magnitude 6 or more in or near the country that month",
     "freq": "M", "data": "have", "inputs": []},
    {"id": "staple_prices", "group": "money", "label": "Staple food prices", "kind": "own",
     "measure": "Change over 12 months in local market prices of staples (WFP), the middle of the country's markets",
     "freq": "M", "data": "new", "inputs": ["pr_staple_yoy"]},
    {"id": "food_index", "group": "money", "label": "World food prices", "kind": "own",
     "measure": "Change over 12 months in the FAO food price index (the same for every country)",
     "freq": "M", "data": "have", "inputs": ["ffpi_food"]},
    {"id": "fuel", "group": "money", "label": "Fuel prices", "kind": "own",
     "measure": "Change over 12 months in local fuel prices (WFP) where known, else the world energy price index",
     "freq": "M", "data": "have", "inputs": ["pr_fuel_yoy", "pindex_energy"]},
    {"id": "export_prices", "group": "money", "label": "Export price crash", "kind": "worked",
     "measure": "Fall over 12 months in the prices of what the country sells abroad (Pink Sheet prices, weighted by "
                "its exports of each kind of goods in BACI)",
     "freq": "M", "data": "worked", "inputs": []},
    {"id": "recession", "group": "money", "label": "Recession", "kind": "own",
     "measure": "Last year's growth below the country's usual growth",
     "freq": "A", "data": "have", "inputs": ["gdp_growth"]},
    {"id": "inflation_fx", "group": "money", "label": "Inflation and currency", "kind": "own",
     "measure": "Consumer price rises on a year before, or the currency's fall against the US dollar over 12 months, "
                "whichever is further above usual",
     "freq": "M", "data": "have", "inputs": ["m_cpi_yoy", "m_fx_usd"]},
    {"id": "youth_jobless", "group": "money", "label": "Young people out of work", "kind": "own",
     "measure": "Last year's youth unemployment (15-24) against the country's usual",
     "freq": "A", "data": "have", "inputs": ["youth_unemployment"]},
    {"id": "refugees", "group": "people", "label": "Refugees arriving", "kind": "own",
     "measure": "Rise in refugees hosted over the last year, per 1,000 people",
     "freq": "A", "data": "have", "inputs": ["refugees_hosted"]},
    {"id": "next_door", "group": "people", "label": "Fighting next door", "kind": "worked",
     "measure": "Deaths in fighting over the last 3 months in countries touching it (or within 200 km)",
     "freq": "M", "data": "worked", "inputs": []},
    {"id": "elections", "group": "people", "label": "Elections", "kind": "event",
     "measure": "A national vote that month or in the 2 months before",
     "freq": "M", "data": "have", "inputs": []},
    {"id": "coups", "group": "people", "label": "Coups", "kind": "event",
     "measure": "A coup or attempt in the country in the last 12 months, or next door in the last 6",
     "freq": "M", "data": "have", "inputs": []},
    {"id": "protests", "group": "people", "label": "Protests and internet cuts", "kind": "own",
     "measure": "Protests and riots that month (ACLED) against the country's usual, or an internet shutdown",
     "freq": "M", "data": "have", "inputs": []},
]
IDS = [p["id"] for p in PRESSURES]
BY_ID = {p["id"]: p for p in PRESSURES}
GROUPS = {"weather": "Weather and nature", "money": "Food and money", "people": "People and politics"}

# Conditions: indicator (yearly), how the split is made (at or above `split` is "yes"), and which way is the
# risky side in the studies ("high" or "low").
CONDITIONS: list[dict] = [
    {"id": "farm_jobs", "label": "Jobs in farming", "indicator": "employment_agriculture_share", "unit": "%", "split": 40,
     "risky": "high", "yes": "Many farm jobs (40% or more)", "no": "Fewer farm jobs"},
    {"id": "excluded_groups", "label": "People in groups shut out of power", "indicator": "pr_epr_excluded_share", "unit": "%",
     "split": 5, "risky": "high", "yes": "Groups shut out of power (5% of people or more)", "no": "No big group shut out"},
    {"id": "income", "label": "Income per person", "indicator": "gdp_per_capita_usd", "unit": "US$", "split": 4000,
     "risky": "low", "yes": "Low income (under US$4,000 a person)", "no": "Higher income"},
    {"id": "youth_share", "label": "Median age", "indicator": "median_age", "unit": "years", "split": 20,
     "risky": "low", "yes": "Young population (median age under 20)", "no": "Older population"},
    {"id": "democracy", "label": "Liberal democracy score", "indicator": "vdem_liberal", "unit": "0-1", "split": 0.4,
     "risky": "low", "yes": "Weak democracy (V-Dem under 0.4)", "no": "Stronger democracy"},
    {"id": "recent_fighting", "label": "Deaths in fighting, last 2 years", "indicator": None, "unit": "deaths", "split": 25,
     "risky": "high", "yes": "Fighting in the last 2 years", "no": "Peaceful for 2 years"},
    {"id": "tax_take", "label": "Tax take", "indicator": "tax_revenue_gdp", "unit": "% of GDP", "split": 15,
     "risky": "low", "yes": "Weak state (tax under 15% of GDP)", "no": "Stronger state"},
]
CONDITION_BY_ID = {c["id"]: c for c in CONDITIONS}

# The check: what counts as "after" a high month, and how fighting is measured.
AFTER_MONTHS = (1, 6)  # fighting in months 1 to 6 after the high month
MEASURES = {"deaths": "Deaths in fighting", "any": "Months with any fighting (10 deaths or more)",
            "unrest": "Protests and riots", "start": "Fighting starting where there was none"}


def research_key(pressure_id: str) -> str:
    return f"pressure.{pressure_id}"


def validate() -> list[str]:
    errs = []
    seen = set()
    for p in PRESSURES:
        if p["id"] in seen:
            errs.append(f"pressures: {p['id']} twice")
        seen.add(p["id"])
        if p["group"] not in GROUPS:
            errs.append(f"pressures: {p['id']} has an unknown group {p['group']}")
        if p["kind"] not in ("std", "own", "event", "worked"):
            errs.append(f"pressures: {p['id']} has an unknown kind {p['kind']}")
    for c in CONDITIONS:
        if c["risky"] not in ("high", "low"):
            errs.append(f"pressures: condition {c['id']} risky must be high or low")
    return errs
