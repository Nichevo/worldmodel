"""Which of IODA's internet outages are a country going offline, and which are noise.

Shared by the data side (connectors/outages.py, the dated events) and the app (signals.py, the
daily strength it keeps for early warnings), so both count the same outages.

IODA (Georgia Tech) lists every dip that any of its signals takes in a country: about 40,000 since
2022, most of them no outage. Its score is the share of the signal lost, in percent, times the
minutes it lasted, so score / minutes says how much was lost. The rules below were worked out on
those five years against outages known to have happened (Gabon's election in 2023, exam days in
Syria and Iraq, the cables cut off West Africa in March 2024, the blackouts in Chile, Spain and
Portugal in 2025, Tanzania's election, Iran in January 2026) and leave about one in seven:

    short       under an hour is left out
    shared      it began in the same minute in SHARED countries or more: IODA's own sensors dropped
                out (in December 2026 they blamed up to 62 countries at a time)
    small       under LEAST_LOST % of the signal was lost: a few networks, not the country
    one signal  background traffic (judged by the half hour) falls every night as people go to bed,
                and the signal timed to the minute is as jumpy: these two count only where another
                signal fell within NEAR of them. IODA's list does not name the signal; the times
                it gives do.

Dips that overlap in one country are one outage, seen by several signals.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

LEAST_SECONDS = 3600
SHARED = 5
LEAST_LOST = 10.0
NEAR = 2 * 3600


@dataclass(frozen=True)
class Outage:
    code: str           # IODA's country code (ISO 3166, two letters)
    name: str | None    # and its name for the country
    start: int          # seconds since 1970, UTC
    end: int
    lost: float         # the most any signal lost, %
    score: float        # the highest of IODA's scores for it

    @property
    def hours(self) -> float:
        return (self.end - self.start) / 3600


def _number(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def code(record: dict) -> str | None:
    """The country's code from IODA's location ("country/IR", or a small dict); None for anything but a country."""
    loc = record.get("location")
    if isinstance(loc, dict):
        return str(loc.get("code") or "").upper() or None
    kind, _, c = str(loc or "").partition("/")
    return c.upper() if kind == "country" and c else None


def _signal(start: int, seconds: int) -> str:
    """Which of IODA's signals a dip was seen in, from the steps its times are given in."""
    for step, name in ((1800, "background"), (600, "probing"), (300, "routing")):
        if start % step == 0 and seconds % step == 0:
            return name
    return "minute"


def real(records: list[dict]) -> list[Outage]:
    """IODA's list with the noise taken out (see the top of this file), oldest first."""
    seen: dict[tuple[str, int, int], dict] = {}  # a dip listed by two windows (a month's edge) counts once
    for r in records:
        c, start, secs = code(r), _number(r.get("start")), _number(r.get("duration"))
        if c and start is not None and secs and secs >= LEAST_SECONDS:
            seen[(c, int(start), int(secs))] = r
    at: dict[int, set[str]] = defaultdict(set)
    for c, start, _ in seen:
        at[start].add(c)
    by: dict[str, list[tuple[int, int, dict]]] = defaultdict(list)
    for (c, start, secs), r in seen.items():
        if len(at[start]) < SHARED:
            by[c].append((start, secs, r))
    out: list[Outage] = []
    for c, dips in by.items():
        kept = []
        for start, secs, r in dips:
            score = _number(r.get("score")) or 0.0
            lost = min(100.0, score / (secs / 60))
            sig = _signal(start, secs)
            if lost < LEAST_LOST:
                continue
            if sig in ("background", "minute") and not any(
                    _signal(a, s) != sig and abs(a - start) <= NEAR for a, s, _ in dips):
                continue
            kept.append(Outage(c, r.get("location_name"), start, start + secs, lost, score))
        for o in sorted(kept, key=lambda o: o.start):
            last = out[-1] if out else None
            if last and last.code == c and o.start <= last.end:
                out[-1] = Outage(c, last.name or o.name, last.start, max(last.end, o.end), max(last.lost, o.lost), max(last.score, o.score))
            else:
                out.append(o)
    return sorted(out, key=lambda o: (o.start, o.code))


def length(hours: float) -> str:
    """How long it lasted, in words: "15 hours" up to two days, then "23 days"."""
    if hours < 48:
        n = max(1, round(hours))
        return f"{n} hour{'' if n == 1 else 's'}"
    return f"{round(hours / 24)} days"
