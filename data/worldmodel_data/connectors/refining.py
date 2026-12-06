"""Oil refineries for the map's Refineries layer and the Oil sector's "which crude each refinery
takes" card (Settings > Transport and networks, "Power plants and power lines" also covers this).

eia_refineries
    EIA's yearly Refinery Capacity Report (refcapYY.xlsx, public domain): every US refinery's
    crude capacity and its downstream units (coking, catalytic cracking, hydrocracking), from
    which its kind is worked out (a coker: deep conversion; a cracker or hydrocracker: cracking;
    neither: simple). EIA's Company Level Imports (impaYYd.xlsx, the last full year): every
    crude cargo a refinery imported, with its country, barrels, API gravity and sulfur; each
    refinery gets the barrel-weighted average and its main suppliers. EIA hides some importers
    ("UNKNOWN PROCESSOR-TX"); those count only in the state totals. The files give a town, not
    a position, so each refinery is put at its town's centre from GeoNames cities500 (CC BY).
    Refineries outside the US come from the contract's hand-checked refineries.yaml.
"""

from __future__ import annotations

import logging
import re
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import duckdb

from worldmodel_contract import sectors as sec
from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.layers import collection, feature

log = logging.getLogger(__name__)

EIA = "https://www.eia.gov/petroleum/"
REFCAP_URL = EIA + "refinerycapacity/refcap{yy:02d}.xlsx"
IMPORTS_URL = EIA + "imports/companylevel/archive/{year}/data/impa{yy:02d}d.xlsx"
CITIES_URL = "https://download.geonames.org/export/dump/cities500.zip"

# refcap PRODUCT names counted for each unit (barrels per calendar day, or per stream day for
# downstream units, as the file gives them)
UNITS = {
    "THERM CRACKING, DELAYED COKING": "coking", "THERM CRACKING, FLUID COKING": "coking",
    "CAT CRACKING: FRESH FEED": "cracking",
    "CAT HYDROCRACKING, GAS OIL": "hydrocracking", "CAT HYDROCRACKING, DISTILLATE": "hydrocracking",
    "CAT HYDROCRACKING, RESIDUAL": "hydrocracking",
    "VACUUM DISTILLATION": "vacuum",
}
STATES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
    "Connecticut": "CT", "Delaware": "DE", "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID",
    "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA",
    "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN",
    "Mississippi": "MS", "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
    "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY", "North Carolina": "NC",
    "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR", "Pennsylvania": "PA",
    "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX",
    "Utah": "UT", "Vermont": "VT", "Virginia": "VA", "Washington": "WA", "West Virginia": "WV",
    "Wisconsin": "WI", "Wyoming": "WY",
}
ASPHALT_SHARE = 0.3  # a simple refinery making this much asphalt for its crude is an asphalt plant

# refinery sites whose name is not a GeoNames town
TOWN = {"GALVESTON BAY": "TEXAS CITY", "KERN": "BAKERSFIELD", "WILMINGTON REFINERY": "WILMINGTON",
        "WILMINGTON ASPHALT PLANT": "WILMINGTON", "TULSA EAST": "TULSA", "TULSA WEST": "TULSA",
        "CORPUS CHRISTI EAST": "CORPUS CHRISTI", "CORPUS CHRISTI WEST": "CORPUS CHRISTI",
        "COMMERCE CITY EAST": "COMMERCE CITY", "COMMERCE CITY WEST": "COMMERCE CITY", "PRUDHOE BAY": "DEADHORSE",
        "EVANSVILLE": "EVANSVILLE", "SAINT PAUL": "SAINT PAUL PARK", "GARYVILLE": "GARYVILLE"}
