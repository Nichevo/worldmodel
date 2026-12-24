"""Sectors: trade by product and country pair, production by country, and prices.

The stages, HS codes and production sources come from the contract's sectors.yaml.

baci
    CEPII BACI: every country's goods trade with every other, by HS product, from 1995
    (one zip per HS edition, about 2 GB; the HS 1992 edition is used so years line up).
    Each yearly file (t, i, j, k, v, q: year, exporter, importer, product, thousand US$,
    tonnes) is read with DuckDB and summed into
      - each sector stage's exports by exporter and importer (routes of at least
        US$ 1 million), with totals, in US$ and tonnes, and its imports by importer;
      - every HS chapter's exports and imports by country (the By country view), with
        the top five partners in the latest two years;
      - how concentrated each country's goods trade is, every year: the share of exports
        (and imports) with its top one and top five partners, the number of partners, and
        UNCTAD's normalized Herfindahl-Hirschman index over partners and over HS chapters.
    Years from Settings: Sectors (trade from 2005 by default) to keep the warehouse lean.

usgs_mcs
    USGS Mineral Commodity Summaries data release. Up to MCS 2025 a world data CSV (one row
    per commodity, country and type, with production for the last two years and reserves);
    from MCS 2026 one long table for every chapter (MCS chapter, Section, Commodity,
    Country, Statistics, Statistics_detail, Unit, Year, Value). Read for every mined or
    smelted stage that names a USGS commodity, with the "World total" row kept on the
    world entity so shares of world output count the countries USGS lumps together.

wmd
    World Mining Data (Austrian ministry): production of about 65 minerals by country,
    one sheet per mineral, five years per edition. Editions saved by hand build up.

faostat
    FAOSTAT bulk files (normalized CSV inside zips): crops and livestock products,
    fertilizers by nutrient, and forestry production. Only the items sectors.yaml names.

wb_pinksheet
    World Bank commodity prices (the Pink Sheet), monthly since 1960, in US$: one
    indicator per price, on the "world" entity.

fao_ffpi
    FAO Food Price Index, monthly since 1990 (2014-2016 = 100): the whole index and its
    meat, dairy, cereals, oils and sugar parts, on the "world" entity.

anz_cpi
    ANZ Commodity Price Index: New Zealand's export prices since 1986, overall and by
    sector (dairy, meat, forestry, horticulture, seafood, aluminium), in world prices and
    in New Zealand dollars, on the NZL entity.

worldsteel
    worldsteel's World Steel in Figures (free yearly PDF): crude steel production for about
    50 countries over two years, and the split by furnace for about 40 (the electric arc
    furnace share). USGS's summary names only about a dozen steel makers, so this fills in
    the rest (Australia, New Zealand and others). Editions saved build up for older years.

iea_ev
    IEA Global EV Data: electric car sales and stock by country since 2010 (sales share,
    battery-electric and plug-in hybrid sales), the "Electric shift" on the Cars page.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import shutil
import tempfile
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import duckdb

from worldmodel_contract import catalogue
from worldmodel_contract import sectors as sec
from worldmodel_contract import food as food_c
from worldmodel_contract.crops import FAO_GROUP_CODES, fao_crop
from worldmodel_data.connectors.base import Connector, ConnectorError, sql_str
from worldmodel_data.connectors.tabular import Rows, entity_for, indicator, is_country, key, num, xlsx_rows, xlsx_sheet_names

log = logging.getLogger(__name__)

ROUTE_MIN_USD = 1_000_000
TOP_PARTNERS = 5


def _settings() -> dict:
    from worldmodel_contract.local import load_settings
    from worldmodel_data.config import paths
    return load_settings(paths().home)


def _country(name: str) -> str | None:
    if not name:
        return None
    e = catalogue.country_by_name(str(name).strip().rstrip("*").strip())
    return e


# ----------------------------------------------------------------------------- BACI
BACI_PAGE = "https://www.cepii.fr/CEPII/en/bdd_modele/bdd_modele_item.asp?id=37"
BACI_BASE = "https://www.cepii.fr/DATA_DOWNLOAD/baci/data/"
BACI_SPECIAL = {"490": "TWN", "S19": "TWN"}  # "Other Asia, nes" is Taiwan


class BACI(Connector):
    source_id = "baci"
    stage_version = 6  # 6: oils, crop chemicals, gems, scrap, cosmetics, paints, seeds, packaging, hospital supplies, network gear, water treatment; 2: the sectors added in version 4; 3: market concentration; 4: LPG split from natural gas, and the December 2026 sectors (power grid, chemicals, hydrogen, more minerals); 5: everyday goods, building materials, salt, boron, gases, synthetic fibres, power and containers
    switch = "sectors_trade_fetch"
    fetch_every_days = 120

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        for f in files:
            m = re.search(r"V(20\d\d)(\d\d)", f.name)
            if m:
                return f"{m.group(1)}-{m.group(2)}"
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        names = []
        try:
            r = self.client.get(BACI_PAGE)
            names = re.findall(r"BACI_HS92_V\d{6}\.zip", r.text)
        except Exception as exc:  # noqa: BLE001 - try the likely names next
            log.info("baci: page not read (%s)", exc)
        year = int(release[:4])
        names = list(dict.fromkeys(sorted(names, reverse=True) + [f"BACI_HS92_V{y}01.zip" for y in (year, year - 1)]))
        for n in names:
            try:
                self.get(BACI_BASE + n, raw_dir / n)
                return BACI_BASE + n
            except ConnectorError as exc:
                log.info("baci: %s skipped (%s)", n, exc)
        raise ConnectorError("baci: no BACI HS92 zip could be downloaded")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        zips = sorted(raw_dir.glob("*.zip"))
        loose = sorted(raw_dir.glob("BACI_*_Y*.csv"))
        if not zips and not loose:
            raise ConnectorError(f"baci: no BACI zip or yearly CSV in {raw_dir}")
        first = int(_settings().get("sectors_trade_from", 2005))
        tmp = Path(tempfile.mkdtemp(prefix="baci_"))
        try:
            files = list(loose)
            for z in zips:
                with zipfile.ZipFile(z) as zf:
                    for n in zf.namelist():
                        base = n.rsplit("/", 1)[-1]
                        m = re.search(r"_Y(\d{4})_", base)
                        if (m and int(m.group(1)) >= first) or base.lower().startswith("country_codes"):
                            target = tmp / base
                            with zf.open(n) as src, open(target, "wb") as dst:
                                shutil.copyfileobj(src, dst)
                            files.append(target)
            codes = [f for f in files if f.name.lower().startswith("country_codes")] or sorted(raw_dir.glob("country_codes*.csv"))
            years = sorted((f for f in files if re.search(r"_Y(\d{4})_", f.name)), key=lambda f: f.name)
            years = [f for f in years if int(re.search(r"_Y(\d{4})_", f.name).group(1)) >= first]
            if not years:
                raise ConnectorError(f"baci: no yearly files from {first} on")
            self._codes(con, codes[0] if codes else None)
            self._hs_map(con)
            con.execute("CREATE TABLE baci_stage (y INTEGER, i VARCHAR, j VARCHAR, stage VARCHAR, v DOUBLE, q DOUBLE)")
            con.execute("CREATE TABLE baci_chapter (y INTEGER, i VARCHAR, j VARCHAR, ch VARCHAR, v DOUBLE)")
            for f in years:
                self._year(con, f)
            last2 = [r[0] for r in con.execute("SELECT DISTINCT y FROM baci_chapter ORDER BY y DESC LIMIT 2").fetchall()]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.listed_indicators = baci_indicators(self.source_id)
        return baci_query(self.source_id, vintage, last2)

    def _codes(self, con: duckdb.DuckDBPyConnection, path: Path | None) -> None:
        """BACI's numeric country codes -> entity ids, via the ISO3 code in its country list."""
        rows = []
        if path:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            for r in csv.DictReader(io.StringIO(text)):
                k = {key(a): (b or "").strip() for a, b in r.items() if a}
                code = k.get("countrycode")
                iso = k.get("countryiso3") or k.get("iso3digitalpha") or ""
                ent = BACI_SPECIAL.get(code) or BACI_SPECIAL.get(iso) or entity_for("iso3", iso) or entity_for("m49", code)
                if code and ent:
                    rows.append((code.lstrip("0") or "0", ent))
        con.execute("CREATE TABLE baci_codes (code VARCHAR, entity VARCHAR)")
        if rows:
            con.executemany("INSERT INTO baci_codes VALUES (?, ?)", rows)

    def _hs_map(self, con: duckdb.DuckDBPyConnection) -> None:
        con.execute("CREATE TABLE hs_map (prefix VARCHAR, stage VARCHAR)")
        con.executemany("INSERT INTO hs_map VALUES (?, ?)", sec.hs_prefixes())

    def _year(self, con: duckdb.DuckDBPyConnection, f: Path) -> None:
        p = sql_str(f.as_posix())
        con.execute(f"""CREATE OR REPLACE TEMP TABLE yr AS
            SELECT TRY_CAST(t AS INTEGER) AS y, ci.entity AS i, cj.entity AS j,
                   lpad(trim(CAST(k AS VARCHAR)), 6, '0') AS k6,
                   TRY_CAST(trim(CAST(v AS VARCHAR)) AS DOUBLE) * 1000 AS v,
                   TRY_CAST(trim(CAST(q AS VARCHAR)) AS DOUBLE) AS q
            FROM read_csv({p}, header = true, all_varchar = true) r
            JOIN baci_codes ci ON ci.code = ltrim(trim(r.i), '0')
            JOIN baci_codes cj ON cj.code = ltrim(trim(r.j), '0')""")
        con.execute("""INSERT INTO baci_chapter SELECT y, i, j, substr(k6, 1, 2), sum(v) FROM yr WHERE v > 0 GROUP BY ALL""")
        con.execute("""INSERT INTO baci_stage
            SELECT y, i, j, coalesce(m6.stage, m4.stage, m2.stage) AS stage, sum(v), sum(q)
            FROM yr
            LEFT JOIN hs_map m6 ON m6.prefix = k6
            LEFT JOIN hs_map m4 ON m4.prefix = substr(k6, 1, 4)
            LEFT JOIN hs_map m2 ON m2.prefix = substr(k6, 1, 2)
            WHERE coalesce(m6.stage, m4.stage, m2.stage) IS NOT NULL AND v > 0
            GROUP BY ALL""")


