"""Your tables: a table on any web page, read as a source of your own.

You paste a page's address on Web sources > Add a page; the app lists the tables on it, you
pick one and say which column holds the country, the year (a column, the column headings, or
one year for all) and the figure. The choice is kept in user/my_tables.json; the data side's
my_tables source reads each page again on its schedule (politely, through PageReader) and
turns it into figures (indicator my_<id>) the rest of the app shows like any other.

Shared by the app (finding tables and the preview) and the data side (reading them), so the
preview shows exactly what will be loaded.
"""

from __future__ import annotations

import html as htmllib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from worldmodel_contract import local

SOURCE_ID = "my_tables"
YEAR = re.compile(r"^(1[89]\d\d|20\d\d|2100)$")
MAX_TABLES = 40


# ----------------------------------------------------------------------------- reading tables
@dataclass
class Table:
    headers: list[str]
    rows: list[list[str]]
    caption: str = ""
    near: str = ""  # the heading just before the table on the page
    index: int = 0

    @property
    def width(self) -> int:
        return len(self.headers)


@dataclass
class _Building:
    rows: list[list[str]] = field(default_factory=list)
    head_rows: int = 0
    caption: str = ""
    near: str = ""


class _Parser(HTMLParser):
    """Tables as rows of cell text. Nested tables are read as tables of their own; cells
    spanning columns are repeated so the columns line up."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.done: list[_Building] = []
        self.stack: list[_Building] = []
        self.row: list[str] | None = None
        self.row_is_head = True
        self.cell: list[str] | None = None
        self.span = 1
        self.skip = 0  # inside <script>, <style>, <sup> (footnote marks)
        self.in_caption = False
        self.heading: list[str] | None = None
        self.last_heading = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "sup"):
            self.skip += 1
        elif tag in ("h1", "h2", "h3", "h4"):
            self.heading = []
        elif tag == "table":
            self.stack.append(_Building(near=self.last_heading))
        elif not self.stack:
            return
        elif tag == "caption":
            self.in_caption = True
        elif tag == "tr":
            self.row, self.row_is_head = [], True
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
            try:
                self.span = max(1, min(20, int(a.get("colspan") or 1)))
            except ValueError:
                self.span = 1
            if tag == "td":
                self.row_is_head = False
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "sup"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("h1", "h2", "h3", "h4") and self.heading is not None:
            self.last_heading = _clean(" ".join(self.heading))[:120]
            self.heading = None
        elif not self.stack:
            return
        elif tag == "caption":
            self.in_caption = False
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            text = _clean(" ".join(self.cell))
            self.row.extend([text] * self.span)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            t = self.stack[-1]
            if any(self.row):
                if self.row_is_head and len(t.rows) == t.head_rows:
                    t.head_rows += 1
                t.rows.append(self.row)
            self.row = None
        elif tag == "table":
            self.done.append(self.stack.pop())

    def handle_data(self, data):
        if self.skip:
            return
        if self.heading is not None:
            self.heading.append(data)
        if self.in_caption and self.stack:
            self.stack[-1].caption += data
        elif self.cell is not None:
            self.cell.append(data)


def _clean(s: str) -> str:
    s = htmllib.unescape(s).replace("\xa0", " ")
    s = re.sub(r"\[[^\]]{1,12}\]", "", s)  # [1], [a], [note 3]
    return re.sub(r"\s+", " ", s).strip()


def tables(page: str) -> list[Table]:
    """The data tables on a page: at least two columns and three rows, header row first."""
    p = _Parser()
    try:
        p.feed(page)
        p.close()
    except Exception:  # noqa: BLE001 - a broken page: what was read so far
        pass
    out = []
    for b in p.done:
        rows = [r for r in b.rows if r]
        if len(rows) < 3:
            continue
        heads = max(1, b.head_rows)
        # Two header rows ("2020 | 2021" under "Population"): the lower one names the columns.
        headers = rows[heads - 1]
        body = rows[heads:]
        width = max(len(headers), *(len(r) for r in body)) if body else len(headers)
        if width < 2 or len(body) < 2:
            continue
        headers = (headers + [""] * width)[:width]
        headers = [h or f"Column {i + 1}" for i, h in enumerate(headers)]
        body = [(r + [""] * width)[:width] for r in body]
        out.append(Table(headers, body, _clean(b.caption), b.near))
    # page order: the outer table ends last, so sort by where each was first seen is not kept; keep
    # the parser's order (inner tables before the tables holding them), which is stable per page.
    for i, t in enumerate(out[:MAX_TABLES]):
        t.index = i
    return out[:MAX_TABLES]


def number(text: str) -> float | None:
    """A figure as a table shows it: 5,124,100 / 1 234,5 / −3.2 / 45% / (12) / 3.1 bn."""
    s = (text or "").strip()
    if not s or s.lower() in ("-", "—", "–", "n/a", "na", "..", "…", "x", "nil"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.replace("−", "-").replace("–", "-").replace(" ", "").replace(" ", "")
    mult = 1.0
    m = re.search(r"(?i)(bn|billion|b|m|mn|million|k|thousand|tn|trillion)$", s)
    if m and re.search(r"\d", s[:m.start()]):
        mult = {"bn": 1e9, "billion": 1e9, "b": 1e9, "m": 1e6, "mn": 1e6, "million": 1e6, "k": 1e3, "thousand": 1e3,
                "tn": 1e12, "trillion": 1e12}[m.group(1).lower()]
        s = s[:m.start()]
    s = re.sub(r"^[^\d\-.]+|[^\d.,]+$", "", s.strip("()"))  # $ £ € and % or units after
    if not re.fullmatch(r"-?[\d.,]+", s):
        return None
    if s.count(",") and s.count("."):  # 1,234.5 or 1.234,5
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    elif s.count(",") == 1 and len(s.split(",")[1]) != 3:  # 12,5 (decimal comma)
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        v = float(s) * mult
    except ValueError:
        return None
    return -v if neg else v


def year_of(text: str) -> int | None:
    m = re.search(r"(?<!\d)(1[89]\d\d|20\d\d)(?!\d)", text or "")
    return int(m.group(1)) if m and len(re.sub(r"\D", "", text)) <= 8 else None


def country(text: str) -> str | None:
    from worldmodel_contract import catalogue

    name = re.sub(r"[*†‡]+|\(.*?\)$", "", text or "").strip(" .,")
    if not name:
        return None
    hit = catalogue.country_by_name(name)
    if not hit and re.match(r"(?i)^(the )?republic of ", name):  # "Republic of Ireland"
        hit = catalogue.country_by_name(re.sub(r"(?i)^(the )?republic of ", "", name))
    return hit


# ----------------------------------------------------------------------------- what is in a table
def describe(t: Table) -> dict:
    """A table's shape for the Add a page screen, with a guess at the columns."""
    n = len(t.rows)
    matched = [sum(1 for r in t.rows if country(r[c])) for c in range(t.width)]
    numeric = [sum(1 for r in t.rows if number(r[c]) is not None) for c in range(t.width)]
    years_col = [sum(1 for r in t.rows if YEAR.match(r[c].strip())) for c in range(t.width)]
    country_col = max(range(t.width), key=lambda c: matched[c])
    head_years = [c for c, h in enumerate(t.headers) if YEAR.match(h.strip()) and c != country_col]
    spec: dict = {"table": t.index, "headers": t.headers, "country": country_col}
    if len(head_years) >= 2:
        spec.update(year_mode="headings", value_cols=head_years)
    else:
        ycol = max(range(t.width), key=lambda c: years_col[c])
        if years_col[ycol] >= n * 0.6 and ycol != country_col:
            spec.update(year_mode="column", year_col=ycol)
        else:
            spec.update(year_mode="fixed", year=year_of(" ".join([t.caption, t.near, *t.headers])) or date.today().year - 1)
        skip = {country_col, spec.get("year_col")}
        cands = [c for c in range(t.width) if c not in skip and numeric[c] >= n * 0.5 and not _rank(t, c)]
        spec["value_col"] = cands[0] if cands else None
    return {"index": t.index, "rows": n, "columns": t.width, "headers": t.headers, "caption": t.caption, "near": t.near,
            "sample": t.rows[:6], "countries": matched[country_col], "numeric": numeric, "guess": spec}


