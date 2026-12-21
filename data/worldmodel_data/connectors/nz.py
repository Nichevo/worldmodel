"""New Zealand pack: extra New Zealand sources that need no key.

rbnz
    Reserve Bank of New Zealand statistics spreadsheets (rbnz.govt.nz/statistics):
    B1 exchange rates (monthly), B2 wholesale interest rates (monthly close: the
    official cash rate, bank bills, government bonds), B3 retail interest rates and
    B20 mortgage rates. Older history files, such as B2 daily 1985-2017, can be
    loaded beside them; where both cover a year the current file counts. The site sits behind Cloudflare, which often turns away
    programs, so each file is tried and, if refused, the refresh says how to load
    them by hand: download them in a browser into one folder and run
    `.\\load.bat rbnz <folder>`.

    Every RBNZ spreadsheet has the same layout: a "Series Definitions" sheet (one row
    per series: Group, Series, Unit, Series Id ...) and a "Data" sheet with a few
    header rows (one of them the series ids) and then one row per date. Every series
    in the files becomes its own indicator (rbnz_<series id>), averaged over each
    year; a few headline series get friendly ids and are switched on in the menus,
    the rest are listed on the Indicators page switched off.

    The main rates are also kept as they are published (RBNZ_DATED): month by month
    (rbnz_<name>_m, the month's close; B20 mortgage rates the month's figure) and, from
    B2 daily close, day by day (rbnz_<name>_d): the OCR, 90-day bills, government bonds
    and swaps at 2, 5 and 10 years, and new mortgage rates.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from html import unescape as html_unescape
from pathlib import Path

import duckdb

from worldmodel_contract.energy_flow import FUEL_GROUP, RENEWABLE, SECTOR, SECTOR_IDS, SUPPLY_SIGN
from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.markets import DatedRows
from worldmodel_data.connectors.tabular import Rows, indicator, key, num, xlsx_rows, xlsx_sheet_names

log = logging.getLogger(__name__)

RBNZ_FILES = {  # file name (without .xlsx) -> table code
    "hb1-monthly": "b1", "hb2-monthly-close": "b2", "hb2-daily-close": "b2", "hb3": "b3", "hb20": "b20",
}
# The rates kept month by month and day by day: (table, pattern on "group series" in lower case,
# name part of the id, plain name, unit).
RBNZ_DATED = [
    ("B2", r"cash rate.*official cash rate", "ocr", "Official cash rate (OCR)", "%"),
    ("B2", r"bank bill.*\b90 days", "bill_90d", "90-day bank bill rate", "%"),
    ("B2", r"government bo.*\b1 year", "govt_bond_1y", "1-year government bond yield", "%"),
    ("B2", r"government bo.*\b2 year", "govt_bond_2y", "2-year government bond yield", "%"),
    ("B2", r"government bo.*\b5 year", "govt_bond_5y", "5-year government bond yield", "%"),
    ("B2", r"government bo.*\b10 year", "govt_bond_10y", "10-year government bond yield", "%"),
    ("B2", r"swap.*\b2 year", "swap_2y", "2-year swap rate", "%"),
    ("B2", r"swap.*\b5 year", "swap_5y", "5-year swap rate", "%"),
    ("B2", r"swap.*\b10 year", "swap_10y", "10-year swap rate", "%"),
    ("B20", r"mortg.*floating", "mortgage_floating", "Floating mortgage rate, new customers", "%"),
    ("B20", r"mortg.*\b1 year", "mortgage_1y", "1-year fixed mortgage rate, new customers", "%"),
    ("B20", r"mortg.*\b2 years?", "mortgage_2y", "2-year fixed mortgage rate, new customers", "%"),
    ("B20", r"mortg.*\b5 years?", "mortgage_5y", "5-year fixed mortgage rate, new customers", "%"),
]
RBNZ_URL = "https://www.rbnz.govt.nz/-/media/project/sites/rbnz/files/statistics/series/{letter}/{code}/{name}.xlsx"
RBNZ_PAGE = "https://www.rbnz.govt.nz/statistics"
# Headline series: a pattern on "group series" (lower case) -> (indicator id, name, description).
RBNZ_HEADLINE = [
    (r"official cash rate", "rbnz_ocr", "Official cash rate (RBNZ)",
     "The Reserve Bank of New Zealand's official cash rate (set since March 1999), yearly average."),
    (r"90.?day", "rbnz_bill_90d", "90-day bank bill rate (NZ)",
     "New Zealand 90-day bank bill yield, yearly average."),
    (r"10.?year", "rbnz_govt_bond_10y", "10-year government bond yield (NZ)",
     "New Zealand government 10-year bond yield, yearly average."),
    (r"\btwi\b|trade.?weighted", "rbnz_twi", "Trade-weighted index of the NZ dollar",
     "The New Zealand dollar against a basket of trading partners' currencies (TWI), yearly average."),
    (r"united states dollar|\busd\b", "rbnz_nzd_usd", "NZ dollar in US dollars",
     "US dollars per New Zealand dollar, yearly average of monthly averages (RBNZ)."),
    (r"floating", "rbnz_mortgage_floating", "Floating mortgage rate (NZ)",
     "Standard floating first-mortgage interest rate for new borrowers, yearly average."),
    (r"2.?year", "rbnz_mortgage_2y", "2-year fixed mortgage rate (NZ)",
     "Standard 2-year fixed mortgage interest rate for new borrowers, yearly average."),
]


def _cell_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    m = re.match(r"\s*(\d{4})-(\d{2})", str(v or ""))
    if m:
        return date(int(m.group(1)), int(m.group(2)), 1)
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})", str(v or ""))  # dd/mm/yyyy
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


def read_rbnz(path: Path) -> list[dict]:
    """One RBNZ spreadsheet as series: id, group, name, unit, points [(date, value)]."""
    sheets = xlsx_sheet_names(path)
    defs_name = next((s for s in sheets if "definition" in s.lower()), None)
    data_name = next((s for s in sheets if s.strip().lower() == "data"), None)
    if not defs_name or not data_name:
        raise ConnectorError(f"rbnz: {path.name} has no 'Series Definitions' and 'Data' sheets; is it an RBNZ "
                             "statistics spreadsheet?")
    defs = xlsx_rows(path, defs_name)
    head = [key(c) for c in defs[0]]
    gi, si, ui, ii = (head.index(k) if k in head else None for k in ("group", "series", "unit", "seriesid"))
    if ii is None:
        raise ConnectorError(f"rbnz: no 'Series Id' column in {path.name}'s definitions")
    meta = []
    for r in defs[1:]:
        if len(r) > ii and r[ii]:
            meta.append({"id": str(r[ii]).strip(), "group": str(r[gi] or "") if gi is not None else "",
                         "name": str(r[si] or "") if si is not None else str(r[ii]),
                         "unit": str(r[ui] or "") if ui is not None and len(r) > ui else "", "points": []})
    rows = xlsx_rows(path, data_name)
    ids = {m["id"]: m for m in meta}
    # The header row that holds the series ids maps columns; else the definitions' order.
    cols: dict[int, dict] = {}
    start = 0
    for i, r in enumerate(rows[:12]):
        hits = {j: ids[str(c).strip()] for j, c in enumerate(r) if str(c or "").strip() in ids}
        if len(hits) >= max(1, len(meta) // 2):
            cols, start = hits, i + 1
            break
    if not cols:
        cols = {j + 1: m for j, m in enumerate(meta)}
        start = next((i for i, r in enumerate(rows) if r and _cell_date(r[0])), len(rows))
    for r in rows[start:]:
        d = _cell_date(r[0]) if r else None
        if not d:
            continue
        for j, m in cols.items():
            if j < len(r):
                v = num(r[j])
                if v is not None:
                    m["points"].append((d, v))
    return meta


def rbnz_dated(s: dict, table: str) -> tuple | None:
    """The RBNZ_DATED rate a series is, if any."""
    text = f"{s['group']} {s['name']}".lower()
    return next((d for d in RBNZ_DATED if d[0] == table and re.search(d[1], text)), None)


def month_closes(points: list[tuple[date, float]]) -> dict[date, float]:
    """The last value in each month, on the month's first day."""
    out: dict[date, tuple[date, float]] = {}
    for d, v in points:
        m = d.replace(day=1)
        if m not in out or d >= out[m][0]:
            out[m] = (d, v)
    return {m: v for m, (_, v) in out.items()}


