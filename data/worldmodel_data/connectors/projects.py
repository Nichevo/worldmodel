"""Lists of big projects being built, for Satellite > Things I watch > Projects being built.

Each list becomes a 'proj_<list>' map layer of points (OpenStreetMap's: geo_features rows); the
build merges them with the steel, cement, mine, field and LNG layers into one 'projects_building'
layer (worldmodel_data/projects.py). Every feature says its kind (worldmodel_contract.projects
KINDS), its size in that kind's unit, its status (building, or finished when a list says it has
just started running) and where it comes from.

gem_power
    Global Energy Monitor's Global Integrated Power Tracker (CC BY 4.0): every power unit in the
    world with its status. The units of one place are added up; a place with a unit under
    construction is 'building', one whose units all started running in the last two years is
    'finished'. Saved by hand (GEM's form); GEM's whole download in var\\manual\\gem_infrastructure
    works too.
gem_chemicals
    Global Energy Monitor's Global Chemicals Tracker (CC BY 4.0): chemical plants with status and
    capacity by product. Saved by hand like the power tracker.
eia_860m
    The US Energy Information Administration's monthly generator inventory (EIA-860M, public
    domain): planned generators with status (U) or (V) under construction, (TS) built but not yet
    running, and generators that started running in the last year.
uk_repd
    The UK Renewable Energy Planning Database (Open Government Licence): renewable projects with
    status 'Under Construction', or 'Operational' since last year, in British grid metres
    (converted here).
nz_infra_pipeline
    Te Waihanga's National Infrastructure Pipeline (CC BY 4.0), saved by hand from their Insights
    Platform as a spreadsheet: rows in construction or delivery with a latitude and longitude.
wikidata_projects
    Wikidata (CC0): things with a place whose 'state of use' is 'under construction' (stations and
    stops left out), with height, seats or length where known. One query a month.
osm_construction
    OpenStreetMap (ODbL), read through Overpass like the power plant grounds: motorways, trunk
    roads and rail lines being built (joined into routes), their bridges and tunnels, building
    sites of 20 ha and more, and towers being built of 100 m or 30 floors and more.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import time
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote, urljoin

import duckdb
import httpx
from worldmodel_contract import projects as spec

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.layers import collection, feature
from worldmodel_data.connectors.plants import _f, _year, gem_release, owners_text
from worldmodel_data.connectors.power import OSMPowerSites, element_polygons
from worldmodel_data.connectors.transport import iso3_of

log = logging.getLogger(__name__)

GEM_PAGES = {"gem_power": "https://globalenergymonitor.org/projects/global-integrated-power-tracker/download-data/",
             "gem_chemicals": "https://globalenergymonitor.org/projects/global-chemicals-tracker/download-data/"}
EIA_PAGE = "https://www.eia.gov/electricity/data/eia860m/"
REPD_PAGE = "https://www.gov.uk/government/publications/renewable-energy-planning-database-monthly-extract"
WIKIDATA = "https://query.wikidata.org/sparql"
MIN_MW = 20  # power places smaller than this everywhere are left out of the layer (NZ's rule is 20 MW)
STATION_WORDS = ("station", "stop", "depot", "platform", "terminus")


def _norm(v) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).strip()


def sheets(path: Path, must: tuple[str, ...], skip: tuple[str, ...] = ("about", "metadata", "read me", "readme")) -> list[tuple[str, list[dict]]]:
    """Each sheet (or the CSV) whose heading row, in its first 12 rows, has a heading holding all
    the words of `must`: (sheet name, rows as {normalised heading: value})."""
    tables: list[tuple[str, list[list]]] = []
    if path.suffix.lower() == ".csv":
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        tables.append((path.stem, list(csv.reader(io.StringIO(text)))))
    else:
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            if any(w in ws.title.lower() for w in skip):
                continue
            tables.append((ws.title, [list(r) for r in ws.iter_rows(values_only=True)]))
        wb.close()
    out = []
    for title, rows in tables:
        for i, r in enumerate(rows[:12]):
            heads = [_norm(h) for h in r]
            if any(h and all(w in h.split() for w in must) for h in heads):
                body = []
                for row in rows[i + 1:]:
                    if not any(c not in (None, "") for c in row):
                        continue
                    body.append({h: row[j] if j < len(row) else None for j, h in enumerate(heads) if h})
                out.append((title, body))
                break
    return out


def col(row: dict, *options: str, avoid: tuple[str, ...] = ()):
    """The value under the first heading that holds all the words of one option (in option order)."""
    for opt in options:
        words = opt.split()
        for h, v in row.items():
            hw = h.split()
            if all(w in hw for w in words) and not any(a in hw for a in avoid):
                return v
    return None


def _point(lon: float, lat: float) -> dict:
    return {"type": "Point", "coordinates": [round(lon, 5), round(lat, 5)]}


def project_feature(lon: float, lat: float, props: dict) -> dict:
    return feature(_point(lon, lat), {k: v for k, v in props.items() if v not in (None, "", [])})


def _layer(source: str, short: str, feats: list[dict], what: str) -> dict:
    return {"layer_id": f"proj_{source}", "name": f"Projects being built ({short})", "kind": "point", "feature_count": len(feats),
            "description": what, "geojson": collection(feats)}


def _ok_ll(lat, lon) -> bool:
    return lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)


# ============================================================================= GEM power and chemicals
def read_gem_power(path: Path, this_year: int | None = None) -> list[dict]:
    """GEM's integrated power tracker, one row a place (GEM location id) with a unit being built or
    whose units all started running lately."""
    this_year = this_year or date.today().year
    places: dict[str, dict] = {}
    for _, rows in sheets(path, ("status",)):
        if rows and col(rows[0], "gem location id") is None and col(rows[0], "latitude") is None:
            continue
        for r in rows:
            lid = str(col(r, "gem location id") or "").strip()
            lat, lon = _f(col(r, "latitude")), _f(col(r, "longitude"))
            if not lid or not _ok_ll(lat, lon):
                continue
            st = spec.status_of(col(r, "status"))
            raw = str(col(r, "status") or "").strip().lower()
            mw = _f(col(r, "capacity mw")) or 0.0
            start = _year(col(r, "start year"))
            p = places.setdefault(lid, {"id": f"gem:{lid}", "name": str(col(r, "plant project name", "plant name") or "").strip(),
                                        "lat": lat, "lon": lon, "country": iso3_of(col(r, "country area", "country")),
                                        "sub": spec.gem_power_sub(col(r, "type")), "owner": owners_text(col(r, "owner s", "owner"), col(r, "parent s", "parent")) or None,
                                        "url": str(col(r, "wiki url", "wiki") or "").strip() or None,
                                        "approx": "approx" in str(col(r, "location accuracy") or "").lower(),
                                        "build_mw": 0.0, "new_mw": 0.0, "old_mw": 0.0, "expected": None, "opened": None})
            if st == "building" and not raw.startswith("pre"):
                p["build_mw"] += mw
                if start and (p["expected"] is None or start < p["expected"]):
                    p["expected"] = start
            elif raw == "operating":
                if start and start >= this_year - spec.FINISHED_YEARS:
                    p["new_mw"] += mw
                    p["opened"] = max(p["opened"] or 0, start)
                else:
                    p["old_mw"] += mw
    out = []
    for p in places.values():
        if p["build_mw"] >= MIN_MW or (p["build_mw"] > 0 and p["country"] == spec.NZ):
            out.append({**p, "status": "building", "size": round(p["build_mw"] + p["new_mw"], 1)})
        elif p["new_mw"] >= MIN_MW and p["old_mw"] == 0:
            out.append({**p, "status": "finished", "size": round(p["new_mw"], 1)})
    return out


def read_gem_chemicals(path: Path, this_year: int | None = None) -> list[dict]:
    """GEM's chemicals tracker: plants being built (or started lately), with capacity being built (kt a year)."""
    this_year = this_year or date.today().year
    plants: dict[str, dict] = {}
    caps: dict[str, float] = defaultdict(float)
    for title, rows in sheets(path, ("plant", "id")):
        if not rows:
            continue
        first = rows[0]
        if col(first, "capacity ttpa") is not None and col(first, "coordinates") is None:
            for r in rows:
                pid = str(col(r, "gem plant id") or "").strip()
                if pid and spec.status_of(col(r, "capacity status")) == "building":
                    caps[pid] += _f(col(r, "capacity ttpa")) or 0.0
            continue
        for r in rows:
            pid = str(col(r, "gem plant id") or "").strip()
            nums = re.findall(r"-?\d+(?:\.\d+)?", str(col(r, "coordinates", avoid=("accuracy",)) or ""))
            if not pid or len(nums) < 2:
                continue
            lat, lon = float(nums[0]), float(nums[1])
            if not _ok_ll(lat, lon):
                continue
            status = spec.status_of(col(r, "operating status"))
            started = _year(col(r, "start date year"))
            if status == "finished" and not (started and started >= this_year - spec.FINISHED_YEARS):
                continue
            if status not in ("building", "finished"):
                continue
            plants[pid] = {"id": f"gemchem:{pid}", "name": str(col(r, "plant name english") or "").strip(), "lat": lat, "lon": lon,
                           "country": iso3_of(col(r, "iso3 code") or col(r, "country area")), "status": status,
                           "sub": str(col(r, "primary products") or "").strip()[:60] or None,
                           "owner": owners_text(col(r, "owner english"), col(r, "parent english")) or None,
                           "begun": _year(col(r, "construction date year")), "opened": started if status == "finished" else None,
                           "url": str(col(r, "gem wiki page") or "").strip() or None,
                           "approx": "approx" in str(col(r, "coordinates accuracy") or "").lower()}
    out = []
    for pid, p in plants.items():
        size = caps.get(pid)
        out.append({**p, "size": round(size, 0) if size else None})
    return out


