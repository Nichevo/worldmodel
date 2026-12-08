"""Satellite watches on land: possible new buildings, buildings gone, new bare ground (mines,
quarries, building sites), and New Zealand's building outlines by district.

    Building patches   Esri's 10 m land cover for every year 2017-2025, read back into kinds of
                       cover pixel by pixel (as Satellite > Land cover changes does). A pixel is "new
                       built-up" when it was not built-up in the first year and has been built-up
                       every year since some year, the last two at least; "built-up gone" the other
                       way round; "new bare ground" likewise for bare land that is not now built-up.
                       Specks are dropped, then neighbouring pixels are joined into patches. Each
                       patch says when it first held, how many years it has held, its size, and a
                       confidence from those. Esri's yearly maps flicker and see blocks and estates,
                       not single houses, so these are possible changes to check in the pictures.
    Built-up each year hectares of built-up land in the area for every year, from the same pictures.
    LINZ outlines      New Zealand: buildings in LINZ's NZ Building Outlines for each district, and
                       how many outlines were added or changed in the last year, counted through the
                       LINZ Data Service (free key, LINZ_DATA_API_KEY). Each count is kept, so a district's
                       growth builds up over the months.
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Callable

from worldmodel_contract import local
from worldmodel_contract.spotting import CHANGE_MIN_PIXELS, CHANGE_READ_VERSION, CHANGE_SOURCES, KINDS

from worldmodel_api import spotting, tiles

log = logging.getLogger(__name__)
Fetch = Callable[[str, int, int, int, "str | None"], "tuple[bytes, str] | None"]

SRC = "lc10"
ZOOM = 13               # about 19 m a pixel at the equator, 14 m in New Zealand
MAX_SQUARES = 36        # zoom-13 squares in one look (about 30 x 30 km in New Zealand)
MIN_HA = 0.5            # smaller patches are left out
BUILT, BARE = KINDS.index("built"), KINDS.index("bare")
PATCH_KINDS = {
    "built": ("Possible new building", "#1c7ed6", "Land that became built-up (houses, roads, factories) and has stayed so"),
    "gone": ("Possible building gone", "#e8590c", "Built-up land that is no longer built-up (cleared, flooded, or the maps differ)"),
    "bare": ("New bare ground", "#862e9c", "Land that became bare and is not built on: mines, quarries, building sites, slips"),
}
LINZ_WFS = "https://data.linz.govt.nz/services;key={key}/wfs"
LINZ_LAYER = "layer-101290"  # NZ Building Outlines
LINZ_ATTRIBUTION = "NZ Building Outlines, LINZ Data Service, CC BY 4.0"
# Territorial authorities as LINZ names them in the outlines' territorial_authority field.
NZ_DISTRICTS = (
    "Far North District", "Whangarei District", "Kaipara District", "Auckland", "Thames-Coromandel District", "Hauraki District",
    "Waikato District", "Matamata-Piako District", "Hamilton City", "Waipa District", "Otorohanga District", "South Waikato District",
    "Waitomo District", "Taupo District", "Western Bay of Plenty District", "Tauranga City", "Rotorua District", "Whakatane District",
    "Kawerau District", "Opotiki District", "Gisborne District", "Wairoa District", "Hastings District", "Napier City",
    "Central Hawke's Bay District", "New Plymouth District", "Stratford District", "South Taranaki District", "Ruapehu District",
    "Whanganui District", "Rangitikei District", "Manawatu District", "Palmerston North City", "Tararua District", "Horowhenua District",
    "Kapiti Coast District", "Porirua City", "Upper Hutt City", "Lower Hutt City", "Wellington City", "Masterton District",
    "Carterton District", "South Wairarapa District", "Tasman District", "Nelson City", "Marlborough District", "Kaikoura District",
    "Buller District", "Grey District", "Westland District", "Hurunui District", "Waimakariri District", "Christchurch City",
    "Selwyn District", "Ashburton District", "Timaru District", "Mackenzie District", "Waimate District", "Chatham Islands Territory",
    "Waitaki District", "Central Otago District", "Queenstown-Lakes District", "Dunedin City", "Clutha District", "Southland District",
    "Gore District", "Invercargill City",
)


# ----------------------------------------------------------------------------- yearly kinds per square
def _years() -> list[int]:
    lo, hi = CHANGE_SOURCES[SRC]["years"]
    return list(range(lo, hi + 1))


def _stack_path(z: int, x: int, y: int) -> Path:
    return spotting._derived(f"landwatch-{SRC}-v{CHANGE_READ_VERSION}", z, x, f"{y}.npz")


def year_stack(z: int, x: int, y: int, fetch: Fetch | None = None):
    """Each pixel's kind of cover for every year (years x 256 x 256, -1 none), kept on disk once read.
    None when a year's picture could not be had."""
    import numpy as np
    from PIL import Image

    p = _stack_path(z, x, y)
    if fetch is None and p.is_file():
        try:
            with np.load(p) as f:
                return f["k"].astype(np.int16)
        except (OSError, ValueError, KeyError):
            pass
    fetch = fetch or spotting._fetch
    got = []
    for yr in _years():
        t = fetch(SRC, z, x, y, str(yr))
        if not t:
            return None
        try:
            k = spotting.kinds_of(SRC, t[0])
        except spotting.Unreadable:
            return None
        if got and k.shape != got[0].shape:
            k = np.asarray(Image.fromarray((k + 1).astype(np.uint8)).resize(got[0].shape[::-1], Image.NEAREST), dtype=np.int32) - 1
        got.append(k)
    st = np.stack(got).astype(np.int8)
    if fetch is spotting._fetch:
        p.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(p, k=st)
    return st.astype(np.int16)