def is_daily(points: list[tuple[date, float]]) -> bool:
    """More than one value in some month: a daily (or weekly) series."""
    months = {(d.year, d.month) for d, _ in points}
    return len(points) > len(months) * 1.5


class RBNZ(Connector):
    source_id = "rbnz"
    stage_version = 2  # 2: the main rates also month by month and day by day (RBNZ_DATED)
    pack = "nz"
    fetch_every_days = 7
    keeps_files = True  # history files loaded by hand (B2 daily 1985-2017) stay when the current ones are refetched

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        got, refused = [], []
        for name, code in RBNZ_FILES.items():
            url = RBNZ_URL.format(letter=code[0], code=code, name=name)
            try:
                self.get(url, raw_dir / f"{name}.xlsx")
                if (raw_dir / f"{name}.xlsx").read_bytes()[:2] != b"PK":  # a challenge page, not a spreadsheet
                    (raw_dir / f"{name}.xlsx").unlink()
                    raise ConnectorError("not a spreadsheet")
                got.append(url)
            except ConnectorError as exc:
                refused.append(f"{name} ({exc})")
        if not got:
            raise ConnectorError(
                "rbnz: the Reserve Bank's website turned the download away (it blocks most programs). Download "
                f"these from {RBNZ_PAGE} in your browser into one folder: B1 exchange rates (monthly), B2 wholesale "
                r"interest rates (monthly close), B3 retail interest rates and B20 mortgage rates; then run: "
                r".\load.bat rbnz <folder>")
        if refused:
            log.warning("rbnz: not downloaded: %s", "; ".join(refused))
        return " ".join(got)

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(p for p in raw_dir.iterdir() if p.suffix.lower() in (".xlsx", ".xlsm"))
        if not files:
            raise ConnectorError(f"rbnz: no .xlsx files in {raw_dir}")
        # The current files first: where a history file (such as B2 daily 1985-2017) covers
        # the same year as a current one, the current one's figure counts.
        files.sort(key=lambda p: (0 if any(p.stem.lower() == n for n in RBNZ_FILES) else 1, p.name))
        yearly: dict[str, dict[int, float]] = {}
        listed: dict[str, dict] = {}
        monthly: dict[str, dict[date, float]] = {}  # rbnz_<name>_m: published monthly files first, then daily closes
        daily: dict[str, dict[date, float]] = {}
        dated_meta: dict[str, tuple] = {}
        for p in files:
            try:
                series = read_rbnz(p)
            except ConnectorError as exc:
                log.warning("%s", exc)
                continue
            table = rbnz_table(p.stem)
            used: set[str] = set()  # headline ids taken in this file
            for s in series:
                if not s["points"]:
                    continue
                head = rbnz_headline(s, table)
                if head and head[1] in used:
                    head = None
                ind = head[1] if head else "rbnz_" + re.sub(r"[^a-z0-9]+", "_", s["id"].lower()).strip("_")
                dated = rbnz_dated(s, table)
                if dated:
                    pts = s["points"]
                    if is_daily(pts):
                        into_d = daily.setdefault(dated[2], {})
                        for d, v in pts:
                            into_d.setdefault(d, v)
                    into_m = monthly.setdefault(dated[2], {})
                    for m, v in month_closes(pts).items():
                        into_m.setdefault(m, v)
                    dated_meta[dated[2]] = dated
                if ind in used:
                    continue
                used.add(ind)
                by_year: dict[int, list[float]] = {}
                for d, v in s["points"]:
                    by_year.setdefault(d.year, []).append(v)
                into = yearly.setdefault(ind, {})
                for y, vals in by_year.items():
                    into.setdefault(y, sum(vals) / len(vals))
                if ind not in listed:
                    name = head[2] if head else f"{s['group']}: {s['name']}".strip(": ") + " (RBNZ)"
                    desc = head[3] if head else f"RBNZ table {table}, series {s['id']}: {s['group']} – {s['name']}. Yearly average."
                    listed[ind] = indicator(ind, name, desc, s["unit"] or "", "finance", self.source_id,
                                            f"{table}:{s['id']}", decimals=2, default_on=bool(head))
        rows = Rows()
        for ind, years in yearly.items():
            for y, v in years.items():
                rows.add("iso3", "NZL", ind, y, v)
        if not len(rows):
            raise ConnectorError("rbnz: no series read; are these RBNZ statistics spreadsheets (B1, B2, B3, B20)?")
        dated_rows = DatedRows()
        for part, (table, _, _, name, unit) in dated_meta.items():
            for freq, got, suffix, how in (("M", monthly, "_m", "month by month (the month's close"
                                            + ("" if table == "B2" else ", or the month's figure") + ")"),
                                           ("D", daily, "_d", "day by day (B2 daily close)")):
                pts = got.get(part)
                if not pts:
                    continue
                ind = f"rbnz_{part}{suffix}"
                for d, v in pts.items():
                    dated_rows.add("iso3", "NZL", ind, d, v, freq=freq)
                listed[ind] = indicator(ind, f"{name} (NZ, {'daily' if freq == 'D' else 'monthly'})",
                                        f"New Zealand {name[0].lower() + name[1:]}, {how}. Reserve Bank of New Zealand "
                                        f"table {table}.", unit, "finance", self.source_id, f"{table}:{part}{suffix}",
                                        decimals=2, frequency=freq, default_on=True)
        self.listed_indicators = list(listed.values())
        sql = rows.stage(con, self.source_id, vintage)
        if len(dated_rows):
            sql += " UNION ALL " + dated_rows.stage(con, self.source_id, vintage)
        return sql


