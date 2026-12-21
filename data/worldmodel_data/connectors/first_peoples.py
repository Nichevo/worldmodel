"""First peoples of North America: land handed over by treaty, traditional territories, how
peoples lived, and today's reservations and reserves. The nations, events and figures typed in by
hand are in the contract (first_peoples.yaml) and need no fetch.

tribal_cessions
    US Forest Service, "Tribal Lands Ceded to the United States" (CC0): the 752 areas on Charles
    Royce's 1899 land cession maps, joined to Royce's schedule (treaty or law date, the nations
    named, today's tribes, states and counties, links to the treaty text in Kappler's Indian
    Affairs: Laws and Treaties). Read from the Forest Service's map service as GeoJSON, a page at a
    time, simplified to about 1 km; a cession signed on several dates keeps its first. Kept as the
    map layer land_cessions (one row per cession, with its year and area). If the service fails,
    save the GeoJSON download from catalog.data.gov ("Tribal Lands Ceded to the United States")
    into var\\manual\\tribal_cessions.
native_land
    Native Land Digital (CC0; credit asked): outlines of traditional territories, languages and
    treaties, mostly in the Americas and Australia, from its full GeoJSON downloads. Needs a free key
    (NATIVE_LAND_API_KEY). Kept as the map layers native_territories, native_languages and
    native_treaties, simplified to about 1 km. Its own words: not official or legal boundaries.
    Saved files territories*.json, languages*.json and treaties*.json in var\\manual\\native_land load too.
dplace_ea
    D-PLACE's Ethnographic Atlas (Murdock's atlas, CC BY 4.0, CLDF on GitHub): about 1,300
    societies across the world, each at a place and a focal year (mostly 1850 to 1950), with what
    most of its food came from (EA042), how settled it was (EA030), its biggest community (EA031)
    and how many levels of rule it had above the community (EA033). Kept as the dot layer
    dplace_societies.
us_native_lands
    US Census Bureau TIGERweb (public domain): American Indian reservations, off-reservation
    trust lands, state reservations and Oklahoma tribal statistical areas from the 2020 census
    layers, with each one's 2020 population. With CENSUS_API_KEY set, the latest ACS 5-year
    figures for each area are added: median household income, people in poverty and the share
    who are American Indian or Alaska Native. Kept in the map layer native_lands (ids us-<GEOID>).
ca_native_lands
    Natural Resources Canada, Aboriginal Lands of Canada Legislative Boundaries (Open Government
    Licence - Canada): Indian reserves, settlement lands and treaty lands from the Canada Lands
    Survey System's map service. Kept in the map layer native_lands (ids ca-<id>).
"""

from __future__ import annotations

import csv
import json
import logging
import math
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.layers import collection, feature
from worldmodel_data.connectors.timezones import zone_geometry
from worldmodel_data.connectors.transport import stage_geo

log = logging.getLogger(__name__)

TOL = 0.01  # degrees, about 1 km
CESSIONS = ("https://apps.fs.usda.gov/arcx/rest/services/EDW/EDW_TribalCessionLands_01/MapServer/0/query")
NATIVE_LAND = "https://native-land.ca/api/polygons/geojson/{cat}?key={key}"
NATIVE_LAND_CATS = {"territories": "native_territories", "languages": "native_languages", "treaties": "native_treaties"}
DPLACE = "https://raw.githubusercontent.com/D-PLACE/dplace-dataset-ea/master/cldf/{name}"
DPLACE_FILES = ("societies.csv", "data.csv", "codes.csv")
DPLACE_VARS = {"EA042": "food", "EA030": "settled", "EA031": "biggest", "EA033": "levels"}
# EA042 codes -> the app's own words for most of the food
FOOD = {"1": "gathering", "2": "fishing", "3": "hunting", "4": "herding", "5": "farming", "6": "farming", "7": "farming",
        "8": "mixed", "9": "farming"}
TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/AIANNHA/MapServer/{layer}/query"
# Census 2020 layers of TIGERweb's AIANNHA service -> what they hold
TIGER_LAYERS = {38: "reservation", 39: "trust land", 40: "state reservation", 43: "Oklahoma tribal area"}
ACS_AIANNH = ("https://api.census.gov/data/{y}/acs/acs5?get=NAME,B19013_001E,B17001_002E,B17001_001E,B02001_004E,B02001_001E"
              "&for=american%20indian%20area/alaska%20native%20area/hawaiian%20home%20land:*&key={key}")
CANADA = "https://proxyinternet.nrcan-rncan.gc.ca/arcgis/rest/services/CLSS-SATC/CLSS_Administrative_Boundaries/MapServer/0/query"
PAGE = 500
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def area_km2(geom: dict) -> float:
    """A (multi)polygon's area in km², near enough (degrees squared scaled by the latitude)."""
    from shapely.geometry import shape

    try:
        g = shape(geom)
    except Exception:  # noqa: BLE001
        return 0.0
    lat = g.centroid.y if not g.is_empty else 0
    return abs(g.area) * 111.32 ** 2 * math.cos(math.radians(lat))


def _plain(props: dict) -> dict:
    """Map service field names without their table prefix (edw.s_usa.Table.field -> field), lower case."""
    return {str(k).rsplit(".", 1)[-1].lower(): v for k, v in (props or {}).items()}


def _year_of(v) -> tuple[int | None, str]:
    """A map service date (milliseconds since 1970) or date text -> (year, YYYY-MM-DD)."""
    if v in (None, ""):
        return None, ""
    if isinstance(v, (int, float)):
        try:  # not fromtimestamp: Windows refuses dates before 1970
            d = (EPOCH + timedelta(milliseconds=v)).date()
        except (OverflowError, ValueError):
            return None, ""
        return d.year, d.isoformat()
    m = re.match(r"(\d{4})(?:-(\d\d)-(\d\d))?", str(v).strip())
    if m:
        return int(m.group(1)), m.group(0) if m.group(2) else ""
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(v))
    if m:
        try:
            return int(m.group(3)), date(int(m.group(3)), int(m.group(1)), int(m.group(2))).isoformat()
        except ValueError:
            return int(m.group(3)), ""
    return None, ""


def read_features(path: Path) -> list[dict]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.warning("%s: could not read (%s)", path.name, e)
        return []
    if isinstance(d, list):
        return [f for f in d if isinstance(f, dict)]
    return list(d.get("features") or []) if isinstance(d, dict) else []


def _arcgis_pages(conn: Connector, url: str, raw_dir: Path, prefix: str, extra: dict | None = None, most: int = 60) -> int:
    """Every feature of an ArcGIS map service layer as GeoJSON pages <prefix>_000.geojson... Returns
    how many features came."""
    offset, page, total = 0, 0, 0
    while page < most:
        q = {"where": "1=1", "outFields": "*", "f": "geojson", "outSR": 4326, "resultOffset": offset, "resultRecordCount": PAGE,
             "maxAllowableOffset": 0.005, "geometryPrecision": 4, **(extra or {})}
        dest = raw_dir / f"{prefix}_{page:03d}.geojson"
        conn.get(f"{url}?{urlencode(q)}", dest, cached=False)
        body = json.loads(dest.read_text(encoding="utf-8"))
        if body.get("error"):
            dest.unlink(missing_ok=True)
            raise ConnectorError(f"{conn.source_id}: the map service said {body['error'].get('message', body['error'])}")
        got = len(body.get("features") or [])
        if not got:
            dest.unlink(missing_ok=True)
            break
        total += got
        offset += got
        page += 1
        more = body.get("exceededTransferLimit") or (body.get("properties") or {}).get("exceededTransferLimit")
        if got < PAGE and not more:
            break
        time.sleep(0.5)
    return total


