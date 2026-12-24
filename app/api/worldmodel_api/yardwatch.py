"""Shipyards (Sectors > Shipyards, the Shipyards map layer, Satellite > Things I watch > Shipyards).

The yards are the hand-typed big yards (contract catalogues/shipyards.yaml) and the OpenStreetMap
shipyard outlines (layer shipyards_osm) of at least shipyards_osm_min_ha hectares, or any size in
New Zealand and Australia. A typed yard with an outline within near_km takes the outline's box.

Each yard is checked on its own timetable (setting shipyards_every, monthly by default) from the
newest Sentinel-1 radar picture (Planetary Computer, sentinel-1-rtc, VV). Radar sees through cloud,
and steel hulls on calm water shine bright, so:

- the yard's water is the cells that were dark (calm water) in at least a third of the pictures
  seen so far (the first check reads MASK_SCENES pictures to start it);
- a hull afloat is a bright patch at least HULL_MIN_M long over that water (fitting out at a quay or
  moored); hulls on building berths and in dry docks are on land and not counted;
- a hull more than MOVED_M from every hull of the check before is a "possible new hull afloat"
  (a launch, or a ship come in) and one gone the other way a "possible hull gone" (a delivery, or a
  ship gone out). Both are only possible: the check says so and shows the picture.

New ships seen in a yard (setting shipyards_new_ships): ships in the app's own ship store whose
first AIS message came while they were inside a yard's box (a new ship's first signal often comes
from its builder's quay, on sea trials or at delivery).

Yards are never finished: each keeps being checked while it is watched. Kept in var/yards:
yards.json (each yard's checks, hull counts and marks) and a folder per yard with each check's
radar.jpg (and a true-colour picture when a clear one was found), about 0.5 MB a check.
"""

from __future__ import annotations

import io
import json
import logging
import math
import re
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from worldmodel_contract import local
from worldmodel_contract import shipyards as spec

from worldmodel_api import quiet, zonewatch

log = logging.getLogger(__name__)

