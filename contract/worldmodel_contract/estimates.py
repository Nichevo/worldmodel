"""Our estimates: the gaps the build fills itself, and the rules it follows.

Sourced values always win. An estimate only ever stands where the indicator's
first-ranked source has no value, is stored with status STATUS_OURS ("I") and
says how it was made, and the app marks it apart from sourced values everywhere
(dotted line, hollow dot, hatching, "≈" and an "est." tag). The setting
show_estimates (Settings > Look of charts) hides them all.

Three kinds, each for a country's yearly figures from the first-ranked source:

  between        a missing year between two sourced years of the same source, on
                 a straight line, when the two are at most MAX_GAP years apart.
                 Never before the first sourced year or after the last.
  second_source  a year the first-ranked source lacks and another source has: the
                 other source's change from the nearest year both have (at most
                 MAX_ANCHOR years away), applied to the first source's value then.
                 Only when the two overlap in at least MIN_OVERLAP years and the
                 ratio between them is steady (standard deviation of its log at
                 most MAX_RATIO_SD). Wins over `between` where both could fill.
  carried        inside group figures only: a member with no value for a year
                 counts with its own latest value from at most MAX_CARRY years
                 before. Never shown as the country's own figure. A group figure
                 whose filled members hold over MAX_FILLED_SHARE of the group's
                 people keeps its sourced-members-only value instead.

Indicators for counts of things that happen in some years and not others (an
election's turnout, a disease's cases, a war's deaths) are never filled between
years: see fillable().
"""

from __future__ import annotations

import re

STATUS_OURS = "I"  # our estimate (the source has no value for it)

MAX_GAP = 10           # years between two sourced values, at most, for a straight line between them
MIN_OVERLAP = 5        # years both sources have, at least, before one fills the other
MAX_RATIO_SD = 0.03    # how steady the ratio between the two sources must be (sd of its log; 0.03 is about 3%)
MAX_ANCHOR = 5         # years from the nearest year both sources have, at most
MAX_CARRY = 3          # years a member's latest value is carried forward inside a group figure
MAX_FILLED_SHARE = 0.75  # share of the group's people in filled members above which the group figure is not filled

METHODS = {
    "between": "Between two sourced years",
    "second_source": "From a second source's change",
    "group": "Group figure with members filled",
}

# Figures for things that happen in some years only, or jump about from year to year:
# a straight line between two of them would make up years that never happened.
_NOT_BETWEEN = re.compile(
    r"turnout|votes|voter|election|seats|_cases\b|cases_|deaths_|_deaths\b|outbreak|epidemic|crisis|coup|conflict|"
    r"battle|war_|_war\b|disaster|quake|flood|storm|drought|fire|attack|terror|refugees_new|asylum_app|"
    r"_change|change_|growth|_yoy|inflation|_flow|net_migration|^sec__|^my_", re.I)
_NOT_BETWEEN_DOMAINS = {"elections", "conflict", "disasters", "disease", "markets", "crowd", "forecasts"}


def fillable(indicator_id: str, domain: str = "", frequency: str = "A") -> bool:
    """Whether the build may fill an indicator's missing years (yearly figures only)."""
    if frequency != "A":
        return False
    if (domain or "").lower() in _NOT_BETWEEN_DOMAINS:
        return False
    return not _NOT_BETWEEN.search(indicator_id)


# Units that say how to make a group figure when the indicator has no rule of its own.
_GDP_SHARE = re.compile(r"%\s*of\s*gdp|percent of gdp|share of gdp", re.I)
_PER_PERSON = re.compile(r"per\s+(capita|person|head|inhabitant|(1,?000|100,?000|100|10,?000|1,?000,?000|million)\s+"
                         r"(people|population|persons|inhabitants|adults|residents))", re.I)


def group_rule(method: str, weight: str | None, unit: str, indicator_id: str = "") -> tuple[str, str | None]:
    """The aggregation rule an indicator gets: its own, or for one with none, an average
    weighted by GDP (shares of GDP) or by people (per-person figures). Returns (method, weight)."""
    if method != "none" or indicator_id in ("gdp_usd", "pop_total"):
        return method, weight
    if _GDP_SHARE.search(unit or ""):
        return "weighted_mean", "gdp_usd"
    if _PER_PERSON.search(unit or ""):
        return "weighted_mean", "pop_total"
    return method, weight
