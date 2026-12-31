"""Big events: an earthquake, cyclone, flood, fire or eruption gathered into one screen, then checked
again on a slowing timetable, with every check kept.

How an event starts (Settings > Big events):
  sources   a USGS quake of magnitude 6 or more anywhere, 5 or more within 1,500 km of New Zealand or
            Australia, or any PAGER alert of yellow or worse; a GeoNet quake of 5 or more; a GDACS orange
            or red alert (cyclones, floods, volcanoes, fires, droughts and quakes). Looked for every 15
            minutes while the app runs.
  news      a news item with event words (earthquake, quake, flood, cyclone, eruption, wildfire ...) and a
            country is offered as "Open as event": the official record is looked for within 2 days and
            300 km; with none yet, the event waits for the record and is filled in on a later check.
  you       a quake or disaster clicked on the map, or an older event from the list.
  first run the events of the last 14 days that meet the rules are picked up and checked once, so the list
            has something in it from the start.

Each check (hourly for the first day, every 6 hours to day 7, daily to day 30, then closed but kept):
  official  USGS: magnitude, depth, felt reports, ShakeMap shaking lines, PAGER people in each level of
            shaking, chances of deaths and cost, aftershock forecast, aftershocks so far. GeoNet felt reports
            for New Zealand quakes. GDACS alert and words. Copernicus EMS activations nearby.
  news      the app's own news (feeds, Wikipedia, ReliefWeb, GDELT) matched by words, country and days.
  pictures  the clearest Sentinel-2 picture before and the newest after, plus radar and NASA's daily
            pictures (as in Satellite > Disasters and events); each new pair saved as small JPEGs.
  analysis  what is inside the area (people, farming, places), past events near it (NOAA), the cost
            against the country's GDP, and plain "so what" lines worked out from these.

Saved under <data folder>/events/<event>/: event.json (the latest), checks/<time>.json (every check),
pics/*.jpg and report.html. Nothing is deleted by the app.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import math
import re
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from worldmodel_contract import local
from worldmodel_contract.geo import km as km_between

log = logging.getLogger(__name__)

UA = {"User-Agent": "worldmodel (personal research tool)"}
USGS_QUERY = "https://earthquake.usgs.gov/fdsnws/event/1/query"
USGS_PAGE = "https://earthquake.usgs.gov/earthquakes/eventpage/{id}"
GEONET_QUAKES = "https://api.geonet.org.nz/quake"
GEONET_ONE = "https://api.geonet.org.nz/quake/{id}"
GEONET_FELT = "https://api.geonet.org.nz/intensity"
GEONET_PAGE = "https://www.geonet.org.nz/earthquake/{id}"
GEONET_HEADERS = {**UA, "Accept": "application/vnd.geo+json;version=2"}
LINKS = {  # places that publish more for big events, without a list a program can read
    "aria": ("NASA ARIA damage proxy maps", "https://aria.jpl.nasa.gov/products/index.html"),
    "nasa": ("NASA Disasters maps", "https://disasters.nasa.gov/"),
    "comet": ("COMET ground movement (LiCSAR)", "https://comet.nerc.ac.uk/earthquakes/COMET_EIDP.html"),
    "reliefweb": ("ReliefWeb disasters", "https://reliefweb.int/disasters"),
}

KINDS = {"EQ": "Earthquake", "TC": "Cyclone", "FL": "Flood", "WF": "Wildfire", "VO": "Volcano", "TS": "Tsunami",
         "DR": "Drought", "OT": "Other"}
WORDS = {
    "EQ": r"\b(earthquakes?|quakes?|tremors?|aftershocks?|magnitude[- ]\d)",
    "TS": r"\btsunamis?\b",
    "TC": r"\b(cyclones?|typhoons?|hurricanes?|tropical storms?)\b",
    "FL": r"\b(floods?|flooding|flash[- ]floods?|landslides?|mudslides?)\b",
    "WF": r"\b(wildfires?|bushfires?|forest fires?)\b",
    "VO": r"\b(volcano(es)?|volcanic|eruptions?|erupts?|erupted|ash cloud)\b",
    "OT": r"\b(explosions?|blasts?|dam (collapse|failure|burst)|chemical (spill|leak))\b",
}
WORD_RE = {k: re.compile(v, re.I) for k, v in WORDS.items()}
NOT_EVENT = re.compile(r"\b(political|market|stock|price|poll|election|football|cricket|rugby|film|movie|album|metaphor)\w*\b", re.I)
ALERTS = ["green", "yellow", "orange", "red"]
MMI_WORDS = {1: "not felt", 2: "weak", 3: "weak", 4: "light", 5: "moderate", 6: "strong", 7: "very strong", 8: "severe",
             9: "violent", 10: "extreme"}
ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX", 10: "X"}
# points round New Zealand and Australia: "near" is within bigevents_near_km of any of them
NEAR_POINTS = [(-36.8, 174.8), (-41.3, 174.8), (-43.5, 172.6), (-45.9, 170.5), (-39.5, 176.9), (-29.3, -177.9),
               (-33.9, 151.2), (-37.8, 145.0), (-27.5, 153.0), (-31.95, 115.9), (-34.9, 138.6), (-12.5, 130.8),
               (-19.3, 146.8), (-42.9, 147.3), (-23.7, 133.9), (-20.3, 118.6)]
SAME_KM = {"EQ": 200, "TC": 800, "FL": 400, "WF": 150, "VO": 60, "TS": 500, "DR": 800, "OT": 100}
SAME_DAYS = {"EQ": 1.5, "TC": 7, "FL": 7, "WF": 10, "VO": 10, "TS": 2, "DR": 60, "OT": 2}
CLOSE_DAYS = 30
OLD_DAYS = 7          # back-filled events older than this get one check and are closed
DISCOVER_EVERY = 900  # seconds between looks for new events
MOST_PER_RUN = 6      # checks per timer run, so one run never takes long

Get = Callable[..., object]
Rows = Callable[..., list[dict]]

_lock = threading.RLock()
_working: dict[str, str] = {}


# ============================================================================= plumbing
def _http_get(url: str, params: dict | None = None, headers: dict | None = None, timeout: float = 40):
    import httpx

    return httpx.get(url, params=params, headers=headers or UA, timeout=httpx.Timeout(timeout, connect=10), follow_redirects=True)


def _json(get: Get, url: str, params: dict | None = None, headers: dict | None = None):
    r = get(url, params, headers) if headers else get(url, params)
    code = getattr(r, "status_code", 0)
    if code == 204:
        return None
    if code != 200:
        raise RuntimeError(f"{url.split('/')[2]} answered {code}")
    return r.json()


def root() -> Path:
    d = local.home() / "events"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _now() -> datetime:
    return datetime.now(UTC)


def _ts(s) -> datetime | None:
    if s is None or s == "":
        return None
    if isinstance(s, (int, float)):
        return datetime.fromtimestamp(s / 1000, UTC)
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _iso(d: datetime | None) -> str | None:
    return d.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z") if d else None


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:40] or "event"


ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]{1,60}$")


def valid_id(eid: str) -> bool:
    return bool(ID_RE.match(eid or ""))


def near_home(lon: float, lat: float, km: float) -> bool:
    return any(km_between(lat, lon, a, b) <= km for a, b in NEAR_POINTS)


def settings_of(s: dict | None = None) -> dict:
    s = s if s is not None else local.load_settings()
    return {"on": bool(s.get("bigevents_on", True)), "quake_min": float(s.get("bigevents_quake_min", 6.0)),
            "near_min": float(s.get("bigevents_quake_near_min", 5.0)), "near_km": float(s.get("bigevents_near_km", 1500)),
            "pager": str(s.get("bigevents_pager", "yellow")), "gdacs": str(s.get("bigevents_gdacs", "orange")),
            "geonet_min": float(s.get("bigevents_geonet_min", 5.0)), "backfill_days": int(s.get("bigevents_backfill_days", 14)),
            "keep_days": int(s.get("bigevents_keep_days", CLOSE_DAYS)), "pictures": bool(s.get("bigevents_pictures", True)),
            "news_search": bool(s.get("bigevents_news_search", True)), "guess_place": bool(s.get("bigevents_guess_place", True))}


# ============================================================================= where: countries
def country_of(lon: float | None, lat: float | None) -> str | None:
    """The country a point is in, or the nearest within 300 km (for quakes at sea)."""
    if lon is None or lat is None:
        return None
    try:
        from worldmodel_api import hazards

        got = hazards.country_of(lon, lat)
        if got:
            return got
        tree = hazards._shapes.get("tree")
        if tree:
            from shapely.geometry import Point

            i = tree.nearest(Point(lon, lat))
            poly = hazards._shapes["polys"][i]
            p = poly.exterior.interpolate(poly.exterior.project(Point(lon, lat))) if poly.geom_type == "Polygon" else None
            if p is None:
                from shapely.ops import nearest_points

                p = nearest_points(poly, Point(lon, lat))[0]
            if km_between(lat, lon, p.y, p.x) <= 300:
                return hazards._shapes["ids"][i]
    except Exception as exc:  # noqa: BLE001 - no shapes: no country
        log.info("bigevents: country: %s", exc)
    return None


# ============================================================================= what kind of event a text is about
def kind_of_text(text: str) -> str | None:
    """The kind of event a headline is about, or None when it has no event words (or reads as a figure of speech)."""
    if not text or NOT_EVENT.search(text) and not re.search(r"\b(dead|killed|injured|missing|evacuat|rescue)", text, re.I):
        return None
    for k in ("TS", "EQ", "VO", "TC", "WF", "FL", "OT"):
        if WORD_RE[k].search(text):
            return k
    return None


# ============================================================================= finding events at the sources
def parse_usgs(body: dict) -> list[dict]:
    """USGS FDSN or feed GeoJSON -> candidate events."""
    out = []
    for f in (body or {}).get("features") or []:
        p = f.get("properties") or {}
        c = (f.get("geometry") or {}).get("coordinates") or []
        if p.get("mag") is None or p.get("time") is None or len(c) < 2 or p.get("type", "earthquake") != "earthquake":
            continue
        t = _ts(p["time"])
        place = p.get("place") or "Earthquake"
        out.append({"kind": "EQ", "name": place, "lon": float(c[0]), "lat": float(c[1]), "time": _iso(t),
                    "size": {"mag": round(float(p["mag"]), 1), "depth_km": round(float(c[2]), 1) if len(c) > 2 and c[2] is not None else None,
                             "alert": p.get("alert"), "tsunami": bool(p.get("tsunami"))},
                    "sources": {"usgs": f.get("id")}, "page": p.get("url") or USGS_PAGE.format(id=f.get("id"))})
    return out


def parse_geonet(body: dict) -> list[dict]:
    out = []
    for f in (body or {}).get("features") or []:
        p = f.get("properties") or {}
        c = (f.get("geometry") or {}).get("coordinates") or []
        if p.get("magnitude") is None or len(c) < 2 or p.get("quality") == "deleted":
            continue
        out.append({"kind": "EQ", "name": p.get("locality") or "New Zealand", "lon": float(c[0]), "lat": float(c[1]),
                    "time": _iso(_ts(p.get("time"))),
                    "size": {"mag": round(float(p["magnitude"]), 1), "depth_km": round(float(p.get("depth") or 0), 1), "mmi": p.get("mmi")},
                    "sources": {"geonet": p.get("publicID")}, "page": GEONET_PAGE.format(id=p.get("publicID"))})
    return out


def from_gdacs(rows: list[dict]) -> list[dict]:
    out = []
    for g in rows or []:
        if g.get("lon") is None or g.get("lat") is None:
            continue
        kind = g.get("kind") if g.get("kind") in KINDS else "OT"
        out.append({"kind": kind, "name": g.get("name") or KINDS[kind], "lon": float(g["lon"]), "lat": float(g["lat"]),
                    "time": _iso(_ts(g.get("when"))), "size": {"gdacs": g.get("alert"), "severity": g.get("severity")},
                    "sources": {"gdacs": str(g.get("id"))}, "page": g.get("page"), "country": g.get("iso3")})
    return out


def passes(c: dict, cfg: dict) -> bool:
    """Whether a candidate meets the rules for opening an event on its own."""
    s = c.get("size") or {}
    if "usgs" in c["sources"]:
        mag = s.get("mag") or 0
        alert = s.get("alert")
        if alert and alert in ALERTS and cfg["pager"] in ALERTS and ALERTS.index(alert) >= ALERTS.index(cfg["pager"]):
            return True
        return mag >= cfg["quake_min"] or (mag >= cfg["near_min"] and near_home(c["lon"], c["lat"], cfg["near_km"]))
    if "geonet" in c["sources"]:
        return (s.get("mag") or 0) >= cfg["geonet_min"]
    if "gdacs" in c["sources"]:
        a = s.get("gdacs")
        return a in ALERTS and ALERTS.index(a) >= ALERTS.index(cfg["gdacs"] if cfg["gdacs"] in ALERTS else "orange")
    return False


def discover(days: float = 1, cfg: dict | None = None, get: Get | None = None) -> tuple[list[dict], list[str]]:
    """New candidates from USGS, GeoNet and GDACS over the last days, that pass the rules."""
    cfg = cfg or settings_of()
    get = get or _http_get
    since = _now() - timedelta(days=days)
    found, notes = [], []
    try:
        body = _json(get, USGS_QUERY, {"format": "geojson", "starttime": since.strftime("%Y-%m-%dT%H:%M:%S"),
                                       "minmagnitude": min(cfg["near_min"], cfg["quake_min"], 5.0), "orderby": "time"})
        found += parse_usgs(body)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"USGS could not be read ({exc}).")
    try:
        body = _json(get, GEONET_QUAKES, {"MMI": 3}, GEONET_HEADERS)
        found += [c for c in parse_geonet(body) if (_ts(c["time"]) or since) >= since]
    except Exception as exc:  # noqa: BLE001
        notes.append(f"GeoNet could not be read ({exc}).")
    try:
        from worldmodel_api import disasters

        gd = disasters.gdacs_recent(max(2, int(math.ceil(days)) + 1), get=(lambda u, p: get(u, p)) if get is not _http_get else None)
        found += [c for c in from_gdacs(gd.get("rows") or []) if (_ts(c["time"]) or since) >= since - timedelta(days=2)]
    except Exception as exc:  # noqa: BLE001
        notes.append(f"GDACS could not be read ({exc}).")
    return [c for c in found if passes(c, cfg)], notes


# ============================================================================= the store
def _dir(eid: str) -> Path:
    if not valid_id(eid):
        raise KeyError(eid)
    return root() / eid


def _index_path() -> Path:
    return root() / "index.json"


def index() -> list[dict]:
    """Every event's summary, newest first (rebuilt from the folders when the index is missing)."""
    with _lock:
        got = _read(_index_path(), None)
        if not isinstance(got, list):
            got = []
            for d in root().iterdir():
                ev = _read(d / "event.json", None) if d.is_dir() else None
                if isinstance(ev, dict) and ev.get("id"):
                    got.append(summary(ev))
            local.save_json(_index_path(), got, indent=1)
        return sorted(got, key=lambda r: r.get("time") or r.get("opened") or "", reverse=True)


