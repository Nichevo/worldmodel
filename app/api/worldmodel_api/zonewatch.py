"""My zones: places you draw on the map, each checked from satellite pictures on its own timetable,
with the pictures and a report kept for every check.

A zone is a box, a free shape, a circle or an outline picked from the map (a district, park, port,
mine...), kept in <your folder>/spotting/zones.json. Your older "places I watch" boxes (setting
sat_places) become zones the first time the list is read, and every zone's box is written back to
sat_places, so the watches that read those boxes (mines, plant heat, ships meeting, night lights)
go on as before.

Each check (timetable: every new picture, daily, weekly, fortnightly or monthly):

  picture   the clearest Sentinel-2 picture (10 m) since the last check, chosen by how much of the
            zone itself is clear (scene classes read over the zone), from Microsoft Planetary Computer.
            Saved as true colour and as "plant health" false colour (near infrared as red), at 10 m up
            to 50 km across and coarser beyond (the picture service gives at most 2048 pixels a side,
            so bigger pictures are put together from pieces).
  shares    green (NDVI above 0.3), water (NDWI above 0) and bare or built (NDVI under 0.2, not water)
            as shares of the clear part of the zone, against the last check and the same weeks of the
            three years before ("usual").
  patches   places of 1 ha or more that changed since the last check: green to bare, bare to green,
            new water, water gone. High when last year's picture of the same weeks agrees it is new
            (so not just the season) and the zone was clear; Low when cloud was about.
  finds     what the other watches, quakes and fighting records found inside the zone since then.
  LINZ      a new LINZ aerial survey covering the zone (New Zealand), or a new year of another country's
            national aerial photos (Netherlands, France, Switzerland, Spain...).
  lidar     New Zealand: a new LINZ laser survey over the zone is worked out (trees, ground, buildings and the changes
            since the survey before; lidar.py) and named in the report.
  Maxar     Maxar Open Data pictures (30-50 cm, released for big disasters) over the zone: all of them at the
            first check, then each new release.
  radar     when three checks running were cloudy, a Sentinel-1 radar picture (sees through cloud).
  AI note   optional: a local vision model's words on the before and after pictures.

Every check is kept in <data folder>/zones/<zone>/<day>/ (pictures, changes.png, changes.geojson,
figures.csv, check.json and report.html, which opens in any browser). Findings say "possible".
"""

from __future__ import annotations

import csv
import html
import io
import json
import logging
import math
import re
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from worldmodel_api import quiet
from worldmodel_contract import local
from worldmodel_contract.geo import km as km_between

log = logging.getLogger(__name__)

PC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
PC_BBOX = "https://planetarycomputer.microsoft.com/api/data/v1/item/bbox/{w},{s},{e},{n}/{px}x{py}.{fmt}"
UA = {"User-Agent": "worldmodel (personal research tool)"}
ATTRIBUTION = "Contains modified Copernicus Sentinel data, read through Microsoft Planetary Computer"

MAX_ZONES = 40
MAX_KM = 300              # a zone wider than this is refused (pictures would mean little)
FULL_KM_DEFAULT = 50      # up to this wide, pictures at 10 m (setting zones_full_km)
PIECE = 2048              # the picture service's largest side
GRID = 1000               # the measuring grid's longest side (pixels)
MIN_HA = 1.0
CLEAR = (4, 5, 6, 11)     # scene classes: vegetation, bare soil, water, snow
CLOUD = (3, 8, 9, 10)     # cloud shadow, cloud (medium, high), thin cirrus
NEED_CLEAR = 0.7          # a picture counts as clear when this share of the zone is
CLOUDY_RUN = 3            # cloudy checks in a row before a radar picture is added
EVERY = {"picture": 0, "daily": 1, "weekly": 7, "fortnightly": 14, "monthly": 30}
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
KINDS = ("box", "shape", "circle", "outline", "file")
CHECKS = ("pictures", "shares", "patches", "finds", "linz", "lidar", "maxar", "radar", "ai")
DEFAULT_CHECKS = {"pictures": True, "shares": True, "patches": True, "finds": True, "linz": True, "lidar": True, "maxar": True, "radar": True, "ai": False}
ALERTS = ("high", "all", "none")
CHANGE = {1: ("green_to_bare", "green to bare", "#c2410c"), 2: ("bare_to_green", "bare to green", "#15803d"),
          3: ("water_new", "new water", "#1d4ed8"), 4: ("water_gone", "water gone", "#a16207")}
COLOURS = ("#1d4ed8", "#d97706", "#15803d", "#9333ea", "#dc2626", "#0f766e", "#be185d", "#4d7c0f")

Get = Callable[[str], object]
Post = Callable[[str, dict], object]


# ============================================================================= shapes
def rings(geom: dict) -> list[list[list[float]]]:
    """The outer rings of a Polygon or MultiPolygon."""
    t, c = (geom or {}).get("type"), (geom or {}).get("coordinates") or []
    if t == "Polygon":
        return [c[0]] if c else []
    if t == "MultiPolygon":
        return [p[0] for p in c if p]
    return []


def bbox(geom: dict) -> list[float]:
    pts = [p for r in rings(geom) for p in r]
    return [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)]


def area_km2(geom: dict) -> float:
    tot = 0.0
    for ring in rings(geom):
        lat0 = sum(p[1] for p in ring) / len(ring)
        k = 111_320 * math.cos(math.radians(lat0))
        pts = [(p[0] * k, p[1] * 110_574) for p in ring]
        a = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))
        tot += abs(a) / 2
    return tot / 1e6


def box_km(b: list[float]) -> tuple[float, float]:
    lat = (b[1] + b[3]) / 2
    return (b[2] - b[0]) * 111.32 * math.cos(math.radians(lat)), (b[3] - b[1]) * 110.574


def circle(lon: float, lat: float, km: float, n: int = 64) -> dict:
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        pts.append([round(lon + km * math.sin(a) / (111.32 * max(0.05, math.cos(math.radians(lat)))), 6),
                    round(lat + km * math.cos(a) / 110.574, 6)])
    return {"type": "Polygon", "coordinates": [pts + [pts[0]]]}


def box_shape(b: list[float]) -> dict:
    w, s, e, n = b
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def inside(lon: float, lat: float, geom: dict) -> bool:
    """Whether a point is inside any ring (ray casting)."""
    for ring in rings(geom):
        hit = False
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / ((y2 - y1) or 1e-12) + x1:
                hit = not hit
        if hit:
            return True
    return False


def clean_geometry(geom: dict | None) -> dict:
    """A Polygon or MultiPolygon with closed rings of at least 3 corners, rounded to 6 places."""
    if not isinstance(geom, dict) or geom.get("type") not in ("Polygon", "MultiPolygon"):
        raise ValueError("a zone needs an outline (a polygon)")
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom.get("coordinates") or []
    out = []
    for poly in polys[:50]:
        if not poly:
            continue
        ring = [[round(float(p[0]), 6), round(float(p[1]), 6)] for p in poly[0] if isinstance(p, (list, tuple)) and len(p) >= 2]
        if len(ring) >= 3 and ring[0] != ring[-1]:
            ring.append(ring[0])
        if len(ring) < 4:
            continue
        if any(not (-180 <= p[0] <= 180 and -90 <= p[1] <= 90) for p in ring):
            raise ValueError("the outline is off the map")
        out.append([ring])
    if not out:
        raise ValueError("the outline needs at least three corners")
    return {"type": "Polygon", "coordinates": out[0]} if len(out) == 1 else {"type": "MultiPolygon", "coordinates": out}


# ============================================================================= the list of zones
_lock = threading.RLock()


def _file() -> Path:
    d = local.user_dir() / "spotting"
    d.mkdir(parents=True, exist_ok=True)
    return d / "zones.json"


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40] or "zone"


def _shape(z: dict) -> dict:
    """The zone with its worked-out parts (box, centre, size)."""
    b = bbox(z["geometry"])
    wk, hk = box_km(b)
    return {**z, "bbox": [round(v, 5) for v in b], "centre": [round((b[0] + b[2]) / 2, 5), round((b[1] + b[3]) / 2, 5)],
            "km2": round(area_km2(z["geometry"]), 2), "km": [round(wk, 1), round(hk, 1)]}


