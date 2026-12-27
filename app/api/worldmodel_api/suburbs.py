"""Suburbs inside a city: outlines and census figures, read once per city and kept.

New Zealand's come from Stats NZ's 2023 Census map services (three asks per city: people, work and
income, homes), England and Wales's from the ONS MSOA outlines and the 2021 Census through Nomis.
What each figure is and where it lives is in worldmodel_contract.suburbs. A city's answer is saved
as <data folder>/cities/suburbs/<city_id>.json and read again after suburbs.KEEP_DAYS.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import httpx
from shapely.geometry import shape

from worldmodel_contract import local
from worldmodel_contract import suburbs as S

log = logging.getLogger(__name__)
UA = {"User-Agent": "worldmodel (personal research tool)"}
PAGE = 2000

_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()
_fields: dict[str, list[dict]] = {}   # layer path -> its fields, read once per run


class NotCovered(Exception):
    """The city's country has no suburb source yet."""


def folder() -> Path:
    p = local.home() / "cities" / "suburbs"
    p.mkdir(parents=True, exist_ok=True)
    return p


# ----------------------------------------------------------------------------- Stats NZ
def field_map(fields: list[dict], layer: str) -> dict[str, tuple[str, str | None]]:
    """measure id -> (column, divisor column or None) for one layer, found by the columns' aliases."""
    after = []
    for f in fields:
        alias = str(f.get("alias") or "")
        i = alias.find("Year: ")
        if i >= 0:
            after.append((f["name"], alias[i + 6:]))

    def find(pattern: str) -> str | None:
        rx = re.compile(pattern)
        return next((name for name, text in after if rx.search(text)), None)

    out: dict[str, tuple[str, str | None]] = {}
    for mid, (_, _, _, _, lay, num, den) in S.NZ_MEASURES.items():
        if lay != layer:
            continue
        col = find(num)
        if not col:
            log.warning("suburbs: Stats NZ layer %s has no column for %s", layer, mid)
            continue
        dcol = find(den) if den else None
        if den and not dcol:
            continue
        out[mid] = (col, dcol)
    return out


def _layer_fields(client: httpx.Client, path: str) -> list[dict]:
    if path not in _fields:
        r = client.get(f"{S.STATSNZ}/{path}", params={"f": "json"})
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            raise ValueError(f"Stats NZ: {body['error'].get('message')}")
        _fields[path] = body.get("fields") or []
    return _fields[path]


def _query(client: httpx.Client, base: str, path: str, bbox: tuple[float, float, float, float], out_fields: list[str],
           geometry: bool) -> list[dict]:
    """Every feature of an ArcGIS layer touching a box, as GeoJSON features, a page at a time."""
    feats: list[dict] = []
    offset = 0
    while True:
        params = {"where": "1=1", "geometry": ",".join(f"{v:.5f}" for v in bbox), "geometryType": "esriGeometryEnvelope",
                  "inSR": "4326", "spatialRel": "esriSpatialRelIntersects", "outFields": ",".join(out_fields),
                  "returnGeometry": "true" if geometry else "false", "outSR": "4326",
                  # GeoJSON answers without geometry come back with every value empty (an ArcGIS Online fault)
                  "f": "geojson" if geometry else "json",
                  "resultOffset": str(offset), "resultRecordCount": str(PAGE)}
        if geometry:
            params.update(maxAllowableOffset="0.0001", geometryPrecision="5")
        r = client.get(f"{base}/{path}/query", params=params)
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            raise ValueError(f"{base.split('/')[2]}: {body['error'].get('message')}")
        page = body.get("features") or []
        feats += page if geometry else [{"type": "Feature", "geometry": None, "properties": f.get("attributes") or {}} for f in page]
        if len(page) < PAGE and not body.get("exceededTransferLimit"):
            return feats
        offset += len(page)


def _by_codes(client: httpx.Client, path: str, codes: list[str], out_fields: list[str]) -> list[dict]:
    """Rows of a Stats NZ layer for the SA2 codes given (no outlines), 200 codes an ask, sent as a form
    (a list that long in the address is turned away)."""
    feats: list[dict] = []
    for i in range(0, len(codes), 200):
        part = [c for c in codes[i:i + 200] if c.isdigit()]
        if not part:
            continue
        r = client.post(f"{S.STATSNZ}/{path}/query", data={
            "where": f"{S.NZ_CODE} IN ({','.join(repr(c) for c in part)})", "outFields": ",".join(out_fields),
            "returnGeometry": "false", "f": "json", "resultRecordCount": str(PAGE)})
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            raise ValueError(f"Stats NZ: {body['error'].get('message')}")
        feats += [{"type": "Feature", "geometry": None, "properties": f.get("attributes") or {}} for f in body.get("features") or []]
    return feats


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and x > -998 else None  # Stats NZ marks suppressed cells -999 / -997