def rbnz_table(stem: str) -> str:
    """The RBNZ table code (B1, B2 ...) from a file name such as hb2-monthly-close or hb2-daily-close-1985-2017."""
    m = re.match(r"h?(b\d+)\b", stem.lower().replace("_", "-"))
    return m.group(1).upper() if m else stem


def rbnz_headline(s: dict, table: str) -> tuple | None:
    """The headline series (friendly id) a series is, if any."""
    text = f"{s['group']} {s['name']}".lower()
    head = next((h for h in RBNZ_HEADLINE if re.search(h[0], text)), None)
    if not head:
        return None
    if head[1] in ("rbnz_mortgage_floating", "rbnz_mortgage_2y") and ("mortgage" not in text and table != "B20"):
        return None
    if head[1] == "rbnz_govt_bond_10y" and "bond" not in text and "government" not in text:
        return None
    if head[1] in ("rbnz_nzd_usd", "rbnz_twi") and table != "B1":
        return None
    if head[1] in ("rbnz_ocr", "rbnz_bill_90d") and table != "B2":
        return None
    return head


# ------------------------------------------------------------------------------------------- Corrections
CORRECTIONS_INDEX = "https://www.corrections.govt.nz/resources/statistics/quarterly_prison_statistics"
CORRECTIONS_SITE = "https://www.corrections.govt.nz"
MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"), 1)}
WORKBOOK_LINK = re.compile(r"""href=["']([^"']*prison[^"']*\.xlsx[^"']*)["']""", re.I)