class _GEMProjects(Connector):
    manual = True
    keeps_files = False
    switch = "projects_fetch"
    short = ""
    kind = ""

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return gem_release(files)

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError(f"{self.source_id}: Global Energy Monitor hands this file out through a form: download it from "
                             f"{GEM_PAGES[self.source_id]} and save it into var\\manual\\{self.source_id} (or save GEM's whole "
                             f"download in var\\manual\\gem_infrastructure), then run load.bat {self.source_id}")

    def read(self, path: Path) -> list[dict]:
        raise NotImplementedError

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = [f for f in sorted(raw_dir.iterdir()) if f.suffix.lower() in (".xlsx", ".csv")]
        if not files:
            raise ConnectorError(f"{self.source_id}: no .xlsx in {raw_dir} (download it from {GEM_PAGES[self.source_id]}, save it into "
                                 f"var\\manual\\{self.source_id} and run load.bat {self.source_id})")
        got = [p for f in files for p in self.read(f)]
        feats = [project_feature(p["lon"], p["lat"], {**{k: v for k, v in p.items() if k not in ("lat", "lon", "build_mw", "new_mw", "old_mw")},
                                                      "kind": self.kind, "source": self.short}) for p in got]
        self.layers = [_layer(self.source_id, self.short, feats, f"Places being built (or just finished) in {self.short}'s tracker (CC BY 4.0).")]
        log.info("%s: %s being built, %s just finished", self.source_id, sum(1 for p in got if p["status"] == "building"),
                 sum(1 for p in got if p["status"] == "finished"))
        return EMPTY_OBSERVATIONS


