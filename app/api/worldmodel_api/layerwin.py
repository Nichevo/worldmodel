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
BIG_MB = float(os.environ.get("WORLDMODEL_BIG_LAYER_MB") or 5.0)  # the environment setting is for trying it on small data
CAP = 20_000
KEEP = 6  # layers kept read at once

_lock = threading.Lock()
_kept: OrderedDict[tuple[str, str], dict] = OrderedDict()


def big(q: Rows) -> list[str]:
    """The stored point layers big enough to be sent by window."""
    got = q("SELECT layer_id, length(geojson) AS bytes, kind FROM layers WHERE length(geojson) > ?", [int(BIG_MB * 1e6)])
    return sorted(r["layer_id"] for r in got if (r.get("kind") or "point") == "point")


def _point(f: dict) -> tuple[float, float] | None:
    g = f.get("geometry") or {}
    c = g.get("coordinates")
    try:
        if g.get("type") == "Point":
            return float(c[0]), float(c[1])
        if g.get("type") == "MultiPoint" and c:
            return float(c[0][0]), float(c[0][1])
    except (TypeError, ValueError, IndexError):
        return None
    return None


def _num(v) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0.0
    return x if np.isfinite(x) else 0.0


def load(q: Rows, build: str, layer_id: str) -> dict | None:
    """{lon, lat, text, total} for one layer, biggest first; read once per build."""
    key = (build, layer_id)
    with _lock:
        if key in _kept:
            _kept.move_to_end(key)
            return _kept[key]
    got = q("SELECT geojson FROM layers WHERE layer_id = ?", [layer_id])
    if not got:
        return None
    feats = json.loads(got[0]["geojson"] or "{}").get("features") or []
    size = BY_ID[layer_id].size.prop if layer_id in BY_ID and BY_ID[layer_id].size else None
    pts, sizes, text = [], [], []
    for f in feats:
        p = _point(f)
        if p is None:
            continue
        pts.append(p)
        sizes.append(_num((f.get("properties") or {}).get(size)) if size else 0.0)
        text.append(json.dumps(f, separators=(",", ":"), ensure_ascii=False))
    order = np.argsort(-np.asarray(sizes, dtype=float), kind="stable") if pts else np.zeros(0, dtype=int)
    arr = np.asarray(pts, dtype=float).reshape(-1, 2)[order]
    d = {"lon": arr[:, 0].copy(), "lat": arr[:, 1].copy(), "text": [text[i] for i in order], "total": len(text), "size": size}
    with _lock:
        _kept[key] = d
        _kept.move_to_end(key)
        while len(_kept) > KEEP:
            _kept.popitem(last=False)
    return d


def window(d: dict, west: float, south: float, east: float, north: float, cap: int = CAP) -> str:
    """The layer's dots in the window as GeoJSON text: biggest first, at most cap, with how many were left out."""
    lon, lat = d["lon"], d["lat"]
    span = east - west
    if span >= 360 or span <= 0:
        inlon = np.ones(len(lon), dtype=bool)
    else:
        inlon = np.mod(lon - west, 360.0) <= span
    mask = inlon & (lat >= south) & (lat <= north)
    idx = np.flatnonzero(mask)
    total = int(idx.size)
    keep = idx[:cap]
    body = ",".join(d["text"][i] for i in keep)
    extra = {"total": total, "thinned": total - int(keep.size), "capped": total > keep.size, "by": d["size"]}
    return '{"type":"FeatureCollection","features":[' + body + "]," + json.dumps(extra, separators=(",", ":"))[1:]