def _workbook_link(page: str) -> str | None:
    """The quarterly statistics workbook a Corrections page links to, as a full address."""
    m = WORKBOOK_LINK.search(page or "")
    if not m:
        return None
    url = html_unescape(m.group(1))
    return url if url.startswith("http") else CORRECTIONS_SITE + ("" if url.startswith("/") else "/") + url


QUARTER_LINK = re.compile(r"""href=["']([^"']*quarterly_prison_statistics/[^"']*?(march|june|september|december)[_-]?(\d{4})[^"']*)["']""",
                          re.I)
# Row label (start, lower case) -> indicator; columns found by their headings.
PRISON_ROWS = {"grand total": "", "total male": "_male", "total female": "_female"}
PRISON_COLS = {"remand accused": "remand_accused", "remand convicted": "remand_convicted", "sentenced": "sentenced",
               "total population": "total"}


def html_tables(text: str) -> list[list[list[str]]]:
    """Every table in an HTML page as rows of cell texts."""
    from html.parser import HTMLParser

    class P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.tables, self.row, self.cell = [], None, None

        def handle_starttag(self, tag, attrs):
            if tag == "table":
                self.tables.append([])
            elif tag == "tr" and self.tables:
                self.row = []
            elif tag in ("td", "th") and self.row is not None:
                self.cell = []

        def handle_endtag(self, tag):
            if tag in ("td", "th") and self.cell is not None and self.row is not None:
                self.row.append(" ".join("".join(self.cell).split()))
                self.cell = None
            elif tag == "tr" and self.row is not None and self.tables:
                self.tables[-1].append(self.row)
                self.row = None

        def handle_data(self, data):
            if self.cell is not None:
                self.cell.append(data)

    p = P()
    p.feed(text)
    return p.tables


