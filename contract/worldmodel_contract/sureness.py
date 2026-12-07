"""How sure is a figure: the "how sure" marks (catalogues/sureness.yaml).

Two separate answers for a country's figure of a measure in a year:

    agreement  how far apart the independent sources are: solid, some, disputed, differ
               (the sources count different things) or one (nothing to compare). Worked out
               at build time into the source_agreement table (grade() for one group).
    dispute    a known dispute from the hand-kept list, which makes a figure "disputed"
               even where every source agrees (dispute_for()).
    kind       whether the measure is a kind of number argued about by its nature, which
               holds even with one source (kind_for()).

Both the pipeline (the build step) and the app (cards, tables, Data status) use this.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from statistics import median

from worldmodel_contract.catalogue import _yaml

MARKS = {
    "solid": "Solid",
    "some": "Some disagreement",
    "disputed": "Disputed",
    "differ": "Measures differ",
    "one": "Only one source",
}
ORDER = {"one": 0, "differ": 0, "solid": 1, "some": 2, "disputed": 3}
SINCE = 1960
COPY_MATCH = 0.005  # a copy within 0.5% of what it copies is the same figure  # years before this are left out of the build step (few have two sources)


@dataclass(frozen=True)
class Rules:
    relative: tuple[float, float]
    points: tuple[float, float]
    weak: frozenset[str]
    points_for: re.Pattern
    copies: tuple[tuple[str, str, re.Pattern], ...]  # (source, repeats, indicators)
    differ: tuple[tuple[re.Pattern, str], ...]
    disputes: tuple[tuple[re.Pattern, frozenset[str] | None, str], ...]
    kinds: dict[str, dict]  # id -> {name, why, pattern, countries}


def _pattern(ids: list[str]) -> re.Pattern:
    return re.compile("^(?:" + "|".join(f"(?:{i})" for i in ids) + ")$") if ids else re.compile(r"(?!)")


def _countries(c) -> frozenset[str] | None:
    return None if not c or c == "*" or "*" in c else frozenset(c)


@lru_cache
def rules() -> Rules:
    d = _yaml("sureness.yaml")
    t = d.get("thresholds", {})
    return Rules(
        relative=tuple(t.get("relative", (0.03, 0.15))),
        points=tuple(t.get("points", (0.3, 1.0))),
        weak=frozenset(d.get("weak", [])),
        points_for=_pattern(d.get("points_for", [])),
        copies=tuple((c["source"], c["repeats"], _pattern(c.get("indicators") or [".*"])) for c in d.get("copies", [])),
        differ=tuple((_pattern(x["indicators"]), x["why"]) for x in d.get("differ", [])),
        disputes=tuple((_pattern(x["indicators"]), _countries(x.get("countries")), x["why"]) for x in d.get("disputes", [])),
        kinds={k: {"name": v["name"], "why": v["why"], "pattern": _pattern(v.get("indicators", [])),
                   "countries": _countries(v.get("countries"))} for k, v in (d.get("kinds") or {}).items()},
    )


def in_points(unit: str | None, indicator_id: str | None = None) -> bool:
    """Rates in percent are compared in points (5.7% vs 5.9% is 0.2 points), and so are the rates
    the contract lists (ones that cross zero, such as net migration per 1,000); anything else as a share."""
    u = (unit or "").lower()
    if indicator_id is not None and rules().points_for.match(indicator_id):
        return True
    return u == "percent" or "%" in u or u.startswith("percent")


def differ_why(indicator_id: str) -> str | None:
    for pat, why in rules().differ:
        if pat.match(indicator_id):
            return why
    return None


def repeats(source_id: str, indicator_id: str) -> str | None:
    """The source this source copies for this indicator, if any."""
    for src, rep, pat in rules().copies:
        if src == source_id and pat.match(indicator_id):
            return rep
    return None


def dispute_for(indicator_id: str, entity_id: str) -> str | None:
    """The hand-kept reason this figure is disputed whatever its sources say, if any."""
    for pat, countries, why in rules().disputes:
        if pat.match(indicator_id) and (countries is None or entity_id in countries):
            return why
    return None


def kind_for(indicator_id: str, entity_id: str | None = None) -> dict | None:
    """The disputed kind of number this measure is ({id, name, why}), if any. A kind limited to
    some countries applies only to them (and, with no country given, is not reported)."""
    for k, v in rules().kinds.items():
        if v["pattern"].match(indicator_id) and (v["countries"] is None or (entity_id is not None and entity_id in v["countries"])):
            return {"id": k, "name": v["name"], "why": v["why"]}
    return None


def kinds_by_indicator(indicator_ids) -> dict[str, dict]:
    """Every indicator's kind, for the app to keep; country-limited kinds come with their countries."""
    out = {}
    for i in indicator_ids:
        for k, v in rules().kinds.items():
            if v["pattern"].match(i):
                out[i] = {"id": k, "name": v["name"], "why": v["why"],
                          "countries": sorted(v["countries"]) if v["countries"] is not None else None}
                break
    return out


def _band(gap: float, cuts: tuple[float, float]) -> str:
    return "solid" if gap < cuts[0] else "some" if gap <= cuts[1] else "disputed"


@dataclass
class Grade:
    mark: str
    gap: float | None  # share of the middle value, or points
    low: float | None
    high: float | None
    independent: int
    sources: list  # [source_id, value, repeats or None]


