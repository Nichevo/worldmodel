"""Big shocks on timelines: the shocks typed in for each area and the series they sit on, for the
timeline with shock bands and the "Compare the shocks" view (shocks lined up at their start)."""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException, Query

from worldmodel_api import shocks
from worldmodel_api.core import api, rows
from worldmodel_api.routes.data import _series


def _read(indicator: str, entity: str) -> list[dict]:
    return _series(indicator, entity, None, None, None, None, "", "central", False, None)


def _inflation(entity: str) -> dict[int, float]:
    got = rows("""SELECT year(s.period_start) AS y, s.value AS v FROM series s
                  LEFT JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
                  WHERE s.indicator_id = 'inflation' AND s.entity_id = ? AND s.breakdown = '' AND s.variant = 'central'
                    AND s.freq = 'A' AND s.status = 'E' AND s.value IS NOT NULL
                  QUALIFY row_number() OVER (PARTITION BY s.period_start ORDER BY r.rank NULLS LAST) = 1
                  ORDER BY 1""", [entity])
    return {r["y"]: r["v"] for r in got}


@api.get("/shocks")
def shocks_list():
    """The areas that have shocks typed in (oil, gas, food, share markets, exchange rates, inflation…),
    by group, with the series each can show and the countries offered."""
    return shocks.listing()


@api.get("/shocks/{area_id}")
def shocks_area(area_id: str, choice: int = Query(0, ge=0, le=20), entity: str | None = None,
                money: Literal["real", "nominal"] = "real"):
    """One area's timeline: monthly points of the series chosen (after inflation unless money=nominal,
    where the area is money), and the shocks that apply to the country shown, with their notes."""
    got = shocks.view(area_id, _read, _inflation, choice, entity, money)
    if got is None:
        raise HTTPException(404, f"no shock area {area_id}")
    return got