def read_prison_page(text: str) -> dict[str, float]:
    """The custody table of a Corrections quarterly page: indicator suffix -> count."""
    out: dict[str, float] = {}
    for table in html_tables(text):
        head = next((r for r in table if any("sentenced" in c.lower() for c in r)), None)
        if not head:
            continue
        cols = {}
        for j, c in enumerate(head):
            k = next((v for h, v in PRISON_COLS.items() if c.lower().startswith(h)), None)
            if k and k not in cols.values():
                cols[j] = k
        for r in table:
            label = (r[0] if r else "").lower()
            suffix = next((v for h, v in PRISON_ROWS.items() if label.startswith(h)), None)
            if suffix is None:
                continue
            for j, k in cols.items():
                if j < len(r) and (v := num(r[j])) is not None:
                    out[f"{k}{suffix}"] = v
    return out


def read_prison_workbook(path: Path) -> dict[tuple[int, int], dict[str, float]]:
    """The quarterly workbook Corrections now publishes ("Prison_Stats_-_Q1_FY_2026_27.xlsx"),
    sheet Population: quarter-end dates across the top, then blocks of rows such as
    ("Grand Total", "Remand accused prisoners", counts...), "Total Male Prisoners" and
    "Total Female Prisoners". Returns (year, month) -> indicator suffix -> count."""
    sheets = xlsx_sheet_names(path)
    name = next((s for s in sheets if s.strip().lower() == "population"), None)
    if not name:
        return {}
    rows = xlsx_rows(path, name)
    head = next((r for r in rows[:5] if sum(isinstance(c, (datetime, date)) for c in r) >= 2), None)
    if head is None:
        return {}
    cols = {j: (c.year, c.month) for j, c in enumerate(head) if isinstance(c, (datetime, date))}
    out: dict[tuple[int, int], dict[str, float]] = {}
    for r in rows:
        if len(r) < 2 or not r[0] or not r[1]:
            continue
        group, label = str(r[0]).strip().lower(), str(r[1]).strip().lower()
        suffix = next((v for h, v in PRISON_ROWS.items() if group.startswith(h)), None)
        k = next((v for h, v in PRISON_COLS.items() if label.startswith(h)), None)
        if suffix is None or k is None:
            continue
        for j, ym in cols.items():
            if j < len(r) and (v := num(r[j])) is not None:
                out.setdefault(ym, {})[f"{k}{suffix}"] = v
    return out


