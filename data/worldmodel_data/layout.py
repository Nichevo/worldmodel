"""What a download looks like (files, sheets, columns, unit codes), compared with the one before it.

A reader that needs a column stops when it is gone. This catches the rest: a renamed column that empties
one figure, a unit that turns from thousands into ones. `review` runs on every new vintage:

  * columns, sheets or files gone or renamed: listed on Data status;
  * the same, and a figure lost more than half its rows: held back;
  * old values all moved by one factor (same country, same date): held back, unless the figure is an
    index or in constant prices, which are rebased now and then;
  * unit codes changed and no old values left to compare with: held back.

A held-back vintage is stored with `held` in its manifest, which the build and the next comparison skip
(VintageStore.manifests), so the app goes on with the copy it had until the person lets it through.
The shape is kept beside each vintage as layout.json; older vintages get theirs from their raw files.
"""

from __future__ import annotations

import csv
import difflib
import gzip
import io
import json
import logging
import re
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from worldmodel_contract import local, source_changes

log = logging.getLogger(__name__)

HEAD = 256 * 1024            # bytes read for a text file's heading
UNITS_READ = 8 * 1024 * 1024  # ... and for its unit codes
BIG = 25 * 1024 * 1024       # workbooks and JSON bigger than this are listed by name only
MAX_FILES = 60               # kinds of file (names with their digits ignored) looked into per download
MAX_CODES = 60
MIN_ROWS = 20                # a figure needs this many rows to be judged
LOST = 0.5                   # share of its rows a figure must lose, together with a missing column
FACTOR = 1.5                 # old values moved by more than this ...
SAME = 0.02                  # ... all by one factor, within this
SAME_SHARE = 0.8             # ... in this share of the rows
UNIT_COLUMN = re.compile(r"unit|multiplier|magnitude|scale", re.IGNORECASE)
OWN_FILES = {"http_cache.json", "progress.json", "fetched.json"}  # written by the app, not the source
TEXT = {".csv", ".tsv", ".txt", ".tab"}


def _name(text) -> str:
    """Digits ignored, so next year's column or file is the same one."""
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", str(text)).strip())[:80]


def _heading(rows: list[list]) -> list[str]:
    """The heading among a table's first rows: the first one as wide as most rows are."""
    rows = [[("" if c is None else str(c)).strip() for c in r] for r in rows]
    widths = [sum(bool(c) for c in r) for r in rows]
    if not widths or max(widths) < 2:
        return []
    usual = Counter(w for w in widths if w >= 2).most_common(1)[0][0]
    row = next(r for r, w in zip(rows, widths) if w >= usual)
    cells = [c for c in row if c]
    if sum(bool(re.fullmatch(r"-?[\d.,]+(e[+-]?\d+)?", c, re.IGNORECASE)) for c in cells) > len(cells) / 2 and \
            not all(re.fullmatch(r"(1[5-9]|20)\d\d", c) for c in cells[1:]):
        return []  # figures, not names: a table without a heading
    return list(dict.fromkeys(_name(c) for c in cells))


def _text(fh, size: int) -> dict:
    raw = fh.read(min(size, UNITS_READ) if size else UNITS_READ)
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else enc)
            break
        except UnicodeDecodeError as exc:
            if enc == "utf-8-sig" and exc.start > len(raw) - 4:  # cut in the middle of a letter
                text = raw[:exc.start].decode(enc)
                break
    head = text[:HEAD].splitlines()[:40]
    if head and head[0].lstrip()[:1] in ("<", "{", "["):
        return {}
    delim = max(",;\t|", key=lambda d: sum(ln.count(d) for ln in head))
    try:
        cols = _heading(list(csv.reader(head, delimiter=delim)))
    except csv.Error:
        return {}
    out: dict = {"columns": cols}
    if any(UNIT_COLUMN.search(c) for c in cols):
        units: dict[str, set] = {}
        at = None
        try:
            for r in csv.reader(io.StringIO(text), delimiter=delim):
                if at is None:
                    if list(dict.fromkeys(_name(c) for c in r if c.strip())) == cols:
                        at = {i: _name(c) for i, c in enumerate(r) if UNIT_COLUMN.search(c)}
                    continue
                for i, c in at.items():
                    if i < len(r) and r[i].strip():
                        units.setdefault(c, set()).add(r[i].strip()[:40])
        except csv.Error:
            pass
        out["units"] = {c: sorted(v) for c, v in units.items() if len(v) <= MAX_CODES}
    return out


