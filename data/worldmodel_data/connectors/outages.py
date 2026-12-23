"""Internet outages and shutdowns, as dated events on each country (kind "outage").

ioda
    IODA (Internet Outage Detection and Analysis, Georgia Tech): outages it detects for
    every country from several signals (BGP routes, active probing, background traffic). Read
    through its open API, a month at a time from the year in Settings (ioda_from_year);
    months already complete are kept. Most of what it lists is noise: only the outages that
    worldmodel_contract.outages finds real are kept, one event each.
cloudflare_radar
    Cloudflare Radar's outage centre: outages its staff have checked, with a cause
    (government order, cable cut, power, weather, war ...) and scope. Needs a free Cloudflare
    API token with Radar read access (CLOUDFLARE_API_TOKEN). Read a year at a time.
keepiton
    Access Now's #KeepItOn shutdown tracker: government-ordered shutdowns since 2016, one row
    each with dates, type and stated reason. Saved by hand (get.bat opens the page); a CSV
    or Excel export is read, whatever its exact column names.

Each outage is an event (kind outage, subkind its cause where known); an IODA outage's size is its hours.
Yearly series by country: internet_outage_hours (IODA) and internet_shutdowns (KeepItOn).
"""

from __future__ import annotations

import csv
import io
import json
import logging
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import httpx

from worldmodel_contract import outages
from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.cities import country_by_name
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS, stage_events
from worldmodel_data.connectors.tabular import Rows, entity_for, indicator, num, xlsx_rows

log = logging.getLogger(__name__)

IODA_URL = "https://api.ioda.inetintel.cc.gatech.edu/v2/outages/events"
CLOUDFLARE = "https://api.cloudflare.com/client/v4/radar/annotations/outages"


def _settings() -> dict:
    try:
        from worldmodel_contract.local import load_settings
        from worldmodel_data.config import paths
        return load_settings(paths().home)
    except Exception:  # noqa: BLE001 - settings unreadable: defaults
        return {}


def _iso2(code) -> str | None:
    c = str(code or "").strip().upper()
    return entity_for("iso2", c) if len(c) == 2 else None


def _months(first_year: int, today: date) -> list[date]:
    out, d = [], date(first_year, 1, 1)
    while d <= today:
        out.append(d)
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


# ----------------------------------------------------------------------------- IODA
def ioda_events(records: list[dict]) -> tuple[list[tuple], Rows]:
    """An event for each real outage (worldmodel_contract.outages) and the hours a year of them. In a year
    read whole, a country IODA lists but that had no real outage counts 0 hours."""
    rows, hours, months, watched = [], defaultdict(float), defaultdict(set), set()
    entity: dict[str, str | None] = {}

    def ent_of(code: str, name) -> str | None:
        if code not in entity:
            entity[code] = _iso2(code) or country_by_name(name)
        return entity[code]

    for r in records:
        code, start = outages.code(r), num(r.get("start"))
        if code and start is not None and ent_of(code, r.get("location_name")):
            s = datetime.fromtimestamp(start, timezone.utc)
            months[s.year].add(s.month)
            watched.add(entity[code])
    for o in outages.real(records):
        ent = ent_of(o.code, o.name)
        if not ent:
            continue
        s, e = datetime.fromtimestamp(o.start, timezone.utc), datetime.fromtimestamp(o.end, timezone.utc)
        hours[(ent, s.year)] += o.hours
        long = outages.length(o.hours)
        rows.append((ent, f"ioda:{ent}:{o.start}", "outage", "detected", f"Internet outage ({long})", s.date(),
                     e.date() if e.date() != s.date() else None, "day", round(o.hours, 1), "hours", None, None, None,
                     o.name, f"https://ioda.inetintel.cc.gatech.edu/country/{o.code}?from={o.start - 86400}&until={o.end + 86400}",
                     f"Up to {o.lost:.0f}% of the country's internet signal was lost, for about {long} (IODA, from internet "
                     "routing, probing and background traffic)."))
    obs = Rows()
    this = date.today().year
    for year in sorted(months):
        if year < this:
            for ent in sorted(watched):
                if (ent, year) in hours or len(months[year]) == 12:
                    obs.add("iso3", ent, "internet_outage_hours", year, round(hours.get((ent, year), 0.0), 1))
    return rows, obs


