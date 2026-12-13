"""What the live planes (live.py) and ships (live_ships.py) share: map boxes, the settings read
at most every few seconds, and the ship store."""

from __future__ import annotations

import logging
import threading
import time

from worldmodel_contract.geo import nm as nm_between

log = logging.getLogger("worldmodel_api.live")


def _lon(v: float) -> float:
    return ((v + 180) % 360) - 180 if not -180 <= v <= 180 else v


def boxes(west: float, south: float, east: float, north: float) -> list[tuple[float, float, float, float]]:
    """The map window as one or two boxes within -180..180 (a Pacific-centred view crosses the date line)."""
    south, north = max(-90.0, south), min(90.0, north)
    if east - west >= 360:
        return [(-180.0, south, 180.0, north)]
    w, e = _lon(west), _lon(east)
    return [(w, south, e, north)] if w <= e else [(w, south, 180.0, north), (-180.0, south, e, north)]


def inside(lon: float, lat: float, bx: list[tuple[float, float, float, float]]) -> bool:
    return any(w <= lon <= e and s <= lat <= n for w, s, e, n in bx)


def along(coords: list, nm: float) -> tuple[float, float, bool]:
    """The point `nm` nautical miles along a path ([lon, lat] points), and whether it is the end
    (the ship would be there by now). Works across the date line."""
    left = max(0.0, nm)
    for (lon1, lat1), (lon2, lat2) in zip(coords, coords[1:]):
        if lon2 - lon1 > 180:
            lon2 -= 360
        elif lon1 - lon2 > 180:
            lon2 += 360
        step = nm_between(lat1, lon1, lat2, lon2)
        if step >= left and step > 0:
            f = left / step
            return _lon(lon1 + (lon2 - lon1) * f), lat1 + (lat2 - lat1) * f, False
        left -= step
    return _lon(coords[-1][0]), coords[-1][1], True


def _typed_from(dest) -> str | None:
    """The FROM of a destination typed as FROM>TO (some crews do), else None."""
    text = str(dest or "")
    return text.split(">")[0].strip() or None if ">" in text else None


TIDY_EVERY = 3600.0    # seconds between turning finished days into Parquet and deleting old ones
_SETTINGS_CACHE: list = [0.0, {}]
SETTINGS_TTL = 5.0  # seconds: describe() asks once per plane, thousands of times a request


def _settings() -> dict:
    """Settings, read from disk at most every SETTINGS_TTL seconds (a change in Settings shows within that)."""
    from worldmodel_contract import local

    now = time.monotonic()
    if now - _SETTINGS_CACHE[0] < SETTINGS_TTL:
        return _SETTINGS_CACHE[1]
    try:
        got = local.load_settings()
    except Exception:  # noqa: BLE001 - defaults if the file can't be read
        got = {}
    _SETTINGS_CACHE[:] = [now, got]
    return got


def forget_settings() -> None:
    """Read the settings afresh next time (after Settings are saved)."""
    _SETTINGS_CACHE[0] = 0.0


_STORES: dict = {}
_STORES_LOCK = threading.Lock()


def _store():
    """The one ship store for this data folder, shared by the collector and every reader: opening one reads
    ships.json (tens of MB with the whole world), which every watch and map call used to do again."""
    from worldmodel_contract import local

    from worldmodel_api.shipstore import ShipStore

    folder = local.home() / "live" / "ships"
    with _STORES_LOCK:
        got = _STORES.get(str(folder))
        if got is None:
            got = _STORES[str(folder)] = ShipStore(folder)
        return got