# ----------------------------------------------------------------------------- land handed over
def cession_rows(features: list[dict], tol: float = TOL) -> list[tuple]:
    """geo_features rows (layer land_cessions): one per Royce cession number, with its first year."""
    by: dict[str, dict] = {}
    for ft in features:
        p = _plain(ft.get("properties") or {})
        num = str(p.get("cessnum") or p.get("cession") or "").strip()
        if not num or not ft.get("geometry"):
            continue
        c = by.setdefault(num, {"geoms": [], "dates": [], "tribes": set(), "today": set(), "states": set(), "links": [], "sort": p.get("cessnumsort")})
        c["geoms"].append(ft["geometry"])
        for i in range(1, 6):
            y, d = _year_of(p.get(f"cessdate{i}"))
            if y:
                c["dates"].append((y, d))
            for k in (f"date{i}link_kappler_treaty", f"date{i}link_royce_schedule"):
                if p.get(k):
                    c["links"].append(str(p[k]))
        for k in ("link_federal_statute", "link_executive_order", "link_other_treaty"):
            if p.get(k):
                c["links"].append(str(p[k]))
        for k, into in (("schdtrb", "tribes"), ("presdaytrb", "today"), ("state", "states")):
            for part in re.split(r"\s*;\s*", str(p.get(k) or "")):
                if part.strip():
                    c[into].add(part.strip())
    rows = []
    from shapely.geometry import mapping, shape
    from shapely.ops import unary_union

    for num, c in by.items():
        if not c["dates"]:
            continue
        try:
            g = unary_union([shape(x) for x in c["geoms"]])
        except Exception:  # noqa: BLE001
            continue
        geom = zone_geometry(mapping(g), tol)
        if not geom:
            continue
        year, day = min(c["dates"])
        links = list(dict.fromkeys(c["links"]))
        kappler = next((u for u in links if "kappler" in u.lower() or "okstate" in u.lower()), "")
        royce = next((u for u in links if "royce" in u.lower() or "loc.gov" in u.lower()), "")
        tribes = sorted(c["tribes"])
        name = f"Cession {num}: {', '.join(tribes[:3])}{' and others' if len(tribes) > 3 else ''}" if tribes else f"Cession {num}"
        props = {"num": num, "year": year, "date": day, "tribes": "; ".join(tribes), "today": "; ".join(sorted(c["today"])),
                 "states": "; ".join(sorted(c["states"])), "dates": len(set(c["dates"])), "km2": round(area_km2(geom)),
                 "treaty": kappler, "royce": royce, "links": links[:6]}
        rows.append(("land_cessions", num, name, 1, props, ["USA"], geom))
    return rows