def baci_query(source_id: str, vintage: str, last2: list[int]) -> str:
    """The staged rows from the baci_stage and baci_chapter tables."""
    sid, vin = sql_str(source_id), sql_str(vintage)
    yrs = ", ".join(str(y) for y in last2) or "0"

    def obs(sel: str) -> str:
        return (f"SELECT {sid} AS source_id, {vin} AS vintage, 'iso3' AS scheme, ent AS source_code, ind AS indicator_id, "
                f"make_date(y, 1, 1) AS period_start, 'A' AS freq, bd AS breakdown, 'central' AS variant, val AS value, "
                f"'E' AS status FROM ({sel})")
    parts = [
        # stage exports and imports, totals (US$ and tonnes)
        "SELECT i AS ent, 'sx_' || stage AS ind, y, '' AS bd, sum(v) AS val FROM baci_stage GROUP BY ALL",
        "SELECT i AS ent, 'sxq_' || stage AS ind, y, '' AS bd, sum(q) AS val FROM baci_stage WHERE q IS NOT NULL GROUP BY ALL",
        "SELECT j AS ent, 'sm_' || stage AS ind, y, '' AS bd, sum(v) AS val FROM baci_stage GROUP BY ALL",
        "SELECT j AS ent, 'smq_' || stage AS ind, y, '' AS bd, sum(q) AS val FROM baci_stage WHERE q IS NOT NULL GROUP BY ALL",
        # routes
        f"SELECT i AS ent, 'sx_' || stage AS ind, y, '{sec.PARTNER}' || j AS bd, v AS val FROM baci_stage WHERE v >= {ROUTE_MIN_USD}",
        f"SELECT i AS ent, 'sxq_' || stage AS ind, y, '{sec.PARTNER}' || j AS bd, q AS val FROM baci_stage "
        f"WHERE v >= {ROUTE_MIN_USD} AND q IS NOT NULL",
        # chapters, with the top partners in the latest two years
        "SELECT i AS ent, 'tgx_' || ch AS ind, y, '' AS bd, sum(v) AS val FROM baci_chapter GROUP BY ALL",
        "SELECT j AS ent, 'tgm_' || ch AS ind, y, '' AS bd, sum(v) AS val FROM baci_chapter GROUP BY ALL",
        f"""SELECT i AS ent, 'tgx_' || ch AS ind, y, '{sec.PARTNER}' || j AS bd, v AS val FROM (
              SELECT *, row_number() OVER (PARTITION BY y, i, ch ORDER BY v DESC) AS n FROM baci_chapter WHERE y IN ({yrs}))
            WHERE n <= {TOP_PARTNERS}""",
        f"""SELECT j AS ent, 'tgm_' || ch AS ind, y, '{sec.PARTNER}' || i AS bd, v AS val FROM (
              SELECT *, row_number() OVER (PARTITION BY y, j, ch ORDER BY v DESC) AS n FROM baci_chapter WHERE y IN ({yrs}))
            WHERE n <= {TOP_PARTNERS}""",
    ]
    parts += concentration_parts()
    return " UNION ALL ".join(obs(p) for p in parts)


# UNCTAD's normalized Herfindahl-Hirschman index: (sqrt(sum of squared shares) - sqrt(1/n)) / (1 - sqrt(1/n)),
# 0 when trade is spread evenly over n partners (or products), 1 when it all goes to one.
def _hhi(share_sq: str, n: str) -> str:
    return f"CASE WHEN {n} > 1 THEN (sqrt({share_sq}) - sqrt(1.0 / {n})) / (1 - sqrt(1.0 / {n})) ELSE 1.0 END"


def concentration_parts() -> list[str]:
    """Selects (ent, ind, y, bd, val) for the market and product concentration indicators."""
    out = []
    for side, own, other in (("export", "i", "j"), ("import", "j", "i")):
        pairs = (f"SELECT y, {own} AS ent, {other} AS p, sum(v) AS v FROM baci_chapter "
                 f"WHERE {own} <> {other} GROUP BY ALL")
        ranked = (f"SELECT *, v / sum(v) OVER (PARTITION BY y, ent) AS s, "
                  f"row_number() OVER (PARTITION BY y, ent ORDER BY v DESC, p) AS r FROM ({pairs})")
        stats = (f"SELECT y, ent, count(*) AS cnt, sum(s * s) AS sq, 100 * sum(s) FILTER (WHERE r <= 5) AS top5, "
                 f"100 * max(s) AS top1 FROM ({ranked}) GROUP BY ALL")
        out += [
            f"SELECT ent, '{side}_top5_partner_share' AS ind, y, '' AS bd, top5 AS val FROM ({stats})",
            f"SELECT ent, '{side}_top1_partner_share' AS ind, y, '' AS bd, top1 AS val FROM ({stats})",
            f"SELECT ent, '{side}_market_hhi' AS ind, y, '' AS bd, {_hhi('sq', 'cnt')} AS val FROM ({stats})",
            f"SELECT ent, '{side}_partner_count' AS ind, y, '' AS bd, cnt AS val FROM ({stats})",
        ]
    chapters = ("SELECT y, i AS ent, ch, sum(v) AS v FROM baci_chapter WHERE i <> j GROUP BY ALL")
    prod = (f"SELECT y, ent, count(*) AS cnt, sum(s * s) AS sq FROM ("
            f"SELECT *, v / sum(v) OVER (PARTITION BY y, ent) AS s FROM ({chapters})) GROUP BY ALL")
    out.append(f"SELECT ent, 'export_product_hhi' AS ind, y, '' AS bd, {_hhi('sq', 'cnt')} AS val FROM ({prod})")
    return out


CONCENTRATION_NOTE = ("Worked out from CEPII BACI (HS 1992) goods trade by partner; goods only, services left out. "
                      "UNCTAD publishes the same measures from its own trade figures, so values differ a little.")


def concentration_indicators(source_id: str) -> list[dict]:
    hhi_words = ("UNCTAD's normalized Herfindahl-Hirschman index: 0 when trade is spread evenly, "
                 "1 when it all goes to one {what}. Above about 0.4 is usually called concentrated.")
    out = []
    for side, verb, to in (("export", "exports", "to"), ("import", "imports", "from")):
        out += [
            indicator(f"{side}_top5_partner_share", f"Goods {verb} {to} top 5 partners",
                      f"Share of a country's goods {verb} that {'go to' if side == 'export' else 'come from'} its five "
                      f"biggest partner countries that year. High means it depends on a few markets.",
                      "%", "trade", source_id, f"{side}_top5_partner_share", decimals=1, notes=CONCENTRATION_NOTE,
                      default_on=side == "export", bounds=(0, 100.0001)),
            indicator(f"{side}_top1_partner_share", f"Goods {verb} {to} the biggest partner",
                      f"Share of a country's goods {verb} with its single biggest partner country that year.",
                      "%", "trade", source_id, f"{side}_top1_partner_share", decimals=1, notes=CONCENTRATION_NOTE,
                      default_on=side == "export", bounds=(0, 100.0001)),
            indicator(f"{side}_market_hhi", f"{side.title()} market concentration index",
                      f"How concentrated a country's goods {verb} are across partner countries. "
                      + hhi_words.format(what="partner"),
                      "index (0-1)", "trade", source_id, f"{side}_market_hhi", decimals=3, notes=CONCENTRATION_NOTE,
                      default_on=side == "export", bounds=(-0.0001, 1.0001)),
            indicator(f"{side}_partner_count", f"Number of {side} partners",
                      f"How many countries a country's goods {verb} were traded with that year.",
                      "countries", "trade", source_id, f"{side}_partner_count", decimals=0, notes=CONCENTRATION_NOTE,
                      default_on=False, bounds=(0, 300)),
        ]
    out.append(indicator("export_product_hhi", "Export product concentration index",
                         "How concentrated a country's goods exports are across kinds of goods (the 97 HS chapters). "
                         + hhi_words.format(what="kind of goods") +
                         " UNCTAD's own product index uses finer SITC groups, so its values run a little higher.",
                         "index (0-1)", "trade", source_id, "export_product_hhi", decimals=3, notes=CONCENTRATION_NOTE,
                         bounds=(-0.0001, 1.0001)))
    return out


def baci_indicators(source_id: str) -> list[dict]:
    out = []
    note = "CEPII BACI, HS 1992 edition; exports as reported by both sides, reconciled by CEPII."
    for s, st in sec.stages():
        n = st["name"]
        for pre, what, unit in (("sx", "exports", sec.TRADE_UNIT), ("sxq", "exports (tonnes)", "tonnes"),
                                ("sm", "imports", sec.TRADE_UNIT), ("smq", "imports (tonnes)", "tonnes")):
            out.append(indicator(f"{pre}_{st['id']}", f"{n}: {what}",
                                 f"Trade in {n.lower()} (HS {', '.join(map(str, st.get('hs', [])))}), {what}. "
                                 "Routes to each partner are kept where worth at least US$ 1 million.",
                                 unit, "trade", source_id, f"{pre}_{st['id']}", decimals=0, default_on=False, notes=note,
                                 breakdowns=["partner"] if pre in ("sx", "sxq") else None, bounds=(0, 1e13)))
    for cc, name in sec.chapters().items():
        for pre, what in (("tgx", "exports"), ("tgm", "imports")):
            out.append(indicator(f"{pre}_{cc}", f"{name} (HS {cc}): {what}", f"Goods trade in HS chapter {cc}, {name.lower()}, {what}.",
                                 sec.TRADE_UNIT, "trade", source_id, f"{pre}_{cc}", decimals=0, default_on=False, notes=note,
                                 breakdowns=["partner"], bounds=(0, 1e13)))
    return out + concentration_indicators(source_id)


# ----------------------------------------------------------------------------- production
def production_targets(kind: str) -> dict[str, list[tuple[str, str]]]:
    """{source item or sheet (lower case) -> (stage id, type words)} for one production source."""
    out = {}
    for _, st in sec.stages():
        p = st.get("production") or {}
        if p.get(kind):
            item, _, words = str(p[kind]).partition("|")
            out[item.strip().lower()] = out.get(item.strip().lower(), []) + [(st["id"], words.strip().lower())]
    return out


def production_indicators(source_id: str, found: set[str], note: str) -> list[dict]:
    out = []
    for s, st in sec.stages():
        if st["id"] in found:
            out.append(indicator(f"sp_{st['id']}", f"{st['name']}: production", f"Production of {st['name'].lower()}, by country.",
                                 sec.stage_unit(st), "resources", source_id, f"sp_{st['id']}", decimals=0, default_on=False,
                                 notes=note, bounds=(0, 1e13)))
        if f"sr_{st['id']}" in found:
            out.append(indicator(f"sr_{st['id']}", f"{st['name']}: reserves", f"Reserves of {st['name'].lower()} (USGS).",
                                 sec.stage_unit(st), "resources", source_id, f"sr_{st['id']}", decimals=0, default_on=False,
                                 notes=note, bounds=(0, 1e15)))
    return out