PER_RUN_CHECKS = 2        # yards checked in one 15-minute look
GRID_MAX = 800            # the radar grid's longest side (cells); 10 m cells up to 8 km across
NEW_SHIP_DAYS = 45        # ships whose first signal came in the last this many days
FIRST_SEEN_SLACK = 2 * 86400
_ID = re.compile(r"^[a-z0-9_]{2,40}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_lock = threading.RLock()
_BUSY = threading.Lock()
_STATE: dict = {"working": None}

Rows = Callable[[str, list], list[dict]]


# ============================================================================= where things are kept
def root() -> Path:
    d = local.home() / "yards"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def registry() -> dict:
    with _lock:
        d = _read_json(root() / "yards.json", None) or {}
        d.setdefault("yards", {})
        return d


def _save(d: dict) -> None:
    with _lock:
        local.save_json(root() / "yards.json", d, indent=1)


def valid_id(yid: str) -> bool:
    return bool(_ID.match(yid or ""))


def yard_dir(yid: str) -> Path:
    d = root() / yid
    d.mkdir(parents=True, exist_ok=True)
    return d


# ============================================================================= the yards
def osm_outlines(q: Rows | None) -> list[dict]:
    """OpenStreetMap shipyard outlines: id, name, operator, ha, country, box, centre."""
    if q is None:
        return []
    try:
        got = q("""SELECT feature_id, name, props, countries, west, south, east, north FROM geo_features
                   WHERE layer_id = ?""", [spec.OSM_LAYER])
    except Exception:  # noqa: BLE001 - no warehouse yet, or the source not read
        return []
    out = []
    for r in got:
        props = r["props"] if isinstance(r["props"], dict) else json.loads(r["props"] or "{}")
        cs = r.get("countries")
        country = (cs[0] if isinstance(cs, list) and cs else str(cs or "").strip("[]\"' ").split(",")[0].strip("\"' ")) or None
        b = [float(r["west"]), float(r["south"]), float(r["east"]), float(r["north"])]
        out.append({"osm_id": str(r["feature_id"]), "name": r.get("name"), "operator": props.get("operator"), "ha": props.get("ha") or 0,
                    "osm": props.get("osm"), "country": country, "box": b, "lon": (b[0] + b[2]) / 2, "lat": (b[1] + b[3]) / 2})
    return out


def _pad(b: list[float], km: float = 0.3) -> list[float]:
    """A box with a margin, so a quay's water is inside it."""
    dy = km / 110.574
    dx = km / (111.32 * max(0.1, abs(math.cos(math.radians((b[1] + b[3]) / 2)))))
    return [round(b[0] - dx, 5), round(b[1] - dy, 5), round(b[2] + dx, 5), round(b[3] + dy, 5)]


# Rough boxes round New Zealand and Australia, where every outline is watched whatever its size.
ANY_SIZE_BOXES = ((165.0, -53.0, 180.0, -29.0), (-180.0, -53.0, -175.0, -29.0), (112.0, -45.0, 155.0, -9.0))
_YARDS: dict = {"at": 0.0, "key": None, "rows": []}


def _near_any_size(lon: float, lat: float) -> bool:
    return any(w <= lon <= e and s <= lat <= n for w, s, e, n in ANY_SIZE_BOXES)


def _country(lon: float, lat: float) -> str | None:
    from worldmodel_api import projectwatch

    return projectwatch._country(lon, lat)


def yards(q: Rows | None, settings: dict | None = None) -> list[dict]:
    """Every yard watched (worked out at most every ten minutes)."""
    s = settings if settings is not None else local.load_settings()
    key = (q is not None, s.get("shipyards_osm_min_ha"), s.get("shipyards_osm_fetch", True))
    if _YARDS["key"] == key and time.time() - _YARDS["at"] < 600:
        return [dict(y) for y in _YARDS["rows"]]
    rows = _yards(q, s)
    _YARDS.update(at=time.time(), key=key, rows=rows)
    return [dict(y) for y in rows]


def _yards(q: Rows | None, s: dict) -> list[dict]:
    """The typed yards (each with the box of an outline near it, if any), then the big outlines not
    near a typed yard."""
    min_ha = float(s.get("shipyards_osm_min_ha", spec.OSM_MIN_HA) or spec.OSM_MIN_HA)
    outlines = osm_outlines(q) if s.get("shipyards_osm_fetch", True) else []
    used: set[str] = set()
    out = []
    near = spec.near_km()
    for y in spec.typed():
        row = {"id": y["id"], "name": y["name"], "country": y["c"], "lon": float(y["lon"]), "lat": float(y["lat"]),
               "owner": y.get("owner"), "builds": y.get("builds"), "navy": bool(y.get("navy")), "docks": y.get("docks"),
               "typed": True, "box": spec.square(float(y["lon"]), float(y["lat"]), float(y["km"]))}
        best = None
        for o in outlines:
            d = spec.km_between(row["lat"], row["lon"], o["lat"], o["lon"])
            if d <= near and (best is None or o["ha"] > best["ha"]):
                best = o
        if best:
            used.add(best["osm_id"])
            row.update(osm=best["osm"], ha=best["ha"])
            wk, hk = zonewatch.box_km(best["box"])
            if max(wk, hk) <= 20:
                row["box"] = _pad(best["box"])
        out.append(row)
    for o in outlines:
        if o["osm_id"] in used:
            continue
        if o["ha"] < min_ha and not _near_any_size(o["lon"], o["lat"]):
            continue
        o["country"] = o["country"] or _country(o["lon"], o["lat"])
        if not (o["ha"] >= min_ha or (o["country"] in spec.OSM_ANY_SIZE)):
            continue
        wk, hk = zonewatch.box_km(o["box"])
        if max(wk, hk) > 20:
            continue
        out.append({"id": f"osm_{o['osm_id']}".lower()[:40], "name": o["name"] or o["operator"] or "Shipyard", "country": o["country"],
                    "lon": round(o["lon"], 5), "lat": round(o["lat"], 5), "owner": o["operator"], "ha": o["ha"], "osm": o["osm"],
                    "typed": False, "box": _pad(o["box"])})
    return out


# ============================================================================= the radar check
def grid_size(b: list[float]) -> tuple[int, int]:
    wk, hk = zonewatch.box_km(b)
    longest = min(GRID_MAX, max(32, round(max(wk, hk) * 100)))  # 10 m cells
    return zonewatch.grid_size(b, longest)


def read_radar(item: str, b: list[float], size: tuple[int, int], get):
    """The box as a grid of radar brightness (VV, linear), NaN where there is no data."""
    import numpy as np

    url = (zonewatch.PC_BBOX.format(w=b[0], s=b[1], e=b[2], n=b[3], px=size[0], py=size[1], fmt="npy")
           + f"?collection=sentinel-1-rtc&item={item}&assets=vv&resampling=nearest")
    r = get(url)
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"the picture service answered {getattr(r, 'status_code', '?')} for {item}")
    a = np.load(io.BytesIO(r.content), allow_pickle=False)
    if a.ndim == 3:
        vv, ok = a[0].astype("float32"), (a[-1] > 0) if a.shape[0] > 1 else np.isfinite(a[0])
    else:
        vv, ok = a.astype("float32"), np.isfinite(a)
    vv = np.where(ok & np.isfinite(vv) & (vv > 0), vv, np.nan)
    return vv


