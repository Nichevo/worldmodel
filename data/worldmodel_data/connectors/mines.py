"""Big mines by metal: named mines with what they produce, how much, who owns them and when
they opened. Four lists, each kept as its own map layer (mines_<list>); the build merges them
with the mines typed in by hand (contract mines.yaml) into the one "Big mines" layer
(worldmodel_data/mines.py).

mine_production
    An open database on global coal and metal mine production (Jasansky, Lieber, Giljum and
    Maus, Scientific Data 2023; Zenodo, CC BY 4.0): 1,171 large mines in 80 countries with
    their yearly output of 80 materials, 2000-2021, owners, opening and closing years and
    positions. One 1 MB zip: facilities.gpkg (the mines and their parts; a mine's own row has
    an id ending ".00") and tables of output (commodities.csv: metal content; minerals.csv: ore
    and concentrate, read here for iron ore; coal.csv) and owners (ownership.csv).

gem_iron_mines, gem_coal_mines
    Global Energy Monitor's Global Iron Ore Mines Tracker and Global Coal Mine Tracker: owners,
    status, capacity, output and opening year for about 1,000 iron ore and 4,000 coal mines.
    GEM hands its spreadsheets out through a form, so they are saved by hand into
    var\\manual\\gem_iron_mines and var\\manual\\gem_coal_mines. Columns are found by their
    headings (they change between releases).

wikidata_mines
    Mines in Wikidata (items that are a mine, or a kind of mine) with a position, country and
    product (P1056), plus operator (P137), owner (P127), opening (P1619, else inception P571)
    and closing (P576) and a picture on Wikimedia Commons (P18) where given, and articles in two or
    more Wikipedias. Once a month.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import sqlite3
import struct
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import duckdb
import httpx

from worldmodel_contract import mines as spec
from worldmodel_data.connectors.base import Connector, ConnectorError, sql_str
from worldmodel_data.connectors.layers import collection, feature
from worldmodel_data.connectors.plants import gem_release, owners_text
from worldmodel_data.connectors.power import _gpkg_wkb
from worldmodel_data.connectors.transport import iso3_of

log = logging.getLogger(__name__)

PRODUCTION_URL = "https://zenodo.org/records/7369478/files/open_database_mine_production.zip?download=1"
PRODUCTION_PAGE = "https://zenodo.org/records/7369478"
GEM_IRON_PAGE = "https://globalenergymonitor.org/projects/global-iron-ore-mines-tracker/"
GEM_COAL_PAGE = "https://globalenergymonitor.org/projects/global-coal-mine-tracker/"
SERIES_FROM = 2000


def _empty(source_id: str, vintage: str) -> str:
    """No country figures: these sources only make map layers."""
    return (f"SELECT {sql_str(source_id)} AS source_id, {sql_str(vintage)} AS vintage, 'iso3' AS scheme, "
            "NULL AS source_code, NULL AS indicator_id, NULL AS period_start, 'A' AS freq, '' AS breakdown, "
            "'central' AS variant, NULL AS value, 'E' AS status WHERE false")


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
    m = re.search(r"(1[6-9]\d\d|20\d\d)", str(v))
    return int(m.group(1)) if m else None


def _layer(source: str, feats: list[dict], about: str) -> dict:
    lid = spec.SOURCES[source]["layer"]
    return {"layer_id": lid, "name": f"Mines ({spec.SOURCES[source]['short']})", "kind": "point", "feature_count": len(feats),
            "description": about, "geojson": collection(feats)}


# ----------------------------------------------------------------------------- open mine production database
def _point(blob: bytes | None) -> tuple[float, float] | None:
    """(lon, lat) of a GeoPackage point (or the first point of any other geometry)."""
    if not blob:
        return None
    b = _gpkg_wkb(blob)
    try:
        order = "<" if b[0] == 1 else ">"
        (t,) = struct.unpack_from(order + "I", b, 1)
        base = (t & 0xFFFF) % 1000
        if base == 1:
            x, y = struct.unpack_from(order + "dd", b, 5)
            return x, y
        if base == 4:  # multipoint: the first one
            return _point(b[9:])
    except (struct.error, IndexError):
        return None
    return None


def _csv(z: zipfile.ZipFile, name: str) -> list[dict]:
    hit = next((n for n in z.namelist() if n.lower().endswith("/" + name) or n.lower() == name), None)
    if not hit:
        return []
    return list(csv.DictReader(io.TextIOWrapper(z.open(hit), encoding="utf-8-sig", newline="")))


def read_production(path: Path) -> list[dict]:
    """The mines in the open mine production database, one dict per mine."""
    with zipfile.ZipFile(path) as z:
        gp = next((n for n in z.namelist() if n.lower().endswith("facilities.gpkg")), None)
        if not gp:
            raise ConnectorError(f"mine_production: no facilities.gpkg in {path.name}")
        tmp = path.with_name("_facilities.gpkg")
        tmp.write_bytes(z.read(gp))
        try:
            con = sqlite3.connect(f"file:{tmp.as_posix()}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            fac = [dict(r) for r in con.execute("SELECT * FROM facilities")]
            con.close()
        finally:
            tmp.unlink(missing_ok=True)
        commodities, minerals, coal, owners = (_csv(z, n) for n in ("commodities.csv", "minerals.csv", "coal.csv", "ownership.csv"))

    mines: dict[str, dict] = {}
    for r in fac:
        fid = str(r.get("facility_id") or "")
        if not fid.endswith(".00") or "mine" not in str(r.get("facility_type") or "").lower():
            continue
        at = _point(r.get("geom"))
        if not at:
            continue
        status = spec.status_of(r.get("activity_status"))
        if _year(r.get("production_end")) and not status:
            status = "closed"
        mines[fid] = {"id": fid, "name": str(r.get("facility_name") or "").strip() or "Mine", "lon": round(at[0], 5), "lat": round(at[1], 5),
                      "country": iso3_of(r.get("GID_0")) or iso3_of(r.get("country")), "primary": r.get("primary_commodity"),
                      "products": r.get("commodities_products"), "kind": r.get("facility_equipment"),
                      "opened": _year(r.get("production_start")), "closed": _year(r.get("production_end")), "status": status,
                      "area_km2": _f(r.get("surface_area_sq_km")), "series": defaultdict(dict), "ore": {}}
    for r in commodities:
        m, key = mines.get(r.get("facility_id", "")), spec.PRODUCTION_CODES.get(r.get("commodity", ""))
        y, v = _year(r.get("year")), _f(r.get("value_tonnes"))
        if m is None or key is None or y is None or v is None or v <= 0:
            continue
        m["series"][key][y] = m["series"][key].get(y, 0) + v
    con_fe, ore_fe = defaultdict(dict), defaultdict(dict)
    for r in minerals:
        m = mines.get(r.get("facility_id", ""))
        y, v = _year(r.get("year")), _f(r.get("value_tonnes"))
        if m is None or y is None or v is None or v <= 0:
            continue
        t, mat = r.get("type", ""), r.get("material", "")
        if t == "Ore mined":
            m["ore"][y] = m["ore"].get(y, 0) + v
        if mat in ("Con.Fe", "O.Fe") and t == "Concentrate":
            con_fe[m["id"]][y] = con_fe[m["id"]].get(y, 0) + v
        elif mat == "O.Fe" and t == "Ore mined":
            ore_fe[m["id"]][y] = ore_fe[m["id"]].get(y, 0) + v
    for fid in set(con_fe) | set(ore_fe):  # iron ore: the product shipped (concentrate) where given, else ore mined
        mines[fid]["series"]["iron"] = dict(con_fe.get(fid) or ore_fe[fid])
    total, parts = defaultdict(dict), defaultdict(lambda: defaultdict(float))
    for r in coal:
        m = mines.get(r.get("facility_id", ""))
        y, v = _year(r.get("year")), _f(r.get("value_tonnes"))
        if m is None or y is None or v is None or v <= 0 or r.get("type") != "Coal mined":
            continue
        if r.get("material") == "F.coal":
            total[m["id"]][y] = v
        else:
            parts[m["id"]][y] += v
    for fid in set(total) | set(parts):
        ys = {**parts[fid], **total[fid]}
        if ys:
            mines[fid]["series"]["coal"] = ys
    latest_owner: dict[str, tuple[int, str]] = {}
    for r in owners:
        fid, y = r.get("facility_id", ""), _year(r.get("year")) or 0
        text = (r.get("owners") or r.get("operators") or "").strip()
        if fid in mines and text and y >= latest_owner.get(fid, (-1, ""))[0]:
            latest_owner[fid] = (y, text)
    out = []
    for fid, m in mines.items():
        metal = spec.PRODUCTION_PRIMARY.get(str(m["primary"] or ""))
        if metal is None or metal not in m["series"]:
            # "Other mine", or no figures for the main metal: the first named product that has figures
            named = [spec.metal_of(p) for p in str(m["products"] or "").split(",")]
            have = [k for k in named if k and k in m["series"]]
            if have:
                metal = have[0]
            elif metal is None:
                metal = next((k for k in named if k), None) or next(iter(m["series"]), None) or "other"
        series = {k: sorted((y, round(v, 3)) for y, v in ys.items() if y >= SERIES_FROM) for k, ys in m["series"].items()}
        main = series.get(metal) or []
        out.append({**{k: m[k] for k in ("id", "name", "lon", "lat", "country", "kind", "opened", "closed", "status", "area_km2")},
                    "metal": metal, "also": sorted(k for k in series if k != metal),
                    "series": main, "output": main[-1][1] if main else None, "year": main[-1][0] if main else None,
                    "ore": round(m["ore"][max(m["ore"])], 0) if m["ore"] else None,
                    "owners": latest_owner.get(fid, (0, None))[1]})
    return out


def mine_feature(m: dict, found: str) -> dict:
    props = {"id": m.get("id"), "name": m.get("name"), "country": m.get("country"), "metal": m.get("metal"),
             "also": ",".join(m.get("also") or []) or None, "output": m.get("output"), "year": m.get("year"),
             "ore": m.get("ore"), "owners": m.get("owners"), "operator": m.get("operator"), "opened": m.get("opened"),
             "closed": m.get("closed"), "status": m.get("status"), "kind": m.get("kind"), "area_km2": m.get("area_km2"),
             "capacity": m.get("capacity"), "note": m.get("note"), "wiki": m.get("wiki"), "image": m.get("image"), "found": found}
    if m.get("series"):
        props["series"] = json.dumps(m["series"], separators=(",", ":"))
    return feature({"type": "Point", "coordinates": [m["lon"], m["lat"]]}, props)


class MineProduction(Connector):
    source_id = "mine_production"
    switch = "big_mines_fetch"
    fetch_every_days = 180
    stage_version = 1

    def default_release(self, fetched_at: datetime) -> str:
        return "1.0.3"

    def release_from_files(self, files: list[Path]) -> str | None:
        return "1.0.3"

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(PRODUCTION_URL, raw_dir / "open_database_mine_production.zip", timeout=600)
        return PRODUCTION_PAGE

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.zip"))
        if not files:
            raise ConnectorError(f"mine_production: no .zip in {raw_dir} (save open_database_mine_production.zip from "
                                 f"{PRODUCTION_PAGE} into var\\manual\\mine_production, then run load.bat mine_production)")
        mines = read_production(files[0])
        if not mines:
            raise ConnectorError("mine_production: no mines read")
        feats = [mine_feature(m, "production") for m in mines]
        self.layers = [_layer("production", feats, "Large mines with their yearly output 2000-2021 (Jasansky et al. 2023, CC BY 4.0).")]
        log.info("mine_production: %s mines, %s with output", len(mines), sum(1 for m in mines if m["output"]))
        return _empty(self.source_id, vintage)


# ----------------------------------------------------------------------------- GEM trackers (saved by hand)
def _norm(v) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).strip()


# Heading words for each field: the first heading containing all the words of any option wins.
GEM_FIELDS = {
    "id": (("gem", "id"), ("mine", "ids"), ("mine", "id"), ("asset", "id")),
    "name": (("mine", "name"), ("asset", "name", "english"), ("asset", "name"), ("name",)),
    "country": (("country",),),
    "status": (("status",),),
    "owners": (("owners",), ("owner",)),
    "parent": (("parent",),),
    "output": (("production", "mtpa"), ("production",), ("coal", "output"), ("output",)),
    "output_year": (("production", "year"), ("output", "year")),
    "capacity": (("capacity",),),
    "opened": (("opening", "year"), ("start", "year"), ("start", "date"), ("opening",), ("start",)),
    "closed": (("closing", "year"), ("closure",), ("stop", "date")),
    "coords": (("coordinates",),),
    "lat": (("latitude",), ("lat",)),
    "lon": (("longitude",), ("lon",)),
    "kind": (("mine", "type"),),
    "coal_type": (("coal", "type"),),
}


# Headings that hold one of the words but are something else.
GEM_NOT = {"output": ("year", "ratio", "consumer"), "status": ("detail",), "capacity": ("year",)}


def _columns(header: list) -> dict[str, int]:
    heads = [_norm(h) for h in header]
    out = {}
    for field, options in GEM_FIELDS.items():
        bad = GEM_NOT.get(field, ())
        for words in options:
            hit = next((i for i, h in enumerate(heads) if h and all(w in h.split() for w in words) and i not in out.values()
                        and not any(x in h.split() for x in bad)), None)
            if hit is not None:
                out[field] = hit
                break
    return out


def _gem_rows(path: Path) -> list[list]:
    """The biggest table in a GEM spreadsheet (or CSV): its rows from the heading row on."""
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            return [r for r in csv.reader(f)]
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    best: list[list] = []
    for ws in wb.worksheets:
        if any(w in ws.title.lower() for w in ("about", "metadata", "readme", "change log", "historic")):
            continue
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        for i, r in enumerate(rows[:15]):  # the heading row: the first with a position and a name
            c = _columns(r)
            if (("lat" in c and "lon" in c) or "coords" in c) and "name" in c:
                if len(rows) - i > len(best):
                    best = rows[i:]
                break
    wb.close()
    return best


def read_gem(path: Path, metal: str, unit_scale: float) -> list[dict]:
    """Mines from a GEM tracker file. unit_scale turns its output figures into tonnes (they are
    given in million or thousand tonnes a year; a heading that says which wins)."""
    rows = _gem_rows(path)
    if not rows:
        return []
    c = _columns(rows[0])
    heads = [_norm(h) for h in rows[0]]
    scale = unit_scale
    if "output" in c:
        h = heads[c["output"]]
        scale = 1e6 if re.search(r"\bmt|million|mtpa|mttpa\b", h) else 1e3 if re.search(r"\bkt|thousand|ttpa\b", h) else unit_scale
    get = lambda r, k: r[c[k]] if k in c and c[k] < len(r) else None  # noqa: E731
    # One column per year ("Production 2025 (ttpa)", "Production 2024 (ttpa)"): the latest with a figure.
    by_year = sorted(((int(m.group(1)), i) for i, h in enumerate(heads) if (m := re.match(r"production (20\d\d)\b", h))), reverse=True)
    by_id: dict[str, dict] = {}
    for r in rows[1:]:
        lat, lon = _f(get(r, "lat")), _f(get(r, "lon"))
        if (lat is None or lon is None) and get(r, "coords"):
            nums = re.findall(r"-?\d+(?:\.\d+)?", str(get(r, "coords")))
            lat, lon = (float(nums[0]), float(nums[1])) if len(nums) >= 2 else (None, None)
        name = str(get(r, "name") or "").strip()
        if lat is None or lon is None or not name or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            continue
        key = str(get(r, "id") or f"{name}|{lat:.3f}|{lon:.3f}")
        out = _f(get(r, "output"))
        oy = _year(get(r, "output_year"))
        if oy is None and "output" in c:
            oy = _year(heads[c["output"]])  # "production 2023 ttpa"
        for y, i in by_year:
            v = _f(r[i]) if i < len(r) else None
            if v is not None and v > 0:
                out, oy = v, y
                break
        owners = owners_text(get(r, "owners"), get(r, "parent"))
        m = by_id.get(key)
        if m is None:  # a mine listed once per unit or per year: keep the first row, add up nothing
            cap = _f(get(r, "capacity"))
            by_id[key] = {"id": key, "name": name, "lat": round(lat, 5), "lon": round(lon, 5), "country": iso3_of(get(r, "country")),
                          "metal": metal, "status": spec.status_of(get(r, "status")), "owners": owners or None,
                          "opened": _year(get(r, "opened")), "closed": _year(get(r, "closed")),
                          "kind": str(get(r, "kind") or "").strip() or None,
                          "output": round(out * scale, 0) if out and out > 0 else None, "year": oy if out else None,
                          "capacity": round(cap * scale, 0) if cap and cap > 0 else None}
        else:
            if out and out > 0 and (oy or 0) > (m.get("year") or 0):
                m["output"], m["year"] = round(out * scale, 0), oy
            st = spec.status_of(get(r, "status"))
            if st == "operating" and m["status"] != "operating":
                m["status"] = st  # one row per part or extension: the mine runs if any part of it does
                m["opened"] = _year(get(r, "opened")) or m["opened"]
    return list(by_id.values())


class _GEMMines(Connector):
    manual = True
    keeps_files = False
    switch = "big_mines_fetch"
    list_key = ""
    metal = ""
    unit_scale = 1e6
    page = ""

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return gem_release(files)

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError(f"{self.source_id}: Global Energy Monitor hands this file out through a form: download it from "
                             f"{self.page} and save it into var\\manual\\{self.source_id}, then run load.bat {self.source_id}")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = [f for f in sorted(raw_dir.iterdir()) if f.suffix.lower() in (".xlsx", ".csv")]
        if not files:
            raise ConnectorError(f"{self.source_id}: no .xlsx in {raw_dir} (download the tracker from {self.page} "
                                 f"and save it into var\\manual\\{self.source_id}, then run load.bat {self.source_id})")
        mines = [m for f in files for m in read_gem(f, self.metal, self.unit_scale)]
        if not mines:
            raise ConnectorError(f"{self.source_id}: no mines with a position found in {', '.join(f.name for f in files)}")
        feats = [mine_feature(m, self.list_key) for m in mines]
        self.layers = [_layer(self.list_key, feats, f"{spec.METALS[self.metal]['name']} mines from Global Energy Monitor's tracker (CC BY 4.0).")]
        log.info("%s: %s mines", self.source_id, len(mines))
        return _empty(self.source_id, vintage)


class GEMIronMines(_GEMMines):
    source_id = "gem_iron_mines"
    list_key = "gem_iron"
    metal = "iron"
    unit_scale = 1e3   # thousand tonnes a year
    page = GEM_IRON_PAGE


class GEMCoalMines(_GEMMines):
    source_id = "gem_coal_mines"
    list_key = "gem_coal"
    metal = "coal"
    unit_scale = 1e6   # million tonnes a year
    page = GEM_COAL_PAGE


# ----------------------------------------------------------------------------- Wikidata
ENDPOINT = "https://query.wikidata.org/sparql"
WIKIDATA_QUERY = """
SELECT ?m ?mLabel ?coord ?iso3 ?productLabel ?operatorLabel ?ownerLabel ?opened ?inception ?closed ?image ?links ?article WHERE {
  ?m wdt:P31/wdt:P279* wd:Q820477 ; wdt:P625 ?coord ; wdt:P17 ?c ; wdt:P1056 ?product ; wikibase:sitelinks ?links .
  FILTER(?links >= 2)
  ?c wdt:P298 ?iso3 .
  OPTIONAL { ?m wdt:P137 ?operator . }
  OPTIONAL { ?m wdt:P127 ?owner . }
  OPTIONAL { ?m wdt:P1619 ?opened . }
  OPTIONAL { ?m wdt:P571 ?inception . }
  OPTIONAL { ?m wdt:P576 ?closed . }
  OPTIONAL { ?m wdt:P18 ?image . }
  OPTIONAL { ?article schema:about ?m ; schema:isPartOf <https://en.wikipedia.org/> . }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}"""


def commons_file(url: str | None) -> str | None:
    """'http://commons.wikimedia.org/wiki/Special:FilePath/Escondida%20mine.jpg' -> 'Escondida mine.jpg'."""
    if not url:
        return None
    from urllib.parse import unquote
    return unquote(str(url).rsplit("/", 1)[-1]) or None


def read_wikidata(path: Path) -> list[dict]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["results"]["bindings"]
    except (OSError, json.JSONDecodeError, KeyError):
        return []
    val = lambda b, k: (b.get(k) or {}).get("value") or None  # noqa: E731
    out: dict[str, dict] = {}
    for b in rows:
        q = (val(b, "m") or "").rsplit("/", 1)[-1]
        coord = val(b, "coord") or ""
        mm = re.match(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)", coord)
        if not q or not mm:
            continue
        metal = spec.metal_of(val(b, "productLabel"))
        m = out.get(q)
        if m is None:
            name = val(b, "mLabel")
            if not name or (name.startswith("Q") and name[1:].isdigit()):
                continue
            m = out[q] = {"id": q, "name": name, "lon": round(float(mm.group(1)), 5), "lat": round(float(mm.group(2)), 5),
                          "country": iso3_of(val(b, "iso3")), "metals": [], "operator": None, "owners": None,
                          "opened": None, "closed": None, "wiki": val(b, "article"), "links": int(_f(val(b, "links")) or 0), "image": None}
        if metal and metal not in m["metals"]:
            m["metals"].append(metal)
        m["operator"] = m["operator"] or val(b, "operatorLabel")
        m["owners"] = m["owners"] or val(b, "ownerLabel")
        m["opened"] = m["opened"] or _year(val(b, "opened")) or _year(val(b, "inception"))
        m["closed"] = m["closed"] or _year(val(b, "closed"))
        m["image"] = m["image"] or commons_file(val(b, "image"))
    mines = []
    for m in out.values():
        if not m["metals"]:
            continue
        mines.append({**m, "metal": m["metals"][0], "also": m["metals"][1:], "status": "closed" if m["closed"] else None})
    return mines


class WikidataMines(Connector):
    source_id = "wikidata_mines"
    switch = "big_mines_fetch"
    fetch_every_days = 28
    fetch_version = 2  # 2: each mine's picture (P18) too
    stage_version = 2

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        try:
            self.get(f"{ENDPOINT}?format=json&query={quote(WIKIDATA_QUERY)}", raw_dir / "wikidata_mines.json", timeout=180)
        except httpx.HTTPError as exc:
            raise ConnectorError(f"wikidata_mines: the query service did not answer ({exc}); try again later") from exc
        return ENDPOINT

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.json"))
        mines = read_wikidata(files[0]) if files else []
        if not mines:
            raise ConnectorError(f"wikidata_mines: no mines read from {raw_dir}")
        feats = [mine_feature(m, "wikidata") for m in mines]
        self.layers = [_layer("wikidata", feats, "Mines in Wikidata with a product, position and country (CC0).")]
        log.info("wikidata_mines: %s mines", len(mines))
        return _empty(self.source_id, vintage)