def to_tonnes(unit: str) -> float:
    """USGS units ("thousand metric dry tons", "kilograms", "metric tons") as a multiplier to tonnes."""
    u = (unit or "").lower()
    if "kilogram" in u or re.fullmatch(r"\s*kg\s*", u):
        return 0.001
    return 1e6 if "million" in u else 1000.0 if "thousand" in u else 1.0


class USGSMinerals(Connector):
    source_id = "usgs_mcs"
    stage_version = 7  # 2: the sectors added in version 4; 3: one value per country, year and stage; 4: magnesium, molybdenum, chromium, vanadium, tantalum, fluorspar, sulfur; 5: salt and boron; 6: the MCS 2026 long table, world totals, indium and arsenic; 7: yearly rare earth, yttrium and scandium oxide prices
    fetch_every_days = 120
    SEARCH = "https://www.sciencebase.gov/catalog/items?q=%22Mineral+Commodity+Summaries%22+data+release&format=json&max=20&fields=title,files"
    FILE = re.compile(r"(commodities_data|world).*\.csv$", re.I)

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        for f in files:
            m = re.search(r"MCS(20\d\d)", f.name, re.I)
            if m:
                return m.group(1)
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        r = self.client.get(self.SEARCH)
        if r.status_code != 200:
            raise ConnectorError(f"usgs_mcs: ScienceBase search answered HTTP {r.status_code}")
        def year(i: dict) -> int:  # newest edition first, whatever the item is called
            m = re.search(r"(20\d\d)", i.get("title", ""))
            return int(m.group(1)) if m else 0
        for item in sorted(r.json().get("items", []), key=lambda i: (year(i), i.get("title", "")), reverse=True):
            files = [f for f in item.get("files", []) if self.FILE.search(f.get("name", ""))]
            files.sort(key=lambda f: "commodities_data" not in f["name"].lower())  # the MCS 2026 long table before a world file
            if files:
                self.get(files[0]["url"], raw_dir / files[0]["name"])
                return files[0]["url"]
        raise ConnectorError("usgs_mcs: no world data or commodities data CSV found on ScienceBase")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(p for p in raw_dir.iterdir() if p.suffix.lower() in (".csv", ".xlsx"))
        if not files:
            raise ConnectorError(f"usgs_mcs: no CSV in {raw_dir}")
        rows, found = Rows(), set()
        for f in files:
            table = xlsx_rows(f) if f.suffix.lower() == ".xlsx" else list(csv.reader(io.StringIO(_text(f))))
            if usgs_long_rows(table, rows, found):
                usgs_element_prices(table, rows, found)
            else:
                usgs_rows(table, rows, found)
        if not len(rows):
            raise ConnectorError("usgs_mcs: no production rows matched the sectors; the columns may have changed")
        note = "USGS Mineral Commodity Summaries (world data release)."
        self.listed_indicators = production_indicators(self.source_id, found, note) + element_price_indicators(self.source_id, found, note)
        return rows.stage(con, self.source_id, vintage)


def _text(f: Path) -> str:
    """USGS CSVs are UTF-8 up to MCS 2025 and Windows-1252 in MCS 2026."""
    raw = f.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


WORLD_TOTAL = re.compile(r"^\s*world\s*(total)?", re.I)


def _usgs_entity(name: str) -> str | None:
    """A country, or "world" for USGS's "World total (rounded)" row."""
    return "world" if WORLD_TOTAL.match(name or "") else _country(name)


def usgs_long_rows(table: list[list], rows: Rows, found: set[str]) -> bool:
    """MCS 2026 on: one long table for every chapter. Columns MCS chapter, Section, Commodity,
    Country, Statistics, Statistics_detail, Unit, Year, Value (Value can be W for withheld,
    NA, XX or a dash). Only production and reserves rows count, and only the world
    production section's rows when the file has one (the salient statistics are the US's).
    Returns False when the table is not in this layout."""
    h = next((i for i, r in enumerate(table[:10]) if {"commodity", "statistics", "value", "year"} <= {key(c) for c in r}), None)
    if h is None:
        return False
    col = {key(c): i for i, c in enumerate(table[h])}
    c_sec, c_com, c_cty = col.get("section"), col["commodity"], col.get("country")
    c_st, c_det, c_unit, c_y, c_v = col["statistics"], col.get("statisticsdetail"), col.get("unit"), col["year"], col["value"]
    if c_cty is None:
        return False
    cell = lambda r, i: str(r[i] or "").strip() if i is not None and i < len(r) else ""
    body = table[h + 1:]
    worldwide = any("world" in cell(r, c_sec).lower() for r in body)
    targets = production_targets("usgs")
    seen: set[tuple] = set()
    for r in body:
        if worldwide and "world" not in cell(r, c_sec).lower():
            continue
        stat = cell(r, c_st).lower()
        reserves = "reserve" in stat
        if not reserves and "production" not in stat:
            continue
        if "capacity" in stat:
            continue
        m = re.match(r"\s*(\d{4})\s*$", cell(r, c_y))
        ent = _usgs_entity(cell(r, c_cty))
        if not m or not ent:
            continue
        v = num(cell(r, c_v))
        if v is None:
            continue
        com, typ = cell(r, c_com).lower(), f"{stat} {cell(r, c_det).lower()}"
        hits = [st for name, opts in targets.items() if name in com for st, words in opts if not words or words in typ]
        scale = to_tonnes(cell(r, c_unit) or "metric tons")
        for st in hits:
            ind = f"{'sr' if reserves else 'sp'}_{st}"
            if (ent, ind, m.group(1)) in seen:  # several rows for one stage (iron ore as usable ore and as iron content): the first counts
                continue
            seen.add((ent, ind, m.group(1)))
            mult = scale * (1000 if sec.stage_unit(sec.stage(st)[1]) == "kilograms" else 1)
            rows.add("iso3", ent, ind, int(m.group(1)), v * mult)
            found.add(ind[3:] if not reserves else ind)
    return True


ELEMENT_NAMES = {"lanthanum": "la", "cerium": "ce", "praseodymium": "pr", "neodymium": "nd", "samarium": "sm", "europium": "eu",
                 "gadolinium": "gd", "terbium": "tb", "dysprosium": "dy", "holmium": "ho", "erbium": "er", "thulium": "tm",
                 "ytterbium": "yb", "lutetium": "lu", "yttrium": "y", "scandium": "sc"}
ELEMENT_RE = re.compile(r"\b(" + "|".join(sorted(ELEMENT_NAMES, key=len, reverse=True)) + r")\b", re.I)


def _per_kg(unit: str) -> float | None:
    """Multiplier from a USGS price unit to US$ per kilogram; None for units we can't turn (cents, indexes)."""
    u = (unit or "").lower()
    if "dollar" not in u and "$" not in u:
        return None
    if "per kilogram" in u or "/kg" in u or "per kg" in u:
        return 1.0
    if "per gram" in u or "/g" in u:
        return 1000.0
    if "per metric ton" in u or "per ton" in u or "/t" in u:
        return 0.001
    if "per pound" in u:
        return 2.20462
    return None


def _range_mid(v: str) -> float | None:
    """A USGS value, or the middle of a range such as "890–1,000" (scandium oxide)."""
    parts = [num(x) for x in re.split(r"\s*[–-]\s*", v or "") if x.strip()]
    if len(parts) == 2 and None not in parts:
        return (parts[0] + parts[1]) / 2
    return num(v)


def usgs_element_prices(table: list[list], rows: Rows, found: set[str]) -> None:
    """Yearly average oxide prices from the rare earths, yttrium and scandium chapters of the MCS long
    table (salient statistics), as ree_price_<sym> in US$ per kg on the world entity. MCS 2026 has
    Commodity = the element and Statistics_detail "Price, average, dollars per kilogram: Terbium
    oxide, 99.99% minimum" (Argus FOB China; yttrium says "Y2O3"; scandium gives a range, whose
    middle counts). Only rows that name exactly one element and an oxide count (mischmetal, NdPr,
    metal and alloy prices are left out).
    Elements without a price row stay empty; nothing is guessed."""
    h = next((i for i, r in enumerate(table[:10]) if {"commodity", "statistics", "value", "year"} <= {key(c) for c in r}), None)
    if h is None:
        return
    col = {key(c): i for i, c in enumerate(table[h])}
    cell = lambda r, i: str(r[i] or "").strip() if i is not None and i < len(r) else ""
    c_ch, c_com, c_st, c_det, c_unit = col.get("mcschapter"), col["commodity"], col["statistics"], col.get("statisticsdetail"), col.get("unit")
    seen: set[tuple] = set()
    for r in table[h + 1:]:
        chapter = f"{cell(r, c_ch)} {cell(r, c_com)}".lower()
        if not re.search(r"rare earth|yttrium|scandium", chapter):
            continue
        stat, det = cell(r, c_st), cell(r, c_det)
        text = f"{stat} {det}".lower()
        oxide = "oxide" in text or re.search(r"\b[a-z]{1,2}2o3\b", text)  # "Y2O3" in the yttrium chapter
        if "price" not in text or not oxide or "metal" in text or "alloy" in text:
            continue
        names = {m.lower() for m in ELEMENT_RE.findall(text)} or {m.lower() for m in ELEMENT_RE.findall(cell(r, c_com))}
        if len(names) != 1:
            continue
        m = re.match(r"\s*(\d{4})", cell(r, col["year"]))
        mult = _per_kg(f"{cell(r, c_unit)} {stat}")
        v = _range_mid(cell(r, col["value"]))
        if not m or mult is None or v is None or v <= 0:
            continue
        ind = f"ree_price_{ELEMENT_NAMES[names.pop()]}"
        if (ind, m.group(1)) in seen:  # several grades of one oxide: the first listed counts
            continue
        seen.add((ind, m.group(1)))
        rows.add("iso3", "world", ind, int(m.group(1)), v * mult)
        found.add(ind)


def element_price_indicators(source_id: str, found: set[str], note: str) -> list[dict]:
    names = {v: k.capitalize() for k, v in ELEMENT_NAMES.items()}
    return [indicator(i, f"{names[i[10:]]} oxide price", f"Yearly average price of {names[i[10:]].lower()} oxide (USGS).",
                      "US$ per kg", "prices", source_id, i, decimals=2, default_on=False, notes=note, bounds=(0, 1e6))
            for i in sorted(found) if i.startswith("ree_price_")]


