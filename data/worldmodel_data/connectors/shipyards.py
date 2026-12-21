"""Shipbuilding: who builds the world's ships, how busy the yards are month by month, and where
the yards are (worldmodel_contract.shipyards; Sectors > Shipyards and the Shipyards map layer).

unctad_ships
    UNCTADstat's merchant fleet tables: ships built by country of building (US.ShipBuilding) and
    ships broken up by country (US.ShipScrapping), in gross tonnes and as a share of the world,
    yearly from 2014. Read from the same data service the UNCTADstat data viewer uses (JSON),
    keyless; checked from a home PC in New Zealand on 21 December 2026 (figures to 2025).

fred_shipbuilding
    The US Federal Reserve's industrial production index for ship and boat building (NAICS 3366,
    FRED IPG3366S), monthly, seasonally adjusted, 2017 = 100. Needs the free FRED key (fred.py).

eurostat_shipbuilding
    Eurostat's monthly production index for building ships and boats (NACE C30.1, sts_inpr_m,
    seasonally and calendar adjusted, 2021 = 100): the EU, Germany, Spain, France, Italy,
    Lithuania and Türkiye publish it (other countries keep it confidential).

nbs_transport_equipment
    China's statistics bureau gives no free monthly ship figure outside China (its data site
    turns other countries away), so this is the closest monthly sign: the growth on a year
    before of value added in "railway, ship, aerospace and other transport equipment", from the
    bureau's monthly English release "Industrial Production Operation in <month>". The release
    pages are kept, so each refresh reads only the new ones (at most MAX_PAGES a time).

osm_shipyards
    Shipyard outlines from OpenStreetMap (landuse=industrial + industrial=shipyard, or
    industrial=shipyard alone), read like the power plant grounds: one 10-degree square at a time
    through Overpass, New Zealand first; each square again after a year. The app keeps the big
    ones (setting shipyards_osm_min_ha; any size in New Zealand and Australia) as watched yards.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import time
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

import duckdb
from worldmodel_contract import shipyards as spec

from worldmodel_data.connectors import fred
from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.markets import DatedRows
from worldmodel_data.connectors.outlook import fred_points
from worldmodel_data.connectors.power import OSMPowerSites, element_polygons
from worldmodel_data.connectors.tabular import Rows, entity_for, indicator, num
from worldmodel_data.connectors.transport import EUROSTAT, eu_entity, jsonstat_rows

log = logging.getLogger(__name__)


# ----------------------------------------------------------------------------- UNCTAD
UNCTAD_META = "https://unctadstat-api.unctad.org/api/reportMetadata/{report}"
UNCTAD_FACTS = "https://unctadstat-api.unctad.org/datamart-api/{report}/{version}/Facts"
UNCTAD_VERSION = "10002"  # the data version the viewer used on 21 December 2026, if the description is not read
UNCTAD_TABLES = {"US.ShipBuilding": (spec.BUILT_GT, spec.BUILT_SHARE), "US.ShipScrapping": (spec.RECYCLED_GT, spec.RECYCLED_SHARE)}


def unctad_rows(body: dict) -> list[tuple[str, str, int, float | None, float | None]]:
    """(economy code, label, year, gross tonnes, share of the world %) from a Facts answer, the
    whole fleet only (not by kind of ship)."""
    out = []
    for f in body.get("value") or []:
        st = f.get("ShipType") or {}
        if str(st.get("Code", "0")) not in ("0", ""):
            continue
        e = f.get("Economy") or {}
        try:
            year = int(f.get("Year"))
        except (TypeError, ValueError):
            continue
        gt = num((f.get("M7000") or {}).get("Value"))
        share = num((f.get("M5063") or {}).get("Value"))
        if gt is None and share is None:
            continue
        out.append((str(e.get("Code") or ""), str(e.get("Label") or ""), year, gt, share))
    return out


def unctad_entity(code: str, label: str) -> str | None:
    if code.strip("0") == "" or label.strip().lower() == "world":
        return "world"
    if not code.isdigit() or len(code) > 3:  # UNCTAD's own groups (developing economies, SIDS ...)
        return None
    return entity_for("m49", code)


class UNCTADShips(Connector):
    source_id = "unctad_ships"
    switch = "shipyards_fetch"
    fetch_every_days = 30

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        for report in UNCTAD_TABLES:
            meta = raw_dir / f"{report}.meta.json"
            version = UNCTAD_VERSION
            try:
                self.get(UNCTAD_META.format(report=report), meta, cached=False)
                version = str(json.loads(meta.read_text(encoding="utf-8")).get("version") or version)
            except Exception as exc:  # noqa: BLE001 - any failure: fall back to the known version
                log.info("unctad_ships: %s: table description not read (%s); trying version %s", report, exc, version)
            finally:
                meta.unlink(missing_ok=True)
            self.get(UNCTAD_FACTS.format(report=report, version=version), raw_dir / f"{report}.json")
        return UNCTAD_FACTS.format(report="US.ShipBuilding", version="...")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows = Rows()
        missed: set[str] = set()
        for report, (gt_id, share_id) in UNCTAD_TABLES.items():
            stem = report.replace(".", "[._]")
            for f in sorted(p for p in raw_dir.glob("*.json") if re.match(stem, p.name, re.IGNORECASE) and ".meta." not in p.name):
                try:
                    body = json.loads(f.read_text(encoding="utf-8"))
                except ValueError:
                    log.warning("unctad_ships: %s is not JSON; skipped", f.name)
                    continue
                for code, label, year, gt, share in unctad_rows(body):
                    ent = unctad_entity(code, label)
                    if not ent:
                        missed.add(label)
                        continue
                    rows.add("iso3", ent, gt_id, year, gt)
                    rows.add("iso3", ent, share_id, year, share)
        if not len(rows):
            raise ConnectorError(f"unctad_ships: no ships built or broken up found in {raw_dir}")
        if missed:
            log.info("unctad_ships: %s groups not matched (%s ...)", len(missed), ", ".join(sorted(missed)[:6]))
        words = "UNCTAD, from ship registers (merchant ships of 100 gross tonnes and more)."
        self.listed_indicators = [
            indicator(spec.BUILT_GT, "Ships built (gross tonnes)", "Gross tonnage of merchant ships completed in the country's yards "
                      f"in the year. {words}", "gross tonnes", "trade", self.source_id, "US.ShipBuilding M7000", decimals=0,
                      aggregation={"method": "sum"}, bounds=(0, 2e8)),
            indicator(spec.BUILT_SHARE, "Ships built (share of the world)", "The country's yards' share of the world's new merchant "
                      f"ships by gross tonnage. {words}", "%", "trade", self.source_id, "US.ShipBuilding M5063", decimals=2,
                      bounds=(0, 100)),
            indicator(spec.RECYCLED_GT, "Ships broken up (gross tonnes)", "Gross tonnage of merchant ships broken up (recycled) in the "
                      f"country in the year. {words}", "gross tonnes", "trade", self.source_id, "US.ShipScrapping M7000", decimals=0,
                      aggregation={"method": "sum"}, bounds=(0, 1e8)),
            indicator(spec.RECYCLED_SHARE, "Ships broken up (share of the world)", "The country's share of the world's merchant "
                      f"ships broken up, by gross tonnage. {words}", "%", "trade", self.source_id, "US.ShipScrapping M5063",
                      decimals=2, bounds=(0, 100)),
        ]
        return rows.stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- FRED (United States)
class FREDShipbuilding(Connector):
    source_id = "fred_shipbuilding"
    switch = "shipyards_fetch"
    fetch_every_days = 7
    SERIES = "IPG3366S"

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        why = fred.fetch_or_keep(self, self.SERIES, raw_dir / f"{self.SERIES}.csv")
        if why:
            log.warning("fred_shipbuilding: %s", why)
        return fred.GRAPH.format(id=self.SERIES)

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out = DatedRows()
        p = raw_dir / f"{self.SERIES}.csv"
        if p.exists():
            for d, v in fred_points(p):
                out.add("iso3", "USA", spec.MONTHLY[self.source_id][0], d.replace(day=1), v, freq="M")
        if not len(out):
            raise ConnectorError(f"fred_shipbuilding: no values read from {raw_dir}")
        ind, name, unit = spec.MONTHLY[self.source_id]
        self.listed_indicators = [indicator(
            ind, name, "Output of US ship and boat building yards (NAICS 3366), monthly, seasonally adjusted, 2017 = 100. "
            "Federal Reserve industrial production, FRED IPG3366S.", unit, "economy", self.source_id, self.SERIES,
            decimals=1, frequency="M", default_on=False, bounds=(0, 1000))]
        return out.stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- Eurostat (Europe)
EUROSTAT_QUERY = "format=JSON&lang=EN&nace_r2=C301&s_adj=SCA&unit=I21&indic_bt=PRD&sinceTimePeriod=2005-01"


def eurostat_entity(geo: str) -> str | None:
    if geo == "EU27_2020":
        return "eu"
    if geo.startswith(("EA", "EU")):
        return None
    return eu_entity(geo)


class EurostatShipbuilding(Connector):
    source_id = "eurostat_shipbuilding"
    switch = "shipyards_fetch"
    fetch_every_days = 14

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        url = EUROSTAT.format(code="sts_inpr_m", query=EUROSTAT_QUERY)
        self.get(url, raw_dir / "sts_inpr_m_C301.json")
        return url

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out = DatedRows()
        ind = spec.MONTHLY[self.source_id][0]
        f = raw_dir / "sts_inpr_m_C301.json"
        try:
            body = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConnectorError(f"eurostat_shipbuilding: {f.name} could not be read ({exc})") from exc
        for cell, v in jsonstat_rows(body):
            ent = eurostat_entity(str(cell.get("geo") or ""))
            m = re.fullmatch(r"(\d{4})-(\d{2})", str(cell.get("time") or ""))
            if ent and m:
                out.add("iso3", ent, ind, date(int(m.group(1)), int(m.group(2)), 1), v, freq="M")
        if not len(out):
            raise ConnectorError(f"eurostat_shipbuilding: no values in {f.name}")
        unit = spec.MONTHLY[self.source_id][2]
        self.listed_indicators = [indicator(
            ind, "Ship and boat building output (Eurostat index)", "Output of ship and boat building yards (NACE C30.1), monthly, "
            "seasonally and calendar adjusted, 2021 = 100. Eurostat sts_inpr_m; published for the EU, Germany, Spain, France, "
            "Italy, Lithuania and Türkiye (other countries keep it confidential).", unit, "economy", self.source_id,
            "sts_inpr_m C301", decimals=1, frequency="M", default_on=False, bounds=(0, 1000))]
        return out.stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- China's statistics bureau
NBS_LIST = "https://www.stats.gov.cn/english/PressRelease/"
NBS_LIST_PAGES = 6       # list pages looked through for releases not yet kept
MAX_PAGES = 30           # releases read in one refresh (the first one fills the past two years or so)
NBS_GAP = 3.0            # seconds between pages
NBS_ROW = "railway, ship, aerospace"
MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september",
                                      "october", "november", "december"), 1)}


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._text).split())))
            self._href = None


class _Rows(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None
        self._row: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None


def release_month(title: str) -> date | None:
    """'Industrial Production Operation in November 2026' -> 2026-11-01."""
    m = re.search(r"industrial production operation in ([a-z]+)\s+(\d{4})", title.lower())
    if not m or m.group(1) not in MONTHS:
        return None
    return date(int(m.group(2)), MONTHS[m.group(1)], 1)


def release_links(html: str, base: str = NBS_LIST) -> list[tuple[date, str]]:
    """(month, address) of every monthly industrial production release linked from a list page."""
    p = _Links()
    p.feed(html)
    out = {}
    for href, text in p.links:
        m = release_month(re.sub(r"^\d+\.\s*", "", text))
        if m and href:
            out[m] = urljoin(base, href)
    return sorted(out.items())


def transport_growth(html: str) -> float | None:
    """The month's growth on a year before of value added in railway, ship, aerospace and other
    transport equipment, from a release page (the first figure in that row; the second is the
    year so far)."""
    p = _Rows()
    p.feed(html)
    for r in p.rows:
        if r and NBS_ROW in r[0].lower():
            for c in r[1:]:
                v = num(c)
                if v is not None:
                    return v
    return None


class NBSTransportEquipment(Connector):
    source_id = "nbs_transport_equipment"
    switch = "shipyards_fetch"
    fetch_every_days = 10
    keeps_files = True  # the release pages already read are kept and carried into each new vintage

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        prev = self.last_vintage_dir(raw_dir)
        have = {p.name for p in prev.glob("nbs_*.html")} if prev else set()
        if prev:
            for p in prev.glob("nbs_*.html"):
                shutil.copy2(p, raw_dir / p.name)
        want: dict[date, str] = {}
        for i in range(NBS_LIST_PAGES):
            page = NBS_LIST if i == 0 else f"{NBS_LIST}index_{i}.html"
            dest = raw_dir / f"_list_{i}.html"
            try:
                self.get(page, dest, cached=False)
            except ConnectorError as exc:
                if i == 0:
                    raise
                log.info("nbs_transport_equipment: list page %s not read (%s)", i, exc)
                break
            found = release_links(dest.read_text(encoding="utf-8", errors="replace"), page)
            dest.unlink(missing_ok=True)
            for m, url in found:
                want.setdefault(m, url)
            if found and all(f"nbs_{m:%Y-%m}.html" in have for m, _ in found):
                break  # this page's releases are all kept already: older pages are too
            time.sleep(NBS_GAP)
        todo = [(m, u) for m, u in sorted(want.items(), reverse=True) if f"nbs_{m:%Y-%m}.html" not in have][:MAX_PAGES]
        for m, url in todo:
            self.get(url, raw_dir / f"nbs_{m:%Y-%m}.html", cached=False)
            time.sleep(NBS_GAP)
        if not todo and not have:
            raise ConnectorError("nbs_transport_equipment: no 'Industrial Production Operation' releases found on "
                                 f"{NBS_LIST} (the page may have changed)")
        log.info("nbs_transport_equipment: %s new releases read, %s kept", len(todo), len(have))
        return NBS_LIST

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out = DatedRows()
        ind = spec.MONTHLY[self.source_id][0]
        for f in sorted(raw_dir.glob("nbs_*.html")):
            m = re.fullmatch(r"nbs_(\d{4})-(\d{2})\.html", f.name)
            v = transport_growth(f.read_text(encoding="utf-8", errors="replace")) if m else None
            if m and v is not None:
                out.add("iso3", "CHN", ind, date(int(m.group(1)), int(m.group(2)), 1), v, freq="M")
        if not len(out):
            raise ConnectorError(f"nbs_transport_equipment: no railway, ship and aerospace row found in the releases in {raw_dir}")
        unit = spec.MONTHLY[self.source_id][2]
        self.listed_indicators = [indicator(
            ind, "China: railway, ship and aircraft making (growth)", "Growth on the same month a year before of value added in "
            "China's railway, ship, aerospace and other transport equipment industry (firms above the designated size). The "
            "closest free monthly sign of China's shipyards: the statistics bureau's ship output figures are not open outside "
            "China. National Bureau of Statistics, monthly release 'Industrial Production Operation'.", unit, "economy",
            self.source_id, "Industrial Production Operation", decimals=1, frequency="M", default_on=False, bounds=(-100, 300))]
        return out.stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- OpenStreetMap shipyards
def shipyard_query(w: float, s: float, size: float) -> str:
    b = f"({s},{w},{s + size},{w + size})"
    return (f'[out:json][timeout:180][maxsize:268435456];(way["industrial"="shipyard"]{b};'
            f'relation["industrial"="shipyard"]{b};way["landuse"="shipyard"]{b};);out body geom;')


def shipyard_rows(body: dict) -> list[tuple]:
    """geo_features rows (layer shipyards_osm): each yard's outline with its name, operator and
    area; rank 1 for 50 ha and more, 2 for 10 ha, else 3. Yards under 1 ha are left out."""
    rows = []
    for el in body.get("elements") or []:
        t = el.get("tags") or {}
        geom, area = element_polygons(el)
        if not geom or area < 1e4:
            continue
        ha = area / 1e4
        name = t.get("name:en") or t.get("name") or t.get("operator")
        props = {"name": name, "operator": (t.get("operator") or "")[:80] or None, "ha": round(ha, 1),
                 "osm": f"{el['type']}/{el['id']}", "wiki": t.get("wikipedia") or None}
        rank = 1 if ha >= spec.OSM_MIN_HA else 2 if ha >= 10 else 3
        rows.append((spec.OSM_LAYER, f"{el['type'][0]}{el['id']}", name or "Shipyard", rank,
                     {k: v for k, v in props.items() if v is not None}, [], geom))
    return rows


class OSMShipyards(OSMPowerSites):
    """Shipyard outlines from OpenStreetMap, read like the power plant grounds: one 10-degree square
    at a time through Overpass, New Zealand first, at most 20 minutes a refresh, resuming where it
    stopped; each square again after a year."""

    source_id = "osm_shipyards"
    switch = "shipyards_osm_fetch"
    file_prefix = "osm_shipyards"
    stage_version = 1
    fetch_version = 1
    again_days = 330

    def query(self, w: float, s: float, size: float) -> str:
        return shipyard_query(w, s, size)

    def rows(self, body: dict) -> list[tuple]:
        return shipyard_rows(body)