def _save_index(rows: list[dict]) -> None:
    local.save_json(_index_path(), rows, indent=1)


def summary(ev: dict) -> dict:
    now = ev.get("now") or {}
    off = now.get("official") or {}
    return {k: ev.get(k) for k in ("id", "kind", "name", "country", "lon", "lat", "time", "status", "opened", "opened_by",
                                   "last_check", "next_check", "seen", "new", "checks", "page", "size", "folder_mb")} | {
        "deaths_likely": (off.get("pager") or {}).get("deaths_likely"), "alert": off.get("alert") or (ev.get("size") or {}).get("gdacs"),
        "news": len(now.get("news") or []), "pictures": len(now.get("saved_pics") or []), "kind_name": KINDS.get(ev.get("kind"), "Event")}


def get_event(eid: str) -> dict:
    ev = _read(_dir(eid) / "event.json", None)
    if not isinstance(ev, dict):
        raise KeyError(eid)
    return ev


def _put(ev: dict) -> None:
    with _lock:
        d = _dir(ev["id"])
        try:
            ev["folder_mb"] = round(sum(p.stat().st_size for p in d.rglob("*") if p.is_file()) / 1e6, 1)
        except OSError:
            pass
        local.save_json(d / "event.json", ev, indent=1)
        rows = [r for r in index() if r.get("id") != ev["id"]] + [summary(ev)]
        _save_index(rows)


def _same(ev: dict, c: dict) -> bool:
    if ev.get("kind") != c.get("kind") and {ev.get("kind"), c.get("kind")} != {"EQ", "TS"}:
        return False
    for k, v in (c.get("sources") or {}).items():
        if v and (ev.get("sources") or {}).get(k) == v:
            return True
    if ev.get("lon") is None or c.get("lon") is None:
        return False
    t1, t2 = _ts(ev.get("time")), _ts(c.get("time"))
    if not t1 or not t2 or abs((t1 - t2).total_seconds()) > SAME_DAYS.get(c["kind"], 2) * 86400:
        return False
    if c["kind"] == "EQ" and ev.get("size", {}).get("mag") and c.get("size", {}).get("mag") \
            and abs(ev["size"]["mag"] - c["size"]["mag"]) > 0.8:
        return False  # a big aftershock is part of the same event only when close in size
    return km_between(ev["lat"], ev["lon"], c["lat"], c["lon"]) <= SAME_KM.get(c["kind"], 300)


def find_same(c: dict) -> dict | None:
    for r in index():
        try:
            ev = get_event(r["id"])
        except KeyError:
            continue
        if _same(ev, c):
            return ev
    return None


def _title(c: dict) -> str:
    s = c.get("size") or {}
    kind = KINDS.get(c["kind"], "Event")
    if c["kind"] == "EQ" and s.get("mag"):
        return f"M{s['mag']:.1f} earthquake, {c.get('name') or ''}".strip(", ")
    return c.get("name") if (c.get("name") or "").lower().startswith(kind.lower()) else f"{kind}: {c.get('name') or ''}".strip(": ")


def open_event(c: dict, by: str, now: datetime | None = None) -> tuple[dict, bool]:
    """The event for a candidate: the one already kept (its sources joined), or a new one. (event, is_new)."""
    now = now or _now()
    with _lock:
        ev = find_same(c)
        if ev:
            changed = False
            for k, v in (c.get("sources") or {}).items():
                if v and not ev["sources"].get(k):
                    ev["sources"][k] = v
                    changed = True
            if c.get("lon") is not None and ev.get("lon") is None:
                ev.update(lon=c["lon"], lat=c["lat"], time=c.get("time") or ev.get("time"), status="open")
                changed = True
            if "usgs" in (c.get("sources") or {}) and c.get("size"):  # USGS's size wins (GeoNet's local magnitude differs)
                ev["size"] = {**ev.get("size", {}), **{k: v for k, v in c["size"].items() if v is not None}}
                ev["name"] = ev.get("name") or c.get("name")
                changed = True
            if c.get("news_key") and c["news_key"] not in ev.get("news_keys", []):
                ev.setdefault("news_keys", []).append(c["news_key"])
                changed = True
            if changed:
                _put(ev)
            return ev, False
        day = (c.get("time") or _iso(now))[:10]
        base = f"{day}-{slug(c.get('name') or KINDS.get(c['kind'], 'event'))}"
        eid, n = base, 2
        while (root() / eid).exists():
            eid, n = f"{base}-{n}", n + 1
        ev = {"id": eid, "kind": c["kind"], "name": _title(c), "place": c.get("name"), "lon": c.get("lon"), "lat": c.get("lat"),
              "time": c.get("time"), "country": c.get("country") or country_of(c.get("lon"), c.get("lat")),
              "size": c.get("size") or {}, "sources": dict(c.get("sources") or {}), "page": c.get("page"),
              "status": "open" if c.get("lon") is not None else "waiting", "opened": _iso(now), "opened_by": by,
              "last_check": None, "next_check": _iso(now), "seen": None, "new": 0, "checks": 0,
              "news_keys": [c["news_key"]] if c.get("news_key") else [], "words": c.get("words")}
        (root() / eid / "checks").mkdir(parents=True, exist_ok=True)
        _put(ev)
        return ev, True


# ============================================================================= official detail
def _pager_bins(b: dict | None) -> list[dict]:
    out = []
    for x in (b or {}).get("bins") or []:
        out.append({"min": float(x.get("min") or 0), "max": float(x.get("max") or 0), "p": round(float(x.get("probability") or 0), 4),
                    "colour": x.get("color")})
    return out


def _likely(bins: list[dict]) -> dict | None:
    if not bins:
        return None
    b = max(bins, key=lambda x: x["p"])
    return {"min": b["min"], "max": b["max"], "p": b["p"]}