def nz_suburbs(client: httpx.Client, lat: float, lon: float, km: float) -> list[dict]:
    bbox = S.box(lat, lon, km)
    rows: dict[str, dict] = {}
    geoms: dict[str, dict] = {}
    for layer, (path, drawn) in S.NZ_LAYERS.items():
        fmap = field_map(_layer_fields(client, path), layer)
        cols = sorted({c for pair in fmap.values() for c in pair if c})
        extra = [S.NZ_NAME, S.NZ_LAND] if drawn else []
        got = (_query(client, S.STATSNZ, path, bbox, [S.NZ_CODE, *extra, *cols], True) if drawn
               else _by_codes(client, path, sorted(rows), [S.NZ_CODE, *cols]))
        for f in got:
            p = f.get("properties") or {}
            code = str(p.get(S.NZ_CODE) or "")
            if not code:
                continue
            row = rows.setdefault(code, {"id": code})
            if drawn:
                row["name"] = p.get(S.NZ_NAME)
                row["land_km2"] = _num(p.get(S.NZ_LAND))
                if f.get("geometry"):
                    geoms[code] = f["geometry"]
            for mid, (col, dcol) in fmap.items():
                v = _num(p.get(col))
                if dcol:
                    d = _num(p.get(dcol))
                    v = round(100 * v / d, 2) if v is not None and d else None
                row[mid] = v
    out = []
    for code, row in rows.items():
        g = geoms.get(code)
        if not g:
            continue
        people, before, land = row.get("people"), row.get("people_2018"), row.get("land_km2")
        row["density"] = round(people / land) if people and land else None
        row["growth"] = round(100 * (people / before - 1), 1) if people and before else None
        out.append((row, g))
    return _trim(out, lat, lon, km)


# ----------------------------------------------------------------------------- England and Wales
def nomis_people(text: str) -> dict[str, float]:
    """MSOA code -> people, from Nomis's CSV of TS001 (usual residents)."""
    out: dict[str, float] = {}
    for r in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        code = r.get("GEOGRAPHY_CODE") or r.get("geography_code")
        v = _num(r.get("OBS_VALUE") or r.get("obs_value"))
        if code and v is not None:
            out[code] = v
    return out


def gb_suburbs(client: httpx.Client, lat: float, lon: float, km: float) -> list[dict]:
    feats = _query(client, S.ONS, S.ONS_MSOA, S.box(lat, lon, km), ["MSOA21CD", "MSOA21NM"], True)
    rows = []
    for f in feats:
        p = f.get("properties") or {}
        if p.get("MSOA21CD") and f.get("geometry"):
            rows.append(({"id": p["MSOA21CD"], "name": p.get("MSOA21NM")}, f["geometry"]))
    trimmed = _trim(rows, lat, lon, km)
    codes = [f["properties"]["id"] for f in trimmed]
    people: dict[str, float] = {}
    for i in range(0, len(codes), 200):
        try:
            r = client.get(S.NOMIS, params={"geography": ",".join(codes[i:i + 200]), "c2021_restype_3": "0",
                                            "measures": "20100", "select": "geography_code,obs_value"})
            r.raise_for_status()
            people.update(nomis_people(r.text))
        except httpx.HTTPError as exc:  # the outlines still show, without people
            log.warning("suburbs: Nomis %s", exc)
            break
    for f in trimmed:
        p = f["properties"]
        p["people"] = people.get(p["id"])
        p["density"] = round(p["people"] / p["land_km2"]) if p["people"] and p.get("land_km2") else None
    return trimmed


# ----------------------------------------------------------------------------- shared
def _trim(rows: list[tuple[dict, dict]], lat: float, lon: float, km: float) -> list[dict]:
    """Suburbs whose middle is inside the circle, as GeoJSON features with their middle and size."""
    out = []
    for row, g in rows:
        try:
            shp = shape(g)
            pt = shp.representative_point()
        except Exception:  # noqa: BLE001 - a broken outline is left out
            continue
        if S.km_between(lat, lon, pt.y, pt.x) > km:
            continue
        if row.get("people") == 0 and not row.get("dwellings"):
            continue  # inlets and harbours: SA2s with no land people
        if row.get("land_km2") is None:
            row["land_km2"] = round(shp.area * 111.32 * 110.57 * abs(math.cos(math.radians(pt.y))), 3)
        row["lat"], row["lon"] = round(pt.y, 5), round(pt.x, 5)
        out.append({"type": "Feature", "geometry": g, "properties": row})
    out.sort(key=lambda f: str(f["properties"].get("name") or ""))
    return out


