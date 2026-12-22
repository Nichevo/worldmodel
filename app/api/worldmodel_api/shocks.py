"""Big shocks on timelines: the typed-in shocks for an area (contract shocks.yaml) with the series
they are drawn on, as monthly points ready for the timeline and for lining the shocks up side by
side ("Compare the shocks"). The lining up itself is done in the browser (lib/shocks.ts), so the
same sums serve every chart that has event bands.

Everything is read from series already loaded: no downloads of its own.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from typing import Callable

from worldmodel_contract import catalogue

# read(indicator, entity) -> series rows (period_start, value, freq), oldest first
Read = Callable[[str, str], list[dict]]
# inflation(entity) -> {year: consumer price inflation %}
Inflation = Callable[[str], dict[int, float]]


def areas() -> list[dict]:
    return catalogue.shocks()["areas"]


def area(area_id: str) -> dict | None:
    return next((a for a in areas() if a["id"] == area_id), None)


def _names() -> dict[str, str]:
    return {e.entity_id: e.short_name or e.name for e in catalogue.entities().values()}


def slug(start: str, title: str) -> str:
    return f"{start}-{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')}"


def listing() -> dict:
    """Groups and areas for the pickers: each area's series choices, countries and how many shocks."""
    names = _names()
    cat = catalogue.shocks()
    return {"groups": cat["groups"],
            "areas": [{"id": a["id"], "name": a["name"], "group": a["group"], "title": a["title"], "measure": a["measure"],
                       "money": a["money"], "window": a["window"],
                       "choices": [{"label": c["label"], "indicator": c["indicator"], "unit": c.get("unit", "")} for c in a["choices"]],
                       "entities": [{"id": e, "name": names.get(e, e)} for e in a["entities"]],
                       "shocks": len(a["shocks"])} for a in cat["areas"]]}


# ----------------------------------------------------------------------------- series sums
def _ym(d) -> str:
    return str(d)[:7]


def monthly(rows: list[dict]) -> list[list]:
    """Series rows as [YYYY-MM, value] oldest first: monthly and quarterly figures as they are (a
    quarter on its first month), daily or weekly ones averaged over the month, yearly ones on
    January."""
    sums: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        v = r.get("value")
        if v is None:
            continue
        ps = r["period_start"]
        sums[_ym(ps) if r.get("freq", "M") != "A" else f"{str(ps)[:4]}-01"].append(float(v))
    return [[k, sum(vs) / len(vs)] for k, vs in sorted(sums.items())]


def chain(points: list[list]) -> list[list]:
    """Growth on the period before (%) chained into a level: 100 before the first period."""
    level, out = 100.0, []
    for ym, g in points:
        level *= 1 + g / 100
        out.append([ym, round(level, 4)])
    return out


def invert(points: list[list]) -> list[list]:
    """Local money per US dollar as US dollars per unit of local money."""
    return [[ym, 1 / v] for ym, v in points if v]


def price_level(inflation: dict[int, float]) -> dict[int, float]:
    """Each year's inflation compounded into a price level (first year = 1)."""
    level, out = 1.0, {}
    for y in sorted(inflation):
        level *= 1 + inflation[y] / 100
        out[y] = level
    return out


def _level_at(level: dict[int, float], ym: str) -> float | None:
    """The price level in a month, a year's level sitting on its middle (July) and straight
    lines between years; held flat before the first year and after the last."""
    if not level:
        return None
    t = int(ym[:4]) + (int(ym[5:7]) - 1) / 12
    ys = sorted(level)
    if t <= ys[0] + 0.5:
        return level[ys[0]]
    if t >= ys[-1] + 0.5:
        return level[ys[-1]]
    y0 = int(t - 0.5)
    a, b = level.get(y0), level.get(y0 + 1)
    if a is None or b is None:
        return a or b
    f = t - 0.5 - y0
    return a + (b - a) * f


def real(points: list[list], level: dict[int, float]) -> tuple[list[list], str | None]:
    """Points in money of the latest month shown (after inflation), and that month."""
    if not points or not level:
        return points, None
    last = points[-1][0]
    now = _level_at(level, last)
    out = []
    for ym, v in points:
        lv = _level_at(level, ym)
        if lv:
            out.append([ym, v * now / lv])
    return out, last


# ----------------------------------------------------------------------------- one area
def view(area_id: str, read: Read, inflation: Inflation, choice: int = 0, entity: str | None = None,
         money: str = "real") -> dict | None:
    """One area's timeline: the series (monthly points), its unit, and the shocks that apply to the
    country shown, each with its start, note, link and Big episode page."""
    a = area(area_id)
    if a is None:
        return None
    choice = max(0, min(choice, len(a["choices"]) - 1))
    c = a["choices"][choice]
    ent = entity if entity in a["entities"] else (a["entities"][0] if a["entities"] else c["entity"])
    pts = monthly(read(c["indicator"], ent))
    if a.get("chain") == "pct":
        pts = chain(pts)
    if a.get("invert"):
        pts = invert(pts)
    unit = c.get("unit", "")
    money_note = None
    if a["money"] != "none" and money == "real" and pts:
        who = "USA" if a["money"] == "usd" else ent
        pts, last = real(pts, price_level(inflation(who)))
        if last:
            money_note = (f"After inflation, in money of {last[:4]} (US consumer prices)" if a["money"] == "usd"
                          else f"After inflation, in money of {last[:4]} ({_names().get(ent, ent)}'s consumer prices)")
    names = _names()
    shocks = [{"id": slug(s["start"], s["title"]), "start": s["start"], "title": s["title"], "note": s["note"],
               "url": s.get("url"), "episode": s.get("episode"), "only": s["only"]}
              for s in a["shocks"] if not s["only"] or ent in s["only"]]
    return {"id": a["id"], "name": a["name"], "title": a["title"], "group": a["group"], "measure": a["measure"],
            "money": a["money"], "money_shown": money if a["money"] != "none" else "none", "money_note": money_note,
            "window": a["window"], "choice": choice, "choice_label": c["label"], "indicator": c["indicator"], "unit": unit,
            "chained": a.get("chain") == "pct", "inverted": bool(a.get("invert")),
            "entity": ent, "entity_name": names.get(ent, ent),
            "points": [[ym, round(v, 6)] for ym, v in pts], "shocks": shocks,
            "today": date.today().isoformat()[:7]}