def parse_pager(alerts: dict | None, exposures: dict | None) -> dict:
    out: dict = {}
    if alerts:
        fat, eco = alerts.get("fatality") or {}, alerts.get("economic") or {}
        out["deaths"] = _pager_bins(fat)
        out["cost_musd"] = _pager_bins(eco)  # PAGER's economic bins are millions of US dollars
        out["deaths_alert"], out["cost_alert"] = fat.get("level"), eco.get("level")
        out["deaths_likely"] = _likely(out["deaths"])
        out["cost_likely"] = _likely(out["cost_musd"])
    if exposures:
        pe = exposures.get("population_exposure") or {}
        rows = []
        for mmi, n in zip(pe.get("mmi") or [], pe.get("aggregated_exposure") or []):
            if int(mmi) >= 4 and n:
                rows.append({"mmi": int(mmi), "roman": ROMAN.get(int(mmi), str(mmi)), "words": MMI_WORDS.get(int(mmi), ""), "people": int(n)})
        out["exposure"] = sorted(rows, key=lambda r: -r["mmi"])
        out["by_country"] = [{"iso2": c.get("country_code"), "strong": int(sum((c.get("exposure") or [])[5:]))}
                             for c in pe.get("country_exposures") or [] if sum((c.get("exposure") or [])[5:])]
    return out


def parse_oaf(fc: dict | None) -> dict | None:
    """USGS aftershock forecast: per window (day, week, month, year), chance of one or more of each size."""
    if not fc:
        return None
    rows = []
    for w in fc.get("forecast") or []:
        bins = {float(b["magnitude"]): b for b in w.get("bins") or [] if b.get("magnitude") is not None}
        rows.append({"window": w.get("label"), "start": _iso(_ts(w.get("timeStart"))), "end": _iso(_ts(w.get("timeEnd"))),
                     "chances": [{"mag": m, "p": round(float(b.get("probability") or 0), 4), "median": b.get("median"),
                                  "low": b.get("p95minimum"), "high": b.get("p95maximum")} for m, b in sorted(bins.items())]})
    return {"made": _iso(_ts(fc.get("creationTime"))), "next": _iso(_ts(fc.get("nextForecastTime"))), "windows": rows,
            "seen": [{"mag": o.get("magnitude"), "count": o.get("count")} for o in fc.get("observations") or []]}


def _simplify(gj: dict | None, step: int = 3) -> dict | None:
    """ShakeMap's shaking lines, thinned so the saved copy stays small."""
    if not gj:
        return None
    feats = []
    for f in gj.get("features") or []:
        g = f.get("geometry") or {}
        lines = g.get("coordinates") or []
        if g.get("type") == "LineString":
            lines = [lines]
        thin = []
        for ln in lines:
            pts = [[round(p[0], 3), round(p[1], 3)] for p in ln[::step]]
            if len(ln) > 1 and ln[-1] != ln[::step][-1]:
                pts.append([round(ln[-1][0], 3), round(ln[-1][1], 3)])
            if len(pts) > 1:
                thin.append(pts)
        if thin:
            p = f.get("properties") or {}
            feats.append({"type": "Feature", "properties": {"mmi": p.get("value"), "colour": p.get("color")},
                          "geometry": {"type": "MultiLineString", "coordinates": thin}})
    return {"type": "FeatureCollection", "features": feats}


def usgs_detail(uid: str, get: Get | None = None) -> dict:
    """One USGS event with its products read: PAGER, ShakeMap lines, aftershock forecast, felt reports."""
    get = get or _http_get
    body = _json(get, USGS_QUERY, {"format": "geojson", "eventid": uid})
    p = body.get("properties") or {}
    c = (body.get("geometry") or {}).get("coordinates") or [None, None, None]
    prods = p.get("products") or {}
    out = {"source": "usgs", "id": uid, "mag": p.get("mag"), "mag_type": p.get("magType"), "depth_km": c[2], "lon": c[0], "lat": c[1],
           "time": _iso(_ts(p.get("time"))), "place": p.get("place"), "title": p.get("title"), "alert": p.get("alert"),
           "felt": p.get("felt"), "felt_mmi": p.get("cdi"), "mmi": p.get("mmi"), "tsunami": bool(p.get("tsunami")),
           "status": p.get("status"), "page": p.get("url") or USGS_PAGE.format(id=uid), "notes": []}

    def content(kind: str, *names: str):
        for prod in prods.get(kind) or []:
            cs = prod.get("contents") or {}
            for n in names:
                if n in cs and cs[n].get("url"):
                    try:
                        return _json(get, cs[n]["url"])
                    except Exception as exc:  # noqa: BLE001
                        out["notes"].append(f"USGS {kind} could not be read ({exc}).")
                        return None
        return None

    if prods.get("losspager"):
        out["pager"] = parse_pager(content("losspager", "json/alerts.json", "alerts.json"),
                                   content("losspager", "json/exposures.json", "exposures.json"))
        hist = content("losspager", "json/historical_earthquakes.json")
        if isinstance(hist, list):
            out["pager"]["past"] = [{"time": h.get("Time"), "mag": h.get("Magnitude"), "deaths": h.get("TotalDeaths"),
                                     "km": round(h.get("Distance") or 0), "mmi": h.get("MaxMMI"), "country": h.get("CountryCode")}
                                    for h in hist[:6]]
    if prods.get("shakemap"):
        out["shaking"] = _simplify(content("shakemap", "download/cont_mmi.json"))
        sp = (prods["shakemap"][0].get("properties") or {})
        out["max_mmi"] = float(sp["maxmmi"]) if sp.get("maxmmi") else None
    if prods.get("oaf"):
        out["aftershock_forecast"] = parse_oaf(content("oaf", "forecast.json"))
    if prods.get("dyfi"):
        dp = prods["dyfi"][0].get("properties") or {}
        out["felt"] = int(dp.get("num-responses") or dp.get("numResp") or out.get("felt") or 0) or out.get("felt")
    if prods.get("ground-failure"):
        out["ground_failure"] = True
    if prods.get("finite-fault"):
        out["finite_fault"] = True
    return out


def aftershocks(lon: float, lat: float, since: str, mag: float, get: Get | None = None, main: str | None = None) -> list[dict]:
    """Quakes of 4 or more round the main shock since it (USGS), leaving out the main shock itself."""
    from worldmodel_api.event_models import radius_km

    get = get or _http_get
    body = _json(get, USGS_QUERY, {"format": "geojson", "latitude": lat, "longitude": lon, "maxradiuskm": round(radius_km(mag)),
                                   "starttime": since[:19], "minmagnitude": 4, "orderby": "time"})
    rows = parse_usgs(body or {})
    t0 = _ts(since)
    return [{"id": r["sources"]["usgs"], "time": r["time"], "mag": r["size"]["mag"], "lon": r["lon"], "lat": r["lat"]}
            for r in rows if r["sources"].get("usgs") != main and not (t0 and _ts(r["time"]) and abs((_ts(r["time"]) - t0).total_seconds()) < 2)][:300]


def geonet_detail(gid: str, get: Get | None = None) -> dict:
    get = get or _http_get
    body = _json(get, GEONET_ONE.format(id=gid), None, GEONET_HEADERS)
    feats = (body or {}).get("features") or []
    p = (feats[0].get("properties") if feats else {}) or {}
    out = {"source": "geonet", "id": gid, "mag": p.get("magnitude"), "depth_km": p.get("depth"), "mmi": p.get("mmi"),
           "place": p.get("locality"), "time": p.get("time"), "page": GEONET_PAGE.format(id=gid)}
    try:
        felt = _json(get, GEONET_FELT, {"type": "reported", "publicID": gid}, GEONET_HEADERS)
        out["felt"] = sum(int((f.get("properties") or {}).get("count") or 0) for f in (felt or {}).get("features") or [])
    except Exception as exc:  # noqa: BLE001
        out["felt_note"] = f"GeoNet felt reports could not be read ({exc})."
    return out


def find_usgs(lon: float | None, lat: float | None, day: str, countries: list[str] | None = None, get: Get | None = None,
              km: float = 300) -> dict | None:
    """The biggest USGS quake (4.5+) within 2 days of a day, near a point or in one of the countries."""
    get = get or _http_get
    d0 = _ts(day[:10] + "T00:00:00Z")
    params = {"format": "geojson", "starttime": (d0 - timedelta(days=2)).strftime("%Y-%m-%d"),
              "endtime": (d0 + timedelta(days=1)).strftime("%Y-%m-%dT23:59:59"), "minmagnitude": 4.5, "orderby": "magnitude"}
    if lon is not None and lat is not None:
        params.update(latitude=lat, longitude=lon, maxradiuskm=km)
    got = parse_usgs(_json(get, USGS_QUERY, params) or {})
    if lon is None and countries:
        got = [g for g in got if country_of(g["lon"], g["lat"]) in countries
               or any(n.lower() in (g["name"] or "").lower() for n in countries)]
    return max(got, key=lambda g: g["size"]["mag"]) if got else None


# ============================================================================= news
def _news_items() -> list[dict]:
    try:
        from worldmodel_api import news

        return news.items()
    except Exception:  # noqa: BLE001
        return []


def place_words(ev: dict) -> list[str]:
    """Words of the place that a headline might use (Sichuan, Kangding...), from the event's name."""
    text = f"{ev.get('place') or ''} {ev.get('name') or ''}"
    text = re.sub(r"\b\d+\s*km\s+[NSEW]{1,3}\s+of\b", " ", text)
    words = [w for w in re.findall(r"[A-Z][a-zA-Z'-]{3,}", text) if w.lower() not in
             {"earthquake", "cyclone", "flood", "wildfire", "volcano", "tsunami", "drought", "region", "islands", "island",
              "north", "south", "east", "west", "central", "northern", "southern", "eastern", "western", "coast", "near",
              "other", "tropical", "storm", "event", "alert", "republic"}]
    return list(dict.fromkeys(words))[:6]


GDELT_DOC = "https://api.gdeltproject.org/api/v2/doc/doc"
GNEWS_RSS = "https://news.google.com/rss/search"
SEARCH_WORDS = {"EQ": ["earthquake", "quake"], "TS": ["tsunami"], "TC": ["cyclone", "typhoon", "hurricane"],
                "FL": ["flood", "flooding", "landslide"], "WF": ["wildfire", "bushfire", "fire"], "VO": ["eruption", "volcano"],
                "DR": ["drought"], "OT": []}
SEARCH_EVERY = timedelta(hours=6)  # the event's own news search, at most this often
SEARCH_DAYS = 14                   # and only while the event is this young
NEAR_DAYS = 3                      # general news naming only the country must be this close to the event
GDELT_GAP = 5.5                    # seconds between GDELT requests, as GDELT asks
_last_gdelt = [0.0]


def _country_words(ev: dict) -> set[str]:
    """The words of the country in the event's name ("..., China" -> china), to tell them from the place's own words."""
    name = str(ev.get("place") or ev.get("name") or "")
    tail = name.rsplit(",", 1)[1] if "," in name else ""
    return {w.lower() for w in re.findall(r"[A-Za-z'-]{3,}", tail)}


