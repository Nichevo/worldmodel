"""How sure is a figure: the marks beside figures, the band between sources on charts, and the
Data status tab "Where sources disagree" (rules: worldmodel_contract.sureness)."""

from __future__ import annotations

import json
from statistics import median

from fastapi import HTTPException, Query

from worldmodel_contract import sureness
from worldmodel_api import core
from worldmodel_api.core import api, rows

# One letter a mark, to keep the per-country lists small.
LETTER = {"solid": "s", "some": "m", "disputed": "d", "differ": "f", "one": "o"}
_cache: dict = {"key": None}


def _have() -> bool:
    return bool(rows("SELECT 1 FROM information_schema.tables WHERE table_name = 'source_agreement'"))


def _names() -> dict[str, str]:
    return {r["source_id"]: r["short_name"] for r in rows("SELECT source_id, short_name FROM sources")}


def _cached(name: str, make):
    key = core.warehouse.current().meta.get("build_id")
    if _cache.get("key") != key:
        _cache.clear()
        _cache["key"] = key
    if name not in _cache:
        _cache[name] = make()
    return _cache[name]


@api.get("/sure/kinds")
def sure_kinds():
    """Every indicator's disputed kind of number, the measures whose sources count different
    things, and the hand-kept disputes (indicator patterns and countries), for the app to keep."""
    def make():
        ids = [r["indicator_id"] for r in rows("SELECT indicator_id FROM indicators")]
        differ = {i: w for i in ids if (w := sureness.differ_why(i))}
        disputes: dict[str, dict[str, str]] = {}
        for pat, countries, why in sureness.rules().disputes:
            for i in ids:
                if pat.match(i):
                    for c in sorted(countries) if countries is not None else ["*"]:
                        disputes.setdefault(i, {}).setdefault(c, why)
        return {"kinds": sureness.kinds_by_indicator(ids), "differ": differ, "disputes": disputes,
                "marks": sureness.MARKS}
    return _cached("kinds", make)


@api.get("/sure")
def sure_one(indicator: str, entity: str, year: int | None = None):
    """One figure: each source's value that year (copies named), the gap, the mark, a known dispute
    and the kind of number. With no year: the latest year two or more sources share, else the latest."""
    if not core.indicator_known(indicator):
        raise HTTPException(404, f"no indicator {indicator}")
    meta = rows("SELECT unit, decimals FROM indicators WHERE indicator_id = ?", [indicator])
    unit = meta[0]["unit"] if meta else ""
    names = _names()
    row = None
    if _have():
        found = rows(f"""SELECT * FROM source_agreement WHERE indicator_id = ? AND entity_id = ?
            {'AND year = ?' if year is not None else ''} ORDER BY year DESC LIMIT 1""",
                     [indicator, entity, *([year] if year is not None else [])])
        row = found[0] if found else None
    if row:
        year = row["year"]
        sources = [{"source_id": s, "name": names.get(s, s), "value": v, "repeats": rep,
                    "repeats_name": names.get(rep, rep) if rep else None} for s, v, rep in json.loads(row["sources"])]
        mark, gap, in_points = row["mark"], row["gap"], row["in_points"]
    else:
        params = [indicator, entity] + ([year] if year is not None else [])
        found = rows(f"""SELECT s.source_id, year(s.period_start) AS year, s.value, s.status
            FROM series s JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
            WHERE s.indicator_id = ? AND s.entity_id = ? AND s.breakdown = '' AND s.variant = 'central' AND s.freq = 'A'
                AND s.status = 'E' {'AND year(s.period_start) = ?' if year is not None else ''}
            ORDER BY s.period_start DESC, r.rank LIMIT 1""", params)
        year = found[0]["year"] if found else year
        sources = [{"source_id": f["source_id"], "name": names.get(f["source_id"], f["source_id"]), "value": f["value"],
                    "repeats": None, "repeats_name": None} for f in found]
        mark, gap, in_points = "one", None, sureness.in_points(unit, indicator)
    others = [r["source_id"] for r in rows("SELECT source_id FROM indicator_sources WHERE indicator_id = ? ORDER BY rank",
                                           [indicator])]
    dispute = sureness.dispute_for(indicator, entity)
    return {
        "indicator": indicator, "entity": entity, "year": year, "unit": unit,
        "decimals": meta[0]["decimals"] if meta else 1,
        "mark": "disputed" if dispute and mark not in ("differ",) else mark,
        "data_mark": mark, "gap": gap, "in_points": in_points, "sources": sources,
        "source_count": len(others), "dispute": dispute, "differ": sureness.differ_why(indicator),
        "kind": sureness.kind_for(indicator, entity),
    }


