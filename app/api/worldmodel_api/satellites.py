"""Live satellites: where they are now, and the passes over a place.

Orbit elements come from CelesTrak (keyless; their GP data in OMM JSON), one file per group, read at
most every 12 hours (CelesTrak asks for no more than every 2) and kept in var/live/satellites.
Positions are worked out here with SGP4 (the sgp4 package, the standard model the elements are made
for) and turned from the TEME frame to latitude, longitude and height.

Groups: space stations, navigation (GPS, Galileo, GLONASS, BeiDou), weather, Earth imaging and,
off by default as it is about 9,000 satellites, Starlink; also off by default, the debris from the
four biggest breakups (CelesTrak's debris groups).
"""

from __future__ import annotations

import json
import math
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Callable

from worldmodel_contract import local

GP_URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP={group}&FORMAT=json"
GP_NAME_URL = "https://celestrak.org/NORAD/elements/gp.php?NAME={name}&FORMAT=json"   # every satellite whose name has this in it
UA = {"User-Agent": "worldmodel (personal research tool)"}
KEEP = 12 * 3600
GROUPS = {  # id: (label, CelesTrak group, colour)
    "stations": ("Space stations", "stations", "#e03131"),
    "gnss": ("Navigation (GPS, Galileo, GLONASS, BeiDou)", "gnss", "#1c7ed6"),
    "weather": ("Weather", "weather", "#0ca678"),
    "resource": ("Earth imaging", "resource", "#f08c00"),
    "planet": ("Earth imaging (Planet's small satellites)", "planet", "#f08c00"),
    "starlink": ("Starlink", "starlink", "#868e96"),
    # every active satellite (about 15,000 with Starlink; Settings > Map > "...every active satellite", off by default);
    # a satellite also in one of the groups above keeps that group's colour
    "active": ("Other active satellites", "active", "#adb5bd"),
    # debris from the biggest breakups (Settings > Map > "...debris from the biggest breakups", off by default)
    "debris_fy1c": ("Debris: Fengyun-1C (2007 Chinese test)", "fengyun-1c-debris", "#e0432b"),
    "debris_c1408": ("Debris: Cosmos 1408 (2021 Russian test)", "cosmos-1408-debris", "#c92a2a"),
    "debris_ir33": ("Debris: Iridium 33 (2009 crash)", "iridium-33-debris", "#f76707"),
    "debris_c2251": ("Debris: Cosmos 2251 (2009 crash)", "cosmos-2251-debris", "#e8590c"),
    # read by name for the Satellite page's Who watched here (not map groups: the map leaves out "by_" lists)
    "by_sentinel": ("Sentinel satellites", "NAME=SENTINEL", "#f08c00"),
    "by_landsat": ("Landsat satellites", "NAME=LANDSAT", "#f08c00"),
}
EARTH_R = 6378.137   # km (WGS84 equator)
EARTH_F = 1 / 298.257223563
MU = 398600.4418     # km³/s²


def jday(t: datetime) -> tuple[float, float]:
    from sgp4.api import jday as _jday

    return _jday(t.year, t.month, t.day, t.hour, t.minute, t.second + t.microsecond / 1e6)


def gmst(jd: float, fr: float) -> float:
    """Greenwich mean sidereal time in radians (IAU 1982)."""
    t = ((jd - 2451545.0) + fr) / 36525.0
    sec = 67310.54841 + (876600.0 * 3600 + 8640184.812866) * t + 0.093104 * t * t - 6.2e-6 * t ** 3
    return math.radians((sec % 86400) / 240.0) % (2 * math.pi)


def teme_to_geo(r: tuple[float, float, float], jd: float, fr: float) -> tuple[float, float, float]:
    """(lon, lat, height km) from a TEME position at a time (GMST rotation, WGS84 latitude)."""
    th = gmst(jd, fr)
    x = r[0] * math.cos(th) + r[1] * math.sin(th)
    y = -r[0] * math.sin(th) + r[1] * math.cos(th)
    z = r[2]
    lon = math.degrees(math.atan2(y, x))
    p = math.hypot(x, y)
    e2 = EARTH_F * (2 - EARTH_F)
    lat = math.atan2(z, p * (1 - e2))
    for _ in range(4):
        n = EARTH_R / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        h = p / math.cos(lat) - n
        lat = math.atan2(z, p * (1 - e2 * n / (n + h)))
    n = EARTH_R / math.sqrt(1 - e2 * math.sin(lat) ** 2)
    h = p / math.cos(lat) - n
    return ((lon + 180) % 360) - 180, math.degrees(lat), h


def ecef(lon: float, lat: float, h: float) -> tuple[float, float, float]:
    e2 = EARTH_F * (2 - EARTH_F)
    la, lo = math.radians(lat), math.radians(lon)
    n = EARTH_R / math.sqrt(1 - e2 * math.sin(la) ** 2)
    return ((n + h) * math.cos(la) * math.cos(lo), (n + h) * math.cos(la) * math.sin(lo), (n * (1 - e2) + h) * math.sin(la))


