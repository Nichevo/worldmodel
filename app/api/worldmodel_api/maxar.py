"""Maxar Open Data: very sharp satellite pictures (30-50 cm) Maxar releases for big disasters, before and after.

    index     Maxar's STAC catalogue on Amazon S3 lists the events (about 55 since 2017); each event lists its
              pictures ("acquisitions", one satellite pass each) and each picture is cut into squares about 5 km
              across, each a cloud-optimised GeoTIFF. The app reads the catalogue once a day (setting maxar_on),
              reads each new event's pictures and where their squares lie, and keeps it all in
              <data folder>/basemap/maxar_index.json. An event first seen after the first read is marked new
              (first_seen), so the Briefing, Big events and My zones can say so.
    at / box  which pictures cover a point or a box (for Then and now, Big events and My zones).
    tile      a 256-pixel map tile cut from Maxar's files (only the parts needed are read over the internet,
              with rasterio), kept in <data folder>/basemap/maxar_tiles so a place opens quickly the next time.

Maxar's licence (CC BY-NC 4.0) allows this personal, non-commercial use, AI included.
"""

from __future__ import annotations

import io
import json
import logging
import math
import os
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from worldmodel_contract import local
from worldmodel_contract.aerials import (MAXAR_ACQ, MAXAR_ATTRIBUTION, MAXAR_CATALOG, MAXAR_EVENT, MAXAR_MAXZOOM, MAXAR_MINZOOM,
                                         MAXAR_MOST_FILES, MAXAR_ROOT, maxar_sat, maxar_src_ok)

log = logging.getLogger(__name__)
Get = Callable[[str], object]
UA = {"User-Agent": "worldmodel (personal research tool)"}
CHECK_HOURS = 24
NEW_DAYS = 30            # an event counts as new for this many days after it was first seen

_lock = threading.Lock()
_state: dict = {"index": None, "state": "idle", "error": None, "tried": 0.0}


def _index_file() -> Path:
    return local.home() / "basemap" / "maxar_index.json"


def tiles_dir() -> Path:
    return local.home() / "basemap" / "maxar_tiles"


def _get(url: str):
    import httpx

    with httpx.Client(timeout=40, headers=UA, follow_redirects=True) as c:
        return c.get(url)


def _json(url: str, get: Get) -> dict:
    r = get(url)
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"Maxar's catalogue answered {getattr(r, 'status_code', '?')} for {url.rsplit('/', 2)[-2]}")
    return r.json()


def _children(body: dict, rel: str = "child") -> list[str]:
    return [ln.get("href", "") for ln in body.get("links") or [] if ln.get("rel") == rel]


def _union(boxes: list[list[float]]) -> list[float] | None:
    if not boxes:
        return None
    return [round(min(b[0] for b in boxes), 5), round(min(b[1] for b in boxes), 5), round(max(b[2] for b in boxes), 5), round(max(b[3] for b in boxes), 5)]


def _join(base: str, href: str) -> str:
    """A relative link from base (a folder address ending in /) made whole, with ./ and ../ worked out."""
    parts = base.rstrip("/").split("/")
    for p in href.split("/"):
        if p == "..":
            parts.pop()
        elif p and p != ".":
            parts.append(p)
    return "/".join(parts)


def read_acquisition(event: str, href: str, get: Get) -> dict | None:
    """One picture of an event: its date, satellite, box and the squares it is cut into ([file, box])."""
    url = _join(MAXAR_ROOT + event + "/", href)
    body = _json(url, get)
    acq = body.get("id") or ""
    if not re.match(MAXAR_ACQ, acq):
        return None
    items = _children(body, "item")
    boxes = ((body.get("extent") or {}).get("spatial") or {}).get("bbox") or []
    if len(boxes) == len(items) + 1:   # the first box is the whole picture's
        boxes = boxes[1:]
    folder = url.rsplit("/", 1)[0] + "/"
    squares = []
    if len(boxes) == len(items):
        for h, b in zip(items, boxes):
            item_url = _join(folder, h)
            squares.append([item_url[len(MAXAR_ROOT):].rsplit("/", 1)[0] + "/" + acq + "-visual.tif", [round(v, 6) for v in b]])
    else:  # the boxes do not line up with the squares: read each square
        for h in items:
            item_url = _join(folder, h)
            try:
                it = _json(item_url, get)
            except Exception:  # noqa: BLE001
                continue
            vis = ((it.get("assets") or {}).get("visual") or {}).get("href") or f"./{acq}-visual.tif"
            squares.append([_join(item_url.rsplit("/", 1)[0] + "/", vis)[len(MAXAR_ROOT):], [round(v, 6) for v in it.get("bbox") or [0, 0, 0, 0]]])
    when = (((body.get("extent") or {}).get("temporal") or {}).get("interval") or [[None]])[0][0]
    return {"id": acq, "when": str(when or "")[:19].replace(" ", "T"), "sat": maxar_sat(acq), "box": _union([s[1] for s in squares]),
            "squares": squares}