class TribalCessions(Connector):
    source_id = "tribal_cessions"
    switch = "first_peoples_fetch"
    fetch_every_days = 365  # Royce's maps do not change; the Forest Service fixes links now and then

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        if not _arcgis_pages(self, CESSIONS, raw_dir, "cessions", {"maxAllowableOffset": 0.003}):
            raise ConnectorError("tribal_cessions: the Forest Service map service gave no cessions")
        return CESSIONS

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        feats = [f for p in sorted(raw_dir.iterdir()) if p.suffix.lower() in (".geojson", ".json") for f in read_features(p)]
        rows = cession_rows(feats)
        if not rows:
            raise ConnectorError(f"tribal_cessions: no cessions read from {raw_dir}")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("tribal_cessions: %s cessions, %s to %s", len(rows), min(r[4]["year"] for r in rows), max(r[4]["year"] for r in rows))
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- Native Land Digital
def native_land_rows(layer: str, features: list[dict], tol: float = TOL) -> list[tuple]:
    """geo_features rows for one Native Land Digital category, one per territory, language or treaty."""
    rows, seen = [], set()
    for ft in features:
        p = {str(k).lower(): v for k, v in (ft.get("properties") or {}).items()}
        name = str(p.get("name") or "").strip()
        if not name:
            continue
        slug = str(p.get("slug") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"))
        fid = f"{slug}-{p.get('id')}" if p.get("id") not in (None, "") else slug
        if fid in seen:
            continue
        geom = zone_geometry(ft.get("geometry") or {}, tol)
        if not geom:
            continue
        seen.add(fid)
        url = str(p.get("description") or p.get("url") or "")
        if not url.startswith("http"):
            url = f"https://native-land.ca/maps/{layer.split('_')[1]}/{slug}/"
        color = str(p.get("color") or "")
        props = {"slug": slug, "url": url, "color": color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "",
                 "km2": round(area_km2(geom))}
        rows.append((layer, fid, name, 1, props, [], geom))
    return rows


class NativeLand(Connector):
    source_id = "native_land"
    switch = "native_land_fetch"
    needs_env = ("NATIVE_LAND_API_KEY",)
    fetch_every_days = 30  # updated weekly; once a month is plenty and asks little of them

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        key = self.env("NATIVE_LAND_API_KEY")
        got = 0
        for cat in NATIVE_LAND_CATS:
            try:
                self.get(NATIVE_LAND.format(cat=cat, key=key), raw_dir / f"{cat}.json", cached=False, timeout=300)
                got += 1
            except Exception as exc:  # noqa: BLE001 - one category failing keeps the others
                log.warning("native_land: %s not read (%s)", cat, re.sub(r"key=[^&\s]+", "key=...", str(exc)))
            time.sleep(2)
        if not got:
            raise ConnectorError("native_land: nothing read (is NATIVE_LAND_API_KEY right?)")
        return NATIVE_LAND.format(cat="{category}", key="...")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows: list[tuple] = []
        for cat, layer in NATIVE_LAND_CATS.items():
            for p in sorted(raw_dir.iterdir()):
                if p.name.lower().startswith(cat) and p.suffix.lower() in (".json", ".geojson"):
                    rows += native_land_rows(layer, read_features(p))
        if not rows:
            raise ConnectorError(f"native_land: no outlines read from {raw_dir}")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("native_land: %s", ", ".join(f"{sum(r[0] == lay for r in rows)} {lay.split('_')[1]}" for lay in NATIVE_LAND_CATS.values()))
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- D-PLACE
def dplace_features(societies: Path, data: Path, codes: Path) -> list[dict]:
    """Dots for the Ethnographic Atlas societies, with the few variables the map shows."""
    words: dict[str, str] = {}
    with codes.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("Var_ID") in DPLACE_VARS:
                words[r["ID"]] = r.get("Name") or ""
    vals: dict[str, dict] = {}
    with data.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            v = r.get("Var_ID")
            if v in DPLACE_VARS and r.get("Code_ID") and not r["Code_ID"].endswith("-NA"):
                vals.setdefault(r["Soc_ID"], {})[v] = r["Code_ID"]
    out = []
    with societies.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            try:
                lat, lon = float(r["Latitude"]), float(r["Longitude"])
            except (TypeError, ValueError, KeyError):
                continue
            got = vals.get(r["ID"], {})
            food_code = got.get("EA042", "").split("-")[-1]
            props = {"name": r.get("Name"), "id": r["ID"], "region": r.get("region"), "year": int(r["main_focal_year"])
                     if str(r.get("main_focal_year") or "").isdigit() else None,
                     "food": FOOD.get(food_code, ""), "food_words": words.get(got.get("EA042", ""), ""),
                     "settled": words.get(got.get("EA030", ""), ""), "biggest": words.get(got.get("EA031", ""), ""),
                     "levels": words.get(got.get("EA033", ""), ""), "glottocode": r.get("Glottocode") or None,
                     "also": (r.get("alt_names_by_society") or "")[:120] or None}
            out.append(feature({"type": "Point", "coordinates": [lon, lat]}, props))
    return out


class DPlaceEA(Connector):
    source_id = "dplace_ea"
    switch = "first_peoples_fetch"
    fetch_every_days = 365

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        for name in DPLACE_FILES:
            self.get(DPLACE.format(name=name), raw_dir / name)
        return DPLACE.format(name="")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        paths = [raw_dir / n for n in DPLACE_FILES]
        if not all(p.exists() for p in paths):
            raise ConnectorError(f"dplace_ea: need {', '.join(DPLACE_FILES)} in {raw_dir}")
        feats = dplace_features(*paths)
        if not feats:
            raise ConnectorError(f"dplace_ea: no societies read from {raw_dir}")
        self.layers = [{"layer_id": "dplace_societies", "name": "Peoples and how they lived (Ethnographic Atlas)",
                        "description": "About 1,300 societies as anthropologists recorded them, mostly between 1850 and 1950: "
                                       "where most of their food came from, how settled they were and how they were ruled (D-PLACE).",
                        "kind": "point", "feature_count": len(feats), "geojson": collection(feats)}]
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- today's lands
def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if x < 0 else x


def acs_by_area(path: Path) -> dict[str, dict]:
    """ACS figures by AIANNH code (the four-digit code TIGERweb calls AIANNH)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not data or len(data) < 2:
        return {}
    at = {h: i for i, h in enumerate(data[0])}
    code = next((h for h in data[0] if h.startswith("american indian area")), None)
    if not code:
        return {}
    out = {}
    for r in data[1:]:
        inc = _num(r[at["B19013_001E"]])
        pov, pall = _num(r[at["B17001_002E"]]), _num(r[at["B17001_001E"]])
        nat, tot = _num(r[at["B02001_004E"]]), _num(r[at["B02001_001E"]])
        out[str(r[at[code]])] = {"income": inc, "poverty": round(100 * pov / pall, 1) if pov is not None and pall else None,
                                 "native_share": round(100 * nat / tot, 1) if nat is not None and tot else None}
    return out


def us_land_rows(features: list[dict], acs: dict[str, dict], tol: float = 0.005) -> list[tuple]:
    rows, seen = [], set()
    for ft in features:
        p = {str(k).upper(): v for k, v in (ft.get("properties") or {}).items()}
        geoid = str(p.get("GEOID") or "").strip()
        if not geoid or geoid in seen:
            continue
        geom = zone_geometry(ft.get("geometry") or {}, tol)
        if not geom:
            continue
        seen.add(geoid)
        kind = str((ft.get("properties") or {}).get("_kind") or "reservation")
        code = str(p.get("AIANNH") or geoid[:4])
        a = acs.get(code, {})
        land = _num(p.get("AREALAND"))
        people = _num(p.get("POP100"))
        props = {"country": "USA", "kind": kind, "geoid": geoid, "people": int(people) if people is not None else None,
                 "km2": round(land / 1e6) if land else round(area_km2(geom)), "year": 2020, **{k: v for k, v in a.items() if v is not None}}
        rank = 1 if (props["km2"] or 0) >= 1000 else 2
        rows.append(("native_lands", f"us-{geoid}", str(p.get("NAME") or p.get("BASENAME") or geoid), rank, props, ["USA"], geom))
    return rows


class USNativeLands(Connector):
    source_id = "us_native_lands"
    switch = "first_peoples_fetch"
    fetch_every_days = 365

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        got = 0
        for layer, kind in TIGER_LAYERS.items():
            try:
                got += _arcgis_pages(self, TIGER.format(layer=layer), raw_dir, f"tiger_{layer}",
                                     {"outFields": "GEOID,AIANNH,NAME,BASENAME,AREALAND,POP100"})
            except Exception as exc:  # noqa: BLE001 - one kind failing keeps the others
                log.warning("us_native_lands: %s not read (%s)", kind, exc)
        if not got:
            raise ConnectorError("us_native_lands: TIGERweb gave no areas")
        import os
        key = os.environ.get("CENSUS_API_KEY", "").strip()
        if key:  # the latest ACS 5-year figures that answer (they come out each December)
            for y in range(date.today().year - 1, date.today().year - 4, -1):
                try:
                    self.get(ACS_AIANNH.format(y=y, key=key), raw_dir / f"acs5_{y}_aiannh.json", cached=False)
                    break
                except Exception as exc:  # noqa: BLE001
                    log.info("us_native_lands: ACS %s not there (%s)", y, re.sub(r"key=[^&\s]+", "key=...", str(exc)))
        return TIGER.format(layer="{layer}")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        acs: dict[str, dict] = {}
        for p in sorted(raw_dir.glob("acs5_*_aiannh.json")):
            acs = acs_by_area(p) or acs
        feats = []
        for p in sorted(raw_dir.glob("tiger_*.geojson")):
            m = re.match(r"tiger_(\d+)_", p.name)
            kind = TIGER_LAYERS.get(int(m.group(1)), "reservation") if m else "reservation"
            for f in read_features(p):
                f.setdefault("properties", {})["_kind"] = kind
                feats.append(f)
        rows = us_land_rows(feats, acs)
        if not rows:
            raise ConnectorError(f"us_native_lands: no areas read from {raw_dir}")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("us_native_lands: %s areas%s", len(rows), f", ACS figures for {len(acs)}" if acs else "")
        return EMPTY_OBSERVATIONS


def ca_land_rows(features: list[dict], tol: float = 0.003) -> list[tuple]:
    rows, seen = [], set()
    for ft in features:
        raw = ft.get("properties") or {}
        p = {str(k).upper(): v for k, v in raw.items()}
        name = next((str(p[k]).strip() for k in ("NAME1", "ENGLISH_NAME", "NAME_EN", "NAME", "ADMIN_AREA_NAME", "ALNAME") if p.get(k)), "")
        if not name:  # the service renames its fields now and then: any name field, English first
            name = next((str(v).strip() for k, v in sorted(p.items(), key=lambda kv: ("EN" not in kv[0], kv[0]))
                         if "NAME" in k and isinstance(v, str) and v.strip()), "")
        fid = str(next((p[k] for k in ("ALCODE", "ADMIN_AREA_ID", "OBJECTID", "FID") if p.get(k) not in (None, "")), "")).strip()
        if not fid:
            fid = str(next((v for k, v in sorted(p.items()) if k.endswith("ID") and v not in (None, "")), ft.get("id") or "")).strip()
        if not name or not fid or fid in seen:
            continue
        geom = zone_geometry(ft.get("geometry") or {}, tol)
        if not geom:
            continue
        seen.add(fid)
        kind = next((str(p[k]) for k in ("ALTYPE", "TYPE", "JUR1", "ADMIN_AREA_TYPE") if p.get(k)), "reserve")
        km2 = round(area_km2(geom))
        props = {"country": "CAN", "kind": kind.lower() if len(kind) > 3 else "reserve", "km2": km2,
                 "url": str(p.get("WEBREF") or p.get("URL") or "")}
        rows.append(("native_lands", f"ca-{fid}", name.title() if name.isupper() else name, 1 if km2 >= 1000 else 2, props, ["CAN"], geom))
    return rows


class CANativeLands(Connector):
    source_id = "ca_native_lands"
    switch = "first_peoples_fetch"
    fetch_every_days = 365

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        if not _arcgis_pages(self, CANADA, raw_dir, "canada", most=30):
            raise ConnectorError("ca_native_lands: the Canada Lands map service gave no areas")
        return CANADA

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        feats = [f for p in sorted(raw_dir.iterdir()) if p.suffix.lower() in (".geojson", ".json") for f in read_features(p)]
        rows = ca_land_rows(feats)
        if not rows:
            keys = sorted({str(k) for f in feats[:50] for k in (f.get("properties") or {})})
            shaped = sum(1 for f in feats if f.get("geometry"))
            raise ConnectorError(f"ca_native_lands: no areas read from {raw_dir} ({len(feats)} features, {shaped} with a shape; "
                                 f"fields: {', '.join(keys[:20]) or 'none'})")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("ca_native_lands: %s areas", len(rows))
        return EMPTY_OBSERVATIONS