class GEMPower(_GEMProjects):
    source_id = "gem_power"
    short = "GEM power"
    kind = "power"

    def read(self, path: Path) -> list[dict]:
        return read_gem_power(path)


class GEMChemicals(_GEMProjects):
    source_id = "gem_chemicals"
    short = "GEM chemicals"
    kind = "chemicals"

    def read(self, path: Path) -> list[dict]:
        return read_gem_chemicals(path)


# ============================================================================= EIA-860M
def eia_links(page: str) -> list[str]:
    """The monthly generator spreadsheets named on EIA's page, newest (first listed) first."""
    found = re.findall(r'href="([^"]*xls/[a-z]+_generator(?:20\d\d)\.xlsx)"', page, re.IGNORECASE)
    return [urljoin(EIA_PAGE, u) for u in dict.fromkeys(found)]


def eia_link(page: str) -> str | None:
    """The newest monthly generator spreadsheet named on EIA's page."""
    got = eia_links(page)
    return got[0] if got else None


def is_xlsx(path: Path) -> bool:
    """An .xlsx is a zip file (starts PK); a refusal or an error page is not."""
    try:
        with path.open("rb") as f:
            return f.read(2) == b"PK"
    except OSError:
        return False


def what_came(path: Path) -> str:
    """A short description of a file that should have been a spreadsheet."""
    try:
        head = path.read_bytes()[:3000].decode("utf-8", errors="replace")
    except OSError:
        return "nothing"
    t = re.search(r"<title>(.*?)</title>", head, re.IGNORECASE | re.DOTALL)
    return f"a web page ({t.group(1).strip()[:80]})" if t else f"{path.stat().st_size:,} bytes that are not a spreadsheet"


def read_eia(path: Path, this_year: int | None = None) -> list[dict]:
    """Power plants being built (or started running this year or last), one row a plant."""
    this_year = this_year or date.today().year
    plants: dict[str, dict] = {}
    for title, rows in sheets(path, ("plant", "id")):
        t = title.lower()
        if t.endswith("_pr") or t.startswith(("retired", "canceled", "cancelled")):
            continue
        planned = t.startswith("planned")
        for r in rows:
            pid = str(col(r, "plant id") or "").strip()
            lat, lon = _f(col(r, "latitude")), _f(col(r, "longitude"))
            if not pid or not _ok_ll(lat, lon):
                continue
            mw = _f(col(r, "nameplate capacity mw")) or 0.0
            p = plants.setdefault(pid, {"id": f"eia:{pid}", "name": str(col(r, "plant name") or "").strip(), "lat": lat, "lon": lon,
                                        "country": "USA", "state": col(r, "plant state"), "owner": col(r, "entity name"),
                                        "build_mw": 0.0, "new_mw": 0.0, "old_mw": 0.0, "expected": None, "opened": None, "tech": {}})
            tech = str(col(r, "technology") or "")
            if planned:
                status = str(col(r, "status") or "")
                if not any(status.strip().upper().startswith(c) for c in spec.EIA_BUILDING):
                    continue
                p["build_mw"] += mw
                p["tech"][tech] = p["tech"].get(tech, 0) + mw
                y = _year(col(r, "planned operation year"))
                if y and (p["expected"] is None or y < p["expected"]):
                    p["expected"] = y
            elif t.startswith("operating"):
                y = _year(col(r, "operating year"))
                if y and y >= this_year - 1:
                    p["new_mw"] += mw
                    p["tech"][tech] = p["tech"].get(tech, 0) + mw
                    p["opened"] = max(p["opened"] or 0, y)
                else:
                    p["old_mw"] += mw
    out = []
    for p in plants.values():
        sub = spec.gem_power_sub(max(p["tech"], key=lambda k: p["tech"][k])) if p["tech"] else "power"
        base = {k: v for k, v in p.items() if k not in ("build_mw", "new_mw", "old_mw", "tech")}
        if p["build_mw"] >= MIN_MW:
            out.append({**base, "sub": sub, "status": "building", "size": round(p["build_mw"], 1)})
        elif p["new_mw"] >= MIN_MW and p["old_mw"] == 0:
            out.append({**base, "sub": sub, "status": "finished", "size": round(p["new_mw"], 1)})
    return out