def held_from(mask):
    """For each pixel, the index of the first year from which the mask holds every year to the last
    (-1 when it does not hold in the last year)."""
    import numpy as np

    n = mask.shape[0]
    out = np.full(mask.shape[1:], -1, dtype=np.int16)
    run = np.ones(mask.shape[1:], dtype=bool)
    for i in range(n - 1, -1, -1):
        run &= mask[i]
        out = np.where(run, i, out)
    return out


def classify(stack):
    """Per pixel: (kind code, year index it began) with kind 0 none, 1 new built-up, 2 built-up gone,
    3 new bare ground. A change must hold in the last two years and not at the start."""
    import numpy as np

    built = stack == BUILT
    bare = stack == BARE
    n = stack.shape[0]
    b_from = held_from(built)
    g_from = held_from(~built & (stack >= 0))
    r_from = held_from(bare)
    kind = np.zeros(stack.shape[1:], dtype=np.int16)
    since = np.full(stack.shape[1:], -1, dtype=np.int16)
    new_b = (b_from > 0) & (b_from <= n - 2) & ~built[0]
    gone = (g_from > 0) & (g_from <= n - 2) & built[0] & built[:2].all(axis=0)
    new_r = (r_from > 0) & (r_from <= n - 2) & ~bare[0] & ~built[-1]
    for code, m, f in ((3, new_r, r_from), (2, gone, g_from), (1, new_b, b_from)):  # built wins where two fit
        kind = np.where(m, code, kind)
        since = np.where(m, f, since)
    clean = spotting.despeckle(np.where(kind > 0, kind, -1), CHANGE_MIN_PIXELS)
    kind = np.where(clean > 0, kind, 0)
    return kind, np.where(kind > 0, since, -1)


def label(mask):
    """Joined groups of True pixels (8 neighbours): an array of group numbers (0 none) and the count."""
    import numpy as np

    h, w = mask.shape
    lab = np.zeros((h, w), dtype=np.int32)
    n = 0
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if lab[y0, x0]:
            continue
        n += 1
        lab[y0, x0] = n
        todo = [(y0, x0)]
        while todo:
            y, x = todo.pop()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and not lab[yy, xx]:
                        lab[yy, xx] = n
                        todo.append((yy, xx))
    return lab, n