def _search_terms(ev: dict) -> tuple[list[str], list[str]]:
    """(kind words, place words) for the event's own news search: the place's own names first, else the country."""
    kinds = SEARCH_WORDS.get(ev.get("kind") or "OT") or []
    words = place_words(ev)
    cw = _country_words(ev)
    own = [w for w in words if w.lower() not in cw]
    return kinds, (own or words)[:3]


def _gdelt_search(ev: dict, get: Get, now: datetime) -> list[dict]:
    """GDELT's article list: news in 65 languages, searched in English through GDELT's translations."""
    kinds, places = _search_terms(ev)
    if not kinds or not places:
        return []
    t = _ts(ev.get("time")) or now
    quoted = [f'"{p}"' if " " in p else p for p in places]
    k = kinds[0] if len(kinds) == 1 else "(" + " OR ".join(kinds) + ")"
    q = f"{k} " + (quoted[0] if len(quoted) == 1 else "(" + " OR ".join(quoted) + ")")
    wait = GDELT_GAP - (time.time() - _last_gdelt[0])
    if wait > 0:
        time.sleep(wait)
    _last_gdelt[0] = time.time()
    body = _json(get, GDELT_DOC, {"query": q, "mode": "artlist", "format": "json", "maxrecords": 75, "sort": "datedesc",
                                  "startdatetime": (t - timedelta(hours=2)).strftime("%Y%m%d%H%M%S"),
                                  "enddatetime": min(now, t + timedelta(days=SEARCH_DAYS + 1)).strftime("%Y%m%d%H%M%S")})
    out = []
    for a in (body or {}).get("articles") or []:
        url, title = a.get("url"), (a.get("title") or "").strip()
        if not url or not title:
            continue
        seen = str(a.get("seendate") or "")
        when = f"{seen[0:4]}-{seen[4:6]}-{seen[6:8]}T{seen[9:11]}:{seen[11:13]}:00Z" if len(seen) >= 13 else None
        lang = a.get("language") or None
        out.append({"key": "search:" + hashlib.sha1(url.encode()).hexdigest()[:16], "source": "gdelt_search",
                    "outlet": a.get("domain"), "date": (when or _iso(now))[:10], "time": when, "headline": title, "url": url,
                    "image": a.get("socialimage") or None, "topic": None, "lang": None if lang in (None, "English") else lang,
                    "from_country": a.get("sourcecountry") or None})
    return out


def _gnews_search(ev: dict, get: Get, now: datetime) -> list[dict]:
    """Google News search (RSS, no key): regional English-language outlets the app's own feeds do not carry."""
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime

    kinds, places = _search_terms(ev)
    if not kinds or not places:
        return []
    q = f"({' OR '.join(kinds)}) ({' OR '.join(chr(34) + p + chr(34) for p in places)})"
    t = _ts(ev.get("time")) or now
    q += f" after:{(t - timedelta(days=1)).date().isoformat()}"
    r = get(GNEWS_RSS, {"q": q, "hl": "en", "gl": "NZ", "ceid": "NZ:en"})
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"news.google.com answered {getattr(r, 'status_code', '?')}")
    root = ET.fromstring(r.content if hasattr(r, "content") else r.text)
    out = []
    for it in root.iter("item"):
        title, url = (it.findtext("title") or "").strip(), (it.findtext("link") or "").strip()
        if not title or not url:
            continue
        src = it.find("source")
        outlet = (src.text or "").strip() if src is not None and src.text else None
        if outlet and title.endswith(" - " + outlet):
            title = title[: -len(outlet) - 3]
        try:
            when = _iso(parsedate_to_datetime(it.findtext("pubDate") or ""))
        except Exception:  # noqa: BLE001
            when = None
        if when and when < _iso(t - timedelta(days=1)):
            continue
        out.append({"key": "search:" + hashlib.sha1(url.encode()).hexdigest()[:16], "source": "google_news", "outlet": outlet,
                    "date": (when or _iso(now))[:10], "time": when, "headline": title, "url": url, "image": None, "topic": None})
    return out[:60]


def search_news(ev: dict, get: Get | None = None, now: datetime | None = None, force: bool = False) -> list[str]:
    """The event's own news search (GDELT and Google News), kept on the event; notes back for anything that failed.
    Runs at most every 6 hours while the event is under two weeks old (or when forced by Check now)."""
    get = get or _http_get
    now = now or _now()
    t = _ts(ev.get("time")) or _ts(ev.get("opened")) or now
    last = _ts(ev.get("news_searched"))
    if ev.get("lon") is None or (now - t) > timedelta(days=SEARCH_DAYS + 1) and last:
        return []
    if last and not force and now - last < SEARCH_EVERY:
        return []
    found = {i["key"]: i for i in ev.get("found_news") or []}
    notes = []
    for name, fn in (("GDELT", _gdelt_search), ("Google News", _gnews_search)):
        try:
            for i in fn(ev, get, now):
                found.setdefault(i["key"], i)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"{name} news search failed ({str(exc).splitlines()[0][:120]}).")
    ev["found_news"] = sorted(found.values(), key=lambda i: i.get("time") or i.get("date") or "", reverse=True)[:150]
    ev["news_searched"] = _iso(now)
    return notes


def match_news(ev: dict, items: list[dict] | None = None, most: int = 40) -> list[dict]:
    """News about the event: event words of its kind, its country or place named, from a day before to 30 after."""
    items = items if items is not None else _news_items()
    t = _ts(ev.get("time")) or _ts(ev.get("opened")) or _now()
    start, end = (t - timedelta(days=1)).date().isoformat(), (t + timedelta(days=CLOSE_DAYS)).date().isoformat()
    kinds = {ev.get("kind")} | ({"TS"} if ev.get("kind") == "EQ" else set()) | ({"FL"} if ev.get("kind") == "TC" else set())
    places = [w.lower() for w in place_words(ev)]
    ctry = ev.get("country")
    keys = set(ev.get("news_keys") or [])
    near_start, near_end = (t - timedelta(days=1)).date().isoformat(), (t + timedelta(days=NEAR_DAYS)).date().isoformat()
    cw = _country_words(ev)
    own = [p for p in places if p not in cw]
    out = []
    for i in items:
        if i.get("source") == "gdelt" and i.get("topic") == "News spike":
            continue
        day = (i.get("date") or "")[:10]
        if i.get("key") not in keys and not (start <= day <= end):
            continue
        text = f"{i.get('headline', '')} {i.get('detail', '') if i.get('source') != 'feeds' else ''}"
        hit = i.get("key") in keys
        if not hit and any(WORD_RE[k].search(text) for k in kinds if k in WORD_RE):
            low = text.lower()
            # the place's own name anywhere in the window; only the country named: within a few days of the event
            hit = any(p in low for p in own) or (near_start <= day <= near_end and (
                bool(ctry and ctry in (i.get("entities") or [])) or any(p in low for p in places)))
        if hit:
            out.append({k: i.get(k) for k in ("key", "source", "outlet", "date", "time", "headline", "url", "image", "topic")}
                       | {"opened_it": i.get("key") in keys})
    urls = {r.get("url") for r in out if r.get("url")}
    for i in ev.get("found_news") or []:  # the event's own search: about it by the search words
        if i.get("url") in urls:
            continue
        urls.add(i.get("url"))
        out.append({k: i.get(k) for k in ("key", "source", "outlet", "date", "time", "headline", "url", "image", "topic", "lang")}
                   | {"opened_it": False})
    out.sort(key=lambda r: (r.get("time") or r.get("date") or ""), reverse=True)
    return out[:most]


def news_candidates(items: list[dict] | None = None, days: int = 3, most: int = 12) -> list[dict]:
    """Recent news with event words and a country that no kept event covers: offered as "Open as event"."""
    items = items if items is not None else _news_items()
    since = (_now() - timedelta(days=days)).date().isoformat()
    evs = []
    for r in index():
        try:
            evs.append(get_event(r["id"]))
        except KeyError:
            continue
    covered = set()
    for ev in evs:
        covered |= {n["key"] for n in match_news(ev, items, most=200)}
    out, seen = [], set()
    for i in items:
        if (i.get("date") or "") < since or i.get("key") in covered or i.get("source") == "gdelt":
            continue
        k = kind_of_text(i.get("headline") or "")
        ents = i.get("entities") or []
        if not k or not ents:
            continue
        sig = (k, ents[0])
        if sig in seen:
            continue
        seen.add(sig)
        out.append({"key": i.get("key"), "kind": k, "kind_name": KINDS[k], "headline": i.get("headline"), "outlet": i.get("outlet"),
                    "date": i.get("date"), "time": i.get("time"), "url": i.get("url"), "countries": ents[:3]})
    out.sort(key=lambda r: r.get("time") or r.get("date") or "", reverse=True)
    return out[:most]


def from_news(key: str, get: Get | None = None, now: datetime | None = None, given: dict | None = None) -> dict:
    """Open an event from a news item: the official record when one is found, else an event waiting for it.
    The item is looked up by key in the kept news; `given` (headline, detail, date, entities) is used when it is not there."""
    item = next((i for i in _news_items() if i.get("key") == key), None) if key else None
    if not item and given and given.get("headline"):
        item = {"key": key or "", "headline": str(given["headline"]), "detail": str(given.get("detail") or ""),
                "date": str(given.get("date") or "")[:10] or None, "entities": [str(e) for e in (given.get("entities") or [])][:5]}
    if not item:
        raise KeyError("no such news item")
    text = f"{item.get('headline', '')} {item.get('detail', '')}"
    kind = kind_of_text(item.get("headline") or "") or kind_of_text(text) or "OT"
    ents = list(item.get("entities") or [])
    day = (item.get("date") or _iso(now or _now()))[:10]
    c = _record_for(kind, ents, day, get, item.get("headline"))
    if c is None:
        c = {"kind": kind, "name": item.get("headline")[:120], "lon": None, "lat": None, "time": None, "size": {},
             "sources": {}, "country": ents[0] if ents else None}
    c["news_key"] = key or None
    c["words"] = {"kind": kind, "countries": ents[:3], "day": day, "headline": item.get("headline")}
    ev, _new = open_event(c, "news", now)
    return ev


GDACS_KINDS = ("TC", "FL", "VO", "WF", "DR")

# ---------------------------------------------------------------------------- a place from the headline
# Words that start with a capital in headlines but are not places.
NOT_PLACES = {w.lower() for w in """
A An The And Or Of In On At To For From By With As After Before Over Under Near Into About Up Down Out Off New Old More Most Many Some
Fire Fires Wildfire Wildfires Bushfire Bushfires Blaze Forest-fire Scrub Scrubfire Cyclone Cyclones Tropical Storm Storms Typhoon Hurricane Flood Floods Flooding
Quake Quakes Earthquake Earthquakes Eruption Volcano Tsunami Drought Landslide Heatwave Heat Rain Snow Wind Winds Evacuation Evacuations Emergency
Crews Crew Firefighters Fenz Police Residents People Locals Officials Council Government Minister Ministers Mayor Army Defence Civil Rescue Search
Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April May June July August September October November December
RNZ BBC AP Reuters News Update Live Watch Breaking Photos Video Pray Bad Day Report Reports Warning Warnings Alert Alerts Red Orange Yellow Green
North South East West Northern Southern Eastern Western Central Upper Lower Island Islands Region Regional District City Town
""".split()}
NOMINATIM = "https://nominatim.openstreetmap.org/search"