class EIA860M(Connector):
    source_id = "eia_860m"
    switch = "projects_fetch"
    fetch_every_days = 28

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        for f in files:
            m = re.search(r"([a-z]+)_generator(20\d\d)", f.name.lower())
            if m:
                months = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
                if m.group(1) in months:
                    return f"{m.group(2)}-{months.index(m.group(1)) + 1:02d}"
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        page = raw_dir / "eia860m_page.html"
        self.get(EIA_PAGE, page, cached=False)
        urls = eia_links(page.read_text(encoding="utf-8", errors="replace"))
        if not urls:
            raise ConnectorError(f"eia_860m: no monthly generator spreadsheet named on {EIA_PAGE} (has the page changed?)")
        tried = []
        for url in urls[:3]:  # the newest month is sometimes listed before its file is up
            dest = raw_dir / url.rsplit("/", 1)[-1]
            self.get(url, dest, cached=False)
            if is_xlsx(dest):
                for old in raw_dir.glob("*_generator*.xlsx"):
                    if old.name != dest.name:
                        old.unlink()
                return url
            tried.append(f"{dest.name}: {what_came(dest)}")
            dest.unlink(missing_ok=True)
        raise ConnectorError("eia_860m: EIA sent no spreadsheet (" + "; ".join(tried) + ")")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(f for f in raw_dir.glob("*generator*.xlsx") if is_xlsx(f))
        if not files:
            raise ConnectorError(f"eia_860m: no generator spreadsheet in {raw_dir}")
        got = read_eia(files[-1])
        feats = [project_feature(p["lon"], p["lat"], {**{k: v for k, v in p.items() if k not in ("lat", "lon")}, "kind": "power", "source": "EIA-860M"})
                 for p in got]
        self.layers = [_layer(self.source_id, "EIA-860M", feats, "US power plants being built (EIA-860M, public domain).")]
        log.info("eia_860m: %s plants being built or just finished", len(got))
        return EMPTY_OBSERVATIONS


