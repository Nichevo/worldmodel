"""GPS interference: where planes report poor position accuracy, the way gpsjam.org works it out.

Every plane with ADS-B tells how sure it is of its own position (NACp, and NIC). Jamming or
spoofing of satellite navigation makes those numbers drop for every plane in an area at once. So
for each hexagon (about 0.7 degrees across) and UTC day this counts the different planes seen and
how many of them reported poor accuracy (NACp below 8, about 93 m, or NIC below 7 where no NACp is
sent). Above 10% of planes is red, 2-10% amber, below 2% green, as on gpsjam.org.

adsb.lol (ODbL, volunteers' receivers) answers circles of up to 250 nautical miles, so a fixed set
of circles over the places jamming is usually reported (the Baltic, the Black Sea, the eastern
Mediterranean, the Middle East and more), New Zealand and Australia for comparison, and the area in
view while the map layer is on, are asked in turn every half hour. Days are kept in
var/live/gpsjam/<day>.json (30 days), so the map can show any of the last weeks.

Poor accuracy does not prove jamming: an old transponder, or a plane far from any receiver,
can report it too; only hexagons with 5 or more planes are drawn.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Callable

from worldmodel_contract import local

log = logging.getLogger(__name__)

POINT = "https://api.adsb.lol/v2/point/{lat}/{lon}/{nm}"
UA = {"User-Agent": "worldmodel (personal research tool)"}
SIZE = 0.4            # hexagon size in degrees (centre to corner); about 0.7 degrees across
ROUND_EVERY = 1800    # seconds between rounds of circles
GAP = 2.0             # seconds between circles in a round
KEEP_DAYS = 30
MIN_PLANES = 5        # a hexagon is drawn from this many planes
RED, AMBER = 0.10, 0.02

# (name, lat, lon): the circles asked every round, 250 nm each.
CIRCLES: list[tuple[str, float, float]] = [
    ("Gulf of Finland", 59.8, 26.5), ("Kaliningrad and the southern Baltic", 55.2, 20.0), ("Gotland and Latvia", 57.2, 18.8),
    ("Estonia and Pskov", 58.3, 27.5), ("Poland east", 52.3, 23.0), ("Romania and Moldova", 46.5, 27.5),
    ("Black Sea west", 43.5, 30.5), ("Black Sea east and Georgia", 42.5, 39.5), ("Turkey east", 39.0, 40.0),
    ("Cyprus and Lebanon", 34.5, 33.5), ("Israel and Jordan", 31.5, 35.5), ("Egypt north", 30.5, 31.0),
    ("Iraq", 33.0, 44.0), ("Persian Gulf", 26.5, 52.0), ("Gulf of Oman", 24.5, 57.5), ("Red Sea south", 15.5, 42.0),
    ("Libya", 32.0, 15.0), ("Finnmark and Murmansk", 69.5, 28.0), ("Azerbaijan and Armenia", 40.2, 46.5),
    ("Korea", 37.5, 127.0), ("Myanmar", 20.0, 96.0), ("Auckland", -37.0, 174.8), ("Wellington and Christchurch", -42.5, 173.0),
    ("Sydney", -33.9, 151.2),
]
NM = 250


def bad(a: dict) -> bool | None:
    """Poor position accuracy? None when the plane sends neither number (or is not ADS-B)."""
    if str(a.get("type") or "adsb_icao").startswith(("mlat", "tisb", "mode_s", "adsr")):
        return None
    nac, nic = a.get("nac_p"), a.get("nic")
    if isinstance(nac, (int, float)):
        return nac < 8
    if isinstance(nic, (int, float)):
        return nic < 7
    return None


# Pointy-topped hexagons in longitude/latitude degrees (axial coordinates).
def hex_of(lon: float, lat: float, size: float = SIZE) -> tuple[int, int]:
    q = (math.sqrt(3) / 3 * lon - lat / 3) / size
    r = (2 / 3 * lat) / size
    x, z = q, r
    y = -x - z
    rx, ry, rz = round(x), round(y), round(z)
    dx, dy, dz = abs(rx - x), abs(ry - y), abs(rz - z)
    if dx > dy and dx > dz:
        rx = -ry - rz
    elif dy <= dz:
        rz = -rx - ry
    return int(rx), int(rz)


def hex_centre(q: int, r: int, size: float = SIZE) -> tuple[float, float]:
    return size * math.sqrt(3) * (q + r / 2), size * 1.5 * r


def hex_ring(q: int, r: int, size: float = SIZE) -> list[list[float]]:
    cx, cy = hex_centre(q, r, size)
    pts = [[round(cx + size * math.cos(math.radians(60 * i - 30)), 4), round(cy + size * math.sin(math.radians(60 * i - 30)), 4)] for i in range(6)]
    return pts + [pts[0]]


def colour(share: float) -> str:
    return "#d6332a" if share > RED else "#e8930c" if share >= AMBER else "#3b9b5a"


def day_of(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).date().isoformat()


def wrap(lon: float) -> float:
    return ((lon + 180) % 360) - 180


class Jam:
    def __init__(self, folder: Path | None = None, fetch_json: Callable[[str], dict] | None = None, gap: float = GAP) -> None:
        self.folder = folder
        self.fetch_json = fetch_json or self._get
        self.gap = gap
        self.lock = threading.Lock()
        self.days: dict[str, dict[str, dict[str, set[str]]]] = {}   # day -> hex "q,r" -> {"all": set, "bad": set}
        self.thread: threading.Thread | None = None
        self.view: tuple[float, float] | None = None   # centre of the map's view while the layer is on
        self.view_at = 0.0
        self.last_round = 0.0
        self.error: str | None = None
        self.dirty: set[str] = set()

    def _dir(self) -> Path:
        return self.folder or local.home() / "live" / "gpsjam"

    @staticmethod
    def _get(url: str) -> dict:
        import httpx

        with httpx.Client(timeout=20, headers=UA) as client:
            r = client.get(url)
            r.raise_for_status()
            return r.json()

    def _day(self, day: str) -> dict[str, dict[str, set[str]]]:
        if day not in self.days:
            got: dict[str, dict[str, set[str]]] = {}
            try:
                raw = json.loads((self._dir() / f"{day}.json").read_text(encoding="utf-8"))
                got = {k: {"all": set(v.get("all") or []), "bad": set(v.get("bad") or [])} for k, v in raw.items()}
            except (OSError, ValueError, AttributeError):
                pass
            self.days[day] = got
            for old in sorted(self.days)[:-8]:   # keep a week in memory
                if old not in self.dirty:
                    self.days.pop(old, None)
        return self.days[day]

    def add(self, planes: list[dict], now: float | None = None) -> int:
        """Count a list of adsb.lol planes into today's hexagons; returns how many were counted."""
        day = day_of(now or time.time())
        n = 0
        with self.lock:
            cells = self._day(day)
            for a in planes:
                lat, lon, icao = a.get("lat"), a.get("lon"), a.get("hex")
                b = bad(a)
                if lat is None or lon is None or not icao or b is None:
                    continue
                q, r = hex_of(float(lon), float(lat))
                c = cells.setdefault(f"{q},{r}", {"all": set(), "bad": set()})
                c["all"].add(icao)
                if b:
                    c["bad"].add(icao)
                n += 1
            if n:
                self.dirty.add(day)
        return n

    def save(self) -> None:
        with self.lock:
            days = list(self.dirty)
            self.dirty.clear()
            snap = {d: {k: {"all": sorted(v["all"]), "bad": sorted(v["bad"])} for k, v in self.days.get(d, {}).items()} for d in days}
        try:
            self._dir().mkdir(parents=True, exist_ok=True)
            for d, cells in snap.items():
                tmp = local.spare(self._dir() / f"{d}.json")
                tmp.write_text(json.dumps(cells, separators=(",", ":")), encoding="utf-8")
                local.swap(tmp, self._dir() / f"{d}.json")
            cut = (datetime.now(UTC).date() - timedelta(days=KEEP_DAYS)).isoformat()
            for f in self._dir().glob("*.json"):
                if f.stem < cut:
                    f.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("gpsjam save: %s", exc)

    def circles(self) -> list[tuple[str, float, float]]:
        out = list(CIRCLES)
        if self.view and time.time() - self.view_at < 3600:
            out.insert(0, ("the area in view", self.view[1], self.view[0]))
        return out

    def round(self) -> int:
        """Ask every circle once; returns planes counted."""
        total, fails = 0, 0
        for i, (_name, lat, lon) in enumerate(self.circles()):
            if i and self.gap:
                time.sleep(self.gap)
            try:
                body = self.fetch_json(POINT.format(lat=lat, lon=lon, nm=NM))
            except Exception as exc:  # noqa: BLE001 - one circle failing does not stop the round
                fails += 1
                self.error = f"adsb.lol did not answer ({exc.__class__.__name__})"
                if fails >= 3 and not total:
                    break
                continue
            total += self.add(body.get("ac") or [])
        if total:
            self.error = None
        self.last_round = time.time()
        self.save()
        return total

    def start(self, settings_fn: Callable[[], dict]) -> None:
        if self.thread and self.thread.is_alive():
            return

        def run() -> None:
            time.sleep(120)
            while True:
                try:
                    if (settings_fn() or {}).get("gps_jamming", True):
                        self.round()
                except Exception as exc:  # noqa: BLE001 - tried again next round
                    log.warning("gpsjam: %s", exc)
                    self.error = str(exc)[:200]
                time.sleep(ROUND_EVERY)

        self.thread = threading.Thread(target=run, daemon=True, name="gpsjam")
        self.thread.start()

    def look_at(self, west: float, south: float, east: float, north: float) -> None:
        """Remember the map's view, so the next rounds also ask a circle there (if not too wide)."""
        if east - west <= 20 and north - south <= 15:
            self.view, self.view_at = (wrap((west + east) / 2), (south + north) / 2), time.time()

    def days_kept(self) -> list[str]:
        try:
            got = {f.stem for f in self._dir().glob("*.json")}
        except OSError:
            got = set()
        return sorted(got | set(self.days), reverse=True)

    def get(self, west: float, south: float, east: float, north: float, day: str | None = None, on: bool = True) -> dict:
        """The hexagons of a day (today by default) inside a map window, as GeoJSON."""
        if not on:
            return {"type": "FeatureCollection", "features": [], "error": "GPS interference is switched off in Settings > Transport."}
        self.look_at(west, south, east, north)
        day = day or day_of(time.time())
        try:
            d0 = datetime.fromisoformat(day).date()
        except ValueError:
            return {"type": "FeatureCollection", "features": [], "error": f"Not a day: {day}"}
        week = [(d0 - timedelta(days=back)).isoformat() for back in range(6, -1, -1)]
        with self.lock:
            cells = {k: (len(v["all"]), len(v["bad"])) for k, v in self._day(day).items()}
            before = [self._day(d) for d in week]
        feats = []
        for k, (n, b) in cells.items():
            if n < MIN_PLANES:
                continue
            q, r = (int(x) for x in k.split(","))
            cx, cy = hex_centre(q, r)
            for shift in (-360, 0, 360):   # the map can be wrapped once either way
                if west <= cx + shift <= east and south - 1 <= cy <= north + 1:
                    share = b / n
                    ring = [[x + shift, y] for x, y in hex_ring(q, r)]
                    feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
                                  "properties": {"id": k, "planes": n, "poor": b, "share": round(share, 4), "pct": round(100 * share, 1),
                                                 "colour": colour(share), "day": day,
                                                 "week": ",".join("" if not (c := w.get(k)) or not c["all"] else str(round(100 * len(c["bad"]) / len(c["all"])))
                                                                  for w in before)}})
        feats.sort(key=lambda f: f["properties"]["share"])
        out = {"type": "FeatureCollection", "features": feats, "count": len(feats), "day": day, "days": self.days_kept()[:KEEP_DAYS],
               "source": "adsb.lol"}
        if not feats:
            out["note"] = (self.error or "No planes counted for this day here yet: rounds run every half hour while the app runs, "
                           "over the usual jamming areas and the area in view.")
        return out

    def cell(self, key: str, days: int = 7) -> dict:
        """One hexagon's last days, for its popup's strip."""
        today = datetime.now(UTC).date()
        out = []
        for back in range(days - 1, -1, -1):
            d = (today - timedelta(days=back)).isoformat()
            with self.lock:
                c = self._day(d).get(key)
                n, b = (len(c["all"]), len(c["bad"])) if c else (0, 0)
            out.append({"day": d, "planes": n, "poor": b, "pct": round(100 * b / n, 1) if n else None})
        return {"id": key, "days": out}


JAM = Jam()