def zones(settings: dict | None = None) -> list[dict]:
    """Every zone, oldest first. Places from the setting sat_places that are not zones yet become box zones."""
    with _lock:
        rows = _read_json(_file(), None)
        first = rows is None
        rows = rows or []
        s = settings if settings is not None else local.load_settings()
        have = {r["name"] for r in rows}
        added = False
        for name, b in (s.get("sat_places") or {}).items():
            if name in have or not (isinstance(b, list) and len(b) == 4):
                continue
            rows.append(_new(name, box_shape([float(v) for v in b]), "box", group="Places I watch", every="weekly", n=len(rows)))
            added = True
        if added or (first and rows):
            local.save_json(_file(), rows, indent=1)
        return [_shape(r) for r in rows]


def _new(name: str, geom: dict, kind: str, group: str = "", every: str = "weekly", n: int = 0, **more) -> dict:
    return {"id": uuid.uuid4().hex[:10], "name": name.strip()[:60] or f"Zone {n + 1}", "group": (group or "").strip()[:40],
            "colour": more.get("colour") or COLOURS[n % len(COLOURS)], "kind": kind if kind in KINDS else "shape",
            "geometry": geom, "every": every if every in EVERY else "weekly", "day": more.get("day") if more.get("day") in DAYS else "mon",
            "checks": {**DEFAULT_CHECKS, **{k: bool(v) for k, v in (more.get("checks") or {}).items() if k in CHECKS}},
            "alert": more.get("alert") if more.get("alert") in ALERTS else "high",
            "source": str(more.get("source") or "")[:120], "added": datetime.now(UTC).isoformat(timespec="seconds")}


def _save(rows: list[dict]) -> None:
    keep = [{k: v for k, v in r.items() if k not in ("bbox", "centre", "km2", "km")} for r in rows]
    local.save_json(_file(), keep, indent=1)
    _sync_places(keep)


def _sync_places(rows: list[dict]) -> None:
    """Every zone's box goes into sat_places (the other satellite watches read that), at most 20."""
    try:
        from worldmodel_api import userdata

        boxes = {r["name"][:40]: [round(v, 4) for v in bbox(r["geometry"])] for r in rows[:20]}
        userdata.save_settings({"sat_places": boxes})
    except Exception as exc:  # noqa: BLE001 - the zones are saved; the other watches catch up next time
        log.warning("zones: could not update sat_places: %s", exc)


def _check_size(geom: dict, max_km: float = MAX_KM) -> None:
    wk, hk = box_km(bbox(geom))
    if max(wk, hk) > max_km:
        raise ValueError(f"that zone is {max(wk, hk):,.0f} km across; a zone can be at most {max_km:,.0f} km")
    if area_km2(geom) < 0.0001:
        raise ValueError("that zone is too small to see from space (under 100 m²)")


def add(req: dict) -> dict:
    """A new zone from {name, geometry | circle {lon, lat, km} | bbox, kind, group, colour, every, day, checks, alert, source}."""
    if req.get("circle"):
        c = req["circle"]
        km = float(c.get("km") or 0)
        if not (0.05 <= km <= MAX_KM / 2):
            raise ValueError("a circle's radius must be 50 m to 150 km")
        geom, kind = circle(float(c["lon"]), float(c["lat"]), km), "circle"
    elif req.get("bbox"):
        b = [float(v) for v in req["bbox"]]
        if len(b) != 4 or not (b[0] < b[2] and b[1] < b[3]):
            raise ValueError("a box needs west < east and south < north")
        geom, kind = box_shape(b), "box"
    else:
        geom, kind = clean_geometry(req.get("geometry")), str(req.get("kind") or "shape")
    _check_size(geom)
    with _lock:
        rows = [{k: v for k, v in r.items() if k not in ("bbox", "centre", "km2", "km")} for r in zones()]
        if len(rows) >= MAX_ZONES:
            raise ValueError(f"you have {len(rows)} zones already (at most {MAX_ZONES})")
        name = str(req.get("name") or "").strip()
        if any(r["name"] == name for r in rows):
            raise ValueError(f"there is a zone called {name} already")
        z = _new(name, geom, kind, group=str(req.get("group") or ""), every=str(req.get("every") or "weekly"), n=len(rows),
                 colour=req.get("colour") if re.match(r"^#[0-9a-fA-F]{6}$", str(req.get("colour") or "")) else None,
                 day=req.get("day"), checks=req.get("checks"), alert=req.get("alert"), source=req.get("source"))
        rows.append(z)
        _save(rows)
        return _shape(z)


def update(zid: str, change: dict) -> dict:
    with _lock:
        rows = [{k: v for k, v in r.items() if k not in ("bbox", "centre", "km2", "km")} for r in zones()]
        z = next((r for r in rows if r["id"] == zid), None)
        if not z:
            raise KeyError(zid)
        if "name" in change:
            name = str(change["name"] or "").strip()[:60]
            if name and any(r["name"] == name and r["id"] != zid for r in rows):
                raise ValueError(f"there is a zone called {name} already")
            z["name"] = name or z["name"]
        if "geometry" in change:
            geom = clean_geometry(change["geometry"])
            _check_size(geom)
            z["geometry"] = geom
            if z.get("kind") in ("box", "circle", "outline", "file"):
                z["kind"] = "shape" if change.get("kind") is None else z["kind"]
            if change.get("kind") in KINDS:
                z["kind"] = change["kind"]
        if "group" in change:
            z["group"] = str(change["group"] or "").strip()[:40]
        if re.match(r"^#[0-9a-fA-F]{6}$", str(change.get("colour") or "")):
            z["colour"] = change["colour"]
        if change.get("every") in EVERY:
            z["every"] = change["every"]
        if change.get("day") in DAYS:
            z["day"] = change["day"]
        if change.get("alert") in ALERTS:
            z["alert"] = change["alert"]
        if isinstance(change.get("checks"), dict):
            z["checks"] = {**DEFAULT_CHECKS, **z.get("checks", {}), **{k: bool(v) for k, v in change["checks"].items() if k in CHECKS}}
        _save(rows)
        return _shape(z)


def remove(zid: str) -> bool:
    """Stops watching a zone. Its saved checks stay on disk (the folder is named in the answer)."""
    with _lock:
        rows = [{k: v for k, v in r.items() if k not in ("bbox", "centre", "km2", "km")} for r in zones()]
        keep = [r for r in rows if r["id"] != zid]
        if len(keep) == len(rows):
            return False
        _save(keep)
        return True


def get_zone(zid: str) -> dict:
    z = next((r for r in zones() if r["id"] == zid), None)
    if not z:
        raise KeyError(zid)
    return z


