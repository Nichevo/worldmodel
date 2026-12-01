"""The map's card for a clicked port or chokepoint: one answer that gathers what the app keeps
about it from several tables, so the card needs one ask. Each part is left out (None or
empty) when its table is missing or holds nothing for this place, and `missing` says which.

Ports: ships a week against normal (traffic_weekly), the weeks with something going on
(port_cause_weeks), goods and partners (port_goods), the labour agreement on strike watch
(contract port_labour.yaml) and any logged call on it (predictions strike_key), the ports its
ships sail on to (port_links), the biggest ship it takes (World Port Index), the biggest hit
kept (traffic_impacts). Chokepoints: ships a day by kind against a year before
(chokepoint_traffic), the countries whose trade leans on it (whatif) and the biggest hit kept.
The live part (ships due, arrived on time, time in port) is added by the route, which holds
the live ship store."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Callable

from worldmodel_api import ports as pressure

Q = Callable[[str, list], list[dict]]
WEEKS = 48  # weeks drawn on the card's chart


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat2 - lat1) * 111.2
    dx = (lon2 - lon1) * 111.2 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def _safe(fn, default):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - an older warehouse, or a part that failed: the rest of the card still shows
        return default


def wpi_near(q: Q, lat: float | None, lon: float | None, km: float = 10.0) -> dict | None:
    """The World Port Index port nearest a place, within km: its size limits and UN/LOCODE."""
    if lat is None or lon is None:
        return None
    best, best_d = None, km
    for p in pressure._layer_props(q, "ports_all").values():
        if p.get("lat") is None or p.get("lon") is None:
            continue
        d = _km(lat, lon, p["lat"], p["lon"])
        if d <= best_d:
            best, best_d = p, d
    if not best:
        return None
    return {"name": best.get("name"), "locode": best.get("locode"), "size": best.get("size"), "depth": best.get("depth"),
            "max_len": best.get("max_len"), "max_beam": best.get("max_beam"), "max_draft": best.get("max_draft"),
            "km": round(best_d, 1)}


def _weekly(weeks: list[dict]) -> dict:
    """The last full week and the last four against normal, from a place's weekly rows."""
    rows = [w for w in weeks if w.get("value") is not None]
    if not rows:
        return {}
    last = rows[-1]
    four = [w for w in rows[-4:] if w.get("normal")]
    v, n = sum(w["value"] for w in four), sum(w["normal"] for w in four)
    return {"week": last["week"], "value": last["value"], "normal": last.get("normal"),
            "vs_normal": round(100 * (v / n - 1), 1) if four and n else None,
            "weeks_vs": len(four)}


def _goods(q: Q, port_id: str) -> dict | None:
    from worldmodel_api import port_goods

    keys = port_goods.for_port_id(q, port_id)
    if not keys:
        return None
    best = None
    for k in keys:
        d = port_goods.port(q, k, top=4)
        if d and (best is None or d.get("kind") == "sea"):
            best = d
    if not best:
        return None
    val = best["measure"] == "value"

    def size(r):
        return (r.get("in_v") or 0) + (r.get("out_v") or 0) if val else (r.get("in_t") or 0) + (r.get("out_t") or 0)
    goods = sorted(best["goods"], key=lambda r: -size(r))[:4]
    partners = sorted(best["partners"], key=lambda r: -size(r))
    total = sum(size(r) for r in partners) or None
    return {"key": best["key"], "name": best["name"], "measure": best["measure"], "currency": best.get("currency"),
            "from": best["from"], "to": best["to"], "source": best.get("source"),
            "goods": [{"id": g["id"], "name": g["name"], "size": size(g), "in": g.get("in_v" if val else "in_t"),
                       "out": g.get("out_v" if val else "out_t")} for g in goods],
            "partners": [{"id": p["id"], "name": p["name"], "share": round(100 * size(p) / total, 1) if total else None}
                         for p in partners[:4]]}


def _strike(q: Q, port_id: str) -> dict | None:
    from worldmodel_api import port_causes, predictions

    watch = port_causes.strike_watch(q)
    a = next((x for x in watch["agreements"] if port_id in (x.get("port_ids") or [])), None)
    if not a:
        return None
    calls = [p for p in predictions.items() if p.get("strike_key") == a["id"] and not p.get("outcome")]
    calls.sort(key=lambda p: p.get("due") or "")
    c = calls[0] if calls else None
    return {"id": a["id"], "name": a["name"], "union": a.get("union"), "end": a.get("end"), "days_to_end": a.get("days_to_end"),
            "status": a.get("status_name"), "chance": a["chance"], "level": a["level"],
            "call": {"id": c["id"], "question": c["question"], "chance": c.get("chance"), "due": c["due"]} if c else None}


def _why(cause_weeks: list[dict], since: str) -> dict | None:
    """What went on lately (the last four weeks): days of each kind summed."""
    recent = [w for w in cause_weeks if w["week"] >= since]
    if not recent:
        return None
    days = {}
    for w in recent:
        for k in ("strike", "storm", "wind", "swell", "rain", "holiday"):
            if w.get(k):
                days[k] = days.get(k, 0) + int(w[k])
    return {"since": since, "days": days} if days else None


def _biggest(impacts: list[dict]) -> dict | None:
    clear = [i for i in impacts if i.get("clear") and i.get("worst_pct") is not None]
    if not clear:
        return None
    i = min(clear, key=lambda i: i["worst_pct"])
    return {"title": i["title"], "hazard": i["hazard"], "start": i["start_date"], "worst_pct": i["worst_pct"],
            "lost_calls": i.get("lost_calls"), "recover_days": i.get("recover_days")}


