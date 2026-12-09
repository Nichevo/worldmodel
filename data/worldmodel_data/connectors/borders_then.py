"""Country borders as they were, month by month, for the map's "Borders of the time" layer.

cshapes
    CShapes 2.0 (ETH Zurich / GIGA Hamburg, CC BY-NC-SA 4.0): the outline of every
    independent state, and of most colonies, from 1886 to the end of 2019. Each feature
    is one state between two dates (a new feature starts whenever its border changed):
        https://icr.ethz.ch/data/cshapes/CShapes-2.0.geojson   (about 26 MB)
    Properties used: cntry_name, gwcode (Gleditsch and Ward code), gwsyear/gwsmonth/gwsday
    (start), gweyear/gwemonth/gweday (end), capname, caplong, caplat. Shapes still in use
    at the end of 2019 are kept open-ended, so the layer also answers for later months
    (borders since 2020 have not changed except by occupation, which CShapes does not draw).
    Simplified to about 2 km and kept as the map layer borders_then (one row per state
    and period). The Gleditsch and Ward code is matched to our entity of the time
    (Soviet Union before 1992, Russia after; Yugoslavia, North and South Yemen...);
    colonies and provinces keep no entity, so they are drawn but never coloured by an
    alliance. If the download fails, save CShapes-2.0.geojson (or a .zip of it) from
    icr.ethz.ch/data/cshapes into var\\manual\\cshapes.
"""

from __future__ import annotations

import json
import logging
import zipfile
from datetime import date, datetime
from pathlib import Path

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.timezones import zone_geometry
from worldmodel_data.connectors.transport import stage_geo

log = logging.getLogger(__name__)

CSHAPES = "https://icr.ethz.ch/data/cshapes/CShapes-2.0.geojson"
BORDERS_TOL = 0.02  # degrees, about 2 km
LAST_YEAR = 2019  # the newest year in CShapes 2.0: shapes that reach it are kept open-ended

# Gleditsch and Ward code -> our entity. A list holds (until, entity) pairs, picked by the
# shape's start date. None: a colony, province or territory we keep no entity for.
GW: dict[int, str | None | list[tuple[date, str | None]]] = {
    2: "USA", 6: "PRI", 20: "CAN", 31: "BHS", 40: "CUB", 41: "HTI", 42: "DOM", 51: "JAM", 52: "TTO", 53: "BRB",
    65: "GLP", 66: "MTQ", 70: "MEX", 80: "BLZ", 90: "GTM", 91: "HND", 92: "SLV", 93: "NIC", 94: "CRI", 95: "PAN",
    100: "COL", 101: "VEN", 110: "GUY", 115: "SUR", 120: "GUF", 130: "ECU", 135: "PER", 140: "BRA", 145: "BOL",
    150: "PRY", 155: "CHL", 160: "ARG", 165: "URY",
    200: "GBR", 205: "IRL", 210: "NLD", 211: "BEL", 212: "LUX", 220: "FRA", 225: "CHE", 230: "ESP", 235: "PRT",
    255: "DEU", 260: "DEU", 265: "DDR", 290: "POL", 305: "AUT", 310: "HUN", 315: "CSK", 316: "CZE", 317: "SVK",
    325: "ITA", 338: "MLT", 339: "ALB", 340: "SRB", 341: "MNE", 343: "MKD", 344: "HRV",
    345: [(date(1992, 4, 26), "YUG"), (date(9999, 1, 1), "SCG")],
    346: "BIH", 347: "XKX", 349: "SVN", 350: "GRC", 352: "CYP", 355: "BGR", 359: "MDA", 360: "ROU",
    365: [(date(1922, 12, 29), None), (date(1991, 12, 25), "SUN"), (date(9999, 1, 1), "RUS")],
    366: "EST", 367: "LVA", 368: "LTU", 369: "UKR", 370: "BLR", 371: "ARM", 372: "GEO", 373: "AZE", 375: "FIN",
    380: "SWE", 385: "NOR", 390: "DNK", 395: "ISL",
    402: "CPV", 404: "GNB", 411: "GNQ", 420: "GMB", 432: "MLI", 433: "SEN", 434: "BEN", 435: "MRT", 436: "NER",
    437: "CIV", 438: "GIN", 439: "BFA", 450: "LBR", 451: "SLE", 452: "GHA", 461: "TGO", 471: "CMR", 475: "NGA",
    481: "GAB", 482: "CAF", 483: "TCD", 484: "COG", 490: "COD", 500: "UGA", 501: "KEN", 510: "TZA", 516: "BDI",
    517: "RWA", 520: "SOM", 522: "DJI", 530: "ETH", 531: "ERI", 540: "AGO", 541: "MOZ", 551: "ZMB", 552: "ZWE",
    553: "MWI", 560: "ZAF", 565: "NAM", 570: "LSO", 571: "BWA", 572: "SWZ", 580: "MDG", 581: "COM", 585: "REU",
    590: "MUS", 600: "MAR", 615: "DZA", 616: "TUN", 620: "LBY", 625: "SDN", 626: "SSD",
    630: "IRN", 640: "TUR", 645: "IRQ", 651: "EGY", 652: "SYR", 660: "LBN", 663: "JOR", 666: "ISR", 670: "SAU",
    678: [(date(1990, 5, 21), "YAR"), (date(9999, 1, 1), "YEM")], 680: "YMD",
    690: "KWT", 692: "BHR", 694: "QAT", 696: "ARE", 698: "OMN",
    700: "AFG", 701: "TKM", 702: "TJK", 703: "KGZ", 704: "UZB", 705: "KAZ", 710: "CHN", 712: "MNG", 713: "TWN",
    731: "PRK", 732: "KOR", 740: "JPN", 750: "IND", 760: "BTN", 770: "PAK", 771: "BGD", 775: "MMR", 780: "LKA",
    781: "MDV", 790: "NPL", 800: "THA", 811: "KHM", 812: "LAO", 815: "VNM", 816: "VNM", 817: "RVN", 820: "MYS",
    830: "SGP", 835: "BRN", 840: "PHL", 850: "IDN", 860: "TLS",
    900: "AUS", 910: "PNG", 920: "NZL", 930: "NCL", 940: "SLB", 950: "FJI", 960: "PYF",
}