def blobs(bright) -> list[list[tuple[int, int]]]:
    """Connected patches (8 neighbours) of True cells, as lists of (x, y)."""
    import numpy as np

    h, w = bright.shape
    seen = np.zeros_like(bright, dtype=bool)
    out = []
    ys, xs = np.nonzero(bright)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if seen[y0, x0]:
            continue
        stack, cells = [(x0, y0)], []
        seen[y0, x0] = True
        while stack:
            x, y = stack.pop()
            cells.append((x, y))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h and bright[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((nx, ny))
        out.append(cells)
    return out


def water_mask(counts: dict):
    """Cells dark (calm water) in at least a third of the pictures seen, once two or more were."""

    n = counts["n"]
    if n < 2:
        return None
    return counts["dark"] >= max(1, round(n / 3))


def _grow(mask, steps: int = 2):
    """The mask grown by a few cells (a hull's ends lie on the quay's edge)."""

    m = mask.copy()
    for _ in range(steps):
        g = m.copy()
        g[1:, :] |= m[:-1, :]
        g[:-1, :] |= m[1:, :]
        g[:, 1:] |= m[:, :-1]
        g[:, :-1] |= m[:, 1:]
        m = g
    return m


def hulls(vv, water, b: list[float]) -> list[dict]:
    """Bright patches over the yard's water at least HULL_MIN_M long: centre, length (m), brightness."""
    import numpy as np

    h, w = vv.shape
    wk, hk = zonewatch.box_km(b)
    mx, my = wk * 1000 / w, hk * 1000 / h
    bright = np.nan_to_num(vv, nan=0.0) > spec.BRIGHT
    bright &= _grow(water)
    out = []
    for cells in blobs(bright):
        xs = [c[0] for c in cells]
        ys = [c[1] for c in cells]
        length = max((max(xs) - min(xs) + 1) * mx, (max(ys) - min(ys) + 1) * my)
        if length < spec.HULL_MIN_M:
            continue
        cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
        lon, lat = zonewatch._cell_lonlat(b, (w, h), cx, cy)
        out.append({"lon": round(lon, 5), "lat": round(lat, 5), "m": round(length), "cells": len(cells)})
    out.sort(key=lambda x: -x["m"])
    return out


def compare(before: list[dict], now: list[dict]) -> tuple[list[dict], list[dict]]:
    """(new hulls, gone hulls): those more than MOVED_M from every hull of the other check."""
    def far(h, others):
        return all(spec.km_between(h["lat"], h["lon"], o["lat"], o["lon"]) * 1000 > spec.MOVED_M for o in others)
    return [h for h in now if far(h, before)], [h for h in before if far(h, now)]


def _counts_path(yid: str) -> Path:
    return yard_dir(yid) / "water.npz"


def _load_counts(yid: str, size: tuple[int, int]) -> dict:
    import numpy as np

    try:
        with np.load(_counts_path(yid)) as z:
            dark, n = z["dark"], int(z["n"])
        if dark.shape == (size[1], size[0]):
            return {"dark": dark, "n": n}
    except (OSError, ValueError, KeyError):
        pass
    return {"dark": np.zeros((size[1], size[0]), dtype="uint16"), "n": 0}


def _add_scene(counts: dict, vv) -> None:
    import numpy as np

    ok = np.isfinite(vv)
    counts["dark"] = counts["dark"] + (ok & (np.nan_to_num(vv, nan=1.0) < spec.WATER)).astype("uint16")
    counts["n"] += 1


def _save_counts(yid: str, counts: dict) -> None:
    import numpy as np

    np.savez_compressed(_counts_path(yid), dark=counts["dark"], n=np.array(counts["n"]))


def check_yard(y: dict, now: datetime | None = None, get=None, post=None) -> dict:
    """One check of one yard: the newest radar picture, the hulls afloat, and what changed."""
    now = now or datetime.now(UTC)
    get, post = get or zonewatch._http_get, post or zonewatch._http_post
    b = y["box"]
    today = now.date()
    scenes = zonewatch.search("sentinel-1-rtc", b, today - timedelta(days=150), today, post, max_cloud=None, limit=spec.MASK_SCENES + 2)
    scenes = [s for s in scenes if s.get("covers", 1) >= 1] or scenes
    if not scenes:
        raise RuntimeError("no radar picture of the yard in the last five months")
    size = grid_size(b)
    counts = _load_counts(y["id"], size)
    newest = scenes[0]
    vv = read_radar(newest["id"], b, size, get)
    if counts["n"] == 0:  # the first check: the yard's water from a few earlier pictures too
        for sc in scenes[1:spec.MASK_SCENES]:
            try:
                _add_scene(counts, read_radar(sc["id"], b, size, get))
            except Exception as exc:  # noqa: BLE001 - fewer pictures make the mask
                log.info("yards: %s: %s", y["id"], exc)
    _add_scene(counts, vv)
    _save_counts(y["id"], counts)
    water = water_mask(counts)
    found = hulls(vv, water, b) if water is not None else []
    day = newest["day"] or today.isoformat()
    d = yard_dir(y["id"]) / day
    d.mkdir(parents=True, exist_ok=True)
    psize, _ = zonewatch.picture_size(b, zonewatch.FULL_KM_DEFAULT)
    try:
        zonewatch.picture(newest["id"], b, psize, zonewatch.RADAR, get, collection="sentinel-1-rtc").save(d / "radar.jpg", "JPEG", quality=80)
    except Exception as exc:  # noqa: BLE001 - the counts stand without the picture
        log.info("yards: %s radar picture: %s", y["id"], exc)
    try:  # a clear true-colour picture from the last month, when there is one
        clear = zonewatch.search("sentinel-2-l2a", b, today - timedelta(days=31), today, post, max_cloud=15, limit=3)
        if clear:
            zonewatch.picture(clear[0]["id"], b, psize, zonewatch.TRUE_COLOUR, get).save(d / "picture.jpg", "JPEG", quality=80)
    except Exception:  # noqa: BLE001
        pass
    (d / "hulls.json").write_text(json.dumps({"hulls": found, "scene": newest["id"]}), encoding="utf-8")
    return {"day": day, "scene": newest["id"], "hulls": found, "water_scenes": counts["n"], "mask_ready": water is not None}


def record(y: dict, st: dict, c: dict, now: datetime) -> dict:
    """Adds a check to a yard's state: hull count, and the possible launches and deliveries."""
    checks = st.setdefault("checks", [])
    before = next((x for x in reversed(checks) if x.get("mask_ready") and x["day"] != c["day"]), None)
    row = {"day": c["day"], "hulls": len(c["hulls"]), "mask_ready": c["mask_ready"], "scene": c["scene"]}
    events = []
    if before is not None and c["mask_ready"]:
        new, gone = compare(before.get("at") or [], c["hulls"])
        for h in new:
            events.append({"id": f"{c['day']}:in:{h['lon']:.4f},{h['lat']:.4f}", "kind": "in", "day": c["day"], **h,
                           "what": f"Possible new hull afloat, about {h['m']} m (a launch, or a ship come in)"})
        for h in gone:
            events.append({"id": f"{c['day']}:out:{h['lon']:.4f},{h['lat']:.4f}", "kind": "out", "day": c["day"], **h,
                           "what": f"Possible hull gone, about {h['m']} m (a delivery, or a ship gone out)"})
        row.update(new=len(new), gone=len(gone))
    row["at"] = c["hulls"][:60]
    checks[:] = [x for x in checks if x["day"] != c["day"]] + [row]
    checks.sort(key=lambda x: x["day"])
    for x in checks[:-2]:  # the hulls' places are kept for the last two checks only
        x.pop("at", None)
    st.setdefault("events", []).extend(events)
    st["events"] = st["events"][-200:]
    st["last_check"] = now.isoformat(timespec="seconds")
    st.pop("error", None)
    return st


# ============================================================================= new ships first seen in a yard
def new_ships(boxes: dict[str, list[float]], now: float | None = None, store=None) -> dict[str, list[dict]]:
    """For each yard, ships whose first AIS message came while they were in its box (last NEW_SHIP_DAYS)."""
    if not boxes:
        return {}
    now = now or time.time()
    if store is None:
        from worldmodel_api.live_common import _store

        store = _store()
    start = now - NEW_SHIP_DAYS * 86400
    where = " OR ".join("(lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?)" for _ in boxes)
    params = [start, now] + [v for b in boxes.values() for v in (b[0], b[2], b[1], b[3])]
    try:
        got = store._query(start, now, f"""SELECT mmsi, min(ts), arg_min(lon, ts), arg_min(lat, ts) FROM p
                                          WHERE ts BETWEEN ? AND ? AND ({where}) GROUP BY mmsi""", params)
    except Exception as exc:  # noqa: BLE001 - no ships kept
        log.info("yards: ship store: %s", exc)
        return {}
    out: dict[str, list[dict]] = {}
    for mmsi, first_ts, lon, lat in got:
        d = store.details.get(int(mmsi)) or {}
        fs = d.get("first_seen")
        if not fs or fs < start or abs(float(first_ts) - fs) > FIRST_SEEN_SLACK:
            continue
        for yid, b in boxes.items():
            if b[0] <= lon <= b[2] and b[1] <= lat <= b[3]:
                out.setdefault(yid, []).append({"mmsi": int(mmsi), "name": d.get("name") or store.names.get(int(mmsi)),
                                                "kind": d.get("kind") or store.kinds.get(int(mmsi)), "length": d.get("length"),
                                                "first_seen": datetime.fromtimestamp(fs, UTC).date().isoformat()})
                break
    return out


# ============================================================================= the loop
def due(st: dict | None, settings: dict, now: datetime) -> bool:
    if not st or not st.get("last_check"):
        return True
    every = spec.EVERY.get(str(settings.get("shipyards_every") or "monthly"), 30)
    try:
        return now - datetime.fromisoformat(st["last_check"]) >= timedelta(days=every)
    except ValueError:
        return True


def next_due(st: dict | None, settings: dict) -> str | None:
    if not st or not st.get("last_check"):
        return None
    every = spec.EVERY.get(str(settings.get("shipyards_every") or "monthly"), 30)
    try:
        return (datetime.fromisoformat(st["last_check"]) + timedelta(days=every)).date().isoformat()
    except ValueError:
        return None


def _keep(yid: str, st: dict) -> None:
    with _lock:
        d = registry()
        d["yards"][yid] = st
        _save(d)


def run_once(q: Rows | None, settings: dict, now: datetime | None = None, check=None) -> dict:
    """One look: up to PER_RUN_CHECKS due yards (the ones least recently checked first)."""
    now = now or datetime.now(UTC)
    done = {"checked": 0, "failed": 0, "waited": None}
    if not settings.get("shipyards_watch", True):
        return done
    if zonewatch._BUSY.locked():
        done["waited"] = "My zones are being checked"
        return done
    d = registry()
    todo = [y for y in yards(q, settings) if due(d["yards"].get(y["id"]), settings, now)]
    todo.sort(key=lambda y: ((d["yards"].get(y["id"]) or {}).get("last_check") or "", not y["typed"]))
    for y in todo[:PER_RUN_CHECKS]:
        st = dict(d["yards"].get(y["id"]) or {})
        _STATE["working"] = y["name"]
        try:
            c = (check or check_yard)(y, now)
            record(y, st, c, now)
            done["checked"] += 1
        except Exception as exc:  # noqa: BLE001 - noted; tried again at the next due time
            st["last_check"] = now.isoformat(timespec="seconds")
            st["error"] = str(exc)[:300]
            done["failed"] += 1
        finally:
            _STATE["working"] = None
        _keep(y["id"], st)
    if settings.get("shipyards_new_ships", True) and (d.get("ships_at") or "") < now.date().isoformat():
        try:
            found = new_ships({y["id"]: y["box"] for y in yards(q, settings)}, now.timestamp())
            with _lock:
                d2 = registry()
                for yid, ships in found.items():
                    st = d2["yards"].setdefault(yid, {})
                    have = {s["mmsi"] for s in st.get("ships") or []}
                    st["ships"] = ((st.get("ships") or []) + [s for s in ships if s["mmsi"] not in have])[-100:]
                d2["ships_at"] = now.date().isoformat()
                _save(d2)
        except Exception as exc:  # noqa: BLE001
            log.info("yards: new ships: %s", exc)
    if done["checked"]:
        try:
            from worldmodel_api import worthwatch

            worthwatch.forget()
        except Exception:  # noqa: BLE001
            pass
    return done


def start(settings: Callable[[], dict], q: Rows, first_wait: float = 600, every: float = 900) -> None:
    """Looks every 15 minutes while the app runs."""
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "shipyards", "night")
            s = settings()
            if s.get("shipyards_watch", True) and _BUSY.acquire(blocking=False):
                try:
                    run_once(q, s)
                except Exception as exc:  # noqa: BLE001
                    log.warning("yards: %s", exc)
                finally:
                    _BUSY.release()
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="yardwatch").start()