# ============================================================================= UK REPD
def osgb_to_wgs84(e: float, n: float) -> tuple[float, float]:
    """British National Grid metres to WGS84 (longitude, latitude): Ordnance Survey's transverse
    Mercator inverse on Airy 1830, then a Helmert shift (good to a few metres)."""
    a, b = 6377563.396, 6356256.909
    f0, lat0, lon0, n0, e0 = 0.9996012717, math.radians(49), math.radians(-2), -100000, 400000
    e2 = 1 - (b * b) / (a * a)
    nn = (a - b) / (a + b)
    lat, m = lat0, 0.0
    while True:
        lat = (n - n0 - m) / (a * f0) + lat
        ma = (1 + nn + 5 / 4 * nn ** 2 + 5 / 4 * nn ** 3) * (lat - lat0)
        mb = (3 * nn + 3 * nn ** 2 + 21 / 8 * nn ** 3) * math.sin(lat - lat0) * math.cos(lat + lat0)
        mc = (15 / 8 * nn ** 2 + 15 / 8 * nn ** 3) * math.sin(2 * (lat - lat0)) * math.cos(2 * (lat + lat0))
        md = 35 / 24 * nn ** 3 * math.sin(3 * (lat - lat0)) * math.cos(3 * (lat + lat0))
        m = b * f0 * (ma - mb + mc - md)
        if abs(n - n0 - m) < 0.00001:
            break
    s, c, t = math.sin(lat), math.cos(lat), math.tan(lat)
    nu = a * f0 / math.sqrt(1 - e2 * s * s)
    rho = a * f0 * (1 - e2) / (1 - e2 * s * s) ** 1.5
    eta2 = nu / rho - 1
    vii = t / (2 * rho * nu)
    viii = t / (24 * rho * nu ** 3) * (5 + 3 * t * t + eta2 - 9 * t * t * eta2)
    ix = t / (720 * rho * nu ** 5) * (61 + 90 * t * t + 45 * t ** 4)
    x = 1 / (c * nu)
    xi = 1 / (c * 6 * nu ** 3) * (nu / rho + 2 * t * t)
    xii = 1 / (c * 120 * nu ** 5) * (5 + 28 * t * t + 24 * t ** 4)
    xiia = 1 / (c * 5040 * nu ** 7) * (61 + 662 * t * t + 1320 * t ** 4 + 720 * t ** 6)
    de = e - e0
    lat_o = lat - vii * de ** 2 + viii * de ** 4 - ix * de ** 6
    lon_o = lon0 + x * de - xi * de ** 3 + xii * de ** 5 - xiia * de ** 7
    # OSGB36 to WGS84: to cartesian, Helmert, back
    h = 0.0
    sp, cp = math.sin(lat_o), math.cos(lat_o)
    nu1 = a / math.sqrt(1 - e2 * sp * sp)
    x1 = (nu1 + h) * cp * math.cos(lon_o)
    y1 = (nu1 + h) * cp * math.sin(lon_o)
    z1 = ((1 - e2) * nu1 + h) * sp
    tx, ty, tz, sc = 446.448, -125.157, 542.060, -20.4894e-6
    rx, ry, rz = (math.radians(v / 3600) for v in (0.1502, 0.2470, 0.8421))
    x2 = tx + (1 + sc) * x1 - rz * y1 + ry * z1
    y2 = ty + rz * x1 + (1 + sc) * y1 - rx * z1
    z2 = tz - ry * x1 + rx * y1 + (1 + sc) * z1
    a2, b2 = 6378137.000, 6356752.3141
    e22 = 1 - (b2 * b2) / (a2 * a2)
    p = math.sqrt(x2 * x2 + y2 * y2)
    lat2 = math.atan2(z2, p * (1 - e22))
    for _ in range(10):
        nu2 = a2 / math.sqrt(1 - e22 * math.sin(lat2) ** 2)
        lat2 = math.atan2(z2 + e22 * nu2 * math.sin(lat2), p)
    return round(math.degrees(math.atan2(y2, x2)), 6), round(math.degrees(lat2), 6)


def repd_link(page: str) -> str | None:
    m = re.search(r'href="(https://assets\.publishing\.service\.gov\.uk/[^"]+\.csv)"', page)
    return m.group(1) if m else None


def _ukdate_year(v) -> int | None:
    m = re.search(r"\d{1,2}/\d{1,2}/(\d{4})", str(v or ""))
    return int(m.group(1)) if m else _year(v) if v and str(v).lower() != "not set" else None


def read_repd(path: Path, this_year: int | None = None) -> list[dict]:
    this_year = this_year or date.today().year
    out = []
    for _, rows in sheets(path, ("site", "name")):
        for r in rows:
            short = str(col(r, "development status short") or col(r, "development status") or "")
            st = spec.status_of(short)
            opened = _ukdate_year(col(r, "operational"))
            if st == "finished" and not (opened and opened >= this_year - 1):
                continue
            if st not in ("building", "finished"):
                continue
            e, n = _f(col(r, "x coordinate")), _f(col(r, "y coordinate"))
            if e is None or n is None or not (0 < e < 800000 and 0 < n < 1300000):
                continue
            lon, lat = osgb_to_wgs84(e, n)
            mw = _f(col(r, "installed capacity mwelec", "installed capacity"))
            out.append({"id": f"repd:{col(r, 'ref id') or col(r, 'old ref id')}", "name": str(col(r, "site name") or "").strip(), "lat": lat, "lon": lon,
                        "country": "GBR",
                        "sub": spec.gem_power_sub(col(r, "technology type")), "size": mw, "owner": col(r, "operator or applicant", "operator"),
                        "status": st, "begun": _ukdate_year(col(r, "under construction")), "opened": opened if st == "finished" else None})
        break
    return out


class UKREPD(Connector):
    source_id = "uk_repd"
    switch = "projects_fetch"
    fetch_every_days = 28

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        for f in files:
            m = re.search(r"Q([1-4])[_-]?(20\d\d)", f.name, re.IGNORECASE)
            if m:
                return f"{m.group(2)}-Q{m.group(1)}"
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        page = raw_dir / "repd_page.html"
        self.get(REPD_PAGE, page, cached=False)
        url = repd_link(page.read_text(encoding="utf-8", errors="replace"))
        if not url:
            raise ConnectorError(f"uk_repd: no CSV named on {REPD_PAGE} (has the page changed?)")
        for old in raw_dir.glob("*.csv"):
            if old.name != url.rsplit("/", 1)[-1]:
                old.unlink()
        self.get(url, raw_dir / url.rsplit("/", 1)[-1])
        return url

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.csv"))
        if not files:
            raise ConnectorError(f"uk_repd: no REPD CSV in {raw_dir}")
        got = read_repd(files[-1])
        feats = [project_feature(p["lon"], p["lat"], {**{k: v for k, v in p.items() if k not in ("lat", "lon")}, "kind": "power", "source": "UK REPD"})
                 for p in got]
        self.layers = [_layer(self.source_id, "UK REPD", feats, "UK renewable energy projects under construction (REPD, Open Government Licence).")]
        log.info("uk_repd: %s projects", len(got))
        return EMPTY_OBSERVATIONS