def usgs_rows(table: list[list], rows: Rows, found: set[str]) -> None:
    """USGS world data: COMMODITY, COUNTRY, TYPE, UNIT_MEAS, PROD_<year> / PROD_EST_<year>, RESERVES_<year>."""
    targets = production_targets("usgs")
    h = next((i for i, r in enumerate(table[:10]) if any(key(c) == "commodity" for c in r)), None)
    if h is None:
        return
    head = [str(c or "") for c in table[h]]
    col = {key(c): i for i, c in enumerate(head)}
    c_com, c_cty, c_type, c_unit = col.get("commodity"), col.get("country"), col.get("type"), col.get("unitmeas")
    prod = [(i, int(m.group(1))) for i, c in enumerate(head) if (m := re.search(r"prod\w*?(\d{4})", c, re.I)) and "note" not in c.lower()]
    res = [i for i, c in enumerate(head) if re.search(r"reserve", c, re.I) and "note" not in c.lower()]
    seen: set[tuple] = set()  # a country can have several rows for one stage (iron ore as usable ore and as iron content): the first counts

    def add(ent: str, ind: str, y: int, v: float) -> None:
        if (ent, ind, y) not in seen:
            seen.add((ent, ind, y))
            rows.add("iso3", ent, ind, y, v)

    for r in table[h + 1:]:
        if c_com is None or c_cty is None or c_com >= len(r):
            continue
        com, typ = str(r[c_com] or "").lower(), str(r[c_type] or "").lower() if c_type is not None else ""
        hits = [st for name, opts in targets.items() if name in com for st, words in opts if not words or words in typ]
        if not hits:
            continue
        ent = _usgs_entity(str(r[c_cty] or ""))
        if not ent:
            continue
        unit = str(r[c_unit] or "metric tons").lower().strip() if c_unit is not None else "metric tons"
        scale = to_tonnes(unit)
        for st in hits:
            mult = scale * (1000 if sec.stage_unit(sec.stage(st)[1]) == "kilograms" else 1)
            for i, y in prod:
                v = num(r[i]) if i < len(r) else None
                if v is not None:
                    add(ent, f"sp_{st}", y, v * mult)
                    found.add(st)
            for i in res[:1]:
                v = num(r[i]) if i < len(r) else None
                y = max((y for _, y in prod), default=None)
                if v is not None and y:
                    add(ent, f"sr_{st}", y, v * mult)
                    found.add(f"sr_{st}")


class WorldMiningData(Connector):
    source_id = "wmd"
    stage_version = 5  # 2: the sectors added in version 4; 3: market concentration; 4: salt and boron; 5: "Congo, D.R." is read, lithium oxide counted as lithium
    fetch_every_days = 120
    keeps_files = True
    URL = "https://www.world-mining-data.info/wmd/downloads/XLS/6.4.%20Production_of_Mineral_Raw_Materials_of_individual_Countries_by_Minerals.xlsx"

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(self.URL, raw_dir / f"wmd_production_by_mineral_{release}.xlsx")
        return self.URL

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(p for p in raw_dir.iterdir() if p.suffix.lower() in (".xlsx", ".xlsm"))
        if not files:
            raise ConnectorError(f"wmd: no .xlsx in {raw_dir}")
        rows, found = Rows(), set()
        targets = production_targets("wmd")
        for f in files:  # older editions first, so a newer one's figure for the same year wins
            for sheet in xlsx_sheet_names(f):
                hits = [st for name, opts in targets.items() if key(sheet).startswith(key(name)) for st, _ in opts]
                if hits:
                    wmd_sheet(xlsx_rows(f, sheet), hits, rows, found)
        if not len(rows):
            raise ConnectorError("wmd: no production read; the sheets may have changed")
        self.listed_indicators = production_indicators(self.source_id, found, "World Mining Data (Austrian Federal Ministry of Finance).")
        rows.rows = list({r[:5]: r for r in rows.rows}.values())  # one value per country, stage and year
        return rows.stage(con, self.source_id, vintage)


def wmd_sheet(table: list[list], stages: list[str], rows: Rows, found: set[str]) -> None:
    """One mineral's sheet: a header row with years, then a country per row. A unit cell
    ("metr. t", "kg") applies to the whole sheet."""
    h = next((i for i, r in enumerate(table[:20]) if sum(bool(re.fullmatch(r"(19|20)\d\d", str(c or "").strip().split(".")[0])) for c in r) >= 2), None)
    if h is None:
        return
    head = table[h]
    years = [(i, int(str(c).strip().split(".")[0])) for i, c in enumerate(head) if re.fullmatch(r"(19|20)\d\d", str(c or "").strip().split(".")[0])]
    text_all = " ".join(str(c or "") for r in table[:h + 2] for c in r).lower()
    scale = 0.001 if re.search(r"\bkg\b", text_all) else 1.0
    for r in table[h + 1:]:
        name = next((str(c).strip() for c in r[:3] if c and not str(c).strip().replace(".", "").isdigit()), "")
        if not name or name.lower().startswith(("total", "world", "africa", "asia", "europe", "america", "oceania", "source")):
            continue
        ent = _country(name)
        if not ent:
            continue
        for st in stages:
            stage = sec.stage(st)[1]
            mult = scale * (1000 if sec.stage_unit(stage) == "kilograms" else 1) * stage["production"].get("wmd_times", 1)
            for i, y in years:
                v = num(r[i]) if i < len(r) else None
                if v is not None:
                    rows.add("iso3", ent, f"sp_{st}", y, v * mult)
                    found.add(st)


FAO_BULK = "https://bulks-faostat.fao.org/production/"
FAO_FILES = ("Production_Crops_Livestock_E_All_Data_(Normalized).zip", "Inputs_FertilizersNutrient_E_All_Data_(Normalized).zip",
             "Forestry_E_All_Data_(Normalized).zip", "Inputs_LandUse_E_All_Data_(Normalized).zip",
             "Environment_LandCover_E_All_Data_(Normalized).zip")

# Land cover (Environment_LandCover, element "Area from CCI_LC": ESA's yearly satellite land cover, 1992 on, 1000 ha):
# FAOSTAT item (lower case) -> class. Coastal water and tidal flats are left out; the shares are of everything else.
FAO_COVER = {
    "artificial surfaces (including urban and associated areas)": "built", "herbaceous crops": "crops", "woody crops": "crops",
    "multiple or layered crops": "crops", "grassland": "grass", "tree-covered areas": "trees", "mangroves": "trees",
    "shrub-covered areas": "shrub", "shrubs and/or herbaceous vegetation, aquatic or regularly flooded": "shrub",
    "sparsely natural vegetated areas": "shrub", "terrestrial barren land": "bare", "permanent snow and glaciers": "snow",
    "inland water bodies": "water",
}
COVER_NAMES = {"trees": "Tree cover", "shrub": "Shrubs and sparse plants", "grass": "Grassland", "crops": "Cropland",
               "built": "Built-up land", "bare": "Bare land", "snow": "Snow and ice", "water": "Inland water"}

# Land use (Inputs_LandUse, element "Area", 1000 ha): FAOSTAT item (lower case) -> (indicator id, name).
FAO_LAND = {
    "land area": ("land_area_ha", "Land area"),
    "agricultural land": ("land_agri_ha", "Agricultural land"),
    "cropland": ("land_cropland_ha", "Cropland"),
    "arable land": ("land_arable_ha", "Arable land"),
    "permanent crops": ("land_permanent_crops_ha", "Permanent crops"),
    "permanent meadows and pastures": ("land_pasture_ha", "Permanent meadows and pastures"),
    "forest land": ("land_forest_ha", "Forest land"),
    "naturally regenerating forest": ("land_natural_forest_ha", "Naturally regenerating forest"),
    "planted forest": ("land_planted_forest_ha", "Planted forest"),
}
# Shares of land area worked out from them, for the map.
FAO_LAND_SHARES = {"land_forest_ha": "land_forest_pct", "land_agri_ha": "land_agri_pct", "land_cropland_ha": "land_cropland_pct",
                   "land_pasture_ha": "land_pasture_pct"}
# Live animals (element "Stocks"); dairy cows come from raw milk of cattle, element "Milk Animals".
FAO_STOCKS = {"cattle": "livestock_cattle_head", "sheep": "livestock_sheep_head", "goats": "livestock_goats_head",
              "swine / pigs": "livestock_pigs_head", "chickens": "livestock_chickens_head", "buffalo": "livestock_buffalo_head"}


# Units kept: weight for crops and livestock, volume for forestry (logs, sawn timber). Counts (eggs as "1000 no") are left out.
FAO_UNITS = {"t": 1.0, "tonnes": 1.0, "1000 t": 1000.0, "1000 tonnes": 1000.0, "m3": 1.0, "1000 m3": 1000.0}