_ID = re.compile(r"^[0-9a-f]{10}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def valid_id(zid: str) -> bool:
    return bool(_ID.match(zid or ""))


# ============================================================================= files and kept checks
def root() -> Path:
    d = local.home() / "zones"
    d.mkdir(parents=True, exist_ok=True)
    return d


def zone_dir(z: dict) -> Path:
    """One folder per zone, named after it (with its id, so a renamed zone keeps its folder). A zone that
    names its own folder ("dir", as the projects watch does) is kept there."""
    if z.get("dir"):
        d = Path(z["dir"])
        d.mkdir(parents=True, exist_ok=True)
        return d
    for p in root().glob(f"*-{z['id']}"):
        if p.is_dir():
            return p
    d = root() / f"{slug(z['name'])}-{z['id']}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _state_path(z: dict) -> Path:
    return zone_dir(z) / "state.json"


def state(z: dict) -> dict:
    return _read_json(_state_path(z), {})


def _save_state(z: dict, st: dict) -> None:
    local.save_json(_state_path(z), st, indent=1)


def checks(z: dict) -> list[dict]:
    """The zone's kept checks, newest first: {day, picture_day, summary, confidence}."""
    out = []
    for p in sorted(zone_dir(z).iterdir(), reverse=True):
        if p.is_dir() and _DAY.match(p.name):
            c = _read_json(p / "check.json", None)
            if c:
                out.append({"day": p.name, "picture_day": c.get("picture", {}).get("day"), "summary": c.get("summary"),
                            "confidence": c.get("confidence"), "cloudy": c.get("cloudy", False)})
    return out


def check_detail(z: dict, day: str) -> dict:
    if not _DAY.match(day or ""):
        raise KeyError(day)
    c = _read_json(zone_dir(z) / day / "check.json", None)
    if not c:
        raise KeyError(day)
    return c


def check_file(z: dict, day: str, name: str) -> Path:
    """A saved file of one check (pictures, changes, figures, the report)."""
    if not _DAY.match(day or "") or not re.match(r"^[a-z0-9_-]+\.(jpg|png|geojson|csv|html|json)$", name or ""):
        raise KeyError(name)
    p = zone_dir(z) / day / name
    if not p.is_file():
        raise KeyError(name)
    return p


# ============================================================================= when a zone is due
def next_check(z: dict, st: dict | None = None, now: datetime | None = None) -> datetime:
    """When the zone is next checked: never checked, now; 'picture' and 'daily' a day after the last
    look; weekly on its weekday once 7 days have passed; fortnightly and monthly after 14 and 30 days."""
    now = now or datetime.now(UTC)
    st = st if st is not None else state(z)
    last = st.get("checked")
    if not last:
        return now
    t = datetime.fromisoformat(last)
    every = z.get("every", "weekly")
    if every in ("picture", "daily"):
        return t + timedelta(hours=20 if every == "daily" else 12)
    days = EVERY.get(every, 7)
    nxt = t + timedelta(days=days)
    if every == "weekly":
        want = DAYS.index(z.get("day", "mon")) if z.get("day") in DAYS else 0
        start = (t + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        while start.weekday() != want:
            start += timedelta(days=1)
        nxt = max(start, t + timedelta(days=4))
    return nxt


def is_due(z: dict, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    return next_check(z, now=now) <= now


# ============================================================================= reading pictures
def _http_get(url: str):
    import httpx

    with httpx.Client(timeout=120, headers=UA, follow_redirects=True) as c:
        return c.get(url)


def _http_post(url: str, body: dict):
    import httpx

    with httpx.Client(timeout=90, headers=UA) as c:
        return c.post(url, json=body)


def search(collection: str, b: list[float], start: date, end: date, post: Post, max_cloud: int | None = 80,
           limit: int = 60) -> list[dict]:
    """Pictures over the box between two days, newest first: id, day, cloud (whole picture), baseline."""
    body = {"collections": [collection], "bbox": b, "datetime": f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z",
            "limit": limit, "sortby": [{"field": "datetime", "direction": "desc"}]}
    if max_cloud is not None:
        body["query"] = {"eo:cloud_cover": {"lt": max_cloud}}
    r = post(PC_STAC, body)
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"Planetary Computer's picture search answered {getattr(r, 'status_code', '?')}")
    out = []
    for f in r.json().get("features") or []:
        p = f.get("properties") or {}
        fb = f.get("bbox") or [-180, -90, 180, 90]
        cover = 1.0 if fb[0] <= b[0] and fb[1] <= b[1] and fb[2] >= b[2] and fb[3] >= b[3] else 0.5
        out.append({"id": f["id"], "day": str(p.get("datetime", ""))[:10], "cloud": p.get("eo:cloud_cover"),
                    "baseline": str(p.get("s2:processing_baseline") or ""), "covers": cover})
    return out


def _offset(baseline: str) -> int:
    """Sentinel-2 pictures processed from January 2022 (baseline 04.00) carry 1000 added to every band."""
    try:
        return 1000 if float(baseline or 0) >= 4 else 0
    except ValueError:
        return 0


def grid_size(b: list[float], longest: int) -> tuple[int, int]:
    wk, hk = box_km(b)
    if wk >= hk:
        return longest, max(8, round(longest * hk / max(wk, 1e-6)))
    return max(8, round(longest * wk / max(hk, 1e-6))), longest


def measure_expr(off: int) -> str:
    o2 = 2 * off
    return ";".join([f"(B08-B04)/(B08+B04-{o2})", f"(B03-B08)/(B03+B08-{o2})", f"(B11-B08)/(B11+B08-{o2})", "SCL"])


def _npy(content: bytes):
    import numpy as np

    return np.load(io.BytesIO(content), allow_pickle=False)


def read_grid(item: str, b: list[float], size: tuple[int, int], off: int, get: Get):
    """The zone's box as a grid: ndvi, ndwi, ndbi, scene class and the service's mask (255 = data)."""
    from urllib.parse import quote

    url = (PC_BBOX.format(w=b[0], s=b[1], e=b[2], n=b[3], px=size[0], py=size[1], fmt="npy")
           + f"?collection=sentinel-2-l2a&item={item}&assets=B03&assets=B04&assets=B08&assets=B11&assets=SCL"
           + f"&asset_as_band=true&resampling=nearest&expression={quote(measure_expr(off), safe='')}")
    r = get(url)
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"the picture service answered {getattr(r, 'status_code', '?')} for {item}")
    a = _npy(r.content)
    if a.ndim != 3 or a.shape[0] < 5:
        raise RuntimeError("the picture service sent an unexpected grid")
    return a


def zone_mask(geom: dict, b: list[float], size: tuple[int, int]):
    """True for grid cells inside the zone."""
    import numpy as np
    from PIL import Image, ImageDraw

    w, h = size
    im = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(im)
    fx = lambda lon: (lon - b[0]) / (b[2] - b[0]) * w  # noqa: E731
    fy = lambda lat: (b[3] - lat) / (b[3] - b[1]) * h  # noqa: E731
    for ring in rings(geom):
        d.polygon([(fx(p[0]), fy(p[1])) for p in ring], fill=255)
    return np.asarray(im) > 0


def clear_share(a, mask) -> tuple[float, float]:
    """(clear share, cloud share) of the zone in one grid."""
    import numpy as np

    scl = a[3].astype(int)
    data = (a[4] > 0) & mask
    n = int(mask.sum()) or 1
    clear = np.isin(scl, CLEAR) & data
    cloud = np.isin(scl, CLOUD) & data
    return float(clear.sum()) / n, float(cloud.sum()) / n


def shares(a, mask) -> dict:
    """Green, water and bare-or-built as shares of the clear part of the zone (0-1)."""
    import numpy as np

    ok = np.isin(a[3].astype(int), CLEAR) & (a[4] > 0) & mask
    n = int(ok.sum())
    if not n:
        return {"green": None, "water": None, "bare": None, "clear_px": 0}
    nd, nw = a[0], a[1]
    water = ok & (nw > 0)
    green = ok & ~water & (nd > 0.3)
    bare = ok & ~water & (nd < 0.2)
    return {"green": round(float(green.sum()) / n, 4), "water": round(float(water.sum()) / n, 4),
            "bare": round(float(bare.sum()) / n, 4), "clear_px": n}


def classes(before, after, mask):
    """Each cell's change between two grids (0 none, 1-4 as CHANGE), only where both are clear."""
    import numpy as np

    ok = (np.isin(before[3].astype(int), CLEAR) & (before[4] > 0) & np.isin(after[3].astype(int), CLEAR) & (after[4] > 0) & mask)
    c = np.zeros(mask.shape, dtype=np.uint8)
    nd0, nd1, nw0, nw1 = before[0], after[0], before[1], after[1]
    c[ok & (nd0 > 0.4) & (nd1 < 0.2) & (nw1 <= 0)] = 1
    c[ok & (nd0 < 0.2) & (nd1 > 0.4) & (nw0 <= 0)] = 2
    c[ok & (nw0 <= 0) & (nw1 > 0.1)] = 3
    c[ok & (nw0 > 0.1) & (nw1 <= 0)] = 4
    return c, ok


def patches(c, px_ha: float, min_ha: float = MIN_HA, most: int = 40) -> list[dict]:
    """Joined cells of one change kind (side by side, not corners), biggest first, of min_ha or more."""
    import numpy as np

    h, w = c.shape
    seen = np.zeros(c.shape, dtype=bool)
    need = max(2, math.ceil(min_ha / max(px_ha, 1e-9)))
    out = []
    ys, xs = np.nonzero(c)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if seen[y0, x0]:
            continue
        k = int(c[y0, x0])
        stack, cells = [(y0, x0)], []
        seen[y0, x0] = True
        while stack:
            y, x = stack.pop()
            cells.append((y, x))
            for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= yy < h and 0 <= xx < w and not seen[yy, xx] and c[yy, xx] == k:
                    seen[yy, xx] = True
                    stack.append((yy, xx))
        if len(cells) >= need:
            cy = [p[0] for p in cells]
            cx = [p[1] for p in cells]
            out.append({"kind": k, "cells": cells, "px": len(cells), "ha": round(len(cells) * px_ha, 1),
                        "box": [min(cx), min(cy), max(cx), max(cy)], "cy": sum(cy) / len(cy), "cx": sum(cx) / len(cx)})
    out.sort(key=lambda p: -p["px"])
    return out[:most]


def _px_ha(b: list[float], size: tuple[int, int]) -> float:
    wk, hk = box_km(b)
    return (wk * 1000 / size[0]) * (hk * 1000 / size[1]) / 10_000


def _cell_lonlat(b, size, x, y) -> tuple[float, float]:
    return b[0] + (x + 0.5) / size[0] * (b[2] - b[0]), b[3] - (y + 0.5) / size[1] * (b[3] - b[1])


def picture(item: str, b: list[float], size: tuple[int, int], query: str, get: Get, collection: str = "sentinel-2-l2a"):
    """One picture of the box, in pieces of at most PIECE pixels a side, as a PIL image (RGB)."""
    from PIL import Image

    w, h = size
    nx, ny = math.ceil(w / PIECE), math.ceil(h / PIECE)
    canvas = Image.new("RGB", (w, h), (0, 0, 0))
    for j in range(ny):
        for i in range(nx):
            x0, x1 = i * w // nx, (i + 1) * w // nx
            y0, y1 = j * h // ny, (j + 1) * h // ny
            pb = [b[0] + x0 / w * (b[2] - b[0]), b[3] - y1 / h * (b[3] - b[1]), b[0] + x1 / w * (b[2] - b[0]), b[3] - y0 / h * (b[3] - b[1])]
            url = (PC_BBOX.format(w=round(pb[0], 7), s=round(pb[1], 7), e=round(pb[2], 7), n=round(pb[3], 7), px=x1 - x0, py=y1 - y0, fmt="jpg")
                   + f"?collection={collection}&item={item}&{query}")
            r = get(url)
            if getattr(r, "status_code", 0) != 200:
                raise RuntimeError(f"the picture service answered {getattr(r, 'status_code', '?')} for a picture of {item}")
            canvas.paste(Image.open(io.BytesIO(r.content)).convert("RGB"), (x0, y0))
    return canvas


def picture_size(b: list[float], full_km: float) -> tuple[tuple[int, int], float]:
    """Picture size in pixels and metres per pixel: 10 m up to full_km across, then whatever fits in
    the same number of pixels."""
    wk, hk = box_km(b)
    longest_km = max(wk, hk, 0.05)
    m = 10.0 if longest_km <= full_km else longest_km * 1000 / (full_km * 100)
    px = max(32, round(longest_km * 1000 / m))
    return grid_size(b, px), round(m, 1)


TRUE_COLOUR = "assets=visual"
PLANT_HEALTH = "assets=B08&assets=B04&assets=B03&rescale=0,5000&rescale=0,3000&rescale=0,3000"
RADAR = "assets=vv&rescale=0,0.4"


# ============================================================================= one check
def pick_scene(cands: list[dict], b: list[float], mask_for: Callable[[tuple[int, int]], object], get: Get,
               tries: int = 5) -> tuple[dict | None, object, float, float]:
    """The clearest of the least cloudy candidates, judged over the zone itself (a small grid each).
    mask_for(size) gives the zone's mask on a grid of that size."""
    best = (None, None, -1.0, 1.0)
    small = grid_size(b, 160)
    m_small = mask_for(small)
    for sc in sorted(cands, key=lambda s: (-(s.get("covers") or 0), s.get("cloud") if s.get("cloud") is not None else 100))[:tries]:
        try:
            a = read_grid(sc["id"], b, small, _offset(sc.get("baseline")), get)
        except RuntimeError as exc:
            log.info("zones: %s", exc)
            continue
        clear, cloud = clear_share(a, m_small)
        if clear > best[2]:
            best = (sc, a, clear, cloud)
        if clear >= 0.95:
            break
    return best


def _usual(z: dict, day: date, b, size, mask, get: Get, post: Post, years: int = 3) -> tuple[list[dict], object]:
    """The same weeks (21 days round the day) of the years before: shares per year, and last year's grid."""
    keep = zone_dir(z) / "usual.json"
    kept = _read_json(keep, {})
    out, last_grid = [], None
    for k in range(1, years + 1):
        d = day.replace(year=day.year - k) if not (day.month == 2 and day.day == 29) else day.replace(year=day.year - k, day=28)
        key = f"{d.isoformat()}:{size[0]}x{size[1]}"
        if key in kept and k > 1:  # only last year's grid is needed again (for the season test)
            if kept[key]:
                out.append(kept[key])
            continue
        try:
            cands = search("sentinel-2-l2a", b, d - timedelta(days=10), d + timedelta(days=10), post, max_cloud=60, limit=20)
            sc, _, clear, _ = pick_scene(cands, b, lambda sz: zone_mask(z["geometry"], b, sz), get, tries=3)
            if not sc or clear < NEED_CLEAR:
                kept[key] = None
                continue
            a = read_grid(sc["id"], b, size, _offset(sc.get("baseline")), get)
            row = {"year": d.year, "day": sc["day"], **{x: v for x, v in shares(a, mask).items() if x != "clear_px"}}
            kept[key] = row
            out.append(row)
            if k == 1:
                last_grid = a
        except RuntimeError as exc:
            log.info("zones: usual %s: %s", d, exc)
    local.save_json(keep, kept, indent=1)
    return out, last_grid


def _confidence(p: dict, clear: float, seasonal) -> tuple[str, str]:
    if clear < 0.85:
        return "low", f"only {clear:.0%} of the zone was clear in one of the two pictures"
    if seasonal is None:
        return "medium", "one clear picture; last year's picture of these weeks was not clear enough to rule out the season"
    agree = sum(1 for y, x in p["cells"] if seasonal[y, x] == p["kind"]) / max(1, p["px"])
    if agree >= 0.5 and p["ha"] >= 2:
        return "high", f"clear pictures, and {agree:.0%} of it also differs from the same weeks last year (so not just the season)"
    return "medium", "clear pictures, but last year's picture of these weeks looks much the same (could be the season)"


def _changes_png(after_img, c, found: list[dict]):
    """The after picture, greyed, with the changed cells coloured and each patch boxed and lettered."""
    import numpy as np
    from PIL import Image, ImageDraw

    h, w = c.shape
    grey = after_img.convert("L").convert("RGB").resize((w, h))
    a = np.asarray(grey).astype(np.float32) * 0.55 + 100
    for k, (_, _, col) in CHANGE.items():
        rgb = tuple(int(col[i:i + 2], 16) for i in (1, 3, 5))
        a[c == k] = rgb
    im = Image.fromarray(a.clip(0, 255).astype(np.uint8))
    scale = max(1, round(900 / max(w, h)))
    if scale > 1:
        im = im.resize((w * scale, h * scale), Image.NEAREST)
    d = ImageDraw.Draw(im)
    for p in found:
        x0, y0, x1, y1 = (v * scale for v in p["box"])
        col = CHANGE[p["kind"]][2]
        d.rectangle([x0 - 2, y0 - 2, x1 + scale + 2, y1 + scale + 2], outline=col, width=2)
        d.text((x0, max(0, y0 - 12)), p["letter"], fill=(17, 24, 39))
    return im


def _letters(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _finds_inside(z: dict, since: str | None, rows=None) -> list[dict]:
    """What other watches, quakes and fighting records found inside the zone since the last check."""
    out = []
    geom = z["geometry"]
    try:
        from worldmodel_api import worthwatch

        for f in worthwatch.pool():
            if f.get("watch") == "zone" or f.get("lon") is None or f.get("lat") is None:
                continue
            if inside(float(f["lon"]), float(f["lat"]), geom) and (not since or str(f.get("when") or "9")[:10] >= since[:10]):
                out.append({"kind": f.get("watch"), "text": f.get("title"), "confidence": f.get("confidence"), "when": f.get("when"),
                            "open": f.get("open")})
    except Exception as exc:  # noqa: BLE001 - the check goes on without them
        log.info("zones: finds: %s", exc)
    try:
        kept = _read_json(local.home() / "forecasts" / "quakes.json", {})
        for q in (kept.get("quakes") or {}).values():
            if q.get("lat") is None or q.get("lon") is None:
                continue
            if (not since or str(q.get("t", ""))[:10] >= since[:10]) and inside(q["lon"], q["lat"], geom):
                out.append({"kind": "quake", "text": f"Earthquake M{q.get('mag', 0):.1f}" + (f", {q['depth']:.0f} km deep" if q.get("depth") else ""),
                            "when": str(q.get("t", ""))[:10]})
    except Exception as exc:  # noqa: BLE001
        log.info("zones: quakes: %s", exc)
    if rows is not None:
        try:
            b = bbox(geom)
            got = rows("""SELECT day, lat, lon, coalesce(deaths, 0) AS deaths FROM conflict_events
                          WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? AND day >= ?""",
                       [b[1], b[3], b[0], b[2], date.fromisoformat((since or (date.today() - timedelta(days=30)).isoformat())[:10])])
            got = [r for r in got if inside(r["lon"], r["lat"], geom)]
            if got:
                out.append({"kind": "fighting", "text": f"{len(got)} fighting or unrest events ({sum(r['deaths'] for r in got)} deaths)",
                            "when": str(max(r["day"] for r in got))[:10]})
        except Exception as exc:  # noqa: BLE001 - no conflict table in this build
            log.info("zones: fighting: %s", exc)
    return out[:30]


def _linz_new(z: dict, st: dict) -> list[dict]:
    """LINZ surveys covering the zone that were not there at the last check (New Zealand)."""
    from worldmodel_contract.thennow import in_nz

    c = z["centre"]
    if not in_nz(c[0], c[1]):
        return []
    try:
        from worldmodel_api import thennow

        rows, _, _ = thennow.surveys()
    except Exception:  # noqa: BLE001
        return []
    if not rows:
        return []
    b = z["bbox"]
    now = {r["slug"]: r for r in rows if r.get("bbox") and not (r["bbox"][2] < b[0] or r["bbox"][0] > b[2] or r["bbox"][3] < b[1] or r["bbox"][1] > b[3])}
    seen = set(st.get("linz") or [])
    st["linz"] = sorted(now)
    if not seen:
        return []
    return [{"title": r["title"], "years": f"{r.get('year_from')}" + (f"-{r['year_to']}" if r.get("year_to") != r.get("year_from") else ""),
             "layer": r.get("layer")} for k, r in now.items() if k not in seen]


def _aerials_new(z: dict, st: dict) -> list[dict]:
    """New years of national aerial photos (outside New Zealand) covering the zone's middle since the last check."""
    try:
        from worldmodel_api import aerials

        if not local.load_settings().get("aerials_on", True):
            return []
        c = z["centre"]
        now = {r["id"]: r for r in aerials.available(c[0], c[1]) if not r.get("now")}
    except Exception:  # noqa: BLE001
        return []
    seen = st.get("aerials")
    st["aerials"] = sorted(now)
    if seen is None:
        return []
    return [{"title": f"{r['country']} aerial photos {r['label']} ({r['who']})", "years": str(r["year"]), "layer": r["id"]}
            for k, r in now.items() if k not in set(seen)]


def _maxar_new(z: dict, st: dict) -> list[dict]:
    """Maxar Open Data pictures over the zone not reported before (at the first check, all of them)."""
    try:
        from worldmodel_api import maxar

        if not local.load_settings().get("maxar_on", True):
            return []
        b = z["bbox"]
        rows = maxar.in_box(b[0], b[1], b[2], b[3])
    except Exception:  # noqa: BLE001
        return []
    seen = set(st.get("maxar") or [])
    st["maxar"] = sorted(seen | {r["id"] for r in rows})
    return [{"id": r["id"], "when": r["when"], "sat": r["sat"], "event": r["event_title"], "new": r["new"],
             "who": r.get("who") or "Maxar", "radar": bool(r.get("radar")), "metres": r.get("metres"),
             "lon": round((r["box"][0] + r["box"][2]) / 2, 5), "lat": round((r["box"][1] + r["box"][3]) / 2, 5)}
            for r in rows if r["id"] not in seen]


def _ai_note(z: dict, before_path: Path, after_path: Path, settings: dict) -> dict:
    from PIL import Image, ImageDraw

    from worldmodel_api import spotting

    vm = spotting.vision_models(settings)
    model = vm.get("ask")
    if not model:
        return {"error": vm.get("error") or "no local model that can see pictures"}
    pics = [Image.open(p).convert("RGB") for p in (before_path, after_path)]
    side = 640
    pics = [im.resize((side, max(8, round(side * im.height / im.width)))) for im in pics]
    hh = max(im.height for im in pics)
    canvas = Image.new("RGB", (side * 2 + 8, hh + 30), (255, 255, 255))
    d = ImageDraw.Draw(canvas)
    for i, im in enumerate(pics):
        canvas.paste(im, (i * (side + 8), 30))
        d.text((i * (side + 8) + 6, 8), "BEFORE" if i == 0 else "AFTER", fill=(0, 0, 0))
    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=88)
    schema = {"type": "object", "required": ["changed", "words"], "properties": {"changed": {"type": "boolean"}, "words": {"type": "string"}}}
    prompt = (f"Two satellite pictures of the same place, '{z['name']}', about {max(z['km']):.1f} km across: BEFORE on the left, AFTER on the right. "
              "Say in one or two plain sentences what looks different (trees removed, new buildings, flooding, bare ground, crops cut...), "
              "or that nothing much changed. Cloud and shadow are not changes. Answer in JSON.")
    try:
        got = spotting.look(model, buf.getvalue(), prompt, schema, settings, timeout=240)
        return {"model": model, "changed": bool(got.get("changed")), "words": str(got.get("words") or "")[:600]}
    except Exception as exc:  # noqa: BLE001 - the report says so
        return {"model": model, "error": str(exc)[:200]}


def check_zone(z: dict, get: Get | None = None, post: Post | None = None, now: datetime | None = None,
               settings: dict | None = None, rows=None) -> dict:
    """Checks one zone now and keeps what it found. Returns the check (as check.json has it)."""
    import numpy as np

    get, post = get or _http_get, post or _http_post
    now = now or datetime.now(UTC)
    s = settings if settings is not None else local.load_settings()
    z = _shape({k: v for k, v in z.items() if k not in ("bbox", "centre", "km2", "km")})
    st = state(z)
    b, geom, on = z["bbox"], z["geometry"], {**DEFAULT_CHECKS, **(z.get("checks") or {})}
    today = now.date()
    last_pic = st.get("picture_day")
    start = date.fromisoformat(last_pic) + timedelta(days=1) if last_pic else today - timedelta(days=30)
    if (today - start).days > 60:
        start = today - timedelta(days=60)
    size = grid_size(b, GRID)
    mask = zone_mask(geom, b, size)
    px_ha = _px_ha(b, size)
    day_dir = zone_dir(z) / today.isoformat()
    out: dict = {"zone": {k: z.get(k) for k in ("id", "name", "group", "bbox", "centre", "km2", "km")}, "day": today.isoformat(),
                 "checked": now.isoformat(timespec="seconds"), "since": last_pic, "grid": {"size": list(size), "m": round(math.sqrt(px_ha * 10_000), 1)},
                 "attribution": ATTRIBUTION, "files": {}}

    cands = search("sentinel-2-l2a", b, start, today, post) if start <= today else []
    sc, small, clear, cloud = pick_scene(cands, b, lambda sz: zone_mask(geom, b, sz), get) if cands else (None, None, 0.0, 1.0)
    cloudy = sc is None or clear < NEED_CLEAR
    st["cloudy_run"] = (st.get("cloudy_run", 0) + 1) if cloudy else 0
    out["cloudy"] = cloudy
    out["candidates"] = len(cands)
    grid = None
    if sc is not None:
        out["picture"] = {"id": sc["id"], "day": sc["day"], "clear": round(clear, 3), "cloud": round(cloud, 3), "scene_cloud": sc.get("cloud")}
        if not cloudy:
            grid = read_grid(sc["id"], b, size, _offset(sc.get("baseline")), get)
    day_dir.mkdir(parents=True, exist_ok=True)
    full_km = float(s.get("zones_full_km", FULL_KM_DEFAULT) or FULL_KM_DEFAULT)
    after_img = None
    if sc is not None and not cloudy and on["pictures"]:
        psize, metres = picture_size(b, full_km)
        after_img = picture(sc["id"], b, psize, TRUE_COLOUR, get)
        after_img.save(day_dir / "after.jpg", "JPEG", quality=85)
        out["files"]["after"] = "after.jpg"
        picture(sc["id"], b, psize, PLANT_HEALTH, get).save(day_dir / "plant-health-after.jpg", "JPEG", quality=85)
        out["files"]["plant_health_after"] = "plant-health-after.jpg"
        out["picture"]["metres"] = metres
        prev = st.get("last_day")
        if prev and (zone_dir(z) / prev / "after.jpg").is_file():
            for src, dst in (("after.jpg", "before.jpg"), ("plant-health-after.jpg", "plant-health-before.jpg")):
                p = zone_dir(z) / prev / src
                if p.is_file():
                    (day_dir / dst).write_bytes(p.read_bytes())
                    out["files"][dst.replace("-", "_").replace(".jpg", "")] = dst
            out["before"] = {"day": st.get("picture_day"), "check": prev}

    # Radar when the optical pictures keep being cloudy.
    if cloudy and on["radar"] and s.get("zones_radar", True) and st["cloudy_run"] >= CLOUDY_RUN:
        try:
            r_c = search("sentinel-1-rtc", b, max(start, today - timedelta(days=30)), today, post, max_cloud=None, limit=5)
            if r_c:
                psize, metres = picture_size(b, full_km)
                picture(r_c[0]["id"], b, psize, RADAR, get, collection="sentinel-1-rtc").save(day_dir / "radar.jpg", "JPEG", quality=85)
                out["files"]["radar"] = "radar.jpg"
                out["radar"] = {"id": r_c[0]["id"], "day": r_c[0]["day"], "metres": metres}
        except Exception as exc:  # noqa: BLE001 - noted in the report
            out["radar"] = {"error": str(exc)[:200]}

    # Shares, usual and changed patches.
    patch_rows: list[dict] = []
    if grid is not None:
        sh = shares(grid, mask) if on["shares"] or on["patches"] else {}
        out["shares"] = {k: v for k, v in sh.items() if k != "clear_px"}
        prev_sh = st.get("shares")
        if prev_sh:
            out["shares_before"] = prev_sh
        usual, last_year = ([], None)
        if on["shares"] or on["patches"]:
            usual, last_year = _usual(z, date.fromisoformat(sc["day"]), b, size, mask, get, post, years=int(z.get("usual_years", 3)))
        if usual:
            out["usual"] = {k: [min(u[k] for u in usual if u.get(k) is not None), max(u[k] for u in usual if u.get(k) is not None)]
                            for k in ("green", "water", "bare") if any(u.get(k) is not None for u in usual)}
            out["usual_years"] = usual
        prev_grid_p = zone_dir(z) / str(st.get("last_day") or "none") / "grid.npz"
        if on["patches"] and prev_grid_p.is_file():
            try:
                with np.load(prev_grid_p) as f:
                    before = np.stack([f["nd"], f["nw"], f["nb"], f["scl"], f["data"]]).astype(np.float64)
            except Exception:  # noqa: BLE001
                before = None
            if before is not None and before.shape[1:] == grid.shape[1:]:
                c, both = classes(before, grid, mask)
                changed = int((c > 0).sum())
                seen = int(both.sum()) or 1
                out["changed_share"] = round(changed / seen, 4)
                if changed / seen > 0.3:
                    out["widespread"] = ("Over 30% of the zone changed between the two pictures: most likely the season, haze or "
                                         "different light, so no single patches are listed.")
                else:
                    seasonal = classes(last_year, grid, mask)[0] if last_year is not None and last_year.shape[1:] == grid.shape[1:] else None
                    found = patches(c, px_ha)
                    clear_both = min(clear, float(st.get("clear") or clear))
                    for i, p in enumerate(found):
                        conf, why = _confidence(p, clear_both, seasonal)
                        lon, lat = _cell_lonlat(b, size, p["cx"], p["cy"])
                        x0, y0, x1, y1 = p["box"]
                        w_, n_ = _cell_lonlat(b, size, x0 - 0.5, y0 - 0.5)
                        e_, s_ = _cell_lonlat(b, size, x1 + 0.5, y1 + 0.5)
                        p["letter"] = _letters(i)
                        patch_rows.append({"letter": p["letter"], "kind": CHANGE[p["kind"]][0], "label": CHANGE[p["kind"]][1], "ha": p["ha"],
                                           "lon": round(lon, 5), "lat": round(lat, 5), "box": [round(w_, 5), round(s_, 5), round(e_, 5), round(n_, 5)],
                                           "confidence": conf, "why": why})
                    if after_img is not None:
                        _changes_png(after_img, c, found).save(day_dir / "changes.png")
                        out["files"]["changes"] = "changes.png"
                    gj = {"type": "FeatureCollection", "features": [
                        {"type": "Feature", "properties": {k: v for k, v in p.items() if k != "box"}, "geometry": box_shape(p["box"])}
                        for p in patch_rows]}
                    local.save_json(day_dir / "changes.geojson", gj)
                    out["files"]["changes_geojson"] = "changes.geojson"
        np.savez_compressed(day_dir / "grid.npz", nd=grid[0].astype(np.float16), nw=grid[1].astype(np.float16),
                            nb=grid[2].astype(np.float16), scl=grid[3].astype(np.uint8), data=(grid[4] > 0).astype(np.uint8) * 255)
    out["patches"] = patch_rows

    # What else is inside, new aerial photos, the AI's words.
    if on["finds"]:
        out["finds"] = _finds_inside(z, st.get("checked"), rows)
    if on["linz"]:
        new = _linz_new(z, st) + _aerials_new(z, st)
        if new:
            out["linz_new"] = new
    if on.get("lidar", True):
        try:
            from worldmodel_api import lidar

            lid = lidar.zone_check(z)
            if lid:
                out["lidar_new"] = lid
        except Exception as exc:  # noqa: BLE001 - the laser card says what is wrong
            log.info("zones: lidar: %s", exc)
    if on.get("maxar", True):
        mx = _maxar_new(z, st)
        if mx:
            out["maxar_new"] = mx
    if on["ai"] and "before" in out["files"] and "after" in out["files"]:
        out["ai"] = _ai_note(z, day_dir / "before.jpg", day_dir / "after.jpg", s)

    out["confidence"] = max((p["confidence"] for p in patch_rows), key=lambda c: {"high": 3, "medium": 2, "low": 1}[c], default=None)
    out["summary"] = summary(out)
    _write_figures(day_dir, out)
    local.save_json(day_dir / "check.json", out, indent=1)
    (day_dir / "report.html").write_text(report_html(z, out), encoding="utf-8")
    out["files"]["report"] = "report.html"
    local.save_json(day_dir / "check.json", out, indent=1)

    st["checked"] = now.isoformat(timespec="seconds")
    st.pop("error", None)
    st.pop("checking", None)
    if grid is not None:
        st.update(picture_day=sc["day"], last_day=today.isoformat(), shares=out.get("shares"), clear=round(clear, 3))
    elif sc is not None and not last_pic:
        st["picture_day"] = None
    _save_state(z, st)
    return out


def summary(c: dict) -> str:
    """One line for the list: what changed, or why nothing can be said."""
    if c.get("cloudy"):
        n = c.get("candidates", 0)
        words = "No new picture yet" if not n else f"Cloudy ({n} picture{'s' if n != 1 else ''} looked at)"
        if c.get("radar", {}).get("day"):
            words += f"; radar picture of {c['radar']['day']} saved"
        return words
    ps = c.get("patches") or []
    if c.get("widespread"):
        return "Changed all over (season or haze), no single patches"
    if ps:
        big = ps[0]
        more = f" and {len(ps) - 1} more" if len(ps) > 1 else ""
        return f"Possible {big['ha']:g} ha {big['label']}{more}"
    sh = c.get("shares") or {}
    usual = c.get("usual") or {}
    odd = [k for k in ("green", "water", "bare") if k in usual and sh.get(k) is not None
           and not (usual[k][0] - 0.02 <= sh[k] <= usual[k][1] + 0.02)]
    if odd:
        k = odd[0]
        return f"{ {'green': 'Green', 'water': 'Water', 'bare': 'Bare or built'}[k] } share {sh[k]:.0%}, {'above' if sh[k] > usual[k][1] else 'below'} usual"
    if c.get("before"):
        return "No change worth a look"
    return "First picture kept; changes show from the next check"


def _write_figures(day_dir: Path, c: dict) -> None:
    with open(day_dir / "figures.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["measure", "now", "last_check", "usual_low", "usual_high"])
        for k in ("green", "water", "bare"):
            u = (c.get("usual") or {}).get(k) or [None, None]
            w.writerow([k, (c.get("shares") or {}).get(k), (c.get("shares_before") or {}).get(k), u[0], u[1]])
        w.writerow([])
        w.writerow(["patch", "kind", "hectares", "lon", "lat", "confidence", "why"])
        for p in c.get("patches") or []:
            w.writerow([p["letter"], p["label"], p["ha"], p["lon"], p["lat"], p["confidence"], p["why"]])
    c["files"]["figures"] = "figures.csv"


def _pct(v) -> str:
    return "–" if v is None else f"{v:.0%}" if v >= 0.1 else f"{v:.1%}"


def report_html(z: dict, c: dict) -> str:
    """The check as a page of its own (works offline: the pictures sit beside it)."""
    e = html.escape
    f = c.get("files") or {}
    pic = c.get("picture") or {}
    rows = []
    for k, label in (("green", "Green (plants)"), ("bare", "Bare or built"), ("water", "Water")):
        u = (c.get("usual") or {}).get(k)
        rows.append(f"<tr><th>{label}</th><td>{_pct((c.get('shares') or {}).get(k))}</td><td>{_pct((c.get('shares_before') or {}).get(k))}</td>"
                    f"<td>{_pct(u[0]) + ' to ' + _pct(u[1]) if u else '–'}</td></tr>")
    imgs = "".join(f"<figure><img src='{e(f[k])}' alt='{e(t)}'><figcaption>{e(t)}</figcaption></figure>"
                   for k, t in (("before", f"Before · {(c.get('before') or {}).get('day') or ''}"), ("after", f"After · {pic.get('day', '')}"),
                                ("changes", "Changed patches"), ("radar", "Radar (through cloud)")) if k in f)
    pats = "".join(f"<li><b>{e(p['letter'])} · {p['ha']:g} ha, {e(p['label'])}</b> ({e(p['confidence'])}): {e(p['why'])}. "
                   f"<span class='m'>{p['lat']:.4f}, {p['lon']:.4f}</span></li>" for p in c.get("patches") or [])
    finds = "".join(f"<li>{e(str(x.get('text')))}{' · ' + e(str(x['when'])[:10]) if x.get('when') else ''}</li>" for x in c.get("finds") or [])
    linz = "".join(f"<li>New aerial photos: {e(x['title'])}</li>" for x in c.get("linz_new") or [])
    linz += "".join(f"<li>New laser survey: {e(x['title'])} ({e(x['years'])}), being worked out for the zone's laser card</li>"
                    for x in c.get("lidar_new") or [])
    linz += "".join(f"<li>{e(x.get('who') or 'Maxar')} {'radar' if x.get('radar') else 'sharp'} picture {e(x['when'])} ({e(x['sat'])}, {e(x['event'] or '')})</li>"
                    for x in c.get("maxar_new") or [])
    ai = c.get("ai") or {}
    ai_html = (f"<h2>Local AI note</h2><p>{e(ai['words'])}</p><p class='m'>From {e(ai.get('model', ''))} on your computer, reading the two pictures. It can be wrong.</p>"
               if ai.get("words") else (f"<p class='m'>Local AI note: {e(ai['error'])}</p>" if ai.get("error") else ""))
    head = (f"Picture of {e(pic.get('day', '?'))} (Sentinel-2, {pic.get('metres', 10):g} m, {pic.get('clear', 0):.0%} of the zone clear)"
            if pic and not c.get("cloudy") else e(c.get("summary") or ""))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(z['name'])} · check of {e(c['day'])}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;color:#111827;max-width:1100px;margin:24px auto;padding:0 16px}}
h1{{font-size:26px;margin:0}}h2{{font-size:18px;margin:22px 0 8px}}.m{{color:#4b5563;font-size:13px}}
.pics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}}figure{{margin:0}}img{{width:100%;border-radius:6px}}
figcaption{{font-size:13px;color:#374151}}table{{border-collapse:collapse}}th,td{{padding:6px 12px;border-bottom:1px solid #e5e7eb;text-align:left}}
@media print{{body{{margin:0}}}}</style></head><body>
<p class="m">My zones · {e(z.get('group') or '')}</p><h1>{e(z['name'])}: check of {e(c['day'])}</h1>
<p class="m">{head}{' · against the last check' if c.get('before') else ''}</p>
<p><b>{e(c.get('summary') or '')}</b></p>
<div class="pics">{imgs}</div>
<h2>Figures for the whole zone</h2><table><tr><th>Measure</th><th>Now</th><th>Last check</th><th>Usual for these weeks</th></tr>{''.join(rows)}</table>
{f'<p class="m">{e(c["widespread"])}</p>' if c.get('widespread') else ''}
<h2>Changed patches</h2>{f'<ul>{pats}</ul>' if pats else '<p class="m">None of 1 ha or more.</p>'}
<h2>Found inside the zone since the last check</h2>{f'<ul>{finds}{linz}</ul>' if finds or linz else '<p class="m">Nothing.</p>'}
{ai_html}
<p class="m">Findings are possibilities: a change in colour says green, bare or wet, not why. {e(ATTRIBUTION)}. Zone {z['km2']:,.2f} km², measured on a {c['grid']['m']:g} m grid.</p>
</body></html>"""


# ============================================================================= running checks
_BUSY = threading.Lock()
_STATE: dict = {"working": None, "queue": []}


def overview(settings: dict | None = None) -> dict:
    out = []
    now = datetime.now(UTC)
    for z in zones(settings):
        st = state(z)
        last = checks(z)[:1]
        out.append({**z, "checked": st.get("checked"), "picture_day": st.get("picture_day"), "error": st.get("error"),
                    "next": next_check(z, st, now).isoformat(timespec="minutes"), "last": last[0] if last else None,
                    "folder": str(zone_dir(z)), "cloudy_run": st.get("cloudy_run", 0)})
    return {"zones": out, "working": _STATE["working"], "queue": list(_STATE["queue"]), "folder": str(root()),
            "attribution": ATTRIBUTION, "max": MAX_ZONES}


def run_due(force: list[str] | None = None, rows=None, settings: dict | None = None, say: Callable[[str], None] | None = None) -> int:
    """Checks the zones that are due (or the ones named) one after another, here and now. Returns how many."""
    if not _BUSY.acquire(blocking=False):
        return 0
    n = 0
    try:
        s = settings if settings is not None else local.load_settings()
        todo = [z for z in zones(s) if (z["id"] in force if force else is_due(z))]
        _STATE["queue"] = [z["id"] for z in todo]
        for z in todo:
            if not force:  # a timed round steps aside while someone uses the app (quiet.py); "Check now" does not
                quiet.pause_if_busy(local.load_settings, "my zones")
            st0 = state(z)
            busy_since = st0.get("checking")
            if busy_since and datetime.now(UTC) - datetime.fromisoformat(busy_since) < timedelta(minutes=30):
                continue  # the app and the hourly task can both look; one checks a zone at a time
            st0["checking"] = datetime.now(UTC).isoformat(timespec="seconds")
            _save_state(z, st0)
            _STATE["working"] = z["name"]
            try:
                c = check_zone(z, settings=s, rows=rows)
                n += 1
                if say:
                    say(f"zone {z['name']}: {c.get('summary')}")
            except Exception as exc:  # noqa: BLE001 - the next zone goes on; the list shows the error
                log.warning("zones: %s: %s", z["name"], exc)
                st = state(z)
                st.pop("checking", None)
                st["error"] = str(exc)[:300]
                st["checked"] = datetime.now(UTC).isoformat(timespec="seconds")
                _save_state(z, st)
                if say:
                    say(f"zone {z['name']}: FAILED {exc}")
            finally:
                _STATE["queue"] = [q for q in _STATE["queue"] if q != z["id"]]
        if n:
            try:
                from worldmodel_api import worthwatch

                worthwatch.forget()
            except Exception:  # noqa: BLE001
                pass
    finally:
        _STATE["working"] = None
        _BUSY.release()
    return n


def check_now(zid: str | None = None, rows=None) -> bool:
    """Starts checks in the background (one zone, or all that are due). False if checks are running."""
    if _BUSY.locked():
        return False
    threading.Thread(target=run_due, kwargs={"force": [zid] if zid else None, "rows": rows}, daemon=True, name="zonewatch").start()
    return True


def check_all_now(rows=None) -> bool:
    if _BUSY.locked():
        return False
    ids = [z["id"] for z in zones()]
    threading.Thread(target=run_due, kwargs={"force": ids, "rows": rows}, daemon=True, name="zonewatch").start()
    return True


def start(settings: Callable[[], dict], rows=None, first_wait: float = 240, every: float = 900) -> None:
    """Looks every 15 minutes, while the app runs, for zones that are due."""
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "my zones", "night")  # waits for a quiet moment in quiet hours (quiet.py)
            try:
                if settings().get("zones_on", True):
                    run_due(rows=rows)
            except Exception as exc:  # noqa: BLE001 - tried again next time
                log.warning("zones: %s", exc)
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="zonewatch-timer").start()


# ============================================================================= finds for the Briefing and the Satellite home
def finds() -> list[dict]:
    """Each zone's patches from its latest check, as Worth a look finds (the zone's 'Tell me when' decides which)."""
    out = []
    for z in zones():
        if z.get("alert") == "none":
            continue
        last = next(iter(checks(z)), None)
        if not last:
            continue
        try:
            c = check_detail(z, last["day"])
        except KeyError:
            continue
        for p in c.get("patches") or []:
            if z.get("alert", "high") == "high" and p["confidence"] != "high":
                continue
            out.append({"id": f"zone:{z['id']}:{last['day']}:{p['letter']}", "watch": "zone", "group": "Zones",
                        "title": f"Zone \"{z['name']}\": possible {p['ha']:g} ha {p['label']}", "confidence": p["confidence"],
                        "why": p["why"], "lon": p["lon"], "lat": p["lat"], "size": p["ha"],
                        "open": f"/spotting?tab=zones&zone={z['id']}&check={last['day']}", "open_label": "Zone report",
                        "mark_kind": "zone", "mark_id": f"{z['id']}:{last['day']}:{p['letter']}",
                        "when": (c.get("picture") or {}).get("day"), "when_kind": "picture"})
        sharp = lambda v: "about 30-50 cm" if not v else f"about {round(v * 100)} cm" if v < 1 else f"about {v:.0f} m"  # noqa: E731
        for m in c.get("maxar_new") or []:  # Maxar's sharp pictures: few and worth a look whatever the setting
            out.append({"id": f"zone:{z['id']}:{last['day']}:maxar:{m['id']}", "watch": "zone", "group": "Zones",
                        "title": f"Zone \"{z['name']}\": {m.get('who') or 'Maxar'} {'radar' if m.get('radar') else 'sharp'} picture of {m['when']} ({m['event']})",
                        "confidence": "high",
                        "why": (f"ICEYE released an open radar picture ({m['sat']}) that covers part of the zone." if m.get("radar") else
                                f"{m.get('who') or 'Maxar'} released a free {m['sat']} picture ({sharp(m.get('metres'))}) that covers part of the zone."),
                        "lon": m["lon"], "lat": m["lat"], "size": None,
                        "open": f"/spotting?tab=thennow&lon={m['lon']}&lat={m['lat']}&z=15&pick={m['id']}", "open_label": "Then and now",
                        "mark_kind": "zone", "mark_id": f"{z['id']}:{last['day']}:maxar", "when": m["when"], "when_kind": "picture"})
    return out


# ============================================================================= export, import and the month's summary
def export_geojson() -> dict:
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {k: z[k] for k in ("id", "name", "group", "colour", "kind", "every", "km2")},
         "geometry": z["geometry"]} for z in zones()]}


def export_kml() -> str:
    e = html.escape
    parts = []
    for z in zones():
        polys = "".join(
            "<Polygon><outerBoundaryIs><LinearRing><coordinates>" + " ".join(f"{p[0]},{p[1]}" for p in ring)
            + "</coordinates></LinearRing></outerBoundaryIs></Polygon>" for ring in rings(z["geometry"]))
        geom = polys if len(rings(z["geometry"])) == 1 else f"<MultiGeometry>{polys}</MultiGeometry>"
        parts.append(f"<Placemark><name>{e(z['name'])}</name><description>{e(z.get('group') or '')}</description>{geom}</Placemark>")
    return ('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>My zones</name>'
            + "".join(parts) + "</Document></kml>")


def parse_import(text: str) -> list[dict]:
    """Outlines from a GeoJSON or KML file: [{name, geometry}] (polygons only)."""
    text = (text or "").strip()
    out = []
    if text.startswith("{"):
        gj = json.loads(text)
        feats = gj.get("features") if gj.get("type") == "FeatureCollection" else [gj] if gj.get("type") == "Feature" else \
            [{"type": "Feature", "properties": {}, "geometry": gj}]
        for i, f in enumerate(feats or []):
            g = (f or {}).get("geometry") or {}
            if g.get("type") in ("Polygon", "MultiPolygon"):
                p = f.get("properties") or {}
                out.append({"name": str(p.get("name") or p.get("Name") or p.get("NAME") or f"Imported {i + 1}")[:60],
                            "geometry": clean_geometry(g)})
        return out
    import xml.etree.ElementTree as ET

    root_el = ET.fromstring(text)
    for i, pm in enumerate(el for el in root_el.iter() if el.tag.endswith("Placemark")):
        name = next((el.text for el in pm.iter() if el.tag.endswith("name") and el.text), None) or f"Imported {i + 1}"
        polys = []
        for el in pm.iter():
            if el.tag.endswith("outerBoundaryIs"):
                co = next((x.text for x in el.iter() if x.tag.endswith("coordinates") and x.text), "")
                ring = [[float(v) for v in t.split(",")[:2]] for t in co.split() if "," in t]
                if len(ring) >= 3:
                    polys.append([ring])
        if polys:
            g = {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {"type": "MultiPolygon", "coordinates": polys}
            out.append({"name": name.strip()[:60], "geometry": clean_geometry(g)})
    return out


def month_summary(month: str) -> dict:
    """Every zone's checks in one month (YYYY-MM): what each found, with its pictures."""
    if not re.match(r"^\d{4}-\d{2}$", month or ""):
        raise ValueError("month as YYYY-MM")
    out = []
    for z in zones():
        got = [c for c in checks(z) if c["day"].startswith(month)]
        out.append({"id": z["id"], "name": z["name"], "group": z.get("group"), "checks": got,
                    "changes": sum(1 for c in got if c.get("confidence")), "cloudy": sum(1 for c in got if c.get("cloudy"))})
    return {"month": month, "zones": out}


def month_html(month: str, prefix: str = "") -> str:
    """The month's summary as a page, saved as <data folder>/zones/summary-<month>.html (pictures linked from each zone's
    folder). prefix goes before each link when the page is served by the API instead."""
    e = html.escape
    m = month_summary(month)
    by = {z["id"]: z for z in zones()}
    parts = []
    for row in m["zones"]:
        z = by[row["id"]]
        rel = prefix + zone_dir(z).name
        items = "".join(
            f"<tr><td><a href='{rel}/{c['day']}/report.html'>{c['day']}</a></td><td>{e(c.get('summary') or '')}</td>"
            f"<td>{e(c.get('confidence') or '')}</td><td>{'<img src=' + chr(39) + rel + '/' + c['day'] + '/after.jpg' + chr(39) + '>' if (zone_dir(z) / c['day'] / 'after.jpg').is_file() else ''}</td></tr>"
            for c in row["checks"])
        parts.append(f"<h2>{e(row['name'])} <span class='m'>{e(row.get('group') or '')}</span></h2>"
                     + (f"<table>{items}</table>" if items else "<p class='m'>No checks this month.</p>"))
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>My zones · {e(month)}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;color:#111827;max-width:1100px;margin:24px auto;padding:0 16px}}.m{{color:#4b5563;font-size:13px;font-weight:400}}
td{{padding:6px 10px;border-bottom:1px solid #e5e7eb;vertical-align:top}}img{{width:220px;border-radius:4px}}</style></head><body>
<h1>My zones: {e(month)}</h1>{''.join(parts)}<p class="m">{e(ATTRIBUTION)}</p></body></html>"""
    if not prefix:
        (root() / f"summary-{month}.html").write_text(page, encoding="utf-8")
    return page