def look(obs: tuple[float, float], sat: tuple[float, float, float]) -> tuple[float, float]:
    """(elevation, azimuth) in degrees of a satellite (lon, lat, h) seen from a place (lon, lat)."""
    ox, oy, oz = ecef(obs[0], obs[1], 0)
    sx, sy, sz = ecef(*sat)
    dx, dy, dz = sx - ox, sy - oy, sz - oz
    la, lo = math.radians(obs[1]), math.radians(obs[0])
    east = -math.sin(lo) * dx + math.cos(lo) * dy
    north = -math.sin(la) * math.cos(lo) * dx - math.sin(la) * math.sin(lo) * dy + math.cos(la) * dz
    up = math.cos(la) * math.cos(lo) * dx + math.cos(la) * math.sin(lo) * dy + math.sin(la) * dz
    el = math.degrees(math.atan2(up, math.hypot(east, north)))
    az = (math.degrees(math.atan2(east, north)) + 360) % 360
    return el, az


def sun_teme(jd: float, fr: float) -> tuple[float, float, float]:
    """The Sun's direction (unit vector, about TEME/equatorial), low-precision formula."""
    n = (jd - 2451545.0) + fr
    g = math.radians((357.529 + 0.98560028 * n) % 360)
    q = (280.459 + 0.98564736 * n) % 360
    lam = math.radians(q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    eps = math.radians(23.439 - 0.00000036 * n)
    return math.cos(lam), math.cos(eps) * math.sin(lam), math.sin(eps) * math.sin(lam)


def sunlit(r: tuple[float, float, float], jd: float, fr: float) -> bool:
    """Is a satellite at TEME position r (km) in sunlight (outside Earth's cylindrical shadow)?"""
    s = sun_teme(jd, fr)
    along = r[0] * s[0] + r[1] * s[1] + r[2] * s[2]
    if along > 0:
        return True
    perp = math.sqrt(max(0.0, r[0] ** 2 + r[1] ** 2 + r[2] ** 2 - along ** 2))
    return perp > EARTH_R


def sun_elevation(lon: float, lat: float, jd: float, fr: float) -> float:
    s = sun_teme(jd, fr)
    far = (s[0] * 1.496e8, s[1] * 1.496e8, s[2] * 1.496e8)
    lon_s, lat_s, h_s = teme_to_geo(far, jd, fr)
    return look((lon, lat), (lon_s, lat_s, h_s))[0]


def satrec(omm: dict):
    from sgp4 import omm as sgp4_omm
    from sgp4.api import Satrec

    sat = Satrec()
    sgp4_omm.initialize(sat, {k: str(v) for k, v in omm.items()})
    return sat


class Satellites:
    def __init__(self, folder: Path | None = None, fetch_json: Callable[[str], list] | None = None) -> None:
        self.folder = folder
        self.fetch_json = fetch_json or self._get
        self.lock = threading.Lock()
        self.sats: dict[str, tuple[float, list[tuple[dict, object]]]] = {}   # group -> (read at, [(omm, satrec)])
        self.errors: dict[str, str] = {}
        self.loading: set[str] = set()

    def _dir(self) -> Path:
        return self.folder or local.home() / "live" / "satellites"

    @staticmethod
    def _get(url: str) -> list:
        import httpx

        with httpx.Client(timeout=60, headers=UA, follow_redirects=True) as client:
            r = client.get(url)
            r.raise_for_status()
            return r.json()

    def _load(self, group: str) -> None:
        f = self._dir() / f"{group}.json"
        body = None
        try:
            if f.exists() and time.time() - f.stat().st_mtime < KEEP:
                body = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            body = None
        if body is None:
            try:
                src = GROUPS[group][1]
                body = self.fetch_json(GP_NAME_URL.format(name=src[5:]) if src.startswith("NAME=") else GP_URL.format(group=src))
                if not isinstance(body, list):
                    raise ValueError("not a list")
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(body), encoding="utf-8")
                self.errors.pop(group, None)
            except Exception as exc:  # noqa: BLE001 - keep the old copy if there is one
                self.errors[group] = f"CelesTrak did not answer ({exc.__class__.__name__})"
                try:
                    body = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    body = []
        got = []
        for o in body:
            try:
                got.append((o, satrec(o)))
            except Exception:  # noqa: BLE001 - one bad element set is skipped
                continue
        with self.lock:
            self.sats[group] = (time.time(), got)

    def group(self, group: str, wait: bool = True) -> list[tuple[dict, object]] | None:
        """A group's satellites, read again when older than 12 hours (in the background unless wait)."""
        with self.lock:
            have = self.sats.get(group)
            begin = not (have and time.time() - have[0] < KEEP) and group not in self.loading
            if begin:
                self.loading.add(group)
        if begin:
            def run() -> None:
                try:
                    self._load(group)
                finally:
                    with self.lock:
                        self.loading.discard(group)
            if wait:
                run()
            else:
                threading.Thread(target=run, daemon=True, name=f"celestrak-{group}").start()
        with self.lock:
            have = self.sats.get(group)
        return have[1] if have else None

    def now(self, groups: list[str], west: float, south: float, east: float, north: float, at: datetime | None = None,
            wait: bool = False) -> dict:
        at = at or datetime.now(UTC)
        jd, fr = jday(at)
        feats, pending, seen = [], [], set()
        groups = sorted(groups, key=lambda g: g == "active")  # the named groups first, so they keep their colours
        for g in groups:
            if g not in GROUPS:
                continue
            got = self.group(g, wait=wait)
            if got is None:
                pending.append(g)
                continue
            for o, sat in got:
                nid = o.get("NORAD_CAT_ID")
                if nid in seen or (g == "active" and "starlink" not in groups and str(o.get("OBJECT_NAME") or "").startswith("STARLINK")):
                    continue
                seen.add(nid)
                err, r, v = sat.sgp4(jd, fr)
                if err:
                    continue
                lon, lat, h = teme_to_geo(r, jd, fr)
                for shift in (-360, 0, 360):
                    if west <= lon + shift <= east and south <= lat <= north:
                        speed = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
                        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon + shift, 3), round(lat, 3)]},
                                      "properties": {"id": o.get("NORAD_CAT_ID"), "name": o.get("OBJECT_NAME"), "group": g,
                                                     "group_label": GROUPS[g][0], "colour": GROUPS[g][2], "height_km": round(h),
                                                     "speed_kms": round(speed, 2), "period_min": round(1440 / float(o.get("MEAN_MOTION") or 1), 1),
                                                     "inclination": o.get("INCLINATION"), "launched": o.get("OBJECT_ID"),
                                                     "sunlit": sunlit(r, jd, fr)}})
                        break
        out = {"type": "FeatureCollection", "features": feats, "count": len(feats), "at": at.isoformat(timespec="seconds"),
               "source": "CelesTrak orbit elements, positions by SGP4"}
        if pending:
            out.update(updating=True, retry_in=5, note=f"Reading CelesTrak's {', '.join(GROUPS[g][0].lower() for g in pending)} list…")
        errs = [self.errors[g] for g in groups if g in self.errors]
        if errs and not feats:
            out["error"] = errs[0]
        return out

    def passes(self, lon: float, lat: float, ids: list[int] | None = None, days: float = 3, min_el: float = 10,
               start: datetime | None = None, step: int = 30) -> dict:
        """Passes of satellites (the ISS and Tiangong by default) over a place in the next days: rise,
        highest and set times, directions, and whether it can be seen (sunlit, in a dark sky)."""
        got = self.group("stations", wait=True) or []
        want = set(ids or [25544, 48274])
        sats = [(o, s) for o, s in got if int(o.get("NORAD_CAT_ID") or 0) in want]
        start = start or datetime.now(UTC)
        out = []
        for o, sat in sats:
            cur = None
            t = start
            end = start + timedelta(days=days)
            while t < end:
                jd, fr = jday(t)
                err, r, _v = sat.sgp4(jd, fr)
                if err:
                    break
                el, az = look((lon, lat), teme_to_geo(r, jd, fr))
                if el >= min_el:
                    vis = sunlit(r, jd, fr) and sun_elevation(lon, lat, jd, fr) < -6
                    if cur is None:
                        cur = {"name": o.get("OBJECT_NAME"), "id": o.get("NORAD_CAT_ID"), "rise": t, "rise_az": az, "max_el": el,
                               "max_at": t, "max_az": az, "visible": vis}
                    elif el > cur["max_el"]:
                        cur.update(max_el=el, max_at=t, max_az=az)
                    cur["visible"] = cur["visible"] or vis
                    cur["set"], cur["set_az"] = t, az
                elif cur is not None:
                    out.append(cur)
                    cur = None
                t += timedelta(seconds=step)
            if cur is not None:
                out.append(cur)
        out.sort(key=lambda p: p["rise"])
        compass = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
        rows = [{"name": p["name"], "id": p["id"], "rise": p["rise"].isoformat(timespec="seconds"), "set": p["set"].isoformat(timespec="seconds"),
                 "minutes": round((p["set"] - p["rise"]).total_seconds() / 60, 1), "max_el": round(p["max_el"]),
                 "from": compass[int((p["rise_az"] + 22.5) // 45) % 8], "to": compass[int((p["set_az"] + 22.5) // 45) % 8],
                 "visible": p["visible"]} for p in out]
        return {"lon": lon, "lat": lat, "days": days, "min_elevation": min_el, "passes": rows, "error": self.errors.get("stations") if not got else None}


SATS = Satellites()
