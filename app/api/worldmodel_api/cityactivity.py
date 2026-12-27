"""How busy a city is through the day: its hourly counting places, each set against its own average.

A place is a road counting site that counts by the hour (England's WebTRIS, Transport for NSW) or a camera of the
counting trial (camtrial.py). New Zealand's state highway sites count by the day only: they are listed (for their
day-of-week pattern) but cannot fill the hour squares.

Each place is compared only with itself, as the Bangkok camera map did: its "average" is the mean over the
weekday hours 06:00 to 21:59 of the days kept, and every hour is a percentage above or below that. So a red square
means busier than this place usually is in the daytime, not busier than another place.
"""

from __future__ import annotations

from datetime import date
from statistics import mean, pstdev

from worldmodel_api import camtrial, roads
from worldmodel_contract import suburbs as S

FIRST, LAST = 6, 21          # hours shown (06:00 to 21:59)
HOURS = list(range(FIRST, LAST + 1))
DAYS_KEPT = 56               # the last eight weeks make the averages
GRID_DAYS = 7                # rows of squares: the latest seven days with figures
ODD = 2.5                    # an hour this many spreads from the same hour on other days is marked unusual
NEAR_KM = 3.0                # a suburb takes the colour of a counting place this close to its middle
WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _road_sites(within: tuple[float, float, float] | None = None) -> list[dict]:
    out = []
    for src, (sites, data) in roads._sources().items():
        hourly = roads.SOURCES[src]["hourly"]
        for sid, s in sites.items():
            if within and S.km_between(within[0], within[1], float(s["lat"]), float(s["lon"])) > within[2]:
                continue
            days = data.get(sid) or {}
            if hourly:
                days = {d: list(v.get("v") or []) + [None] * (24 - len(v.get("v") or [])) for d, v in days.items() if any(v.get("v") or [])}
            out.append({"id": f"{src}:{sid}", "name": s.get("name"), "about": s.get("description"), "kind": "road",
                        "lat": s["lat"], "lon": s["lon"], "unit": "vehicles an hour" if hourly else "vehicles a day",
                        "hourly": hourly, "days": days, "source": roads.SOURCES[src]["name"]})
    return out


def all_sites(within: tuple[float, float, float] | None = None) -> list[dict]:
    """Every counting place (or only those within km of lat, lon)."""
    cams = [dict(c, hourly=True) for c in camtrial.hourly_sites()]
    if within:
        cams = near(cams, *within)
    return cams + _road_sites(within)


def near(sites: list[dict], lat: float, lon: float, km: float) -> list[dict]:
    return [s for s in sites if S.km_between(lat, lon, float(s["lat"]), float(s["lon"])) <= km]


def _recent(days: dict) -> list[str]:
    keys = sorted(days)
    if not keys:
        return []
    last = date.fromisoformat(keys[-1])
    return [d for d in keys if (last - date.fromisoformat(d)).days < DAYS_KEPT]


def _weekend(d: str) -> bool:
    return date.fromisoformat(d).weekday() >= 5


def base(days: dict, keys: list[str]) -> float | None:
    """The place's own daytime weekday average (all days when it has no weekdays yet)."""
    for pick in (lambda d: not _weekend(d), lambda d: True):
        vals = [v for d in keys if pick(d) for h, v in enumerate(days[d]) if FIRST <= h <= LAST and v is not None]
        if vals and mean(vals) > 0:
            return mean(vals)
    return None


def _pct(v: float | None, b: float | None) -> int | None:
    return None if v is None or not b else round(100 * (v / b - 1))


def profile(days: dict, keys: list[str], b: float, weekend: bool) -> list[int | None]:
    """Per cent against the place's average for each shown hour, averaged over weekdays or weekend days."""
    sel = [d for d in keys if _weekend(d) == weekend]
    out = []
    for h in HOURS:
        vals = [days[d][h] for d in sel if days[d][h] is not None]
        out.append(_pct(mean(vals), b) if vals else None)
    return out


def summary(site: dict) -> dict:
    """A place's figures for the map and the day curve (no squares)."""
    keys = _recent(site["days"]) if site.get("hourly") else []
    b = base(site["days"], keys) if keys else None
    out = {k: site.get(k) for k in ("id", "name", "about", "kind", "lat", "lon", "unit", "source", "hourly", "image")}
    out["days"] = len(keys)
    out["average"] = round(b, 1) if b else None
    if b:
        out["weekday"] = profile(site["days"], keys, b, False)
        out["weekend"] = profile(site["days"], keys, b, True)
        out["peak_hour"] = _peak(out["weekday"])
        am, pm = out["weekday"][7 - FIRST:10 - FIRST], out["weekday"][16 - FIRST:19 - FIRST]
        am_v, pm_v = [x for x in am if x is not None], [x for x in pm if x is not None]
        out["am_pm"] = (None if not am_v or not pm_v else "am" if mean(am_v) - mean(pm_v) >= 10
                        else "pm" if mean(pm_v) - mean(am_v) >= 10 else "even")
    elif site["days"] and not site.get("hourly"):
        by: dict[int, list[float]] = {}
        for d, v in site["days"].items():
            by.setdefault(date.fromisoformat(d).weekday(), []).append(float(v))
        out["by_weekday"] = [round(mean(by[i])) if by.get(i) else None for i in range(7)]
    return out