def check_now(yid: str, q: Rows) -> bool:
    if _BUSY.locked():
        return False
    y = next((x for x in yards(q) if x["id"] == yid), None)
    if not y:
        return False

    def go():
        with _BUSY:
            now = datetime.now(UTC)
            st = dict(registry()["yards"].get(yid) or {})
            _STATE["working"] = y["name"]
            try:
                record(y, st, check_yard(y, now), now)
            except Exception as exc:  # noqa: BLE001
                st["last_check"] = now.isoformat(timespec="seconds")
                st["error"] = str(exc)[:300]
            finally:
                _STATE["working"] = None
            _keep(yid, st)
    threading.Thread(target=go, daemon=True, name="yardwatch-now").start()
    return True


# ============================================================================= what the app shows
def _hit_rate(d: dict) -> dict:
    right = wrong = 0
    for st in d["yards"].values():
        for v in (st.get("marks") or {}).values():
            right += v == "right"
            wrong += v == "wrong"
    return {"right": right, "wrong": wrong}


def overview(q: Rows | None = None, settings: dict | None = None) -> dict:
    s = settings if settings is not None else local.load_settings()
    d = registry()
    rows = []
    for y in yards(q, s):
        st = d["yards"].get(y["id"]) or {}
        checks = st.get("checks") or []
        last = checks[-1] if checks else {}
        rows.append({**{k: v for k, v in y.items() if v not in (None, "")}, "colour": spec.colour(y.get("country")),
                     "checks": len(checks), "last_check": st.get("last_check"), "next": next_due(st, s), "error": st.get("error"),
                     "hulls": last.get("hulls") if last.get("mask_ready") else None, "new": last.get("new"), "gone": last.get("gone"),
                     "series": [{"day": c["day"], "hulls": c["hulls"]} for c in checks if c.get("mask_ready")][-24:],
                     "events": len(st.get("events") or []), "ships": len(st.get("ships") or [])})
    rows.sort(key=lambda r: (not r["typed"], -(r.get("hulls") or 0), r["name"]))
    return {"yards": rows, "working": _STATE["working"], "folder": str(root()), "on": bool(s.get("shipyards_watch", True)),
            "every": s.get("shipyards_every", "monthly"), "hit_rate": _hit_rate(d), "attribution": zonewatch.ATTRIBUTION}