# extra words that tell an import file's facility name from the capacity report's town
NOISE = re.compile(r"\b(REFINERY|REFINING|REFG|RP|PLANT|TERMINAL|TERML|CO|LLC|LP|INC)\b")
# import file names → capacity report towns where the two disagree
SAME_SITE = {"PINE BEND": "SAINT PAUL", "CHERRY POINT": "FERNDALE", "SAINT CHARLES": "NORCO", "CITGO LEMONT": "LEMONT",
             "CARSON/WILMINGTON": "CARSON", "PUGET SOUND": "ANACORTES", "ST PAUL PARK REFINING": "SAINT PAUL",
             "TORRANCE": "TORRANCE", "LOS ANGELES": "WILMINGTON REFINERY", "BAYWAY": "LINDEN", "RAWLINS": "SINCLAIR",
             "ROGERSLACY": "SANDERSVILLE", "SUN": "TYLER"}


def kind_of(units: dict[str, float]) -> str:
    """deep (a coker), cracking (a catalytic cracker or hydrocracker) or simple."""
    if units.get("coking", 0) > 0:
        return "deep"
    if units.get("cracking", 0) > 0 or units.get("hydrocracking", 0) > 0:
        return "cracking"
    return "simple"


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", NOISE.sub(" ", (s or "").upper().replace("&AMP;", "&"))).strip()


def _sheet_rows(path: Path) -> list[dict]:
    """The first sheet as dicts keyed by its header row."""
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    rows = wb.worksheets[0].iter_rows(values_only=True)
    head = [str(h or "").strip().upper() for h in next(rows, [])]
    out = [dict(zip(head, r)) for r in rows]
    wb.close()
    return out


def _f(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def capacity_sites(rows: list[dict]) -> dict[tuple[str, str, str], dict]:
    """Each refinery in the capacity report, keyed (state, town, company) as two companies can
    have a refinery in one town: crude capacity (barrels per calendar day) and its units
    (barrels per stream day)."""
    sites: dict[tuple[str, str, str], dict] = {}
    for r in rows:
        state, town = str(r.get("STATE_NAME") or "").strip(), str(r.get("SITE") or "").strip().upper()
        product, supply = str(r.get("PRODUCT") or "").strip().upper(), str(r.get("SUPPLY") or "")
        if not state or not town:
            continue
        company = str(r.get("COMPANY_NAME") or "").strip()
        s = sites.setdefault((state, town, company), {"company": company, "crude": 0.0, "units": defaultdict(float)})
        if product == "TOTAL OPERABLE CAPACITY" and "calendar day" in supply:
            s["crude"] += _f(r.get("QUANTITY"))
        elif product in UNITS and "Current Year" in supply and "stream day" in supply:
            s["units"][UNITS[product]] += _f(r.get("QUANTITY"))
        elif product.startswith("ASPHALT") and "Production Capacity, Current Year" in supply:
            s["units"]["asphalt"] += _f(r.get("QUANTITY"))
    return {k: v for k, v in sites.items() if v["crude"] > 0}


def import_sites(rows: list[dict]) -> tuple[dict[tuple[str, str, str], dict], dict[str, dict]]:
    """Crude imports by refinery (state, facility, company) and by state: barrels (thousand),
    barrel-weighted API gravity and sulfur, and barrels by country of origin."""
    by_site: dict[tuple[str, str, str], dict] = {}
    by_state: dict[str, dict] = {}
    for r in rows:
        if str(r.get("PROD_NAME") or "").strip().lower() != "crude oil":
            continue
        q = _f(r.get("QUANTITY"))
        if q <= 0:
            continue
        state = str(r.get("STATE_NAME") or "").strip().title()
        site = str(r.get("PCOMP_SNAM") or "").strip().upper()
        api, sul, ctry = _f(r.get("APIGRAVITY")), _f(r.get("SULFUR")), str(r.get("CNTRY_NAME") or "").strip().title()
        for key, book in (((state, site, str(r.get("PCOMP_RNAM") or "").strip().upper()), by_site), (state, by_state)):
            if book is by_site and (not site or site.startswith("UNKNOWN PROCESSOR")):
                continue
            b = book.setdefault(key, {"kb": 0.0, "api": 0.0, "sulfur": 0.0, "from": defaultdict(float)})
            b["kb"] += q
            b["api"] += q * api
            b["sulfur"] += q * sul
            b["from"][ctry] += q
    for book in (by_site, by_state):
        for b in book.values():
            b["api"], b["sulfur"] = round(b["api"] / b["kb"], 1), round(b["sulfur"] / b["kb"], 2)
    return by_site, by_state


def _first_word(company: str) -> str:
    return (_clean(company).split(" ") or [""])[0]


def match_site(state: str, name: str, company: str, sites: dict) -> tuple[str, str, str] | None:
    """The capacity report refinery an import file facility belongs to: same state, and the
    same town (after known renames) or a town inside the name, the company deciding between two
    in one town; else the one refinery of that company in the state."""
    here = [k for k in sites if k[0] == state]
    clean, first = _clean(name), _first_word(company)
    town = SAME_SITE.get(clean) or SAME_SITE.get(name)
    hits = [k for k in here if k[1] == town] if town else []
    if not hits:
        hits = [k for k in here if clean == _clean(k[1]) or (len(k[1]) > 3 and (k[1] in name or _clean(k[1]) in clean))]
    if len(hits) > 1:
        hits = [k for k in hits if _first_word(k[2]) == first] or hits[:1]
    if hits:
        return hits[0]
    mine = [k for k in here if first and _first_word(k[2]) == first]
    return mine[0] if len(mine) == 1 else None


SHORT = {"Bp", "Llc", "Lp", "Usa", "Us", "Chs", "Cvr", "Hf", "Pdv", "Wrb", "Par", "Cpi", "Ii", "Cvl", "Wyn"}


def nice(company: str) -> str:
    return " ".join(w.upper() if w in SHORT else w for w in company.title().split(" "))


def us_towns(path: Path) -> dict[tuple[str, str], tuple[float, float]]:
    """GeoNames places in the US: (state code, upper-case name) → (lat, lon), the biggest
    place winning when two share a name."""
    out: dict[tuple[str, str], tuple[float, float, float]] = {}
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".txt"))
        for line in z.read(name).decode("utf-8", errors="replace").splitlines():
            p = line.split("\t")
            if len(p) < 15 or p[8] != "US":
                continue
            pop = _f(p[14])
            for n in {p[1].upper(), p[2].upper()}:
                key = (p[10], n.replace("ST. ", "SAINT "))
                if key not in out or pop > out[key][2]:
                    out[key] = (float(p[4]), float(p[5]), pop)
    return {k: (v[0], v[1]) for k, v in out.items()}


