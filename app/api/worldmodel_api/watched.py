"""Who watched here: every satellite that passed over a place in the last days, and the pictures they left.

1. Passes. Every Earth-watching satellite in CelesTrak's imaging, weather and Planet lists (plus the ISS and
   Tiangong) is run through SGP4 for the whole week at once (sgp4's array form, a few hundred satellites at a
   time). A coarse step of COARSE_S seconds finds the moments the place could be in a satellite's view: the
   ground angle between the place and the point under the satellite can change by at most MAX_RATE degrees a
   second, so a place that was further than that times the step outside the view at two samples was never in
   it between them. Each such moment is then looked at every few seconds, then to the second, for the closest
   approach.
2. Pictures. Microsoft Planetary Computer's catalogue is searched at the place for Sentinel-2, Landsat 8/9 and
   Sentinel-1 radar pictures of the same days, and each is matched to its satellite's pass (worldmodel_contract.
   watched). For Sentinel-2 and Landsat the cloud is read at the place itself from the picture's own cloud layer.
3. Marks. Each pass gets one of four marks (picture, on, could, passed), and the geostationary weather
   satellites that see the place all week are listed apart.

One place's answer is worked out on a background thread (busy.Kept) and kept for KEEP_HOURS.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import numpy as np

from worldmodel_contract import local
from worldmodel_contract import watched as W

from worldmodel_api import busy, satellites as S

log = logging.getLogger(__name__)

COARSE_S = 60          # seconds between first samples
FINE_S = 4             # then every few seconds round a possible pass
MAX_RATE = 0.075       # degrees a second the ground angle can change (low orbit about 0.067 plus Earth's turn)
CHUNK = 60             # satellites run through SGP4 together (memory: CHUNK x samples x 3 x 8 bytes)
R = S.EARTH_R

Post = Callable[[str, dict], object]
Get = Callable[[str], object]


# ----------------------------------------------------------------------------- geometry
def field_deg(p: W.Profile, h_km: float) -> float:
    """The widest ground angle (degrees, at Earth's centre) between the point under the satellite and a place
    it can see or record: half its strip, as far as it can point, or (crew) 10 degrees up in the place's sky."""
    if p.kind == "crew":
        el = math.radians(W.MIN_ELEVATION)
        return math.degrees(math.acos(R * math.cos(el) / (R + h_km)) - el)
    if p.point_deg:
        # ground angle where the look is point_deg off straight down: sin(eta + theta) = (R + h)/R sin(eta)
        eta = math.radians(p.point_deg)
        s = min(1.0, (R + h_km) / R * math.sin(eta))
        return math.degrees(math.asin(s) - eta)
    return math.degrees(p.swath_km / 2 / R)


def off_nadir(theta_deg: float, h_km: float) -> tuple[float, float]:
    """(degrees off straight down at the satellite, elevation in the place's sky) for a ground angle."""
    th = math.radians(theta_deg)
    r = R + h_km
    d = math.sqrt(R * R + r * r - 2 * R * r * math.cos(th))
    eta = math.degrees(math.asin(min(1.0, R * math.sin(th) / d))) if d > 0 else 0.0
    return eta, 90.0 - eta - theta_deg


def _gmst(jd: np.ndarray, fr: np.ndarray) -> np.ndarray:
    t = ((jd - 2451545.0) + fr) / 36525.0
    sec = 67310.54841 + (876600.0 * 3600 + 8640184.812866) * t + 0.093104 * t * t - 6.2e-6 * t ** 3
    return np.radians((sec % 86400) / 240.0) % (2 * np.pi)


def _earth_fixed(r: np.ndarray, th: np.ndarray) -> np.ndarray:
    """TEME positions (..., n, 3) to Earth-fixed ones, turning by sidereal time th (n,)."""
    c, s = np.cos(th), np.sin(th)
    x = r[..., 0] * c + r[..., 1] * s
    y = -r[..., 0] * s + r[..., 1] * c
    return np.stack([x, y, r[..., 2]], axis=-1)


def _unit(lon: float, lat: float) -> np.ndarray:
    la, lo = math.radians(lat), math.radians(lon)
    return np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])