def headline_places(headline: str) -> list[str]:
    """Names in a headline that may be places: runs of capitalised words, the ones inside the headline before
    the first word (which is capitalised anyway), longest first within each."""
    words = re.findall(r"[A-Za-z\u00C0-\u024F\u0100-\u017F'\u2019.-]+", headline or "")
    runs: list[tuple[int, str]] = []
    cur: list[str] = []
    start = 0
    for i, w in enumerate(words + ["x"]):
        w2 = w.strip("'\u2019.-")
        cap = bool(w2) and w2[0].isupper() and w2.lower() not in NOT_PLACES and not w2.isupper()
        if cap:
            if not cur:
                start = i
            cur.append(w2)
        elif cur:
            runs.append((start, " ".join(cur)))
            cur = []
    out = [r for i, r in runs if i > 0] + [r for i, r in runs if i == 0]
    seen, uniq = set(), []
    for r in out:
        if r.lower() not in seen and len(r) >= 3:
            seen.add(r.lower())
            uniq.append(r)
    return uniq[:4]


def guess_place(headlines: list[str], countries: list[str], get: Get | None = None, names: dict[str, str] | None = None) -> dict | None:
    """A point for an event that only the news has named: the first headline place OpenStreetMap finds inside
    the event's country. Only the place words are sent, at most one search a second."""
    get = get or _http_get
    names = names or {}
    country_names = {v.lower() for v in names.values() if v}
    tried: set[str] = set()
    for h in headlines:
        for q in headline_places(h):
            if q.lower() in tried or q.lower() in country_names:
                continue
            tried.add(q.lower())
            if len(tried) > 5:
                return None
            try:
                from worldmodel_api import thennow

                with thennow._osm_lock:  # Nominatim asks for at most one search a second
                    wait = 1.0 - (time.monotonic() - thennow._osm_last[0])
                    if wait > 0:
                        time.sleep(wait)
                    thennow._osm_last[0] = time.monotonic()
                    hits = _json(get, NOMINATIM, {"q": f"{q}, {names[countries[0]]}" if countries and names.get(countries[0]) else q,
                                                  "format": "jsonv2", "limit": 5}) or []
            except Exception as exc:  # noqa: BLE001 - no place this time; the next check tries again
                log.info("bigevents: place search %s: %s", q, exc)
                return None
            for hit in hits:
                try:
                    lon, lat = float(hit["lon"]), float(hit["lat"])
                except (KeyError, TypeError, ValueError):
                    continue
                if countries and country_of(lon, lat) not in countries:
                    continue
                return {"lon": round(lon, 5), "lat": round(lat, 5), "name": q, "found": (hit.get("display_name") or q)[:160],
                        "type": hit.get("addresstype") or hit.get("type"), "headline": h}
    return None


def _storm_word(name: str | None) -> str | None:
    """A GDACS event's own name ('YANI' of 'YANI-26'), when it is a real name and not a number."""
    w = (name or "").split("-")[0].strip()
    return w if len(w) >= 3 and w.isalpha() else None


def _gdacs_hits(rows: list[dict], kind: str, countries: list[str], d0, headline: str | None = None) -> list[dict]:
    """GDACS events of the kind in the countries round the day; or, for a named storm the headline names, wherever it is
    (a storm out at sea often has no country)."""
    out = []
    for r in rows:
        g = from_gdacs([r])
        if not g:
            continue
        g = g[0]
        if not (g["kind"] == kind or kind == "OT"):
            continue
        word = _storm_word(r.get("event_name"))
        named = bool(word and headline and re.search(rf"\b{re.escape(word)}\b", headline, re.I))
        close = abs(((_ts(g["time"]) or d0) - d0).total_seconds()) <= 4 * 86400
        to = _ts(r.get("to"))
        lasting = to is not None and (_ts(g["time"]) or d0) - timedelta(days=1) <= d0 <= to + timedelta(days=2)
        if named and (close or lasting):
            out.insert(0, g)
        elif g.get("country") in countries and (close or lasting):
            out.append(g)
    return out


def _country_names(iso3s: list[str]) -> dict[str, str]:
    """Short names of countries, to add to a place search ("Swannanoa, New Zealand")."""
    if not iso3s:
        return {}
    try:
        from worldmodel_api.core import rows

        qs = ",".join("?" * len(iso3s))
        return {r["id"]: r["n"] for r in rows(f"SELECT entity_id AS id, short_name AS n FROM entities WHERE entity_id IN ({qs})", iso3s) if r.get("n")}
    except Exception:  # noqa: BLE001
        return {}


def _news_time(prev: dict, w: dict) -> str | None:
    """When the news item that opened the event came out."""
    for n in prev.get("news") or []:
        if n.get("opened_it") and (n.get("time") or n.get("date")):
            t = n.get("time") or n.get("date") + "T00:00Z"
            return _iso(_ts(t.replace("Z", ":00Z") if re.match(r".*T\d\d:\d\dZ$", t) else t))
    return None


def _record_for(kind: str, countries: list[str], day: str, get: Get | None = None, headline: str | None = None) -> dict | None:
    """The official record for a kind of event in some countries round a day: USGS for quakes, GDACS for the rest."""
    try:
        if kind in ("EQ", "TS"):
            names = []
            try:
                from worldmodel_api.core import rows

                if countries:
                    qs = ",".join("?" * len(countries))
                    names = [r["n"] for r in rows(f"SELECT short_name AS n FROM entities WHERE entity_id IN ({qs})", countries) if r.get("n")]
            except Exception:  # noqa: BLE001
                names = []
            return find_usgs(None, None, day, countries + names, get)
        from worldmodel_api import disasters

        d0 = _ts(day + "T00:00:00Z")
        hits = _gdacs_hits(disasters.gdacs_recent(30).get("rows") or [], kind, countries, d0, headline)
        if not hits and kind in GDACS_KINDS:
            # small ones too (a cyclone that only brushes a few islands is green), of this kind only
            rows_ = disasters.gdacs_recent(30, levels="green;orange;red", kinds=kind).get("rows") or []
            hits = _gdacs_hits(rows_, kind, countries, d0, headline)
        return hits[0] if hits else None
    except Exception as exc:  # noqa: BLE001 - waits for the record
        log.info("bigevents: record for news: %s", exc)
        return None


# ============================================================================= a check
def due(ev: dict, now: datetime | None = None) -> bool:
    if ev.get("status") == "closed":
        return False
    n = _ts(ev.get("next_check"))
    return n is None or n <= (now or _now())


def next_after(ev: dict, now: datetime, keep_days: int = CLOSE_DAYS) -> tuple[str | None, str]:
    """When the next check is due, and the status: hourly to a day old, 6-hourly to a week, daily to 30 days."""
    t = _ts(ev.get("time")) or _ts(ev.get("opened")) or now
    age = now - t
    if ev.get("opened_by") == "backfill" and age > timedelta(days=OLD_DAYS) and ev.get("checks", 0) >= 1:
        return None, "closed"
    if ev.get("opened_by") == "older" and ev.get("checks", 0) >= 1:
        return None, "closed"
    if age > timedelta(days=keep_days):
        return None, "closed"
    step = timedelta(hours=1) if age < timedelta(days=1) else timedelta(hours=6) if age < timedelta(days=7) else timedelta(days=1)
    return _iso(now + step), "open" if ev.get("lon") is not None else "waiting"


def _gdp(rows: Rows | None, iso3: str | None) -> dict | None:
    if not rows or not iso3:
        return None
    try:
        got = rows("""SELECT value AS v, year(period_start) AS y FROM series WHERE indicator_id = 'gdp_usd' AND entity_id = ?
                      AND value IS NOT NULL ORDER BY period_start DESC LIMIT 1""", [iso3])
        return {"usd": float(got[0]["v"]), "year": int(got[0]["y"])} if got else None
    except Exception:  # noqa: BLE001
        return None


def _past_near(rows: Rows | None, ev: dict) -> dict | None:
    if not rows or ev.get("lon") is None or ev.get("kind") not in ("EQ", "VO", "TS"):
        return None
    try:
        from worldmodel_api import dot_card

        kind = {"EQ": "earthquake", "TS": "earthquake", "VO": "volcano"}[ev["kind"]]
        return dot_card.history_near(rows, kind, ev["lat"], ev["lon"], 300 if kind == "earthquake" else 50, limit=6)
    except Exception as exc:  # noqa: BLE001
        log.info("bigevents: past: %s", exc)
        return None


def _ems_near(ev: dict) -> list[dict]:
    try:
        from worldmodel_api import disasters

        got = disasters.ems_list(3).get("rows") or []
    except Exception:  # noqa: BLE001
        return []
    t = _ts(ev.get("time"))
    out = []
    for e in got:
        same_gdacs = ev["sources"].get("gdacs") and str(e.get("gdacs") or "") == str(ev["sources"]["gdacs"])
        near = e.get("lon") is not None and ev.get("lon") is not None and km_between(ev["lat"], ev["lon"], e["lat"], e["lon"]) <= 400
        close = t and _ts(e.get("when")) and abs((_ts(e.get("when")) - t).total_seconds()) <= 21 * 86400
        if same_gdacs or (near and close):
            out.append({"code": e.get("id"), "name": e.get("name"), "when": e.get("when"), "page": e.get("page")})
    return out[:4]


def shaking_box(gj: dict | None, at_least: float = 6) -> list[float] | None:
    """The box round ShakeMap's lines of strong shaking (VI and up; V when there are none), at most 6 degrees a side."""
    for lvl in (at_least, at_least - 1):
        pts = [p for f in (gj or {}).get("features") or [] if (f["properties"].get("mmi") or 0) >= lvl
               for ln in f["geometry"]["coordinates"] for p in ln]
        if pts:
            w, e = min(p[0] for p in pts), max(p[0] for p in pts)
            s, n = min(p[1] for p in pts), max(p[1] for p in pts)
            if e - w > 6 or n - s > 6:
                cx, cy = (w + e) / 2, (s + n) / 2
                w, e, s, n = cx - 3, cx + 3, cy - 3, cy + 3
            return [round(w, 3), round(s, 3), round(e, 3), round(n, 3)]
    return None


