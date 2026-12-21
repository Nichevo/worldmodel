"""FRED (St. Louis Fed) downloads, shared by every connector that reads FRED series.

In December 2026 FRED began refusing the keyless fredgraph.csv downloads (HTTP 403 "Access Denied")
from programs. Its official API still answers, with a free key (FRED_API_KEY in .env or Settings,
from fredaccount.stlouisfed.org/apikeys). With the key the API is used and its answer is saved in the
fredgraph.csv layout (a date column, then one column per series, "." where there is no value), so
the connectors read the files as before. Without the key fredgraph.csv is still tried.

A series that can't be fetched keeps the file from the newest earlier download that has it
(fetch_or_keep), so one refused series doesn't drop its rows from the warehouse.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import shutil
import time
from pathlib import Path

from worldmodel_data.connectors.base import ConnectorError

log = logging.getLogger(__name__)

GRAPH = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={id}"
API = "https://api.stlouisfed.org/fred/series/observations?series_id={id}&api_key={key}&file_type=json"
KEY_PAGE = "https://fredaccount.stlouisfed.org/apikeys"
KEY_HELP = (f"FRED now refuses downloads without a key: add a free FRED_API_KEY ({KEY_PAGE}) to .env or "
            "Settings > Keys, then refresh again")
API_GAP = 0.6  # seconds between API calls: FRED allows about 120 a minute


KEY_NAMES = ("FRED_API_KEY", "FRED_KEY", "FREDAPIKEY")  # the first is the app's; the others as other apps name it


def key() -> str:
    return next((v for n in KEY_NAMES if (v := os.environ.get(n, "").strip())), "")


def as_csv(cols: dict[str, dict[str, str]]) -> str:
    """{series id: {date: value}} in the fredgraph.csv layout."""
    ids = list(cols)
    days = sorted({d for c in cols.values() for d in c})
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["observation_date", *ids])
    for d in days:
        w.writerow([d, *(cols[i].get(d, "") for i in ids)])
    return buf.getvalue()


def from_api(text: str, sid: str) -> dict[str, str]:
    """{date: value} from the API's JSON answer ("." where FRED has no value)."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ConnectorError(f"FRED API: {sid}: the answer was not JSON") from exc
    if "observations" not in data:
        raise ConnectorError(f"FRED API: {sid}: {data.get('error_message') or 'no observations'}")
    return {o["date"]: o.get("value", ".") for o in data["observations"] if o.get("date")}


def looks_like_figures(path: Path) -> bool:
    """A fredgraph.csv starts with a header line, then dated rows; a refusal is an HTML page."""
    try:
        head = path.read_text(encoding="utf-8-sig", errors="replace")[:4000]
    except OSError:
        return False
    lines = [ln for ln in head.splitlines() if ln.strip()]
    return bool(lines) and not lines[0].lstrip().startswith("<") and any(ln[:4].isdigit() for ln in lines[1:3])


def fetch(conn, ids: str | list[str], dest: Path, timeout: float | None = None) -> None:
    """One or more FRED series into dest (fredgraph.csv layout). `conn` is the connector (its get())."""
    ids = [ids] if isinstance(ids, str) else list(ids)
    k = key()
    if k:
        cols = {}
        for n, sid in enumerate(ids):
            if n:
                time.sleep(API_GAP)
            tmp = dest.with_name(f"{dest.name}.{sid}.json")
            try:
                conn.get(API.format(id=sid, key=k), tmp, cached=False, **({"timeout": timeout} if timeout else {}))
            except ConnectorError as exc:
                msg = str(exc).replace(k, "...")
                hint = " (check FRED_API_KEY)" if "HTTP 400" in msg or "HTTP 403" in msg else ""
                raise ConnectorError(f"FRED API: {sid}: {msg}{hint}") from None
            cols[sid] = from_api(tmp.read_text(encoding="utf-8"), sid)
            tmp.unlink(missing_ok=True)
        dest.write_text(as_csv(cols), encoding="utf-8")
        return
    try:
        conn.get(GRAPH.format(id=",".join(ids)), dest, **({"timeout": timeout} if timeout else {}))
    except ConnectorError as exc:
        if "403" in str(exc):
            raise ConnectorError(f"{exc}. {KEY_HELP}") from exc
        raise
    if not looks_like_figures(dest):
        dest.unlink(missing_ok=True)
        raise ConnectorError(f"FRED sent a page instead of figures for {','.join(ids)}. {KEY_HELP}")


def previous_copy(dest: Path) -> Path | None:
    """The same file in the newest earlier download of this source (raw/<source>/<release>/<time>/)."""
    here = dest.parent.resolve()
    root = dest.parent.parent.parent
    got = [p for p in root.glob(f"*/*/{dest.name}") if p.parent.resolve() != here and p.parent.parent.name != "_incoming"
           and looks_like_figures(p)]
    return max(got, key=lambda p: (p.parent.name, p.parent.parent.name)) if got else None


def fetch_or_keep(conn, ids: str | list[str], dest: Path, timeout: float | None = None) -> str | None:
    """fetch(); when it fails, keep the last good copy of the file. Returns None when fetched, or what
    went wrong (with "kept" when the old copy stands in). Raises when there is no old copy either."""
    try:
        fetch(conn, ids, dest, timeout)
        return None
    except ConnectorError as exc:
        old = previous_copy(dest)
        if not old:
            raise
        shutil.copy2(old, dest)
        log.warning("%s: kept the copy from %s (%s)", dest.name, old.parent.name, exc)
        return f"{exc} (kept the copy from {old.parent.name})"