def _book(data) -> dict:
    import openpyxl

    wb = openpyxl.load_workbook(data, read_only=True, data_only=True)
    try:
        sheets = {}
        for ws in wb.worksheets[:20]:
            rows = [list(r) for r in ws.iter_rows(max_row=30, max_col=200, values_only=True)]
            key = _name(ws.title)
            sheets[key] = sorted(set(sheets.get(key, [])) | set(_heading(rows)))
        return {"sheets": sheets}
    finally:
        wb.close()


def _json_keys(v, at: str = "", deep: int = 0, out: set | None = None) -> set:
    out = set() if out is None else out
    if deep > 4 or len(out) > 400:
        return out
    if isinstance(v, dict):
        for k, x in list(v.items())[:200]:
            name = f"{at}.{_name(k)}" if at else _name(k)
            out.add(name)
            _json_keys(x, name, deep + 1, out)
    elif isinstance(v, list):
        # Only what at least half of the records carry: an optional field (a map feature's tags) comes and goes.
        seen = [_json_keys(x, at, deep + 1) for x in v[:30] if isinstance(x, (dict, list))]
        n = Counter(k for s in seen for k in s)
        out.update(k for k, c in n.items() if c * 2 >= len(seen))
    return out


def _file(name: str, size: int, opener) -> dict:
    """One file's shape. `opener()` gives a readable binary file."""
    ext = Path(name).suffix.lower()
    if ext in TEXT:
        with opener() as fh:
            return _text(fh, size)
    if ext in (".xlsx", ".xlsm") and size <= BIG:
        with opener() as fh:
            return _book(io.BytesIO(fh.read()))
    if ext in (".json", ".geojson") and size <= BIG:
        with opener() as fh:
            return {"columns": sorted(_json_keys(json.loads(fh.read())))}
    return {}


def shape(raw_dir: Path) -> dict:
    """{"files": {name with # for digits: {"columns": [...], "sheets": {...}, "units": {...}}}}"""
    out: dict[str, dict] = {}

    def put(name: str, size: int, opener) -> None:
        key = _name(name)
        if key in out or len(out) >= MAX_FILES:
            return
        try:
            out[key] = _file(name, size, opener)
        except Exception as exc:  # noqa: BLE001 - a file this cannot open is only listed by name
            log.debug("layout: %s not read (%s)", name, exc)
            out[key] = {}

    # Newest name first, so of many files of one kind (a year each) the same end is read every time.
    for f in sorted((p for p in Path(raw_dir).iterdir() if p.is_file()), key=lambda p: p.name, reverse=True):
        ext = f.suffix.lower()
        if f.name in OWN_FILES:
            continue
        if ext == ".zip":
            try:
                with zipfile.ZipFile(f) as z:
                    for m in sorted(z.infolist(), key=lambda m: m.filename, reverse=True)[:200]:
                        if not m.is_dir():
                            put(f"{f.name}/{m.filename}", m.file_size, lambda m=m: z.open(m))
            except (zipfile.BadZipFile, OSError):
                put(f.name, 0, lambda f=f: f.open("rb"))
        elif ext == ".gz":
            put(f.name[:-3], 0, lambda f=f: gzip.open(f, "rb"))
        elif ext == ".parquet":
            try:
                got = duckdb.sql(f"DESCRIBE SELECT * FROM read_parquet({_sql(f)})").fetchall()
                out.setdefault(_name(f.name), {"columns": [_name(r[0]) for r in got]})
            except duckdb.Error:
                out.setdefault(_name(f.name), {})
        else:
            put(f.name, f.stat().st_size, lambda f=f: f.open("rb"))
    return {"files": out}


def _sql(p: Path) -> str:
    return "'" + p.as_posix().replace("'", "''") + "'"


