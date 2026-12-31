"""Free sharp satellite pictures released for big events: Maxar Open Data (to December 2025), the same programme
under Maxar's new name Vantor (2026 on), Planet's disaster pictures, and ICEYE's open radar pictures (see through cloud and at night).

    stores    maxar   the old Maxar store: events cut into squares about 5 km across
              vantor  Vantor's store: each picture one whole satellite strip, one cloud-optimised GeoTIFF
              planet  Planet's store: each event a small catalogue of dated pictures, one file each
              iceye   ICEYE's radar pictures, kept as one made-up event (ICEYE_EVENT), each picture its quick-look file
    index     Maxar's STAC catalogue on Amazon S3 lists the events (about 55 since 2017); each event lists its
              pictures ("acquisitions", one satellite pass each) and each picture is cut into squares about 5 km
              across, each a cloud-optimised GeoTIFF. The app reads the catalogue once a day (setting maxar_on),
              reads each new event's pictures and where their squares lie, and keeps it all in
              <data folder>/basemap/maxar_index.json. An event first seen after the first read is marked new
              (first_seen), so the Briefing, Big events and My zones can say so.
    at / box  which pictures cover a point or a box (for Then and now, Big events and My zones).
    tile      a 256-pixel map tile cut from Maxar's files (only the parts needed are read over the internet,
              with rasterio), kept in <data folder>/basemap/maxar_tiles so a place opens quickly the next time.

Maxar's, Vantor's and Planet's licence (CC BY-NC 4.0) allows this personal, non-commercial use, AI included; ICEYE's is CC BY 4.0.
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

from worldmodel_api import procs, quiet
from worldmodel_contract import local
from worldmodel_contract.aerials import (ICEYE_ACQ, ICEYE_ATTRIBUTION, ICEYE_EVENT, ICEYE_LIST, ICEYE_QUICKLOOK_PIXELS, ICEYE_ROOT,
                                         MAXAR_ACQ, MAXAR_ATTRIBUTION, MAXAR_CATALOG, MAXAR_EVENT, MAXAR_MAXZOOM, MAXAR_MINZOOM,
                                         MAXAR_MOST_FILES, MAXAR_ROOT, PICTURE_ROOTS, PLANET_ACQ, PLANET_ATTRIBUTION,
                                         PLANET_CATALOG, PLANET_CLOUDIEST, PLANET_PAGE, PLANET_ROOT, PLANET_SATS, PLANET_SITE, VANTOR_ATTRIBUTION, VANTOR_CATALOG, VANTOR_ROOT,
                                         maxar_sat, maxar_src_ok, vantor_sat)

log = logging.getLogger(__name__)
Get = Callable[[str], object]
UA = {"User-Agent": "worldmodel (personal research tool)"}
CHECK_HOURS = 24
NEW_DAYS = 30            # an event counts as new for this many days after it was first seen
ICEYE_COARSEST = 15      # metres per pixel; coarser ICEYE quick-looks are left out
RECHECK_DAYS = 60        # a Vantor or Planet event this recent is read again each day, as more pictures are added to it
STORES = {  # store: (name shown, attribution)
    "maxar": ("Maxar", MAXAR_ATTRIBUTION),
    "vantor": ("Vantor", VANTOR_ATTRIBUTION),
    "planet": ("Planet", PLANET_ATTRIBUTION),
    "iceye": ("ICEYE radar", ICEYE_ATTRIBUTION),
}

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


def read_vantor_event(event: str, get: Get, workers: int = 6, old: dict | None = None, today: date | None = None) -> dict:
    """One Vantor event: each item is one picture (a whole satellite strip, one file)."""
    body = _json(f"{VANTOR_ROOT}{event}/collection.json", get)
    items = [h for h in _children(body, "item") if h.startswith(VANTOR_ROOT + event + "/")]
    seen = {p["id"]: p.get("first_seen") for p in (old or {}).get("pictures") or []}

    def one(href: str) -> dict | None:
        it = _json(href, get)
        acq = it.get("id") or ""
        vis = ((it.get("assets") or {}).get("visual") or {}).get("href") or ""
        box = it.get("bbox") or []
        if not re.match(MAXAR_ACQ, acq) or not vis.startswith(VANTOR_ROOT) or len(box) != 4:
            return None
        pr = it.get("properties") or {}
        when = str(pr.get("datetime") or "")[:19]
        box = [round(v, 6) for v in box]
        p = {"id": acq, "when": when, "sat": vantor_sat(pr.get("vehicle_name") or ""), "box": box, "squares": [[vis, box]],
             "phase": pr.get("phase"), "metres": pr.get("pan_gsd")}
        if old is not None:
            p["first_seen"] = seen[acq] if acq in seen else (today.isoformat() if today else None)
        return p

    with ThreadPoolExecutor(workers) as pool:
        acqs = [a for a in pool.map(lambda h: _safe(one, h), items) if a]
    acqs.sort(key=lambda a: a["when"])
    desc = re.sub(r"\s+", " ", body.get("description") or "").strip()
    return {"id": event, "store": "vantor", "title": (body.get("title") or event).replace("-", " "), "about": desc[:400],
            "box": _union([a["box"] for a in acqs]), "first": acqs[0]["when"][:10] if acqs else None,
            "last": acqs[-1]["when"][:10] if acqs else None, "pictures": acqs}


def _ring_box(ring: list) -> list[float]:
    return [round(min(c[0] for c in ring), 6), round(min(c[1] for c in ring), 6), round(max(c[0] for c in ring), 6), round(max(c[1] for c in ring), 6)]


def _planet_items(url: str, body: dict, get: Get, deep: int = 4) -> list[str]:
    """The addresses of every picture in an event's catalogue and the catalogues inside it."""
    folder, out = url.rsplit("/", 1)[0] + "/", []
    for rel in ("item", "child"):
        for h in _children(body, rel):
            u = h.replace(PLANET_SITE, PLANET_ROOT, 1) if h.startswith("https://") else _join(folder, h)
            if not u.startswith(PLANET_ROOT):
                continue
            if rel == "item":
                out.append(u)
            elif deep:
                out += _planet_items(u, _json(u, get), get, deep - 1)
    return out