def _peak(prof: list[int | None]) -> int | None:
    best = max(((v, i) for i, v in enumerate(prof) if v is not None), default=None)
    return HOURS[best[1]] if best else None


def squares(site: dict) -> dict:
    """The place's last seven days hour by hour (per cent against its own average), with unusual hours marked,
    and its average weekday and weekend."""
    keys = _recent(site["days"])
    b = base(site["days"], keys) if keys else None
    out = summary(site)
    if not b:
        out["rows"] = []
        return out
    days = site["days"]
    rows = []
    for d in keys[-GRID_DAYS:]:
        we = _weekend(d)
        others = [k for k in keys if k != d and _weekend(k) == we]
        cells = []
        for h in HOURS:
            v = days[d][h]
            same = [days[k][h] for k in others if days[k][h] is not None]
            odd = False
            if v is not None and len(same) >= 3:
                sd = pstdev(same)
                odd = abs(v - mean(same)) > ODD * max(sd, 0.1 * b)
            cells.append({"pct": _pct(v, b), "v": None if v is None else round(v, 1), "odd": odd})
        dt = date.fromisoformat(d)
        rows.append({"day": d, "label": f"{WD[dt.weekday()]} {dt.day}", "cells": cells})
    out["rows"] = rows
    return out


def quiet(site: dict, need: int = 2, start: int = 7, end: int = 18, weekend: bool = False) -> list[dict]:
    """The quietest stretches of `need` hours between start and end (end hour not included), on weekdays or weekend
    days: how far under the place's average each is, and on how many days it was quieter than that day's own
    start-to-end average."""
    keys = [d for d in _recent(site["days"]) if _weekend(d) == weekend]
    b = base(site["days"], _recent(site["days"])) if keys else None
    if not b or need < 1 or end - start < need:
        return []
    days = site["days"]
    out = []
    for s in range(max(start, 0), min(end, 24) - need + 1):
        span = range(s, s + need)
        vals = [days[d][h] for d in keys for h in span if days[d][h] is not None]
        if not vals:
            continue
        held = total = 0
        for d in keys:
            w = [days[d][h] for h in span if days[d][h] is not None]
            day = [days[d][h] for h in range(start, end) if days[d][h] is not None]
            if w and day:
                total += 1
                held += mean(w) < mean(day)
        out.append({"from": s, "to": s + need, "pct": _pct(mean(vals), b), "held": held, "of": total})
    out.sort(key=lambda r: (r["pct"] if r["pct"] is not None else 999, -r["held"]))
    return out[:3]


def city(lat: float, lon: float, km: float, suburbs: list[dict] | None = None) -> dict:
    """A city's counting places, the whole city's day (the mean of its hourly places), and which place each
    suburb takes its colour from."""
    places = [summary(s) for s in all_sites((lat, lon, km * 1.25))]
    hourly = [p for p in places if p.get("weekday")]

    def curve(part: str) -> list[float | None]:
        out = []
        for i in range(len(HOURS)):
            vals = [p[part][i] for p in hourly if p.get(part) and p[part][i] is not None]
            out.append(round(mean(vals), 1) if vals else None)
        return out

    link: dict[str, str] = {}
    for f in suburbs or []:
        p = f["properties"]
        best = min(((S.km_between(p["lat"], p["lon"], q["lat"], q["lon"]), q["id"]) for q in hourly), default=None)
        if best and best[0] <= NEAR_KM:
            link[p["id"]] = best[1]
    return {"hours": HOURS, "places": places, "hourly_count": len(hourly),
            "curve": {"weekday": curve("weekday"), "weekend": curve("weekend")}, "suburb_place": link}


def site(site_id: str) -> dict | None:
    if site_id.startswith("cam:"):
        return next((dict(c, hourly=True) for c in camtrial.hourly_sites() if c["id"] == site_id), None)
    src, _, sid = site_id.partition(":")
    if src not in roads.SOURCES:
        return None
    sites, _data = roads._sources()[src]
    s = sites.get(sid)
    if not s:
        return None
    return next((x for x in _road_sites((float(s["lat"]), float(s["lon"]), 0.01)) if x["id"] == site_id), None)