# ============================================================================= Te Waihanga pipeline (NZ)
NZ_SECTORS = [("road", "road"), ("highway", "road"), ("motorway", "road"), ("rail", "rail"), ("tunnel", "tunnel"), ("bridge", "bridge"),
              ("hospital", "hospital"), ("health", "hospital"), ("stadium", "stadium"), ("airport", "airport"), ("port", "port"),
              ("energy", "power"), ("electric", "power"), ("generation", "power"), ("dam", "dam"), ("housing", "suburb"),
              ("residential", "suburb")]


def read_nz_pipeline(path: Path) -> tuple[list[dict], int]:
    """Rows of a saved pipeline spreadsheet that are in construction or delivery, with a place.
    Returns (projects, rows in construction without a place)."""
    out, placeless = [], 0
    for _, rows in sheets(path, ("project",)):
        for i, r in enumerate(rows):
            stage = str(col(r, "phase", "stage", "status", "project status") or "")
            t = stage.lower()
            if not any(w in t for w in ("construct", "delivery", "underway", "in progress", "build")) or "pre" in t:
                continue
            lat, lon = _f(col(r, "latitude", "lat")), _f(col(r, "longitude", "lon", "long"))
            if not _ok_ll(lat, lon):
                placeless += 1
                continue
            name = str(col(r, "project name", "project title", "name", "project") or "").strip()
            sector = str(col(r, "sector", "sub sector", "subsector", "asset type", "type") or "")
            kind = next((k for w, k in NZ_SECTORS if w in (sector + " " + name).lower()), "site")
            value = _f(col(r, "value", "cost", "budget"))
            out.append({"id": f"nzpipe:{col(r, 'project id', 'id') or _norm(name)[:50] or i}", "name": name, "lat": lat, "lon": lon,
                        "country": "NZL", "kind": kind, "sub": sector[:60] or None, "status": "building",
                        "owner": col(r, "owner", "agency", "organisation", "entity"), "value_nzd": value,
                        "expected": _year(col(r, "end", "completion", "finish")), "begun": _year(col(r, "start"))})
        if out or placeless:
            break
    return out, placeless


class NZInfraPipeline(Connector):
    source_id = "nz_infra_pipeline"
    switch = "projects_fetch"
    manual = True
    keeps_files = False

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError("nz_infra_pipeline: Te Waihanga's pipeline data is on their Insights Platform: export the pipeline "
                             "as a spreadsheet, save it into var\\manual\\nz_infra_pipeline and run load.bat nz_infra_pipeline")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = [f for f in sorted(raw_dir.iterdir()) if f.suffix.lower() in (".xlsx", ".csv")]
        if not files:
            raise ConnectorError(f"nz_infra_pipeline: no .xlsx or .csv in {raw_dir}")
        got, placeless = [], 0
        for f in files:
            g, n = read_nz_pipeline(f)
            got += g
            placeless += n
        feats = [project_feature(p["lon"], p["lat"], {**{k: v for k, v in p.items() if k not in ("lat", "lon")}, "source": "Te Waihanga"})
                 for p in got]
        self.layers = [_layer(self.source_id, "Te Waihanga", feats,
                              f"NZ infrastructure projects in construction from Te Waihanga's pipeline (CC BY 4.0); {placeless} more have no place "
                              "given and can be added by hand with Watch as a project.")]
        log.info("nz_infra_pipeline: %s projects with a place, %s without", len(got), placeless)
        return EMPTY_OBSERVATIONS


# ============================================================================= Wikidata
WIKIDATA_QUERY = """SELECT ?item ?itemLabel ?classLabel ?coord ?height ?seats ?len ?open ?country ?article WHERE {
  ?item wdt:P5817 wd:Q12377751; wdt:P625 ?coord; wdt:P31 ?class.
  OPTIONAL { ?item p:P2048/psn:P2048/wikibase:quantityAmount ?height }
  OPTIONAL { ?item wdt:P1083 ?seats }
  OPTIONAL { ?item p:P2043/psn:P2043/wikibase:quantityAmount ?len }
  OPTIONAL { ?item wdt:P1619 ?open }
  OPTIONAL { ?item wdt:P17 ?c. ?c wdt:P298 ?country }
  OPTIONAL { ?article schema:about ?item; schema:isPartOf <https://en.wikipedia.org/> }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
} LIMIT 40000"""