class FAOSTAT(Connector):
    source_id = "faostat"
    # 3: production in tonnes only (eggs also come as counts); 4: forestry in cubic metres again (3 dropped it);
    # 5: land use, live animals, dairy cows, area harvested and nitrogen per hectare (version 4, PR 6)
    stage_version = 12  # 12: tonnes of every food and every kind of live animal (food_prod_t, food_animals_head, breakdown item=<CPC>) for Land > Who grows the most; 11: chickens and buffalo; 10: rapeseed and sunflower seed; 9: beer, tobacco leaf and potatoes; 8: every crop's area harvested (crop_area_ha, breakdown crop=) for Land > Top crops; 6: land cover shares by year from ESA's satellite maps (lc_*_pct); 7: land areas allow world and region
    # totals (the world has about 13 billion hectares of land; the old upper bound of 2 billion fitted one country only)
    fetch_version = 3  # 2: the land use file; 3: the land cover file
    fetch_every_days = 90

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        for n in FAO_FILES:
            self.get(FAO_BULK + n, raw_dir / n)
        return FAO_BULK

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        targets = {item: [st for st, _ in opts] for item, opts in production_targets("fao").items()}
        con.execute("CREATE TABLE fao_items (item VARCHAR, stage VARCHAR)")
        con.executemany("INSERT INTO fao_items VALUES (?, ?)", [(i, st) for i, sts in targets.items() for st in sts]
                        + [(i, f"land:{ind}") for i, (ind, _) in FAO_LAND.items()]
                        + [(i, f"stock:{ind}") for i, ind in FAO_STOCKS.items()]
                        + [("nutrient nitrogen n (total)", "fert:fert_n_per_ha")]
                        + [(i, f"lc:{c}") for i, c in FAO_COVER.items()])
        tmp = Path(tempfile.mkdtemp(prefix="fao_"))
        try:
            csvs = sorted(raw_dir.glob("*.csv"))
            for z in sorted(raw_dir.glob("*.zip")):
                with zipfile.ZipFile(z) as zf:
                    for n in zf.namelist():
                        if n.lower().endswith(".csv") and "all_data" in n.lower() and "flag" not in n.lower():
                            t = tmp / n.rsplit("/", 1)[-1]
                            with zf.open(n) as src, open(t, "wb") as dst:
                                shutil.copyfileobj(src, dst)
                            csvs.append(t)
            if not csvs:
                raise ConnectorError(f"faostat: no bulk CSV in {raw_dir}")
            con.execute("CREATE TABLE fao (m49 VARCHAR, stage VARCHAR, element VARCHAR, y INTEGER, unit VARCHAR, v DOUBLE)")
            con.execute("CREATE TABLE fao_crop (m49 VARCHAR, item VARCHAR, y INTEGER, v DOUBLE)")
            con.execute("CREATE TABLE fao_food (m49 VARCHAR, cpc VARCHAR, element VARCHAR, y INTEGER, unit VARCHAR, v DOUBLE)")
            for f in csvs:
                cols = [d[0] for d in con.execute(f"DESCRIBE SELECT * FROM read_csv({sql_str(f.as_posix())}, header = true, all_varchar = true, encoding = 'latin-1')").fetchall()]
                m49 = next((c for c in cols if key(c) in ("areacodem49", "m49code")), None)
                if m49 is None or "Item" not in cols or "Element" not in cols:
                    continue
                con.execute(f"""INSERT INTO fao
                    SELECT replace("{m49}", '''', ''), fi.stage, lower(trim(r."Element")), TRY_CAST("Year" AS INTEGER),
                           lower("Unit"), TRY_CAST("Value" AS DOUBLE)
                    FROM read_csv({sql_str(f.as_posix())}, header = true, all_varchar = true, encoding = 'latin-1') r
                    JOIN fao_items fi ON lower(trim(r."Item")) = fi.item
                    WHERE lower(trim(r."Element")) IN ('production', 'area harvested', 'stocks', 'milk animals', 'area',
                                                       'use per area of cropland', 'area from cci_lc')""")
                if "Item Code" in cols:  # every crop's area harvested, for the Top crops map (groups left out)
                    con.execute(f"""INSERT INTO fao_crop
                        SELECT replace("{m49}", '''', ''), trim("Item"), TRY_CAST("Year" AS INTEGER), TRY_CAST("Value" AS DOUBLE)
                        FROM read_csv({sql_str(f.as_posix())}, header = true, all_varchar = true, encoding = 'latin-1')
                        WHERE lower(trim("Element")) = 'area harvested' AND lower(trim("Unit")) = 'ha'
                          AND TRY_CAST("Item Code" AS INTEGER) < {FAO_GROUP_CODES} AND TRY_CAST("Value" AS DOUBLE) > 0""")
                if "Item Code" in cols and "Item Code (CPC)" in cols:  # every food and live animal, for Who grows the most
                    con.execute(f"""INSERT INTO fao_food
                        SELECT replace("{m49}", '''', ''), trim(replace("Item Code (CPC)", '''', '')), lower(trim("Element")),
                               TRY_CAST("Year" AS INTEGER), lower(trim("Unit")), TRY_CAST("Value" AS DOUBLE)
                        FROM read_csv({sql_str(f.as_posix())}, header = true, all_varchar = true, encoding = 'latin-1')
                        WHERE lower(trim("Element")) IN ('production', 'stocks') AND TRY_CAST("Item Code" AS INTEGER) < {FAO_GROUP_CODES}
                          AND coalesce(trim(replace("Item Code (CPC)", '''', '')), '') <> '' AND TRY_CAST("Value" AS DOUBLE) > 0""")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        rows, found = Rows(), set()
        land: dict[tuple[str, int], dict[str, float]] = defaultdict(dict)
        cover: dict[tuple[str, int], dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for m, st, element, y, unit, v in con.execute("SELECT * FROM fao WHERE v IS NOT NULL AND y IS NOT NULL").fetchall():
            ent = entity_for("m49", m)
            if not is_country(ent):
                continue
            kind, _, ind = st.partition(":")
            if kind == "lc":
                if element == "area from cci_lc" and unit in ("1000 ha", "ha"):
                    cover[(ent, y)][ind] += v * (1000.0 if unit == "1000 ha" else 1.0)
                continue
            if ind:  # land use, animals, fertiliser
                if kind == "land" and element == "area" and unit in ("1000 ha", "ha"):
                    val = v * (1000.0 if unit == "1000 ha" else 1.0)
                    land[(ent, y)][ind] = val
                elif kind == "stock" and element == "stocks" and unit in ("an", "head", "1000 an", "1000 head"):
                    val = v * (1000.0 if unit.startswith("1000") else 1.0)
                elif kind == "fert" and element == "use per area of cropland":
                    val = v
                else:
                    continue
                rows.add("iso3", ent, ind, y, val)
                found.add(ind)
                continue
            if element == "milk animals":
                if st == "milk":
                    rows.add("iso3", ent, "livestock_dairy_cows", y, v * (1000.0 if unit.startswith("1000") else 1.0))
                    found.add("livestock_dairy_cows")
                continue
            if element == "area harvested":
                if unit == "ha":
                    rows.add("iso3", ent, f"sa_{st}", y, v)
                    found.add(f"sa_{st}")
                continue
            if element != "production" or unit not in FAO_UNITS:
                continue  # eggs also come as numbers of eggs ("1000 no")
            rows.add("iso3", ent, f"sp_{st}", y, v * FAO_UNITS[unit])
            found.add(st)
        crop_area: dict[tuple[str, int, str], float] = defaultdict(float)
        for m, item, y, v in con.execute("SELECT * FROM fao_crop WHERE y IS NOT NULL").fetchall():
            ent = entity_for("m49", m)
            if is_country(ent):
                crop_area[(ent, y, fao_crop(item))] += v
        food: dict[tuple[str, str, int, str], float] = defaultdict(float)
        for m, cpc, element, y, unit, v in con.execute("SELECT * FROM fao_food WHERE y IS NOT NULL").fetchall():
            ent = entity_for("m49", m)
            if not is_country(ent):
                continue
            if element == "stocks" and cpc.startswith("021"):
                mult = 1000.0 if unit.startswith("1000") else 1.0  # "1000 An" for birds and rabbits
                food[(ent, food_c.ANIMALS_INDICATOR, y, cpc)] += v * mult
            elif element == "production" and unit in ("t", "tonnes"):  # eggs also come as counts ("1000 no")
                food[(ent, food_c.PROD_INDICATOR, y, cpc)] += v
        for (ent, ind, y, cpc), v in food.items():
            rows.add("iso3", ent, ind, y, v, breakdown=f"item={cpc}")
            found.add(ind)
        for (ent, y, c), v in crop_area.items():
            rows.add("iso3", ent, "crop_area_ha", y, v, breakdown=f"crop={c}")
        if crop_area:
            found.add("crop_area_ha")
        for (ent, y), got in land.items():
            area = got.get("land_area_ha")
            for ind, share in FAO_LAND_SHARES.items():
                if area and got.get(ind) is not None:
                    rows.add("iso3", ent, share, y, got[ind] / area * 100)
                    found.add(share)
        for (ent, y), got in cover.items():
            total = sum(got.values())
            if total > 0:
                for c, ha in got.items():
                    rows.add("iso3", ent, f"lc_{c}_pct", y, ha / total * 100)
                    found.add(f"lc_{c}_pct")
        if not len(rows):
            raise ConnectorError("faostat: no production rows for the sector items")
        self.listed_indicators = production_indicators(self.source_id, found, "FAOSTAT (FAO), production.") + \
            fao_land_indicators(self.source_id, found)
        return rows.stage(con, self.source_id, vintage)


def fao_land_indicators(source_id: str, found: set[str]) -> list[dict]:
    """Land use, animals, area harvested and fertiliser per hectare, as FAOSTAT gives them."""
    out = []
    note = "FAOSTAT (FAO): land use, crops and livestock."
    for ind, name in FAO_LAND.values():
        if ind in found:
            out.append(indicator(ind, f"{name} (FAOSTAT)", f"{name} in hectares, FAOSTAT land use (from 1961).", "ha", "land",
                                 source_id, ind, decimals=0, bounds=(0, 2e10), aggregation={"method": "sum"}, notes=note,
                                 default_on=ind in ("land_forest_ha", "land_agri_ha", "land_cropland_ha", "land_pasture_ha")))
    for base, ind in FAO_LAND_SHARES.items():
        if ind in found:
            name = next(n for i, n in FAO_LAND.values() if i == base)
            out.append(indicator(ind, f"{name}, share of land (FAOSTAT)", f"{name} as a share of land area (FAOSTAT).", "%",
                                 "land", source_id, ind, decimals=1, bounds=(0, 100), notes=note, default_on=True,
                                 aggregation={"method": "ratio", "numerator": base, "denominator": "land_area_ha",
                                              "multiplier": 100}))
    animals = {"livestock_cattle_head": "Cattle", "livestock_sheep_head": "Sheep", "livestock_goats_head": "Goats",
               "livestock_pigs_head": "Pigs", "livestock_chickens_head": "Chickens",
               "livestock_buffalo_head": "Buffalo", "livestock_dairy_cows": "Dairy cows (cows milked)"}
    for ind, name in animals.items():
        if ind in found:
            out.append(indicator(ind, f"{name} (FAOSTAT)", f"{name}: live animals counted in the year (FAOSTAT).", "head", "land",
                                 source_id, ind, decimals=0, bounds=(0, 1e11 if "chickens" in ind else 2e9), aggregation={"method": "sum"}, notes=note,
                                 default_on=False))
    for _, st in sec.stages():
        if f"sa_{st['id']}" in found:
            out.append(indicator(f"sa_{st['id']}", f"{st['name']}: area harvested", f"Hectares of {st['name'].lower()} "
                                 "harvested in the year (FAOSTAT).", "ha", "land", source_id, f"sa_{st['id']}", decimals=0,
                                 bounds=(0, 5e8), aggregation={"method": "sum"}, notes=note, default_on=False))
    for c, name in COVER_NAMES.items():
        if f"lc_{c}_pct" in found:
            out.append(indicator(f"lc_{c}_pct", f"{name}, share of land (satellite land cover)", f"{name} as a share of the country's "
                                 "land and inland water, from ESA's yearly satellite land cover maps (CCI, 300 m) as FAOSTAT sums "
                                 "them by country, 1992 on.", "%", "land", source_id, f"lc_{c}_pct", decimals=1, bounds=(0, 100),
                                 notes="FAOSTAT land cover (ESA Climate Change Initiative land cover).", default_on=c in ("trees", "crops", "built")))
    if food_c.PROD_INDICATOR in found:
        out.append(indicator(food_c.PROD_INDICATOR, "Food production by item (FAOSTAT)", "Tonnes of every crop, farm animal product "
                             "and made food FAOSTAT counts (breakdown item=<FAO CPC code>; names in Land > Who grows the most). "
                             "Seed cotton and cotton lint, milk and milk powder are each counted.", "t", "land", source_id,
                             food_c.PROD_INDICATOR, decimals=0, bounds=(0, 2e9), breakdowns=["item"], notes=note, default_on=False))
    if food_c.ANIMALS_INDICATOR in found:
        out.append(indicator(food_c.ANIMALS_INDICATOR, "Live animals by kind (FAOSTAT)", "Live farm animals counted in the year, every "
                             "kind FAOSTAT counts, from cattle and chickens to camels and beehives (breakdown item=<FAO CPC code>).",
                             "head", "land", source_id, food_c.ANIMALS_INDICATOR, decimals=0, bounds=(0, 2e10), breakdowns=["item"],
                             notes=note, default_on=False))
    if "crop_area_ha" in found:
        out.append(indicator("crop_area_ha", "Area harvested by crop (FAOSTAT)", "Hectares harvested of each crop in the "
                             "year (breakdown crop=<id>), every primary crop FAOSTAT counts; land cropped twice in a year "
                             "counts twice. Land > Top crops maps the largest.", "ha", "land", source_id, "crop_area_ha",
                             decimals=0, bounds=(0, 5e8), breakdowns=["crop"], notes=note, default_on=False))
    if "fert_n_per_ha" in found:
        out.append(indicator("fert_n_per_ha", "Nitrogen fertiliser per hectare of cropland (FAOSTAT)",
                             "Nitrogen (N) put on farmland, per hectare of cropland (FAOSTAT fertilisers by nutrient).",
                             "kg/ha", "land", source_id, "fert_n_per_ha", decimals=1, bounds=(0, 5000), notes=note,
                             default_on=False))
    return out


# ----------------------------------------------------------------------------- prices
PINK_PAGE = "https://www.worldbank.org/en/research/commodity-markets"


class PinkSheet(Connector):
    source_id = "wb_pinksheet"
    stage_version = 4  # 2: the sectors added in version 4; 3: group indexes (Monthly Indices sheet); 4: local prices (Brent, Dubai, WTI, South African coal, EU and US sugar, Vietnamese rice, three tea auctions, Cameroon logs and sawnwood)
    fetch_every_days = 25

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        r = self.client.get(PINK_PAGE)
        links = re.findall(r'href="([^"]+CMO-Historical-Data-Monthly\.xlsx)"', r.text, re.I)
        if not links:
            raise ConnectorError("wb_pinksheet: no link to CMO-Historical-Data-Monthly.xlsx on the commodity markets page")
        url = links[0] if links[0].startswith("http") else "https://www.worldbank.org" + links[0]
        self.get(url, raw_dir / "CMO-Historical-Data-Monthly.xlsx")
        return url

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.xlsx"))
        if not files:
            raise ConnectorError(f"wb_pinksheet: no .xlsx in {raw_dir}")
        names = xlsx_sheet_names(files[-1])
        sheet = next((n for n in names if key(n) == "monthlyprices"), names[0])
        points, units = pink_prices(xlsx_rows(files[-1], sheet))
        if not points:
            raise ConnectorError("wb_pinksheet: no prices read; the sheet layout may have changed")
        points = [("price_" + pid, d, v) for pid, d, v in points]
        idx_sheet = next((n for n in names if key(n) == "monthlyindices"), None)
        indexes = pink_indexes(xlsx_rows(files[-1], idx_sheet)) if idx_sheet else []
        points += [("pindex_" + pid, d, v) for pid, d, v in indexes]
        con.execute("CREATE TABLE pink (ind VARCHAR, d DATE, v DOUBLE)")
        con.executemany("INSERT INTO pink VALUES (?, ?, ?)", points)
        self.listed_indicators = [indicator(f"price_{pid}", f"{label.strip()} price", f"World Bank commodity price: {label.strip()}, monthly.",
                                            units.get(pid, "US$"), "prices", self.source_id, f"price_{pid}", decimals=2,
                                            frequency="M", default_on=False, bounds=(0, 1e7),
                                            notes="World Bank Commodity Price Data (The Pink Sheet), nominal US$.")
                                  for pid, label in sec.prices().items() if pid in units]
        found = {pid for pid, _, _ in indexes}
        self.listed_indicators += [indicator(f"pindex_{pid}", f"{PINK_INDEX_NAMES.get(pid, pid)} price index (World Bank)",
                                             f"World Bank commodity price index for {PINK_INDEX_NAMES.get(pid, pid).lower()}, monthly, in nominal US dollars.",
                                             "index, 2010 = 100", "prices", self.source_id, f"pindex_{pid}", decimals=1,
                                             frequency="M", default_on=False, bounds=(0, 10000),
                                             notes="World Bank Commodity Price Data (The Pink Sheet), Monthly Indices sheet.")
                                   for pid in sec.price_indexes() if pid in found]
        return (f"SELECT {sql_str(self.source_id)} AS source_id, {sql_str(vintage)} AS vintage, 'iso3' AS scheme, 'world' AS source_code, "
                "ind AS indicator_id, d AS period_start, 'M' AS freq, '' AS breakdown, 'central' AS variant, "
                "v AS value, 'E' AS status FROM pink")


PINK_INDEX_NAMES = {"energy": "Energy", "non_energy": "Non-energy", "agriculture": "Agriculture", "food": "Food",
                    "beverages": "Drinks (coffee, cocoa, tea)", "raw_materials": "Raw materials (timber, cotton, rubber)",
                    "fertilizers": "Fertiliser", "metals": "Metals and minerals", "precious_metals": "Precious metals"}


def _month(cell) -> "date | None":
    """A month from "1960M01", a date cell, "Jan-86", "Jan 1986", "1986-01" or "01/1986"."""
    from datetime import date
    if cell is None:
        return None
    if isinstance(cell, datetime):
        return date(cell.year, cell.month, 1)
    if hasattr(cell, "year") and hasattr(cell, "month"):
        return date(cell.year, cell.month, 1)
    t = str(cell).strip()
    m = re.fullmatch(r"(\d{4})M(\d{2})", t) or re.fullmatch(r"(\d{4})-(\d{1,2})(?:-\d{1,2})?(?:[ T].*)?", t)
    if m:
        return date(int(m.group(1)), int(m.group(2)), 1) if 1 <= int(m.group(2)) <= 12 else None
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", t)
    if m and 1 <= int(m.group(1)) <= 12:
        return date(int(m.group(2)), int(m.group(1)), 1)
    m = re.fullmatch(r"([A-Za-z]{3})[a-z]*[-\s']+(\d{2}|\d{4})", t)
    if m:
        mon = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
        k = m.group(1).lower()
        if k in mon:
            y = int(m.group(2))
            y = y + (1900 if y >= 50 else 2000) if y < 100 else y
            return date(y, mon.index(k) + 1, 1)
    return None


def pink_indexes(table: list[list]) -> list[tuple]:
    """The Monthly Indices sheet: monthly rows under several heading rows (names, codes, base
    year); a column is taken when any heading cell above it matches an index sectors.yaml names."""
    first = next((i for i, r in enumerate(table) if r and re.fullmatch(r"\d{4}M\d{2}", str(r[0] or "").strip())), None)
    if first is None:
        return []
    want = {pid: {key(a) for a in alts} for pid, alts in sec.price_indexes().items()}
    cols: dict[str, int] = {}
    width = max(len(r) for r in table[:first]) if first else 0
    for j in range(1, width):
        heads = {key(str(r[j] or "").replace("*", "")) for r in table[:first] if j < len(r) and r[j]}
        pid = next((p for p, alts in want.items() if heads & alts and p not in cols), None)
        if pid:
            cols[pid] = j
    out = []
    for r in table[first:]:
        d = _month(r[0] if r else None)
        if d is None:
            continue
        for pid, j in cols.items():
            v = num(r[j]) if j < len(r) else None
            if v is not None:
                out.append((pid, d, v))
    return out


# ----------------------------------------------------------------------------- FAO food price index
FFPI_PAGE = "https://www.fao.org/worldfoodsituation/foodpricesindex/en/"
FFPI_PARTS = {"foodpriceindex": ("food", "Food"), "meat": ("meat", "Meat"), "dairy": ("dairy", "Dairy"),
              "cereals": ("cereals", "Cereals"), "oils": ("oils", "Vegetable oils"), "sugar": ("sugar", "Sugar")}


class FAOFoodPrices(Connector):
    source_id = "fao_ffpi"
    stage_version = 1
    fetch_every_days = 25

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        r = self.client.get(FFPI_PAGE)
        links = re.findall(r'href="([^"]*food_price_indices_data[^"]*\.csv[^"]*)"', r.text, re.I)
        if not links:
            raise ConnectorError("fao_ffpi: no link to the monthly CSV (food_price_indices_data.csv) on the FAO food price index page")
        url = links[0].replace("&amp;", "&")
        url = url if url.startswith("http") else "https://www.fao.org" + url
        self.get(url, raw_dir / "food_price_indices_data.csv")
        return url

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.csv"))
        if not files:
            raise ConnectorError(f"fao_ffpi: no .csv in {raw_dir}")
        text = files[-1].read_bytes().decode("utf-8-sig", errors="replace")
        points = ffpi_rows(list(csv.reader(io.StringIO(text))))
        if not points:
            raise ConnectorError("fao_ffpi: no index values read; the CSV layout may have changed")
        con.execute("CREATE TABLE ffpi (ind VARCHAR, d DATE, v DOUBLE)")
        con.executemany("INSERT INTO ffpi VALUES (?, ?, ?)", points)
        found = {i for i, _, _ in points}
        self.listed_indicators = [
            indicator(f"ffpi_{pid}", "FAO Food Price Index" if pid == "food" else f"{label} price index (FAO)",
                      "World food prices, monthly, nominal (FAO)." if pid == "food" else f"FAO {label.lower()} price index, monthly, nominal.",
                      "index, 2014-2016 = 100", "prices", self.source_id, f"ffpi_{pid}", decimals=1, frequency="M",
                      default_on=pid == "food", bounds=(0, 10000), notes="FAO Food Price Index, nominal, 2014-2016 = 100.")
            for pid, label in FFPI_PARTS.values() if f"ffpi_{pid}" in found]
        return (f"SELECT {sql_str(self.source_id)} AS source_id, {sql_str(vintage)} AS vintage, 'iso3' AS scheme, 'world' AS source_code, "
                "ind AS indicator_id, d AS period_start, 'M' AS freq, '' AS breakdown, 'central' AS variant, v AS value, 'E' AS status FROM ffpi")


def ffpi_rows(table: list[list]) -> list[tuple]:
    """Rows of "1990-01,64.4,74.3,..." under a "Date,Food Price Index,Meat,Dairy,..." heading.
    Only the first block is read when the file puts real indices beside the nominal ones."""
    head_i = next((i for i, r in enumerate(table) if r and key(r[0]) == "date"), None)
    if head_i is None:
        return []
    cols: dict[str, int] = {}
    for j, c in enumerate(table[head_i]):
        part = FFPI_PARTS.get(key(c))
        if part and f"ffpi_{part[0]}" not in cols:
            cols[f"ffpi_{part[0]}"] = j
    out = []
    for r in table[head_i + 1:]:
        d = _month(r[0] if r else None)
        if d is None:
            continue
        for ind, j in cols.items():
            v = num(r[j]) if j < len(r) else None
            if v is not None:
                out.append((ind, d, v))
    return out


# ----------------------------------------------------------------------------- ANZ commodity price index
ANZ_PAGE = "https://www.anz.co.nz/about-us/economic-markets-research/commodity-price-index/"
ANZ_FILE = "https://www.anz.co.nz/content/dam/anzconz/documents/economics-and-market-research/Index_for_publication.xlsx"
# heading words -> (id, name); the first that a heading starts with or contains wins
ANZ_PARTS = [("dairy", "dairy", "Dairy"), ("meat", "meat", "Meat, skins and wool"), ("horti", "horticulture", "Horticulture"),
             ("fruit", "horticulture", "Horticulture"), ("forest", "forestry", "Forestry"), ("seafood", "seafood", "Seafood"),
             ("fish", "seafood", "Seafood"), ("alumin", "aluminium", "Aluminium"), ("overall", "all", "All commodities"),
             ("allcommod", "all", "All commodities"), ("total", "all", "All commodities"), ("index", "all", "All commodities"),
             ("all", "all", "All commodities")]
ANZ_NAMES = {i: n for _, i, n in ANZ_PARTS}


def _anz_part(cell) -> str | None:
    k = key(cell)
    if not k or k in ("date", "month", "period"):
        return None
    return next((i for w, i, _ in ANZ_PARTS if k.startswith(w) or (len(w) > 4 and w in k)), None)


def _anz_nzd(text: str) -> bool | None:
    """True for New Zealand dollar prices, False for world prices, None when it does not say."""
    t = str(text or "").lower()
    if re.search(r"\bnzd\b|nz\$|new zealand dollar|nz dollar|local currency", t):
        return True
    if re.search(r"\bworld\b|\busd\b|us\$|foreign currency|international price", t):
        return False
    return None


class ANZCommodityPrices(Connector):
    source_id = "anz_cpi"
    stage_version = 1
    fetch_every_days = 25

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        url = ANZ_FILE
        try:
            r = self.client.get(ANZ_PAGE)
            links = re.findall(r'href="([^"]+\.xlsx)"', r.text, re.I)
            if links:
                url = links[0] if links[0].startswith("http") else "https://www.anz.co.nz" + links[0]
        except Exception as e:  # the page is only for finding the link; the known file address is tried anyway
            log.info("anz_cpi: page not read (%s); trying the file address", e)
        self.get(url, raw_dir / "Index_for_publication.xlsx")
        return url

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.xlsx"))
        if not files:
            raise ConnectorError(f"anz_cpi: no .xlsx in {raw_dir}")
        points = []
        for name in xlsx_sheet_names(files[-1]):
            points += anz_rows(xlsx_rows(files[-1], name), name)
        seen, uniq = set(), []
        for p in points:  # one value per index and month: the first sheet that has it
            if (p[0], p[1]) not in seen:
                seen.add((p[0], p[1]))
                uniq.append(p)
        if not uniq:
            raise ConnectorError("anz_cpi: no index values read; the spreadsheet layout may have changed")
        con.execute("CREATE TABLE anz (ind VARCHAR, d DATE, v DOUBLE)")
        con.executemany("INSERT INTO anz VALUES (?, ?, ?)", uniq)
        found = {i for i, _, _ in uniq}
        self.listed_indicators = []
        for pid, label in ANZ_NAMES.items():
            for nzd in (False, True):
                ind = f"anz_{pid}" + ("_nzd" if nzd else "")
                if ind in found:
                    self.listed_indicators.append(indicator(
                        ind, f"NZ export prices: {label.lower()}" + (" (NZ$)" if nzd else ""),
                        f"ANZ Commodity Price Index, {label.lower()}, monthly, " + ("in New Zealand dollars." if nzd else "in world prices."),
                        "index", "prices", self.source_id, ind, decimals=1, frequency="M", default_on=pid == "all",
                        bounds=(0, 10000), notes="ANZ Commodity Price Index (New Zealand)."))
        return (f"SELECT {sql_str(self.source_id)} AS source_id, {sql_str(vintage)} AS vintage, 'iso3' AS scheme, 'NZL' AS source_code, "
                "ind AS indicator_id, d AS period_start, 'M' AS freq, '' AS breakdown, 'central' AS variant, v AS value, 'E' AS status FROM anz")


def anz_rows(table: list[list], sheet: str = "") -> list[tuple]:
    """One sheet of the ANZ index file: a date column and a heading row naming the sectors.
    World and NZ dollar prices are told apart by a heading above (or the sheet's name); a
    second block of the same sectors with nothing saying which is taken as NZ dollars."""
    first = next((i for i, r in enumerate(table) if r and any(_month(c) for c in r[:2])), None)
    if first is None:
        return []
    dcol = 0 if _month(table[first][0]) else 1
    head_i = next((i for i in range(first - 1, -1, -1) if sum(bool(_anz_part(c)) for c in table[i]) >= 3), None)
    if head_i is None:
        return []
    head = table[head_i]
    sheet_nzd = _anz_nzd(sheet)
    cols: dict[str, int] = {}
    for j, c in enumerate(head):
        if j == dcol:
            continue
        part = _anz_part(c)
        if not part:
            continue
        # what the cells above (and the heading itself) say about the currency, nearest first
        above = [str(c)] + [str(table[i][k]) for i in range(head_i - 1, -1, -1) for k in range(j, -1, -1)
                            if k < len(table[i]) and table[i][k]][:1]
        nzd = next((x for x in (_anz_nzd(t) for t in above) if x is not None), sheet_nzd)
        ind = f"anz_{part}"
        if nzd is None:
            nzd = ind in cols  # same sector seen already: the second block
        ind += "_nzd" if nzd else ""
        if ind not in cols:
            cols[ind] = j
    out = []
    for r in table[first:]:
        d = _month(r[dcol] if dcol < len(r) else None)
        if d is None:
            continue
        for ind, j in cols.items():
            v = num(r[j]) if j < len(r) else None
            if v is not None:
                out.append((ind, d, v))
    return out


def pink_prices(table: list[list]) -> tuple[list[tuple], dict[str, str]]:
    """Monthly rows ("1960M01") under a row of commodity names and a row of units."""
    from datetime import date
    first = next((i for i, r in enumerate(table) if r and re.fullmatch(r"\d{4}M\d{2}", str(r[0] or "").strip())), None)
    if first is None:
        return [], {}
    head = next((table[i] for i in range(first - 1, -1, -1) if sum(bool(c) for c in table[i]) > 5 and not str(table[i][1] or "").startswith("(")), None)
    unit_row = next((table[i] for i in range(first - 1, -1, -1) if any(str(c or "").startswith("(") for c in table[i])), [])
    if head is None:
        return [], {}
    cols = {}
    for pid, label in sec.prices().items():
        want = key(label)
        i = next((j for j, c in enumerate(head) if key(str(c or "").replace("*", "")) == want), None)
        if i is None:
            i = next((j for j, c in enumerate(head) if key(str(c or "")).startswith(want)), None)
        if i is not None:
            cols[pid] = i
    units = {pid: ("US$ " + str(unit_row[i]).strip("() ").replace("$/", "per ").replace("$", "").strip()) if i < len(unit_row) and unit_row[i] else "US$"
             for pid, i in cols.items()}
    points = []
    for r in table[first:]:
        m = re.fullmatch(r"(\d{4})M(\d{2})", str(r[0] or "").strip())
        if not m:
            continue
        d = date(int(m.group(1)), int(m.group(2)), 1)
        for pid, i in cols.items():
            v = num(r[i]) if i < len(r) else None
            if v is not None:
                points.append((pid, d, v))
    return points, units


# ----------------------------------------------------------------------------- electric cars
# The IEA moved the explorer's route from /evs to /electric-vehicles in October 2026; the old one is tried second.
IEA_EV_URLS = ["https://api.iea.org/electric-vehicles?parameter={}&mode=Cars&category=Historical&csv=true",
               "https://api.iea.org/evs?parameter={}&mode=Cars&category=Historical&csv=true"]
IEA_EV_URL = IEA_EV_URLS[0]
IEA_EV_PARAMS = ("EV sales share", "EV stock share", "EV sales", "EV stock")


# ----------------------------------------------------------------------------- worldsteel
WSIF_URL = "https://worldsteel.org/wp-content/uploads/World-Steel-in-Figures-{}.pdf"
_WS_TOKEN = re.compile(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ().,'’&\-]*|\d[\d.,]*|[-–—]")
_WS_SKIP = ("others", "world", "total", "eu (", "european union", "asia", "africa", "america", "middle east", "oceania",
            "cis", "other", "rank", "country", "source", "mt", "%")


def _ws_values(tokens: list[str]) -> list[float | None]:
    """Numbers in a worldsteel table row. Thousands are written with a space ("1 005.1"), so a
    short whole number followed by three digits and a decimal is joined, unless that would give
    more than any country makes (India: rank "2", then "149.6")."""
    out: list[float | None] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in "-–—":
            out.append(None)
        elif re.fullmatch(r"\d{1,3}", t) and i + 1 < len(tokens) and re.fullmatch(r"\d{3}\.\d+", tokens[i + 1]) \
                and float(t + tokens[i + 1]) <= 1200:
            out.append(float(t + tokens[i + 1]))
            i += 1
        else:
            try:
                out.append(float(t.replace(",", "")))
            except ValueError:
                pass
        i += 1
    return out


def _ws_rows(lines: list[str]) -> list[tuple[str, list[float | None]]]:
    """(country entity, numbers) for each country in some table lines; a line may hold two
    countries side by side."""
    out = []
    for line in lines:
        name, nums = [], []
        for tok in _WS_TOKEN.findall(line) + ["END"]:
            is_word = tok[0].isalpha() and tok != "END"
            if is_word and nums:  # a new name starts after numbers: close the last row
                out.append((" ".join(name), nums))
                name, nums = [], []
            if tok == "END":
                if name and nums:
                    out.append((" ".join(name), nums))
            elif is_word:
                name.append(tok)
            else:
                nums.append(tok)
    rows = []
    for nm, toks in out:
        words = [w for w in nm.split() if w not in ("e", "r", "p")]  # e estimate, r revised, p provisional
        label = " ".join(words).strip(" ,")
        if not label or label.lower().startswith(_WS_SKIP):
            continue
        ent = _country(label)
        if ent:
            rows.append((ent, _ws_values(toks)))
    return rows


def _makes_sense(got: dict[tuple[str, int], float], years: list[int]) -> bool:
    """Is this the production table? China has made the most steel of any country since 1996, over 100
    million tonnes a year. The heading also stands in the list of contents, where the lines after it can be
    another table's: in the 2026 edition shares in % were read as million tonnes, with Belgium on top."""
    return all((tops := {e: v for (e, y), v in got.items() if y == year}) and max(tops, key=tops.get) == "CHN" and tops["CHN"] > 100e6
               for year in years)


def wsif_tables(text: str, oxygen: dict[tuple[str, int], float] | None = None) -> tuple[dict[tuple[str, int], float], dict[tuple[str, int], float]]:
    """From World Steel in Figures text: crude steel production in tonnes, and the electric arc
    furnace share in %, keyed by (entity, year). The oxygen (blast furnace) share goes into
    `oxygen` when given; whatever is left is open hearth and other ways."""
    lines = text.splitlines()
    low = [x.lower() for x in lines]
    prod: dict[tuple[str, int], float] = {}
    eaf: dict[tuple[str, int], float] = {}
    for i, x in enumerate(low):
        if "major steel-producing countries" in x:
            # the column order comes from a header line with both years; otherwise latest year first
            cols = next((list(dict.fromkeys(int(y) for y in re.findall(r"\b(20\d\d)\b", lines[j])))
                         for j in range(i + 1, min(i + 6, len(lines))) if len(set(re.findall(r"\b(20\d\d)\b", lines[j]))) >= 2), None)
            order = cols or sorted(set(int(y) for y in re.findall(r"\b(20\d\d)\b", " ".join(lines[i:i + 2]))), reverse=True)
            if len(order) < 2:
                continue
            end = next((j for j in range(i + 1, min(i + 120, len(lines))) if "world" in low[j] and "total" in low[j] or low[j].startswith("world")), min(i + 120, len(lines)))
            got: dict[tuple[str, int], float] = {}
            for ent, vals in _ws_rows(lines[i + 1:end]):
                mt = vals[1::2] if len(vals) >= 4 else vals  # rank, tonnes, rank, tonnes (or tonnes only)
                for y, v in zip(order[:2], mt[:2]):
                    if v is not None and 0 < v <= 1200:
                        got.setdefault((ent, y), v * 1e6)
            if _makes_sense(got, order[:2]):
                for k, v in got.items():
                    prod.setdefault(k, v)
        elif "crude steel production by process" in x:
            m = re.search(r"\b(20\d\d)\b", " ".join(lines[i:i + 3]))
            if not m:
                continue
            y = int(m.group(1))
            end = min(i + 90, len(lines))
            for ent, vals in _ws_rows(lines[i + 1:end]):
                if len(vals) >= 3 and vals[0] is not None and (vals[1] is not None or vals[2] is not None):
                    bof, el = vals[1] or 0.0, vals[2] or 0.0
                    other = (vals[3] or 0.0) if len(vals) > 3 else 0.0  # or the total, where "other" is left blank
                    if 0 <= el <= 100 and 0 <= bof <= 100 and any(90 <= x <= 100.5 for x in (bof + el, bof + el + other)):
                        eaf.setdefault((ent, y), el)
                        if oxygen is not None:
                            oxygen.setdefault((ent, y), bof)
    return prod, eaf


class WorldSteel(Connector):
    source_id = "worldsteel"
    # 2: the blast furnace (oxygen) share too, for the "Who uses which way" map
    # 3: a table that is not the production table is not read as one (2026 edition)
    stage_version = 3
    fetch_every_days = 90
    keeps_files = True  # each edition has two years; older editions give older years

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        years = [int(m.group(1)) for f in files for m in [re.search(r"(20\d\d)", f.name)] if m]
        return str(max(years)) if years else None

    def download(self, raw_dir: Path, release: str) -> str:
        year = int(release[:4])
        for y in (year, year - 1):
            try:
                self.get(WSIF_URL.format(y), raw_dir / f"World-Steel-in-Figures-{y}.pdf")
                return WSIF_URL.format(y)
            except ConnectorError as exc:
                last = exc
        raise ConnectorError(f"worldsteel: no World Steel in Figures PDF for {year} or {year - 1} ({last})")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        from worldmodel_data.connectors.crisiswatch import pdf_text
        files = sorted((p for p in raw_dir.iterdir() if p.suffix.lower() in (".pdf", ".txt")), key=lambda p: p.name, reverse=True)
        if not files:
            raise ConnectorError(f"worldsteel: no World Steel in Figures PDF in {raw_dir}")
        prod: dict = {}
        eaf: dict = {}
        bof: dict = {}
        for f in files:  # newest edition first: its figures win
            text = f.read_text(encoding="utf-8", errors="replace") if f.suffix.lower() == ".txt" else pdf_text(f)[0]
            ox: dict = {}
            p, e = wsif_tables(text, ox)
            for k, v in ox.items():
                bof.setdefault(k, v)
            for k, v in p.items():
                prod.setdefault(k, v)
            for k, v in e.items():
                eaf.setdefault(k, v)
        if not prod and not eaf:
            raise ConnectorError("worldsteel: no country production read; the PDF's tables may have changed")
        if not prod:
            log.warning("worldsteel: no production table found in %s; the shares were read, and production comes from USGS", files[0].name)
        rows, found = Rows(), set()
        targets = [st for name, opts in production_targets("worldsteel").items() for st, _ in opts]
        for (ent, y), v in prod.items():
            for st in targets:
                rows.add("iso3", ent, f"sp_{st}", y, v)
                found.add(st)
        for (ent, y), v in eaf.items():
            rows.add("iso3", ent, "steel_eaf_share", y, v)
        for (ent, y), v in bof.items():
            rows.add("iso3", ent, "steel_bof_share", y, v)
        self.listed_indicators = production_indicators(self.source_id, found, "worldsteel, World Steel in Figures.") + ([
            indicator("steel_eaf_share", "Steel made in electric arc furnaces", "Share of a country's crude steel made in "
                      "electric arc furnaces (mostly from scrap), the rest mainly in blast and oxygen furnaces. worldsteel, "
                      "World Steel in Figures.", "%", "resources", self.source_id, "eaf_share", decimals=1, default_on=False,
                      bounds=(0, 100))] if eaf else []) + ([
            indicator("steel_bof_share", "Steel made in blast and oxygen furnaces", "Share of a country's crude steel made "
                      "by the blast furnace and basic oxygen way (iron ore and coke), the rest in electric arc furnaces and a few "
                      "old open-hearth furnaces. worldsteel, World Steel in Figures.", "%", "resources", self.source_id,
                      "bof_share", decimals=1, default_on=False, bounds=(0, 100))] if bof else [])
        return rows.stage(con, self.source_id, vintage)


class IEAEV(Connector):
    source_id = "iea_ev"
    fetch_every_days = 90

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y")

    def release_from_files(self, files: list[Path]) -> str | None:
        for f in files:
            m = re.search(r"(20\d\d)", f.name)
            if m:
                return m.group(1)
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        for p in IEA_EV_PARAMS:
            dest = raw_dir / f"iea_ev_{p.replace(' ', '_').lower()}.csv"
            for i, url in enumerate(IEA_EV_URLS):
                try:
                    self.get(url.format(p.replace(" ", "%20")), dest)
                    break
                except ConnectorError:
                    if i == len(IEA_EV_URLS) - 1:
                        raise
        return IEA_EV_URL.format("...")

    PARAMS = {  # (parameter, powertrain) -> (indicator, name, unit)
        ("ev sales share", "ev"): ("ev_sales_share", "Electric share of new car sales", "%"),
        ("ev stock share", "ev"): ("ev_stock_share", "Electric share of cars on the road", "%"),
        ("ev sales", "bev"): ("ev_sales_bev", "Battery-electric car sales", "cars"),
        ("ev sales", "phev"): ("ev_sales_phev", "Plug-in hybrid car sales", "cars"),
        ("ev stock", "bev"): ("ev_stock_bev", "Battery-electric cars on the road", "cars"),
        ("ev stock", "phev"): ("ev_stock_phev", "Plug-in hybrid cars on the road", "cars"),
    }

    @staticmethod
    def _records(f: Path):
        """Rows as dicts: the Data Explorer CSV, or the long table in the yearly Excel file
        ("EV data by country 2026.xlsx", sheet GEVO_EV_2026: region_country, category,
        parameter, mode, powertrain, year, unit, value). Other files yield nothing."""
        if f.suffix.lower() == ".csv":
            yield from csv.DictReader(io.StringIO(f.read_text(encoding="utf-8-sig", errors="replace")))
            return
        sheets = [n for n in xlsx_sheet_names(f) if n.upper().startswith("GEVO_EV")]
        for sheet in sheets[:1]:
            data = xlsx_rows(f, sheet)
            head = next((n for n, r in enumerate(data[:10]) if r and "parameter" in [str(c).strip().lower() for c in r if c]), None)
            if head is None:
                continue
            cols = ["region" if str(c).strip().lower() == "region_country" else (str(c).strip() if c is not None else "")
                    for c in data[head]]
            for r in data[head + 1:]:
                yield dict(zip(cols, r))

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.csv")) + sorted(f for f in raw_dir.iterdir() if f.suffix.lower() in (".xlsx", ".xlsm"))
        if not files:
            raise ConnectorError(f"iea_ev: no CSV or Excel file in {raw_dir}")
        rows, found = Rows(), set()
        for f in files:
            for r in self._records(f):
                k = {key(a): ("" if b is None else str(b)).strip() for a, b in r.items() if a}
                if k.get("mode", "cars").lower() != "cars" or k.get("category", "historical").lower() != "historical":
                    continue
                hit = self.PARAMS.get((k.get("parameter", "").lower(), k.get("powertrain", "").lower()))
                region = k.get("region", "")
                ent = "world" if region.lower() == "world" else "eu" if region.lower() in ("eu27", "eu 27", "european union") else _country(region)
                y, v = num(k.get("year")), num(k.get("value"))
                if hit and ent and y and v is not None:
                    rows.add("iso3", ent, hit[0], int(y), v)
                    found.add(hit[0])
        if not len(rows):
            raise ConnectorError("iea_ev: no electric car rows read")
        self.listed_indicators = [indicator(i, n, f"{n} (IEA Global EV Data).", u, "transport", self.source_id, i,
                                            decimals=1 if u == "%" else 0, default_on=i == "ev_sales_share",
                                            bounds=(0, 100) if u == "%" else (0, 1e9))
                                  for i, n, u in self.PARAMS.values() if i in found]
        return rows.stage(con, self.source_id, vintage)