def _pairs(gone: list[str], new: list[str]) -> dict[str, str]:
    """Likely renames: a name that went, and a new one spelled much the same."""
    out, left = {}, list(new)
    for g in gone:
        near = difflib.get_close_matches(g.lower(), [n.lower() for n in left], n=1, cutoff=0.6)
        if near:
            hit = next(n for n in left if n.lower() == near[0])
            out[g] = hit
            left.remove(hit)
    return out


def compare(old: dict, new: dict) -> dict:
    """What went, came and was renamed between two shapes, in words: {gone, added, units}."""
    a, b = old.get("files") or {}, new.get("files") or {}
    gone: list[str] = []
    added: list[str] = []
    units: list[str] = []

    def names(where: str, was, now, what: str) -> None:
        went, came = [x for x in was if x not in now], [x for x in now if x not in was]
        pairs = _pairs(went, came)
        for g in went:
            gone.append(f"{what} {g!r} is gone{where}" + (f", perhaps now {pairs[g]!r}" if g in pairs else ""))
        added.extend(f"{what} {c!r} is new{where}" for c in came if c not in pairs.values())

    if len(a) < MAX_FILES and len(b) < MAX_FILES:
        names("", a, b, "file")
    for f in a.keys() & b.keys():
        x, y = a[f], b[f]
        if x.get("columns") and y.get("columns"):
            names(f" in {f}", x["columns"], y["columns"], "column")
        if x.get("sheets") and y.get("sheets"):
            names(f" in {f}", x["sheets"], y["sheets"], "sheet")
            for s in x["sheets"].keys() & y["sheets"].keys():
                if x["sheets"][s] and y["sheets"][s]:
                    names(f" in sheet {s} of {f}", x["sheets"][s], y["sheets"][s], "column")
        for c in (x.get("units") or {}).keys() & (y.get("units") or {}).keys():
            was, now = x["units"][c], y["units"][c]
            went, came = sorted(set(was) - set(now)), sorted(set(now) - set(was))
            if went and came:
                units.append(f"{c} in {f}: {', '.join(went[:5])} is gone and {', '.join(came[:5])} is new")
    return {"gone": sorted(gone), "added": sorted(added), "units": sorted(units)}


def values_moved(old: Path, new: Path) -> tuple[list[dict], list[dict], list[str]]:
    """(figures whose old values all moved by one factor, figures that lost rows, figures with nothing left
    to compare) between two staged observations files."""
    con = duckdb.connect()
    try:
        con.execute("SET memory_limit = '4GB'")
        k = "indicator_id, scheme, source_code, period_start, freq, breakdown, variant"
        read = "SELECT {k}, value FROM read_parquet({f}) WHERE status = 'E'"
        before = dict(con.execute(f"SELECT indicator_id, count(*) FROM read_parquet({_sql(old)}) GROUP BY 1").fetchall())
        now = dict(con.execute(f"SELECT indicator_id, count(*) FROM read_parquet({_sql(new)}) GROUP BY 1").fetchall())
        got = con.execute(f"""
            WITH r AS (SELECT a.indicator_id, b.value / a.value AS x
                       FROM ({read.format(k=k, f=_sql(old))}) a JOIN ({read.format(k=k, f=_sql(new))}) b USING ({k})
                       WHERE a.value <> 0 AND b.value <> 0),
            m AS (SELECT indicator_id, median(x) AS mid, count(*) AS n FROM r GROUP BY 1)
            SELECT m.indicator_id, any_value(m.mid), any_value(m.n),
                avg(CASE WHEN abs(r.x / m.mid - 1) <= {SAME} THEN 1 ELSE 0 END)
            FROM r JOIN m USING (indicator_id) GROUP BY 1""").fetchall()
    finally:
        con.close()
    jumps = [{"indicator_id": i, "factor": mid, "rows": n} for i, mid, n, same in sorted(got)
             if n >= MIN_ROWS and same >= SAME_SHARE and not 1 / FACTOR < mid < FACTOR]
    lost = [{"indicator_id": i, "before": n, "now": now.get(i, 0)} for i, n in sorted(before.items())
            if n >= MIN_ROWS and now.get(i, 0) < n * (1 - LOST)]
    shared = {i for i, _m, n, _s in got if n >= 8}
    alone = sorted(i for i, n in before.items() if n >= MIN_ROWS and i in now and i not in shared)
    return jumps, lost, alone