def read_event(event: str, get: Get, workers: int = 6) -> dict:
    body = _json(f"{MAXAR_ROOT}{event}/collection.json", get)
    kids = _children(body)
    with ThreadPoolExecutor(workers) as pool:
        acqs = [a for a in pool.map(lambda h: _safe(read_acquisition, event, h, get), kids) if a and a["squares"]]
    acqs.sort(key=lambda a: a["when"])
    desc = re.sub(r"\s+", " ", body.get("description") or "").strip()
    return {"id": event, "title": body.get("title") or event.replace("-", " "), "about": desc[:400],
            "box": _union([a["box"] for a in acqs if a["box"]]), "first": acqs[0]["when"][:10] if acqs else None,
            "last": acqs[-1]["when"][:10] if acqs else None, "pictures": acqs}


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception as exc:  # noqa: BLE001 - that picture is left out
        log.info("maxar: %s", exc)
        return None


def refresh(get: Get | None = None, today: date | None = None, saved: dict | None = None) -> dict:
    """Read Maxar's catalogue and any event not yet in the index. Returns the new index."""
    get = get or _get
    today = today or datetime.now(UTC).date()
    old = saved if saved is not None else (_read(_index_file()) or {})
    events = dict(old.get("events") or {})
    first_time = not events
    cat = _json(MAXAR_CATALOG, get)
    slugs = []
    for h in _children(cat):
        slug = h.strip("./").split("/")[0]
        if re.match(MAXAR_EVENT, slug):
            slugs.append(slug)
    new = []
    for slug in slugs:
        if slug in events and events[slug].get("pictures") is not None:
            continue
        try:
            ev = read_event(slug, get)
        except Exception as exc:  # noqa: BLE001 - tried again tomorrow
            log.info("maxar: could not read %s: %s", slug, exc)
            continue
        ev["first_seen"] = None if first_time else today.isoformat()
        events[slug] = ev
        if not first_time:
            new.append(slug)
    for slug in list(events):  # an event Maxar has taken down
        if slug not in slugs:
            events[slug]["gone"] = True
    idx = {"checked": datetime.now(UTC).isoformat(timespec="seconds"), "events": events, "new": new or old.get("new") or []}
    return idx


def _read(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save(idx: dict) -> None:
    p = _index_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(idx), encoding="utf-8")
    tmp.replace(p)


def _work() -> None:
    try:
        idx = refresh()
        _save(idx)
        with _lock:
            _state.update(index=idx, state="done", error=None)
    except Exception as exc:  # noqa: BLE001 - shown on the page
        log.warning("maxar: could not read Maxar's catalogue: %s", exc)
        with _lock:
            _state.update(state="error", error=f"Maxar's catalogue could not be read ({exc})")


def index(on: bool | None = None, wait: float = 0) -> dict:
    """The index as kept (empty at first), read again in the background once a day while setting maxar_on is on."""
    if on is None:
        on = bool(local.load_settings().get("maxar_on", True))
    with _lock:
        if _state["index"] is None:
            _state["index"] = _read(_index_file()) or {}
        idx = _state["index"]
        checked = idx.get("checked")
        stale = not checked or datetime.now(UTC) - datetime.fromisoformat(checked) > timedelta(hours=CHECK_HOURS)
        t = None
        if on and stale and _state["state"] != "running" and time.time() - _state["tried"] > 1800:
            _state.update(state="running", tried=time.time())
            t = threading.Thread(target=_work, daemon=True, name="maxar-index")
            t.start()
    if t is not None and wait:
        t.join(wait)
    return _state["index"] or {}


def status() -> dict:
    idx = index()
    return {"state": _state["state"], "error": _state["error"], "checked": idx.get("checked"), "events": len(idx.get("events") or {})}


def start(settings: Callable[[], dict], first_wait: float = 120, every: float = 3600) -> None:
    """Looks once an hour whether a day has passed since Maxar's catalogue was last read."""
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            try:
                index(bool(settings().get("maxar_on", True)))
            except Exception as exc:  # noqa: BLE001
                log.warning("maxar: %s", exc)
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="maxar-timer").start()


# ----------------------------------------------------------------------------- what covers a place
def _hits(b: list[float], w: float, s: float, e: float, n: float) -> bool:
    return not (b[2] < w or b[0] > e or b[3] < s or b[1] > n)