def _times(start: datetime, seconds: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    jd0, fr0 = S.jday(start)
    fr = fr0 + seconds / 86400.0
    return jd0 + np.floor(fr), fr - np.floor(fr)


def _angles(sats: list, start: datetime, seconds: np.ndarray, place: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For satellites x times: ground angle to the place (degrees), height (km) and a good-run mask."""
    from sgp4.api import SatrecArray

    jd, fr = _times(start, seconds)
    th = _gmst(jd, fr)
    err, r, _v = SatrecArray(sats).sgp4(jd, fr)
    ef = _earth_fixed(r, th)
    dist = np.linalg.norm(ef, axis=-1)
    cosang = np.clip((ef @ place) / np.where(dist > 0, dist, 1), -1, 1)
    return np.degrees(np.arccos(cosang)), dist - R, err == 0


def subpoint(sat, t: datetime) -> tuple[float, float, float]:
    jd, fr = S.jday(t)
    err, r, _v = sat.sgp4(jd, fr)
    if err:
        raise ValueError("orbit could not be worked out at that time")
    return S.teme_to_geo(r, jd, fr)


def heading(sat, t: datetime) -> float:
    """Direction of flight over the ground (degrees from north) at a time."""
    a = subpoint(sat, t - timedelta(seconds=10))
    b = subpoint(sat, t + timedelta(seconds=10))
    la1, la2 = math.radians(a[1]), math.radians(b[1])
    dl = math.radians(b[0] - a[0])
    y = math.sin(dl) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def destination(lon: float, lat: float, bearing: float, km: float) -> tuple[float, float]:
    d = km / R
    la, lo, b = math.radians(lat), math.radians(lon), math.radians(bearing)
    la2 = math.asin(math.sin(la) * math.cos(d) + math.cos(la) * math.sin(d) * math.cos(b))
    lo2 = lo + math.atan2(math.sin(b) * math.sin(d) * math.cos(la), math.cos(d) - math.sin(la) * math.sin(la2))
    return ((math.degrees(lo2) + 540) % 360) - 180, math.degrees(la2)


# ----------------------------------------------------------------------------- passes
def find_passes(sats: list[tuple[dict, object]], lon: float, lat: float, start: datetime, days: float,
                coarse: int = COARSE_S) -> list[dict]:
    """Every pass of the given satellites over a place between start and start + days, closest approach first
    worked out to about a second. Each: {omm, sat, profile, at, theta, height_km}."""
    place = _unit(lon, lat)
    secs = np.arange(0, days * 86400 + coarse, coarse, dtype=float)
    margin = MAX_RATE * coarse / 2 + 0.05
    out: list[dict] = []
    for i in range(0, len(sats), CHUNK):
        part = sats[i:i + CHUNK]
        ang, hgt, ok = _angles([s for _, s in part], start, secs, place)
        for j, (omm, sat) in enumerate(part):
            prof = W.profile_for(str(omm.get("OBJECT_NAME") or ""), int(omm.get("NORAD_CAT_ID") or 0))
            good = ok[j]
            if not good.any():
                continue
            h = float(np.median(hgt[j][good]))
            if not (150 < h < 2000):  # low orbits only: those over the equator watch all week (geostationary())
                continue
            f = field_deg(prof, h)
            near = good & (ang[j] <= f + margin)
            if not near.any():
                continue
            # runs of samples next to each other are one possible pass
            idx = np.flatnonzero(near)
            runs, a = [], idx[0]
            for k in range(1, len(idx) + 1):
                if k == len(idx) or idx[k] != idx[k - 1] + 1:
                    runs.append((a, idx[k - 1]))
                    if k < len(idx):
                        a = idx[k]
            for a, b in runs:
                lo, hi = max(0.0, secs[a] - coarse), min(secs[-1], secs[b] + coarse)
                fine = np.arange(lo, hi + FINE_S, FINE_S, dtype=float)
                fa, fh, fok = _angles([sat], start, fine, place)
                if not fok[0].any():
                    continue
                fa0 = np.where(fok[0], fa[0], 999)
                m = int(np.argmin(fa0))
                # to the second round the fine minimum
                sec = np.arange(fine[max(0, m - 1)], fine[min(len(fine) - 1, m + 1)] + 1, 1.0)
                sa, sh, sok = _angles([sat], start, sec, place)
                sa0 = np.where(sok[0], sa[0], 999)
                n = int(np.argmin(sa0))
                theta = float(sa0[n])
                if theta > f:
                    continue
                out.append({"omm": omm, "sat": sat, "profile": prof, "at": start + timedelta(seconds=float(sec[n])),
                            "theta": theta, "height_km": float(sh[0][n]), "field": f})
    out.sort(key=lambda p: p["at"])
    return out


def mark_for(p: dict, daylight: bool, has_picture: bool) -> str:
    prof: W.Profile = p["profile"]
    if prof.kind in ("crew", "science"):
        return "passed"
    if has_picture:
        return "picture"
    if prof.archive in ("viirs", "modis") and daylight:
        return "picture"  # NASA's daily world picture is made from it
    if prof.kind == "radar":
        return "could"     # Sentinel-1 is not always switched on everywhere; nothing published of this pass
    if prof.kind in ("steer", "steer_radar"):
        return "could" if (daylight or not prof.daylight) else "passed"
    if prof.kind == "camera":
        return "on" if daylight else "passed"
    if prof.kind == "weather":
        return "on" if (daylight or not prof.daylight) else "passed"
    return "passed"


# ----------------------------------------------------------------------------- pictures
def _http():
    import httpx

    return httpx.Client(timeout=40, headers={"User-Agent": "worldmodel (personal research tool)"}, follow_redirects=True)


def search_pictures(lon: float, lat: float, start: datetime, end: datetime, post: Post | None = None) -> tuple[list[dict], list[str]]:
    """Pictures of a place in the three archives between two times: {archive, id, at, platform, cloud}. And
    what could not be searched."""
    from worldmodel_contract.thennow import PC_STAC

    if post is None:
        client = _http()
        post = lambda u, j: client.post(u, json=j)  # noqa: E731
    rows, errors = [], []

    def one(key: str):
        a = W.ARCHIVES[key]
        body = {"collections": [a["collection"]], "intersects": {"type": "Point", "coordinates": [lon, lat]},
                "datetime": f"{start.strftime('%Y-%m-%dT%H:%M:%SZ')}/{end.strftime('%Y-%m-%dT%H:%M:%SZ')}", "limit": 100}
        if a.get("platforms"):
            body["query"] = {"platform": {"in": a["platforms"]}}
        r = post(PC_STAC, body)
        if getattr(r, "status_code", 0) != 200:
            raise RuntimeError(f"answered {getattr(r, 'status_code', '?')}")
        got = []
        for f in r.json().get("features") or []:
            pr = f.get("properties") or {}
            when = str(pr.get("datetime") or "")
            if not when:
                continue
            at = datetime.fromisoformat(when.replace("Z", "+00:00"))
            got.append({"archive": key, "id": f.get("id"), "at": at, "platform": str(pr.get("platform") or ""),
                        "cloud_scene": pr.get("eo:cloud_cover"), "orbit": pr.get("sat:orbit_state")})
        return got

    with ThreadPoolExecutor(3) as pool:
        futs = {k: pool.submit(one, k) for k in W.ARCHIVES}
        for k, fut in futs.items():
            try:
                rows += fut.result()
            except Exception as exc:  # noqa: BLE001 - the others still count
                errors.append(f"{k}: {exc}"[:160])
    # one per satellite and minute (a place on a tile edge is in two items of the same picture)
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: r["at"]):
        key = (r["archive"], W.platform_key(r["platform"]), r["at"].replace(second=0, microsecond=0))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out, errors


def cloud_here(pic: dict, lon: float, lat: float, get: Get | None = None) -> str | None:
    """Clear or cloudy at the place itself, from the picture's cloud layer (None if it could not be read)."""
    if pic["archive"] == "s1":
        return "radar sees through cloud"
    coll = W.ARCHIVES[pic["archive"]]["collection"]
    asset = "SCL" if pic["archive"] == "s2" else "qa_pixel"
    url = W.PC_POINT.format(lon=f"{lon:.5f}", lat=f"{lat:.5f}", collection=coll, item=pic["id"], asset=asset)
    try:
        r = (get or (lambda u: _http().get(u)))(url)
        if getattr(r, "status_code", 0) != 200:
            return None
        vals = r.json().get("values") or []
        v = vals[0] if vals else None
        if isinstance(v, list):
            v = v[0] if v else None
        if v is None:
            return None
        v = int(v)
    except Exception:  # noqa: BLE001 - the scene's own cloud share is shown instead
        return None
    if pic["archive"] == "s2":
        if v == 0:
            return None
        return W.S2_CLOUD_CLASSES.get(v, "clear")
    if v == 1:  # fill
        return None
    for bit, what in sorted(W.LS_CLOUD_BITS.items(), key=lambda kv: -kv[0]):
        if v >> bit & 1:
            return what
    return "clear"


def match(passes: list[dict], pics: list[dict]) -> None:
    """Puts each picture on the pass that took it (pass["pictures"]); pictures with no pass get pass None."""
    by_sat: dict[str, list[dict]] = {}
    for p in passes:
        by_sat.setdefault(W.platform_key(str(p["omm"].get("OBJECT_NAME") or "")), []).append(p)
    for pic in pics:
        cands = by_sat.get(W.platform_key(pic["platform"]), [])
        best = None
        for p in cands:
            dt = (p["at"] - pic["at"]).total_seconds() / 60
            if -W.MATCH_BEFORE_MIN <= dt <= W.MATCH_AFTER_MIN and (best is None or abs(dt) < abs((best["at"] - pic["at"]).total_seconds() / 60)):
                best = p
        pic["pass"] = best
        if best is not None:
            best.setdefault("pictures", []).append(pic)


# ----------------------------------------------------------------------------- geostationary
def geostationary(lon: float, lat: float, days: float) -> list[dict]:
    """The weather satellites over the equator that see the place all week, highest in its sky first."""
    out = []
    for name, slon, layer, every, link in W.GEO_SLOTS:
        el, _az = S.look((lon, lat), (slon, 0.0, 35786.0))
        if el < W.GEO_MIN_ELEVATION:
            continue
        out.append({"name": name, "lon": slon, "elevation": round(el), "pictures": int(days * 1440 / every), "every_min": every,
                    "layer": layer or None, "link": link})
    return sorted(out, key=lambda g: -g["elevation"])


def geo_tile(layer: str, lon: float, lat: float, z: int = 5) -> str:
    n = 2 ** z
    x = int((lon + 180) / 360 * n) % n
    y = int((1 - math.asinh(math.tan(math.radians(max(-85.0, min(85.0, lat))))) / math.pi) / 2 * n)
    return W.GIBS_GEO.format(layer=layer, z=z, x=x, y=y)


def daily_tile(key: str, day: str, lon: float, lat: float, z: int = 7) -> str | None:
    layer = W.GIBS_DAILY_LAYERS.get(key)
    if not layer:
        return None
    n = 2 ** z
    x = int((lon + 180) / 360 * n) % n
    y = int((1 - math.asinh(math.tan(math.radians(max(-85.0, min(85.0, lat))))) / math.pi) / 2 * n)
    return W.GIBS_DAILY.format(layer=layer, day=day, z=z, x=x, y=y)


# ----------------------------------------------------------------------------- the whole answer
def _sats(groups=W.PASS_GROUPS, store: S.Satellites | None = None) -> tuple[list[tuple[dict, object]], list[str]]:
    store = store or S.SATS
    seen, out, errs = set(), [], []
    for g in groups:
        if g not in S.GROUPS:
            continue
        got = store.group(g, wait=True) or []
        if not got and g in store.errors:
            errs.append(store.errors[g])
        for omm, sat in got:
            nid = int(omm.get("NORAD_CAT_ID") or 0)
            if nid in seen:
                continue
            if g == "stations" and nid not in W.CREW_IDS:
                continue
            seen.add(nid)
            out.append((omm, sat))
    return out, errs


def work_out(lon: float, lat: float, when: str = "past", now: datetime | None = None, post: Post | None = None,
             get: Get | None = None, store: S.Satellites | None = None, pictures: bool = True) -> dict:
    now = (now or datetime.now(UTC)).replace(microsecond=0)
    days = W.PAST_DAYS if when == "past" else W.NEXT_DAYS
    start = now - timedelta(days=days) if when == "past" else now
    busy.step("reading the orbit lists")
    sats, errs = _sats(store=store)
    busy.step(f"working out passes of {len(sats)} satellites")
    passes = find_passes(sats, lon, lat, start, days)
    pics, pic_errors = ([], [])
    if when == "past" and pictures:
        busy.step("searching the picture archives")
        pics, pic_errors = search_pictures(lon, lat, start - timedelta(hours=2), now, post=post)
        match(passes, pics)
        busy.step("reading cloud at the place")
        with ThreadPoolExecutor(6) as pool:
            for pic, cl in zip(pics, pool.map(lambda p: cloud_here(p, lon, lat, get), pics)):
                pic["cloud_here"] = cl
    rows = []
    for i, p in enumerate(passes):
        jd, fr = S.jday(p["at"])
        sun = S.sun_elevation(lon, lat, jd, fr)
        daylight = sun > 0
        prof: W.Profile = p["profile"]
        mk = mark_for(p, daylight, bool(p.get("pictures")))
        eta, el = off_nadir(p["theta"], p["height_km"])
        name = str(p["omm"].get("OBJECT_NAME") or "")
        key = W.platform_key(name)
        row = {"n": i, "id": int(p["omm"].get("NORAD_CAT_ID") or 0), "name": W.CREW_IDS.get(int(p["omm"].get("NORAD_CAT_ID") or 0), name),
               "at": p["at"].isoformat(timespec="seconds"), "mark": mk, "kind": prof.kind, "carries": prof.carries, "res_m": prof.res_m,
               "height_km": round(p["height_km"]), "off_nadir": round(eta, 1), "elevation": round(el, 1), "side_km": round(math.radians(p["theta"]) * R),
               "field_km": round(math.radians(p["field"]) * R), "swath_km": prof.swath_km or None, "sun": round(sun, 1),
               "pictures": [_pic_row(x) for x in p.get("pictures", [])]}
        if prof.archive in ("viirs", "modis") and daylight:
            day = p["at"].date().isoformat()
            row["daily"] = {"day": day, "tile": daily_tile(key, day, lon, lat), "label": "NASA's daily world picture"}
        rows.append(row)
    counts = {k: sum(1 for r in rows if r["mark"] == k) for k in W.MARKS}
    published = [_pic_row(x) for x in pics]
    out = {"lon": round(lon, 5), "lat": round(lat, 5), "when": when, "days": days, "from": start.isoformat(timespec="seconds"),
           "to": (start + timedelta(days=days)).isoformat(timespec="seconds"), "made": now.isoformat(timespec="seconds"),
           "satellites": len({r["id"] for r in rows}), "searched": len(sats), "passes": rows, "counts": counts,
           "marks": {k: {"symbol": v[0], "label": v[1]} for k, v in W.MARKS.items()},
           "pictures": published, "pictures_clear": sum(1 for x in published if x.get("cloud_here") == "clear"),
           "geostationary": [{**g, "tile": geo_tile(g["layer"], lon, lat) if g["layer"] else None} for g in geostationary(lon, lat, days)],
           "errors": errs + [f"Picture archive {e}" for e in pic_errors], "attribution": W.ATTRIBUTION}
    if not sats:
        out["note"] = "No orbit lists could be read from CelesTrak, so no passes could be worked out."
    return out


def _pic_row(x: dict) -> dict:
    a = W.ARCHIVES[x["archive"]]
    p = x.get("pass")
    return {"archive": x["archive"], "id": x["id"], "at": x["at"].isoformat(timespec="seconds"), "platform": x["platform"],
            "set": a["set"], "zoom": a["zoom"], "res": a["res"], "cloud_scene": None if x.get("cloud_scene") is None else round(float(x["cloud_scene"]), 1),
            "cloud_here": x.get("cloud_here"), "pass_at": p["at"].isoformat(timespec="seconds") if p else None}


# ----------------------------------------------------------------------------- one pass's track, for the replay
def track(norad: int, at: datetime, lon: float, lat: float, minutes: float = 4, step_s: int = 10,
          store: S.Satellites | None = None) -> dict:
    """A pass's ground track round its closest approach, the strip it sees on each side, and its direction."""
    sats, _ = _sats(store=store)
    got = next(((o, s) for o, s in sats if int(o.get("NORAD_CAT_ID") or 0) == norad), None)
    if got is None:
        raise KeyError(norad)
    omm, sat = got
    prof = W.profile_for(str(omm.get("OBJECT_NAME") or ""), norad)
    h = subpoint(sat, at)[2]
    half = math.radians(field_deg(prof, h)) * R
    pts, left, right = [], [], []
    t = at - timedelta(minutes=minutes)
    end = at + timedelta(minutes=minutes)
    while t <= end:
        lo, la, _h = subpoint(sat, t)
        hd = heading(sat, t)
        pts.append([round(lo, 4), round(la, 4), round((t - at).total_seconds())])
        left.append([round(v, 4) for v in destination(lo, la, hd - 90, half)])
        right.append([round(v, 4) for v in destination(lo, la, hd + 90, half)])
        t += timedelta(seconds=step_s)
    return {"id": norad, "name": W.CREW_IDS.get(norad, str(omm.get("OBJECT_NAME") or "")), "at": at.isoformat(timespec="seconds"),
            "heading": round(heading(sat, at), 1), "half_km": round(half), "kind": prof.kind, "track": pts,
            "strip": [*left, *reversed(right)], "lon": lon, "lat": lat}


# ----------------------------------------------------------------------------- kept answers
class Watched:
    def __init__(self) -> None:
        self.kept = busy.Kept("who watched here", wait=15)
        self.lock = threading.Lock()
        self.cache: OrderedDict[tuple, tuple[float, dict]] = OrderedDict()

    def get(self, lon: float, lat: float, when: str = "past") -> dict:
        key = (round(lon, 3), round(lat, 3), when)
        with self.lock:
            hit = self.cache.get(key)
            if hit and time.time() - hit[0] < W.KEEP_HOURS * 3600:
                return hit[1]
        # the hour in the key: an answer from another hour is worked out again
        out = self.kept.get((*key, int(time.time() // (W.KEEP_HOURS * 3600))), lambda: work_out(key[0], key[1], when))
        with self.lock:
            self.cache[key] = (time.time(), out)
            while len(self.cache) > 12:
                self.cache.popitem(last=False)
        return out


WATCHED = Watched()


def enabled() -> bool:
    s = local.load_settings()
    return bool(s.get("satellites_on", True)) and bool(s.get("who_watched_on", True))