def confidence(years_held: int, ha: float) -> tuple[str, str]:
    """High, medium or low, with the reason in words."""
    score = (2 if years_held >= 4 else 1 if years_held >= 3 else 0) + (1 if ha >= 2 else 0) - (1 if ha < 1 else 0)
    why = [f"held in the last {years_held} yearly maps", f"{ha:.1f} ha"]
    if ha < 1:
        why.append("small for 10 m pixels")
    return ("high" if score >= 2 else "medium" if score >= 1 else "low"), ", ".join(why)


def patches_in_square(z: int, x: int, y: int, stack) -> tuple[list[dict], list[float]]:
    """Patches in one square, and built-up hectares per year in it."""
    import numpy as np

    years = _years()
    kind, since = classify(stack)
    lon_g, lat_g = spotting._pixel_lonlat(z, x, y, stack.shape[1])
    ha = spotting._ha(z, stack.shape[1], lat_g)
    built_ha = [round(float(ha[stack[i] == BUILT].sum()), 2) for i in range(len(years))]
    out = []
    names = ["", "built", "gone", "bare"]
    for code in (1, 2, 3):
        lab, n = label(kind == code)
        for g in range(1, n + 1):
            m = lab == g
            a = float(ha[m].sum())
            if a < MIN_HA:
                continue
            first = int(np.bincount(since[m][since[m] >= 0]).argmax())
            held = len(years) - first
            conf, why = confidence(held, a)
            before = stack[max(first - 1, 0)][m]
            before = before[before >= 0]
            was = KINDS[int(np.bincount(before).argmax())] if before.size else None
            lon, lat = float(lon_g[m].mean()), float(lat_g[m].mean())
            pid = f"{names[code]}-{z}-{x}-{y}-{round(lon, 4)}-{round(lat, 4)}"
            out.append({"id": pid, "kind": names[code], "label": PATCH_KINDS[names[code]][0], "lon": round(lon, 5), "lat": round(lat, 5),
                        "ha": round(a, 2), "year": years[first], "years_held": held, "was": was, "confidence": conf, "reasons": why,
                        "colour": PATCH_KINDS[names[code]][1]})
    return out, built_ha


def squares_for(west: float, south: float, east: float, north: float, z: int = ZOOM) -> list[tuple[int, int]]:
    if tiles.count((west, south, east, north), z, z) > MAX_SQUARES * 4:
        return [(0, 0)] * tiles.count((west, south, east, north), z, z)  # only the number matters: too big
    return list(tiles.tiles_in((west, south, east, north), z))


class _Busy:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state: dict = {}


_BUSY = _Busy()


def area(west: float, south: float, east: float, north: float, kinds: set[str] | None = None, fetch: Fetch | None = None,
         progress: Callable[[int, int], None] | None = None) -> dict:
    """Patches and built-up hectares per year in a box (at most MAX_SQUARES zoom-13 squares)."""
    sq = squares_for(west, south, east, north)
    if len(sq) > MAX_SQUARES:
        raise ValueError(f"the area is too big ({len(sq)} squares of about 4 km; at most {MAX_SQUARES}): zoom in further")
    years = _years()
    patches: list[dict] = []
    built = [0.0] * len(years)
    read = missing = 0
    for i, (x, y) in enumerate(sq):
        if progress:
            progress(i, len(sq))
        st = year_stack(ZOOM, x, y, fetch)
        if st is None:
            missing += 1
            continue
        read += 1
        ps, b = patches_in_square(ZOOM, x, y, st)
        patches += [p for p in ps if (not kinds or p["kind"] in kinds) and west <= p["lon"] <= east and south <= p["lat"] <= north]
        built = [a + c for a, c in zip(built, b)]
    if not read:
        raise RuntimeError("no land cover pictures could be read for this area (is the map service reachable? Settings > Maps)")
    patches.sort(key=lambda p: (-{"high": 3, "medium": 2, "low": 1}[p["confidence"]], -p["ha"]))
    rows = [{"year": yr, "built_ha": round(v, 1), "added_ha": round(v - built[i - 1], 1) if i else None} for i, (yr, v) in enumerate(zip(years, built))]
    return {"box": [west, south, east, north], "squares": len(sq), "read": read, "missing": missing, "years": rows,
            "patches": patches, "counts": {k: sum(1 for p in patches if p["kind"] == k) for k in PATCH_KINDS},
            "worked_out": datetime.now(UTC).isoformat(timespec="seconds"),
            "attribution": "Land cover: Esri, Impact Observatory and Microsoft (10 m, CC BY 4.0); patches worked out here"}


