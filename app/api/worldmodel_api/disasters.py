"""Disasters and big events seen from satellites: what emergency mappers have already drawn, and
before and after pictures for any place and date.

- Copernicus EMS Rapid Mapping: every activation (floods, fires, quakes, storms, landslides ...)
  with its areas, the satellite pictures used, the outlines drawn (flooded or burnt area,
  damaged buildings and roads, as vector tiles on EMS's public bucket) and its counts
  (buildings affected, people). Free, credit "Copernicus Emergency Management Service".
  Activations carry the GDACS event id, so a GDACS event can open its EMS maps.
- GDACS: the events of the last months with an orange or red alert (cyclones, floods, quakes,
  volcanoes, fires, droughts), the list the Events tab starts from.
- UNOSAT (UNITAR): damage and flood assessments, listed from the Humanitarian Data Exchange by
  country, as links to their maps and files.
- Maxar Open Data: very sharp before and after pictures released for about 55 big disasters
  (CC BY-NC), listed by event with a link; matched to an event by place and date.
- Before and after pictures for any place and date: the clearest Sentinel-2 picture (10 m) in
  the weeks before and after, Sentinel-1 radar (through cloud and at night, good for floods),
  NASA's daily true colour picture (smoke, dust, big floods) and night lights (power cuts),
  through Microsoft's Planetary Computer and NASA GIBS. Tiles are passed through this app (only
  these sources), so they can also go to the local AI for "What changed?".
- Oil slicks: SkyTruth Cerulean's slicks found in Sentinel-1 radar (CC BY 4.0), with how sure its
  model is and a link to its page, which names the ships and rigs most likely behind each one.

Everything shown is labelled with whose finding it is and the date of the picture.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Callable

from worldmodel_contract import local

log = logging.getLogger(__name__)

UA = {"User-Agent": "worldmodel (personal research tool)"}
EMS_LIST = "https://mapping.emergency.copernicus.eu/activations/api/activations/"
EMS_DETAIL = "https://rapidmapping.emergency.copernicus.eu/backend/dashboard-api/public-activations/"
EMS_BUCKET = "https://rapidmapping-viewer.s3.eu-west-1.amazonaws.com"
EMS_PAGE = "https://mapping.emergency.copernicus.eu/activations/{code}/"
EMS_CATEGORIES = "fire,volcan,earthquake,mass,storm,flood,humanitarian,industrial,environment,other"
EMS_ATTRIBUTION = "Copernicus Emergency Management Service (© European Union)"
GDACS_SEARCH = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
HDX_SEARCH = "https://data.humdata.org/api/3/action/package_search"
MAXAR_CATALOG = "https://maxar-opendata.s3.amazonaws.com/events/catalog.json"
VANTOR_CATALOG = "https://vantor-opendata.s3.amazonaws.com/events/catalog.json"   # Maxar's programme under its new name
PLANET_CATALOG = "https://s3.us-west-2.amazonaws.com/us-west-2.opendata.source.coop/planet/disasterdata/catalog.json"
CERULEAN = "https://api.cerulean.skytruth.org/collections/public.slick_plus/items"
PC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
PC_TILE = "https://planetarycomputer.microsoft.com/api/data/v1/item/tiles/WebMercatorQuad/{z}/{x}/{y}@1x?collection={collection}&item={item}&{render}"
GIBS = "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/{layer}/default/{day}/GoogleMapsCompatible_Level{level}/{z}/{y}/{x}.{ext}"

# The pictures the app passes through, and how each is drawn.
RENDER = {
    "sentinel-2-l2a": "assets=visual&nodata=0",
    "sentinel-1-rtc": "assets=vv&rescale=0,0.3&nodata=0",
}
GIBS_LAYERS = {  # layer: (level, ext, label, max zoom)
    "MODIS_Terra_CorrectedReflectance_TrueColor": (9, "jpg", "NASA Terra true colour, 250 m", 9),
    "VIIRS_SNPP_CorrectedReflectance_TrueColor": (9, "jpg", "NASA VIIRS true colour, 250 m", 9),
    "VIIRS_SNPP_DayNightBand_ENCC": (8, "png", "NASA VIIRS night lights, 750 m", 8),
}
ITEM_RE = re.compile(r"^[A-Za-z0-9_.-]{6,120}$")

# What each EMS outline layer is, by the end of its name, and how to draw it.
EMS_LAYER_KINDS = {
    "observedEventA": ("Flooded, burnt or affected area seen", "fill", "#1c7ed6"),
    "maximumFloodExtentA": ("Largest flood extent seen", "fill", "#4dabf7"),
    "floodDepthA": ("Flood depth", "fill", "#1864ab"),
    "modelledEventA": ("Modelled (not seen) flood area", "fill", "#a5d8ff"),
    "builtUpP": ("Buildings, by damage", "point", "#e03131"),
    "builtUpA": ("Built-up areas, by damage", "fill", "#e03131"),
    "transportationL": ("Roads and railways, by damage", "line", "#f08c00"),
    "facilitiesP": ("Facilities, by damage", "point", "#ae3ec9"),
    "notAnalysedA": ("Not analysed (cloud or no picture)", "fill", "#868e96"),
    "hydrographyA": ("Rivers and lakes before", "fill", "#74c0fc"),
}

Get = Callable[[str, dict | None], object]


def _dir() -> Path:
    d = local.home() / "live" / "disasters"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get(url: str, params: dict | None = None, timeout: float = 40):
    import httpx

    with httpx.Client(timeout=timeout, headers=UA, follow_redirects=True) as client:
        return client.get(url, params=params)


def _json(url: str, params: dict | None = None, get: Get | None = None, timeout: float = 40):
    r = (get or (lambda u, p: _get(u, p, timeout)))(url, params)
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"{url.split('/')[2]} answered {getattr(r, 'status_code', '?')}")
    return r.json()


class _Kept:
    """Answers kept on disk for a while, so pages open at once and sources are asked rarely."""

    # After a failed ask with nothing kept to fall back on, wait this long before asking again, so a
    # source that is down or slow does not hold every map move for its full timeout.
    RETRY_AFTER = 300.0

    def __init__(self, name: str, keep: float) -> None:
        self.name, self.keep = name, keep
        self.lock = threading.Lock()
        self.failed: dict[str, tuple[float, Exception]] = {}

    def _fresh(self, f: Path, now: float) -> dict | None:
        if f.exists() and now - f.stat().st_mtime < self.keep:
            try:
                return json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        return None

    def get(self, key: str, make: Callable[[], dict], now: float | None = None) -> dict:
        now = now or time.time()
        f = _dir() / f"{self.name}-{re.sub(r'[^A-Za-z0-9_.-]', '_', key)[:80]}.json"
        got = self._fresh(f, now)
        if got is not None:
            return got
        with self.lock:
            got = self._fresh(f, now)  # another request may have asked while this one waited
            if got is not None:
                return got
            when, err = self.failed.get(key, (0.0, None))
            if err is not None and not f.exists() and time.time() - when < self.RETRY_AFTER:
                raise err
            try:
                out = make()
                self.failed.pop(key, None)
            except Exception as exc:  # noqa: BLE001 - an old answer is better than none
                self.failed[key] = (time.time(), exc)
                if f.exists():
                    try:
                        old = json.loads(f.read_text(encoding="utf-8"))
                        old["note"] = f"Kept from {datetime.fromtimestamp(f.stat().st_mtime):%d %b %H:%M}; asking again failed ({exc})."
                        return old
                    except (OSError, ValueError):
                        pass
                raise
            try:
                f.write_text(json.dumps(out), encoding="utf-8")
            except OSError:
                pass
            return out


_EMS_LIST = _Kept("ems-list", 3 * 3600)
_EMS_ONE = _Kept("ems", 6 * 3600)
_GDACS = _Kept("gdacs", 3600)
_UNOSAT = _Kept("unosat", 24 * 3600)
_MAXAR = _Kept("maxar", 7 * 86400)
_PICS = _Kept("pics", 12 * 3600)
_SLICKS = _Kept("slicks", 6 * 3600)


def _point(wkt: str | None) -> tuple[float, float] | None:
    m = re.search(r"POINT\s*\(\s*(-?[\d.]+)\s+(-?[\d.]+)", wkt or "")
    return (float(m.group(1)), float(m.group(2))) if m else None


def _bbox(wkt: str | None) -> list[float] | None:
    nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", (wkt or "").split("(", 1)[-1])]
    if len(nums) < 4:
        return None
    xs, ys = nums[0::2], nums[1::2]
    return [round(min(xs), 4), round(min(ys), 4), round(max(xs), 4), round(max(ys), 4)]


# ----------------------------------------------------------------------------- Copernicus EMS
def parse_ems_list(body: dict) -> list[dict]:
    out = []
    for a in (body or {}).get("results") or []:
        pt = _point(a.get("centroid"))
        out.append({"source": "ems", "id": a.get("code"), "code": a.get("code"), "name": a.get("name"),
                    "category": (a.get("category") or {}).get("name"), "kind": (a.get("category") or {}).get("slug"),
                    "countries": [c.get("short_name") or c.get("name") for c in a.get("countries") or []],
                    "when": (a.get("activationTime") or "")[:16], "updated": (a.get("lastUpdate") or "")[:16],
                    "closed": a.get("closed"), "phase": a.get("drmPhase"), "areas": a.get("n_aois"), "products": a.get("n_products"),
                    "lon": pt[0] if pt else None, "lat": pt[1] if pt else None, "about": a.get("search_snippet") or "",
                    "page": EMS_PAGE.format(code=a.get("code"))})
    return out


def ems_list(months: int = 6, get: Get | None = None, now: float | None = None) -> dict:
    """Copernicus EMS activations of the last months, newest first."""
    today = datetime.fromtimestamp(now or time.time(), UTC).date()
    first = (today.replace(day=1) - timedelta(days=31 * max(1, min(24, months)))).strftime("%Y-%m")

    def make() -> dict:
        rows, offset = [], 0
        while offset < 400:
            body = _json(EMS_LIST, {"categories": EMS_CATEGORIES, "activationTime": f"{first},{today}", "countries": "", "services": "",
                                    "closed": "", "q": "", "limit": 100, "offset": offset}, get)
            got = parse_ems_list(body)
            rows += got
            if not body.get("next") or not got:
                break
            offset += 100
        return {"rows": rows, "fetched": datetime.now(UTC).strftime("%Y-%m-%d %H:%M"), "attribution": EMS_ATTRIBUTION}
    return _EMS_LIST.get(f"{first}", make, now)


def parse_ems_detail(r: dict) -> dict:
    """One activation: its areas, each area's products (the pictures used, outline layers as
    vector tile addresses, counts) and links."""
    bucket = (r.get("aws_bucket") or EMS_BUCKET).rstrip("/")
    areas = []
    for a in r.get("aois") or []:
        prods = []
        for p in a.get("products") or []:
            layers = []
            for lyr in p.get("layers") or []:
                name = lyr.get("name") or ""
                if lyr.get("format") != "vt" or not name:
                    continue
                tail = re.sub(r"_v\d+_VT$", "", name.rsplit("/", 1)[-1]).rsplit("_", 1)[-1]
                label, draw, colour = EMS_LAYER_KINDS.get(tail, (tail, "fill", "#495057"))
                layers.append({"id": name.rsplit("/", 1)[-1], "what": tail, "label": label, "draw": draw, "colour": colour,
                               "tiles": f"{bucket}/{name}/{{z}}/{{x}}/{{y}}.pbf", "source_layer": "thefile"})
            pics = [{"sensor": i.get("sensorName"), "kind": i.get("sensorType"), "detail": i.get("resolutionClass"),
                     "taken": (i.get("acquisitionTime") or "")[:16]} for i in p.get("images") or []]
            counts = []
            for group, things in (p.get("stats") or {}).items():
                if not isinstance(things, dict):
                    continue
                for thing, v in things.items():
                    if not isinstance(v, dict) or group == "NA":
                        continue
                    counts.append({"group": group, "thing": None if thing == "None" else thing, "total": v.get("total"),
                                   "affected": v.get("affected"), "unit": v.get("unit") or ""})
            prods.append({"type": p.get("type"), "label": {"GRA": "Damage grading", "DEL": "Outline of what happened", "FEP": "First estimate",
                                                           "GRM": "Damage grading (monitoring)", "REF": "Reference map"}.get(p.get("type"), p.get("type")),
                          "monitoring": p.get("monitoringNumber") or 0, "pictures": pics, "layers": layers, "counts": counts,
                          "delivered": ((p.get("version") or {}).get("deliveryTime") or "")[:16], "download": p.get("downloadPath") or None})
        areas.append({"name": a.get("name"), "number": a.get("number"), "bbox": _bbox(a.get("extent")), "products": prods})
    pt = _point(r.get("centroid"))
    return {"source": "ems", "code": r.get("code"), "name": r.get("name"), "about": r.get("reason"),
            "category": r.get("category"), "sub": r.get("subCategory"), "event_time": (r.get("eventTime") or "")[:16],
            "when": (r.get("activationTime") or "")[:16], "gdacs": r.get("gdacsId"), "closed": r.get("closed"),
            "countries": [c.get("name") for c in r.get("countries") or []], "lon": pt[0] if pt else None, "lat": pt[1] if pt else None,
            "bbox": _bbox(r.get("extent")), "stats": {k: v for k, v in (r.get("stats") or {}).items() if v not in ("-", None)},
            "areas": areas, "report": r.get("reportLink"), "download_all": r.get("productsPath"),
            "page": EMS_PAGE.format(code=r.get("code")), "attribution": EMS_ATTRIBUTION}


def ems_one(code: str, get: Get | None = None) -> dict:
    if not re.match(r"^EMS[RN]\d{2,5}$", code or ""):
        raise ValueError("not a Copernicus EMS activation code (like EMSR934)")

    def make() -> dict:
        body = _json(EMS_DETAIL, {"code": code}, get)
        r = (body.get("results") or [body])[0] if isinstance(body, dict) else {}
        if not r.get("code"):
            raise RuntimeError("Copernicus EMS has no such activation")
        return parse_ems_detail(r)
    return _EMS_ONE.get(code, make)


# ----------------------------------------------------------------------------- GDACS
def parse_gdacs(body: dict) -> list[dict]:
    out = []
    for f in (body or {}).get("features") or []:
        p, g = f.get("properties") or {}, f.get("geometry") or {}
        if g.get("type") != "Point" or not g.get("coordinates"):
            continue
        out.append({"source": "gdacs", "id": f"{p.get('eventtype')}{p.get('eventid')}", "kind": p.get("eventtype"),
                    "name": p.get("name") or p.get("eventname") or p.get("htmldescription"), "alert": (p.get("alertlevel") or "").lower(),
                    "country": p.get("country"), "iso3": p.get("iso3"), "when": (p.get("fromdate") or "")[:16], "to": (p.get("todate") or "")[:16],
                    "lon": g["coordinates"][0], "lat": g["coordinates"][1], "severity": (p.get("severitydata") or {}).get("severitytext"),
                    "page": (p.get("url") or {}).get("report"), "event_id": p.get("eventid"), "episode": p.get("episodeid"),
                    "event_name": p.get("eventname")})
    return out


def gdacs_recent(days: int = 90, get: Get | None = None, now: float | None = None, levels: str = "orange;red",
                 kinds: str = "EQ;TC;FL;VO;WF;DR") -> dict:
    """GDACS events of the last days. levels "green;orange;red" also lists the small ones (a cyclone that
    only brushes a few islands is green), kinds narrows the list so the small ones do not crowd it out."""
    today = datetime.fromtimestamp(now or time.time(), UTC).date()

    def make() -> dict:
        body = _json(GDACS_SEARCH, {"eventlist": kinds, "alertlevel": levels,
                                    "fromDate": str(today - timedelta(days=days)), "toDate": str(today)}, get)
        return {"rows": parse_gdacs(body), "fetched": datetime.now(UTC).strftime("%Y-%m-%d %H:%M")}
    key = f"{days}-{today}" if (levels, kinds) == ("orange;red", "EQ;TC;FL;VO;WF;DR") else f"{days}-{kinds}-{levels}-{today}"
    return _GDACS.get(key, make, now)


GDACS_GEOMETRY = "https://www.gdacs.org/gdacsapi/api/polygons/getgeometry"
_STORM = _Kept("gdacs_storm", 3 * 3600)
STORM_CATEGORY = {  # GDACS's track labels (Saffir-Simpson style, from JTWC/NHC)
    "TD": "Tropical depression", "TS": "Tropical storm", "HU": "Cyclone (hurricane strength)", "H1": "Category 1", "H2": "Category 2",
    "H3": "Category 3", "H4": "Category 4", "H5": "Category 5", "STY": "Super typhoon", "TY": "Typhoon", "EX": "Extratropical", "LO": "Low",
}


def _unwrap(coords: list) -> list:
    """Longitudes made continuous along a line or ring, so a storm crossing 180 degrees is not drawn round the world."""
    out, prev = [], None
    for x, y, *_ in coords:
        if prev is not None:
            while x - prev > 180:
                x -= 360
            while prev - x > 180:
                x += 360
        out.append([round(x, 3), round(y, 3)])
        prev = x
    return out


def _thin(ring: list, most: int = 120) -> list:
    """A ring with at most about this many points (GDACS's circles have hundreds)."""
    if len(ring) <= most:
        return ring
    step = len(ring) / most
    out = [ring[int(i * step)] for i in range(most)]
    return out + [ring[0]]


def parse_storm(body: dict) -> dict:
    """A cyclone's GDACS geometry as four plain sets: the track (past and forecast lines with the strength),
    the track points (time), the forecast cone, and the areas the winds reached (60, 90, 120 km/h)."""
    track, points, cone, wind = [], [], [], []
    about: dict = {}
    for f in (body or {}).get("features") or []:
        p, g = f.get("properties") or {}, f.get("geometry") or {}
        cls, label, gt = str(p.get("Class") or ""), str(p.get("polygonlabel") or ""), g.get("type")
        if not about:
            about = {"name": p.get("name"), "source": p.get("source"), "from": p.get("fromdate"), "to": p.get("todate"),
                     "severity": (p.get("severitydata") or {}).get("severitytext"), "alert": (p.get("alertlevel") or "").lower() or None,
                     "page": (p.get("url") or {}).get("report"), "modified": p.get("datemodified")}
        if gt == "LineString" and cls.startswith("Line_"):
            track.append({"type": "Feature", "properties": {"cat": label, "cat_name": STORM_CATEGORY.get(label, label), "forecast": bool(p.get("forecast"))},
                          "geometry": {"type": "LineString", "coordinates": _unwrap(g["coordinates"])}})
        elif gt == "Polygon" and p.get("featuretype") == "PointRadii":
            ring = g["coordinates"][0] if g.get("coordinates") else []
            if not ring:
                continue
            ring = _unwrap(ring)
            x = sum(q[0] for q in ring) / len(ring)
            y = sum(q[1] for q in ring) / len(ring)
            points.append({"type": "Feature", "properties": {"label": label.replace(" UTC", ""), "key": p.get("key")},
                           "geometry": {"type": "Point", "coordinates": [round(x, 3), round(y, 3)]}})
        elif gt == "Polygon" and cls == "Poly_Cones":
            cone.append({"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [_thin(_unwrap(r), 400) for r in g["coordinates"]]}})
        elif gt in ("Polygon", "MultiPolygon") and cls in ("Poly_Green", "Poly_Orange", "Poly_Red") and not p.get("featuretype"):
            level = cls.split("_")[1].lower()
            polys = g["coordinates"] if gt == "MultiPolygon" else [g["coordinates"]]
            wind.append({"type": "Feature", "properties": {"level": level, "label": label},
                         "geometry": {"type": "MultiPolygon", "coordinates": [[_thin(_unwrap(r), 400) for r in poly] for poly in polys]}})
    # draw order: weakest wind first so the strongest sits on top
    wind.sort(key=lambda f: ["green", "orange", "red"].index(f["properties"]["level"]))
    points.sort(key=lambda f: str(f["properties"].get("key") or ""))
    fc = lambda feats: {"type": "FeatureCollection", "features": feats}  # noqa: E731
    return {**about, "track": fc(track), "points": fc(points), "cone": fc(cone) if cone else None, "wind": fc(wind)}


def gdacs_storm(event_id: int | str, episode: int | str, get: Get | None = None) -> dict:
    """A cyclone's track, forecast cone and wind areas from GDACS (from JTWC or NOAA's hurricane centre), kept 3 hours."""
    if not str(event_id).isdigit() or not str(episode).isdigit():
        raise ValueError("bad GDACS event")

    def make() -> dict:
        body = _json(GDACS_GEOMETRY, {"eventtype": "TC", "eventid": str(event_id), "episodeid": str(episode)}, get)
        got = parse_storm(body)
        got["fetched"] = datetime.now(UTC).strftime("%Y-%m-%d %H:%M")
        return got
    return _STORM.get(f"{event_id}-{episode}", make)


GDACS_KIND = {"EQ": "Earthquake", "TC": "Tropical cyclone", "FL": "Flood", "VO": "Volcano", "WF": "Wildfire", "DR": "Drought"}


def events(months: int = 6, get: Get | None = None, wait: float | None = None) -> dict:
    """GDACS orange and red events and Copernicus EMS activations together, newest first, each
    EMS activation tied to its GDACS event where EMS names it. wait: give up after this many
    seconds on a source still being read (it goes on in the background and is kept for next time)."""
    notes, ems_rows, gd_rows = [], [], []
    # asked side by side: one slow source should not add its wait to the other's
    pool = ThreadPoolExecutor(2)
    ems = pool.submit(ems_list, months, get)
    gd = pool.submit(gdacs_recent, min(365, months * 31), get)
    pool.shutdown(wait=False)
    end = None if wait is None else time.monotonic() + wait
    for name, job in (("Copernicus EMS", ems), ("GDACS", gd)):
        try:
            got = job.result(None if end is None else max(0.0, end - time.monotonic()))["rows"]
        except FutureTimeout:
            notes.append(f"{name} is slow to answer; its events show once it has (try again in a minute).")
            continue
        except Exception as exc:  # noqa: BLE001
            notes.append(f"{name} could not be read ({exc}).")
            continue
        if job is ems:
            ems_rows = got
        else:
            gd_rows = got
    rows = []
    for g in gd_rows:
        rows.append({**g, "label": f"{GDACS_KIND.get(g['kind'], g['kind'])}: {g['name']}"})
    for e in ems_rows:
        rows.append({**e, "label": e["name"]})
    rows.sort(key=lambda r: r.get("when") or "", reverse=True)
    return {"rows": rows, "notes": notes, "attribution": f"GDACS (EC JRC and UN OCHA); {EMS_ATTRIBUTION}"}


# ----------------------------------------------------------------------------- UNOSAT and Maxar
def unosat(country: str | None = None, get: Get | None = None) -> dict:
    """UNOSAT's latest assessments on HDX (damage, floods, ...), for one country's ISO3 or all."""
    key = (country or "all").lower()

    def make() -> dict:
        q = "organization:unosat" + (f" groups:{key}" if country else "")
        body = _json(HDX_SEARCH, {"q": q, "rows": 40, "sort": "metadata_created desc"}, get)
        rows = []
        for p in (body.get("result") or {}).get("results") or []:
            files = [{"name": r.get("name"), "format": r.get("format"), "url": r.get("url")} for r in p.get("resources") or []]
            rows.append({"source": "unosat", "id": p.get("name"), "title": p.get("title"), "when": (p.get("dataset_date") or "").strip("[]")[:10],
                         "countries": [g.get("title") or g.get("name") for g in p.get("groups") or []],
                         "damage": bool(re.search(r"damage|destroy", p.get("title") or "", re.I)),
                         "page": f"https://data.humdata.org/dataset/{p.get('name')}", "files": files[:6]})
        return {"rows": rows, "attribution": "UNOSAT (UNITAR), via the Humanitarian Data Exchange"}
    return _UNOSAT.get(key, make)


def maxar_events(get: Get | None = None) -> dict:
    """The events Maxar has released sharp pictures for (names and links)."""
    def make() -> dict:
        rows = []
        for catalog, bucket in ((VANTOR_CATALOG, "vantor-opendata"), (MAXAR_CATALOG, "maxar-opendata"), (PLANET_CATALOG, "planet")):
            try:
                body = _json(catalog, None, get)
            except Exception as exc:  # noqa: BLE001 - the other stores still list their events
                log.info("disasters: %s could not be read: %s", bucket, exc)
                continue
            for ln in body.get("links") or []:
                if ln.get("rel") != "child":
                    continue
                href = ln.get("href", "")
                slug = (href.split("/events/", 1)[1] if "/events/" in href else href).strip("./").split("/")[0]
                if slug:
                    rows.append({"id": slug, "title": (ln.get("title") or slug.replace("-", " ")).removeprefix("Planet Crisis Response \u2014 "),
                                 "page": f"https://source.coop/planet/disasterdata/{slug}" if bucket == "planet" else
                                 f"https://radiantearth.github.io/stac-browser/#/external/{bucket}.s3.amazonaws.com/events/{slug}/collection.json"})
        if not rows:
            raise RuntimeError("none of Vantor's, Maxar's and Planet's lists could be read")
        return {"rows": rows, "attribution": "Vantor (formerly Maxar) Open Data Program and Planet disaster data (CC BY-NC 4.0)"}
    return _MAXAR.get("all", make)


# ----------------------------------------------------------------------------- before and after pictures
def _iso(d: date) -> str:
    return d.strftime("%Y-%m-%dT00:00:00Z")


def _stac(post, body: dict) -> list[dict]:
    r = post(PC_STAC, body)
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"Planetary Computer's search answered {getattr(r, 'status_code', '?')}")
    return r.json().get("features") or []


def _post(url: str, body: dict):
    import httpx

    with httpx.Client(timeout=60, headers=UA) as client:
        return client.post(url, json=body)


def _covers(f: dict, lon: float, lat: float) -> bool:
    b = f.get("bbox") or [0, 0, 0, 0]
    return b[0] <= lon <= b[2] and b[1] <= lat <= b[3]


def pictures(lon: float, lat: float, day: str, post=None, today: date | None = None) -> dict:
    """Pictures of a place before and after a day: Sentinel-2 (clearest few in 45 days each side),
    Sentinel-1 radar (nearest each side), NASA true colour and night lights. Each is
    {id, label, when, side, kind, maxzoom, attribution, ai}; tiles come from /watch/pic."""
    d0 = date.fromisoformat(day[:10])
    today = today or datetime.now(UTC).date()
    post = post or _post
    lon, lat = round(lon, 3), round(lat, 3)

    def make() -> dict:
        box = [lon - 0.02, lat - 0.02, lon + 0.02, lat + 0.02]
        out, notes = [], []
        try:
            for side, a, b in (("before", d0 - timedelta(days=45), d0 - timedelta(days=1)), ("after", d0, min(today, d0 + timedelta(days=45)))):
                if a > today:
                    continue
                feats = _stac(post, {"collections": ["sentinel-2-l2a"], "bbox": box, "datetime": f"{_iso(a)}/{_iso(b + timedelta(days=1))}",
                                     "limit": 40, "query": {"eo:cloud_cover": {"lt": 60}}, "sortby": [{"field": "eo:cloud_cover", "direction": "asc"}]})
                feats = [f for f in feats if _covers(f, lon, lat)]
                best = sorted(feats, key=lambda f: ((f.get("properties") or {}).get("eo:cloud_cover", 100) // 10,
                                                    abs((date.fromisoformat(f["properties"]["datetime"][:10]) - d0).days)))[:3]
                for f in sorted(best, key=lambda f: f["properties"]["datetime"]):
                    p = f["properties"]
                    out.append({"id": f"s2:{f['id']}", "kind": "sentinel-2", "side": side, "when": p["datetime"][:10],
                                "label": f"{p['datetime'][:10]} · Sentinel-2 10 m, {round(p.get('eo:cloud_cover', 0))}% cloud in the scene",
                                "maxzoom": 15, "ai": True, "attribution": "Copernicus Sentinel-2 (ESA), via Microsoft Planetary Computer"})
        except Exception as exc:  # noqa: BLE001
            notes.append(f"Sentinel-2 pictures could not be listed ({exc}).")
        try:
            for side, a, b, order in (("before", d0 - timedelta(days=24), d0 - timedelta(days=1), "desc"), ("after", d0, min(today, d0 + timedelta(days=24)), "asc")):
                if a > today:
                    continue
                feats = _stac(post, {"collections": ["sentinel-1-rtc"], "bbox": box, "datetime": f"{_iso(a)}/{_iso(b + timedelta(days=1))}",
                                     "limit": 10, "sortby": [{"field": "datetime", "direction": order}]})
                feats = [f for f in feats if _covers(f, lon, lat)][:1]
                for f in feats:
                    w = f["properties"]["datetime"]
                    out.append({"id": f"s1:{f['id']}", "kind": "sentinel-1", "side": side, "when": w[:10],
                                "label": f"{w[:10]} · Sentinel-1 radar 10 m (sees through cloud; water shows black)",
                                "maxzoom": 15, "ai": True, "attribution": "Copernicus Sentinel-1 (ESA), radar terrain corrected, via Microsoft Planetary Computer"})
        except Exception as exc:  # noqa: BLE001
            notes.append(f"Sentinel-1 radar pictures could not be listed ({exc}).")
        for side, days in (("before", (-2,)), ("after", (1, 2))):
            for k in days:
                dd = d0 + timedelta(days=k)
                if dd >= today:
                    continue
                for layer in ("VIIRS_SNPP_CorrectedReflectance_TrueColor", "VIIRS_SNPP_DayNightBand_ENCC"):
                    level, _ext, label, mz = GIBS_LAYERS[layer]
                    out.append({"id": f"gibs:{layer}:{dd}", "kind": "night" if "Night" in layer else "truecolour", "side": side, "when": str(dd),
                                "label": f"{dd} · {label}", "maxzoom": mz, "ai": True, "attribution": "NASA EOSDIS GIBS"})
        try:  # Maxar's very sharp pictures, where Maxar has released some for this place (from the app's index)
            from worldmodel_contract import local

            from worldmodel_api import maxar
            if local.load_settings().get("maxar_on", True):
                out += maxar.for_event(lon, lat, str(d0))
        except Exception as exc:  # noqa: BLE001
            notes.append(f"Maxar's pictures could not be looked up ({exc}).")
        out.sort(key=lambda p: (p["when"], p["kind"]))
        return {"lon": lon, "lat": lat, "day": str(d0), "pictures": out, "notes": notes}
    # an answer about days still to come is kept only a few hours
    return _PICS.get(f"{lon}_{lat}_{d0}", make)


def tile_url(src: str, z: int, x: int, y: int) -> tuple[str, int]:
    """The upstream address of one picture tile, and the picture's max zoom; ValueError for
    anything that isn't one of the picture kinds above (no open passing-through)."""
    kind, _, rest = src.partition(":")
    if kind == "maxar":
        from worldmodel_contract.aerials import MAXAR_MAXZOOM, maxar_src_ok

        from worldmodel_api import maxar
        if not maxar_src_ok(rest):
            raise ValueError("bad picture id")
        return "", int((maxar._picture(rest) or {}).get("maxzoom") or MAXAR_MAXZOOM)
    if kind in ("s2", "s1"):
        if not ITEM_RE.match(rest):
            raise ValueError("bad picture id")
        coll = "sentinel-2-l2a" if kind == "s2" else "sentinel-1-rtc"
        return PC_TILE.format(z=z, x=x, y=y, collection=coll, item=rest, render=RENDER[coll]), 15
    if kind == "gibs":
        layer, _, day = rest.partition(":")
        if layer not in GIBS_LAYERS or not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
            raise ValueError("bad picture id")
        level, ext, _label, mz = GIBS_LAYERS[layer]
        return GIBS.format(layer=layer, day=day, level=level, ext=ext, z=z, x=x, y=y), mz
    raise ValueError("unknown picture kind")


_tile_mem: dict[str, tuple[float, bytes, str]] = {}
_tile_lock = threading.Lock()


def tile(src: str, z: int, x: int, y: int, get: Get | None = None) -> tuple[bytes, str] | None:
    """One picture tile (bytes, content type), or None where there is none."""
    url, mz = tile_url(src, z, x, y)
    if z > mz:
        return None
    if src.startswith("maxar:"):
        from worldmodel_api import maxar
        return maxar.tile(src.split(":", 1)[1], z, x, y)
    with _tile_lock:
        hit = _tile_mem.get(url)
    if hit and time.time() - hit[0] < 3600:
        return hit[1], hit[2]
    r = (get or (lambda u, p: _get(u, p, 30)))(url, None)
    ctype = (getattr(r, "headers", {}) or {}).get("content-type", "")
    if getattr(r, "status_code", 0) != 200 or not ctype.startswith("image/"):
        return None
    with _tile_lock:
        _tile_mem[url] = (time.time(), r.content, ctype)
        if len(_tile_mem) > 600:
            for k in sorted(_tile_mem, key=lambda k: _tile_mem[k][0])[:200]:
                _tile_mem.pop(k, None)
    return r.content, ctype


def pair(lon: float, lat: float, zoom: int, a: dict, b: dict, size: int = 512) -> dict:
    """Two of these pictures side by side, labelled, as one JPEG for the local AI."""
    import base64
    import io

    from PIL import Image, ImageDraw

    from worldmodel_api import spotting

    pics, km = [], 1.0
    for p in (a, b):
        _url, mz = tile_url(p["id"], 0, 0, 0)
        got = spotting.picture(lon, lat, max(12, min(zoom, mz)) if p["id"].startswith("maxar:") else min(zoom, mz), size, set_id="satellite",
                               fetch=lambda _s, z, x, y, _t, src=p["id"]: tile(src, z, x, y))
        if not got:
            raise RuntimeError(f"no picture could be had for {p.get('label', p['id'])}")
        pics.append(Image.open(io.BytesIO(got[0])).convert("RGB"))
        km = got[1]["km"]
    bar = 30
    canvas = Image.new("RGB", (size * 2 + 8, size + bar), (255, 255, 255))
    d = ImageDraw.Draw(canvas)
    for i, (im, p) in enumerate(zip(pics, (a, b))):
        canvas.paste(im, (i * (size + 8), bar))
        d.text((i * (size + 8) + 6, 8), f"{'BEFORE' if i == 0 else 'AFTER'}: {p.get('label', p['id'])}"[:90], fill=(0, 0, 0))
    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=88)
    return {"km": km, "picture": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}


# ----------------------------------------------------------------------------- oil slicks (SkyTruth Cerulean)
def _wkt_geometry(wkt: str) -> dict | None:
    try:
        from shapely import wkt as swkt
        from shapely.geometry import mapping

        return mapping(swkt.loads(wkt.split(";", 1)[-1]).simplify(0.002))
    except Exception:  # noqa: BLE001
        return None


def parse_slicks(body) -> list[dict]:
    """Cerulean's answer (GeoJSON features, or rows with the shape as WKT) as GeoJSON features."""
    rows = body.get("features") if isinstance(body, dict) else body if isinstance(body, list) else []
    out = []
    for r in rows or []:
        p = (r.get("properties") or {}) if r.get("type") == "Feature" else r
        g = r.get("geometry") if r.get("type") == "Feature" else None
        if isinstance(p.get("geometry"), str):
            g = _wkt_geometry(p["geometry"])
        elif isinstance(g, str):
            g = _wkt_geometry(g)
        if not isinstance(g, dict):
            continue
        conf = p.get("machine_confidence")
        conf = float(conf) if isinstance(conf, (int, float)) else None
        sure = None if conf is None else "high" if conf >= 0.9 else "medium" if conf >= 0.7 else "low"
        has_source = bool(p.get("source_type_1_ids") or p.get("source_type_2_ids") or p.get("source_type_3_ids"))
        reasons = [f"Cerulean's model was {round(conf * 100)}% sure it is a slick" if conf is not None else "no model score given"]
        if p.get("hitl_cls_name"):
            reasons.append(f"a person at SkyTruth checked it: {p['hitl_cls_name']}")
        if has_source:
            reasons.append("Cerulean names likely sources (ships or rigs) on its page")
        out.append({"type": "Feature", "geometry": g,
                    "properties": {"id": str(p.get("id") or p.get("itemId")), "when": str(p.get("slick_timestamp") or "")[:16],
                                   "area_km2": round((p.get("area") or 0) / 1e6, 2), "length_km": round((p.get("length") or 0) / 1000, 1),
                                   "confidence": sure, "score": conf, "checked": p.get("hitl_cls_name"), "has_source": has_source,
                                   "reasons": " · ".join(reasons), "scene": p.get("s1_scene_id"),
                                   "page": p.get("slick_url") or f"https://cerulean.skytruth.org/slicks/{p.get('id')}",
                                   "colour": {"high": "#212529", "medium": "#495057", "low": "#adb5bd"}.get(sure or "low")}})
    return out


def slicks(west: float, south: float, east: float, north: float, days: int = 60, on: bool = True, get: Get | None = None,
           now: float | None = None) -> dict:
    empty = {"type": "FeatureCollection", "features": [], "attribution": "Oil slicks: SkyTruth Cerulean (CC BY 4.0), Sentinel-1 (Copernicus)"}
    if not on:
        return {**empty, "note": "Oil slicks are switched off (Settings > Satellite)."}
    if (east - west) * (north - south) > 900:
        return {**empty, "note": "Zoom in to about a region (30 x 30 degrees or less) to see oil slicks."}
    bx = [max(-180, math.floor(west)), max(-85, math.floor(south)), min(180, math.ceil(east)), min(85, math.ceil(north))]
    end = datetime.fromtimestamp(now or time.time(), UTC)
    start = end - timedelta(days=max(1, min(365, days)))

    def make() -> dict:
        body = _json(CERULEAN, {"bbox": ",".join(str(v) for v in bx), "datetime": f"{start:%Y-%m-%dT00:00:00Z}/{end:%Y-%m-%dT23:59:59Z}",
                                "limit": 500, "sortby": "-slick_timestamp"}, get, timeout=90)
        feats = parse_slicks(body)
        return {**empty, "features": feats, "count": len(feats),
                "note": f"{len(feats):,} possible slicks in the last {days} days (Cerulean). Dark patches in radar can also be calm water, "
                        "algae or rain; the darker the outline, the surer Cerulean's model was."}
    try:
        return _SLICKS.get(f"{'_'.join(str(v) for v in bx)}_{days}_{end:%Y%m%d}", make, now)
    except Exception as exc:  # noqa: BLE001
        return {**empty, "error": f"SkyTruth Cerulean could not be read ({exc}); it can be slow, try again later."}


# ----------------------------------------------------------------------------- the events layer
# The map layer answers within this many seconds even when GDACS or Copernicus is slow.
LAYER_WAIT = 15.0


def events_layer(on: bool = True, months: int = 3, wait: float | None = None) -> dict:
    """The Events list as map points: GDACS events and EMS activations."""
    empty = {"type": "FeatureCollection", "features": []}
    if not on:
        return {**empty, "note": "Disasters and events are switched off (Settings > Satellite)."}
    got = events(months, wait=LAYER_WAIT if wait is None else wait)
    feats = []
    for r in got["rows"]:
        if r.get("lon") is None:
            continue
        colour = {"red": "#c92a2a", "orange": "#f08c00"}.get(r.get("alert") or "", "#1971c2" if r["source"] == "ems" else "#868e96")
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
                      "properties": {"id": r["id"], "source": r["source"], "label": r["label"], "kind": r.get("category") or GDACS_KIND.get(r.get("kind"), r.get("kind")),
                                     "when": r.get("when"), "alert": r.get("alert"), "colour": colour, "page": r.get("page"),
                                     "country": r.get("country") or ", ".join(r.get("countries") or [])}})
    return {**empty, "features": feats, "note": " ".join(got["notes"]) or None, "attribution": got["attribution"]}
