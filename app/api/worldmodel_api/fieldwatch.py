"""Field watch: how green each of your fields is, from every Sentinel-2 picture, against the same
weeks of the three years before, with flags for changes worth a look.

Greenness is NDVI, (near infrared - red) / (near infrared + red), averaged over the field by
Microsoft Planetary Computer's statistics service from the Sentinel-2 L2A pictures (10 m). Each
picture's scene classification is read over the field too, and a picture counts only when most
of the field is clear (no cloud, cloud shadow or haze). The past years are read one picture per
ten days (the clearest), this year every picture. Readings are kept per field, so later checks
only read new pictures. Flags are possibilities: greenness says green or bare, not which crop,
and a missing week is usually cloud.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from statistics import median
from typing import Callable

from worldmodel_api import quiet
from worldmodel_contract import local

log = logging.getLogger(__name__)

PC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
PC_STATS = "https://planetarycomputer.microsoft.com/api/data/v1/item/statistics"
UA = {"User-Agent": "worldmodel (personal research tool)"}
CLEAR = {4, 5, 6, 11}      # scene classes: vegetation, bare soil, water, snow
NEED_CLEAR = 0.8           # share of the field that must be clear
PAST_YEARS = 3
BIN_DAYS = 10              # past years: one picture per ten days
CHECK_DAYS = 5             # a field is read again after this many days
MAX_FIELDS = 50
MAX_HA = 2_000             # a "field" bigger than this is refused (it would be slow and mean little)
ATTRIBUTION = "Contains modified Copernicus Sentinel data, read through Microsoft Planetary Computer"
Post = Callable[[str, dict, dict | None], "object"]


# ----------------------------------------------------------------------------- your fields
def _dir() -> Path:
    d = local.user_dir() / "spotting"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fields_file() -> Path:
    return _dir() / "fields.json"


def readings_dir() -> Path:
    d = local.home() / "live" / "fields"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _readings_file(fid: str) -> Path:
    return readings_dir() / f"{fid}.json"


def fields() -> list[dict]:
    try:
        return json.loads(_fields_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save_fields(rows: list[dict]) -> None:
    local.save_json(_fields_file(), rows, indent=1)


def box_around(lon: float, lat: float, metres: float) -> list[list[list[float]]]:
    """A square of the given side round a point, as polygon coordinates."""
    dy = metres / 2 / 111_320
    dx = dy / max(0.05, math.cos(math.radians(lat)))
    w, e, s, n = round(lon - dx, 6), round(lon + dx, 6), round(lat - dy, 6), round(lat + dy, 6)
    return [[[w, s], [e, s], [e, n], [w, n], [w, s]]]


def area_ha(ring: list[list[float]]) -> float:
    """Area of a lon/lat ring in hectares (small areas, flat-earth sum)."""
    lat0 = sum(p[1] for p in ring) / len(ring)
    k = 111_320 * math.cos(math.radians(lat0))
    pts = [(p[0] * k, p[1] * 110_574) for p in ring]
    a = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        a += x1 * y2 - x2 * y1
    return abs(a) / 2 / 10_000


def add_field(name: str, geometry: dict | None = None, lon: float | None = None, lat: float | None = None, metres: float = 200,
              limit: int = MAX_FIELDS) -> dict:
    rows = fields()
    if len(rows) >= limit:
        raise ValueError(f"you are watching {len(rows)} fields already (at most {limit}; Settings > Satellite)")
    if geometry is None:
        if lon is None or lat is None:
            raise ValueError("a field needs a place (lon, lat) or an outline")
        if not (20 <= metres <= 3000):
            raise ValueError("the square's side must be 20 m to 3 km")
        geometry = {"type": "Polygon", "coordinates": box_around(float(lon), float(lat), float(metres))}
    if geometry.get("type") != "Polygon" or not geometry.get("coordinates") or len(geometry["coordinates"][0]) < 4:
        raise ValueError("a field's outline must be one polygon")
    ring = geometry["coordinates"][0]
    ha = area_ha(ring)
    if ha > MAX_HA:
        raise ValueError(f"that is {ha:,.0f} ha; a field can be at most {MAX_HA:,} ha")
    cx = sum(p[0] for p in ring[:-1]) / (len(ring) - 1)
    cy = sum(p[1] for p in ring[:-1]) / (len(ring) - 1)
    f = {"id": uuid.uuid4().hex[:10], "name": (name or "").strip()[:60] or f"Field {len(rows) + 1}", "geometry": geometry,
         "lon": round(cx, 5), "lat": round(cy, 5), "ha": round(ha, 2), "added": datetime.now(UTC).isoformat(timespec="seconds")}
    rows.append(f)
    _save_fields(rows)
    return f


def remove_field(fid: str) -> bool:
    rows = fields()
    keep = [r for r in rows if r["id"] != fid]
    if len(keep) == len(rows):
        return False
    _save_fields(keep)
    try:
        _readings_file(fid).unlink()
    except OSError:
        pass
    return True


def rename_field(fid: str, name: str) -> dict:
    rows = fields()
    for r in rows:
        if r["id"] == fid:
            r["name"] = (name or "").strip()[:60] or r["name"]
            _save_fields(rows)
            return r
    raise KeyError(fid)


# ----------------------------------------------------------------------------- reading the pictures
_client = None
_client_lock = threading.Lock()


def _post(url: str, body: dict, params: dict | None = None):
    """One shared connection for every field (a new client per request built a new SSL context each time: most of
    the field watch's CPU after the picture lists themselves)."""
    import httpx

    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(timeout=90, headers=UA)
        c = _client
    return c.post(url, params=params, json=body)


def scenes(geometry: dict, start: date, end: date, post: Post | None = None, max_cloud: int = 70) -> list[dict]:
    """Sentinel-2 L2A pictures over the field between two days: id, day, cloud (whole picture %)."""
    post = post or _post
    out, token = [], None
    for _ in range(20):
        body = {"collections": ["sentinel-2-l2a"], "intersects": geometry, "datetime": f"{start.isoformat()}/{end.isoformat()}T23:59:59Z",
                "limit": 200, "query": {"eo:cloud_cover": {"lt": max_cloud}}, "sortby": [{"field": "datetime", "direction": "asc"}],
                # only what is read below: whole items (every band's links) made each page megabytes of JSON to decode
                "fields": {"include": ["id", "properties.datetime", "properties.eo:cloud_cover"],
                           "exclude": ["assets", "geometry", "bbox", "links", "stac_extensions"]}}
        if token:
            body["token"] = token
        r = post(PC_STAC, body, None)
        if getattr(r, "status_code", 0) != 200:
            raise RuntimeError(f"Planetary Computer's picture search answered {getattr(r, 'status_code', '?')}")
        j = r.json()
        for f in j.get("features") or []:
            p = f.get("properties") or {}
            out.append({"id": f["id"], "day": str(p.get("datetime", ""))[:10], "cloud": p.get("eo:cloud_cover")})
        nxt = next((ln for ln in j.get("links") or [] if ln.get("rel") == "next"), None)
        token = ((nxt or {}).get("body") or {}).get("token") if nxt else None
        if not token:
            break
    by_day: dict[str, dict] = {}
    for s in out:  # the same day on two tiles or orbits: keep the clearest
        if s["day"] not in by_day or (s["cloud"] or 100) < (by_day[s["day"]]["cloud"] or 100):
            by_day[s["day"]] = s
    return sorted(by_day.values(), key=lambda s: s["day"])


def thin(rows: list[dict], days: int = BIN_DAYS) -> list[dict]:
    """The clearest picture in each run of `days` days."""
    best: dict[int, dict] = {}
    for s in rows:
        k = date.fromisoformat(s["day"]).toordinal() // days
        if k not in best or (s["cloud"] or 100) < (best[k]["cloud"] or 100):
            best[k] = s
    return sorted(best.values(), key=lambda s: s["day"])


def _stats(item: str, feature: dict, params: dict, post: Post) -> dict | None:
    r = post(PC_STATS, feature, {"collection": "sentinel-2-l2a", "item": item, **params})
    if getattr(r, "status_code", 0) != 200:
        return None
    st = ((r.json().get("properties") or {}).get("statistics") or {})
    return next(iter(st.values()), None)


def reading(item: str, geometry: dict, post: Post | None = None) -> dict:
    """One picture over one field: clear share and (when clear enough) mean greenness."""
    post = post or _post
    feature = {"type": "Feature", "properties": {}, "geometry": geometry}
    scl = _stats(item, feature, {"assets": "SCL", "categorical": "true"}, post)
    if not scl:
        return {"clear": None, "ndvi": None, "error": "no scene classes"}
    hist = scl.get("histogram") or [[], []]
    total = sum(hist[0]) or 0
    clear = sum(c for c, v in zip(hist[0], hist[1]) if int(v) in CLEAR) / total if total else 0.0
    if clear < NEED_CLEAR:
        return {"clear": round(clear, 2), "ndvi": None}
    nd = _stats(item, feature, {"assets": ["B04", "B08"], "asset_as_band": "true", "expression": "(B08-B04)/(B08+B04)"}, post)
    if not nd or nd.get("mean") is None or not math.isfinite(nd["mean"]):
        return {"clear": round(clear, 2), "ndvi": None, "error": "no greenness"}
    return {"clear": round(clear, 2), "ndvi": round(float(nd["mean"]), 3), "spread": round(float(nd.get("std") or 0), 3)}


def readings(fid: str) -> dict:
    try:
        return json.loads(_readings_file(fid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"rows": {}, "checked": None}


def check_field(f: dict, post: Post | None = None, today: date | None = None, pause: float = 0.2,
                this_bin: int | None = None, past_bin: int = BIN_DAYS, workers: int = 1) -> dict:
    """Reads the pictures not read before (this year every one, or one per `this_bin` days; past years one
    per `past_bin` days). `workers` reads that many pictures at a time: a field's first reading is a hundred or so
    pictures, two questions each, and one at a time took three to four minutes a field."""
    today = today or date.today()
    data = readings(f["id"])
    rows: dict = data.setdefault("rows", {})
    this_from = today - timedelta(days=365)
    want = scenes(f["geometry"], this_from, today, post)
    if this_bin:
        want = thin(want, this_bin)
    for k in range(1, PAST_YEARS + 1):
        a = this_from.replace(year=this_from.year - k) if not (this_from.month == 2 and this_from.day == 29) else this_from - timedelta(days=365 * k)
        want += thin(scenes(f["geometry"], a, a + timedelta(days=365), post), past_bin)
    new = [s for s in want if s["id"] not in rows]

    def one(i_s: tuple[int, dict]) -> tuple[dict, dict]:
        i, s = i_s
        if i >= max(1, workers) and pause:
            time.sleep(pause)
        try:
            return s, reading(s["id"], f["geometry"], post)
        except Exception as exc:  # noqa: BLE001 - one picture; the rest go on
            return s, {"clear": None, "ndvi": None, "error": str(exc)[:80]}

    if workers > 1 and len(new) > 1:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="fieldread") as pool:
            got = list(pool.map(one, enumerate(new)))
    else:
        got = [one(x) for x in enumerate(new)]
    for s, r in got:
        rows[s["id"]] = {"day": s["day"], **r}
    data["checked"] = datetime.now(UTC).isoformat(timespec="seconds")
    local.save_json(_readings_file(f["id"]), data)
    return data


# ----------------------------------------------------------------------------- flags
@lru_cache(maxsize=16384)
def _doy(day: str) -> int:  # kept: the watches' look asked it over a million times for a few thousand days
    return date.fromisoformat(day).timetuple().tm_yday


def usual(past: list[tuple[str, float]], day: str, window: int = 12) -> float | None:
    """The median greenness of the past years' readings within `window` days of the same time of year."""
    return _usual_in(_by_doy(past), day, window)


@lru_cache(maxsize=1024)
def _near_days(b: int, window: int) -> tuple[int, ...]:
    """Every day of the year (1-366) within `window` days of day b, the year wrapping round (as usual() counts)."""
    return tuple(a for a in range(1, 367) if min(abs(a - b), 365 - abs(a - b)) <= window)


def _by_doy(past: list[tuple[str, float]]) -> dict[int, list[float]]:
    out: dict[int, list[float]] = {}
    for p, v in past:
        out.setdefault(_doy(p), []).append(v)
    return out


def _usual_in(by_doy: dict[int, list[float]], day: str, window: int = 12) -> float | None:
    # Readings sorted by day of the year once per field: scanning every past reading for every day of this year
    # was most of the watches' work (a few thousand days x a few thousand readings, per field, per look).
    near = [v for a in _near_days(_doy(day), window) for v in by_doy.get(a, ())]
    return median(near) if len(near) >= 2 else None


def flags(rows: list[dict], today: date | None = None) -> dict:
    """This year's line, the usual line, and flags with confidence and reasons."""
    today = today or date.today()
    cut = (today - timedelta(days=365)).isoformat()
    ok = sorted((r for r in rows if r.get("ndvi") is not None), key=lambda r: r["day"])
    now = [(r["day"], r["ndvi"]) for r in ok if r["day"] >= cut]
    past = [(r["day"], r["ndvi"]) for r in ok if r["day"] < cut]
    cloudy = sum(1 for r in rows if r["day"] >= cut and r.get("ndvi") is None)
    by_doy = _by_doy(past)
    line = [{"day": d, "ndvi": v, "usual": (round(u, 3) if (u := _usual_in(by_doy, d)) is not None else None)} for d, v in now]
    years_past = len({d[:4] for d, _ in past})
    out: list[dict] = []
    recent = [p for p in line if p["day"] >= (today - timedelta(days=60)).isoformat()]
    with_usual = [p for p in recent if p["usual"] is not None]

    def conf(n: int) -> str:
        return "high" if n >= 3 and years_past >= 2 else "medium" if n >= 2 else "low"

    low = [p for p in with_usual if p["ndvi"] < 0.3 and p["usual"] >= 0.5]
    if low and len(low) >= max(1, len(with_usual) - 1):
        out.append({"flag": "bare", "label": "Possibly left bare or ploughed", "confidence": conf(len(low)),
                    "reasons": f"greenness under 0.3 in {len(low)} clear pictures in the last 60 days, where the past years were 0.5 or more then"})
    high = [p for p in with_usual if p["ndvi"] >= p["usual"] + 0.2]
    if high and len(high) >= max(1, len(with_usual) - 1):
        out.append({"flag": "greener", "label": "Greener than usual (new crop, irrigation or regrowth?)", "confidence": conf(len(high)),
                    "reasons": f"{len(high)} clear pictures in the last 60 days at least 0.2 above the past years' greenness then"})
    if len(line) >= 2:
        a, b = line[-2], line[-1]
        gap = (date.fromisoformat(b["day"]) - date.fromisoformat(a["day"])).days
        if a["ndvi"] - b["ndvi"] >= 0.3 and gap <= 25 and b["day"] >= (today - timedelta(days=45)).isoformat():
            out.append({"flag": "drop", "label": "Sudden drop: harvest, cutting or grazing?", "confidence": "medium" if gap <= 12 else "low",
                        "reasons": f"greenness fell from {a['ndvi']:.2f} on {a['day']} to {b['ndvi']:.2f} on {b['day']} ({gap} days apart)"})
    if not now:
        note = "No clear picture in the last year yet."
    elif not recent:
        note = f"No clear picture in the last 60 days ({cloudy} cloudy ones this year)."
    else:
        note = None
    return {"line": line, "past": [{"day": d, "ndvi": v} for d, v in past], "flags": out, "clear": len(now), "cloudy": cloudy,
            "years_past": years_past, "last": now[-1][0] if now else None, "note": note}


# ----------------------------------------------------------------------------- the watch as a whole
_BUSY = threading.Lock()
_STATE: dict = {"working": None}


def overview(today: date | None = None) -> dict:
    """Every field with its latest reading and flags."""
    out = []
    for f in fields():
        data = readings(f["id"])
        fl = flags(list(data.get("rows", {}).values()), today)
        out.append({**{k: v for k, v in f.items() if k != "geometry"}, "geometry": f["geometry"], "checked": data.get("checked"),
                    "last": fl["last"], "latest": fl["line"][-1] if fl["line"] else None, "flags": fl["flags"], "note": fl["note"],
                    "clear": fl["clear"], "cloudy": fl["cloudy"]})
    return {"fields": out, "working": _STATE["working"], "attribution": ATTRIBUTION}


def due(f: dict, now: datetime | None = None, every_days: float = CHECK_DAYS) -> bool:
    c = readings(f["id"]).get("checked")
    if not c:
        return True
    now = now or datetime.now(UTC)
    return now - datetime.fromisoformat(c) >= timedelta(days=every_days)


def _new_finds() -> None:
    """After a round: the watches' look (worthwatch) is worked out again at the next ask."""
    try:
        from worldmodel_api import worthwatch

        worthwatch.forget()
    except Exception:  # noqa: BLE001
        pass


def check_due(force_id: str | None = None, every_days: float = CHECK_DAYS) -> bool:
    """Starts reading the fields that are due (or one field now) in the background. False if already busy."""
    if not _BUSY.acquire(blocking=False):
        return False
    todo = [f for f in fields() if (f["id"] == force_id if force_id else due(f, every_days=every_days))]

    def work() -> None:
        try:
            for f in todo:
                if not force_id:  # a timed round steps aside while someone uses the app (quiet.py); "Check now" does not
                    quiet.pause_if_busy(local.load_settings, "field watch")
                _STATE["working"] = f["name"]
                try:
                    check_field(f)
                except Exception as exc:  # noqa: BLE001 - the next field goes on
                    log.warning("fieldwatch: %s: %s", f["name"], exc)
                    data = readings(f["id"])
                    data["error"] = str(exc)[:200]
                    local.save_json(_readings_file(f["id"]), data)
        finally:
            _STATE["working"] = None
            _BUSY.release()
            _new_finds()

    if not todo:
        _BUSY.release()
        return True
    threading.Thread(target=work, daemon=True, name="fieldwatch").start()
    return True


def start(settings: Callable[[], dict], first_wait: float = 300, every: float = 6 * 3600) -> None:
    """Checks every few hours whether fields are due, while the app runs."""
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "field watch", "night")  # waits for a quiet moment in quiet hours (quiet.py)
            try:
                s = settings()
                if s.get("watch_fields", True) and fields():
                    check_due(every_days=float(s.get("watch_fields_days", CHECK_DAYS) or CHECK_DAYS))
            except Exception as exc:  # noqa: BLE001 - tried again next time
                log.warning("fieldwatch: %s", exc)
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="fieldwatch-timer").start()


def detail(fid: str, today: date | None = None) -> dict:
    f = next((r for r in fields() if r["id"] == fid), None)
    if not f:
        raise KeyError(fid)
    data = readings(fid)
    return {**f, "checked": data.get("checked"), "error": data.get("error"), **flags(list(data.get("rows", {}).values()), today),
            "attribution": ATTRIBUTION}


_ID = re.compile(r"^[0-9a-f]{10}$")


def valid_id(fid: str) -> bool:
    return bool(_ID.match(fid or ""))