class NZCorrections(Connector):
    """Department of Corrections quarterly prison statistics: people in prison at the
    end of each quarter by custody status (remand accused, remand convicted,
    sentenced) and sex. Each fetch (every four weeks) reads the index and, when it or the
    newest quarterly page links one, the quarterly workbook (Prison_Stats_*.xlsx, every
    quarter since 2018); otherwise the quarterly pages not already held (up to 20). Pages
    are read politely and the fetch stops at the first problem (worldmodel_data.scrape).
    A year's figure is its latest quarter (usually 31 December)."""

    source_id = "nz_corrections"
    pack = "nz"
    keeps_files = True  # quarterly pages saved by hand add to the ones before
    fetch_every_days = 28
    BACKFILL = 20

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def quarter_links(self, index: str) -> list[tuple[date, str]]:
        found = {}
        for url, month, year in QUARTER_LINK.findall(index):
            d = date(int(year), MONTHS[month.lower()], 1)
            found.setdefault(d, url if url.startswith("http") else CORRECTIONS_SITE + url)
        return sorted(found.items(), reverse=True)

    def download(self, raw_dir: Path, release: str) -> str:
        """The index page, then the quarterly workbook (Prison_Stats_*.xlsx, every quarter since
        2018) when a page links to it; otherwise the newest 20 quarterly pages. Read politely
        (worldmodel_data.scrape): long gaps, and a stop at the first refused or odd page."""
        from worldmodel_data.scrape import PageReader

        with PageReader(self, planned=2) as pages:
            index = pages.read(CORRECTIONS_INDEX, raw_dir / "_index.html", expect=r"prison", what="statistics index")
            links = self.quarter_links(index)
            if not links:
                pages.stop(f"no quarterly pages linked from {CORRECTIONS_INDEX}; the page's layout may have changed")
            book = _workbook_link(index)
            if not book:
                newest = pages.read(links[0][1], raw_dir / f"prisons_{links[0][0].isoformat()[:7]}.html",
                                    expect=r"prison", what=f"{links[0][0]:%B %Y} page")
                book = _workbook_link(newest)
            if book:
                name = re.sub(r"[^A-Za-z0-9_.-]", "_", book.rsplit("/", 1)[-1].split("?")[0]) or "Prison_Stats.xlsx"
                pages.read(book, raw_dir / name, what=f"workbook {name}")
                (raw_dir / "_index.html").unlink(missing_ok=True)
                return book
        # no workbook linked: the quarterly pages themselves
        todo = links[: self.BACKFILL]
        with PageReader(self, planned=len(todo)) as pages:
            for d, url in todo:
                dest = raw_dir / f"prisons_{d.isoformat()[:7]}.html"
                if not dest.exists():
                    pages.read(url, dest, expect=r"prison", what=f"{d:%B %Y} page", missing_ok=True)
        (raw_dir / "_index.html").unlink(missing_ok=True)
        return CORRECTIONS_INDEX

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows, latest = Rows(), {}
        for p in sorted(raw_dir.iterdir()):
            if p.suffix.lower() == ".xlsx":  # the quarterly workbook: every quarter since 2018 in one file
                for (y, mo), got in read_prison_workbook(p).items():
                    if got and (y not in latest or mo > latest[y][0]):
                        latest[y] = (mo, got)
                continue
            if p.suffix.lower() not in (".html", ".htm"):
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            # Fetched pages are named prisons_YYYY-MM.html; a page saved by hand is dated by its
            # title ("Prison facts and statistics - December 2024") or its file name.
            m = re.search(r"prisons_(\d{4})-(\d{2})", p.name)
            if m:
                y, mo = int(m.group(1)), int(m.group(2))
            else:
                title = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
                found = re.search(r"(march|june|september|december)\W*(\d{4})", (title.group(1) if title else "") + " " + p.name, re.I)
                if not found:
                    log.warning("nz_corrections: %s has no quarter in its title or name; skipped", p.name)
                    continue
                y, mo = int(found.group(2)), MONTHS[found.group(1).lower()]
            got = read_prison_page(text)
            if got and (y not in latest or mo > latest[y][0]):
                latest[y] = (mo, got)
        for y, (_, got) in latest.items():
            for k, v in got.items():
                rows.add("iso3", "NZL", f"nz_prisoners_{k}", y, v)
        if not len(rows):
            raise ConnectorError("nz_corrections: no custody table found on the quarterly pages or in a Prison_Stats workbook")
        names = {"total": "People in prison", "remand_accused": "People in prison on remand, not yet convicted",
                 "remand_convicted": "People in prison on remand, convicted awaiting sentence",
                 "sentenced": "People in prison serving a sentence"}
        self.listed_indicators = []
        for k, n in names.items():
            for suffix, who in (("", ""), ("_male", " (men)"), ("_female", " (women)")):
                ind = f"nz_prisoners_{k}{suffix}"
                self.listed_indicators.append(indicator(
                    ind, f"{n}{who} (NZ)", f"{n}{who} at the end of the year's latest quarter (usually 31 December). "
                    "Department of Corrections quarterly prison statistics.", "persons", "justice", self.source_id,
                    f"prison_stats:{k}{suffix}", decimals=0, default_on=(k == "total" or k.startswith("remand")) and not suffix))
        return rows.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------------------- MBIE energy balances
