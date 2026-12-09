"""Distance on the globe, shared by the data side and the app.

Every function takes latitude first, then longitude: km(lat1, lon1, lat2, lon2).
Keep one copy here so the order can't drift between modules.
"""
from __future__ import annotations

import math

EARTH_KM = 6371.0
KM_PER_NM = 1.852


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km (haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(h)))


def nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in nautical miles."""
    return km(lat1, lon1, lat2, lon2) / KM_PER_NM


def km_np(lat1, lon1, lat2, lon2):
    """km() for numpy arrays (any mix of arrays and plain numbers)."""
    import numpy as np

    p1, p2 = np.radians(lat1), np.radians(lat2)
    h = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(np.subtract(lon2, lon1)) / 2) ** 2
    return 2 * EARTH_KM * np.arcsin(np.sqrt(np.clip(h, 0, 1)))