def read_planet_event(event: str, get: Get, workers: int = 6, old: dict | None = None, today: date | None = None) -> dict:
    """One Planet event: each dated picture is one file. Mosaics and mostly cloudy pictures are left out."""
    url = f"{PLANET_ROOT}{event}/catalog.json"
    body = _json(url, get)
    items = [u for u in dict.fromkeys(_planet_items(url, body, get)) if re.match(PLANET_ACQ, u.rsplit("/", 1)[-1].removesuffix(".json"))]
    seen = {p["id"]: p.get("first_seen") for p in (old or {}).get("pictures") or []}

    def one(item_url: str) -> dict | None:
        it = _json(item_url, get)
        acq, pr, geo = it.get("id") or "", it.get("properties") or {}, it.get("geometry") or {}
        vis = ((it.get("assets") or {}).get("visual") or {}).get("href") or ""
        when = str(pr.get("datetime") or "")[:19]
        if not re.match(PLANET_ACQ, acq) or not vis or not when or (pr.get("eo:cloud_cover") or 0) >= PLANET_CLOUDIEST:
            return {}
        vis = vis.replace(PLANET_SITE, PLANET_ROOT, 1) if vis.startswith("https://") else _join(item_url.rsplit("/", 1)[0] + "/", vis)
        polys = geo.get("coordinates") or []
        polys = [polys] if geo.get("type") == "Polygon" else polys if geo.get("type") == "MultiPolygon" else []
        boxes = [_ring_box(p[0]) for p in polys if p and len(p[0]) > 2]  # a picture clipped to several places: a box each
        if not vis.startswith(PLANET_ROOT) or not boxes:
            return {}
        sharp = float(pr.get("gsd") or pr.get("pl:pixel_resolution") or 3)
        p = {"id": acq, "when": when, "sat": PLANET_SATS.get(str(pr.get("constellation") or "").lower(), "satellite"), "box": _union(boxes),
             "squares": [[vis, b] for b in boxes], "metres": round(sharp, 2), "maxzoom": 19 if sharp < 1.5 else 16}
        if old is not None:
            p["first_seen"] = seen[acq] if acq in seen else (today.isoformat() if today else None)
        return p

    with ThreadPoolExecutor(workers) as pool:
        got = list(pool.map(lambda u: _safe(one, u), items))
    acqs = sorted((a for a in got if a), key=lambda a: a["when"])
    desc = re.sub(r"\s+", " ", body.get("description") or "").strip()
    title = re.sub(r"^Planet Crisis Response\s*[\u2014\u2013-]\s*", "", body.get("title") or "") or event.replace("-", " ")
    ev = {"id": event, "store": "planet", "title": title, "about": desc[:400],
          "box": _union([a["box"] for a in acqs]), "first": acqs[0]["when"][:10] if acqs else None,
          "last": acqs[-1]["when"][:10] if acqs else None, "pictures": acqs}
    if any(a is None for a in got):  # some pictures could not be read: the event is read again next time
        ev["partial"] = True
    return ev


