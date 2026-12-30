"""How much traffic each stretch of New Zealand motorway and highway carries, for the city view's road colours.

The stretches come with NZTA's live speeds (roadspeeds.py), which say how fast traffic moves and not how much of it
there is. NZTA's counters do say that, one for each way on most motorways, as an average day of the year. A stretch
takes the middle value of the counters along it that count its way; ramps, links between motorways, busways and the
single spans of the harbour bridge are left out, as they carry only part of the traffic. A counter that names no way
counts both, so it gives half its vehicles, and only where no other does.

The counted cameras along a stretch are listed too: what they see by the hour colours it in the city view.
"""

from __future__ import annotations

import re
from statistics import median

import numpy as np

COUNTER_KM = 0.12       # a counter this near a stretch's line is on it
CAMERA_KM = 0.15        # cameras are placed to about 100 m
WAY = {"NB": (0, 1), "SB": (0, -1), "EB": (1, 0), "WB": (-1, 0)}
PART = re.compile(r"\bLink [NSEW]B|busway|bus station|service lane|roundabout|clip-on|centre span", re.I)


def way_of(name: str) -> str | None:
    """Which way a counter counts (NB, SB, EB or WB), by its name."""
    got = re.findall(r"\b([NSEW]B)\b", name)
    return got[-1] if got else None


def whole_road(name: str) -> bool:
    """Whether a counter sees all the traffic going its way: not a ramp ("X On Ramp NB"), a link or a bus lane.
    "X Off Ramp to Y On Ramp NB" is the motorway between two ramps."""
    return not PART.search(name) and not ("Ramp" in name and " to " not in name)


def latest(c: dict) -> tuple[float, int | None] | None:
    """A counter's last yearly average, and its year."""
    years = c.get("yearly") or []
    for back, v in enumerate(reversed(years)):
        if v:
            return float(v), c["year"] - back if c.get("year") else None
    return None


def _km(line: list, pts: np.ndarray, lat: float) -> np.ndarray:
    """How far each point ([lon, lat]) is from a line."""
    scale = np.array([111.32 * np.cos(np.radians(lat)), 110.95])
    parts = [np.array(p, dtype=float) * scale for p in line if len(p) > 1]
    if not parts or not len(pts):
        return np.full(len(pts), np.inf)
    a, b = np.concatenate([p[:-1] for p in parts]), np.concatenate([p[1:] for p in parts])
    seg = b - a
    off = pts[:, None] * scale - a[None]
    u = np.clip((off * seg).sum(2) / ((seg**2).sum(1) + 1e-12), 0, 1)
    return np.sqrt(((off - u[..., None] * seg) ** 2).sum(2)).min(1)


def along(stretches: list[dict], counters: list[dict], cams: list[dict]) -> dict[str, dict]:
    """For each stretch: vehicles on an average day its way, the counters and the year that is from, and its cameras."""
    use = [(c, *got, way_of(c["name"])) for c in counters if c.get("name") and whole_road(c["name"]) and (got := latest(c))]
    at = np.array([[c["lon"], c["lat"]] for c, *_ in use], dtype=float).reshape(-1, 2)
    cam_at = np.array([[c["lon"], c["lat"]] for c in cams], dtype=float).reshape(-1, 2)
    out = {}
    for s in stretches:
        first, last = s["line"][0][0], s["line"][-1][-1]
        go = ((last[0] - first[0]) * np.cos(np.radians(s["lat"])), last[1] - first[1])
        near = [use[i] for i in np.flatnonzero(_km(s["line"], at, s["lat"]) <= COUNTER_KM)]
        mine = [(v, y) for _, v, y, w in near if w and go[0] * WAY[w][0] + go[1] * WAY[w][1] > 0] or [(v / 2, y) for _, v, y, w in near if not w]
        years = [y for _, y in mine if y]
        out[s["id"]] = {"vehicles": int(round(median(v for v, _ in mine), -2)) if mine else None, "counters": len(mine), "year": max(years) if years else None,
                        "cams": [cams[i]["id"] for i in np.flatnonzero(_km(s["line"], cam_at, s["lat"]) <= CAMERA_KM)]}
    return out