def detail(yid: str, q: Rows | None = None) -> dict:
    y = next((x for x in yards(q) if x["id"] == yid), None)
    st = registry()["yards"].get(yid)
    if not y and not st:
        raise KeyError(yid)
    st = st or {}
    yd = root() / yid
    checks = []
    for c in st.get("checks") or []:
        f = yd / c["day"]
        checks.append({k: v for k, v in c.items() if k != "at"} | {"files": sorted(p.name for p in f.glob("*.jpg")) if f.is_dir() else []})
    marks = st.get("marks") or {}
    events = [e | {"mark": marks.get(e["id"])} for e in reversed(st.get("events") or [])]
    return {"yard": (y or {}) | {"colour": spec.colour((y or {}).get("country"))}, "checks": list(reversed(checks)), "events": events,
            "ships": list(reversed(st.get("ships") or [])), "last_check": st.get("last_check"), "error": st.get("error"),
            "next": next_due(st, local.load_settings()), "folder": str(yd), "attribution": zonewatch.ATTRIBUTION}


def mark(yid: str, event_id: str, said: str) -> dict:
    if said not in ("right", "wrong", ""):
        raise ValueError("said: right, wrong or empty")
    with _lock:
        d = registry()
        st = d["yards"].get(yid)
        if not st or not any(e["id"] == event_id for e in st.get("events") or []):
            raise KeyError(event_id)
        m = st.setdefault("marks", {})
        if said:
            m[event_id] = said
        else:
            m.pop(event_id, None)
        _save(d)
        return {"marks": m, "hit_rate": _hit_rate(d)}


