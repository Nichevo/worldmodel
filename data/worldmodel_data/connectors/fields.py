"""Big oil and gas fields: named fields with what comes out of them, how much, who runs them, when
they were found and started, and what is left. Five lists, each kept as its own map layer
(fields_<list>); the build merges them with the fields typed in by hand (contract
oil_gas_fields.yaml) into the one "Big oil and gas fields" layer (worldmodel_data/fields.py).

sodir_fields
    Norway's Offshore Directorate (Sodir) FactPages and FactMaps (NLOD, free to use): every field
    on the Norwegian shelf with its outline, operator, status, kind, discovery year, yearly output
    of oil, gas, NGL and condensate since 1971, and recoverable and remaining reserves each year.
    Three CSV tables and one GeoJSON query.

nsta_fields
    The UK's North Sea Transition Authority open data (Open Government Licence): every offshore
    field with its outline, operator, licensees and their shares, discovery and first production
    dates, and monthly output reported under PPRS (summed here into years; only whole years kept).

nz_petroleum_reserves
    MBIE's petroleum reserves table for New Zealand (1 January each year): remaining reserves of
    oil, condensate and gas per field, and each field's forecast output for the next 35 years. It
    gives no positions: fields are placed from the typed-in list (contract oil_gas_fields.yaml).

gem_oil_gas_fields
    Global Energy Monitor's Global Oil and Gas Extraction Tracker (CC BY 4.0): about 4,000 fields
    worldwide producing over a million boe a year or holding 25 million boe, with status,
    operator, owners, discovery, go-ahead (FID) and first production years, output and reserves.
    Handed out through a form, so saved by hand into var\\manual\\gem_oil_gas_fields; columns
    found by their headings.

wikidata_fields
    Oil and gas fields in Wikidata with a position and country, plus operator, owner, discovery,
    start and end dates and a picture where given. Once a month.
"""

from __future__ import annotations

import csv
import json
import logging
import re
import time
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote, urlencode

import duckdb
import httpx
from worldmodel_contract import fields as spec

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.layers import collection, feature
from worldmodel_data.connectors.mines import commons_file
from worldmodel_data.connectors.plants import gem_release
from worldmodel_data.connectors.transport import iso3_of, stage_geo

log = logging.getLogger(__name__)

SERIES_FROM = 1970
GEM_PAGE = "https://globalenergymonitor.org/projects/global-oil-gas-extraction-tracker/"