def _iceye_metres(box: list[float]) -> float:
    """About how many metres one pixel of a picture's 4096-pixel quick-look covers."""
    mid = math.cos(math.radians((box[1] + box[3]) / 2))
    across = max((box[2] - box[0]) * 111320 * mid, (box[3] - box[1]) * 111320)
    return across / ICEYE_QUICKLOOK_PIXELS


def iceye_maxzoom(box: list[float]) -> int:
    m = max(0.3, _iceye_metres(box))
    return max(MAXAR_MINZOOM + 1, min(18, round(math.log2(156543 / m))))


def read_iceye(get: Get, old: dict | None = None, today: date | None = None) -> dict:
    """Every ICEYE open radar picture from ICEYE's one list of outlines, as one made-up event."""
    body = _json(ICEYE_LIST, get)
    seen = {p["id"]: p.get("first_seen") for p in (old or {}).get("pictures") or []}
    pics = []
    for f in body.get("features") or []:
        pr = f.get("properties") or {}
        acq = pr.get("id") or ""
        thumb = pr.get("thumbnail") or ""
        ring = ((f.get("geometry") or {}).get("coordinates") or [[]])[0]
        if not re.match(ICEYE_ACQ, acq) or not thumb.startswith(ICEYE_ROOT) or not thumb.endswith("_THM.png") or len(ring) < 3:
            continue
        box = _ring_box(ring)
        if _iceye_metres(box) > ICEYE_COARSEST:  # wide scan pictures: no sharper than Sentinel's own, left out
            continue
        plat = str(pr.get("platform") or "").replace("ICEYE-", "")
        pics.append({"id": acq, "when": str(pr.get("datetime") or "")[:19], "sat": f"ICEYE {plat}".strip(), "box": box,
                     "squares": [[thumb[: -len("_THM.png")] + "_QLK.tif", box]], "metres": round(_iceye_metres(box), 1),
                     "maxzoom": iceye_maxzoom(box), "page": pr.get("href"),
                     "first_seen": seen[acq] if acq in seen else (today.isoformat() if (old and today) else None)})
    pics.sort(key=lambda p: p["when"])
    return {"id": ICEYE_EVENT, "store": "iceye", "title": "ICEYE radar pictures", "about": "ICEYE's open radar pictures of selected places",
            "box": _union([p["box"] for p in pics]), "first": pics[0]["when"][:10] if pics else None,
            "last": pics[-1]["when"][:10] if pics else None, "pictures": pics, "first_seen": None}


def _slugs(cat: dict, root: str) -> list[str]:
    out = []
    for h in _children(cat):
        h = h.removeprefix(root)
        slug = h.strip("./").split("/")[0]
        if re.match(MAXAR_EVENT, slug) and slug != ICEYE_EVENT:
            out.append(slug)
    return out