def file_of(yid: str, day: str, name: str) -> Path:
    if not valid_id(yid) or not _DAY.match(day or "") or name not in ("radar.jpg", "picture.jpg", "hulls.json"):
        raise KeyError(name)
    f = root() / yid / day / name
    if not f.is_file():
        raise KeyError(name)
    return f


def geojson(q: Rows | None = None) -> dict:
    """Every yard as a dot (map layer 'Shipyards'), coloured by country, sized by hulls afloat."""
    d = registry()
    feats = []
    for y in yards(q):
        st = d["yards"].get(y["id"]) or {}
        checks = [c for c in st.get("checks") or [] if c.get("mask_ready")]
        props = {k: y.get(k) for k in ("id", "name", "country", "owner", "builds", "ha", "navy", "typed") if y.get(k) not in (None, "")}
        props["colour"] = spec.colour(y.get("country"))
        if checks:
            props.update(hulls=checks[-1]["hulls"], day=checks[-1]["day"], new=checks[-1].get("new") or 0, gone=checks[-1].get("gone") or 0)
        props["ships"] = len(st.get("ships") or [])
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [y["lon"], y["lat"]]}, "properties": props})
    return {"type": "FeatureCollection", "features": feats}


def finds() -> list[dict]:
    """Possible launches and deliveries from the latest checks, for Worth a look."""
    out = []
    for yid, st in registry()["yards"].items():
        marks = st.get("marks") or {}
        last = (st.get("checks") or [{}])[-1].get("day")
        for e in st.get("events") or []:
            if e["day"] != last or e["id"] in marks:
                continue
            out.append({"id": f"yard:{yid}:{e['id']}", "watch": "yard", "group": "Shipyards", "title": e["what"],
                        "confidence": "low", "why": "A bright patch on the yard's water in radar that was not there at the check before"
                        if e["kind"] == "in" else "A bright patch on the yard's water at the check before is not there now",
                        "lon": e["lon"], "lat": e["lat"], "open": f"/spotting?tab=shipyards&yard={yid}", "open_label": "Shipyard",
                        "mark_kind": "yard", "mark_id": f"{yid}:{e['id']}", "when": e["day"], "when_kind": "picture"})
    return out


