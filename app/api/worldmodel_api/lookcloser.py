"""Look closer at a place: street-level photos, wildlife seen lately and radio stations, each for
the area in view of the map.

- Street photos: Panoramax (keyless, the open street photo commons, CC BY-SA), and Mapillary too
  when MAPILLARY_TOKEN is set (a free token; it covers New Zealand best). Only from about a town's
  zoom (small windows), at most every few minutes for the same area.
- Wildlife: iNaturalist observations with a photo from the last 48 hours (whales and dolphins 7
  days), research grade and needs ID, by group; plants and fungi only when switched on. Rare
  species come with the blurred spot iNaturalist gives them.
- Radio: the Radio Browser directory (public domain) of stations with a place, read once a week
  and kept in var/live/radio. Streams come from each station and play only when asked.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Callable

from worldmodel_contract import local

UA = {"User-Agent": "worldmodel (personal research tool)"}


def _get_json(url: str, params: dict | None = None, timeout: float = 30) -> object:
    import httpx

    with httpx.Client(timeout=timeout, headers=UA, follow_redirects=True) as client:
        r = client.get(url, params=params)
        r.raise_for_status()
        return r.json()


def _key(west: float, south: float, east: float, north: float, step: float) -> tuple:
    return tuple(round(v / step) for v in (west, south, east, north))


def _wrap(lon: float) -> float:
    return ((lon + 180) % 360) - 180


def _boxes(west: float, south: float, east: float, north: float) -> list[tuple[float, float, float, float]]:
    """The window as one or two boxes inside -180..180 (a window across the dateline is split)."""
    if east - west >= 360:
        return [(-180, south, 180, north)]
    w, e = _wrap(west), _wrap(east)
    return [(w, south, e, north)] if w <= e else [(w, south, 180, north), (-180, south, e, north)]


def _shift(lon: float, west: float, east: float) -> float | None:
    for s in (0, -360, 360):
        if west <= lon + s <= east:
            return lon + s
    return None


class _Cached:
    """Answers kept a while by window, so moving the map back and forth asks nobody again."""

    def __init__(self, keep: float, size: int = 60) -> None:
        self.keep, self.size = keep, size
        self.lock = threading.Lock()
        self.got: dict[tuple, tuple[float, dict]] = {}

    def get(self, key: tuple) -> dict | None:
        with self.lock:
            hit = self.got.get(key)
            return hit[1] if hit and time.time() - hit[0] < self.keep else None

    def put(self, key: tuple, value: dict) -> None:
        with self.lock:
            self.got[key] = (time.time(), value)
            if len(self.got) > self.size:
                for k in sorted(self.got, key=lambda k: self.got[k][0])[: len(self.got) - self.size]:
                    self.got.pop(k, None)


# ----------------------------------------------------------------------------- street photos
PANORAMAX = "https://api.panoramax.xyz/api/search"
MAPILLARY = "https://graph.mapillary.com/images"
PHOTO_MAX_DEG2 = 0.08   # the window must be this small (about a town) before photos are asked for


def panoramax_points(body: dict) -> list[dict]:
    out = []
    for f in (body or {}).get("features") or []:
        g = f.get("geometry") or {}
        if g.get("type") != "Point":
            continue
        p = f.get("properties") or {}
        a = f.get("assets") or {}
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(g["coordinates"][0], 6), round(g["coordinates"][1], 6)]},
                    "properties": {"id": f"pmx:{f.get('id')}", "source": "Panoramax", "taken": (p.get("datetimetz") or p.get("datetime") or "")[:16],
                                   "facing": p.get("view:azimuth"), "by": p.get("geovisio:producer"), "licence": p.get("license"),
                                   "thumb": (a.get("thumb") or {}).get("href") or p.get("geovisio:thumbnail"),
                                   "picture": (a.get("sd") or {}).get("href") or (a.get("hd") or {}).get("href"),
                                   "big": (a.get("hd") or {}).get("href") or (a.get("sd") or {}).get("href"),
                                   "page": f"https://api.panoramax.xyz/#focus=pic&pic={f.get('id')}&map=17/{g['coordinates'][1]}/{g['coordinates'][0]}"}})
    return out


def mapillary_points(body: dict) -> list[dict]:
    out = []
    for r in (body or {}).get("data") or []:
        g = r.get("geometry") or {}
        if g.get("type") != "Point":
            continue
        taken = r.get("captured_at")
        when = datetime.fromtimestamp(taken / 1000, UTC).strftime("%Y-%m-%dT%H:%M") if isinstance(taken, (int, float)) else ""
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(g["coordinates"][0], 6), round(g["coordinates"][1], 6)]},
                    "properties": {"id": f"mly:{r.get('id')}", "source": "Mapillary", "taken": when, "facing": r.get("compass_angle"),
                                   "licence": "CC BY-SA 4.0", "thumb": r.get("thumb_256_url") or r.get("thumb_1024_url"),
                                   "picture": r.get("thumb_1024_url"), "big": r.get("thumb_2048_url") or r.get("thumb_1024_url"), "page": f"https://www.mapillary.com/app/?pKey={r.get('id')}"}})
    return out


class StreetPhotos:
    def __init__(self, fetch_json: Callable[..., object] | None = None) -> None:
        self.fetch_json = fetch_json or _get_json
        self.cache = _Cached(600)

    def get(self, west: float, south: float, east: float, north: float, on: bool = True, token: str | None = None) -> dict:
        if not on:
            return {"type": "FeatureCollection", "features": [], "error": "Street photos are switched off in Settings > Map."}
        if (east - west) * (north - south) > PHOTO_MAX_DEG2:
            return {"type": "FeatureCollection", "features": [], "count": 0, "note": "Zoom in to about a town to see street photos."}
        key = _key(west, south, east, north, 0.002)
        if (hit := self.cache.get(key)) is not None:
            return hit
        token = token if token is not None else os.environ.get("MAPILLARY_TOKEN", "")
        feats, errors = [], []
        for w, s, e, n in _boxes(west, south, east, north):
            try:
                feats += panoramax_points(self.fetch_json(PANORAMAX, {"bbox": f"{w},{s},{e},{n}", "limit": 400}))  # type: ignore[arg-type]
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Panoramax did not answer ({exc.__class__.__name__})")
            if token:
                try:
                    feats += mapillary_points(self.fetch_json(MAPILLARY, {"access_token": token, "bbox": f"{w},{s},{e},{n}", "limit": 400,
                                                                          "fields": "id,geometry,captured_at,compass_angle,thumb_256_url,thumb_1024_url,thumb_2048_url"}))  # type: ignore[arg-type]
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"Mapillary did not answer ({exc.__class__.__name__})")
        for f in feats:
            lon = _shift(f["geometry"]["coordinates"][0], west, east)
            if lon is not None:
                f["geometry"]["coordinates"][0] = lon
        out = {"type": "FeatureCollection", "features": feats, "count": len(feats), "source": "Panoramax" + (" and Mapillary" if token else "")}
        if errors:
            out["note"] = "; ".join(errors)
        if not feats and not errors:
            out["note"] = "No street photos here yet." + ("" if token else " A free MAPILLARY_TOKEN adds Mapillary's (Settings > Keys).")
        if not errors:
            self.cache.put(key, out)
        return out


# ----------------------------------------------------------------------------- wildlife
INAT = "https://api.inaturalist.org/v1/observations"
CETACEA = 152871
WILD_MAX_DEG2 = 900     # about 30° by 30°: bigger windows only show the note
GROUP_OF = {"Aves": "birds", "Mammalia": "mammals", "Reptilia": "reptiles", "Amphibia": "reptiles", "Actinopterygii": "sealife",
            "Mollusca": "sealife", "Animalia": "sealife", "Chromista": "sealife", "Protozoa": "sealife", "Insecta": "insects",
            "Arachnida": "insects", "Plantae": "plants", "Fungi": "plants"}
WILD_GROUPS = {"birds": ("Birds", "#1c7ed6"), "mammals": ("Mammals", "#c92a2a"), "whales": ("Whales and dolphins", "#5f3dc4"),
               "sealife": ("Fish, shellfish and other sea life", "#0ca678"), "reptiles": ("Reptiles and amphibians", "#66a80f"),
               "insects": ("Insects and spiders", "#f08c00"), "plants": ("Plants and fungi", "#2b8a3e")}


def inat_points(body: dict, whales: bool = False) -> list[dict]:
    out = []
    for o in (body or {}).get("results") or []:
        loc = o.get("location")
        if not loc or "," not in str(loc):
            continue
        lat, lon = (float(x) for x in str(loc).split(",")[:2])
        t = o.get("taxon") or {}
        group = "whales" if whales else GROUP_OF.get(t.get("iconic_taxon_name") or "", "sealife")
        photos = o.get("photos") or []
        thumb = (photos[0].get("url") or "") if photos else ""
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 5), round(lat, 5)]},
                    "properties": {"id": o.get("id"), "group": group, "group_label": WILD_GROUPS[group][0], "colour": WILD_GROUPS[group][1],
                                   "name": t.get("preferred_common_name") or t.get("name") or o.get("species_guess") or "Unknown",
                                   "latin": t.get("name"), "seen": o.get("time_observed_at") or o.get("observed_on"),
                                   "place": o.get("place_guess"), "by": (o.get("user") or {}).get("login"), "grade": o.get("quality_grade"),
                                   "licence": photos[0].get("license_code") if photos else None, "obscured": bool(o.get("obscured")),
                                   "thumb": thumb, "picture": thumb.replace("/square.", "/medium.") if thumb else None,
                                   "page": o.get("uri") or f"https://www.inaturalist.org/observations/{o.get('id')}"}})
    return out


class Wildlife:
    def __init__(self, fetch_json: Callable[..., object] | None = None) -> None:
        self.fetch_json = fetch_json or _get_json
        self.cache = _Cached(900)

    def get(self, west: float, south: float, east: float, north: float, on: bool = True, plants: bool = False,
            now: datetime | None = None) -> dict:
        if not on:
            return {"type": "FeatureCollection", "features": [], "error": "Wildlife is switched off in Settings > Climate."}
        if (east - west) * (north - south) > WILD_MAX_DEG2:
            return {"type": "FeatureCollection", "features": [], "count": 0, "note": "Zoom in to about a country to see wildlife seen lately."}
        key = (*_key(west, south, east, north, 0.25), plants)
        if (hit := self.cache.get(key)) is not None:
            return hit
        now = now or datetime.now(UTC)
        d2, d7 = (now - timedelta(days=2)).date().isoformat(), (now - timedelta(days=7)).date().isoformat()
        feats, errors = [], []
        for w, s, e, n in _boxes(west, south, east, north):
            box = {"swlng": w, "swlat": s, "nelng": e, "nelat": n, "photos": "true", "quality_grade": "research,needs_id",
                   "per_page": 200, "order_by": "observed_on", "order": "desc"}
            if not plants:
                box["iconic_taxa"] = "Aves,Mammalia,Reptilia,Amphibia,Actinopterygii,Mollusca,Animalia,Insecta,Arachnida"
            try:
                feats += [f for f in inat_points(self.fetch_json(INAT, {**box, "d1": d2})) if f["properties"]["group"] != "whales"]  # type: ignore[arg-type]
                time.sleep(0.5)  # iNaturalist asks for about one request a second
                whales = inat_points(self.fetch_json(INAT, {**{k: v for k, v in box.items() if k != "iconic_taxa"}, "d1": d7, "taxon_id": CETACEA}), whales=True)  # type: ignore[arg-type]
                seen = {f["properties"]["id"] for f in whales}
                feats = [f for f in feats if f["properties"]["id"] not in seen] + whales
            except Exception as exc:  # noqa: BLE001
                errors.append(f"iNaturalist did not answer ({exc.__class__.__name__})")
        for f in feats:
            lon = _shift(f["geometry"]["coordinates"][0], west, east)
            if lon is not None:
                f["geometry"]["coordinates"][0] = lon
        out = {"type": "FeatureCollection", "features": feats, "count": len(feats), "source": "iNaturalist",
               "groups": {k: v[0] for k, v in WILD_GROUPS.items() if plants or k != "plants"}}
        if errors:
            out["note"] = "; ".join(errors)
        elif len(feats) >= 200:
            out["note"] = "The latest 200 sightings here (zoom in for more)."
        if not errors:
            self.cache.put(key, out)
        return out


# ----------------------------------------------------------------------------- radio
RADIO_HOSTS = ["https://de1.api.radio-browser.info", "https://fi1.api.radio-browser.info", "https://de2.api.radio-browser.info"]
RADIO_KEEP = 7 * 86400
RADIO_LIMIT = 1500
RADIO_FIELDS = ("stationuuid", "name", "url_resolved", "homepage", "favicon", "tags", "country", "countrycode", "state", "language",
                "codec", "bitrate", "votes", "geo_lat", "geo_long", "hls")


def radio_rows(body: list) -> list[dict]:
    out = []
    for r in body or []:
        lat, lon = r.get("geo_lat"), r.get("geo_long")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or not r.get("url_resolved"):
            continue
        if r.get("lastcheckok") == 0:
            continue
        out.append({k: r.get(k) for k in RADIO_FIELDS})
    out.sort(key=lambda r: -(r.get("votes") or 0))
    return out


class Radio:
    def __init__(self, folder: Path | None = None, fetch_json: Callable[..., object] | None = None) -> None:
        self.folder = folder
        self.fetch_json = fetch_json or _get_json
        self.lock = threading.Lock()
        self.rows: list[dict] | None = None
        self.read_at = 0.0
        self.loading = False
        self.error: str | None = None

    def _file(self) -> Path:
        return (self.folder or local.home() / "live" / "radio") / "stations.json"

    def _load(self) -> None:
        f = self._file()
        rows = None
        try:
            if f.exists() and time.time() - f.stat().st_mtime < RADIO_KEEP:
                rows = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows = None
        if rows is None:
            for host in RADIO_HOSTS:
                try:
                    body = self.fetch_json(f"{host}/json/stations/search", {"has_geo_info": "true", "hidebroken": "true", "limit": 100000}, 120)
                    rows = radio_rows(body)  # type: ignore[arg-type]
                    if rows:
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
                        self.error = None
                        break
                except Exception as exc:  # noqa: BLE001 - the next mirror
                    self.error = f"Radio Browser did not answer ({exc.__class__.__name__})"
            if rows is None:
                try:
                    rows = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    rows = []
        with self.lock:
            self.rows, self.read_at, self.loading = rows, time.time(), False

    def get(self, west: float, south: float, east: float, north: float, on: bool = True, wait: bool = False) -> dict:
        if not on:
            return {"type": "FeatureCollection", "features": [], "error": "Radio is switched off in Settings > Map."}
        with self.lock:
            due = (self.rows is None or time.time() - self.read_at > RADIO_KEEP) and not self.loading
            if due:
                self.loading = True
            rows = self.rows
        if due:
            if wait:
                self._load()
            else:
                threading.Thread(target=self._load, daemon=True, name="radio-browser").start()
            with self.lock:
                rows = self.rows
        if rows is None:
            return {"type": "FeatureCollection", "features": [], "count": 0, "updating": True, "retry_in": 5,
                    "note": "Reading Radio Browser's list of stations (once a week)…"}
        feats = []
        for r in rows:
            lon = _shift(float(r["geo_long"]), west, east)
            if lon is None or not (south <= float(r["geo_lat"]) <= north):
                continue
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 4), round(float(r["geo_lat"]), 4)]},
                          "properties": {"id": r["stationuuid"], "name": (r.get("name") or "").strip() or "Station", "stream": r.get("url_resolved"),
                                         "homepage": r.get("homepage"), "favicon": r.get("favicon"), "tags": r.get("tags"), "country": r.get("country"),
                                         "place": r.get("state"), "language": r.get("language"), "codec": r.get("codec"),
                                         "bitrate": r.get("bitrate"), "votes": r.get("votes"), "hls": r.get("hls")}})
            if len(feats) >= RADIO_LIMIT:
                break
        out = {"type": "FeatureCollection", "features": feats, "count": len(feats), "source": "Radio Browser"}
        if len(feats) >= RADIO_LIMIT:
            out["note"] = f"The {RADIO_LIMIT} best-liked stations in view; zoom in for the rest."
        if self.error and not rows:
            out["error"] = self.error
        return out


PHOTOS = StreetPhotos()
WILDLIFE = Wildlife()
RADIO = Radio()