def _f(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        x = float(str(v).replace(",", "").strip())
    except ValueError:
        return None
    return x if x == x else None  # NaN


def _year(v) -> int | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.year
    if isinstance(v, (int, float)) and 1800 <= v <= 2100:
        return int(v)
    m = re.search(r"(1[89]\d\d|20\d\d)", str(v))
    return int(m.group(1)) if m else None


def _title(name: str) -> str:
    """'JOHAN SVERDRUP' -> 'Johan Sverdrup'; mixed-case names are kept."""
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    if name.isupper():
        return " ".join(w if re.search(r"\d", w) else w.capitalize() for w in name.lower().split(" "))
    return name


def _r(v: float | None, n: int = 2) -> float | None:
    return round(v, n) if isinstance(v, (int, float)) else None


def field_feature(f: dict, found: str) -> dict:
    """One field as a layer feature (the build merges these). f carries name, lat, lon and any of
    the fields' properties; series and outlook are [[year, kboe/d], ...]."""
    oil, gas = f.get("oil_kbd"), f.get("gas_mcmd")
    kind = f.get("kind") or spec.kind_from_output(oil, gas)
    props = {"id": f.get("id"), "name": f.get("name"), "country": f.get("country"), "kind": kind,
             "status": f.get("status"), "setting": f.get("setting"), "operator": f.get("operator"), "owners": f.get("owners"),
             "found": f.get("found_year"), "fid": f.get("fid"), "first": f.get("first"), "shut": f.get("shut"),
             "oil_kbd": _r(oil), "gas_mcmd": _r(gas), "boe_kbd": spec.boe_kbd(oil, gas), "year": f.get("year"),
             "reserves_mboe": _r(f.get("reserves_mboe"), 1), "reserves_year": f.get("reserves_year"),
             "recoverable_mboe": _r(f.get("recoverable_mboe"), 1), "basin": f.get("basin_name"), "image": f.get("image"),
             "wiki": f.get("wiki"), "page": f.get("page"), "note": f.get("note"), "forecast": f.get("forecast") or None, "found_by": found}
    for k in ("series", "outlook"):
        if f.get(k):
            props[k] = json.dumps(f[k], separators=(",", ":"))
    return feature({"type": "Point", "coordinates": [round(f["lon"], 5), round(f["lat"], 5)]},
                   {k: v for k, v in props.items() if v not in (None, "")})


def _layer(source: str, feats: list[dict], about: str) -> dict:
    lid = spec.SOURCES[source]["layer"]
    return {"layer_id": lid, "name": f"Oil and gas fields ({spec.SOURCES[source]['short']})", "kind": "point",
            "feature_count": len(feats), "description": about, "geojson": collection(feats)}


def centre(geom: dict) -> tuple[float, float] | None:
    """The middle of a polygon's outer rings (mean of their points), as (lon, lat)."""
    pts = []
    t, c = geom.get("type"), geom.get("coordinates") or []
    polys = [c] if t == "Polygon" else c if t == "MultiPolygon" else []
    for poly in polys:
        if poly:
            pts.extend(poly[0])
    if not pts:
        return None
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def outline_row(fid: str, name: str, geom: dict, props: dict, country: str) -> tuple:
    """A geo_features row (layer field_outlines). Rank 1: producing or being built, 2: the rest."""
    rank = 1 if props.get("status") in ("producing", "being built") else 2
    return (spec.OUTLINES, fid, name, rank, {k: v for k, v in props.items() if v is not None}, [country], geom)


def _boe_series(years: dict[int, tuple[float, float]]) -> list[list]:
    """{year: (oil_kbd, gas_mcmd)} -> [[year, kboe/d], ...] from SERIES_FROM on."""
    return [[y, spec.boe_kbd(o, g)] for y, (o, g) in sorted(years.items()) if y >= SERIES_FROM]


# ----------------------------------------------------------------------------- Norway (Sodir)
SODIR_TABLE = ("https://factpages.sodir.no/public?/Factpages/external/tableview/{t}&rs:Command=Render&rc:Toolbar=false"
               "&rc:Parameters=f&IpAddress=not_used&CultureCode=en&rs:Format=CSV&Top100=false")
SODIR_OUTLINES = ("https://factmaps.sodir.no/api/rest/services/Factmaps/FactMapsWGS84/MapServer/502/query?"
                  "where=1%3D1&outFields=*&returnGeometry=true&maxAllowableOffset=0.002&geometryPrecision=4&f=geojson")
SODIR_PAGE = "https://factpages.sodir.no/"
SODIR_STATUS = {"producing": "producing", "approved for production": "being built", "shut down": "shut", "pdo approved": "being built"}


def _csv_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_sodir(raw_dir: Path, this_year: int) -> tuple[list[dict], list[tuple]]:
    """Fields and outline rows from the Sodir files in raw_dir. Years from this_year on are part
    years and left out of the output figures."""
    try:
        gj = json.loads((raw_dir / "sodir_fields.geojson").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConnectorError(f"sodir_fields: no field outlines in {raw_dir} ({exc})") from exc
    prod: dict[str, dict[int, tuple[float, float]]] = defaultdict(dict)
    p = raw_dir / "field_production_yearly.csv"
    for r in _csv_rows(p) if p.exists() else []:
        y = _year(r.get("prfYear"))
        if y is None or y >= this_year:
            continue
        mill = sum(_f(r.get(k)) or 0.0 for k in ("prfPrdOilNetMillSm3", "prfPrdNGLNetMillSm3", "prfPrdCondensateNetMillSm3"))
        gas = _f(r.get("prfPrdGasNetBillSm3")) or 0.0
        prod[str(r.get("prfInformationCarrier") or "").upper()][y] = (mill * 1e6 * spec.BBL_PER_M3 / 365 / 1000, gas * 1000 / 365)
    reserves: dict[str, tuple[int, float, float]] = {}
    p = raw_dir / "field_reserves.csv"
    for r in _csv_rows(p) if p.exists() else []:
        name, y = str(r.get("fldName") or "").upper(), _year(r.get("fldVersion")) or 0
        if y >= reserves.get(name, (0, 0.0, 0.0))[0]:
            # million Sm3 oil equivalent -> million boe
            reserves[name] = (y, (_f(r.get("fldRemainingOE")) or 0.0) * spec.BBL_PER_M3, (_f(r.get("fldRecoverableOE")) or 0.0) * spec.BBL_PER_M3)
    fields, rows = [], []
    for ft in gj.get("features") or []:
        a, geom = ft.get("properties") or {}, ft.get("geometry")
        name = str(a.get("fldName") or "").strip()
        at = centre(geom or {})
        if not name or not at:
            continue
        years = prod.get(name.upper(), {})
        last = max(years) if years else None
        res = reserves.get(name.upper())
        status = SODIR_STATUS.get(str(a.get("fldCurrentActivitySatus") or "").lower()) or spec.status_of(a.get("fldCurrentActivitySatus"))
        f = {"id": f"sodir-{a.get('fldNpdidField')}", "name": _title(name), "lon": at[0], "lat": at[1], "country": "NOR",
             "kind": spec.kind_of(a.get("fldHcType")), "status": status, "setting": "offshore", "operator": a.get("cmpLongName"),
             "found_year": _year(a.get("fldDiscoveryYear")), "first": min(years) if years else None,
             "oil_kbd": years[last][0] if last else None, "gas_mcmd": years[last][1] if last else None, "year": last,
             "reserves_mboe": res[1] if res else None, "recoverable_mboe": res[2] if res else None, "reserves_year": res[0] if res else None,
             "series": _boe_series(years), "page": a.get("fldFactPageUrl"), "basin_name": a.get("fldMainArea")}
        if status == "shut" and years:
            f["shut"] = max(years)
        fields.append(f)
        rows.append(outline_row(f["id"], f["name"], geom, {"name": f["name"], "kind": f["kind"], "status": status,
                                                          "operator": f["operator"], "found": f["found_year"], "page": f["page"]}, "NOR"))
    return fields, rows


class SodirFields(Connector):
    source_id = "sodir_fields"
    switch = "fields_fetch"
    fetch_every_days = 28

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        try:
            for t in ("field_production_yearly", "field_reserves"):
                self.get(SODIR_TABLE.format(t=t), raw_dir / f"{t}.csv", timeout=300)
            self.get(SODIR_OUTLINES, raw_dir / "sodir_fields.geojson", timeout=300)
        except httpx.HTTPError as exc:
            raise ConnectorError(f"sodir_fields: Sodir's FactPages did not answer ({exc}); try again later") from exc
        return SODIR_PAGE

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        fields, rows = read_sodir(raw_dir, int(vintage[:4]) if vintage[:4].isdigit() else date.today().year)
        if not fields:
            raise ConnectorError(f"sodir_fields: no fields read from {raw_dir}")
        self.layers = [_layer("sodir", [field_feature(f, "sodir") for f in fields],
                              "Norway's fields with yearly output, reserves and outlines (Sodir FactPages, NLOD).")]
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("sodir_fields: %s fields, %s with output", len(fields), sum(1 for f in fields if f.get("year")))
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- UK (NSTA)
NSTA_BASE = "https://services-eu1.arcgis.com/OZMfUznmLTnWccBc/arcgis/rest/services/"
NSTA_FIELDS = NSTA_BASE + "Offshore_hydrocarbon_fields_(WGS84)/FeatureServer/0/query"
NSTA_PPRS = NSTA_BASE + "UKCS_hydrocarbon_field_production_reports_PPRS_polygons_WGS84/FeatureServer/6/query"
NSTA_PAGE = "https://opendata-nstauthority.hub.arcgis.com/"
NSTA_STATS = [{"statisticType": "sum", "onStatisticField": "OILPRODM3", "outStatisticFieldName": "oil_m3"},
              {"statisticType": "sum", "onStatisticField": "GCONDVOL", "outStatisticFieldName": "cond_m3"},
              {"statisticType": "sum", "onStatisticField": "AGASPROKSM", "outStatisticFieldName": "agas_ksm3"},
              {"statisticType": "sum", "onStatisticField": "DGASPROKSM", "outStatisticFieldName": "dgas_ksm3"},
              {"statisticType": "count", "onStatisticField": "OBJECTID", "outStatisticFieldName": "months"}]


def _ym(v) -> tuple[int | None, str]:
    """'2009/08' -> (2009, '2009-08')."""
    y = _year(v)
    m = re.match(r"\s*(\d{4})\D+(\d{1,2})", str(v or ""))
    return y, (f"{m.group(1)}-{int(m.group(2)):02d}" if m else "")


def read_nsta(raw_dir: Path) -> tuple[list[dict], list[tuple]]:
    try:
        gj = json.loads((raw_dir / "nsta_fields.geojson").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConnectorError(f"nsta_fields: no field outlines in {raw_dir} ({exc})") from exc
    prod: dict[str, dict[int, tuple[float, float]]] = defaultdict(dict)
    p = raw_dir / "nsta_pprs_years.json"
    rows_in = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    for a in rows_in:
        y = _year(a.get("PERIODYR"))
        if y is None or (a.get("months") or 0) < 12:
            continue  # part years (the latest, and fields that started or stopped mid-year) would look like drops
        oil = ((_f(a.get("oil_m3")) or 0.0) + (_f(a.get("cond_m3")) or 0.0)) * spec.BBL_PER_M3 / 365 / 1000
        gas = ((_f(a.get("agas_ksm3")) or 0.0) + (_f(a.get("dgas_ksm3")) or 0.0)) / 1000 / 365
        prod[str(a.get("FIELDNAME") or "").upper()][y] = (oil, gas)
    fields, rows = [], []
    for ft in gj.get("features") or []:
        a, geom = ft.get("properties") or {}, ft.get("geometry")
        name = str(a.get("FIELDNAME") or "").strip()
        at = centre(geom or {})
        if not name or not at:
            continue
        owners = []
        for i in [""] + [str(n) for n in range(2, 21)]:
            who, share = a.get(f"CURRLIC{i}"), _f(a.get(f"EQUITY{i}"))
            if who and share:
                owners.append((share, _title(str(who))))
        owners.sort(reverse=True)
        years = prod.get(name.upper(), {})
        last = max(years) if years else None
        found_y, _ = _ym(a.get("DISC_DATE"))
        first_y, first_m = _ym(a.get("PROD_DATE"))
        status = spec.status_of(a.get("STATUS"))
        f = {"id": f"nsta-{name.lower().replace(' ', '-')}", "name": _title(name), "lon": at[0], "lat": at[1], "country": "GBR",
             "kind": spec.kind_of(a.get("FIELDTYPE")), "status": status, "setting": "offshore", "operator": _title(str(a.get("CURR_OPER") or "")) or None,
             "owners": ", ".join(f"{w} {s:g}%" for s, w in owners[:6]) or None, "found_year": found_y, "first": first_y,
             "oil_kbd": years[last][0] if last else None, "gas_mcmd": years[last][1] if last else None, "year": last,
             "series": _boe_series(years)}
        if status == "shut" and years:
            f["shut"] = max(years)
        fields.append(f)
        rows.append(outline_row(f["id"], f["name"], geom, {"name": f["name"], "kind": f["kind"], "status": status,
                                                          "operator": f["operator"], "found": found_y, "first": first_m or first_y}, "GBR"))
    return fields, rows


class NSTAFields(Connector):
    source_id = "nsta_fields"
    switch = "fields_fetch"
    fetch_every_days = 28

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        try:
            q = urlencode({"where": "1=1", "outFields": "*", "returnGeometry": "true", "maxAllowableOffset": "0.002",
                           "geometryPrecision": "4", "f": "geojson"})
            self.get(f"{NSTA_FIELDS}?{q}", raw_dir / "nsta_fields.geojson", timeout=300)
            out, offset = [], 0
            while True:  # yearly sums per field, a page at a time (the service hands out 2,000 rows at most)
                q = urlencode({"where": "1=1", "groupByFieldsForStatistics": "FIELDNAME,PERIODYR", "outStatistics": json.dumps(NSTA_STATS),
                               "orderByFields": "FIELDNAME,PERIODYR", "resultOffset": offset, "resultRecordCount": 2000, "f": "json"})
                r = self.client.get(f"{NSTA_PPRS}?{q}", timeout=300)
                r.raise_for_status()
                body = r.json()
                if body.get("error"):
                    raise ConnectorError(f"nsta_fields: the production service said {body['error']}")
                page = [f.get("attributes") or {} for f in body.get("features") or []]
                out.extend(page)
                if len(page) < 2000 or offset > 200000:
                    break
                offset += len(page)
            (raw_dir / "nsta_pprs_years.json").write_text(json.dumps(out), encoding="utf-8")
        except httpx.HTTPError as exc:
            raise ConnectorError(f"nsta_fields: the NSTA open data service did not answer ({exc}); try again later") from exc
        return NSTA_PAGE

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        fields, rows = read_nsta(raw_dir)
        if not fields:
            raise ConnectorError(f"nsta_fields: no fields read from {raw_dir}")
        self.layers = [_layer("nsta", [field_feature(f, "nsta") for f in fields],
                              "UK offshore fields with output from PPRS, licensees and outlines (NSTA, Open Government Licence).")]
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("nsta_fields: %s fields, %s with output", len(fields), sum(1 for f in fields if f.get("year")))
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- New Zealand (MBIE)
NZ_PAGE = ("https://www.mbie.govt.nz/building-and-energy/energy-and-natural-resources/energy-statistics-and-modelling/"
           "energy-statistics/petroleum-reserves-data/")
NZ_FILE = "https://www.mbie.govt.nz/assets/Data-Files/Energy/petroleum-reserves/petroleum-reserves-1-jan-{y}.xlsx"
PJ_TO_MCM = 26.3  # million cubic metres of New Zealand gas in a petajoule (about 38 MJ a cubic metre)


def _cells(ws) -> list[list]:
    return [list(r) for r in ws.iter_rows(values_only=True)]


def _clean(v) -> str:
    return re.sub(r"\s+", " ", str(v or "").replace("&amp;", "&")).strip()


def _reserve_sheet(rows: list[list], want_unit: str) -> dict[str, tuple[float | None, float | None]]:
    """{field: (remaining 2P, ultimate recoverable 2P)} in want_unit (PJ or MMbbl) from a reserves sheet."""
    head = next((i for i, r in enumerate(rows[:10]) if any(_clean(c).lower() == "field" for c in r)), None)
    if head is None or head + 1 >= len(rows):
        return {}
    top, units = rows[head], rows[head + 1]
    name_col = next(i for i, c in enumerate(top) if _clean(c).lower() == "field")
    spans: dict[str, int] = {}
    cur = None
    for i, c in enumerate(top):
        t = _clean(c).lower()
        if "remaining" in t and "2p" in t:
            cur = "remaining"
        elif "ultimate" in t and "2p" in t:
            cur = "ultimate"
        elif t:
            cur = None
        if cur and _clean(units[i]).lower() == want_unit.lower() and cur not in spans:
            spans[cur] = i
    out = {}
    for r in rows[head + 2:]:
        name = _clean(r[name_col] if name_col < len(r) else "")
        if not name or "total" in name.lower():
            continue
        g = lambda k: _f(r[spans[k]]) if k in spans and spans[k] < len(r) else None
        out[name] = (g("remaining"), g("ultimate"))
    return out


def _profile_sheet(rows: list[list]) -> dict[str, dict[int, float]]:
    head = next((i for i, r in enumerate(rows[:10]) if any(_clean(c).lower() == "field" for c in r)), None)
    if head is None:
        return {}
    top = rows[head]
    name_col = next(i for i, c in enumerate(top) if _clean(c).lower() == "field")
    years = {i: _year(c) for i, c in enumerate(top) if _year(c)}
    out = {}
    for r in rows[head + 1:]:
        name = _clean(r[name_col] if name_col < len(r) else "")
        if not name or "total" in name.lower():
            continue
        out[name] = {y: v for i, y in years.items() if i < len(r) and (v := _f(r[i])) is not None}
    return out


def read_nz(path: Path) -> list[dict]:
    """New Zealand's fields from MBIE's reserves workbook, placed from the typed-in list."""
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    sheets = {ws.title.strip().lower(): _cells(ws) for ws in wb.worksheets}
    wb.close()
    pick = lambda *words: next((v for k, v in sheets.items() if all(w in k for w in words)), [])
    oil = _reserve_sheet(next((v for k, v in sheets.items() if k.startswith("oil")), []), "MMbbl")
    gas = _reserve_sheet(sheets.get("gas") or [], "PJ")
    oil_prof = _profile_sheet(pick("oil", "profile"))
    gas_prof = _profile_sheet(pick("gas", "profile"))
    m = re.search(r"(20\d\d)", path.name)
    as_of = int(m.group(1)) if m else None
    places = spec.typed_by_name("NZL")
    out, missing = [], []
    for name in sorted(set(oil) | set(gas)):
        t = places.get(name.lower())
        if not t:
            missing.append(name)
            continue
        o_rem, o_ult = oil.get(name, (None, None))
        g_rem, g_ult = gas.get(name, (None, None))
        rem = (o_rem or 0.0) + (g_rem or 0.0) / spec.GJ_PER_BOE if (o_rem is not None or g_rem is not None) else None
        ult = (o_ult or 0.0) + (g_ult or 0.0) / spec.GJ_PER_BOE if (o_ult is not None or g_ult is not None) else None
        years = sorted(set(oil_prof.get(name, {})) | set(gas_prof.get(name, {})))
        outlook = {y: ((oil_prof.get(name, {}).get(y) or 0.0) * 1000 / 365, (gas_prof.get(name, {}).get(y) or 0.0) * PJ_TO_MCM / 365) for y in years}
        first = next((y for y in years if sum(outlook[y]) > 0), None)
        now = outlook.get(first) if first else None
        out.append({"id": f"nz-{t['name'].lower().replace(' ', '-')}", "name": t["name"], "lat": t["lat"], "lon": t["lon"], "country": "NZL",
                    "kind": t.get("kind"), "status": "producing" if now else None,
                    "oil_kbd": now[0] if now else None, "gas_mcmd": now[1] if now else None, "year": first, "forecast": bool(now),
                    "reserves_mboe": rem, "recoverable_mboe": ult, "reserves_year": as_of,
                    "outlook": [[y, spec.boe_kbd(*outlook[y])] for y in years if sum(outlook[y]) > 0], "page": NZ_PAGE})
    if missing:
        log.info("nz_petroleum_reserves: no position typed in for %s (add them to contract oil_gas_fields.yaml)", ", ".join(missing))
    return out


class NZPetroleumReserves(Connector):
    source_id = "nz_petroleum_reserves"
    switch = "fields_fetch"
    fetch_every_days = 60

    def default_release(self, fetched_at: datetime) -> str:
        return str(fetched_at.year)

    def release_from_files(self, files: list[Path]) -> str | None:
        for f in files:
            m = re.search(r"(20\d\d)", f.name)
            if m:
                return m.group(1)
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        y = date.today().year
        for year in (y, y - 1, y - 2):  # published each year for 1 January, some months later
            url = NZ_FILE.format(y=year)
            try:
                self.get(url, raw_dir / f"petroleum-reserves-1-jan-{year}.xlsx", timeout=300)
                return url
            except (httpx.HTTPError, ConnectorError):
                continue
        raise ConnectorError(f"nz_petroleum_reserves: no reserves table found on {NZ_PAGE}; save the newest one into "
                             "var\\manual\\nz_petroleum_reserves, then run load.bat nz_petroleum_reserves")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.xlsx"))
        if not files:
            raise ConnectorError(f"nz_petroleum_reserves: no .xlsx in {raw_dir}")
        fields = read_nz(files[-1])
        if not fields:
            raise ConnectorError(f"nz_petroleum_reserves: no fields read from {files[-1].name}")
        self.layers = [_layer("nz", [field_feature(f, "nz") for f in fields],
                              "New Zealand's fields with reserves left and MBIE's forecast output (1 January table).")]
        log.info("nz_petroleum_reserves: %s fields", len(fields))
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- GEM (saved by hand)
def _norm(v) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).strip()


# Heading words for each field: the first heading containing all the words of any option wins.
GEM_MAIN = {
    "id": (("unit", "id"), ("gem", "id")),
    "name": (("unit", "name"), ("field", "name"), ("name",)),
    "country": (("country",),),
    "status": (("status",),),
    "fuel": (("fuel", "type"), ("fuel",)),
    "operator": (("operator",),),
    "owners": (("owner",),),
    "parent": (("parent",),),
    "found": (("discovery", "year"), ("discovery",)),
    "fid": (("fid",),),
    "first": (("production", "start"), ("start", "year")),
    "lat": (("latitude",), ("lat",)),
    "lon": (("longitude",), ("lon",)),
    "setting": (("onshore",), ("offshore",)),
    "basin": (("basin",),),
    "wiki": (("wiki",),),
}
GEM_PROD = {
    "id": (("unit", "id"), ("gem", "id")),
    "what": (("production", "reserves"), ("production", "or", "reserves")),
    "fuel": (("fuel", "description"), ("fuel",)),
    "class": (("reserves", "classification"), ("classification",)),
    "qty": (("quantity", "converted"), ("quantity",)),
    "units": (("units", "converted"), ("units",)),
    "year": (("data", "year"), ("year",)),
}
# Sheets that are not the field tables: notes, and the project-level tables (a project groups fields).
_GEM_SKIP = ("about", "metadata", "readme", "read me", "project", "change log", "changelog")


def reserves_rank(text) -> int | None:
    """How well a GEM reserves classification says what is left to produce: higher is better;
    None for amounts that are not reserves (oil in place, resources, contingent)."""
    t = str(text or "").lower()
    if any(w in t for w in ("in place", "resource", "contingent", "b2", "prospective")):
        return None
    if "remaining" in t:
        return 5
    if "2p" in t or "probable" in t:
        return 4
    if "1p" in t or "proved" in t or "proven" in t or "b1" in t:
        return 3
    if "eur" in t.split() or "recoverable" in t or "ultimate" in t:
        return 1  # counts what was already produced too
    return 2


def _fuel_total(parts: dict[str, float], gas: bool) -> float:
    """One field's amount from rows that split it by fuel description: gas streams overlap
    (gas, associated gas, sales gas) so the biggest is taken; liquids add up (oil + condensate
    + NGL) unless a row already gives them together (oil and condensate, liquids)."""
    if gas:
        return max(parts.values())
    whole = ("and", "liquids", "hydrocarbons", "total")
    together = [v for d, v in parts.items() if any(w in d.split() for w in whole)]
    apart = sum(v for d, v in parts.items() if not any(w in d.split() for w in whole))
    return max([apart, *together])


def _columns(header: list, spec_: dict) -> dict[str, int]:
    heads = [_norm(h) for h in header]
    out = {}
    for field, options in spec_.items():
        for words in options:
            hit = next((i for i, h in enumerate(heads) if h and all(w in h.split() for w in words) and i not in out.values()), None)
            if hit is not None:
                out[field] = hit
                break
    return out


def _gem_tables(path: Path) -> tuple[list[list], list[tuple[str, list[list]]]]:
    """(main rows, [(what, rows)] of production and reserves tables) from a GEM workbook, each
    from its heading row on. `what` is the sheet's own word for its amounts (production or
    reserves), for tables that do not say it in a column."""
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    main: list[list] = []
    amounts: list[tuple[str, list[list]]] = []
    for ws in wb.worksheets:
        title = ws.title.lower()
        if any(w in title for w in _GEM_SKIP):
            continue
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        for i, r in enumerate(rows[:15]):
            c = _columns(r, GEM_MAIN)
            if "lat" in c and "lon" in c and "name" in c:
                if len(rows) - i > len(main):
                    main = rows[i:]
                break
            p = _columns(r, GEM_PROD)
            if "id" in p and "qty" in p and "units" in p:
                amounts.append(("reserves" if "reserve" in title else "production", rows[i:]))
                break
    wb.close()
    return main, amounts


def gem_quantity(qty: float, units: str, what: str, fuel: str) -> tuple[str, float] | None:
    """A GEM quantity as ('oil_kbd' | 'gas_mcmd' | 'boe_kbd' | 'reserves_mboe', value), or None."""
    u = units.lower().replace("³", "3").replace(" ", "")
    reserves = "reserve" in what.lower()
    if reserves:
        if "boe" in u or "bbl" in u or "barrel" in u:
            return "reserves_mboe", qty * (1 if "million" in u or "mm" in u else 1e-6)
        if "m3" in u or "bcm" in u:
            scale = 1e3 if "billion" in u or "bcm" in u else 1 if "million" in u else 1e-6
            return "reserves_mboe", qty * scale * spec.BOE_PER_KSM3_GAS / 1000
        if "bcf" in u or "tcf" in u:
            bcm = qty * 0.0283168 * (1000 if "tcf" in u else 1)
            return "reserves_mboe", bcm * spec.BOE_PER_KSM3_GAS
        return None
    per_day = "/d" in u or "perday" in u or "day" in u
    if "boe" in u or "bbl" in u or "barrel" in u:
        kb = qty * (1000 if "million" in u or u.startswith("mm") else 1 if "thousand" in u or u.startswith("kb") else 1e-3)
        f = fuel.lower()
        liquid = "boe" not in u or (any(w in f for w in ("oil", "condensate", "liquid", "ngl", "lpg", "crude")) and "hydrocarbon" not in f)
        return ("oil_kbd" if liquid else "boe_kbd"), kb / (1 if per_day else 365)
    if "m3" in u or "bcm" in u:
        mcm = qty * (1e3 if "billion" in u or "bcm" in u else 1 if "million" in u else 1e-3 if "thousand" in u else 1e-6)
        return "gas_mcmd", mcm / (1 if per_day else 365)
    if "cf" in u:  # cubic feet: mmcf/d, bcf/y
        mcm = qty * 0.0283168 * (1000 if "bcf" in u else 1 if "mmcf" in u or "million" in u else 1e-3)
        return "gas_mcmd", mcm / (1 if per_day else 365)
    return None


def read_gem(path: Path) -> list[dict]:
    main, prod = _gem_tables(path)
    if not main:
        return []
    c = _columns(main[0], GEM_MAIN)
    get = lambda r, k: r[c[k]] if k in c and c[k] < len(r) else None
    out: dict[str, dict] = {}
    for r in main[1:]:
        lat, lon = _f(get(r, "lat")), _f(get(r, "lon"))
        name = _clean(get(r, "name"))
        if lat is None or lon is None or not name or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        uid = str(get(r, "id") or f"{name}|{lat:.3f}|{lon:.3f}")
        if uid in out:
            continue
        setting = str(get(r, "setting") or "").lower()
        owners = " / ".join(_clean(x) for x in (get(r, "owners"), get(r, "parent")) if x and _clean(x) not in ("", "-"))
        out[uid] = {"id": uid, "name": name, "lat": round(lat, 5), "lon": round(lon, 5), "country": iso3_of(get(r, "country")),
                    "kind": spec.kind_of(get(r, "fuel")), "status": spec.status_of(get(r, "status")),
                    "setting": "offshore" if "off" in setting else "onshore" if "on" in setting else None,
                    "operator": _clean(get(r, "operator")) or None, "owners": owners or None,
                    "found_year": _year(get(r, "found")), "fid": _year(get(r, "fid")), "first": _year(get(r, "first")),
                    "basin_name": _clean(get(r, "basin")) or None, "wiki": _clean(get(r, "wiki")) or None, "_y": {}}
    for what, rows in prod:
        p = _columns(rows[0], GEM_PROD)
        pg = lambda r, k: r[p[k]] if k in p and p[k] < len(r) else None
        for r in rows[1:]:
            f = out.get(str(pg(r, "id") or ""))
            qty = _f(pg(r, "qty"))
            if f is None or qty is None or qty < 0:
                continue
            fuel = _norm(pg(r, "fuel"))
            got = gem_quantity(qty, str(pg(r, "units") or ""), str(pg(r, "what") or what), fuel)
            if not got:
                continue
            key, v = got
            rank = 0
            if key == "reserves_mboe":
                rank = reserves_rank(pg(r, "class"))
                if rank is None:
                    continue
            gas = key == "gas_mcmd" or ("gas" in fuel.split() and "condensate" not in fuel.split())
            stream = f["_y"].setdefault((key, "gas" if gas else "liquid"), {})
            parts = stream.setdefault((_year(pg(r, "year")) or 0, rank), {})
            parts[fuel] = max(parts.get(fuel, 0.0), v)  # the same fuel twice in a year: one figure, not two
    for f in out.values():
        best: dict[str, tuple[int, float]] = {}
        for (key, stream), by in f["_y"].items():
            (y, _rank), parts = max(by.items(), key=lambda kv: kv[0])
            v = _fuel_total(parts, stream == "gas")
            y0, v0 = best.get(key, (0, 0.0))
            best[key] = (max(y, y0), v + v0)  # reserves: liquids and gas both in boe, added
        f["_y"] = best
    fields = []
    for f in out.values():
        got = f.pop("_y")
        oil, gas, boe = got.get("oil_kbd"), got.get("gas_mcmd"), got.get("boe_kbd")
        ys = [x[0] for x in (oil, gas, boe) if x]
        if oil or gas:
            f["oil_kbd"], f["gas_mcmd"] = (oil[1] if oil else None), (gas[1] if gas else None)
            f["year"] = max(x[0] for x in (oil, gas) if x) or None
        elif boe:
            f["oil_kbd"], f["year"] = boe[1], boe[0] or None  # a boe figure alone: sized as if all oil
        if got.get("reserves_mboe"):
            f["reserves_year"], f["reserves_mboe"] = got["reserves_mboe"][0] or None, got["reserves_mboe"][1]
        if not ys:
            f.pop("year", None)
        fields.append(f)
    return fields


class GEMOilGasFields(Connector):
    source_id = "gem_oil_gas_fields"
    manual = True
    keeps_files = False
    switch = "fields_fetch"

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return gem_release(files)

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError(f"{self.source_id}: Global Energy Monitor hands this file out through a form: download it from "
                             f"{GEM_PAGE} and save it into var\\manual\\{self.source_id}, then run load.bat {self.source_id}")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = [f for f in sorted(raw_dir.iterdir()) if f.suffix.lower() in (".xlsx", ".xlsm")]
        if not files:
            raise ConnectorError(f"{self.source_id}: no .xlsx in {raw_dir} (download the tracker from {GEM_PAGE} "
                                 f"and save it into var\\manual\\{self.source_id}, then run load.bat {self.source_id})")
        fields = [f for p in files for f in read_gem(p)]
        if not fields:
            raise ConnectorError(f"{self.source_id}: no fields with a position found in {', '.join(f.name for f in files)}")
        self.layers = [_layer("gem", [field_feature(f, "gem") for f in fields],
                              "Oil and gas fields from Global Energy Monitor's Global Oil and Gas Extraction Tracker (CC BY 4.0).")]
        log.info("%s: %s fields, %s with output", self.source_id, len(fields), sum(1 for f in fields if f.get("year")))
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- Wikidata
ENDPOINT = "https://query.wikidata.org/sparql"
# oil field, natural gas field, oil and gas field (both kinds), giant oil and gas field
WIKIDATA_CLASSES = {"Q211748": "oil", "Q1349255": "gas", "Q4291415": "both", "Q12132769": "oil", "Q5558483": "both"}
# Two steps per kind of field. The query service stops any query at 60 s (HTTP 500): all five kinds in
# one query hit that, and on 13 December 2026 so did plain oil fields (Q211748) alone, the OPTIONAL
# parts and labels for thousands of fields being the slow part. So: first the list (position, country,
# sitelinks: quick), then the rest for a few hundred fields at a time.
# The list query must be read in the order written (hint:optimizer "None"): left to the query planner it
# starts from every country code and ran past 60 s for oil fields alone (checked 15 December 2026: cut
# off at 61 s with HTTP 500 or a half-sent answer; 4 s in the written order).
WIKIDATA_LIST = """
SELECT ?f ?coord ?iso3 ?links WHERE {
  hint:Query hint:optimizer "None" .
  ?f wdt:P31 wd:%s .
  ?f wdt:P625 ?coord ; wdt:P17 ?c ; wikibase:sitelinks ?links .
  ?c wdt:P298 ?iso3 .
}"""
WIKIDATA_DETAIL = """
SELECT ?f ?fLabel ?operatorLabel ?ownerLabel ?found ?inception ?started ?closed ?image ?article WHERE {
  VALUES ?f { %s }
  OPTIONAL { ?f wdt:P137 ?operator . }
  OPTIONAL { ?f wdt:P127 ?owner . }
  OPTIONAL { ?f wdt:P575 ?found . }
  OPTIONAL { ?f wdt:P571 ?inception . }
  OPTIONAL { ?f wdt:P729 ?started . }
  OPTIONAL { ?f wdt:P576 ?closed . }
  OPTIONAL { ?f wdt:P18 ?image . }
  OPTIONAL { ?article schema:about ?f ; schema:isPartOf <https://en.wikipedia.org/> . }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}"""
WIKIDATA_BATCH = 200  # fields per detail query (also keeps the address short enough for a GET)


def read_wikidata(path: Path) -> list[dict]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["results"]["bindings"]
    except (OSError, json.JSONDecodeError, KeyError):
        return []
    val = lambda b, k: (b.get(k) or {}).get("value") or None
    out: dict[str, dict] = {}
    for b in rows:
        q = (val(b, "f") or "").rsplit("/", 1)[-1]
        mm = re.match(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)", val(b, "coord") or "")
        if not q or not mm:
            continue
        f = out.get(q)
        if f is None:
            name = val(b, "fLabel")
            if not name or (name.startswith("Q") and name[1:].isdigit()):
                continue
            f = out[q] = {"id": q, "name": name, "lon": round(float(mm.group(1)), 5), "lat": round(float(mm.group(2)), 5),
                          "country": iso3_of(val(b, "iso3")), "kind": WIKIDATA_CLASSES.get((val(b, "k") or "").rsplit("/", 1)[-1]),
                          "operator": None, "owners": None, "found_year": None, "first": None, "shut": None,
                          "image": None, "wiki": val(b, "article")}
        f["operator"] = f["operator"] or val(b, "operatorLabel")
        f["owners"] = f["owners"] or val(b, "ownerLabel")
        f["found_year"] = f["found_year"] or _year(val(b, "found")) or _year(val(b, "inception"))
        f["first"] = f["first"] or _year(val(b, "started"))
        f["shut"] = f["shut"] or _year(val(b, "closed"))
        f["image"] = f["image"] or commons_file(val(b, "image"))
    fields = list(out.values())
    for f in fields:
        if f["shut"]:
            f["status"] = "shut"
    return fields


class WikidataFields(Connector):
    source_id = "wikidata_fields"
    switch = "fields_fetch"
    fetch_every_days = 28

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        # Each kind: the list, then the details in batches, written as one file in the usual answer
        # layout. A query that fails is asked once more after a pause; failing again fails the whole
        # download, and the stored copy is kept.
        import tempfile

        with tempfile.TemporaryDirectory(prefix="wd-fields-") as work:
            work = Path(work)
            for q in WIKIDATA_CLASSES:
                listed: dict[str, dict] = {}
                for b in self._ask_wikidata(WIKIDATA_LIST % q, work / f"list_{q}.json", q):
                    listed.setdefault(b.get("f", {}).get("value", ""), b)
                listed.pop("", None)
                ids = [u.rsplit("/", 1)[-1] for u in listed]
                rows = []
                for i in range(0, len(ids), WIKIDATA_BATCH):
                    part = " ".join(f"wd:{x}" for x in ids[i:i + WIKIDATA_BATCH])
                    for b in self._ask_wikidata(WIKIDATA_DETAIL % part, work / f"detail_{q}_{i}.json", q):
                        base = listed.get(b.get("f", {}).get("value", ""))
                        if base:
                            rows.append({**base, **b, "k": {"type": "uri", "value": f"http://www.wikidata.org/entity/{q}"}})
                (raw_dir / f"wikidata_fields_{q}.json").write_text(json.dumps({"results": {"bindings": rows}}),
                                                                    encoding="utf-8")
                log.info("wikidata_fields: %s: %s fields", q, len(listed))
        return ENDPOINT

    def _ask_wikidata(self, query: str, dest: Path, q: str) -> list[dict]:
        for wait in (30, None):
            try:
                self.get(f"{ENDPOINT}?format=json&query={quote(query)}", dest, timeout=180, cached=False)
                time.sleep(2)  # be gentle with the shared query service
                return json.loads(dest.read_text(encoding="utf-8"))["results"]["bindings"]
            except (ConnectorError, httpx.HTTPError, ValueError, KeyError) as exc:
                why = re.sub(r"https://query\.wikidata\.org/sparql\?\S+", "the query", str(exc))[:200]
                if wait is None:
                    raise ConnectorError(f"wikidata_fields: the query service did not answer for {q} ({why}); "
                                         "the fields already stored are kept; try again later") from exc
                log.info("wikidata_fields: %s not answered (%s); asking again in %ss", q, why, wait)
                time.sleep(wait)
        return []

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        by_id: dict[str, dict] = {}
        for path in sorted(raw_dir.glob("*.json")):  # one file per kind (one file for all kinds before Dec 2026)
            for f in read_wikidata(path):
                by_id.setdefault(f["id"], f)
        fields = list(by_id.values())
        if not fields:
            raise ConnectorError(f"wikidata_fields: no fields read from {raw_dir}")
        self.layers = [_layer("wikidata", [field_feature(f, "wikidata") for f in fields],
                              "Oil and gas fields in Wikidata with a position and country (CC0).")]
        log.info("wikidata_fields: %s fields", len(fields))
        return EMPTY_OBSERVATIONS