def refresh(get: Get | None = None, today: date | None = None, saved: dict | None = None) -> dict:
    """Read Maxar's, Vantor's, Planet's and ICEYE's lists and any event not yet in the index. Returns the new index.
    One store that cannot be read leaves its events as they were; all of them failing is an error."""
    get = get or _get
    today = today or datetime.now(UTC).date()
    old = saved if saved is not None else (_read(_index_file()) or {})
    events = dict(old.get("events") or {})
    first_time = not events
    new, listed, failed, errors = [], set(), set(), []
    for store, catalog, root in (("maxar", MAXAR_CATALOG, MAXAR_ROOT), ("vantor", VANTOR_CATALOG, VANTOR_ROOT),
                                 ("planet", PLANET_CATALOG, PLANET_SITE)):
        try:
            slugs = _slugs(_json(catalog, get), root)
        except Exception as exc:  # noqa: BLE001 - this store is tried again tomorrow
            errors.append(f"{STORES[store][0]}: {exc}")
            failed.add(store)
            continue
        listed.update(slugs)
        for slug in slugs:
            had = events.get(slug)
            if had and had.get("pictures") is not None:
                recent = had.get("last") and (today - date.fromisoformat(had["last"])).days <= RECHECK_DAYS
                if store == "maxar" or not (recent or had.get("partial")):
                    continue
            try:
                if store == "maxar":
                    ev = read_event(slug, get)
                else:
                    read = read_vantor_event if store == "vantor" else read_planet_event
                    ev = read(slug, get, old=had if had else ({} if not first_time else None), today=today)
            except Exception as exc:  # noqa: BLE001 - tried again tomorrow
                log.info("maxar: could not read %s: %s", slug, exc)
                continue
            ev.setdefault("store", store)
            ev["first_seen"] = had.get("first_seen") if had else (None if first_time else today.isoformat())
            events[slug] = ev
            if not had and not first_time:
                new.append(slug)
    try:
        had = events.get(ICEYE_EVENT)
        events[ICEYE_EVENT] = read_iceye(get, old=had, today=today)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"ICEYE: {exc}")
        failed.add("iceye")
    if len(failed) == len(STORES):
        raise RuntimeError("; ".join(errors))
    for slug, ev in events.items():  # an event taken down (only judged when its store's list was read)
        store = ev.get("store") or "maxar"
        if store != "iceye" and store not in failed:
            if slug in listed:
                ev.pop("gone", None)
            else:
                ev["gone"] = True
    idx = {"checked": datetime.now(UTC).isoformat(timespec="seconds"), "events": events, "new": new or old.get("new") or []}
    if errors:
        idx["errors"] = errors
    return idx


def _read(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save(idx: dict) -> None:
    p = _index_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = local.spare(p)
    tmp.write_text(json.dumps(idx), encoding="utf-8")
    local.swap(tmp, p)


def _work() -> None:
    try:
        idx = refresh()
        _save(idx)
        with _lock:
            _state.update(index=idx, state="done", error=None)
    except Exception as exc:  # noqa: BLE001 - shown on the page
        log.warning("maxar: could not read Maxar's catalogue: %s", exc)
        with _lock:
            _state.update(state="error", error=f"The lists of Maxar, Vantor, Planet and ICEYE pictures could not be read ({exc})")


def index(on: bool | None = None, wait: float = 0) -> dict:
    """The index as kept (empty at first), read again in the background once a day while setting maxar_on is on."""
    if on is None:
        on = bool(local.load_settings().get("maxar_on", True))
    if procs.is_reader():  # the keeper reads the catalogue; a reader follows the kept file
        on = False
        procs.follow(_state, _index_file())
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
            quiet.wait_turn(settings, "Maxar Open Data", "idle")  # waits for a quiet moment (quiet.py)
            try:
                index(bool(settings().get("maxar_on", True)))
            except Exception as exc:  # noqa: BLE001
                log.warning("maxar: %s", exc)
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="maxar-timer").start()


# ----------------------------------------------------------------------------- what covers a place
def _hits(b: list[float], w: float, s: float, e: float, n: float) -> bool:
    return not (b[2] < w or b[0] > e or b[3] < s or b[1] > n)


def store_of(ev: dict) -> str:
    return ev.get("store") or "maxar"


def metres(ev: dict, p: dict) -> float:
    """About how sharp a picture is (metres per pixel)."""
    if p.get("metres"):
        return float(p["metres"])
    return 0.3 if re.search(r"WorldView-3|Legion", p.get("sat") or "") else 0.5


def maxzoom(ev: dict, p: dict) -> int:
    return int(p.get("maxzoom") or MAXAR_MAXZOOM)