def port(q: Q, ident: str) -> dict:
    """A PortWatch port's card."""
    p = pressure.place(q, "port", ident, start=date.today().year - 2)
    weeks = p.get("weeks") or []
    shown = weeks[-WEEKS:]
    since = shown[0]["week"] if shown else (date.today() - timedelta(days=7 * WEEKS)).isoformat()
    bands = [w for w in p.get("cause_weeks") or [] if w["week"] >= since]
    four = (date.fromisoformat(shown[-1]["week"]) - timedelta(days=21)).isoformat() if shown else since
    out = {
        "kind": "port", "id": ident, "name": p.get("name") or ident, "entity_id": p.get("entity_id"), "lat": p.get("lat"),
        "lon": p.get("lon"), "top": p.get("top"),
        "now": _weekly(weeks), "weeks": [{"week": w["week"], "value": w["value"], "normal": w["normal"]} for w in shown],
        "bands": [{"week": w["week"], "cause": w["cause"]} for w in bands if w["cause"] in ("strike", "storm", "weather")],
        "why": _why(p.get("cause_weeks") or [], four),
        "year": {"calls": p.get("year_calls"), "import_t": p.get("year_import_t"), "export_t": p.get("year_export_t")}
        if p.get("year_calls") else None,
        "mix": p.get("mix") or [],
        "links": [{"id": x["port_id"], "name": x["name"], "days": x["days"], "share": x["share"]}
                  for x in (p.get("links") or []) if x["direction"] == "out"][:4],
        "biggest": _biggest(p.get("impacts") or []),
    }
    out["goods"] = _safe(lambda: _goods(q, ident), None)
    out["strike"] = _safe(lambda: _strike(q, ident), None)
    out["limits"] = _safe(lambda: wpi_near(q, out["lat"], out["lon"]), None)
    return out


def chokepoint(q: Q, ident: str, name: str | None = None) -> dict:
    """A chokepoint's card: ships a day by kind, the last 30 days against the same days a year before."""
    from worldmodel_api import transport, whatif

    p = pressure.place(q, "chokepoint", ident, start=date.today().year - 2)
    name = p.get("name") if p.get("name") and p.get("name") != ident else (name or ident)
    out = {"kind": "chokepoint", "id": ident, "name": name, "weeks": [], "by_kind": [], "now": {}}
    if pressure._has(q, "chokepoint_traffic"):
        last = q("SELECT max(day) AS d FROM chokepoint_traffic WHERE chokepoint_id = ?", [ident])[0]["d"]
        if last:
            a, b = last - timedelta(days=29), last - timedelta(days=365)
            cols = (("transits", "All ships"), ("container", "Container"), ("tankers", "Tanker"), ("dry_bulk", "Dry bulk"),
                    ("cargo", "General cargo"), ("capacity", "Cargo (t)"))
            got = q(f"""SELECT {', '.join(f'avg({c}) FILTER (WHERE day >= ?) AS {c}_now, avg({c}) FILTER (WHERE day BETWEEN ? AND ?) AS {c}_was'
                                          for c, _ in cols)}
                        FROM chokepoint_traffic WHERE chokepoint_id = ?""",
                    [x for _ in cols for x in (a, b - timedelta(days=29), b)] + [ident])[0]
            rows = []
            for c, label in cols:
                now, was = got[f"{c}_now"], got[f"{c}_was"]
                rows.append({"kind": c, "name": label, "now": round(now, 1) if now is not None else None,
                             "was": round(was, 1) if was is not None else None,
                             "change": round(100 * (now / was - 1), 1) if now is not None and was else None})
            out["now"] = {**rows[0], "as_of": last.isoformat()}
            out["by_kind"] = [r for r in rows[1:] if r["now"] is not None]
            pts = transport.chokepoint(q, ident, date.today().year - 2)["points"]
            out["weeks"] = [{"week": x["week"], "value": x["transits"]} for x in pts][-WEEKS:]
    out["biggest"] = _biggest(p.get("impacts") or [])
    since = out["weeks"][0]["week"] if out["weeks"] else None
    out["bands"] = [{"start": i["start_date"], "end": i["end_date"], "title": i["title"]}
                    for i in p.get("impacts") or [] if since and (i["end_date"] or i["start_date"]) >= since][-4:]
    lean = _safe(lambda: whatif.chokepoint(q, name, limit=5), {})
    out["leans"] = [{"id": r["entity_id"], "name": r["name"], "share": round(100 * r["share"], 1)} for r in lean.get("rows") or []]
    out["leans_year"] = lean.get("year")
    return out


def live_part(history: dict | None) -> dict | None:
    """From a port's live history (schedules.port_history): arrived on time, time in port, ships due in 48 hours."""
    if not history or not history.get("port"):
        return None
    s = history.get("summary") or {}
    import time
    now = time.time()
    due = [c for c in history.get("coming") or [] if (c.get("arr_now") or 0) <= now + 48 * 3600]
    on_time = None
    if s.get("arrivals"):
        on_time = round(100 * (s["arrivals"] - s["arr_late"] - s["arr_early"]) / s["arrivals"])
    return {"id": history["port"]["id"], "name": history["port"].get("name"), "list": history["port"].get("list"),
            "days": history.get("days"), "arrivals": s.get("arrivals"), "on_time_pct": on_time, "late": s.get("arr_late"),
            "stay_median_h": s.get("stay_median_h"), "in_port_now": s.get("in_port_now"),
            "due": [{"ship": c.get("ship"), "at": c.get("arr_now"), "late_h": c.get("arr_late_h"), "from": c.get("came_from"),
                     "id": c.get("id")} for c in due[:5]],
            "due_count": len(due), "due_late": sum(1 for c in due if (c.get("arr_late_h") or 0) > 2)}
