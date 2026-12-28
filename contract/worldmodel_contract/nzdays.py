"""What kind of day it is on New Zealand's roads: term time, school holidays or the Christmas break, and the odd
days that say nothing about a usual week (public holidays, and the days when some schools are back and some not).

Term dates are the Ministry of Education's (New Zealand Gazette notices 2024-sl4001 and 2025-sl5849). Add each new
year's here once it is set; a later year borrows the last one's dates until then. Public holidays are worked out,
except Matariki, whose dates are set in law (Te Kāhui o Matariki Public Holiday Act 2022).
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

WEEKS = {"term": "term time", "holidays": "school holidays", "christmas": "the Christmas break"}

# year: (term 1's earliest start, its latest start, its end), then the start and end of terms 2, 3 and 4
TERMS: dict[int, tuple[tuple[tuple[int, int], ...], ...]] = {
    2026: (((1, 26), (2, 9), (4, 2)), ((4, 20), (7, 3)), ((7, 20), (9, 25)), ((10, 12), (12, 18))),
    2027: (((1, 28), (2, 3), (4, 9)), ((4, 27), (7, 2)), ((7, 19), (9, 24)), ((10, 11), (12, 17))),
    2028: (((1, 31), (2, 8), (4, 13)), ((5, 1), (7, 7)), ((7, 24), (9, 29)), ((10, 16), (12, 15))),
}
MATARIKI = {2026: (7, 10), 2027: (6, 25), 2028: (7, 14), 2029: (7, 6), 2030: (6, 21), 2031: (7, 11), 2032: (7, 2)}
CHRISTMAS = ((12, 24), (1, 10))  # when most workplaces are shut or half empty


def _terms(year: int) -> tuple[tuple[tuple[int, int], ...], ...]:
    return TERMS[min(max(year, min(TERMS)), max(TERMS))]


def week(d: date) -> str:
    """The kind of week a day belongs to: a key of WEEKS."""
    md = (d.month, d.day)
    if md >= CHRISTMAS[0] or md <= CHRISTMAS[1]:
        return "christmas"
    return "term" if any(t[-2] <= md <= t[-1] for t in _terms(d.year)) else "holidays"


def odd(d: date) -> str | None:
    """Why this day can't stand for a usual week, or None."""
    name = holidays(d.year).get(d)
    if name:
        return name
    first = _terms(d.year)[0]
    return "schools are going back" if first[0] <= (d.month, d.day) < first[1] else None


def weekdays(kind: str, d: date) -> set[int]:
    """The days of the week (Monday is 0) that this kind of week can be learned on: all seven, but the Christmas
    break nearest d may have no Monday that is not a public holiday."""
    if kind != "christmas":
        return set(range(7))
    start = date(d.year if d.month > 6 else d.year - 1, *CHRISTMAS[0])
    days = [start + timedelta(days=i) for i in range((date(start.year + 1, *CHRISTMAS[1]) - start).days + 1)]
    return {x.weekday() for x in days if not odd(x)}


def starts(kind: str, d: date) -> date:
    """The first day from d on that is in this kind of week."""
    while week(d) != kind:
        d += timedelta(days=1)
    return d


def easter(year: int) -> date:
    """Easter Sunday (Meeus, Jones and Butcher's sums)."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    n = h + k - 7 * m + 114
    return date(year, n // 31, n % 31 + 1)


def _monday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(7 - first.weekday()) % 7 + 7 * (nth - 1))


def _nearest_monday(d: date) -> date:
    return d + timedelta(days=(3 - d.weekday()) % 7 - 3)


@lru_cache(maxsize=16)
def holidays(year: int) -> dict[date, str]:
    """The public holidays (the day itself and, when that is a weekend, the day it moves to), and the
    anniversary days of the areas that NZTA gives speeds for."""
    out: dict[date, str] = {}
    for m, d, name in ((1, 1, "New Year's Day"), (1, 2, "the day after New Year's Day"), (12, 25, "Christmas Day"), (12, 26, "Boxing Day")):
        out[date(year, m, d)] = name
    for day, name in list(out.items()):
        if day.weekday() >= 5:  # each pair keeps its order: Saturday moves to Monday, Sunday to Tuesday
            out[day + timedelta(days=2)] = f"{name} (observed)"
    for m, d, name in ((2, 6, "Waitangi Day"), (4, 25, "Anzac Day")):
        day = date(year, m, d)
        out[day] = name
        if day.weekday() >= 5:
            out[day + timedelta(days=7 - day.weekday())] = f"{name} (observed)"
    sunday = easter(year)
    out[sunday - timedelta(days=2)], out[sunday], out[sunday + timedelta(days=1)] = "Good Friday", "Easter Sunday", "Easter Monday"
    out[_monday(year, 6, 1)] = "King's Birthday"
    if year in MATARIKI:
        out[date(year, *MATARIKI[year])] = "Matariki"
    labour = _monday(year, 10, 4)
    out[labour] = "Labour Day"
    out[_nearest_monday(date(year, 1, 29))] = "Auckland Anniversary Day"
    out[_nearest_monday(date(year, 1, 22))] = "Wellington Anniversary Day"
    out[_monday(year, 3, 2)] = "Taranaki Anniversary Day"
    out[labour - timedelta(days=3)] = "Hawke's Bay Anniversary Day"
    return out
