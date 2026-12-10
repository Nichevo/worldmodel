"""Weather at ports, a day at a time since 2019, so slow weeks can be set beside the weather.

* port_weather: Open-Meteo's history API (ERA5 reanalysis, no key) for each port's highest wind
  gust and its rain a day, and its marine archive for the highest wave height. Ports are IMF
  PortWatch's (their places come from portwatch's own saved ports list): your key countries'
  busiest ports first (up to 15 each), then the world's busiest, up to Settings ›
  port_weather_ports. Each port's past years are fetched once and kept (keeps_files); the last
  two months are fetched again each time. Open-Meteo counts a long span as several calls, so a
  refresh asks for at most ASK_BUDGET of them and fills the rest over the next days, newest
  years first. A refusal (HTTP 429) stops the run quietly; what was read is kept.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import httpx

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS

log = logging.getLogger(__name__)

WEATHER = "https://archive-api.open-meteo.com/v1/archive"
MARINE = "https://marine-api.open-meteo.com/v1/marine"
FIRST_YEAR = 2019
PER_KEY_COUNTRY = 15
ASK_BUDGET = 3000   # Open-Meteo's weighted calls a refresh may use (its free limit is 10,000 a day)
GAP = 0.4
RECENT_EVERY = 6.5 * 86400  # this year's latest part is fetched again after this many seconds


def _settings() -> dict:
    try:
        from worldmodel_contract.local import load_settings
        from worldmodel_data.config import paths
        return load_settings(paths().home)
    except Exception:  # noqa: BLE001 - settings unreadable: defaults
        return {}


def weight(start: date, end: date) -> float:
    """How many calls Open-Meteo counts for a span: one for each two weeks begun."""
    return max(1.0, ((end - start).days + 1) / 14.0)


def pick_ports(ports: list[dict], key_countries: list[str], n: int) -> list[dict]:
    """The ports to follow: each key country's busiest (up to 15), then the world's busiest, n in all.
    ports: dicts with id, name, iso3, lat, lon, calls."""
    ok = [p for p in ports if p.get("id") and p.get("lat") is not None and p.get("lon") is not None]
    ok.sort(key=lambda p: -(p.get("calls") or 0))
    out, seen = [], set()
    for cc in key_countries:
        for p in [p for p in ok if p.get("iso3") == cc][:PER_KEY_COUNTRY]:
            if p["id"] not in seen:
                out.append(p)
                seen.add(p["id"])
    for p in ok:
        if len(out) >= n:
            break
        if p["id"] not in seen:
            out.append(p)
            seen.add(p["id"])
    return out[:n] if n > 0 else out


def portwatch_ports() -> list[dict]:
    """The ports in portwatch's newest saved ports list (raw ports_db pages)."""
    try:
        from worldmodel_data.config import paths
        root = paths().raw / "portwatch"
    except Exception:  # noqa: BLE001
        return []
    found = sorted(root.glob("*/*/ports_db_000.json"), key=lambda p: (p.parent.name, p.parent.parent.name))
    if not found:
        return []
    out = []
    for page in sorted(found[-1].parent.glob("ports_db_*.json")):
        try:
            body = json.loads(page.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for f in body.get("features") or []:
            a = f.get("attributes") or f.get("properties") or {}
            out.append({"id": a.get("portid"), "name": a.get("portname"), "iso3": (a.get("ISO3") or "").upper(),
                        "lat": a.get("lat"), "lon": a.get("lon"), "calls": a.get("vessel_count_total") or 0})
    return out


def spans(today: date) -> list[tuple[str, date, date, bool]]:
    """(label, start, end, settled) for every part a port's weather is kept in: each past year,
    each quarter of this year that ended more than 45 days ago, and the rest of this year
    ("recent"). Settled parts are never fetched again; "recent" is fetched again once a week.
    The history lags a few days, so the last part ends five days ago. Newest first."""
    last = today - timedelta(days=5)
    out = [(str(y), date(y, 1, 1), date(y, 12, 31), True) for y in range(FIRST_YEAR, last.year)]
    start = date(last.year, 1, 1)
    for q in range(4):
        a = date(last.year, 3 * q + 1, 1)
        b = (date(last.year, 3 * q + 4, 1) if q < 3 else date(last.year + 1, 1, 1)) - timedelta(days=1)
        if b <= last - timedelta(days=45):
            out.append((f"{last.year}-q{q + 1}", a, b, True))
            start = b + timedelta(days=1)
    out.append((f"{last.year}-recent", start, last, False))
    out.reverse()
    return out


def daily_rows(pid: str, weather: dict | None, marine: dict | None) -> dict[str, list]:
    """day -> [gust_kmh, rain_mm, wave_m] from one part's answers."""
    rows: dict[str, list] = {}
    d = (weather or {}).get("daily") or {}
    for i, day in enumerate(d.get("time") or []):
        g = (d.get("wind_gusts_10m_max") or [None])[i] if i < len(d.get("wind_gusts_10m_max") or []) else None
        r = (d.get("precipitation_sum") or [None])[i] if i < len(d.get("precipitation_sum") or []) else None
        rows[day] = [g, r, None]
    m = (marine or {}).get("daily") or {}
    waves = m.get("wave_height_max") or []
    for i, day in enumerate(m.get("time") or []):
        if i < len(waves) and waves[i] is not None:
            rows.setdefault(day, [None, None, None])[2] = waves[i]
    return rows


class PortWeather(Connector):
    source_id = "port_weather"
    alongside = "open-meteo"  # Open-Meteo, one request per port
    switch = "port_weather_fetch"
    keeps_files = True
    fetch_every_days = 1
    stage_version = 1
    fetch_version = 1

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def _have(self, raw_dir: Path) -> dict[str, float]:
        """Parts already saved (this vintage or the last): file name -> when saved."""
        prev = self.last_vintage_dir(raw_dir)
        out: dict[str, float] = {}
        for d in (prev, raw_dir):
            for p in Path(d).glob("w_*.json") if d else []:
                out[p.name] = max(out.get(p.name, 0.0), p.stat().st_mtime)
        return out

    def _ask(self, url: str, params: dict) -> dict | None:
        r = self.client.get(url, params=params, timeout=60)
        if r.status_code == 429:
            raise ConnectorError("port_weather: Open-Meteo asked us to wait (HTTP 429); the rest is fetched next time")
        if r.status_code != 200:
            log.info("port_weather: %s answered HTTP %s for %s", url.split("/")[2], r.status_code, params.get("latitude"))
            return None
        try:
            return r.json()
        except ValueError:
            return None

    def download(self, raw_dir: Path, release: str) -> str:
        s = _settings()
        keys = [c.strip().upper() for c in str(s.get("discover_key_countries", "NZL,AUS,GBR,USA")).split(",") if c.strip()]
        ports = pick_ports(portwatch_ports(), keys, int(s.get("port_weather_ports", 100) or 100))
        if not ports:
            raise ConnectorError("port_weather: no ports to follow yet; refresh portwatch first (IMF PortWatch's ports list)")
        (raw_dir / "ports.json").write_text(json.dumps(ports), encoding="utf-8")
        have, used, got, stopped = self._have(raw_dir), 0.0, 0, None
        today = date.today()
        # newest parts first across every port, so a short run still brings every port up to date
        jobs = [(label, a, b, settled, p) for label, a, b, settled in spans(today) for p in ports]
        for label, a, b, settled, p in jobs:
            name = f"w_{p['id']}_{label}.json"
            if name in have and (settled or time.time() - have[name] < RECENT_EVERY):
                continue
            cost = 2 * weight(a, b)
            if used + cost > ASK_BUDGET:
                stopped = "budget"
                break
            loc = {"latitude": round(float(p["lat"]), 4), "longitude": round(float(p["lon"]), 4),
                   "start_date": a.isoformat(), "end_date": b.isoformat(), "timezone": "auto"}
            try:
                w = self._ask(WEATHER, {**loc, "daily": "wind_gusts_10m_max,precipitation_sum", "wind_speed_unit": "kmh"})
                time.sleep(GAP)
                m = self._ask(MARINE, {**loc, "daily": "wave_height_max"})
                time.sleep(GAP)
            except ConnectorError as exc:
                stopped = str(exc)
                break
            except httpx.HTTPError as exc:
                log.info("port_weather: %s %s not read (%s)", p["id"], label, exc)
                continue
            used += cost
            if w is None and m is None:
                continue
            (raw_dir / name).write_text(json.dumps({"port_id": p["id"], "part": label, "weather": w, "marine": m}),
                                        encoding="utf-8")
            got += 1
        if stopped:
            log.info("port_weather: stopped after %s parts (%s)", got, stopped)
        if not got and not have:
            raise ConnectorError(f"port_weather: nothing read from Open-Meteo{f' ({stopped})' if stopped else ''}")
        return f"{WEATHER} and {MARINE} ({len(ports)} ports, {got} parts this time)"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        days: dict[tuple[str, str], list] = {}
        for path in sorted(raw_dir.glob("w_*.json")):
            try:
                body = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                log.warning("port_weather: %s is not JSON; skipped", path.name)
                continue
            pid = body.get("port_id")
            for day, vals in daily_rows(pid, body.get("weather"), body.get("marine")).items():
                days[(pid, day)] = vals
        if not days:
            raise ConnectorError(f"port_weather: no weather read from {raw_dir}")
        con.execute("CREATE TABLE pw (port_id VARCHAR, day DATE, gust_kmh DOUBLE, rain_mm DOUBLE, wave_m DOUBLE)")
        con.executemany("INSERT INTO pw VALUES (?, ?, ?, ?, ?)", [(k[0], k[1], *v) for k, v in days.items()])
        log.info("port_weather: %s port days for %s ports", f"{len(days):,}", len({k[0] for k in days}))
        self.history_queries = {"port_weather": "SELECT * FROM pw"}
        return EMPTY_OBSERVATIONS
