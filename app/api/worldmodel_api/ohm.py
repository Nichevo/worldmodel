"""OpenHistoricalMap beside Cliopatria on the history maps.

The border lines are drawn in the browser straight from OpenHistoricalMap's vector tiles; this
module answers from the ohm_states table (source ohm_states): how many states each border source
has year by year (the year bar's coverage strip) and one state's details for the click card,
with the Cliopatria state it matches by Wikidata id.
"""

from __future__ import annotations

from typing import Callable

Rows = Callable[..., list[dict]]

FIRST, LAST = -3400, 2030


def ohm_year(year: int) -> float:
    """The app's year (negative for BC, no year 0) as OpenHistoricalMap's decimal year at 1 July
    (astronomical: 0 is 1 BC, -499 is 500 BC)."""
    return (year + 1 if year < 0 else year) + 0.5


def coverage(rows: Rows, has: Callable[[str], bool], step: int = 10) -> dict:
    """Countries alive every `step` years in each source: OpenHistoricalMap's admin level 2 relations
    and Cliopatria's states (composites left out), on 1 July of the year."""
    years = list(range(FIRST - FIRST % step, LAST + 1, step))
    ohm = clio = [0] * len(years)
    if has("ohm_states"):
        got = {r["year"]: r["n"] for r in rows(f"""
            WITH y AS (SELECT unnest(range({years[0]}, {years[-1] + 1}, {step})) AS year)
            SELECT y.year, count(DISTINCT coalesce(o.wikidata, o.name_en)) AS n
            FROM y JOIN ohm_states o ON o.admin_level = 2
             AND o.from_dec <= (CASE WHEN y.year < 0 THEN y.year + 1 ELSE y.year END) + 0.5
             AND coalesce(o.to_dec, 1e9) > (CASE WHEN y.year < 0 THEN y.year + 1 ELSE y.year END) + 0.5
            GROUP BY y.year""")}
        ohm = [int(got.get(y, 0)) for y in years]
    if has("polities"):
        got = {r["year"]: r["n"] for r in rows(f"""
            WITH y AS (SELECT unnest(range({years[0]}, {years[-1] + 1}, {step})) AS year)
            SELECT y.year, count(DISTINCT p.name) AS n
            FROM y JOIN polities p ON NOT p.composite AND p.from_year <= y.year AND p.to_year >= y.year
            GROUP BY y.year""")}
        clio = [int(got.get(y, 0)) for y in years]
    return {"step": step, "years": years, "ohm": ohm, "clio": clio,
            "loaded": {"ohm": has("ohm_states"), "clio": has("polities")}}


def state(rows: Rows, has: Callable[[str], bool], osm_id: int) -> dict | None:
    """One OpenHistoricalMap state: names, dates as written, kind, Wikidata and Wikipedia, what began
    and ended it, the versions before and after it (same Wikidata id or name), and the Cliopatria
    state with the same Wikidata id alive at its start, if any."""
    if not has("ohm_states"):
        return None
    got = rows("SELECT * EXCLUDE (source_id, vintage) FROM ohm_states WHERE osm_id = ?", [osm_id])
    if not got:
        return None
    s = got[0]
    same = rows("""SELECT osm_id, start_date, end_date, from_dec FROM ohm_states
                   WHERE osm_id <> ? AND (wikidata = ? OR (? IS NULL AND name_en = ?)) ORDER BY from_dec""",
                [osm_id, s["wikidata"], s["wikidata"], s["name_en"]])
    s["before"] = next((r for r in reversed(same) if r["from_dec"] < s["from_dec"]), None)
    s["after"] = next((r for r in same if r["from_dec"] > s["from_dec"]), None)
    s["versions"] = len(same) + 1
    s["cliopatria"] = None
    if s["wikidata"] and has("polities"):
        year = int(s["from_dec"]) if s["from_dec"] >= 1 else int(s["from_dec"]) - 1
        c = rows("""SELECT polity_key, name, from_year, to_year FROM polities WHERE wikidata = ?
                    ORDER BY abs(from_year - ?) LIMIT 1""", [s["wikidata"], year])
        s["cliopatria"] = c[0] if c else None
    return s