def read_wikidata(body: dict) -> list[dict]:
    """One project per item (its first class that names a kind), with height, seats or length."""
    items: dict[str, dict] = {}
    for b in (body.get("results") or {}).get("bindings") or []:
        v = lambda k: (b.get(k) or {}).get("value")  # noqa: E731
        qid = str(v("item") or "").rsplit("/", 1)[-1]
        m = re.match(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)", v("coord") or "")
        if not qid or not m:
            continue
        cls = str(v("classLabel") or "")
        if any(w in cls.lower() for w in STATION_WORDS) and "power station" not in cls.lower():
            items.setdefault(qid, {"drop": True})
            continue
        kind = spec.wikidata_kind(cls)
        p = items.get(qid)
        if p is None or (p.get("drop") and kind) or (p.get("kind") is None and kind):
            p = items[qid] = {"id": f"wd:{qid}", "qid": qid, "name": v("itemLabel"), "lon": float(m.group(1)), "lat": float(m.group(2)),
                              "kind": kind, "sub": cls[:60] or None, "country": iso3_of(v("country")) if v("country") else None,
                              "status": "building"}
        for k, field in (("height", "height_m"), ("seats", "seats"), ("len", "length_m")):
            x = _f(v(k))
            if x is not None and p.get(field) is None:
                p[field] = x
        if v("open") and not p.get("expected"):
            p["expected"] = _year(v("open"))
        if v("article") and not p.get("url"):
            p["url"] = v("article")
    out = []
    for p in items.values():
        if p.get("drop") or not p.get("kind") or not p.get("name") or re.fullmatch(r"Q\d+", str(p["name"])):
            continue
        k = p["kind"]
        size = (p.get("height_m") if k == "tower" else p.get("seats") if k == "stadium" else
                p.get("length_m") if k == "bridge" else round(p["length_m"] / 1000, 2) if k in ("tunnel", "road", "rail") and p.get("length_m") else None)
        if k == "tower" and size is None:
            continue  # a building with no height said is most often a small one
        out.append({**p, "size": size, "url": p.get("url") or f"https://www.wikidata.org/wiki/{p['qid']}"})
    return out


class WikidataProjects(Connector):
    source_id = "wikidata_projects"
    switch = "projects_fetch"
    fetch_every_days = 28

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        dest = raw_dir / "wikidata_projects.json"
        for wait in (30, None):
            try:
                self.get(f"{WIKIDATA}?format=json&query={quote(WIKIDATA_QUERY)}", dest, timeout=180, cached=False)
                json.loads(dest.read_text(encoding="utf-8"))["results"]
                return WIKIDATA
            except (ConnectorError, httpx.HTTPError, ValueError, KeyError) as exc:
                if wait is None:
                    raise ConnectorError(f"wikidata_projects: the query service did not answer ({str(exc)[:150]}); the list already "
                                         "stored is kept; try again later") from exc
                time.sleep(wait)
        return WIKIDATA

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        p = raw_dir / "wikidata_projects.json"
        if not p.is_file():
            raise ConnectorError(f"wikidata_projects: no answer saved in {raw_dir}")
        got = read_wikidata(json.loads(p.read_text(encoding="utf-8")))
        feats = [project_feature(x["lon"], x["lat"], {**{k: v for k, v in x.items() if k not in ("lat", "lon", "qid")}, "source": "Wikidata"})
                 for x in got]
        self.layers = [_layer(self.source_id, "Wikidata", feats, "Things with a place whose state of use is 'under construction' in Wikidata (CC0).")]
        log.info("wikidata_projects: %s projects", len(got))
        return EMPTY_OBSERVATIONS


# ============================================================================= OpenStreetMap
def construction_query(w: float, s: float, size: float) -> str:
    b = f"({s},{w},{s + size},{w + size})"
    return ("[out:json][timeout:180][maxsize:268435456];("
            f'way["highway"="construction"]["construction"~"^(motorway|trunk|motorway_link|trunk_link)$"]{b};'
            f'way["railway"="construction"]["construction"~"^(rail|light_rail|subway)$"]{b};'
            f'way["landuse"="construction"]{b};'
            f'relation["landuse"="construction"]{b};'
            f'way["building"="construction"]["height"]{b};'
            f'way["building"="construction"]["building:levels"]{b};'
            ");out body geom;")


def _line_km(coords: list[list[float]]) -> float:
    tot = 0.0
    for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
        k = math.cos(math.radians((y1 + y2) / 2))
        tot += math.hypot((x2 - x1) * 111.32 * k, (y2 - y1) * 110.574)
    return tot


