"""Severe weather warnings now, from the weather services that issue them, for the map's
"Weather warnings now" layer.

- MetService (New Zealand): its public CAP feed (an RSS list of current watches and warnings, each
  a CAP 1.2 file with the area's outline). CC BY 4.0.
- Every other country whose weather service sends its warnings to the WMO's Severe Weather
  Information Centre: one JSON list of current warnings (severity, area name, expiry), each with a
  CAP 1.2 file holding the area's outline. Only warnings at or above the severity picked in
  Settings are read (severe by default: about a hundred at a time).

CAP (Common Alerting Protocol) is the shared format: what (event, headline, description,
instruction), how bad (severity Minor/Moderate/Severe/Extreme, urgency, certainty), when (onset,
expires) and where (areas as polygons or circles, "lat,lon" pairs).

Read every 15 minutes while the layer is on, in the background; each CAP file is read once and
kept while its warning is current. Nothing is saved to disk except the last answer (so the map
has something at once after a restart).
"""

from __future__ import annotations

import json
import math
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree as ET

from worldmodel_contract import local

UA = {"User-Agent": "worldmodel (personal research tool)"}
EVERY = 15 * 60             # seconds between readings while the layer is asked for
MAX_NEW = 150               # CAP files read at most per reading (the rest come next time)
GAP = 0.1                   # seconds between CAP files
METSERVICE_RSS = "https://alerts.metservice.com/cap/rss"
WMO_LIST = "https://severeweather.wmo.int/json/wmo_all.json"
WMO_CAP = "https://severeweather.wmo.int/v2/cap-alerts/"
CAP_NS = "urn:oasis:names:tc:emergency:cap:1.2"
SEVERITY = {"Minor": 1, "Moderate": 2, "Severe": 3, "Extreme": 4}
SEVERITY_COLOUR = {1: "#9bc53d", 2: "#f2c80f", 3: "#f08c00", 4: "#d6332a", 0: "#868e96"}
MIN_LEVEL = {"moderate": 2, "severe": 3, "extreme": 4}
NAMED_COLOUR = {"yellow": "#f2c80f", "orange": "#f08c00", "red": "#d6332a", "amber": "#f08c00", "green": "#9bc53d"}


def _when(text: str | None) -> float | None:
    t = (text or "").strip()
    if not t:
        return None
    try:
        d = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        try:
            d = datetime.strptime(t, "%Y-%m-%d %H:%M:%S")  # the WMO list: UTC without a zone
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def _ring(text: str) -> list[list[float]] | None:
    """A CAP polygon ("lat,lon lat,lon ...") as a closed GeoJSON ring of [lon, lat]."""
    pts = []
    for pair in (text or "").split():
        try:
            lat, lon = (float(v) for v in pair.split(",")[:2])
        except ValueError:
            continue
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            pts.append([round(lon, 4), round(lat, 4)])
    if len(pts) < 3:
        return None
    for i in range(1, len(pts)):  # keep a ring across 180° in one piece
        if pts[i][0] - pts[i - 1][0] > 180:
            pts[i][0] -= 360
        elif pts[i][0] - pts[i - 1][0] < -180:
            pts[i][0] += 360
    if pts[0] != pts[-1]:
        pts.append(list(pts[0]))
    return pts


def _circle(text: str) -> list[list[float]] | None:
    """A CAP circle ("lat,lon radius-km") as a 24-sided ring."""
    try:
        centre, r = text.split()
        lat, lon = (float(v) for v in centre.split(","))
        km = float(r)
    except ValueError:
        return None
    if km <= 0:
        return None
    ring = []
    for i in range(25):
        a = 2 * math.pi * i / 24
        dlat = km / 111.32 * math.cos(a)
        dlon = km / (111.32 * max(0.05, math.cos(math.radians(lat)))) * math.sin(a)
        ring.append([round(lon + dlon, 4), round(lat + dlat, 4)])
    return ring