def _key(box: list[float]) -> str:
    return "_".join(f"{v:.3f}" for v in box)


def _result_path(box: list[float]) -> Path:
    return local.home() / "live" / "landwatch" / f"{_key(box)}.json"


def look(west: float, south: float, east: float, north: float) -> dict:
    """The worked-out answer for a box if there is one; else starts working it out in the background
    and says how far it has got."""
    box = [round(v, 3) for v in (west, south, east, north)]
    p = _result_path(box)
    if p.is_file():
        try:
            return {"state": "done", **json.loads(p.read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            pass
    n = len(squares_for(*box))
    if n > MAX_SQUARES:
        return {"state": "too_big", "squares": n, "error": f"The area is too big ({n} squares of about 4 km; at most {MAX_SQUARES}): zoom in further."}
    key = _key(box)
    with _BUSY.lock:
        st = _BUSY.state.get(key)
        if st and st.get("state") in ("working", "failed") and (st["state"] == "working" or time.time() - st.get("at", 0) < 60):
            return {**st}
        _BUSY.state[key] = {"state": "working", "done": 0, "of": n, "at": time.time()}

    def work() -> None:
        def prog(i: int, of: int) -> None:
            _BUSY.state[key] = {"state": "working", "done": i, "of": of, "at": time.time()}
        try:
            out = area(*box, progress=prog)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(out), encoding="utf-8")
            _BUSY.state.pop(key, None)
        except Exception as exc:  # noqa: BLE001 - said on the page
            log.warning("landwatch: %s", exc)
            _BUSY.state[key] = {"state": "failed", "error": str(exc), "at": time.time()}

    threading.Thread(target=work, daemon=True, name="landwatch").start()
    return {**_BUSY.state[key]}


def layer(west: float, south: float, east: float, north: float, kinds: set[str] | None = None) -> dict:
    """Map points for the patches already worked out that fall in the window (no new work)."""
    feats = []
    d = local.home() / "live" / "landwatch"
    if d.is_dir():
        seen = set()
        for f in sorted(d.glob("*.json")):
            if f.name.startswith("linz"):
                continue
            try:
                body = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for p in body.get("patches") or []:
                if p["id"] in seen or (kinds and p["kind"] not in kinds):
                    continue
                if west <= p["lon"] <= east and south <= p["lat"] <= north:
                    seen.add(p["id"])
                    feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [p["lon"], p["lat"]]},
                                  "properties": {k: v for k, v in p.items() if k not in ("lon", "lat")}})
    note = None if feats else "No worked-out areas here yet: open Satellite > New buildings and bare ground and look at the area in view."
    return {"type": "FeatureCollection", "features": feats[:5000], "note": note}


# ----------------------------------------------------------------------------- NZ building outlines (LINZ)
def linz_key() -> str:
    return os.environ.get("LINZ_DATA_API_KEY", "").strip()


def _hits(text: str) -> int | None:
    import re

    m = re.search(r'numberMatched="(\d+)"', text) or re.search(r'numberOfFeatures="(\d+)"', text)
    return int(m.group(1)) if m else None