@api.get("/sure/marks")
def sure_marks(indicator: str):
    """Every country's mark by year for one indicator ({entity: {year: letter}}, letters in LETTER),
    with known disputes ({entity: reason}) and the kind, for tables, maps and the filter."""
    def make():
        marks: dict[str, dict[int, str]] = {}
        if _have():
            for r in rows("SELECT entity_id, year, mark FROM source_agreement WHERE indicator_id = ?", [indicator]):
                marks.setdefault(r["entity_id"], {})[r["year"]] = LETTER[r["mark"]]
        disputes = {}
        for pat, countries, why in sureness.rules().disputes:
            if pat.match(indicator):
                if countries is None:
                    disputes["*"] = why
                else:
                    for c in countries:
                        disputes.setdefault(c, why)
        kind = None
        for k, v in sureness.rules().kinds.items():
            if v["pattern"].match(indicator):
                kind = {"id": k, "name": v["name"], "why": v["why"],
                        "countries": sorted(v["countries"]) if v["countries"] is not None else None}
                break
        return {"indicator": indicator, "marks": marks, "disputes": disputes, "kind": kind,
                "differ": sureness.differ_why(indicator)}
    return _cached(f"marks:{indicator}", make)


@api.get("/sure/range")
def sure_range(indicator: str, entity: str):
    """The low and high of the independent sources for each year two or more sources share, for the
    band between sources on charts: [[year, low, high, mark], ...]."""
    if not _have():
        return {"indicator": indicator, "entity": entity, "years": []}
    found = rows("""SELECT year, low, high, mark FROM source_agreement
        WHERE indicator_id = ? AND entity_id = ? AND mark IN ('solid', 'some', 'disputed') ORDER BY year""",
                 [indicator, entity])
    return {"indicator": indicator, "entity": entity,
            "years": [[r["year"], r["low"], r["high"], r["mark"]] for r in found]}


# Measures whose sources are this far apart for the middle country are more likely read wrong
# (another unit, another series) than really argued about, unless the contract says they differ.
CHECK_MEDIAN = 0.5


@api.get("/sure/summary")
def sure_summary(year_from: int = Query(2015, ge=1960, le=2100)):
    """Data status > Where sources disagree: for each measure with two or more sources, each country's
    latest year they share (from year_from): how many countries, the median gap, how many are over 20%,
    counts by mark, and the countries with the biggest gaps. Also "check our data": measures whose gaps
    look like our own mistake (a copy that does not match, or gaps too large to be a real dispute)."""
    def make():
        if not _have():
            return {"measures": [], "check": [], "year_from": year_from}
        found = rows("""
            SELECT a.*, i.name, i.unit, i.domain, e.short_name AS entity_name
            FROM source_agreement a JOIN indicators i USING (indicator_id) JOIN entities e USING (entity_id)
            WHERE a.year >= ?
            QUALIFY row_number() OVER (PARTITION BY a.indicator_id, a.entity_id ORDER BY a.year DESC) = 1""", [year_from])
        names = _names()
        by: dict[str, list] = {}
        for r in found:
            by.setdefault(r["indicator_id"], []).append(r)
        measures, check = [], []
        for ind, rs in by.items():
            graded = [r for r in rs if r["gap"] is not None and r["mark"] != "one"]
            gaps = [r["gap"] for r in graded]
            counts = {m: sum(r["mark"] == m for r in rs) for m in sureness.MARKS}
            srcs: list[str] = []
            copies_bad = copies_all = 0
            for r in rs:
                vals = json.loads(r["sources"])
                for s, _, _ in vals:
                    if s not in srcs:
                        srcs.append(s)
                for s, v, rep in vals:
                    if sureness.repeats(s, ind):
                        copies_all += 1
                        copies_bad += rep is None
            first = rs[0]
            pts = bool(first["in_points"])
            top = sorted(graded, key=lambda r: -r["gap"])[:8]
            m = {
                "indicator_id": ind, "name": first["name"], "unit": first["unit"], "domain": first["domain"],
                "in_points": pts, "sources": [{"source_id": s, "name": names.get(s, s)} for s in srcs],
                "countries": len(rs), "median_gap": median(gaps) if gaps else None,
                "over_20": sum(g > (2.0 if pts else 0.2) for g in gaps), "counts": counts,
                "differ": sureness.differ_why(ind), "kind": sureness.kind_for(ind),
                "top": [{"entity_id": r["entity_id"], "name": r["entity_name"], "year": r["year"], "gap": r["gap"],
                         "mark": r["mark"], "values": [[names.get(s, s), v, rep] for s, v, rep in json.loads(r["sources"])]}
                        for r in top],
            }
            measures.append(m)
            if m["differ"]:
                continue
            if copies_all >= 10 and copies_bad / copies_all > 0.25:
                check.append({"indicator_id": ind, "name": first["name"],
                              "why": f"one source should repeat another's figures, but differs in {copies_bad} of "
                                     f"{copies_all} countries: we may be reading a different series"})
            elif m["median_gap"] is not None and not pts and m["median_gap"] > CHECK_MEDIAN and len(gaps) >= 5:
                check.append({"indicator_id": ind, "name": first["name"],
                              "why": f"sources are {round(100 * m['median_gap'])}% apart for the middle country, more "
                                     "than a real dispute usually is: they may count different things or units"})
        # Most disputed first: the share of countries marked disputed, then some disagreement.
        measures.sort(key=lambda m: (-m["counts"]["disputed"] / max(m["countries"], 1),
                                     -m["counts"]["some"] / max(m["countries"], 1), m["name"]))
        return {"measures": measures, "check": check, "year_from": year_from}
    return _cached(f"summary:{year_from}", make)