MBIE_PAGE = ("https://www.mbie.govt.nz/building-and-energy/energy-and-natural-resources/energy-statistics-and-modelling/"
             "energy-statistics/energy-balances")
MBIE_SITE = "https://www.mbie.govt.nz"
MBIE_LINK = re.compile(r"""href=["']([^"']*energy-balance[^"']*\.xlsx)["']""", re.I)
def read_energy_balance(path: Path) -> list[tuple[str, str, int, float]]:
    """MBIE's energy balance workbook, sheet "Data" (entry, fuel, year, unit, value): rows in gross PJ."""
    sheets = xlsx_sheet_names(path)
    name = next((s for s in sheets if s.strip().lower() == "data"), None)
    if not name:
        raise ConnectorError(f"mbie_energy: {path.name} has no 'Data' sheet; is it MBIE's energy balance tables?")
    rows = xlsx_rows(path, name)
    head = [key(c) for c in rows[0]] if rows else []
    try:
        ei, fi, yi, ui, vi = (head.index(k) for k in ("entry", "fuel", "year", "unit", "value"))
    except ValueError:
        raise ConnectorError(f"mbie_energy: the Data sheet of {path.name} has no entry, fuel, year, unit and value "
                             "columns") from None
    out = []
    for r in rows[1:]:
        if len(r) <= max(ei, fi, yi, ui, vi) or key(r[ui]) != "grosspj":
            continue
        v, y = num(r[vi]), num(r[yi])
        if v is None or y is None:
            continue
        out.append((str(r[ei]).strip(), str(r[fi]).strip(), int(y), v))
    if not out:
        raise ConnectorError(f"mbie_energy: no Gross PJ rows in {path.name}")
    return out