def _row(ev: dict, p: dict, today: date) -> dict:
    seen = ev.get("first_seen")
    return {"id": f"maxar:{ev['id']}/{p['id']}", "src": f"{ev['id']}/{p['id']}", "event": ev["id"], "event_title": ev.get("title"),
            "when": p["when"][:10], "time": p["when"], "sat": p["sat"], "box": p["box"], "squares": len(p["squares"]),
            "new": bool(seen and (today - date.fromisoformat(seen)).days <= NEW_DAYS), "first_seen": seen,
            "attribution": MAXAR_ATTRIBUTION, "maxzoom": MAXAR_MAXZOOM}


def in_box(w: float, s: float, e: float, n: float, idx: dict | None = None, today: date | None = None) -> list[dict]:
    """Maxar pictures with a square inside the box, oldest first."""
    idx = index() if idx is None else idx
    today = today or datetime.now(UTC).date()
    out = []
    for ev in (idx.get("events") or {}).values():
        if ev.get("gone") or not ev.get("box") or not _hits(ev["box"], w, s, e, n):
            continue
        for p in ev.get("pictures") or []:
            if p.get("box") and _hits(p["box"], w, s, e, n) and any(_hits(sq[1], w, s, e, n) for sq in p["squares"]):
                out.append(_row(ev, p, today))
    out.sort(key=lambda r: r["time"])
    return out


def at(lon: float, lat: float, km: float = 0.3, idx: dict | None = None, today: date | None = None) -> list[dict]:
    """Maxar pictures covering a point (within km), oldest first."""
    dy = km / 111.32
    dx = dy / max(0.1, math.cos(math.radians(lat)))
    return in_box(lon - dx, lat - dy, lon + dx, lat + dy, idx, today)


def for_event(lon: float, lat: float, day: str, idx: dict | None = None, before_days: int = 400, after_days: int = 90) -> list[dict]:
    """Maxar pictures over a big event's place, as event pictures (Big events, Satellite > Disasters):
    before = up to about a year earlier, after = up to three months later."""
    d0 = date.fromisoformat(day[:10])
    out = []
    for r in at(lon, lat, 2.0, idx):
        d = date.fromisoformat(r["when"])
        if not (d0 - timedelta(days=before_days) <= d <= d0 + timedelta(days=after_days)):
            continue
        side = "before" if d < d0 else "after"
        out.append({"id": r["id"], "kind": "maxar", "side": side, "when": r["when"],
                    "label": f"{r['when']} · Maxar {r['sat']}, about 30-50 cm ({r['event_title']})",
                    "maxzoom": MAXAR_MAXZOOM, "ai": True, "attribution": MAXAR_ATTRIBUTION, "event": r["event"], "new": r["new"]})
    return out


def events_list(idx: dict | None = None, today: date | None = None) -> list[dict]:
    """Every Maxar event: name, dates, box, pictures, new or not (newest first)."""
    idx = index() if idx is None else idx
    today = today or datetime.now(UTC).date()
    out = []
    for ev in (idx.get("events") or {}).values():
        if ev.get("gone"):
            continue
        seen = ev.get("first_seen")
        box = ev.get("box")
        out.append({"id": ev["id"], "title": ev.get("title") or ev["id"], "about": ev.get("about") or "", "first": ev.get("first"),
                    "last": ev.get("last"), "box": box, "pictures": len(ev.get("pictures") or []), "first_seen": seen,
                    "new": bool(seen and (today - date.fromisoformat(seen)).days <= NEW_DAYS),
                    "centre": [round((box[0] + box[2]) / 2, 4), round((box[1] + box[3]) / 2, 4)] if box else None,
                    "page": f"https://radiantearth.github.io/stac-browser/#/external/maxar-opendata.s3.amazonaws.com/events/{ev['id']}/collection.json"})
    out.sort(key=lambda r: (r["first_seen"] or "", r["last"] or ""), reverse=True)
    return out


# ----------------------------------------------------------------------------- tiles
def _merc(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    half = 20037508.342789244
    size = 2 * half / 2 ** z
    return (-half + x * size, half - (y + 1) * size, -half + (x + 1) * size, half - y * size)


def _lonlat(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    n = 2 ** z
    lat = lambda yy: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yy / n))))  # noqa: E731
    return (x / n * 360 - 180, lat(y + 1), (x + 1) / n * 360 - 180, lat(y))


def _picture(src: str, idx: dict | None = None) -> dict | None:
    ev_id, _, acq = src.partition("/")
    idx = index() if idx is None else idx
    ev = (idx.get("events") or {}).get(ev_id)
    return next((p for p in (ev or {}).get("pictures") or [] if p["id"] == acq), None)


_env_ready = False


