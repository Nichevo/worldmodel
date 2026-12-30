"""How busy a city is through the day: its hourly counting places, each set against its own average.

A place is a road counting site that counts by the hour (England's WebTRIS, Transport for NSW), a stretch of New
Zealand motorway or highway with a live speed (roadspeeds.py), or a camera whose vehicles are
counted here (camcounts.py, or a trial of a few: camtrial.py). New
Zealand's state highway sites count by the day or only have yearly averages: they are listed for those but cannot
fill the hour squares.

Each place is compared only with itself, as the Bangkok camera map did: its "average" is the mean over the
weekday hours 06:00 to 21:59 of the days kept, and every hour is a percentage above or below that. So a red square
means busier than this place usually is in the daytime, not busier than another place. A stretch with a speed is
measured by the time it takes to drive it, so "above its average" means slower than usual; it also carries its speed
against full speed, which can be set beside another stretch's. Its days are not dates but a usual week (Monday to
Sunday) of one kind: term time, school holidays or the Christmas break.
"""

from __future__ import annotations

from datetime import date
from statistics import mean, pstdev

import numpy as np

from worldmodel_api import camcounts, camtrial, roads, roadspeeds
from worldmodel_api.cameras import CAMERAS, REGIONS
from worldmodel_contract import local, nzdays
from worldmodel_contract import suburbs as S

FIRST, LAST = roadspeeds.FIRST, roadspeeds.LAST  # hours shown (06:00 to 21:59)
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
        inside = [sid for sid, s in sites.items()
                  if not within or S.km_between(within[0], within[1], float(s["lat"]), float(s["lon"])) <= within[2]]
        if src == "nzta":
            out += [{"id": f"nzta:{s['ref']}", "name": s.get("name"), "about": None, "kind": "road", "lat": s["lat"], "lon": s["lon"], "unit": "vehicles a day",
                     "hourly": False, "days": s["days"], "yearly": s["yearly"], "year": s["year"], "source": roads.SOURCES[src]["name"]}
                    for s in roads.nzta_places(inside) if s["days"] or s["yearly"]]
            continue
        for sid in inside:
            s = sites[sid]
            days = data.get(sid) or {}
            if hourly:
                days = {d: list(v.get("v") or []) + [None] * (24 - len(v.get("v") or [])) for d, v in days.items() if any(v.get("v") or [])}
            out.append({"id": f"{src}:{sid}", "name": s.get("name"), "about": s.get("description"), "kind": "road",
                        "lat": s["lat"], "lon": s["lon"], "unit": "vehicles an hour" if hourly else "vehicles a day",
                        "hourly": hourly, "days": days, "source": roads.SOURCES[src]["name"]})
    return out


def road_counters(within: tuple[float, float, float]) -> list[dict]:
    """New Zealand's road counters within km of a place."""
    return [s for s in _road_sites(within) if s["id"].startswith("nzta:")]


def km_to_points(lat: float, lon: float, pts: np.ndarray) -> np.ndarray:
    """How far each of these [lon, lat] points is from one place (flat sums: fine within a city)."""
    dx = (pts[:, 0] - lon) * 111.32 * np.cos(np.radians(lat))
    return np.sqrt(dx**2 + ((pts[:, 1] - lat) * 110.95) ** 2)


def km_to_line(lat: float, lon: float, line: list) -> float:
    """How near a place a road comes: to the nearest of its line's points (they are a few hundred metres apart)."""
    return float(km_to_points(lat, lon, np.array([p for part in line for p in part], dtype=float)).min())


def speed_sites(within: tuple[float, float, float] | None = None, week: str | None = None) -> list[dict]:
    """The stretches of road with a live speed (those that come within km of lat, lon), in this kind of week."""
    return roadspeeds.SPEEDS.sites((lambda line: km_to_line(within[0], within[1], line) <= within[2]) if within else None, week)