class MBIEEnergy(Connector):
    """MBIE energy balance tables: New Zealand's energy supply, transformation and use by
    sector and fuel since 1990, in gross petajoules. Every balance row is kept as one
    indicator with breakdown flow=<row>|fuel=<fuel> (energy_balance_pj), which the
    country page's energy flow chart reads; a few totals become ordinary indicators."""

    source_id = "mbie_energy"
    pack = "nz"
    fetch_every_days = 28  # updated each quarter

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        manual = ("mbie_energy: MBIE's website turned the download away. Download 'Energy balance tables' "
                  f"(energy-balance-tables.xlsx) from {MBIE_PAGE} in your browser and run: "
                  r".\load.bat mbie_energy <file>")
        try:
            page = self.client.get(MBIE_PAGE)
            m = MBIE_LINK.search(page.text) if page.status_code == 200 else None
        except Exception as exc:  # noqa: BLE001
            raise ConnectorError(f"{manual} ({exc})") from None
        if not m:
            raise ConnectorError(manual)
        url = m.group(1) if m.group(1).startswith("http") else MBIE_SITE + m.group(1)
        dest = raw_dir / "energy-balance-tables.xlsx"
        self.get(url, dest)
        if dest.read_bytes()[:2] != b"PK":
            dest.unlink()
            raise ConnectorError(manual)
        return url

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(p for p in raw_dir.iterdir() if p.suffix.lower() in (".xlsx", ".xlsm"))
        if not files:
            raise ConnectorError(f"mbie_energy: no .xlsx file in {raw_dir}")
        data = read_energy_balance(files[0])
        rows = Rows()
        primary: dict[int, dict[str, float]] = {}
        use: dict[int, dict[str, float]] = {}
        for entry, fuel, year, v in data:
            rows.add("iso3", "NZL", "energy_balance_pj", year, v, breakdown=f"flow={entry}|fuel={fuel}")
            e, group = key(entry), FUEL_GROUP.get(key(fuel), "Other")
            if e in SUPPLY_SIGN:
                p = primary.setdefault(year, {})
                p[group] = p.get(group, 0.0) + SUPPLY_SIGN[e] * v
            elif e in SECTOR and SECTOR[e] != "Non-energy use":
                u = use.setdefault(year, {})
                u[SECTOR[e]] = u.get(SECTOR[e], 0.0) + v
        for y, p in primary.items():
            total = sum(p.values())
            rows.add("iso3", "NZL", "nz_energy_primary_supply", y, total)
            if total > 0:
                rows.add("iso3", "NZL", "nz_energy_renewable_share_primary", y,
                         100 * sum(v for g, v in p.items() if g in RENEWABLE) / total)
        for y, u in use.items():
            rows.add("iso3", "NZL", "nz_energy_consumer", y, sum(u.values()))
            for sector, v in u.items():
                rows.add("iso3", "NZL", f"nz_energy_use_{SECTOR_IDS[sector]}", y, v)
        note = "MBIE energy balance tables (gross petajoules)."
        self.listed_indicators = [
            indicator("energy_balance_pj", "Energy balance (by flow and fuel)",
                      "Each row of the energy balance: supply, transformation and use by sector, for each fuel "
                      "(breakdown flow=<row>|fuel=<fuel>). Drawn as the energy flow chart. " + note,
                      "PJ", "energy", self.source_id, "Data: Gross PJ", decimals=2, breakdowns=["flow", "fuel"],
                      default_on=False, aggregation={"method": "sum"}),
            indicator("nz_energy_primary_supply", "Primary energy supply (NZ)",
                      "Total primary energy supply: production plus imports, less exports, stock building and fuel for "
                      "international transport. " + note, "PJ", "energy", self.source_id, "TPES", decimals=0),
            indicator("nz_energy_renewable_share_primary", "Renewable share of primary energy (NZ)",
                      "Hydro, geothermal, solar, wind and bioenergy as a share of primary energy supply. Geothermal "
                      "counts at its heat, so it weighs more than the electricity it makes. " + note,
                      "% of primary energy", "energy", self.source_id, "TPES renewable share", bounds=(0, 100)),
            indicator("nz_energy_consumer", "Energy used by consumers (NZ)",
                      "Energy used by farms, industry, businesses, transport and homes (not counting non-energy use "
                      "such as gas made into methanol). " + note, "PJ", "energy", self.source_id, "consumer energy",
                      decimals=0),
        ] + [indicator(f"nz_energy_use_{sid}", f"Energy used: {s.lower()} (NZ)", f"Energy used by {s.lower()}. " + note,
                       "PJ", "energy", self.source_id, f"consumption {sid}", decimals=1, default_on=sid in ("transport", "industry", "residential"))
             for s, sid in SECTOR_IDS.items() if sid != "non_energy"]
        return rows.stage(con, self.source_id, vintage)