def _gdal_env() -> dict:
    """GDAL's settings for reading only the parts of a file it needs over the internet."""
    global _env_ready
    if not _env_ready:
        if not os.environ.get("CURL_CA_BUNDLE") and not os.environ.get("GDAL_CURL_CA_BUNDLE"):
            try:
                import certifi
                os.environ["GDAL_CURL_CA_BUNDLE"] = certifi.where()
            except ImportError:
                pass
        _env_ready = True
    return {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif", "GDAL_HTTP_MAX_RETRY": 2,
            "GDAL_HTTP_RETRY_DELAY": 1, "VSI_CACHE": True, "GDAL_CACHEMAX": 256, "GDAL_HTTP_MULTIRANGE": "YES",
            "GDAL_HTTP_USERAGENT": UA["User-Agent"]}


def render(paths: list[str], z: int, x: int, y: int, size: int = 256):
    """(RGBA picture of one map tile from Maxar's files as a size x size x 4 numpy array or None if they hold nothing
    there, how many files could not be read). Each file is read at the coarsest detail still enough for the tile."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_bounds as tfb
    from rasterio.warp import Resampling, reproject, transform_bounds
    from rasterio.windows import Window, from_bounds

    b = _merc(z, x, y)
    rgb = np.zeros((3, size, size), np.uint8)
    got, failed = False, 0
    with rasterio.Env(**_gdal_env()):
        for path in paths:
            try:
                with rasterio.open(path) as src:
                    sb = transform_bounds("EPSG:3857", src.crs, *b, densify_pts=5)
                    w = from_bounds(*sb, transform=src.transform)
                    try:
                        w = w.intersection(Window(0, 0, src.width, src.height))
                    except Exception:  # noqa: BLE001 - this file does not reach the tile
                        continue
                    if w.width < 1 or w.height < 1:
                        continue
                    f = max(1.0, (sb[2] - sb[0]) / size / abs(src.transform.a))
                    ow, oh = max(1, int(round(w.width / f))), max(1, int(round(w.height / f)))
                    a = src.read(indexes=[1, 2, 3], window=w, out_shape=(3, oh, ow), resampling=Resampling.bilinear)
                    if not a.any():
                        continue
                    wt = src.window_transform(w) @ rasterio.Affine.scale(w.width / ow, w.height / oh)
                    part = np.zeros((3, size, size), np.uint8)
                    reproject(a, part, src_transform=wt, src_crs=src.crs, dst_transform=tfb(*b, size, size), dst_crs="EPSG:3857",
                              resampling=Resampling.bilinear, src_nodata=0, dst_nodata=0)
                    fill = part.any(axis=0) & ~rgb.any(axis=0)
                    rgb[:, fill] = part[:, fill]
                    got = got or bool(fill.any())
            except Exception as exc:  # noqa: BLE001 - one file that cannot be read leaves its part blank
                log.info("maxar: could not read %s: %s", path.rsplit("/", 1)[-1], exc)
                failed += 1
    if not got:
        return None, failed
    alpha = (rgb.any(axis=0) * 255).astype(np.uint8)
    return np.dstack([rgb[0], rgb[1], rgb[2], alpha]), failed


def _tile_path(src: str, z: int, x: int, y: int) -> Path:
    return tiles_dir() / src.replace("/", "__") / str(z) / str(x) / f"{y}.png"


def tile(src: str, z: int, x: int, y: int, idx: dict | None = None, read=None) -> tuple[bytes, str] | None:
    """One PNG map tile of a Maxar picture ('<event>/<picture id>'), from the kept copy or cut from Maxar's files."""
    if not maxar_src_ok(src) or not (MAXAR_MINZOOM <= z <= MAXAR_MAXZOOM):
        return None
    p = _tile_path(src, z, x, y)
    if p.is_file():
        data = p.read_bytes()
        return (data, "image/png") if data else None
    pic = _picture(src, idx)
    if not pic:
        return None
    w, s, e, n = _lonlat(z, x, y)
    files = [MAXAR_ROOT + sq[0] for sq in pic["squares"] if _hits(sq[1], w, s, e, n)][:MAXAR_MOST_FILES]
    if not files:
        return None
    arr, failed = (read or render)(["/vsicurl/" + f for f in files], z, x, y)
    if arr is None:
        if not failed:  # nothing there: remembered, so it is not read again
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"")
        return None
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(arr, "RGBA").save(buf, "PNG", optimize=True)
    if not failed:  # a tile with a part missing is cut again next time
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(buf.getvalue())
    return buf.getvalue(), "image/png"


def kept_bytes() -> int:
    d = tiles_dir()
    return sum(f.stat().st_size for f in d.rglob("*.png")) if d.is_dir() else 0