def _row(ev: dict, p: dict, today: date) -> dict:
    seen = p.get("first_seen") or ev.get("first_seen")
    store = store_of(ev)
    who, attribution = STORES[store]
    return {"id": f"maxar:{ev['id']}/{p['id']}", "src": f"{ev['id']}/{p['id']}", "event": ev["id"], "event_title": ev.get("title"),
            "when": p["when"][:10], "time": p["when"], "sat": p["sat"], "box": p["box"], "squares": len(p["squares"]),
            "new": bool(seen and (today - date.fromisoformat(seen)).days <= NEW_DAYS), "first_seen": seen,
            "store": store, "who": who, "radar": store == "iceye", "metres": metres(ev, p),
            "attribution": attribution, "maxzoom": maxzoom(ev, p)}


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
        sharp = f"about {round(r['metres'] * 100)} cm" if r["metres"] < 1 else f"about {round(r['metres'])} m"
        about = "radar" if r["radar"] else r["event_title"]
        out.append({"id": r["id"], "kind": "maxar", "side": side, "when": r["when"],
                    "label": f"{r['when']} · {r['who'] if r['radar'] else r['who'] + ' ' + r['sat']}, {sharp} ({about})",
                    "maxzoom": r["maxzoom"], "ai": not r["radar"], "attribution": r["attribution"], "event": r["event"], "new": r["new"],
                    "store": r["store"], "radar": r["radar"], "metres": r["metres"]})
    return out


def events_list(idx: dict | None = None, today: date | None = None) -> list[dict]:
    """Every Maxar event: name, dates, box, pictures, new or not (newest first)."""
    idx = index() if idx is None else idx
    today = today or datetime.now(UTC).date()
    out = []
    for ev in (idx.get("events") or {}).values():
        if ev.get("gone") or store_of(ev) == "iceye":  # ICEYE's pictures are not events
            continue
        seen = ev.get("first_seen")
        box = ev.get("box")
        bucket = "vantor-opendata" if store_of(ev) == "vantor" else "maxar-opendata"
        out.append({"id": ev["id"], "title": ev.get("title") or ev["id"], "about": ev.get("about") or "", "first": ev.get("first"),
                    "last": ev.get("last"), "box": box, "pictures": len(ev.get("pictures") or []), "first_seen": seen,
                    "new": bool(seen and (today - date.fromisoformat(seen)).days <= NEW_DAYS),
                    "centre": [round((box[0] + box[2]) / 2, 4), round((box[1] + box[3]) / 2, 4)] if box else None,
                    "store": store_of(ev), "who": STORES[store_of(ev)][0],
                    "page": PLANET_PAGE + ev["id"] if store_of(ev) == "planet" else
                    f"https://radiantearth.github.io/stac-browser/#/external/{bucket}.s3.amazonaws.com/events/{ev['id']}/collection.json"})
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


def describe(src: str, idx: dict | None = None) -> str:
    """'Vantor WorldView-3 picture of 2026-10-28 (Vantor Open Data Program, ...)' for labels."""
    ev_id = src.partition("/")[0]
    idx = index() if idx is None else idx
    ev = (idx.get("events") or {}).get(ev_id) or {}
    pic = _picture(src, idx)
    who, attribution = STORES[store_of(ev)]
    sat = "" if store_of(ev) == "iceye" else f" {pic['sat']}" if pic else ""
    return f"{who}{sat} picture of {pic['when'][:10] if pic else '?'} ({attribution})"


def _file_url(sq: str) -> str | None:
    """A square's file address: whole for Vantor and ICEYE, under the Maxar store for Maxar. Only the stores in PICTURE_ROOTS."""
    url = sq if sq.startswith("https://") else MAXAR_ROOT + sq
    return url if url.startswith(PICTURE_ROOTS) and ".." not in url else None


_env_ready = False


