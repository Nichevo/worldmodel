"""Big map layers sent for the area in view instead of whole.

A stored dot layer of more than BIG_MB (every hospital from every list is about 40 MB) takes seconds for the
browser to read and draw. For those, the map asks for the window it shows: the layer is read once per build,
each dot's position and size kept in arrays and its GeoJSON text kept ready, and an answer is the dots in the
window, biggest first, at most CAP of them (all of them once zoomed in that far).
"""

from __future__ import annotations

import json
import os
import threading
from collections import OrderedDict
from typing import Callable

import numpy as np

from worldmodel_contract.layer_details import BY_ID

Rows = Callable[..., list[dict]]
# Over 1 MB: the speed test of 14 Dec 2026 found transit lines (4 MB), active faults, transit stations, big mines and
# fields sent whole even to a map showing one city. (Was 5 MB.) The environment setting is for trying it on small data.
BIG_MB = float(os.environ.get("WORLDMODEL_BIG_LAYER_MB") or 1.0)
WHOLE = {"storm_tracks"}  # filtered by year on the map itself, so always sent whole
WORLD_CAP = 4_000  # dots sent zoomed out to the whole world (zoom 3 or less) when the map draws them as dots
CAP = 20_000
# Layers kept read at once. Must hold every big layer: the warm-up after a build reads each one (11 on 15 Dec 2026),
# and with 6 kept it pushed out earthquakes, so the map's quake count and window read the 30 MB layer again while
# the API was busiest after a start, and the web app's proxy gave up on calls after 2 minutes ("socket hang up").
KEEP = 24

_lock = threading.Lock()
_kept: OrderedDict[tuple[str, str], dict] = OrderedDict()


def forget() -> int:
    """Drop the layers kept read (they are read again from disk when asked). How many were kept."""
    with _lock:
        n = len(_kept)
        _kept.clear()
    return n


def big(q: Rows) -> list[str]:
    """The stored point layers big enough to be sent by window."""
    got = q("SELECT layer_id, length(geojson) AS bytes, kind FROM layers WHERE length(geojson) > ?", [int(BIG_MB * 1e6)])
    return sorted(r["layer_id"] for r in got if (r.get("kind") or "point") in ("point", "line") and r["layer_id"] not in WHOLE)


def _bbox(f: dict) -> tuple[float, float, float, float] | None:
    """A feature's west, south, east, north (a dot's are its own spot); lines and areas crossing 180° keep
    longitudes past 180 so the box stays small."""
    g = f.get("geometry") or {}
    xs: list[float] = []
    ys: list[float] = []

    def walk(c) -> None:
        if isinstance(c, (list, tuple)) and len(c) >= 2 and isinstance(c[0], (int, float)) and isinstance(c[1], (int, float)):
            xs.append(float(c[0]))
            ys.append(float(c[1]))
        elif isinstance(c, (list, tuple)):
            for x in c:
                walk(x)
    try:
        if g.get("type") == "GeometryCollection":
            for part in g.get("geometries") or []:
                walk(part.get("coordinates"))
        else:
            walk(g.get("coordinates"))
    except (TypeError, ValueError, RecursionError):
        return None
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _num(v) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0.0
    return x if np.isfinite(x) else 0.0


_building: dict[tuple[str, str], threading.Lock] = {}


def load(q: Rows, build: str, layer_id: str) -> dict | None:
    """{lon, lat, date, text, total} for one layer, biggest first; read once per build.

    Only one request reads a layer: reading every earthquake (30 MB) takes seconds, and before, each map
    move asked again while the first read was still going, so a dozen copies fought for the CPU and the
    whole API slowed to a crawl. The others wait for that one read and use its answer.
    """
    key = (build, layer_id)
    with _lock:
        if key in _kept:
            _kept.move_to_end(key)
            return _kept[key]
        one = _building.setdefault(key, threading.Lock())
    with one:
        with _lock:
            if key in _kept:
                _kept.move_to_end(key)
                return _kept[key]
        d = None
        try:
            d = _read_kept(q, build, layer_id)
        finally:
            with _lock:  # kept before the lock is dropped, so a call arriving now finds it instead of reading again
                if d is not None:
                    _kept[key] = d
                    _kept.move_to_end(key)
                    while len(_kept) > KEEP:
                        _kept.popitem(last=False)
                _building.pop(key, None)
        return d