def _units_of(store, manifest) -> dict[str, str]:
    from worldmodel_contract import catalogue

    out = {i.id: i.unit for i in catalogue.indicators().values()}
    try:
        out.update({i["id"]: i.get("unit") or "" for i in json.loads(
            (store.vintage_dir(manifest.source_id, manifest.vintage) / "indicators.json").read_text(encoding="utf-8"))})
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return out


def _shape_of(store, manifest) -> dict | None:
    f = store.vintage_dir(manifest.source_id, manifest.vintage) / "layout.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    raw = store.paths.home / manifest.raw_dir
    if not raw.is_dir():
        return None
    got = shape(raw)
    local.save_json(f, got)
    return got


def factor_words(x: float) -> str:
    return f"{x:,.4g} times larger" if x >= 1 else f"{1 / x:,.4g} times smaller" if x > 0 else f"multiplied by {x:,.4g}"


def review(store, manifest, connector=None) -> dict | None:
    """Compare a newly staged vintage with the newest good one before it, note what changed for the app and
    hold the vintage back when its figures look wrong. Returns what was noted, or None."""
    settings = local.load_settings(store.paths.home)
    if not settings.get("layout_check", True) or getattr(connector, "latest_only", False):
        return None  # your own tables: changing them is your choice
    earlier = [m for m in store.manifests(manifest.source_id)
               if m.vintage != manifest.vintage and m.retrieved_at <= manifest.retrieved_at]
    now = _shape_of(store, manifest)
    if not earlier or now is None:
        return None
    last = earlier[-1]
    was = _shape_of(store, last)
    # Files the code itself chose to fetch differently, or read differently, are no change of the source's.
    diff = compare(was, now) if was and last.fetch_version == manifest.fetch_version else {"gone": [], "added": [], "units": []}
    jumps, lost, alone = [], [], []
    old_rows = store.vintage_dir(last.source_id, last.vintage) / "observations.parquet"
    new_rows = store.vintage_dir(manifest.source_id, manifest.vintage) / "observations.parquet"
    if last.stage_version == manifest.stage_version and last.fetch_version == manifest.fetch_version \
            and last.row_count and manifest.row_count and old_rows.exists() and new_rows.exists():
        jumps, lost, alone = values_moved(old_rows, new_rows)
    units = _units_of(store, manifest) if jumps else {}
    rebased = [j for j in jumps if source_changes.looks_like_index(units.get(j["indicator_id"]))]
    jumps = [j for j in jumps if j not in rebased]

    why = [f"{j['indicator_id']}: {j['rows']:,} old values are now {factor_words(j['factor'])}" for j in jumps]
    if diff["gone"]:
        why += [f"{x['indicator_id']}: {x['now']:,} rows, {x['before']:,} before" for x in lost]
    if diff["units"] and alone:
        why += [f"unit codes changed ({u})" for u in diff["units"]] + [
            f"{i}: no old value left to compare with" for i in alone[:10]]
    hold = bool(why) and bool(settings.get("layout_hold", True))
    if not (why or rebased or diff["gone"] or diff["units"]):
        source_changes.record_change(manifest.source_id, None, store.paths.home)
        return None
    entry = {"vintage": manifest.vintage, "against": last.vintage, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "held": hold, "why": why[:40], "why_n": len(why), "gone": diff["gone"][:40], "added": diff["added"][:40],
             "units": diff["units"][:20],
             "rebased": [f"{j['indicator_id']}: old values are now {factor_words(j['factor'])}" for j in rebased][:20]}
    if hold:
        manifest.held = {"at": entry["at"], "why": why[:5]}
        manifest.write(store.vintage_dir(manifest.source_id, manifest.vintage) / "manifest.json")
    source_changes.record_change(manifest.source_id, entry, store.paths.home)
    return entry