def camera_sites(week: str | None = None, others: bool = True) -> list[dict]:
    """The cameras being counted (in this kind of week), those of a trial that are not among them, and NZTA's other
    working cameras: nothing is counted in those, but their picture can be looked at."""
    cams = camcounts.sites(week)
    have = {c["id"] for c in cams}
    cams += [dict(c, hourly=True) for c in camtrial.hourly_sites() if c["id"] not in have]
    have |= {c["id"] for c in cams}
    for c in CAMERAS.kept("nzta") if others and local.load_settings().get("live_cameras", True) else []:
        p, (lon, lat) = c["properties"], c["geometry"]["coordinates"]
        if p.get("image") and not p.get("offline") and f"cam:{p['id']}" not in have:
            cams.append({"id": f"cam:{p['id']}", "name": p.get("name"), "about": p.get("about"), "kind": "camera", "hourly": True, "lat": lat, "lon": lon,
                         "unit": "vehicles in view", "days": {}, "source": "NZTA camera", "image": p["image"], "counted": False})
    return cams


def all_sites(within: tuple[float, float, float] | None = None, week: str | None = None) -> list[dict]:
    """Every counting place (or only those within km of lat, lon)."""
    speeds = speed_sites(within, week)
    # Without a choice the cameras follow the roads' kind of week, so both are of the same days.
    cams = camera_sites(week or (speeds[0].get("week") if speeds else None), not within or in_box(within[1], within[0], REGIONS["nzta"]))
    if within:
        cams = near(cams, *within)
    return cams + speeds + _road_sites(within)


def _shown(site: dict, v: float | None, digits: int = 1) -> float | None:
    """A figure as it is shown: a stretch's minutes per 10 km as its speed, anything else as it is."""
    if v is None:
        return None
    return round(roadspeeds.PER / v) if site.get("kind") == "speed" else round(v, digits)


def in_box(lon: float, lat: float, box: tuple[float, float, float, float]) -> bool:
    return box[0] <= lon <= box[2] and box[1] <= lat <= box[3]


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


def base(site: dict, keys: list[str]) -> float | None:
    """The place's own daytime weekday average (all days when it has no weekdays yet), or the one it comes with."""
    if site.get("base"):
        return site["base"]
    days = site["days"]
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
    b = base(site, keys) if keys else None
    out = {k: site.get(k) for k in ("id", "name", "about", "kind", "lat", "lon", "unit", "source", "hourly", "image")}
    out["days"] = site.get("days_kept", len(keys))
    out["average"] = _shown(site, b)
    if site.get("week"):
        out["week"] = site["week"]
    if site.get("kind") == "camera":
        out.update(counted=site.get("counted", True), missed=site.get("missed"), unclear_pct=site.get("unclear_pct"))
    if site.get("yearly"):
        out.update(yearly=site["yearly"], year=site.get("year"))
    if site.get("kind") == "speed":
        out.update({k: site.get(k) for k in ("full", "now", "now_at", "km")})
        for part, we in (("weekday_speed", False), ("weekend_speed", True)):
            out[part] = _speeds(site["days"], [d for d in keys if _weekend(d) == we])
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


def _speeds(days: dict, keys: list[str]) -> list[int | None]:
    """A stretch's mean speed (km/h) in each shown hour of these days."""
    out = []
    for h in HOURS:
        vals = [days[d][h] for d in keys if days[d][h] is not None]
        out.append(round(roadspeeds.PER / mean(vals)) if vals else None)
    return out


def _peak(prof: list[int | None]) -> int | None:
    """The busiest hour, once enough of the day is known to tell."""
    if sum(v is not None for v in prof) < 6:
        return None
    best = max(((v, i) for i, v in enumerate(prof) if v is not None), default=None)
    return HOURS[best[1]] if best else None


def squares(site: dict) -> dict:
    """The place's last seven days hour by hour (per cent against its own average), with unusual hours marked,
    and its average weekday and weekend."""
    keys = _recent(site["days"])
    b = base(site, keys) if keys else None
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
            cells.append({"pct": _pct(v, b), "v": _shown(site, v), "odd": odd})
        dt = date.fromisoformat(d)
        rows.append({"day": d, "label": WD[dt.weekday()] + ("" if site.get("week") else f" {dt.day}"), "cells": cells})
    out["rows"] = rows
    return out