def _rank(t: Table, c: int) -> bool:
    """A rank or row number column (1, 2, 3...), not a figure."""
    if re.fullmatch(r"(?i)\s*(rank(ing)?|#|no\.?|pos(ition)?|n)\s*", t.headers[c]):
        return True
    vals = [number(r[c]) for r in t.rows[:30]]
    vals = [v for v in vals if v is not None]
    return len(vals) >= 3 and all(v == i + 1 for i, v in enumerate(vals))


def find(page: str, spec: dict) -> Table | None:
    """The table a spec was made for: the one with the same headings, else the same place and width."""
    ts = tables(page)
    want = [h.strip().lower() for h in spec.get("headers") or []]
    for t in ts:
        if [h.strip().lower() for h in t.headers] == want:
            return t
    i = int(spec.get("table") or 0)
    if 0 <= i < len(ts) and ts[i].width == len(want):
        return ts[i]
    return None


def extract(t: Table, spec: dict) -> tuple[list[tuple[str, str, int, float]], list[str]]:
    """((name on the page, entity id, year, value) rows, names not matched to a country)."""
    out, missed = [], []
    cc = int(spec.get("country") or 0)
    names = {k.lower(): v for k, v in (spec.get("names") or {}).items()}  # your own matches for names the app missed
    mode = spec.get("year_mode") or "fixed"
    seen: set[tuple[str, int]] = set()
    for r in t.rows:
        if cc >= len(r):
            continue
        name = r[cc]
        ent = names.get(name.lower()) or country(name)
        if not ent:
            if name and number(name) is None and name not in missed:
                missed.append(name)
            continue
        if mode == "headings":
            pairs = [(year_of(t.headers[c]), r[c]) for c in spec.get("value_cols") or [] if c < len(r)]
        elif mode == "column":
            yc, vc = spec.get("year_col"), spec.get("value_col")
            if yc is None or vc is None or max(yc, vc) >= len(r):
                continue
            pairs = [(year_of(r[yc]), r[vc])]
        else:
            vc = spec.get("value_col")
            if vc is None or vc >= len(r):
                continue
            pairs = [(int(spec.get("year") or date.today().year), r[vc])]
        for y, cell in pairs:
            v = number(cell)
            if y is None or v is None or (ent, y) in seen:  # a country listed twice: the first row counts
                continue
            seen.add((ent, y))
            out.append((name, ent, y, v * float(spec.get("scale") or 1)))
    return out, missed


# ----------------------------------------------------------------------------- your tables
def path(root: Path | None = None) -> Path:
    return (root / "user" if root else local.user_dir()) / "my_tables.json"


def cache_dir(root: Path | None = None) -> Path:
    """Pages fetched while you add a table (Add a page), kept a day for the preview."""
    return (root or local.home()) / "warehouse" / "_my_tables"


def saved_page(table_id: str, root: Path | None = None) -> Path:
    """The last good copy of a table's page (also where you can save it by hand)."""
    return (root or local.home()) / "manual" / SOURCE_ID / f"{table_id}.html"


def read(root: Path | None = None) -> list[dict]:
    try:
        data = json.loads(path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in data if isinstance(d, dict) and d.get("id")] if isinstance(data, list) else []


def write(items: list[dict], root: Path | None = None) -> None:
    p = path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def slug(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "table"
    if not base[0].isalpha():
        base = "t_" + base
    s, n = base, 2
    while s in taken:
        s, n = f"{base}_{n}", n + 1
    return s


def indicator_id(table_id: str) -> str:
    return f"my_{table_id}"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
