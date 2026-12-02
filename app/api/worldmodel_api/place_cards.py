"""The map's richer cards for a clicked airport (one ask): its busy hours against its limit or record
(airbusy, for airports on the busy-hours list), where its flights go (flightlists, Routes flown),
passengers each year (airport_traffic), how late the flights looked up from plane cards were here
(flightinfo history) and the weather model that has been most right near it (forecast_skill).
Each part is None when nothing is kept for this airport."""

from __future__ import annotations

from typing import Callable

Q = Callable[[str, list], list[dict]]


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - one missing part leaves the rest of the card
        return default


def airport(q: Q, codes: list[str], lat: float | None, lon: float | None, settings: dict | None = None, plane_store=None) -> dict:
    from worldmodel_api import airbusy, flightinfo, flightlists, flightpatterns, forecast_skill, transport

    codes = [c.strip().upper() for c in codes if c and c.strip()]
    icao = next((c for c in codes if len(c) == 4), codes[0] if codes else "")

    def busy():
        lim, gates = airbusy.limits(), airbusy._read(airbusy.root() / "gates.json", {})
        a = next((x for x in airbusy.airports(q, settings) if x["icao"] in codes or (x.get("iata") or "").upper() in codes), None)
        if not a:
            return None
        s = airbusy._summary(a, lim, gates)
        if not s.get("days"):
            return None
        out = {k: s.get(k) for k in ("icao", "per_day", "peak_hour", "peak_flights", "record_hour", "hourly_limit", "annual_limit",
                                     "slot_level", "use", "against", "curfew", "gates", "stands", "days")}
        store = airbusy._read(airbusy.root() / f"{a['icao']}.json", {})
        pr = airbusy.profile(airbusy.local_days(store, airbusy._tz(a["tz"])))
        out["hours"] = pr["weekday"]  # average flights each local hour on weekdays, last 4 weeks
        out["weekend_hours"] = pr["weekend"]
        out["curfew_hours"] = airbusy.curfew_hours(s.get("curfew"))
        return out

    def delays():
        """Europe: EUROCONTROL's latest month (flights a day, arrival delay for want of capacity); the US:
        the FAA's status now (ground stops, delay programmes)."""
        from worldmodel_api import airbusy as ab

        out: dict = {}
        euro = ab._read(ab.root() / "eurocontrol.json", {}).get(icao) or {}
        if euro:
            month = max(euro)
            out["europe"] = {"month": month, **euro[month]}
        iata = next((c for c in codes if len(c) == 3), None)
        if iata and (icao.startswith("K") or icao.startswith("P")) and (settings or {}).get("airport_delays_fetch", True):
            f = ab.faa_now()
            out["faa"] = {"now": f["airports"].get(iata, []), "error": f.get("error")}
        return out or None

    def routes():
        if not icao:
            return None
        r = flightlists.airport(q, icao, 7)
        if not r.get("destinations"):
            return None
        r["top_domestic"], r["top_international"] = r["top_domestic"][:6], r["top_international"][:8]
        return {"days": r["days"], "departures_per_day": r["departures_per_day"], "arrivals_per_day": r["arrivals_per_day"],
                "destinations": r["destinations"][:5], "countries": r["countries"][:4],
                "domestic": r["top_domestic"], "international": r["top_international"],
                "domestic_per_day": r["domestic_per_day"], "international_per_day": r["international_per_day"],
                "domestic_routes": r["domestic_routes"], "international_routes": r["international_routes"],
                "long": r["long"], **flightlists.airport_more(icao, 7)}

    years = _safe(lambda: transport.airport(q, codes), {"years": []})
    ys = [y for y in years.get("years") or [] if y.get("passengers")]
    skill = _safe(lambda: forecast_skill.near(lat, lon) if lat is not None and lon is not None else None)
    return {
        "codes": codes, "busy": _safe(busy), "routes": _safe(routes), "years": ys[-8:], "delays": _safe(delays),
        "lateness": _safe(lambda: flightinfo.airport_lateness(plane_store, codes) if plane_store is not None else None),
        "skill": skill if skill and skill.get("best") else None,
        "timetable": _safe(lambda: flightpatterns.card_summary(icao) if icao else None),
    }