def place(state: str, town: str, towns: dict) -> tuple[float, float] | None:
    code = STATES.get(state)
    for t in (TOWN.get(town, town), re.sub(r"\b(EAST|WEST|NORTH|SOUTH)$", "", town).strip(), town.replace("SAINT ", "ST ")):
        if (code, t) in towns:
            return towns[(code, t)]
    return None


def _top(book: dict, n: int = 3) -> list[list]:
    total = sum(book.values()) or 1
    return [[c, round(100 * v / total)] for c, v in sorted(book.items(), key=lambda kv: -kv[1])[:n]]


def us_features(sites: dict, by_site: dict, towns: dict, year: int | None) -> tuple[list[dict], list[str]]:
    joined: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for (state, name, company), b in by_site.items():
        k = match_site(state, name, company, sites)
        if k:
            joined[k].append(b)
    feats, unplaced = [], []
    for (state, town, _), s in sites.items():
        pos = place(state, town, towns)
        if pos is None:
            unplaced.append(f"{town}, {state}")
            continue
        units = {k: round(v / 1000, 1) for k, v in s["units"].items() if v > 0}
        props = {"name": f"{town.title()} ({nice(s['company'])})", "country": "USA", "state": state,
                 "kbd": round(s["crude"] / 1000, 1), "kind": kind_of(s["units"]), "status": "running", "source": "EIA",
                 **{f"{k}_kbd": v for k, v in units.items()}, "placed": "town"}
        if props["kind"] == "simple" and s["units"].get("asphalt", 0) >= ASPHALT_SHARE * s["crude"]:
            props["note"] = "Mostly makes asphalt for roads, so it wants heavy crude even without a coker."
        got = joined.get((state, town, s["company"]))
        if got:
            kb = sum(b["kb"] for b in got)
            frm: dict[str, float] = defaultdict(float)
            for b in got:
                for c, v in b["from"].items():
                    frm[c] += v
            props.update({"imports_kbd": round(kb / 365, 1), "imports_api": round(sum(b["api"] * b["kb"] for b in got) / kb, 1),
                          "imports_sulfur": round(sum(b["sulfur"] * b["kb"] for b in got) / kb, 2),
                          "imports_from": _top(frm), "imports_year": year})
        feats.append(feature({"type": "Point", "coordinates": [pos[1], pos[0]]}, props))
    return feats, unplaced


