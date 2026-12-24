"""Monthly and quarterly economic figures for every country (Economy now card, World grid).

oecd_kei
    OECD Data Explorer SDMX API (sdmx.oecd.org), keyless, CSV with labels:
    DF_KEI   key short-term economic indicators, by month (quarter where a country only has
             quarters), about 45 countries: consumer and producer prices, unemployment,
             employment, industrial production, retail sales, short and long interest rates,
             share prices, building permits and car registrations.
    DF_CLI   the business and consumer confidence surveys (BCICP, CCICP), amplitude adjusted,
             100 = the long-run average.
    The codes of the KEI measures are matched loosely (several known spellings, or words in
    the measure's label), so a renamed code still lands on the same figure. Growth on a year
    ago is taken as published, or worked out from the index 12 months (4 quarters) before.

wb_gem
    World Bank Global Economic Monitor (World Bank API, source 15), keyless, JSON, monthly:
    consumer price inflation, industrial production, merchandise exports and imports (and so
    the trade balance), unemployment, retail sales, foreign reserves and the exchange rate
    against the US dollar, for about 150 countries, many the OECD leaves out.

Both list the same indicator ids (m_cpi_yoy ...); where both have a country, the OECD comes
first and the World Bank is the second source shown beside it.
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.housing import code, read_csv
from worldmodel_data.connectors.markets import DatedRows
from worldmodel_data.connectors.tabular import entity_for, indicator, key, num

log = logging.getLogger(__name__)

OECD = "https://sdmx.oecd.org/public/rest/data/"
KEI_URLS = (OECD + "OECD.SDD.STES,DSD_KEI@DF_KEI,/all?startPeriod=2000-01&format=csvfilewithlabels",
            OECD + "OECD.SDD.STES,DSD_KEI@DF_KEI,4.0/all?startPeriod=2000-01&format=csvfilewithlabels")
CONF_URLS = (OECD + "OECD.SDD.STES,DSD_STES@DF_CLI,/.M.BCICP+CCICP......?startPeriod=2000-01&format=csvfilewithlabels",
             OECD + "OECD.SDD.STES,DSD_STES@DF_CLI,4.1/.M.BCICP+CCICP......?startPeriod=2000-01&format=csvfilewithlabels")
WB = "https://api.worldbank.org/v2/"


# ------------------------------------------------------------------------------------- figures
# id: (name, description, unit, decimals, bounds)
FIGURES: dict[str, tuple[str, str, str, int, tuple[float, float]]] = {
    "m_cpi_yoy": ("Inflation (consumer prices, on a year ago), monthly",
                  "Consumer prices against the same month a year before. Monthly where the country publishes monthly, "
                  "quarterly otherwise (New Zealand, Australia until 2025).", "%", 1, (-50, 50000)),
    "m_ppi_yoy": ("Producer prices, on a year ago, monthly", "Prices factories and producers get, against a year before.",
                  "%", 1, (-90, 50000)),
    "m_unemployment": ("Unemployment rate, monthly", "People looking for work as a share of the labour force, seasonally "
                       "adjusted.", "%", 1, (0, 80)),
    "m_employment_yoy": ("People in work, on a year ago", "Employment against the same month a year before.", "%", 1, (-60, 60)),
    "m_ip_yoy": ("Industrial production, on a year ago", "Output of mines, factories and utilities against a year before.",
                 "%", 1, (-90, 500)),
    "m_retail_yoy": ("Retail sales volume, on a year ago", "Shop sales after price changes, against a year before.",
                     "%", 1, (-90, 500)),
    "m_rate_3m": ("Short-term interest rate (3-month)", "The 3-month interbank or treasury bill rate, monthly average.",
                  "%", 2, (-10, 1000)),
    "m_bond_10y": ("10-year government bond yield", "The long-term (usually 10-year) government bond yield, monthly "
                   "average.", "%", 2, (-10, 200)),
    "m_share_prices_yoy": ("Share prices, on a year ago", "The main share price index against a year before.", "%", 1,
                           (-99, 5000)),
    "m_share_prices": ("Share prices (index)", "The main share price index, 2015 = 100. The OECD publishes only its "
                       "changes, so the level is built by chaining the change on each month (or quarter).",
                       "index, 2015 = 100", 1, (0, 1e7)),
    "m_permits_yoy": ("Building permits, on a year ago", "Permits issued for new homes against a year before.", "%", 1,
                      (-99, 5000)),
    "m_car_regs_yoy": ("New car registrations, on a year ago", "New passenger cars registered against a year before.",
                       "%", 1, (-99, 5000)),
    "m_bci": ("Business confidence (OECD)", "The OECD's business confidence survey indicator: 100 is the long-run average, "
              "above it more firms expect things to get better.", "index, average = 100", 1, (50, 150)),
    "m_cci": ("Consumer confidence (OECD)", "The OECD's consumer confidence survey indicator: 100 is the long-run average.",
              "index, average = 100", 1, (50, 150)),
    "m_exports_usd": ("Exports of goods, monthly", "Merchandise exports in the month, US dollars, seasonally adjusted.",
                      "US$", 0, (0, 1e13)),
    "m_imports_usd": ("Imports of goods, monthly", "Merchandise imports in the month, US dollars, seasonally adjusted.",
                      "US$", 0, (0, 1e13)),
    "m_trade_balance_usd": ("Trade balance (goods), monthly", "Merchandise exports less imports in the month, US dollars.",
                            "US$", 0, (-1e13, 1e13)),
    "m_reserves_usd": ("Foreign reserves, monthly", "Total reserves (foreign currency, gold, IMF position) at the end of the "
                       "month, US dollars.", "US$", 0, (0, 1e14)),
    "m_fx_usd": ("Exchange rate (local currency per US dollar), monthly", "Average of the month.",
                 "local currency per US$", 4, (0, 1e8)),
}


def figure(fid: str, source_id: str, series: str) -> dict:
    name, desc, unit, dec, bounds = FIGURES[fid]
    return indicator(fid, name, desc, unit, "economy", source_id, series, decimals=dec, bounds=bounds, frequency="M",
                     default_on=fid in ("m_cpi_yoy", "m_unemployment", "m_bond_10y", "m_trade_balance_usd"))


def period_start(p: str) -> tuple[date, str] | None:
    """The first day and frequency of a period: 2024-05, 2024M05, 2024-Q2, 2024Q2."""
    s = str(p or "").strip().upper()
    if m := re.fullmatch(r"(\d{4})-?Q([1-4])", s):
        return date(int(m.group(1)), 3 * int(m.group(2)) - 2, 1), "Q"
    if m := re.fullmatch(r"(\d{4})(?:-|M)(\d{2})", s):
        mo = int(m.group(2))
        return (date(int(m.group(1)), mo, 1), "M") if 1 <= mo <= 12 else None
    return None


# The OECD's euro area (EA20) and European Union (EU27_2020) are kept apart: the euro area's
# figures go on "euro-area", the EU's on "eu". Older or other compositions (EA19, EU28) are left
# out so one entity never mixes two sets of members.
GROUP_AREAS = {"EA20": "euro-area", "EU27_2020": "eu"}


def _area(v: str) -> str | None:
    a = code(v).upper()
    if a in GROUP_AREAS:
        return GROUP_AREAS[a]
    return a if entity_for("iso3", a) else None


def _back(d: date, freq: str) -> date:
    months = 12 if freq == "M" else 12  # a year back either way; quarters start on the same months
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    return date(y, m + 1, 1)


def _next(d: date, freq: str) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + (1 if freq == "M" else 3), 12)
    return date(y, m + 1, 1)


def chain_index(changes: dict[date, float], freq: str, base_year: int = 2015) -> dict[date, float]:
    """An index from changes on the period before (per cent), over the latest unbroken run of
    periods, set so the average of base_year is 100 (or the run's first year, if it starts later)."""
    if not changes:
        return {}
    ds = sorted(changes)
    start = 0
    for i in range(1, len(ds)):
        if ds[i] != _next(ds[i - 1], freq):
            start = i  # a gap: a chain cannot cross it, so keep the run after it
    run = ds[start:]
    level, out = 100.0, {}
    for d in run:
        level *= 1 + changes[d] / 100
        if level <= 0:
            return {}
        out[d] = level
    year = base_year if any(d.year == base_year for d in out) else run[0].year
    base = [v for d, v in out.items() if d.year == year]
    k = 100 / (sum(base) / len(base))
    return {d: round(v * k, 3) for d, v in out.items()}


def yoy(levels: dict[date, float], freq: str) -> dict[date, float]:
    """Growth on the same period a year before, from an index or level series."""
    out = {}
    for d, v in levels.items():
        b = levels.get(_back(d, freq))
        if b and v is not None and b > 0:
            out[d] = round(100 * (v / b - 1), 3)
    return out


# ----------------------------------------------------------------------------------- OECD KEI
# figure id -> (codes, label pattern, kind): kind "growth" (growth on a year ago, published or worked
# out from the level), "level" (the value itself).
KEI_RULES: list[tuple[str, set[str], str, str]] = [
    ("m_cpi_yoy", {"CP", "CPI", "CPALTT01", "CPI_ALL"}, r"consumer price", "growth"),
    ("m_ppi_yoy", {"PP", "PPI", "PIEAMP01", "PPI_MAN"}, r"producer price", "growth"),
    ("m_unemployment", {"UNEMP", "UR", "LRHUTTTT", "UNE_LF_M", "UNE"}, r"unemployment rate", "level"),
    ("m_employment_yoy", {"EMP", "LFEMTTTT", "EMP_LF"}, r"^employment|total employment", "growth"),
    ("m_ip_yoy", {"PRVM", "PRINTO01", "PROD", "IP"}, r"industrial production|production volume", "growth"),
    ("m_retail_yoy", {"TOVM", "SLRTTO01", "RETAIL"}, r"retail trade|retail sales", "growth"),
    ("m_rate_3m", {"IR3TIB", "IR3TIB01", "IR3T"}, r"short-term interest|3-month|three-month", "level"),
    ("m_bond_10y", {"IRLT", "IRLTLT01", "IR10"}, r"long-term interest", "level"),
    ("m_share_prices_yoy", {"SHARE", "SPASTT01", "SP"}, r"share price", "growth"),
    ("m_permits_yoy", {"ODCNPI03", "PERMIT", "BPERM"}, r"permit", "growth"),
    ("m_car_regs_yoy", {"SLRTCR03", "CARREG", "CAR"}, r"car registration", "growth"),
]
GROWTH_YEAR = {"GY", "G12", "GA"}  # growth on the same period of the year before
LEVEL = {"_Z", "N", "IX", "", "_X", "LV"}
ADJ_PREF = ("Y", "S", "SA", "_Z", "", "N", "NSA")
ACT_PREF = ("BTE", "B-E", "B_TO_E", "_T", "_Z", "", "C", "BTE_X")


def _labels(header) -> dict[str, str]:
    """Label columns by their code column: 'MEASURE' -> 'Measure' when both are there."""
    hs = list(header)
    out = {}
    for i, h in enumerate(hs):
        if h.isupper() and i + 1 < len(hs) and hs[i + 1] != h and key(hs[i + 1]) == key(h) and not hs[i + 1].isupper():
            out[h] = hs[i + 1]
    return out


def _find(header, name: str) -> str | None:
    for h in header:
        if h == name or (h.isupper() and key(h) == key(name)):
            return h
    for h in header:
        if key(code(h) if ":" in h else h) == key(name):
            return h
    return None


def _rule_for(measure: str, label: str) -> tuple[str, str] | None:
    m = measure.upper()
    for fid, codes, pat, kind in KEI_RULES:
        if m in codes:
            return fid, kind
    lab = label.lower()
    for fid, codes, pat, kind in KEI_RULES:
        if lab and re.search(pat, lab):
            return fid, kind
    return None


def _rank(vals: list[str], pref: tuple[str, ...]) -> int:
    return min((pref.index(v) if v in pref else len(pref) for v in vals), default=len(pref))


def kei_rows(data: list[dict], out: DatedRows) -> int:
    """Rows of the KEI file -> monthly (else quarterly) figures per country."""
    if not data:
        return 0
    h = list(data[0].keys())
    labels = _labels(h)
    area, period, obs = _find(h, "REF_AREA"), _find(h, "TIME_PERIOD"), _find(h, "OBS_VALUE")
    measure, trans, adj, act = _find(h, "MEASURE"), _find(h, "TRANSFORMATION"), _find(h, "ADJUSTMENT"), _find(h, "ACTIVITY")
    unit = _find(h, "UNIT_MEASURE")
    if not (area and period and obs and measure):
        raise ConnectorError("oecd_kei: the KEI file lacks REF_AREA, MEASURE, TIME_PERIOD or OBS_VALUE")
    mlab = labels.get(measure)
    # (figure, area, freq) -> kind ('g' published growth / 'l' level) -> variant rank -> {date: value}
    got: dict[tuple, dict[str, dict[tuple, dict[date, float]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
    kinds: dict[str, str] = {}
    share_moves: dict[tuple[str, str], dict[date, float]] = defaultdict(dict)  # (area, freq) -> change on the period
    for r in data:
        rule = _rule_for(code(r[measure]), r.get(mlab, "") if mlab else "")
        if not rule:
            continue
        fid, kind = rule
        kinds[fid] = kind
        a, ps, v = _area(r[area]), period_start(r[period]), num(r[obs])
        if not a or not ps or v is None:
            continue
        t = code(r[trans]).upper() if trans else ""
        if fid == "m_share_prices_yoy" and t == "G1":
            share_moves[(a, ps[1])][ps[0]] = v
            continue
        if t in GROWTH_YEAR:
            k = "g"
        elif t in LEVEL or (kind == "level" and t not in ("G1", "GP", "GO1")):
            k = "l"
        else:
            continue
        rank = (_rank([code(r[adj]).upper()] if adj else [""], ADJ_PREF),
                _rank([code(r[act]).upper()] if act else [""], ACT_PREF),
                code(r[unit]).upper() if unit else "")
        got[(fid, a, ps[1])][k][rank][ps[0]] = v
    n = 0
    made: dict[tuple, dict[date, float]] = {}
    for (fid, a, f), by in got.items():
        if kinds[fid] == "level":
            if not by.get("l"):
                continue
            vals = by["l"][min(by["l"])]
        else:
            vals = dict(yoy(by["l"][min(by["l"])], f)) if by.get("l") else {}
            if by.get("g"):
                vals.update(by["g"][min(by["g"])])  # published growth where there is one
        made[(fid, a, f)] = vals
    # monthly wins from its first month; quarters stay before it (Australia's CPI went monthly in 2025)
    first_m = {(fid, a): min(vals) for (fid, a, f), vals in made.items() if f == "M" and vals}
    for (fid, a, f), vals in made.items():
        cut = first_m.get((fid, a)) if f == "Q" else None
        for d, v in vals.items():
            if cut and _next(d, "Q") > cut:
                continue
            out.add("iso3", a, fid, d, round(v, 4), freq=f)
            n += 1
    have_m = {a for (a, f) in share_moves if f == "M"}
    for (a, f), moves in share_moves.items():
        if f == "A" or (f == "Q" and a in have_m):
            continue
        for d, v in chain_index(moves, f).items():
            out.add("iso3", a, "m_share_prices", d, v, freq=f)
            n += 1
    return n


def conf_rows(data: list[dict], out: DatedRows) -> int:
    """Business and consumer confidence (DF_CLI's BCICP and CCICP)."""
    if not data:
        return 0
    h = list(data[0].keys())
    area, period, obs, measure, adj = (_find(h, "REF_AREA"), _find(h, "TIME_PERIOD"), _find(h, "OBS_VALUE"),
                                       _find(h, "MEASURE"), _find(h, "ADJUSTMENT"))
    if not (area and period and obs and measure):
        raise ConnectorError("oecd_kei: the confidence file lacks REF_AREA, MEASURE, TIME_PERIOD or OBS_VALUE")
    best: dict[tuple, tuple[int, float]] = {}
    for r in data:
        m = code(r[measure]).upper()
        fid = {"BCICP": "m_bci", "CCICP": "m_cci"}.get(m)
        a, ps, v = _area(r[area]), period_start(r[period]), num(r[obs])
        if not fid or not a or not ps or v is None or ps[1] != "M":
            continue
        rank = _rank([code(r[adj]).upper()] if adj else [""], ("AA", "_Z", ""))
        k = (fid, a, ps[0])
        if k not in best or rank < best[k][0]:
            best[k] = (rank, v)
    for (fid, a, d), (_, v) in best.items():
        out.add("iso3", a, fid, d, v, freq="M")
    return len(best)


class OECDKEI(Connector):
    source_id = "oecd_kei"
    stage_version = 4  # 2: m_share_prices chained from the monthly changes; 3: quarters kept before monthly figures start;
    # 4: the euro area (EA20) on euro-area, no longer filed as the EU
    switch = "econ_monthly_fetch"
    fetch_every_days = 7

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def _first(self, urls: tuple[str, ...], dest: Path) -> str:
        errors = []
        for u in urls:
            try:
                self.get(u, dest)
                return u
            except ConnectorError as exc:
                errors.append(str(exc))
        raise ConnectorError(f"oecd_kei: {dest.name} could not be downloaded: {'; '.join(errors[:2])}")

    def download(self, raw_dir: Path, release: str) -> str:
        got = [self._first(KEI_URLS, raw_dir / "kei.csv")]
        try:
            got.append(self._first(CONF_URLS, raw_dir / "confidence.csv"))
        except ConnectorError as exc:
            log.warning("%s; short-term indicators only", exc)
        return " ".join(got)

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out = DatedRows()
        n = 0
        for name, fn in (("kei.csv", kei_rows), ("confidence.csv", conf_rows)):
            p = raw_dir / name
            if p.exists():
                n += fn(read_csv(p), out)
        if not n:
            raise ConnectorError(f"oecd_kei: no values read from {raw_dir}")
        found = {r[2] for r in out.rows}
        self.listed_indicators = [figure(f, self.source_id, f"DF_KEI:{f}") for f in FIGURES if f in found]
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------------ WB GEM
# GEM series code -> (figure id, how): "value" as is, "yoy" growth on a year ago worked out,
# "usd" a US dollar amount (scaled by the "millions" in the series name), "usd_m" one in millions
# though its name does not say so.
GEM_SERIES: dict[str, tuple[str, str]] = {
    "CPTOTSAXNZGY": ("m_cpi_yoy", "value"),
    "IPTOTSAKD": ("m_ip_yoy", "yoy"),
    "RETSALESSA": ("m_retail_yoy", "yoy"),
    "UNEMPSA_": ("m_unemployment", "value"),
    "DXGSRMRCHSACD": ("m_exports_usd", "usd"),
    "DMGSRMRCHSACD": ("m_imports_usd", "usd"),
    "TOTRESV": ("m_reserves_usd", "usd_m"),
    "DPANUSSPB": ("m_fx_usd", "value"),
}


def gem_url(series: str, page: int = 1) -> str:
    return (f"{WB}country/all/indicator/{series}?source=15&format=json&per_page=20000&page={page}"
            f"&date=2000M01:{date.today().year}M12")


def gem_scale(name: str) -> float:
    s = (name or "").lower()
    return 1e9 if "billion" in s else 1e6 if "million" in s else 1e3 if "thousand" in s else 1.0


def gem_points(pages: list) -> tuple[str, list[tuple[str, date, str, float]]]:
    """(series name, [(iso3, period start, freq, value)]) from the World Bank API's JSON pages."""
    name, pts = "", []
    for page in pages:
        if not isinstance(page, list) or len(page) < 2 or not isinstance(page[1], list):
            continue
        for r in page[1]:
            name = name or ((r.get("indicator") or {}).get("value") or "")
            # The API used to fill countryiso3code; since late 2026 it is often empty and the code is
            # only in country.id.
            iso = (r.get("countryiso3code") or (r.get("country") or {}).get("id") or "").upper()
            ps, v = period_start(r.get("date")), num(r.get("value"))
            if iso and ps and v is not None and entity_for("iso3", iso):
                pts.append((iso, ps[0], ps[1], v))
    return name, pts


def gem_rows(files: dict[str, list], out: DatedRows) -> int:
    n = 0
    trade: dict[tuple[str, date], dict[str, float]] = defaultdict(dict)
    for series, pages in files.items():
        fid, how = GEM_SERIES.get(series, (None, None))
        if not fid:
            continue
        name, pts = gem_points(pages)
        by: dict[tuple[str, str], dict[date, float]] = defaultdict(dict)
        for iso, d, f, v in pts:
            by[(iso, f)][d] = v
        for (iso, f), vals in by.items():
            if how == "yoy":
                vals = yoy(vals, f)
            elif how in ("usd", "usd_m"):
                s = 1e6 if how == "usd_m" else gem_scale(name)
                vals = {d: v * s for d, v in vals.items()}
                if fid in ("m_exports_usd", "m_imports_usd") and f == "M":
                    for d, v in vals.items():
                        trade[(iso, d)][fid] = v
            for d, v in vals.items():
                out.add("iso3", iso, fid, d, v, freq=f)
                n += 1
    for (iso, d), t in trade.items():
        if "m_exports_usd" in t and "m_imports_usd" in t:
            out.add("iso3", iso, "m_trade_balance_usd", d, t["m_exports_usd"] - t["m_imports_usd"], freq="M")
            n += 1
    return n


class WBGEM(Connector):
    source_id = "wb_gem"
    stage_version = 2  # 2: foreign reserves are in millions of dollars, though the series' name does not say so
    switch = "econ_monthly_fetch"
    fetch_every_days = 14

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        ok, errors = [], []
        for series in GEM_SERIES:
            try:
                dest = raw_dir / f"{series}.json"
                self.get(gem_url(series), dest, cached=False)
                first = json.loads(dest.read_text(encoding="utf-8"))
                pages = int((first[0] or {}).get("pages") or 1) if isinstance(first, list) and first else 1
                for p in range(2, min(pages, 30) + 1):
                    self.get(gem_url(series, p), raw_dir / f"{series}.p{p}.json", cached=False)
                ok.append(series)
            except (ConnectorError, ValueError) as exc:
                errors.append(f"{series}: {exc}")
        if not ok:
            raise ConnectorError(f"wb_gem: no Global Economic Monitor series could be downloaded ({'; '.join(errors[:2])})")
        if errors:
            log.warning("wb_gem: %d series skipped: %s", len(errors), "; ".join(errors[:3]))
        return f"{WB}country/all/indicator/<series>?source=15 ({len(ok)} series)"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files: dict[str, list] = defaultdict(list)
        for p in sorted(raw_dir.glob("*.json")):
            series = p.name.split(".")[0]
            try:
                files[series].append(json.loads(p.read_text(encoding="utf-8")))
            except ValueError:
                log.warning("wb_gem: %s is not JSON, skipped", p.name)
        out = DatedRows()
        if not gem_rows(files, out):
            raise ConnectorError(f"wb_gem: no values read from {raw_dir}")
        found = {r[2] for r in out.rows}
        series_of = {fid: s for s, (fid, _) in GEM_SERIES.items()}
        series_of["m_trade_balance_usd"] = "DXGSRMRCHSACD-DMGSRMRCHSACD"
        self.listed_indicators = [figure(f, self.source_id, f"GEM:{series_of.get(f, f)}") for f in FIGURES if f in found]
        return out.stage(con, self.source_id, vintage)