def gw_entity(gw: int, start: date) -> str | None:
    """Our entity for a Gleditsch and Ward code on a shape's first day, or None."""
    e = GW.get(gw)
    if isinstance(e, list):
        return next((ent for until, ent in e if start <= until), None)
    return e


def _day(p: dict, y: str, m: str, d: str) -> date | None:
    try:
        return date(int(p[y]), int(p.get(m) or 1), int(p.get(d) or 1))
    except (KeyError, TypeError, ValueError):
        return None


def border_rows(features: list[dict], tol: float = BORDERS_TOL) -> list[tuple]:
    """geo_features rows (layer borders_then): one per state and period, with from/to dates."""
    rows = []
    for ft in features:
        p = ft.get("properties") or {}
        start = _day(p, "gwsyear", "gwsmonth", "gwsday")
        end = _day(p, "gweyear", "gwemonth", "gweday")
        try:
            gw = int(p.get("gwcode"))
        except (TypeError, ValueError):
            continue
        if not start or not end:
            continue
        geom = zone_geometry(ft.get("geometry") or {}, tol)
        if not geom:
            continue
        name = str(p.get("cntry_name") or "").strip() or f"State {gw}"
        ent = gw_entity(gw, start)
        props = {"gw": gw, "entity": ent or "", "from": start.isoformat(),
                 "to": "" if end.year >= LAST_YEAR else end.isoformat(),
                 "cap": str(p.get("capname") or "").strip()}
        for k, src in (("caplon", "caplong"), ("caplat", "caplat")):
            try:
                props[k] = round(float(p.get(src)), 3)
            except (TypeError, ValueError):
                pass
        rows.append(("borders_then", f"{gw}-{start.isoformat()}", name, 1, props, [ent] if ent else [], geom))
    return rows


def read_geojson(path: Path) -> list[dict]:
    """The features of CShapes-2.0.geojson, or of a .zip holding it."""
    try:
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as z:
                name = next((n for n in z.namelist() if n.lower().endswith((".geojson", ".json"))), None)
                if not name:
                    return []
                with z.open(name) as f:
                    d = json.load(f)
        else:
            d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        log.warning("cshapes: could not read %s (%s)", path.name, e)
        return []
    return (d.get("features") or []) if isinstance(d, dict) else []


class CShapes(Connector):
    source_id = "cshapes"
    switch = "borders_then_fetch"
    fetch_every_days = 365  # CShapes is updated every few years

    def default_release(self, fetched_at: datetime) -> str:
        return "2.0"

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(CSHAPES, raw_dir / "CShapes-2.0.geojson", timeout=300)
        return CSHAPES

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows: list[tuple] = []
        for f in sorted(p for p in raw_dir.iterdir() if p.suffix.lower() in (".geojson", ".json", ".zip")):
            rows = border_rows(read_geojson(f))
            if rows:
                break
        if not rows:
            raise ConnectorError(f"cshapes: no state outlines read from {raw_dir}")
        self.history_queries = {"geo_features": stage_geo(con, rows)}
        log.info("cshapes: %s state outlines", len(rows))
        return EMPTY_OBSERVATIONS
