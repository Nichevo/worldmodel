"""Gas flaring: who burns off the most gas, which way it is going, and whether the big flares are
burning now.

Country figures are the World Bank Global Gas Flaring Tracker's (flare_bcm, flare_intensity,
yearly, from VIIRS). The flares are the map layer gas_flares (each flare's volume in its latest year
and the year before). Whether a flare is burning now comes from the plants-running watch
(plantheat), which watches the bigger flares with NASA FIRMS hot spots once a day: a big flare gone
quiet means the oil field or plant behind it stopped, or that its gas is now used or sold.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime

Rows = Callable[..., list[dict]]
KEY = ("NZL", "AUS", "USA", "GBR")
ATTRIBUTION = "World Bank Global Gas Flaring Tracker (GFMR, Colorado School of Mines EOG), CC BY 4.0; hot spots: NASA FIRMS"


def _have(q: Rows, table: str) -> bool:
    try:
        return bool(q("SELECT 1 FROM information_schema.tables WHERE table_name = ?", [table]))
    except Exception:  # noqa: BLE001 - no warehouse yet
        return False


def countries(q: Rows, most: int = 25) -> dict:
    """The biggest flaring countries in the latest year, with the year before and intensity, plus key countries.
    The world figure is the sum of the countries: the World and bloc totals the app works out are left out."""
    if not _have(q, "series"):
        return {"year": None, "rows": []}
    got = q("""SELECT s.entity_id, any_value(coalesce(e.short_name, e.name)) AS name, year(s.period_start) AS year, s.indicator_id, max(s.value) AS value
               FROM series s JOIN entities e USING (entity_id)
               WHERE s.indicator_id IN ('flare_bcm', 'flare_intensity') AND s.source_id = 'wb_gas_flaring' AND e.type = 'country'
               GROUP BY ALL""", [])
    if not got:
        return {"year": None, "rows": []}
    last = max(r["year"] for r in got if r["indicator_id"] == "flare_bcm") if any(r["indicator_id"] == "flare_bcm" for r in got) else None
    by: dict[str, dict] = {}
    for r in got:
        c = by.setdefault(r["entity_id"], {"entity_id": r["entity_id"], "name": r["name"] or r["entity_id"], "bcm": {}, "intensity": {}})
        (c["bcm"] if r["indicator_id"] == "flare_bcm" else c["intensity"])[int(r["year"])] = r["value"]
    rows = []
    for c in by.values():
        now, before = c["bcm"].get(last), c["bcm"].get(last - 1) if last else None
        first = c["bcm"].get(min(c["bcm"])) if c["bcm"] else None
        rows.append({"entity_id": c["entity_id"], "name": c["name"], "bcm": now, "bcm_before": before,
                     "change": None if not (now is not None and before) else round(now / before - 1, 3),
                     "first_year": min(c["bcm"]) if c["bcm"] else None, "bcm_first": first,
                     "intensity": c["intensity"].get(last) if last else None,
                     "line": [[y, round(v, 3)] for y, v in sorted(c["bcm"].items())]})
    rows.sort(key=lambda r: -(r["bcm"] or 0))
    keep = rows[:most] + [r for r in rows[most:] if r["entity_id"] in KEY]
    return {"year": last, "world": round(sum(r["bcm"] or 0 for r in rows), 2), "rows": keep}


def flares(q: Rows, country: str | None = None, most: int = 40, today: date | None = None) -> list[dict]:
    """The biggest flares (in one country), with last year against the year before and whether burning now."""
    if not _have(q, "layer_items"):
        return []
    from worldmodel_api import plantheat

    got = q("""SELECT item_id, any_value(name) AS name, any_value(entity_id) AS entity_id, any_value(size) AS bcm,
                      any_value(category) AS kind, any_value(lat) AS lat, any_value(lon) AS lon, any_value(props) AS props
               FROM layer_items WHERE layer_id = 'gas_flares' AND (? IS NULL OR entity_id = ?)
               GROUP BY item_id ORDER BY bcm DESC NULLS LAST LIMIT ?""", [country, country, most])
    today = today or datetime.now(UTC).date()
    d = plantheat.kept()
    out = []
    for r in got:
        try:
            p = json.loads(r["props"] or "{}")
        except ValueError:
            p = {}
        before = p.get("bcm_before")
        st = plantheat.status(d, f"gas_flares:{r['item_id']}", today) if (r["bcm"] or 0) >= plantheat.FLARE_MIN_BCM else {"state": "not watched"}
        out.append({"id": r["item_id"], "name": r["name"], "country": r["entity_id"], "kind": r["kind"], "lat": r["lat"], "lon": r["lon"],
                    "bcm": r["bcm"], "bcm_before": before, "year": p.get("year"), "first_year": p.get("first_year"),
                    "change": None if not (before and r["bcm"] is not None) else round(r["bcm"] / before - 1, 3),
                    "now": st.get("state"), "last_hot": st.get("last_hot")})
    return out


def board(q: Rows, country: str | None = None) -> dict:
    from worldmodel_api import plantheat

    d = plantheat.kept()
    return {"countries": countries(q), "flares": flares(q, country), "country": country,
            "days_kept": len(d["read"]), "last_read": d["read"][-1] if d["read"] else None, "attribution": ATTRIBUTION}