def quiet(site: dict, need: int = 2, start: int = 7, end: int = 18, weekend: bool = False) -> list[dict]:
    """The quietest stretches of `need` hours between start and end (end hour not included), on weekdays or weekend
    days: how far under the place's average each is, and on how many days it was quieter than that day's own
    start-to-end average."""
    keys = [d for d in _recent(site["days"]) if _weekend(d) == weekend]
    b = base(site, _recent(site["days"])) if keys else None
    if not b or need < 1 or end - start < need:
        return []
    days = site["days"]
    out = []
    for s in range(max(start, 0), min(end, 24) - need + 1):
        span = range(s, s + need)
        if not all(any(days[d][h] is not None for d in keys) for h in span):
            continue
        vals = [days[d][h] for d in keys for h in span if days[d][h] is not None]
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


def city(lat: float, lon: float, km: float, suburbs: list[dict] | None = None, week: str | None = None) -> dict:
    """A city's counting places, the whole city's day, and which place each suburb takes its colour from. Where
    there are stretches of road with speeds, the day is how much longer driving them all takes than at full speed;
    elsewhere it is the mean of the hourly places against their own averages. week picks the kind of week the
    stretches are shown for (else this week's kind); week_curves has the day in every kind, to set side by side,
    and camera_weeks says which hours the cameras have counts for."""
    sites = all_sites((lat, lon, km * 1.25), week)
    lines = {s["id"]: s["line"] for s in sites if s.get("kind") == "speed"}
    places = [summary(s) for s in sites]
    speeds = [p for p in places if p["kind"] == "speed"]
    hourly = [p for p in places if p.get("weekday") and (not speeds or p["kind"] == "speed")]

    def curve(part: str) -> list[float | None]:
        out = []
        for i in range(len(HOURS)):
            vals = [p[part][i] for p in hourly if p.get(part) and p[part][i] is not None]
            out.append(round(mean(vals), 1) if vals else None)
        return out

    # Each place's points (a road's whole line, else the place itself) end to end, so a suburb asks them all at once.
    link: dict[str, str] = {}
    pts = [[xy for part in lines[q["id"]] for xy in part] if q["id"] in lines else [[q["lon"], q["lat"]]] for q in hourly]
    if pts and suburbs:
        ends = np.cumsum([0] + [len(x) for x in pts])[:-1]
        every = np.array([xy for x in pts for xy in x], dtype=float)
        for f in suburbs:
            p = f["properties"]
            near_km = np.minimum.reduceat(km_to_points(p["lat"], p["lon"], every), ends)
            if near_km.min() <= NEAR_KM:
                link[p["id"]] = hourly[int(near_km.argmin())]["id"]
    weeks = {k: roadspeeds.SPEEDS.slower(k, speeds) for k in nzdays.WEEKS} if speeds else {}
    shown = speeds[0]["week"] if speeds else None
    return {"hours": HOURS, "places": places, "hourly_count": len(hourly), "curve_of": "speed" if speeds else "count", "week": shown,
            "week_curves": weeks, "camera_weeks": camcounts.counted({p["id"] for p in places if p["kind"] == "camera"}),
            "curve": weeks[shown] if shown else {"weekday": curve("weekday"), "weekend": curve("weekend")}, "suburb_place": link}


def site(site_id: str, week: str | None = None) -> dict | None:
    if site_id.startswith("cam:"):
        return next((c for c in camera_sites(week) if c["id"] == site_id), None)
    if site_id.startswith("spd:"):
        return next((x for x in speed_sites(week=week) if x["id"] == site_id), None)
    src, _, sid = site_id.partition(":")
    if src not in roads.SOURCES:
        return None
    sites, _data = roads._sources()[src]
    s = sites.get(sid)
    if not s:
        return None
    return next((x for x in _road_sites((float(s["lat"]), float(s["lon"]), 0.01)) if x["id"] == site_id), None)