class IODA(Connector):
    source_id = "ioda"
    alongside = True  # its own site, one request per country
    switch = "outages_fetch"
    fetch_every_days = 2
    keeps_files = True
    pause_seconds = 1.0
    stage_version = 2  # 2: only real outages (worldmodel_contract.outages), sized in hours

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    # IODA's server often times out (HTTP 504) or fails (500) on a whole month of every country's
    # outages, and in a bad spell on half months too. A window that fails is asked again in two
    # halves, down to MIN_DAYS, and a window that small gets one more try after RETRY_PAUSE. A
    # month is saved only when all of it was read; one left out is asked again next refresh.
    # Months go newest first, and after GIVE_UP_AFTER months in a row fail outright the rest wait
    # for the next refresh, so a day when IODA is down costs a few dozen requests, not hundreds.
    MIN_DAYS = 2
    RETRY_PAUSE = 10.0
    GIVE_UP_AFTER = 2

    def _ask(self, a: date, b: date, part: Path) -> list:
        time.sleep(self.pause_seconds)
        try:
            self.get(f"{IODA_URL}?entityType=country&from={_ts(a)}&until={_ts(b)}&limit=5000", part, cached=False)
        except (httpx.HTTPError, OSError) as exc:
            # IODA also drops the connection part way through the TLS handshake on a busy day
            # ("[SSL: UNEXPECTED_EOF_WHILE_READING]"); that is treated like a 504: split and try again.
            raise ConnectorError(f"IODA dropped the connection ({exc.__class__.__name__}: {exc})") from exc
        d = json.loads(part.read_text(encoding="utf-8"))
        part.unlink()
        return (d.get("data") or []) if isinstance(d, dict) else d

    def _window(self, a: date, b: date, part: Path) -> list:
        """IODA's outages from a to b, splitting the window while IODA fails on it."""
        try:
            return self._ask(a, b, part)
        except (ConnectorError, ValueError):
            if (b - a).days <= self.MIN_DAYS:
                time.sleep(self.RETRY_PAUSE)
                return self._ask(a, b, part)  # raises if IODA still fails
        mid = a + timedelta(days=(b - a).days // 2)
        return self._window(a, mid, part) + self._window(mid, b, part)

    def download(self, raw_dir: Path, release: str) -> str:
        today = date.today()
        last = self.last_vintage_dir(raw_dir)
        have = {p.name for p in last.iterdir()} if last else set()
        recent = date(today.year, today.month, 1) - timedelta(days=40)
        n, read, failed, in_a_row, last_err = 0, 0, [], 0, None
        months = [m for m in _months(int(_settings().get("ioda_from_year", 2022)), today)
                  if not (f"ioda_{m:%Y-%m}.json" in have and m < recent)]
        for i, m in enumerate(reversed(months)):  # newest first
            if in_a_row >= self.GIVE_UP_AFTER:
                left = [f"{x:%Y-%m}" for x in list(reversed(months))[i:]]
                failed += left
                log.warning("ioda: IODA is not answering; %d older month(s) wait for the next refresh", len(left))
                break
            name = f"ioda_{m:%Y-%m}.json"
            end = min(date(m.year + (m.month == 12), m.month % 12 + 1, 1), today + timedelta(days=1))
            part = raw_dir / f"{name}.part"
            n += 1
            try:
                got = self._window(m, end, part)
            except (ConnectorError, ValueError) as exc:  # left out this time; asked again at the next refresh
                last_err = exc
                in_a_row += 1
                failed.append(f"{m:%Y-%m}")
                part.unlink(missing_ok=True)
                log.warning("ioda: %s skipped (%s)", f"{m:%Y-%m}", exc)
                continue
            (raw_dir / name).write_text(json.dumps({"data": got}), encoding="utf-8")
            read += 1
            in_a_row = 0
        if n and not read:
            raise ConnectorError(f"ioda: no month could be read; IODA's server is failing ({last_err})")
        if failed:
            log.warning("ioda: %d month(s) not read this time: %s", len(failed), ", ".join(sorted(failed)))
        return IODA_URL

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        recs = []
        for f in sorted(raw_dir.glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            recs += d.get("data") or [] if isinstance(d, dict) else d
        if not recs:
            raise ConnectorError(f"ioda: no outages read from {raw_dir}")
        rows, obs = ioda_events(recs)
        log.info("ioda: %d of the %d dips listed are outages of a whole country", len(rows), len(recs))
        self.events_query = stage_events(con, self.source_id, vintage, rows, set())
        self.listed_indicators = [indicator(
            "internet_outage_hours", "Internet outages, hours",
            "Hours a year of country-wide internet outages detected by IODA (Georgia Tech), from routing, probing and "
            "background traffic: at least an hour long, with a tenth or more of the country's signal lost. Faults of IODA's "
            "own sensors, which hit many countries in the same minute, are left out; overlapping dips count once.", "hours",
            "internet", self.source_id, "ioda:hours", decimals=0, aggregation={"method": "sum"})]
        return obs.stage(con, self.source_id, vintage) if len(obs) else EMPTY_OBSERVATIONS


def _ts(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


# ----------------------------------------------------------------------------- Cloudflare Radar
CAUSES = {"government_directed": "government order", "cable_cut": "cable cut", "power_outage": "power cut",
          "weather": "weather", "military_action": "war", "technical_problem": "technical fault", "maintenance": "maintenance",
          "earthquake": "earthquake", "fire": "fire"}


def cloudflare_events(annotations: list[dict]) -> list[tuple]:
    rows = []
    for a in annotations:
        s = _date(a.get("startDate"))
        if not s:
            continue
        e = _date(a.get("endDate"))
        cause_raw = ((a.get("outage") or {}).get("outageCause") or "").lower()
        cause = CAUSES.get(cause_raw, cause_raw.replace("_", " ") or "unknown")
        kind = ((a.get("outage") or {}).get("outageType") or "").lower()
        codes = [d.get("code") for d in a.get("locationsDetails") or []] or list(a.get("locations") or [])
        for code in codes:
            ent = _iso2(code)
            if not ent:
                continue
            rows.append((ent, f"cfr:{a.get('id')}:{ent}", "outage", cause, f"Internet outage: {cause}", s,
                         e if e and e != s else None, "day", None, None, None, None, None, a.get("scope") or None,
                         a.get("linkedUrl") or "https://radar.cloudflare.com/outage-center",
                         " ".join(x for x in ((a.get("description") or "").strip(), f"({kind} outage)" if kind else "") if x)))
    return rows


def _date(v) -> date | None:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).date() if v else None
    except ValueError:
        return None


class CloudflareRadar(Connector):
    source_id = "cloudflare_radar"
    switch = "outages_fetch"
    needs_env = ("CLOUDFLARE_API_TOKEN",)
    fetch_every_days = 2
    keeps_files = True

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        head = {"Authorization": f"Bearer {self.env('CLOUDFLARE_API_TOKEN')}"}
        this = date.today().year
        last = self.last_vintage_dir(raw_dir)
        have = {p.name for p in last.iterdir()} if last else set()
        for year in range(int(_settings().get("ioda_from_year", 2022)), this + 1):
            name = f"cloudflare_{year}.json"
            if name in have and year < this:
                continue
            self.get(f"{CLOUDFLARE}?dateStart={year}-01-01T00:00:00Z&dateEnd={year}-12-31T23:59:59Z&limit=1000&format=json",
                     raw_dir / name, headers=head, cached=False)
        return CLOUDFLARE

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        ann = []
        for f in sorted(raw_dir.glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            ann += ((d.get("result") or {}).get("annotations") or []) if isinstance(d, dict) else d
        rows = cloudflare_events(ann)
        if not rows:
            raise ConnectorError(f"cloudflare_radar: no outages read from {raw_dir}")
        self.events_query = stage_events(con, self.source_id, vintage, rows, set())
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- KeepItOn
def _table(path: Path) -> list[list]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        return xlsx_rows(path)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return list(csv.reader(io.StringIO(text)))


def _pick(cells: list[str], *words: str) -> int | None:
    for w in words:
        for j, c in enumerate(cells):
            if w in c:
                return j
    return None


def _any_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d %B %Y", "%B %d, %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).date()
        except ValueError:
            continue
    return None


def keepiton_events(table: list[list]) -> list[tuple]:
    head = None
    for i, row in enumerate(table[:15]):
        cells = [str(c or "").strip().lower() for c in row]
        if _pick(cells, "country") is not None and _pick(cells, "start") is not None:
            head = i, cells
            break
    if not head:
        return []
    i, cells = head
    c_country, c_start = _pick(cells, "country"), _pick(cells, "start")
    c_end = _pick(cells, "end date", "end")
    c_type = _pick(cells, "shutdown type", "type")
    c_why = _pick(cells, "actual cause", "official justification", "justification", "cause", "reason")
    c_area = _pick(cells, "area name", "geographic", "area", "region")
    c_link = _pick(cells, "link", "source", "url")
    rows = []
    for n, row in enumerate(table[i + 1:]):
        def cell(j):
            return row[j] if j is not None and j < len(row) else None
        ent = country_by_name(str(cell(c_country) or "").strip())
        s = _any_date(cell(c_start))
        if not ent or not s:
            continue
        e = _any_date(cell(c_end))
        kind = str(cell(c_type) or "").strip()
        why = str(cell(c_why) or "").strip()
        rows.append((ent, f"keepiton:{ent}:{s.isoformat()}:{n}", "outage", "government order",
                     f"Internet shutdown ordered{': ' + kind.lower() if kind else ''}", s, e if e and e != s else None, "day",
                     None, None, None, None, None, str(cell(c_area) or "").strip() or None,
                     str(cell(c_link) or "").strip() if str(cell(c_link) or "").startswith("http") else
                     "https://www.accessnow.org/keepiton/", why[:400] or None))
    return rows


class KeepItOn(Connector):
    source_id = "keepiton"
    manual = True

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError("keepiton: saved by hand (get.bat opens Access Now's #KeepItOn page)")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows = []
        for f in sorted(raw_dir.iterdir()):
            if f.suffix.lower() in (".csv", ".xlsx", ".xlsm"):
                rows += keepiton_events(_table(f))
        if not rows:
            raise ConnectorError(f"keepiton: no shutdowns read from {raw_dir}; is it the #KeepItOn data export?")
        self.events_query = stage_events(con, self.source_id, vintage, rows, set())
        per = defaultdict(int)
        for r in rows:
            per[(r[0], r[5].year)] += 1
        obs = Rows()
        for (ent, year), n in per.items():
            obs.add("iso3", ent, "internet_shutdowns", year, n)
        self.listed_indicators = [indicator(
            "internet_shutdowns", "Internet shutdowns ordered by government",
            "Shutdowns of the internet or of mobile data or social media ordered by a government, as counted by Access "
            "Now's #KeepItOn coalition.", "shutdowns", "internet", self.source_id, "keepiton:count", decimals=0,
            aggregation={"method": "sum"})]
        return obs.stage(con, self.source_id, vintage)