def world_features() -> list[dict]:
    return [feature({"type": "Point", "coordinates": [r["lon"], r["lat"]]}, {
        "name": r["name"], "country": r["c"], "kbd": r["kbd"], "kind": r["kind"], "status": r["status"],
        "closed": r.get("closed"), "note": r.get("note"), "source": "hand-checked", "placed": "site"}) for r in sec.refineries()]


class EIARefineries(Connector):
    source_id = "eia_refineries"
    switch = "power_fetch"
    fetch_every_days = 90

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def _first(self, urls: list[tuple[str, Path]]) -> str | None:
        for url, dest in urls:
            try:
                self.get(url, dest)
                return url
            except Exception as exc:  # noqa: BLE001 - a year not out yet: try the one before
                log.info("eia_refineries: %s not there (%s)", url, exc)
                dest.unlink(missing_ok=True)
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        year = int(release[:4])
        got = [self._first([(REFCAP_URL.format(yy=y % 100), raw_dir / f"refcap{y % 100:02d}.xlsx") for y in (year, year - 1)]),
               self._first([(IMPORTS_URL.format(year=y, yy=y % 100), raw_dir / f"impa{y % 100:02d}d.xlsx") for y in (year - 1, year - 2)])]
        if not any(got):
            raise ConnectorError("eia_refineries: neither the refinery capacity report nor the company imports file could be read from eia.gov")
        self.get(CITIES_URL, raw_dir / "cities500.zip")
        return " ".join(u for u in got if u) + " " + CITIES_URL

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        cap = sorted(raw_dir.glob("refcap*.xlsx"))
        imp = sorted(raw_dir.glob("impa*d.xlsx"))
        cities = raw_dir / "cities500.zip"
        feats = world_features()
        if cap and cities.exists():
            sites = capacity_sites(_sheet_rows(cap[-1]))
            by_site, by_state = import_sites(_sheet_rows(imp[-1])) if imp else ({}, {})
            year = 2000 + int(re.search(r"impa(\d\d)d", imp[-1].name).group(1)) if imp else None
            us, unplaced = us_features(sites, by_site, us_towns(cities), year)
            if unplaced:
                log.info("eia_refineries: %d refineries not placed (no GeoNames town): %s", len(unplaced), ", ".join(unplaced[:12]))
            feats += us
            hidden = sum(b["kb"] for b in by_state.values()) - sum(b["kb"] for b in by_site.values())
            if hidden > 0:
                log.info("eia_refineries: %.0f thousand barrels of crude imports went to refineries EIA does not name", hidden)
        elif not cap:
            log.warning("eia_refineries: no refinery capacity report in %s; only refineries outside the US are mapped", raw_dir)
        feats.sort(key=lambda f: -(f["properties"].get("kbd") or 0))
        self.layers = [{"layer_id": "refineries", "name": "Oil refineries", "kind": "point", "feature_count": len(feats),
                        "description": "Oil refineries sized by crude capacity and coloured by kind (simple, cracking, deep conversion); "
                                       "US ones with the crude they import (EIA), others hand-checked.",
                        "geojson": collection(feats)}]
        return EMPTY_OBSERVATIONS
