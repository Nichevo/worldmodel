"""OpenHistoricalMap's list of states over time (source ohm_states).

The history map draws OpenHistoricalMap's border lines straight from its vector tiles
(vtiles.openhistoricalmap.org), so nothing about the lines is stored here. What is stored is
the list of countries and empires behind them: one row per OpenHistoricalMap boundary relation
of admin level 1 (empires, unions) or 2 (countries, colonies, kingdoms), with its name, exact
start and end dates, Wikidata id, Wikipedia article and the events that began and ended it.
The app uses it for the coverage strip on the history year bar (how many states each border
source has in a year), for the click card on a border name (links), and to match a state to
Cliopatria's by Wikidata id.

One query to OpenHistoricalMap's own Overpass server asking for tags only (no shapes): about
14 MB of JSON, answered in a second or two, once a month. Data CC0 (public domain).

    https://wiki.openstreetmap.org/wiki/OpenHistoricalMap/Reuse
"""

from __future__ import annotations

import calendar
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS

log = logging.getLogger(__name__)

OVERPASS = "https://overpass-api.openhistoricalmap.org/api/interpreter"
QUERY = ('[out:json][timeout:170];'
         'relation["boundary"="administrative"]["admin_level"~"^[12]$"]["start_date"];'
         'out tags;')
FILE = "ohm_states.json"

_DATE = re.compile(r"^\s*(-?)(\d{1,4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?")


def dec_year(text: str | None, end: bool = False) -> float | None:
    """An OpenHistoricalMap date (YYYY, YYYY-MM or YYYY-MM-DD; negative years are astronomical,
    -0043 being 44 BC) as a decimal year, like the vector tiles' start_decdate/end_decdate. A date
    given only to the year or month covers all of it: as a start it is its first day, as an end
    its last. None when it cannot be read ("~1500", "before 1200"...)."""
    m = _DATE.match(text or "")
    if not m or (text or "").strip()[:1] in ("~", "c"):
        return None
    year = int(m.group(2)) * (-1 if m.group(1) else 1)
    month = int(m.group(3)) if m.group(3) else None
    day = int(m.group(4)) if m.group(4) else None
    if month is not None and not 1 <= month <= 12:
        return None
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    days_in_year = 366 if leap else 365
    if month is None:
        return year + (1 - 0.5 / days_in_year if end else 0.5 / days_in_year)
    mdays = calendar.monthrange(2000 if leap else 2001, month)[1]
    if day is None:
        day = mdays if end else 1
    if not 1 <= day <= mdays:
        return None
    before = sum(calendar.monthrange(2000 if leap else 2001, mo)[1] for mo in range(1, month))
    return year + (before + day - 0.5) / days_in_year


def state_rows(elements: list[dict]) -> list[tuple]:
    """(osm_id, name, name_en, admin_level, border_type, start_date, end_date, from_dec, to_dec,
    wikidata, wikipedia, start_event, end_event, end_note) for each relation with a readable start."""
    out = []
    for e in elements:
        t = e.get("tags") or {}
        try:
            osm_id, level = int(e["id"]), int(t.get("admin_level", ""))
        except (KeyError, TypeError, ValueError):
            continue
        frm = dec_year(t.get("start_date"))
        if frm is None or level not in (1, 2):
            continue
        name = (t.get("name:en") or t.get("name") or "").strip()
        if not name:
            continue
        to = dec_year(t.get("end_date"), end=True) if t.get("end_date") else None
        out.append((osm_id, (t.get("name") or name).strip(), name, level,
                    (t.get("border_type") or t.get("country") or "").strip() or None,
                    t.get("start_date"), t.get("end_date"), round(frm, 5), round(to, 5) if to is not None else None,
                    (t.get("wikidata") or "").strip() or None, (t.get("wikipedia") or "").strip() or None,
                    (t.get("start_event") or "").strip() or None, (t.get("end_event") or "").strip() or None,
                    (t.get("end_date:changes") or "").strip() or None))
    return out


class OHMStates(Connector):
    source_id = "ohm_states"
    switch = "ohm_states_fetch"
    fetch_every_days = 30
    stage_version = 1
    fetch_version = 1

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        url = f"{OVERPASS}?data={quote(QUERY)}"
        self.get(url, raw_dir / FILE, timeout=200)
        try:
            body = json.loads((raw_dir / FILE).read_text(encoding="utf-8"))
        except ValueError as exc:  # Overpass answers a busy or failed query with an HTML or text page
            raise ConnectorError(f"ohm_states: OpenHistoricalMap's query server did not send a list ({exc})") from exc
        if not body.get("elements"):
            raise ConnectorError(f"ohm_states: OpenHistoricalMap's query server sent no states ({body.get('remark', 'no remark')})")
        return OVERPASS

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        path = next((p for p in sorted(raw_dir.glob("*.json")) if p.name != "http_cache.json"), None)
        if path is None:
            raise ConnectorError(f"ohm_states: no saved list in {raw_dir}")
        rows = state_rows(json.loads(path.read_text(encoding="utf-8")).get("elements") or [])
        if not rows:
            raise ConnectorError(f"ohm_states: no states read from {path.name}")
        con.execute("CREATE TABLE ohm (osm_id BIGINT, name VARCHAR, name_en VARCHAR, admin_level INTEGER, border_type VARCHAR, "
                    "start_date VARCHAR, end_date VARCHAR, from_dec DOUBLE, to_dec DOUBLE, wikidata VARCHAR, wikipedia VARCHAR, "
                    "start_event VARCHAR, end_event VARCHAR, end_note VARCHAR)")
        con.executemany(f"INSERT INTO ohm VALUES ({', '.join('?' * 14)})", rows)
        log.info("ohm_states: %s states and empires (%s with a Wikidata id)", len(rows), sum(1 for r in rows if r[9]))
        self.history_queries = {"ohm_states": "SELECT * FROM ohm"}
        return EMPTY_OBSERVATIONS