def linz_count(district: str, since: date | None = None, get=None) -> int | None:
    """Buildings in LINZ's outlines for one district (with since: outlines added or changed since that day)."""
    key = linz_key()
    if not key:
        raise PermissionError("needs LINZ_DATA_API_KEY")
    cql = "territorial_authority='{}'".format(district.replace("'", "''"))
    if since:
        cql += f" AND last_modified >= '{since.isoformat()}'"
    params = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": LINZ_LAYER, "resultType": "hits", "cql_filter": cql}
    if get is None:
        import httpx

        r = httpx.get(LINZ_WFS.format(key=key), params=params, timeout=60, headers={"User-Agent": "worldmodel (personal research tool)"})
    else:
        r = get(LINZ_WFS.format(key=key), params)
    if r.status_code in (401, 403):
        raise PermissionError("the LINZ Data Service refused the key")
    if r.status_code != 200:
        raise RuntimeError(f"the LINZ Data Service answered {r.status_code}")
    return _hits(r.text)


def _linz_file() -> Path:
    return local.home() / "live" / "landwatch" / "linz-counts.json"


def linz_counts() -> dict:
    """The counts kept so far: {district: [{day, total, changed_12m}, ...]}, newest last."""
    try:
        return json.loads(_linz_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"counts": {}, "checked": None}


def linz_refresh(get=None, today: date | None = None, pause: float = 1.0) -> dict:
    """Counts every district once (about 140 small requests a second apart); keeps one reading a month."""
    today = today or date.today()
    data = linz_counts()
    counts = data.setdefault("counts", {})
    since = today - timedelta(days=365)
    for i, d in enumerate(NZ_DISTRICTS):
        if i and pause:
            time.sleep(pause)
        total = linz_count(d, get=get)
        changed = linz_count(d, since, get=get)
        rows = [r for r in counts.get(d, []) if r["day"][:7] != today.isoformat()[:7]]
        rows.append({"day": today.isoformat(), "total": total, "changed_12m": changed})
        counts[d] = rows[-60:]
    data["checked"] = datetime.now(UTC).isoformat(timespec="seconds")
    f = _linz_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data), encoding="utf-8")
    return data


_LINZ_BUSY = threading.Lock()


def linz_table(start: bool = False) -> dict:
    """Districts with their latest count, the count a year before (when kept), and the change."""
    data = linz_counts()
    state = "idle"
    if start:
        if not linz_key():
            return {"rows": [], "error": "Needs a free LINZ Data Service key: add LINZ_DATA_API_KEY under Data status > Keys you can add."}
        if _LINZ_BUSY.acquire(blocking=False):
            def work() -> None:
                try:
                    linz_refresh()
                except Exception as exc:  # noqa: BLE001 - logged; the page shows the old counts
                    log.warning("landwatch: LINZ counts failed: %s", exc)
                finally:
                    _LINZ_BUSY.release()
            threading.Thread(target=work, daemon=True, name="linz-counts").start()
        state = "working"
    elif _LINZ_BUSY.locked():
        state = "working"
    rows = []
    for d, rs in (data.get("counts") or {}).items():
        last = rs[-1]
        year_ago = next((r for r in reversed(rs) if r["day"] <= (date.fromisoformat(last["day"]) - timedelta(days=330)).isoformat()), None)
        rows.append({"district": d, "day": last["day"], "total": last["total"], "changed_12m": last.get("changed_12m"),
                     "year_ago": year_ago["total"] if year_ago else None,
                     "growth": (last["total"] - year_ago["total"]) if year_ago and last["total"] is not None and year_ago["total"] is not None else None,
                     "history": [{"day": r["day"], "total": r["total"]} for r in rs]})
    rows.sort(key=lambda r: -(r["total"] or 0))
    return {"rows": rows, "checked": data.get("checked"), "state": state, "has_key": bool(linz_key()), "attribution": LINZ_ATTRIBUTION}


def dist_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, la2 = math.radians(a[1]), math.radians(b[1])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(math.radians(b[0] - a[0]) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))