def _pick_pair(pics: list[dict]) -> tuple[dict | None, dict | None]:
    """Clearest Sentinel-2 before (last listed of the clearest), newest Sentinel-2 after; radar if no clear after."""
    s2b = [p for p in pics if p["side"] == "before" and p["kind"] == "sentinel-2"]
    s2a = [p for p in pics if p["side"] == "after" and p["kind"] == "sentinel-2"]
    before = s2b[-1] if s2b else None
    after = s2a[-1] if s2a else None
    if after is None:
        r_after = [p for p in pics if p["side"] == "after" and p["kind"] == "sentinel-1"]
        r_before = [p for p in pics if p["side"] == "before" and p["kind"] == "sentinel-1"]
        if r_after:
            return (r_before[-1] if r_before else before), r_after[-1]
    return before, after


def maxar_pair(pics: list[dict]) -> tuple[dict | None, dict | None]:
    """The last sharp released picture before and the first after (Maxar, Vantor or Planet), where there are both.
    Pictures sharper than 1 m are used when there are any on that side, before Planet's 3 m ones."""
    mb = [p for p in pics if p["side"] == "before" and p["kind"] == "maxar" and not p.get("radar")]  # ICEYE radar is not paired with photos
    ma = [p for p in pics if p["side"] == "after" and p["kind"] == "maxar" and not p.get("radar")]
    if not mb or not ma:
        return None, None
    fine = lambda ps: [p for p in ps if (p.get("metres") or 0.5) < 1] or ps  # noqa: E731
    return fine(mb)[-1], fine(ma)[0]


def _save_pics(ev: dict, before: dict, after: dict, stamp: str) -> list[dict]:
    """Small JPEG copies of a new picture pair (only when the after picture is new)."""
    from worldmodel_api import disasters, spotting

    d = _dir(ev["id"]) / "pics"
    d.mkdir(parents=True, exist_ok=True)
    out = []
    zoom = 12 if ev["kind"] in ("EQ", "WF", "VO", "OT") else 10
    if before["id"].startswith("maxar:") and after["id"].startswith("maxar:"):
        zoom = 15  # Maxar's pictures are sharp but cover only a few km
    for side, p in (("before", before), ("after", after)):
        name = f"{stamp}-{side}.jpg"
        try:
            got = spotting.picture(ev["lon"], ev["lat"], zoom, 768, set_id="satellite",
                                   fetch=lambda _s, z, x, y, _t, src=p["id"]: disasters.tile(src, z, x, y))
        except Exception as exc:  # noqa: BLE001
            log.info("bigevents: picture: %s", exc)
            got = None
        if got:
            (d / name).write_bytes(got[0])
            out.append({"file": name, "side": side, "id": p["id"], "when": p["when"], "label": p["label"], "km": round(got[1].get("km", 0), 1)})
    return out


def so_what(ev: dict, snap: dict) -> list[str]:
    """Plain lines worked out from the figures (rules, not AI)."""
    out = []
    off = snap.get("official") or {}
    pg = off.get("pager") or {}
    exp = pg.get("exposure") or []
    strong = sum(r["people"] for r in exp if r["mmi"] >= 6)
    if strong:
        out.append(f"About {_people(strong)} people felt strong or worse shaking (VI+).")
    cl, gdp = pg.get("cost_likely"), snap.get("gdp")
    if cl and gdp and gdp.get("usd"):
        mid = math.sqrt(max(cl["min"], 0.1) * max(cl["max"], 1)) * 1e6
        out.append(f"The most likely cost band (US${_money(cl['min'] * 1e6)} to {_money(cl['max'] * 1e6)}) is about "
                   f"{100 * mid / gdp['usd']:.2g}% of {ev.get('country') or 'the country'}'s GDP ({gdp['year']}).")
    dl = pg.get("deaths_likely")
    if dl and dl["max"] >= 100:
        out.append(f"PAGER's most likely deaths are {int(dl['min']):,} to {int(dl['max']):,} ({round(dl['p'] * 100)}% chance): "
                   "expect the count in the news to rise for days.")
    ins = snap.get("inside") or {}
    sectors = ins.get("sectors") or []
    if sectors:
        out.append("It bears on " + ", ".join(f"{s['name']} ({'; '.join(s.get('why') or [])})" for s in sectors[:3]) + ".")
    pl = ins.get("places") or {}
    if (pl.get("power_plants") or {}).get("count"):
        out.append("Power plants inside the area: watch night lights for power cuts in the nights after.")
    if (pl.get("ports") or {}).get("count"):
        out.append("Ports inside the area: Port watch shows whether ship calls drop.")
    fc = off.get("aftershock_forecast") or {}
    wk = next((w for w in fc.get("windows") or [] if (w.get("window") or "").lower().startswith("1 week")), None)
    if wk:
        big = [c for c in wk["chances"] if c["mag"] >= 6]
        if big:
            out.append(f"USGS gives a {round(big[0]['p'] * 100)}% chance of another magnitude {big[0]['mag']:g}+ quake in the week.")
    past = snap.get("past") or {}
    if past.get("count"):
        w = (past.get("worst") or [{}])[0]
        if w.get("deaths"):
            out.append(f"{past['count']} deadly quakes or eruptions recorded near here before; the worst, {w.get('title')} ({w.get('year')}), "
                       f"killed {int(w['deaths']):,}.")
    if off.get("tsunami"):
        out.append("USGS flags this quake for a possible tsunami: check the warning centre for the coast.")
    return out[:7]


def _people(n: float) -> str:
    return f"{n / 1e6:.1f} million" if n >= 1e6 else f"{n / 1e3:.0f} thousand" if n >= 1e4 else f"{int(n):,}"


def _money(v: float) -> str:
    return f"{v / 1e9:g} bn" if v >= 1e9 else f"{v / 1e6:g} m"


def waiting(ev: dict, snap: dict, now: datetime) -> list[dict]:
    off = snap.get("official") or {}
    t = _ts(ev.get("time")) or now
    pics = snap.get("pictures") or []
    after = [p for p in pics if p["side"] == "after"]
    out = []
    s2a = [p for p in after if p["kind"] == "sentinel-2"]
    out.append({"what": "Clear Sentinel-2 picture after", "done": bool(s2a), "when": s2a[-1]["when"] if s2a else None,
                "due": None if s2a else _iso(t + timedelta(days=5))})
    s1a = [p for p in after if p["kind"] == "sentinel-1"]
    out.append({"what": "Radar picture after", "done": bool(s1a), "when": s1a[-1]["when"] if s1a else None,
                "due": None if s1a else _iso(t + timedelta(days=12))})
    if ev["kind"] in ("EQ", "TS") and ev["sources"].get("usgs"):
        out.append({"what": "PAGER loss estimate", "done": bool(off.get("pager")), "due": None})
        out.append({"what": "Aftershock forecast", "done": bool(off.get("aftershock_forecast")), "due": None,
                    "note": "USGS makes these for bigger quakes, often a day or more after"})
    out.append({"what": "Copernicus EMS damage maps", "done": bool(snap.get("ems")), "due": None,
                "note": "only when someone asks EMS to map it"})
    return out


