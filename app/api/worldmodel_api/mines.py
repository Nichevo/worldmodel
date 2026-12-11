"""Big mines by metal (Sectors > Mines, the Biggest mines card on a metal's sector page) and how
long new mines take (contract mine_lead_times.yaml).

The mines are the build's merged 'big_mines' map layer (worldmodel_data/mines.py). A mine's share
of world output is its output over the world's mine output of its metal in the same year (the
sector stage's production figure: USGS's world total where it has one, else the sum of the
countries), only where the two are counted in the same unit."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date

from worldmodel_contract import mines as spec
from worldmodel_contract import sectors as sec
from worldmodel_api.sectors import Q, _layer_features, _names, _yearly

# Production units the share can be worked out from, as tonnes per unit.
TONNES = {"tonnes": 1.0, "t": 1.0, "metric tons": 1.0, "kg": 0.001, "kilograms": 0.001, "thousand tonnes": 1000.0,
          "kt": 1000.0, "million tonnes": 1e6, "mt": 1e6}
# The metals whose mine output the stage's production figure counts in the same way as the mines do
# (metal content); iron ore, coal and bauxite are counted as ore at both ends. Not lithium: USGS counts
# lithium content, the mines lithium carbonate equivalent.
SHARE_OK = {"copper", "gold", "silver", "zinc", "lead", "nickel", "cobalt", "molybdenum", "tin", "iron", "coal", "bauxite", "pgm"}


def _mines(q: Q) -> list[dict]:
    out = []
    for f in _layer_features(q, spec.LAYER_ID):
        p = dict(f.get("properties") or {})
        c = (f.get("geometry") or {}).get("coordinates") or [None, None]
        p["lon"], p["lat"] = c[0], c[1]
        if isinstance(p.get("series"), str):
            try:
                p["series"] = json.loads(p["series"])
            except json.JSONDecodeError:
                p["series"] = []
        p["also"] = [x for x in str(p.get("also") or "").split(",") if x]
        out.append(p)
    return out


def _world(q: Q, metals: set[str]) -> dict[str, dict[int, float]]:
    """World mine output in tonnes by year, for each metal whose sector stage has a production figure."""
    want: dict[str, tuple[str, float]] = {}
    for k in metals:
        m = spec.METALS.get(k) or {}
        found = sec.stage(m["stage"]) if m.get("stage") and k in SHARE_OK else None
        ind = sec.production_indicator(found[1]) if found else None
        if ind:
            want[k] = (ind, 1.0)
    if not want:
        return {}
    ids = sorted({i for i, _ in want.values()})
    ph = ", ".join("?" for _ in ids)
    try:
        units = {r["indicator_id"]: str(r["unit"] or "").strip().lower() for r in q(f"SELECT indicator_id, unit FROM indicators WHERE indicator_id IN ({ph})", ids)}
        summed: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
        for r in _yearly(q, ids):
            if r["v"] and r["v"] > 0:
                summed[r["ind"]][r["y"]] += r["v"]
        world: dict[str, dict[int, float]] = defaultdict(dict)
        for r in q(f"""SELECT indicator_id AS i, year(period_start) AS y, max(value) AS v FROM series
                       WHERE indicator_id IN ({ph}) AND entity_id = 'world' AND breakdown = '' AND variant = 'central'
                         AND freq = 'A' AND value > 0 GROUP BY 1, 2""", ids):
            world[r["i"]][r["y"]] = r["v"]
    except Exception:  # noqa: BLE001 - no warehouse yet
        return {}
    out: dict[str, dict[int, float]] = {}
    for k, (i, _) in want.items():
        per = TONNES.get(units.get(i, ""))
        if per is None:
            continue
        ys = {y: max(v, world.get(i, {}).get(y) or 0) for y, v in summed.get(i, {}).items()}
        out[k] = {y: v * per for y, v in ys.items()}
    return out


def _row(p: dict, names: dict[str, str], world: dict[str, dict[int, float]], this_year: int) -> dict:
    w = world.get(p.get("metal") or "", {}).get(p.get("year") or 0)
    share = round(100 * p["output"] / w, 2) if w and isinstance(p.get("output"), (int, float)) and p["output"] <= w else None
    return {"id": p.get("id"), "name": p.get("name"), "country": p.get("country"), "country_name": names.get(p.get("country") or "", p.get("country")),
            "metal": p.get("metal"), "also": p.get("also") or [], "output": p.get("output"), "year": p.get("year"),
            "unit": spec.METALS.get(p.get("metal") or "other", spec.METALS["other"])["unit"], "share": share,
            "owners": p.get("owners"), "operator": p.get("operator"), "opened": p.get("opened"), "closed": p.get("closed"),
            "years": p.get("years"), "status": p.get("status") or ("closed" if p.get("closed") else None), "kind": p.get("kind"),
            "rank": p.get("rank"), "series": p.get("series") or [], "note": p.get("note"), "found": p.get("found"),
            "wiki": p.get("wiki"), "lon": p.get("lon"), "lat": p.get("lat"), "stale": bool(p.get("year") and this_year - p["year"] > 3)}


def metals_list() -> list[dict]:
    return [{"id": k, "name": m["name"], "colour": m["colour"], "unit": m["unit"], "sector": m["sector"]} for k, m in spec.METALS.items()]


def mines(q: Q, metal: str | None = None, country: str | None = None, status: str | None = None, text: str | None = None,
          sort: str = "output", limit: int = 200) -> dict:
    """Mines (all metals, or one), biggest first; with counts by metal and the countries in the list."""
    names = _names(q)
    every = _mines(q)
    counts: dict[str, int] = defaultdict(int)
    for p in every:
        counts[p.get("metal") or "other"] += 1
    pick = [p for p in every if (not metal or p.get("metal") == metal or metal in p["also"])
            and (not country or p.get("country") == country)
            and (not status or (p.get("status") or "operating") == status)
            and (not text or text.lower() in f"{p.get('name')} {p.get('owners')} {p.get('operator')}".lower())]
    world = _world(q, {p.get("metal") for p in pick if p.get("metal")})
    this_year = date.today().year
    rows = [_row(p, names, world, this_year) for p in pick]
    keyf = {"output": lambda r: (r["metal"] != metal if metal else False, -(r["share"] or 0) if not metal else 0, -(r["output"] or -1)),
            "opened": lambda r: (r["opened"] is None, r["opened"] or 0), "years": lambda r: (r["years"] is None, -(r["years"] or 0)),
            "name": lambda r: str(r["name"] or "").lower()}.get(sort)
    if sort == "output" and not metal:
        rows.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0, -(r["share"] or 0)))
    elif keyf:
        rows.sort(key=keyf)
    in_list = sorted({r["country"] for r in rows if r["country"]})
    return {"total": len(rows), "rows": rows[:limit], "counts": dict(counts), "metals": metals_list(),
            "countries": [{"entity_id": c, "name": names.get(c, c)} for c in in_list],
            "stored": len(every), "sources": _sources()}


def _sources() -> list[str]:
    return [s["short"] for s in spec.SOURCES.values()]


def lead_times(q: Q) -> dict:
    """How long new mines take: by metal (with the stage split), by period, by country, and named examples."""
    names = _names(q)
    lt = spec.lead_times()
    src = lt.get("sources") or {}
    cite = lambda r: {**r, "source_name": src.get(r.get("source"), {}).get("name"), "source_url": src.get(r.get("source"), {}).get("url")}  # noqa: E731
    return {
        "parts": lt.get("parts") or [],
        "headline": cite(lt["headline"]) if lt.get("headline") else None,
        "by_metal": [cite({**r, "name": spec.METALS[r["metal"]]["name"], "colour": spec.METALS[r["metal"]]["colour"],
                           "sector": spec.METALS[r["metal"]]["sector"]}) for r in lt.get("by_metal", [])],
        "earlier": [cite({**r, "name": spec.METALS[r["metal"]]["name"]}) for r in lt.get("earlier", [])],
        "by_period": [cite(r) for r in lt.get("by_period", [])],
        "by_country": [cite({**r, "name": names.get(r["c"], r["c"])}) for r in lt.get("by_country", [])],
        "waiting": [cite({**r, "country_name": names.get(r["c"], r["c"]), "metal_name": spec.METALS[r["metal"]]["name"],
                          "years": r.get("years") or ((r["started"] - r["found"]) if r.get("started") and r.get("found") else None),
                          "waiting_so_far": (date.today().year - r["found"]) if r.get("found") and not r.get("started") and not r.get("years") else None})
                    for r in lt.get("waiting", [])],
        "sources": [{"id": k, **v} for k, v in src.items()],
    }


def for_sector(q: Q, sector_id: str, top: int = 10) -> dict | None:
    """The sector page's mine cards: its metals' biggest mines and how long a new mine takes."""
    metals = spec.metal_for_sector(sector_id)
    if not metals:
        return None
    lt = lead_times(q)
    got = mines(q, metal=metals[0], limit=top)
    return {"metal": metals[0], "metal_name": spec.METALS[metals[0]]["name"], "unit": spec.METALS[metals[0]]["unit"],
            "mines": got["rows"], "total": got["total"], "stored": got["stored"],
            "lead": next((r for r in lt["by_metal"] if r["metal"] in metals), None),
            "earlier": [r for r in lt["earlier"] if r["metal"] in metals],
            "waiting": [r for r in lt["waiting"] if r["metal"] in metals],
            "headline": lt["headline"], "parts": lt["parts"]}