def _height(t: dict) -> float | None:
    h = _f(re.sub(r"[^\d.]", "", str(t.get("height") or ""))) if t.get("height") else None
    if h is None and t.get("building:levels"):
        lv = _f(re.sub(r"[^\d.]", "", str(t.get("building:levels"))))
        h = lv * 3.5 if lv else None
    return h


def site_kind(t: dict) -> str:
    c = str(t.get("construction") or "").lower()
    if c in ("residential", "houses", "apartments"):
        return "suburb"
    if c in ("stadium", "sports_centre"):
        return "stadium"
    if c in ("hospital",):
        return "hospital"
    if c in ("industrial", "factory"):
        return "factory"
    return "site"


def construction_rows(body: dict) -> list[tuple]:
    """geo_features rows (layer construction_sites): routes (motorways, trunk roads, rail lines
    joined by name or ref), bridges of 100 m and more and tunnels of 300 m and more on them, building
    sites of 20 ha and more, and towers of 100 m and more."""
    rows = []
    routes: dict[tuple[str, str], dict] = {}
    for el in body.get("elements") or []:
        t = el.get("tags") or {}
        name = t.get("name:en") or t.get("name")
        if el.get("type") == "way" and (t.get("highway") == "construction" or t.get("railway") == "construction"):
            pts = [[round(p["lon"], 5), round(p["lat"], 5)] for p in el.get("geometry") or [] if "lon" in p]
            if len(pts) < 2:
                continue
            kind = "rail" if t.get("railway") == "construction" else "road"
            km = _line_km(pts)
            label = name or t.get("ref") or ""
            r = routes.setdefault((kind, label or f"w{el['id']}"), {"kind": kind, "name": label or None, "lines": [], "km": 0.0, "ids": [],
                                                                    "opening": t.get("opening_date") or t.get("check_date")})
            r["lines"].append(pts)
            r["km"] += km
            r["ids"].append(el["id"])
            for part, kk, need in (("bridge", "bridge", 0.1), ("tunnel", "tunnel", 0.3)):
                if t.get(part) not in (None, "", "no") and km >= need:
                    bname = t.get(f"{part}:name") or (f"{label} {part}" if label else None)
                    rows.append((spec.SITES, f"{part[0]}{el['id']}", bname or f"{kk.capitalize()} being built", 2,
                                 {"kind": kk, "name": bname, "size": round(km * 1000 if kk == "bridge" else km, 2 if kk == "tunnel" else 0),
                                  "status": "building", "on": label or None, "osm": f"way/{el['id']}"},
                                 [], {"type": "LineString", "coordinates": pts}))
            continue
        if t.get("building") == "construction":
            h = _height(t)
            geom, _ = element_polygons(el, hull_nodes=False)
            if not geom or not h or h < 100:
                continue
            rows.append((spec.SITES, f"{el['type'][0]}{el['id']}", name or "Tower being built", 2,
                         {"kind": "tower", "name": name, "size": round(h), "status": "building", "osm": f"{el['type']}/{el['id']}"}, [], geom))
            continue
        if t.get("landuse") == "construction":
            geom, area = element_polygons(el, hull_nodes=False)
            if not geom or area < 20e4:
                continue
            kind = site_kind(t)
            rows.append((spec.SITES, f"{el['type'][0]}{el['id']}", name or ("New suburb being built" if kind == "suburb" else "Building site"),
                         1 if area >= 1e6 else 2, {"kind": kind, "name": name, "size": round(area / 1e4, 1), "unit": "ha", "status": "building",
                                                   "what": t.get("construction"), "osm": f"{el['type']}/{el['id']}"}, [], geom))
    for (kind, _), r in routes.items():
        if r["km"] < 1:
            continue
        geom = {"type": "LineString", "coordinates": r["lines"][0]} if len(r["lines"]) == 1 else {"type": "MultiLineString", "coordinates": r["lines"]}
        rid = f"{kind[0]}{min(r['ids'])}"
        rows.append((spec.SITES, rid, r["name"] or ("Motorway being built" if kind == "road" else "Rail line being built"), 1 if r["km"] >= 10 else 2,
                     {"kind": kind, "name": r["name"], "size": round(r["km"], 1), "status": "building", "pieces": len(r["lines"]),
                      "opening": r["opening"], "osm": f"way/{min(r['ids'])}"}, [], geom))
    return rows


class OSMConstruction(OSMPowerSites):
    """Roads, rail lines, building sites and towers being built, from OpenStreetMap, read like the
    power plant grounds: one 10° square at a time through Overpass, New Zealand first, at most 20
    minutes a refresh, resuming where it stopped; each square again after three months."""

    source_id = "osm_construction"
    switch = "projects_osm_fetch"
    file_prefix = "osm_construction"
    stage_version = 1
    fetch_version = 1
    again_days = 90  # building sites change within months

    def query(self, w: float, s: float, size: float) -> str:
        return construction_query(w, s, size)

    def rows(self, body: dict) -> list[tuple]:
        return construction_rows(body)