def check(eid: str, rows: Rows | None = None, get: Get | None = None, now: datetime | None = None,
          build: str | None = None, with_pictures: bool | None = None) -> dict:
    """One check of an event: everything read again, the changes noted, a copy kept."""
    now = now or _now()
    get = get or _http_get
    ev = get_event(eid)
    cfg = settings_of()
    with_pictures = cfg["pictures"] if with_pictures is None else with_pictures
    _working[eid] = _iso(now)
    try:
        prev = ev.get("now") or {}
        snap: dict = {"at": _iso(now), "notes": []}
        # a waiting event (or one placed only from its headline) looks for its record again
        if (ev.get("lon") is None or ev.get("guessed")) and ev.get("words"):
            w = ev["words"]
            c = _record_for(w.get("kind") or ev["kind"], w.get("countries") or [], w.get("day") or ev["opened"][:10], get, w.get("headline"))
            if c:
                for k, v in (c.get("sources") or {}).items():
                    ev["sources"].setdefault(k, v)
                ev.pop("guessed", None)
                ev.update(lon=c["lon"], lat=c["lat"], time=c["time"], size=c.get("size") or {}, page=c.get("page"),
                          place=c.get("name"), name=_title(c), status="open", country=ev.get("country") or c.get("country")
                          or country_of(c["lon"], c["lat"]))
            elif ev.get("guessed"):
                snap["notes"].append(f"No official record found yet; the place is {ev['guessed']['name']} as the headline names it "
                                     "(found by OpenStreetMap), not an official point.")
            else:
                g = None
                if cfg.get("guess_place", True):
                    heads = [w.get("headline") or ""] + [n.get("headline") or "" for n in prev.get("news") or [] if n.get("headline") != w.get("headline")]
                    g = guess_place([h for h in heads if h][:4], w.get("countries") or [], get, _country_names(w.get("countries") or []))
                if g:
                    ev.update(lon=g["lon"], lat=g["lat"], guessed=g, status="open",
                              time=ev.get("time") or _news_time(prev, w) or (w.get("day") and w["day"] + "T00:00:00Z"))
                    snap["notes"].append(f"No official record found yet; placed at {g['name']} as the headline names it "
                                         "(found by OpenStreetMap), not an official point.")
                else:
                    snap["notes"].append("No official record found yet; the news is all there is for now.")
        src = ev.get("sources") or {}
        off: dict = {}
        if src.get("usgs"):
            try:
                off = usgs_detail(src["usgs"], get)
                snap["notes"] += off.pop("notes", [])
                if off.get("lon") is not None:
                    ev.update(lon=off["lon"], lat=off["lat"])
                ev["size"] = {**ev.get("size", {}), "mag": off.get("mag"), "depth_km": off.get("depth_km"), "alert": off.get("alert")}
                ev["page"] = off.get("page") or ev.get("page")
                try:
                    off["aftershocks"] = aftershocks(ev["lon"], ev["lat"], ev["time"], off.get("mag") or 6, get, (ev.get("sources") or {}).get("usgs"))
                except Exception as exc:  # noqa: BLE001
                    snap["notes"].append(f"Aftershocks could not be listed ({exc}).")
            except Exception as exc:  # noqa: BLE001
                snap["notes"].append(f"USGS could not be read ({exc}); the last figures stay.")
                off = dict(prev.get("official") or {})
        if src.get("geonet"):
            try:
                snap["geonet"] = geonet_detail(src["geonet"], get)
                if not off:
                    gn = snap["geonet"]
                    off = {"source": "geonet", "mag": gn.get("mag"), "depth_km": gn.get("depth_km"), "mmi": gn.get("mmi"),
                           "place": gn.get("place"), "page": gn.get("page"), "felt": gn.get("felt")}
            except Exception as exc:  # noqa: BLE001
                snap["notes"].append(f"GeoNet could not be read ({exc}).")
        if src.get("gdacs"):
            try:
                from worldmodel_api import disasters

                g = next((r for r in disasters.gdacs_recent(90).get("rows") or [] if str(r.get("id")) == str(src["gdacs"])), None)
                gk = str(src["gdacs"])[:2]
                if g is None and gk in GDACS_KINDS:  # a green one is only in the fuller list
                    g = next((r for r in disasters.gdacs_recent(90, levels="green;orange;red", kinds=gk).get("rows") or []
                              if str(r.get("id")) == str(src["gdacs"])), None)
                if g:
                    snap["gdacs"] = {k: g.get(k) for k in ("alert", "severity", "about", "page", "name", "when", "to", "country", "iso3")}
                    if not off:
                        off = {"source": "gdacs", "alert": g.get("alert"), "page": g.get("page")}
                    if g.get("kind") == "TC" and g.get("event_id") is not None and g.get("episode") is not None:
                        try:
                            snap["storm"] = disasters.gdacs_storm(g["event_id"], g["episode"])
                        except Exception as exc:  # noqa: BLE001
                            snap["notes"].append(f"The storm's track could not be read from GDACS ({exc}); the last one stays.")
                            if prev.get("storm"):
                                snap["storm"] = prev["storm"]
            except Exception as exc:  # noqa: BLE001
                snap["notes"].append(f"GDACS could not be read ({exc}).")
                if prev.get("storm"):
                    snap["storm"] = prev["storm"]
        snap["official"] = off
        if cfg.get("news_search", True):
            snap["notes"] += search_news(ev, get, now)
        snap["news"] = match_news(ev)
        if ev.get("lon") is not None:
            snap["ems"] = _ems_near(ev)
            if with_pictures:
                try:
                    from worldmodel_api import disasters

                    got = disasters.pictures(ev["lon"], ev["lat"], (ev.get("time") or _iso(now))[:10])
                    snap["pictures"] = got.get("pictures") or []
                    snap["notes"] += got.get("notes") or []
                except Exception as exc:  # noqa: BLE001
                    snap["notes"].append(f"Satellite pictures could not be listed ({exc}).")
                    snap["pictures"] = prev.get("pictures") or []
            before, after = _pick_pair(snap.get("pictures") or [])
            snap["pair"] = [before["id"], after["id"]] if before and after else None
            saved = list(prev.get("saved_pics") or [])
            last_after = next((p["id"] for p in reversed(saved) if p["side"] == "after"), None)
            if with_pictures and before and after and after["id"] != last_after:
                saved += _save_pics(ev, before, after, now.strftime("%Y%m%dT%H%M"))
            mb, ma = maxar_pair(snap.get("pictures") or [])
            snap["maxar_pair"] = [mb["id"], ma["id"]] if mb and ma else None
            if with_pictures and mb and ma and not any(p["id"] == ma["id"] for p in saved):
                saved += _save_pics(ev, mb, ma, now.strftime("%Y%m%dT%H%M") + "m")
            snap["saved_pics"] = saved
            if rows is not None:
                if prev.get("inside") and prev.get("inside_area") == bool(off.get("shaking")):
                    snap["inside"] = prev["inside"]
                else:
                    try:
                        from worldmodel_api import inside as inside_mod

                        box = shaking_box(off.get("shaking"))
                        got_in = (inside_mod.inside(rows, build or "", box, "the box round the strong shaking (ShakeMap's VI and up)")
                                  if box else inside_mod.for_event(rows, build or "", {"id": None, "name": ev.get("name"), "kind": ev["kind"],
                                                                                       "lon": ev["lon"], "lat": ev["lat"]}))
                        snap["inside"] = json.loads(inside_mod.dumps(got_in))
                    except Exception as exc:  # noqa: BLE001
                        snap["notes"].append(f"What is inside could not be worked out ({exc}).")
                snap["inside_area"] = bool(off.get("shaking"))
                snap["past"] = _past_near(rows, ev)
                snap["gdp"] = _gdp(rows, ev.get("country"))
        snap["so_what"] = so_what(ev, snap)
        snap["waiting"] = waiting(ev, snap, now)
        snap["links"] = links_for(ev)
        snap["changes"] = changes(prev, snap) if prev else ["First check."]
        # keep it
        stamp = now.strftime("%Y%m%dT%H%M%S")
        local.save_json(_dir(eid) / "checks" / f"{stamp}.json", snap)
        ev["now"] = snap
        ev["checks"] = int(ev.get("checks", 0)) + 1
        ev["last_check"] = _iso(now)
        ev["new"] = int(ev.get("new", 0)) + (len(snap["changes"]) if prev else 0)
        nxt, status = next_after(ev, now, cfg["keep_days"])
        ev["next_check"], ev["status"] = nxt, status
        (_dir(eid) / "report.html").write_text(report_html(ev), encoding="utf-8")
        _put(ev)
        return ev
    finally:
        _working.pop(eid, None)


def changes(prev: dict, snap: dict) -> list[str]:
    """What is new since the last check, in words."""
    out = []
    pn = {n["key"] for n in prev.get("news") or []}
    new_news = [n for n in snap.get("news") or [] if n["key"] not in pn]
    if new_news:
        out.append(f"{len(new_news)} new news item{'s' if len(new_news) > 1 else ''}: {new_news[0]['headline'][:90]}")
    po, so = prev.get("official") or {}, snap.get("official") or {}
    if so.get("mag") and po.get("mag") and so["mag"] != po["mag"]:
        out.append(f"Magnitude revised from {po['mag']} to {so['mag']}.")
    if so.get("alert") != po.get("alert") and so.get("alert"):
        out.append(f"PAGER alert now {so['alert']} (was {po.get('alert') or 'none'}).")
    pd, sd = (po.get("pager") or {}).get("deaths_likely"), (so.get("pager") or {}).get("deaths_likely")
    if sd and sd != pd:
        out.append(f"Most likely deaths now {int(sd['min']):,} to {int(sd['max']):,}.")
    if so.get("aftershock_forecast") and not po.get("aftershock_forecast"):
        out.append("USGS aftershock forecast out.")
    na, pa = len(so.get("aftershocks") or []), len(po.get("aftershocks") or [])
    if na > pa:
        out.append(f"{na - pa} more aftershock{'s' if na - pa > 1 else ''} of magnitude 4+ ({na} so far).")
    if len(snap.get("saved_pics") or []) > len(prev.get("saved_pics") or []):
        a = next((p for p in reversed(snap["saved_pics"]) if p["side"] == "after"), None)
        out.append(f"New picture after: {a['label'] if a else ''}".strip())
    pm = {p["id"] for p in prev.get("pictures") or [] if p.get("kind") == "maxar"}
    nm = [p for p in snap.get("pictures") or [] if p.get("kind") == "maxar" and p["id"] not in pm]
    for radar, words in ((False, "sharp picture"), (True, "radar picture")):
        got = [p for p in nm if bool(p.get("radar")) == radar]
        if got:
            names = {"vantor": "Vantor", "planet": "Planet", "iceye": "ICEYE"}
            who = " and ".join(sorted({names.get(p.get("store"), "Maxar") for p in got}))
            out.append(f"{who} released {len(got)} {words}{'s' if len(got) > 1 else ''} of the place "
                       f"({', '.join(sorted({p['when'] for p in got}))}).")
    pe = {e["code"] for e in prev.get("ems") or []}
    for e in snap.get("ems") or []:
        if e["code"] not in pe:
            out.append(f"Copernicus EMS mapping: {e['code']} {e.get('name') or ''}".strip())
    return out


def links_for(ev: dict) -> list[dict]:
    out = []
    if ev["sources"].get("usgs"):
        out.append({"label": "USGS event page", "url": USGS_PAGE.format(id=ev["sources"]["usgs"])})
    if ev["sources"].get("geonet"):
        out.append({"label": "GeoNet", "url": GEONET_PAGE.format(id=ev["sources"]["geonet"])})
    if ev.get("page") and ev["page"] not in [o["url"] for o in out]:
        out.append({"label": "Official page", "url": ev["page"]})
    big = (ev.get("size") or {}).get("mag") or 0
    if ev["kind"] in ("EQ", "TS") and big >= 5.5:
        out.append({"label": LINKS["comet"][0], "url": LINKS["comet"][1]})
    if big >= 6.5 or ev["kind"] in ("TC", "FL", "WF", "VO"):
        out.append({"label": LINKS["aria"][0], "url": LINKS["aria"][1]})
        out.append({"label": LINKS["nasa"][0], "url": LINKS["nasa"][1]})
    out.append({"label": LINKS["reliefweb"][0], "url": LINKS["reliefweb"][1]})
    return out


# ============================================================================= kept checks
def check_list(eid: str) -> list[dict]:
    d = _dir(eid) / "checks"
    out = []
    for p in sorted(d.glob("*.json"), reverse=True) if d.is_dir() else []:
        snap = _read(p, {})
        off = snap.get("official") or {}
        out.append({"stamp": p.stem, "at": snap.get("at"), "changes": snap.get("changes") or [], "news": len(snap.get("news") or []),
                    "deaths_likely": (off.get("pager") or {}).get("deaths_likely"), "alert": off.get("alert"), "mag": off.get("mag")})
    return out


STAMP_RE = re.compile(r"^\d{8}T\d{6}$")


def check_at(eid: str, stamp: str) -> dict:
    if not STAMP_RE.match(stamp or ""):
        raise KeyError(stamp)
    got = _read(_dir(eid) / "checks" / f"{stamp}.json", None)
    if not isinstance(got, dict):
        raise KeyError(stamp)
    return got


def pic_path(eid: str, name: str) -> Path | None:
    if not re.fullmatch(r"\d{8}T\d{4}-(before|after)\.jpg", name or ""):
        return None
    p = _dir(eid) / "pics" / name
    return p if p.is_file() else None


def mark_seen(eid: str) -> dict:
    with _lock:
        ev = get_event(eid)
        ev["seen"], ev["new"] = _iso(_now()), 0
        _put(ev)
        return ev


def set_status(eid: str, status: str) -> dict:
    if status not in ("open", "closed"):
        raise ValueError("status is open or closed")
    with _lock:
        ev = get_event(eid)
        ev["status"] = status if (status == "closed" or ev.get("lon") is not None) else "waiting"
        ev["next_check"] = None if status == "closed" else _iso(_now())
        if status == "open":
            ev["opened_by"] = "you" if ev.get("opened_by") in ("older", "backfill") else ev.get("opened_by")
        _put(ev)
        return ev