def _read_kept(q: Rows, build: str, layer_id: str) -> dict | None:
    """_read, kept on disk per build (prebuilt.py): reading and sorting every earthquake took 5-30 s after each
    restart, and the Layers panel's count and the map's first window waited for it."""
    from worldmodel_api import prebuilt

    name = f"layerwin_{layer_id}"
    d = prebuilt.load(build, name)
    if d is not prebuilt.MISSING:
        return d
    d = _read(q, layer_id)
    if d is not None:
        prebuilt.save(build, name, d)
    return d


def _read(q: Rows, layer_id: str) -> dict | None:
    got = q("SELECT geojson FROM layers WHERE layer_id = ?", [layer_id])
    if not got:
        return None
    feats = json.loads(got[0]["geojson"] or "{}").get("features") or []
    size = BY_ID[layer_id].size.prop if layer_id in BY_ID and BY_ID[layer_id].size else None
    boxes, sizes, dates, text = [], [], [], []
    dumps = json.JSONEncoder(separators=(",", ":"), ensure_ascii=False).encode
    for f in feats:
        b = _bbox(f)
        if b is None:
            continue
        props = f.get("properties") or {}
        boxes.append(b)
        # biggest first: by the layer's size figure; lines and areas without one by how much map they cover
        sizes.append(_num(props.get(size)) if size else (b[2] - b[0]) * (b[3] - b[1]))
        dates.append(str(props.get("date") or ""))
        text.append(dumps(f))
    order = np.argsort(-np.asarray(sizes, dtype=float), kind="stable") if boxes else np.zeros(0, dtype=int)
    arr = np.asarray(boxes, dtype=float).reshape(-1, 4)[order]
    date = np.asarray(dates, dtype=str)[order] if dates else np.zeros(0, dtype=str)
    sz = np.asarray(sizes, dtype=float)[order] if sizes else np.zeros(0, dtype=float)
    return {"lon": arr[:, 0].copy(), "lat": arr[:, 1].copy(), "east": arr[:, 2].copy(), "north": arr[:, 3].copy(),
            "date": date, "dated": bool(any(dates)), "text": [text[i] for i in order], "total": len(text), "size": size,
            "sz": sz, "newest": max(dates) if dates else ""}


def window(d: dict, west: float, south: float, east: float, north: float, cap: int = CAP,
           start: str | None = None, end: str | None = None) -> str:
    """The layer's dots in the window as GeoJSON text: biggest first, at most cap, with how many were left out.

    start/end (dates, for a dated layer such as earthquakes): only dots dated in that time window, so the
    cap does not fill up with the biggest of all time and leave out the week the map is showing."""
    lon, lat = d["lon"], d["lat"]  # each feature's west and south (a dot's own spot)
    lon2, lat2 = d.get("east", lon), d.get("north", lat)
    span = east - west
    if span >= 360 or span <= 0:
        inlon = np.ones(len(lon), dtype=bool)
    else:  # the feature's west edge inside the window, or the window's west edge inside the feature
        inlon = (np.mod(lon - west, 360.0) <= span) | (np.mod(west - lon, 360.0) <= (lon2 - lon))
    mask = inlon & (lat2 >= south) & (lat <= north)
    if d.get("dated") and (start or end):
        date = d["date"]
        if start:
            mask &= date >= start
        if end:
            mask &= date <= end + "~"  # the whole end day, as the map's own filter
    idx = np.flatnonzero(mask)
    total = int(idx.size)
    keep = idx[:cap]
    body = ",".join(d["text"][i] for i in keep)
    extra = {"total": total, "thinned": total - int(keep.size), "capped": total > keep.size, "by": d["size"]}
    return '{"type":"FeatureCollection","features":[' + body + "]," + json.dumps(extra, separators=(",", ":"))[1:]


def count(d: dict, start: str | None = None, end: str | None = None, min_size: float = 0.0) -> dict:
    """How many dots fall in a time window (dated layers), in all and of at least min_size (earthquakes: magnitude).
    The Layers panel's "n in window" used to download every earthquake (30 MB) to count them itself."""
    mask = np.ones(len(d["lon"]), dtype=bool)
    if d.get("dated") and (start or end):
        if start:
            mask &= d["date"] >= start
        if end:
            mask &= d["date"] <= end + "~"
    every = int(mask.sum())
    n = int((mask & (d["sz"] >= min_size)).sum()) if min_size > 0 else every
    return {"n": n, "all": every, "newest": d.get("newest") or "", "by": d.get("size"), "min": min_size}
