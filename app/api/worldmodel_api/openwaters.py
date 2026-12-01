"""Open Waters AIS (https://openwaters.io/ais/): a second, free source of ships beside aisstream.io.

Open Waters merges the AISHub volunteer network, aisstream.io, the Norwegian and Finnish
government feeds and its own volunteer receivers into one service. No account or key is used.
What the app asks for:

- GET /v1/vessels?bbox=minLat,minLon,maxLat,maxLon: every ship in a box now, as GeoJSON. A box may
  be at most 100 square degrees (about 10 x 10 degrees), so bigger areas are asked in pieces, a
  second apart. Asked every few minutes for the areas aisstream hears badly (the Gulf, the Arabian
  Sea, the Red Sea, the eastern Mediterranean), and for the map view when it is small enough.
- GET /v1/vessels/{mmsi}/track?from=&to=&interval=: where one ship went, up to a year back. Used for a
  ship's "Past track" and, a few ships at a time, to fill in saved positions and port calls from
  before the app was collecting ("Fill in ship history" in Settings > Transport).

Licence: each ship keeps the terms of the network it came from. Open Waters asks that its credit
line (sent with every answer) is shown wherever the ships are shown; the map note and the ship card
carry it.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from datetime import datetime, timezone

import httpx

log = logging.getLogger(__name__)

BASE = "https://ais.openwaters.io"
# Open Waters asks every client to name itself, its version and a URL (its User-Agent policy).
USER_AGENT = "worldmodel/1.0 (+https://github.com/Nichevo/worldmodel)"
CREDIT = "Open Waters AIS (openwaters.io/ais), with AISHub contributors and the other networks it names"
SIDE = 10.0          # largest box side asked in one piece (100 square degrees without an account)
GAP = 1.0            # seconds between requests to Open Waters
VIEW_KEEP = 60.0     # seconds a map view's answer is kept before asking again
VIEW_MOST = 6        # a map view needing more pieces than this is not asked (zoom in)
FAIL_WAIT = 300.0    # seconds to leave Open Waters alone after a refusal or failure
TRACK_POINTS = 1000  # most positions Open Waters gives in one track answer

# Where aisstream.io hears few ships, asked every few minutes. (west, south, east, north), like live.boxes().
GAP_AREAS = {
    "Persian Gulf": (48.0, 23.0, 57.0, 30.5),
    "Gulf of Oman and Arabian Sea": (55.0, 17.0, 65.0, 26.0),
    # The Red Sea end to end: before, 17-20 N (Port Sudan, Massawa) and the Bab el-Mandeb side of the
    # southern Red Sea west of 40 E were in no area, and the canal's north end only in the Mediterranean one.
    "Suez Canal and Gulf of Suez": (31.8, 27.5, 34.0, 31.7),
    "Red Sea north and Gulf of Aqaba": (33.5, 20.0, 40.0, 29.7),
    "Red Sea south and Bab el-Mandeb": (37.0, 12.0, 43.6, 20.0),
    "Gulf of Aden": (43.0, 10.0, 52.0, 16.0),
    "Eastern Mediterranean": (28.0, 30.0, 36.0, 37.0),
}


def pieces(boxes: list[tuple[float, float, float, float]], most: float = SIDE) -> list[tuple[float, float, float, float]]:
    """Boxes (west, south, east, north) cut into pieces no bigger than Open Waters allows."""
    out = []
    for w, s, e, n in boxes:
        if e <= w or n <= s:
            continue
        nx, ny = max(1, math.ceil((e - w) / most - 1e-9)), max(1, math.ceil((n - s) / most - 1e-9))
        dx, dy = (e - w) / nx, (n - s) / ny
        for i in range(nx):
            for j in range(ny):
                out.append((round(w + i * dx, 4), round(s + j * dy, 4), round(w + (i + 1) * dx, 4), round(s + (j + 1) * dy, 4)))
    return out


def _ts(text) -> int | None:
    if not text:
        return None
    try:
        return int(datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _eta(text) -> str | None:
    """Open Waters' "MM-DD HH:MM" as the app's "DD/MM HH:MM UTC" (aisstream's form, see live._static)."""
    try:
        md, hm = str(text).split(" ")
        m, d = (int(x) for x in md.split("-"))
        h, mi = (int(x) for x in hm.split(":"))
    except (ValueError, AttributeError):
        return None
    if not (1 <= m <= 12 and 1 <= d <= 31) or h > 24 or mi > 60:
        return None
    return f"{d:02d}/{m:02d} {h:02d}:{mi:02d} UTC"


def vessel(f: dict) -> dict | None:
    """One GeoJSON feature from /v1/vessels as the app's ship: id, lat, lon, speed_kn, heading, seen,
    and what the ship said about itself (name, imo, kind, size, destination, eta ...)."""
    p = f.get("properties") or {}
    g = f.get("geometry") or {}
    mmsi = p.get("mmsi")
    if not isinstance(mmsi, int) or p.get("kind") not in (None, "vessel"):
        return None  # aids to navigation, base stations, fishing gear: not ships
    out: dict = {"id": mmsi, "source": p.get("source")}
    if g.get("type") == "Point" and len(g.get("coordinates") or []) >= 2:
        out["lon"], out["lat"] = round(float(g["coordinates"][0]), 4), round(float(g["coordinates"][1]), 4)
    out["seen"] = _ts(p.get("seen")) or int(time.time())
    if isinstance(p.get("sog"), (int, float)):
        out["speed_kn"] = p["sog"]
    hd = p.get("heading")
    out["heading"] = hd if isinstance(hd, (int, float)) and 0 <= hd < 360 else p.get("cog") if isinstance(p.get("cog"), (int, float)) else None
    if isinstance(p.get("nav_status"), int):
        out["status"] = p["nav_status"]
    name = (p.get("name") or "").strip()
    if name:
        out["name"] = name
    if isinstance(p.get("imo"), int) and 1_000_000 <= p["imo"] <= 9_999_999:
        out["imo"] = p["imo"]
    if isinstance(p.get("type"), int) and p["type"] > 0:
        out["kind"] = p["type"]
    if (p.get("callsign") or "").strip():
        out["callsign"] = p["callsign"].strip()
    if (p.get("destination") or "").strip():
        out["destination"] = p["destination"].strip()
    if _eta(p.get("eta")):
        out["eta"] = _eta(p.get("eta"))
    if isinstance(p.get("draught"), (int, float)) and p["draught"] > 0:
        out["draught_m"] = p["draught"]
    length = p.get("length") or ((p.get("to_bow") or 0) + (p.get("to_stern") or 0))
    beam = p.get("beam") or ((p.get("to_port") or 0) + (p.get("to_starboard") or 0))
    if isinstance(length, (int, float)) and length > 0:
        out["length_m"] = length
    if isinstance(beam, (int, float)) and beam > 0:
        out["width_m"] = beam
    return out


def track_points(body: dict) -> list[tuple]:
    """A /v1/vessels/{mmsi}/track answer as (ts, lon, lat, sog, heading, nav_status), oldest first."""
    g = (body or {}).get("geometry") or {}
    p = (body or {}).get("properties") or {}
    coords = g.get("coordinates") or []
    if g.get("type") == "Point":
        coords = [coords]
    times = p.get("times") or []
    sog, cog, hd, st = p.get("sog") or [], p.get("cog") or [], p.get("heading") or [], p.get("nav_status") or []

    def at(arr, i):
        return arr[i] if i < len(arr) else None

    out = []
    for i, c in enumerate(coords):
        t = _ts(at(times, i))
        if t is None or not c or len(c) < 2:
            continue
        h = at(hd, i)
        if not (isinstance(h, (int, float)) and 0 <= h < 360):
            h = at(cog, i)
        out.append((t, float(c[0]), float(c[1]), at(sog, i), h, at(st, i)))
    out.sort(key=lambda r: r[0])
    return out


class OpenWatersError(Exception):
    """Open Waters refused or could not be reached; the text says why, in words."""


class OpenWaters:
    """Requests to Open Waters, one at a time and a second apart, keeping the answers' credit lines."""

    def __init__(self, client_fn=None) -> None:
        self.lock = threading.Lock()
        self._client_fn = client_fn
        self.last_at = 0.0
        self.error: str | None = None
        self.failed_at = 0.0
        self.asked = 0          # requests since the app started
        self.attribution: dict[str, str] = {}

    def _client(self) -> httpx.Client:
        if self._client_fn:
            return self._client_fn()
        return httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, follow_redirects=True)

    def resting(self) -> bool:
        return bool(self.error) and time.time() - self.failed_at < FAIL_WAIT

    def _get(self, path: str, params: dict) -> dict:
        with self.lock:
            wait = GAP - (time.time() - self.last_at)
            if wait > 0:
                time.sleep(wait)
            self.last_at = time.time()
            self.asked += 1
            try:
                with self._client() as c:
                    r = c.get(BASE + path, params=params)
            except httpx.HTTPError as exc:
                self._fail(f"Could not reach Open Waters ({exc.__class__.__name__})")
            if r.status_code == 429:
                self._fail("Open Waters says too many requests (HTTP 429)")
            if r.status_code == 404:
                return {}
            if r.status_code != 200:
                self._fail(f"Open Waters answered HTTP {r.status_code}: {r.text[:120].strip()}")
            try:
                body = r.json()
            except ValueError:
                self._fail(f"Open Waters sent something other than JSON ({len(r.content)} bytes)")
            self.error = None
            if isinstance(body, dict) and isinstance(body.get("attribution"), dict):
                self.attribution.update({str(k): str(v) for k, v in body["attribution"].items()})
            return body if isinstance(body, dict) else {}

    def _fail(self, why: str):
        self.error, self.failed_at = why, time.time()
        raise OpenWatersError(why)

    def vessels(self, box: tuple[float, float, float, float]) -> list[dict]:
        """Ships in one box (west, south, east, north) no bigger than SIDE x SIDE."""
        w, s, e, n = box
        body = self._get("/v1/vessels", {"bbox": f"{s},{w},{n},{e}"})
        return [v for v in (vessel(f) for f in body.get("features") or []) if v]

    def track(self, mmsi: int, start: float, end: float) -> list[tuple]:
        """One ship's positions between two times (at most 366 days), oldest first, the interval
        widened so the whole range fits in one answer."""
        start = max(start, end - 366 * 86400)
        minutes = max(1, math.ceil((end - start) / 60 / TRACK_POINTS))
        params = {"from": _iso(start), "to": _iso(end), "interval": f"{minutes}m", "limit": TRACK_POINTS}
        return track_points(self._get(f"/v1/vessels/{int(mmsi):09d}/track", params))

    def credit(self) -> str:
        """The credit line to show with Open Waters ships: theirs as sent, else the general one."""
        lines = sorted(set(self.attribution.values()))
        return "; ".join(lines) if lines else CREDIT


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def calls_from_track(points: list[tuple], port_near, call_gap: float) -> list[dict]:
    """Port calls in a past track: stopped (under half a knot) within reach of a port starts a call,
    moving at 3 knots or more ends it. Same rule as the live collector (live.Ships.take)."""
    calls: list[dict] = []
    for t, lon, lat, sog, _h, _st in points:
        if not isinstance(sog, (int, float)):
            continue
        if sog < 0.5:
            port = port_near(lon, lat)
            if not port:
                continue
            key = (port.get("locode") or port.get("name") or "").upper()
            last = calls[-1] if calls else None
            if last and (last["port"].get("locode") or last["port"].get("name") or "").upper() == key and \
                    (last.get("left") is None or t - last["left"] < call_gap):
                last["left"], last["last"] = None, t
            else:
                calls.append({"port": {k: port.get(k) for k in ("name", "country", "locode")}, "arrived": t, "left": None, "last": t,
                              "via": "openwaters"})
        elif sog >= 3 and calls and calls[-1].get("left") is None:
            calls[-1]["left"] = t
    return calls