# ============================================================================= the list page
def overview(items: list[dict] | None = None) -> dict:
    rows = index()
    st = _read(root() / "state.json", {})
    return {"open": [r for r in rows if r.get("status") in ("open", "waiting")],
            "past": [r for r in rows if r.get("status") == "closed"],
            "from_news": news_candidates(items), "working": dict(_working),
            "last_look": st.get("last_look"), "notes": st.get("notes") or [], "backfilled": st.get("backfilled"),
            "folder": str(root())}


def new_count() -> dict:
    rows = [r for r in index() if r.get("status") in ("open", "waiting")]
    return {"open": len(rows), "new": sum(int(r.get("new") or 0) for r in rows),
            "events": [{k: r.get(k) for k in ("id", "name", "kind", "kind_name", "time", "new", "alert", "deaths_likely", "opened_by", "country")}
                       for r in rows[:8]]}


def older(rows: Rows, kind: str = "EQ", country: str | None = None, since: int = 1900, min_deaths: int = 100,
          most: int = 200) -> list[dict]:
    """Big past quakes and eruptions the app already holds (NOAA's significant events), for collecting."""
    k = {"EQ": "earthquake", "VO": "volcano", "TS": "tsunami"}.get(kind, "earthquake")
    try:
        got = rows("""SELECT title, year, month, day, deaths, size, lat, lon FROM history_events
                      WHERE kind = ? AND year >= ? AND coalesce(deaths, 0) >= ? AND lat IS NOT NULL
                      ORDER BY year DESC, month DESC NULLS LAST, day DESC NULLS LAST LIMIT ?""", [k, since, min_deaths, most * 3])
    except Exception:  # noqa: BLE001 - no history table in this build
        return []
    kept = {(r.get("name"), (r.get("time") or "")[:4]) for r in index()}
    out = []
    for r in got:
        iso = country_of(r["lon"], r["lat"])
        if country and iso != country:
            continue
        day = f"{int(r['year']):04d}-{int(r.get('month') or 1):02d}-{int(r.get('day') or 1):02d}" if r.get("year") and r["year"] > 0 else None
        if not day:
            continue
        out.append({"kind": kind, "title": r["title"], "day": day, "deaths": r.get("deaths"), "size": r.get("size"),
                    "lon": r["lon"], "lat": r["lat"], "country": iso, "kept": (r["title"], day[:4]) in kept})
        if len(out) >= most:
            break
    return out


def open_older(body: dict, get: Get | None = None) -> dict:
    """Collect an older event (from the list or the map): its USGS record when there is one (1973 on)."""
    kind = body.get("kind") or "EQ"
    lon, lat, day = body.get("lon"), body.get("lat"), str(body.get("day") or "")[:10]
    if lon is None or lat is None or not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        raise ValueError("give lon, lat and day")
    c = None
    if kind == "EQ" and day >= "1973-01-01":
        try:
            c = find_usgs(float(lon), float(lat), day, get=get, km=150)
        except Exception as exc:  # noqa: BLE001
            log.info("bigevents: older usgs: %s", exc)
    if c is None:
        c = {"kind": kind, "name": body.get("title") or KINDS.get(kind, "Event"), "lon": float(lon), "lat": float(lat),
             "time": day + "T00:00:00Z", "size": {"mag": body.get("size")} if kind == "EQ" and body.get("size") else {},
             "sources": {}}
    if body.get("title"):
        c["name"] = c.get("name") or body["title"]
    recent = (_now() - (_ts(c.get("time")) or _now())) < timedelta(days=CLOSE_DAYS)
    ev, _ = open_event(c, "you" if recent else "older")
    return ev


def open_from(body: dict, get: Get | None = None) -> dict:
    """Open an event the person picked: a USGS id, a GeoNet id, a GDACS event, or a kind, place and day."""
    if body.get("usgs"):
        d = usgs_detail(str(body["usgs"]), get)
        c = {"kind": "EQ", "name": d.get("place") or d.get("title"), "lon": d["lon"], "lat": d["lat"], "time": d["time"],
             "size": {"mag": d.get("mag"), "depth_km": d.get("depth_km"), "alert": d.get("alert")}, "sources": {"usgs": str(body["usgs"])},
             "page": d.get("page")}
        ev, _ = open_event(c, "you")
        return ev
    return open_older(body, get)


# ============================================================================= the timer
def _state() -> dict:
    return _read(root() / "state.json", {})


def _save_state(st: dict) -> None:
    local.save_json(root() / "state.json", st, indent=1)


def look(days: float | None = None, get: Get | None = None, by: str = "auto", now: datetime | None = None) -> dict:
    """Look at the sources for new events and open those that pass."""
    now = now or _now()
    cfg = settings_of()
    st = _state()
    if days is None:
        last = _ts(st.get("last_look"))
        days = max(0.25, min(3.0, ((now - last).total_seconds() / 86400 + 0.1) if last else 1.0))
    found, notes = discover(days, cfg, get)
    opened = []
    for c in sorted(found, key=lambda c: c.get("time") or ""):
        ev, is_new = open_event(c, by, now)
        if is_new:
            opened.append(ev["id"])
    st.update(last_look=_iso(now), notes=notes)
    _save_state(st)
    return {"opened": opened, "notes": notes}


def backfill(rows: Rows | None = None, get: Get | None = None, build: str | None = None, now: datetime | None = None) -> dict:
    """First start: the events of the last days that meet the rules, each checked once."""
    now = now or _now()
    cfg = settings_of()
    got = look(cfg["backfill_days"], get, by="backfill", now=now)
    st = _state()
    st["backfilled"] = _iso(now)
    _save_state(st)
    return got


def run_due(rows: Rows | None = None, get: Get | None = None, build: str | None = None, now: datetime | None = None,
            most: int = MOST_PER_RUN) -> dict:
    now = now or _now()
    st = _state()
    if not st.get("backfilled"):
        backfill(rows, get, build, now)
    elif not st.get("last_look") or (now - _ts(st["last_look"])).total_seconds() >= DISCOVER_EVERY:
        look(None, get, now=now)
    done = []
    rows_ = sorted((r for r in index() if r.get("status") in ("open", "waiting")), key=lambda r: r.get("next_check") or "")
    for r in rows_:
        if len(done) >= most:
            break
        try:
            ev = get_event(r["id"])
        except KeyError:
            continue
        if due(ev, now):
            try:
                check(ev["id"], rows, get, now, build)
                done.append(ev["id"])
            except Exception as exc:  # noqa: BLE001 - tried again next time
                log.warning("bigevents: check %s: %s", ev["id"], exc)
    return {"checked": done}


def check_now(eid: str, rows: Rows | None = None, build: str | None = None) -> bool:
    if eid in _working:
        return False
    get_event(eid)

    def go() -> None:
        try:
            check(eid, rows, build=build)
        except Exception as exc:  # noqa: BLE001
            log.warning("bigevents: check %s: %s", eid, exc)
    _working[eid] = _iso(_now())
    threading.Thread(target=go, daemon=True, name=f"bigevent-{eid}").start()
    return True


def look_now(rows: Rows | None = None, build: str | None = None) -> bool:
    if "look" in _working:
        return False
    _working["look"] = _iso(_now())

    def go() -> None:
        try:
            got = look(None)
            for eid in got["opened"]:
                check(eid, rows, build=build)
        except Exception as exc:  # noqa: BLE001
            log.warning("bigevents: look: %s", exc)
        finally:
            _working.pop("look", None)
    threading.Thread(target=go, daemon=True, name="bigevents-look").start()
    return True


def start(settings: Callable[[], dict], rows: Rows | None = None, build: Callable[[], str] | None = None,
          first_wait: float = 90, every: float = 600) -> None:
    """Looks every 10 minutes, while the app runs, for new events and checks that are due."""
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            try:
                if settings().get("bigevents_on", True):
                    run_due(rows, build=build() if build else None)
            except Exception as exc:  # noqa: BLE001 - tried again next time
                log.warning("bigevents: %s", exc)
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="bigevents-timer").start()


# ============================================================================= the report page
def report_html(ev: dict) -> str:
    e = html.escape
    s = ev.get("now") or {}
    off = s.get("official") or {}
    pg = off.get("pager") or {}
    parts = [f"<h1>{e(ev.get('name') or '')}</h1>",
             f"<p>{e(KINDS.get(ev['kind'], 'Event'))} · {e((ev.get('time') or '')[:16].replace('T', ' '))} UTC · "
             f"{e(ev.get('country') or '')} · checked {e((ev.get('last_check') or '')[:16].replace('T', ' '))} UTC ({ev.get('checks', 0)} checks)</p>"]
    if off.get("mag"):
        parts.append(f"<p>Magnitude {off['mag']} {e(off.get('mag_type') or '')}, depth {off.get('depth_km')} km"
                     f"{', PAGER ' + e(off['alert']) if off.get('alert') else ''}{', felt reports ' + str(off['felt']) if off.get('felt') else ''}.</p>")
    if pg.get("exposure"):
        parts.append("<h2>People in each level of shaking</h2><ul>" + "".join(
            f"<li>{r['roman']} {e(r['words'])}: {r['people']:,}</li>" for r in pg["exposure"]) + "</ul>")
    if pg.get("deaths"):
        parts.append("<h2>Chances of deaths (PAGER)</h2><ul>" + "".join(
            f"<li>{int(b['min']):,} to {int(b['max']):,}: {round(b['p'] * 100)}%</li>" for b in pg["deaths"] if b["p"] >= 0.01) + "</ul>")
    if s.get("so_what"):
        parts.append("<h2>So what</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in s["so_what"]) + "</ul>")
    pics = s.get("saved_pics") or []
    if pics:
        last = pics[-2:]
        parts.append("<h2>Pictures</h2>" + "".join(
            f"<figure style='display:inline-block;margin:4px'><img src='pics/{e(p['file'])}' width='380'><figcaption>{e(p['side'])}: {e(p['label'])}</figcaption></figure>"
            for p in last))
    if s.get("news"):
        parts.append("<h2>News</h2><ul>" + "".join(
            f"<li><a href='{e(n.get('url') or '#')}'>{e(n.get('headline') or '')}</a> ({e(n.get('outlet') or '')}, {e(n.get('date') or '')})</li>"
            for n in s["news"][:25]) + "</ul>")
    if s.get("changes"):
        parts.append("<h2>New at the last check</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in s["changes"]) + "</ul>")
    parts.append("<p style='color:#666'>Sources: USGS, GeoNet, GDACS, Copernicus EMS and Sentinel (ESA) as named; pictures via Microsoft "
                 "Planetary Computer and NASA GIBS. Estimates are the sources' own.</p>")
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>" + e(ev.get("name") or "Event") +
            "</title><style>body{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:2em auto;padding:0 1em}</style></head><body>"
            + "".join(parts) + "</body></html>")