def city_values(feats: list[dict], measures: dict[str, tuple]) -> dict[str, float | None]:
    """The whole city's figure for each measure: sums for counts, people-weighted averages for the rest."""
    out: dict[str, float | None] = {}
    for mid, (_, unit, *_rest) in measures.items():
        vals = [(f["properties"].get(mid), f["properties"].get("people") or 0) for f in feats]
        vals = [(v, w) for v, w in vals if v is not None]
        if not vals:
            out[mid] = None
        elif unit in ("people", "homes"):
            out[mid] = round(sum(v for v, _ in vals))
        elif mid == "growth":
            now = sum(f["properties"].get("people") or 0 for f in feats if f["properties"].get("people_2018"))
            before = sum(f["properties"].get("people_2018") or 0 for f in feats if f["properties"].get("people"))
            out[mid] = round(100 * (now / before - 1), 1) if before else None
        elif mid == "density":
            people = sum(f["properties"].get("people") or 0 for f in feats)
            land = sum(f["properties"].get("land_km2") or 0 for f in feats if f["properties"].get("people"))
            out[mid] = round(people / land) if land else None
        else:
            w = sum(w for _, w in vals)
            out[mid] = round(sum(v * w for v, w in vals) / w, 1) if w else None
    return out


def _lock(city_id: str) -> threading.Lock:
    with _locks_lock:
        return _locks.setdefault(city_id, threading.Lock())


def path_for(city_id) -> Path:
    return folder() / f"{re.sub(r'[^A-Za-z0-9_-]', '_', str(city_id))}.json"


def kept(city_id) -> dict | None:
    """The city's saved suburbs, however old (never read from the web)."""
    try:
        return json.loads(path_for(city_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def for_city(city: dict, client: httpx.Client | None = None, fresh: bool = False) -> dict:
    """A city's suburbs with their figures (read and saved the first time, then from the saved file)."""
    country = city.get("country_id")
    if not S.covered(country):
        raise NotCovered(f"Suburbs are read for New Zealand and England and Wales so far, not {city.get('country') or country}.")
    cid = str(city["city_id"])
    path = path_for(cid)
    with _lock(cid):
        if not fresh:
            try:
                kept = json.loads(path.read_text(encoding="utf-8"))
                if time.time() - float(kept.get("fetched_at") or 0) < S.KEEP_DAYS * 86400 and kept.get("features"):
                    return kept
            except (OSError, ValueError):
                pass
        km = S.radius_km(city.get("population"))
        own = client is None
        client = client or httpx.Client(timeout=90, headers=UA, follow_redirects=True)
        try:
            feats = (nz_suburbs if country == "NZL" else gb_suburbs)(client, float(city["lat"]), float(city["lon"]), km)
        finally:
            if own:
                client.close()
        measures = S.measures(country)
        out = {"city_id": cid, "country": country, "radius_km": km, "fetched_at": time.time(),
               "source": ("Stats NZ, 2023 Census by Statistical Area 2 (CC BY 4.0)" if country == "NZL"
                          else "ONS 2021 MSOA outlines and 2021 Census (Nomis), Open Government Licence"),
               "level": "SA2" if country == "NZL" else "MSOA",
               "measures": {k: {"name": v[0], "unit": v[1], "decimals": v[2], "about": v[3]} for k, v in measures.items()},
               "city": city_values(feats, measures), "features": feats}
        if feats:
            tmp = local.spare(path)
            tmp.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
            local.swap(tmp, path)
        return out


# ----------------------------------------------------------------------------- what each building is
OVERTURE_TILES = "https://tiles.overturemaps.org"
OVERTURE_KEEP_DAYS = 7


def overture_candidates(today: date, days: int = 180) -> list[str]:
    """Overture's release names to try, newest first: it releases about monthly on a Wednesday, named like
    2026-11-19.0 (a later fix of the same release is .1)."""
    out = []
    for back in range(days):
        d = today - timedelta(days=back)
        if d.weekday() == 2:
            out += [f"{d.isoformat()}.1", f"{d.isoformat()}.0"]
    return out


def overture_buildings(client: httpx.Client | None = None, fresh: bool = False) -> dict:
    """Where the newest Overture Maps buildings tiles are (a PMTiles file the browser reads in pieces), found by
    trying release names; the answer is kept a week. Overture's buildings say what each one is (house, shop,
    office, factory, school, hospital...), mostly from OpenStreetMap, and carry heights."""
    path = folder().parent / "overture_buildings.json"
    if not fresh:
        try:
            kept = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - float(kept.get("checked_at") or 0) < OVERTURE_KEEP_DAYS * 86400:
                return kept
        except (OSError, ValueError):
            pass
    own = client is None
    client = client or httpx.Client(timeout=15, headers=UA, follow_redirects=True)
    found, error = None, None
    try:
        for name in overture_candidates(date.today()):
            url = f"{OVERTURE_TILES}/{name}/buildings.pmtiles"
            try:
                r = client.get(url, headers={"Range": "bytes=0-6"})
            except httpx.HTTPError as exc:
                error = f"{exc.__class__.__name__}"
                break
            if r.status_code in (200, 206) and r.content[:7] == b"PMTiles":
                found = {"release": name, "url": url}
                break
    finally:
        if own:
            client.close()
    out = {"checked_at": time.time(), **(found or {"release": None, "url": None}),
           "note": None if found else f"Overture's building tiles could not be found ({error or 'no release in the last six months'})."}
    if found or not path.exists():
        tmp = local.spare(path)
        tmp.write_text(json.dumps(out), encoding="utf-8")
        local.swap(tmp, path)
    return out