def _apply(t, x: float, y: float) -> tuple[float, float]:
    """An affine transform applied to one point (the same on every version of the affine package)."""
    return t.a * x + t.b * y + t.c, t.d * x + t.e * y + t.f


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
    from rasterio.control import GroundControlPoint
    from rasterio.transform import from_bounds as tfb
    from rasterio.transform import from_gcps
    from rasterio.warp import Resampling, reproject, transform_bounds
    from rasterio.windows import Window
    from rasterio.windows import transform as wtransform

    b = _merc(z, x, y)
    rgb = np.zeros((3, size, size), np.uint8)
    got, failed = False, 0
    with rasterio.Env(**_gdal_env()):
        for path in paths:
            try:
                with rasterio.open(path) as src:
                    gcps, gcrs = src.gcps
                    if gcps:  # placed by ground control points (ICEYE): an even grid is only near enough to find the part to read
                        tr, crs = from_gcps(gcps), gcrs
                        slack = max(abs(_apply(tr, g.col, g.row)[0] - g.x) + abs(_apply(tr, g.col, g.row)[1] - g.y) for g in gcps)
                    else:
                        tr, crs, slack = src.transform, src.crs, 0.0
                    sb = transform_bounds("EPSG:3857", crs, *b, densify_pts=5)
                    sb = (sb[0] - slack, sb[1] - slack, sb[2] + slack, sb[3] + slack)
                    inv = ~tr
                    cr = [_apply(inv, cx, cy) for cx in (sb[0], sb[2]) for cy in (sb[1], sb[3])]
                    c0, c1 = min(c for c, _ in cr), max(c for c, _ in cr)
                    r0, r1 = min(r for _, r in cr), max(r for _, r in cr)
                    w = Window(c0, r0, c1 - c0, r1 - r0)
                    try:
                        w = w.intersection(Window(0, 0, src.width, src.height))
                    except Exception:  # noqa: BLE001 - this file does not reach the tile
                        continue
                    w = w.round_offsets().round_lengths()
                    if w.width < 1 or w.height < 1:
                        continue
                    px = math.sqrt(abs(tr.a * tr.e - tr.b * tr.d))
                    f = max(1.0, (sb[2] - sb[0]) / size / px)
                    ow, oh = max(1, int(round(w.width / f))), max(1, int(round(w.height / f)))
                    bands = [1, 2, 3] if src.count >= 3 else [1, 1, 1]   # one band (radar): grey
                    a = src.read(indexes=bands, window=w, out_shape=(3, oh, ow), resampling=Resampling.bilinear)
                    if a.dtype != np.uint8:
                        a = np.clip(a, 0, 255).astype(np.uint8)
                    if not a.any():
                        continue
                    part = np.zeros((3, size, size), np.uint8)
                    sx, sy = w.width / ow, w.height / oh
                    if gcps:
                        moved = [GroundControlPoint(row=(g.row - w.row_off) / sy, col=(g.col - w.col_off) / sx, x=g.x, y=g.y) for g in gcps]
                        reproject(a, part, gcps=moved, src_crs=crs, dst_transform=tfb(*b, size, size), dst_crs="EPSG:3857",
                                  resampling=Resampling.bilinear, src_nodata=0, dst_nodata=0)
                    else:
                        wt = wtransform(w, tr) @ rasterio.Affine.scale(sx, sy)
                        reproject(a, part, src_transform=wt, src_crs=crs, dst_transform=tfb(*b, size, size), dst_crs="EPSG:3857",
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
    if z > int((_picture(src, idx) or {}).get("maxzoom") or MAXAR_MAXZOOM):
        return None
    p = _tile_path(src, z, x, y)
    if p.is_file():
        data = p.read_bytes()
        return (data, "image/png") if data else None
    pic = _picture(src, idx)
    if not pic:
        return None
    w, s, e, n = _lonlat(z, x, y)
    files = [u for u in dict.fromkeys(_file_url(sq[0]) for sq in pic["squares"] if _hits(sq[1], w, s, e, n)) if u][:MAXAR_MOST_FILES]
    if not files:
        return None
    arr, failed = (read or render)(["/vsicurl/" + f for f in files], z, x, y)
    if arr is None:
        if not failed:  # nothing there: remembered, so it is not read again
            local.save_bytes(p, b"")
        return None
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(arr, "RGBA").save(buf, "PNG", optimize=True)
    if not failed:  # a tile with a part missing is cut again next time
        local.save_bytes(p, buf.getvalue())
    return buf.getvalue(), "image/png"


def kept_bytes() -> int:
    d = tiles_dir()
    return sum(f.stat().st_size for f in d.rglob("*.png")) if d.is_dir() else 0