def parse_cap(xml: str | bytes, source: str = "", url: str | None = None) -> dict | None:
    """One CAP 1.2 alert as a GeoJSON feature (all its areas' outlines as one MultiPolygon), or None
    when it is not an actual alert, has been cancelled, or has no outline."""
    root = ET.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    q = lambda tag: f"{{{CAP_NS}}}{tag}"  # noqa: E731
    if (root.findtext(q("status")) or "Actual") != "Actual" or root.findtext(q("msgType")) == "Cancel":
        return None
    infos = root.findall(q("info"))
    if not infos:
        return None
    info = next((i for i in infos if (i.findtext(q("language")) or "en").lower().startswith("en")), infos[0])
    polys, areas = [], []
    for area in info.findall(q("area")):
        areas.append((area.findtext(q("areaDesc")) or "").strip())
        for p in area.findall(q("polygon")):
            r = _ring(p.text or "")
            if r:
                polys.append([r])
        for c in area.findall(q("circle")):
            r = _circle(c.text or "")
            if r:
                polys.append([r])
    if not polys:
        return None
    params = {(p.findtext(q("valueName")) or ""): (p.findtext(q("value")) or "") for p in info.findall(q("parameter"))}
    sev_word = (info.findtext(q("severity")) or "").strip()
    sev = SEVERITY.get(sev_word, 0)
    colour = params.get("ColourCodeHex") or NAMED_COLOUR.get((params.get("ColourCode") or "").lower()) or SEVERITY_COLOUR[sev]
    expires = _when(info.findtext(q("expires")))
    onset = _when(info.findtext(q("onset"))) or _when(info.findtext(q("effective"))) or _when(root.findtext(q("sent")))
    props = {
        "id": (root.findtext(q("identifier")) or "").strip(), "source": source,
        "event": (info.findtext(q("event")) or "").strip(), "headline": (info.findtext(q("headline")) or "").strip(),
        "severity": sev_word or "Unknown", "level": sev, "colour": colour,
        "urgency": (info.findtext(q("urgency")) or "").strip(), "certainty": (info.findtext(q("certainty")) or "").strip(),
        "area": "; ".join(a for a in areas if a)[:400], "sender": (info.findtext(q("senderName")) or root.findtext(q("sender")) or "").strip(),
        "description": (info.findtext(q("description")) or "").strip()[:1200],
        "instruction": (info.findtext(q("instruction")) or "").strip()[:600],
        "onset": onset, "expires": expires, "url": (info.findtext(q("web")) or "").strip() or url,
    }
    if params.get("ColourCode"):
        props["colour_name"] = params["ColourCode"]
    geom = {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {"type": "MultiPolygon", "coordinates": polys}
    return {"type": "Feature", "geometry": geom, "properties": {k: v for k, v in props.items() if v not in (None, "")}}


def metservice_links(rss: str) -> list[tuple[str, str]]:
    """(id, CAP link) for each warning MetService lists now."""
    root = ET.fromstring(rss.encode("utf-8") if isinstance(rss, str) else rss)
    out = []
    for it in root.iter("item"):
        gid, link = (it.findtext("guid") or "").strip(), (it.findtext("link") or "").strip()
        if gid and link:
            out.append((f"nz:{gid}", link))
    return out


def wmo_links(body: dict, min_level: int, skip_prefixes: tuple[str, ...] = ()) -> list[tuple[str, str, float | None]]:
    """(id, CAP link, expires) for the WMO list's warnings at or above a severity (1-4)."""
    out = []
    for it in body.get("items") or []:
        path = it.get("capURL") or it.get("url") or ""
        try:
            s = int(it.get("s") or 0)
        except (TypeError, ValueError):
            s = 0
        if not path.endswith(".xml") or s < min_level or path.startswith(skip_prefixes):
            continue
        out.append((f"wmo:{it.get('id') or path}", WMO_CAP + path, _when(it.get("expires"))))
    return out


def bbox_of(geom: dict) -> tuple[float, float, float, float]:
    xs, ys = [], []
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    for poly in polys:
        for x, y in poly[0]:
            xs.append(x)
            ys.append(y)
    return min(xs), min(ys), max(xs), max(ys)


def overlaps(b: tuple[float, float, float, float], west: float, south: float, east: float, north: float) -> bool:
    if b[3] < south or b[1] > north:
        return False
    if east - west >= 360:
        return True
    for shift in (-360, 0, 360):  # the map's longitudes can run past ±180
        if b[2] + shift >= west and b[0] + shift <= east:
            return True
    return False


class Warnings:
    def __init__(self, folder: Path | None = None, fetch_text: Callable[[str], str] | None = None,
                 fetch_json: Callable[[str], dict] | None = None, gap: float = GAP) -> None:
        self.folder = folder
        self.lock = threading.Lock()
        self.caps: dict[str, dict | None] = {}      # id -> feature (None: no outline or not an alert)
        self.current: list[str] = []                 # ids listed at the last reading
        self.read_at = 0.0
        self.errors: dict[str, str] = {}
        self.thread: threading.Thread | None = None
        self.fetch_text = fetch_text
        self.fetch_json = fetch_json
        self.gap = gap
        self.loaded = False
        self.min_level = 3

    def _file(self) -> Path:
        return (self.folder or local.home() / "live" / "warnings") / "last.json"

    def _text(self, url: str) -> str:
        if self.fetch_text:
            return self.fetch_text(url)
        import httpx
        r = httpx.get(url, headers=UA, timeout=httpx.Timeout(25, connect=8), follow_redirects=True)
        r.raise_for_status()
        return r.text

    def _json(self, url: str) -> dict:
        if self.fetch_json:
            return self.fetch_json(url)
        import httpx
        r = httpx.get(url, headers=UA, timeout=httpx.Timeout(40, connect=8), follow_redirects=True)
        r.raise_for_status()
        return r.json()

    def _open(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        try:
            body = json.loads(self._file().read_text(encoding="utf-8"))
            feats = body.get("features") or []
        except (OSError, ValueError):
            return
        for f in feats:
            self.caps[f["properties"]["id_key"]] = f
        self.current = [f["properties"]["id_key"] for f in feats]
        self.read_at = float(body.get("at") or 0)

    def refresh(self) -> None:
        listed: list[tuple[str, str, float | None]] = []
        errors: dict[str, str] = {}
        try:
            listed += [(i, u, None) for i, u in metservice_links(self._text(METSERVICE_RSS))]
        except Exception as exc:  # noqa: BLE001 - shown on the layer
            errors["metservice"] = f"MetService did not answer ({type(exc).__name__})"
        try:
            listed += wmo_links(self._json(WMO_LIST), self.min_level, skip_prefixes=("nz-",))
        except Exception as exc:  # noqa: BLE001
            errors["wmo"] = f"The WMO warnings list did not answer ({type(exc).__name__})"
        now = time.time()
        new = 0
        for key, url, expires in listed:
            if key in self.caps or (expires and expires < now):
                continue
            if new >= MAX_NEW:
                break
            new += 1
            try:
                f = parse_cap(self._text(url), "MetService" if key.startswith("nz:") else "WMO Severe Weather Information Centre", url)
            except Exception:  # noqa: BLE001 - a bad file is skipped
                f = None
            if f:
                f["properties"]["id_key"] = key
            with self.lock:
                self.caps[key] = f
            if self.gap:
                time.sleep(self.gap)
        with self.lock:
            if listed or not errors:
                self.current = [k for k, _, _ in listed]
                keep = set(self.current)
                self.caps = {k: v for k, v in self.caps.items() if k in keep}
            self.errors = errors
            self.read_at = now
            feats = self._live(now)
        try:
            p = self._file()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"at": now, "features": feats}, separators=(",", ":")), encoding="utf-8")
        except OSError:
            pass

    def _live(self, now: float) -> list[dict]:
        return [f for k in self.current if (f := self.caps.get(k)) and not (f["properties"].get("expires") and f["properties"]["expires"] < now)
                and (k.startswith("nz:") or f["properties"].get("level", 0) >= self.min_level)]

    def ensure(self, min_level: int) -> bool:
        with self.lock:
            self._open()
            if min_level != self.min_level:
                self.min_level = min_level
                self.read_at = 0.0
            if self.thread and self.thread.is_alive():
                return True
            if time.time() - self.read_at < EVERY:
                return False
            self.thread = threading.Thread(target=self.refresh, name="weather-warnings", daemon=True)
            self.thread.start()
            return True

    def get(self, west: float, south: float, east: float, north: float, on: bool = True, min_level: int = 3) -> dict:
        """Warnings whose area reaches into the view, worst on top."""
        if not on:
            return {"type": "FeatureCollection", "features": [], "error": "Weather warnings are switched off in Settings > Climate."}
        updating = self.ensure(min_level)
        now = time.time()
        with self.lock:
            feats = [f for f in self._live(now) if overlaps(bbox_of(f["geometry"]), west, south, east, north)]
            errors = dict(self.errors)
            at = self.read_at
        feats.sort(key=lambda f: f["properties"].get("level", 0))
        out: dict = {"type": "FeatureCollection", "features": feats, "count": len(feats),
                     "read": time.strftime("%Y-%m-%d %H:%M", time.localtime(at)) if at else None}
        if updating:
            out["updating"] = True
            out["retry_in"] = 20
        if errors:
            out["note"] = "; ".join(errors.values())
        return out


WARNINGS = Warnings()