# ============================================================================= Sectors > Shipyards
def sector(q: Rows) -> dict:
    """Ships built and broken up by country by year (UNCTAD), the monthly yard output series, China's
    own yearly figures and the typed big yards."""
    from worldmodel_api.sectors import _names

    inds = [spec.BUILT_GT, spec.BUILT_SHARE, spec.RECYCLED_GT, spec.RECYCLED_SHARE]
    by: dict[str, dict[str, dict[int, float]]] = {i: {} for i in inds}
    names: dict[str, str] = {}
    try:
        ph = ", ".join("?" for _ in inds)
        # countries, and the source's own World line for the shares; regions and blocs would head every list
        for r in q(f"""SELECT s.indicator_id AS i, s.entity_id AS e, year(s.period_start) AS y, max(s.value) AS v
                       FROM series s JOIN entities en USING (entity_id)
                       WHERE s.indicator_id IN ({ph}) AND s.breakdown = '' AND s.variant = 'central' AND s.freq = 'A'
                         AND (en.type = 'country' OR s.entity_id = 'world')
                       GROUP BY 1, 2, 3""", inds):
            by[r["i"]].setdefault(r["e"], {})[int(r["y"])] = r["v"]
        names = _names(q)
    except Exception:  # noqa: BLE001 - no warehouse yet
        pass

    def table(gt: str, share: str) -> dict:
        years = sorted({y for e in by[gt].values() for y in e})
        last = years[-1] if years else None
        rows = []
        for e, ys in by[gt].items():
            if e == "world" or last is None:
                continue
            rows.append({"id": e, "name": names.get(e, e), "colour": spec.colour(e), "last": ys.get(last), "share": by[share].get(e, {}).get(last),
                         "five_before": by[share].get(e, {}).get(last - 5), "years": {str(y): v for y, v in sorted(ys.items())}})
        rows.sort(key=lambda r: -(r["last"] or 0))
        return {"years": years, "last": last, "world": {str(y): v for y, v in sorted(by[gt].get("world", {}).items())}, "rows": rows[:40]}

    monthly = []
    for sid, (ind, name, unit) in spec.MONTHLY.items():
        try:
            got = q("""SELECT entity_id AS e, period_start AS d, max(value) AS v FROM series WHERE indicator_id = ? AND freq = 'M'
                       AND breakdown = '' AND variant = 'central' AND NOT is_aggregate AND period_start >= ? GROUP BY 1, 2 ORDER BY 2""",
                    [ind, date(date.today().year - 6, 1, 1)])
        except Exception:  # noqa: BLE001
            got = []
        per: dict[str, list] = {}
        for r in got:
            per.setdefault(r["e"], []).append([str(r["d"])[:7], r["v"]])
        monthly.append({"id": ind, "source": sid, "name": name, "unit": unit,
                        "series": [{"id": e, "name": names.get(e, e), "points": pts} for e, pts in per.items()]})
    typed = [{k: y.get(k) for k in ("id", "name", "c", "owner", "builds", "navy", "lat", "lon")} | {"colour": spec.colour(y["c"])} for y in spec.typed()]
    return {"built": table(spec.BUILT_GT, spec.BUILT_SHARE), "recycled": table(spec.RECYCLED_GT, spec.RECYCLED_SHARE), "monthly": monthly,
            "china_miit": spec.china_miit(), "yards": typed, "colours": spec.COLOURS,
            "sources": ["UNCTADstat (from Clarksons Research)", "FRED (Federal Reserve)", "Eurostat", "National Bureau of Statistics of China",
                        "China MIIT (typed in)"]}
