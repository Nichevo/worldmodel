"""Part 7 analysis tools: two periods, leaders and outcomes, if a supplier stopped, where a number came from,
100 people."""

from __future__ import annotations

from fastapi import HTTPException, Query

from worldmodel_api import analysis, userdata
from worldmodel_api.core import api, rows, split


def _span(s: str, name: str) -> tuple[int, int]:
    try:
        a, b = (int(x) for x in s.split("-", 1))
    except ValueError:
        raise HTTPException(422, f"{name} is two years like 1990-1999")
    if not 1700 <= a <= b <= 2200:
        raise HTTPException(422, f"{name}: years 1700 to 2200, first one first")
    return a, b


def _better() -> dict:
    return userdata.settings().get("discover_better") or {}


@api.get("/analysis/periods")
def analysis_periods(entity: str = "NZL", a: str = "1990-1999", b: str = "2010-2019", event: str | None = None,
                     indicators: str | None = None, peers: str | None = "oecd"):
    """One country or group's figures averaged over two spans of years (or the five years before and after an
    event), the change, which way is better, and the rank among a peer group in each span."""
    title = None
    if event:
        found = analysis.around_event(rows, event)
        if not found:
            raise HTTPException(404, f"No event {event}")
        entity, pa, pb, title = found["entity"], found["a"], found["b"], found["title"]
    else:
        pa, pb = _span(a, "a"), _span(b, "b")
    out = analysis.periods(rows, entity, pa, pb, split(indicators) or None, peers or None, _better())
    return {**out, "event": title}


@api.get("/analysis/leaders/{entity}")
def analysis_leaders(entity: str, peers: str | None = None):
    """Each leader's time in office: growth and inflation averages, the change in unemployment, debt and life
    expectancy, beside the same for peers over the same years."""
    return analysis.leaders(rows, entity, split(peers) or None, overrides=_better())


@api.get("/analysis/supplier")
def analysis_supplier(supplier: str = "CHN", stage: str = Query(...), year: int | None = None):
    """If one country stopped selling one sector stage: who leans on it most and who else sells it."""
    try:
        return analysis.supplier(rows, supplier.upper(), stage, year)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@api.get("/analysis/stages")
def analysis_stages():
    """Sector stages with trade by route stored, for the supplier picker."""
    have = {r["i"][3:] for r in rows("SELECT DISTINCT indicator_id AS i FROM series WHERE indicator_id LIKE 'sx\\_%' ESCAPE '\\' AND breakdown LIKE 'partner=%'")}
    from worldmodel_contract import sectors as S
    return {"stages": [{"id": st["id"], "name": st["name"], "sector": s["id"], "sector_name": s["name"]}
                       for s, st in S.stages() if st["id"] in have]}


@api.get("/analysis/source")
def analysis_source(entity: str, indicator: str, year: int, freq: str = "A"):
    """Where one value came from: every source's value for it, the one shown first, the series code, the
    vintage and when it was fetched, and the steps applied."""
    try:
        return analysis.provenance(rows, entity, indicator, year, freq)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@api.get("/analysis/hundred")
def analysis_hundred(entity: str = "world"):
    """The world (or a country or group) as 100 people."""
    return analysis.hundred(rows, entity)