def gap_of(values: list[float], points: bool) -> float | None:
    if len(values) < 2:
        return None
    lo, hi = min(values), max(values)
    if points:
        return hi - lo
    mid = abs(median(values))
    if mid == 0:
        return 0.0 if hi == lo else None
    return (hi - lo) / mid


def grade(indicator_id: str, values: list[tuple[str, float]], points: bool) -> Grade:
    """The agreement mark for one country, measure and year from each source's value."""
    r = rules()
    have = dict(values)

    def copied(s: str, v: float) -> str | None:
        # A copy counts as one only where it matches what it copies: the World Bank takes UN
        # population figures for most countries, but its own national ones for some.
        rep = repeats(s, indicator_id)
        if rep is None or rep not in have:
            return None
        o = have[rep]
        return rep if abs(v - o) <= COPY_MATCH * max(abs(o), abs(v), 1e-12) else None

    shown = [[s, v, copied(s, v)] for s, v in values]
    indep = [(s, v) for s, v, rep in shown if rep is None]
    vals = [v for _, v in indep]
    lo, hi = (min(vals), max(vals)) if vals else (None, None)
    if differ_why(indicator_id):
        return Grade("differ", gap_of(vals, points), lo, hi, len(indep), shown)
    if len(indep) < 2:
        return Grade("one", None, lo, hi, len(indep), shown)
    gap = gap_of(vals, points)
    if gap is None:
        return Grade("one", None, lo, hi, len(indep), shown)
    mark = _mark(vals, points)
    strong = [v for s, v in indep if s not in r.weak]
    if mark == "disputed" and len(strong) < len(vals):
        # A weak source alone can raise a figure to "some" at most: the grade is what the
        # others say, or "some" if the weak one is what makes it differ.
        mark = max(_mark(strong, points) if len(strong) > 1 else "solid", "some", key=ORDER.__getitem__)
    return Grade(mark, gap, lo, hi, len(indep), shown)


def _mark(vals: list[float], points: bool) -> str:
    """Solid, some or disputed. Rates compared in points must be far apart both in points and as a
    share: military spending of 1.5% against 1.6% of GDP is 0.1 points but 7%, and counts as solid."""
    r = rules()
    if not points:
        g = gap_of(vals, False)
        return "solid" if g is None else _band(g, r.relative)
    by_points = _band(gap_of(vals, True), r.points)
    rel = gap_of(vals, False)
    by_share = by_points if rel is None else _band(rel, r.relative)
    return min(by_points, by_share, key=ORDER.__getitem__)


# ----------------------------------------------------------------------------- build step
TABLE_DDL = """CREATE OR REPLACE TABLE source_agreement (
    indicator_id VARCHAR, entity_id VARCHAR, year INTEGER, mark VARCHAR, gap DOUBLE, in_points BOOLEAN,
    low DOUBLE, high DOUBLE, independent INTEGER, sources VARCHAR)"""


def compute(con) -> dict[str, int]:
    """Fill source_agreement: every country, measure and year with two or more sources' published
    estimates (latest vintage, central, no breakdown, annual). Returns counts by mark."""
    con.execute(TABLE_DDL)
    units = dict(con.execute("SELECT indicator_id, unit FROM indicators").fetchall())
    got = con.execute(f"""
        WITH many AS (SELECT indicator_id FROM indicator_sources GROUP BY 1 HAVING count(*) > 1)
        SELECT s.indicator_id, s.entity_id, year(s.period_start) AS y, list(s.source_id ORDER BY r.rank), list(s.value ORDER BY r.rank)
        FROM series s
        JOIN many m USING (indicator_id)
        JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
        JOIN entities e ON e.entity_id = s.entity_id AND e.type = 'country'
        WHERE s.breakdown = '' AND s.variant = 'central' AND s.status = 'E' AND s.freq = 'A' AND NOT s.is_aggregate
            AND s.value IS NOT NULL AND year(s.period_start) >= {SINCE}
        GROUP BY ALL HAVING count(DISTINCT s.source_id) > 1""").fetchall()
    out, counts = [], {k: 0 for k in MARKS}
    for ind, ent, y, srcs, vals in got:
        seen, pairs = set(), []
        for s, v in zip(srcs, vals):
            if s not in seen:
                seen.add(s)
                pairs.append((s, v))
        pts = in_points(units.get(ind), ind)
        g = grade(ind, pairs, pts)
        counts[g.mark] += 1
        out.append((ind, ent, y, g.mark, g.gap, pts, g.low, g.high, g.independent,
                    json.dumps(g.sources)))
    if out:
        _insert(con, out)
    return counts


def _insert(con, out: list[tuple]) -> None:
    """Bulk insert through a CSV file: hundreds of thousands of rows, too many for executemany."""
    import csv
    import os
    import tempfile

    fd, path = tempfile.mkstemp(suffix=".csv")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows(("" if x is None else x for x in row) for row in out)
        con.execute(f"""INSERT INTO source_agreement SELECT * FROM read_csv(?, header=false, quote='"', escape='"',
            nullstr='', columns={{'indicator_id': 'VARCHAR', 'entity_id': 'VARCHAR', 'year': 'INTEGER', 'mark': 'VARCHAR',
            'gap': 'DOUBLE', 'in_points': 'BOOLEAN', 'low': 'DOUBLE', 'high': 'DOUBLE', 'independent': 'INTEGER',
            'sources': 'VARCHAR'}})""", [path])
    finally:
        try:
            os.unlink(path)
        except OSError:  # Windows may hold it a moment
            pass
