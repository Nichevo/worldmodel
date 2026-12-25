"""Weather by month on half-degree squares, for the map's Weather by month layer and the square card.

era5_monthly
    Copernicus Climate Data Store (CDS), same free key as era5_drought (CDS_API_KEY): ERA5's monthly means of
    total precipitation, 2 m temperature, snowfall, sunshine duration, soil moisture in the top layer, 10 m
    wind speed and 2 m dew point (made into relative humidity with the month's temperature)
    (reanalysis-era5-single-levels-monthly-means, CC BY 4.0), asked for on ERA5's half-degree grid, a year a
    request, from setting weather_grid_from (1991) to last month, newest first. Requests wait in the CDS
    queue (shared with era5_drought's lane); a refresh watches it for cds_wait_minutes and a later refresh
    collects the rest. Each month of each measure becomes whole numbers in bands of rows (history table
    weather_grids, contract weather_grid), with each month's 1991-2020 normal once 20 of those years are held.
"""

from __future__ import annotations

import calendar
import logging
import re
import shutil
import tempfile
import time
import zlib
from datetime import date, datetime
from pathlib import Path

import duckdb
import numpy as np

from worldmodel_contract import weather_grid as WG
from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.pressures import (QUEUE_WAIT, TEMP_SET, CDSQueue, _jobs_path, _settings, cds_run,
                                                   grids_in, nc_files)
from worldmodel_data.connectors.tabular import Rows

log = logging.getLogger(__name__)

PER_RUN = 12       # requests (a year each) kept in the CDS queue at once
FILE = re.compile(r"^wg_(\d{4})(_now)?\.(nc|zip)$")
DDL = ("CREATE TABLE wg (measure VARCHAR, year INTEGER, month INTEGER, band INTEGER, width INTEGER, height INTEGER, "
       "band_rows INTEGER, scale DOUBLE, grid BLOB)")


def from_year(s: dict | None = None) -> int:
    s = _settings() if s is None else s
    try:
        return max(1940, min(2020, int(s.get("weather_grid_from", WG.FIRST_YEAR))))
    except (TypeError, ValueError):
        return WG.FIRST_YEAR


def inputs(year: int, months: list[int]) -> dict:
    return {"product_type": ["monthly_averaged_reanalysis"], "variable": [WG.MEASURES[m]["era5"] for m in WG.ERA5_MEASURES],
            "year": [str(year)], "month": [f"{m:02d}" for m in months], "time": ["00:00"], "data_format": "netcdf",
            "download_format": "zip", "grid": ["0.5", "0.5"]}


def held(raw_dir: Path | None) -> set[tuple[int, bool]]:
    """(year, whole) of the files in a raw folder."""
    got = set()
    for p in raw_dir.iterdir() if raw_dir and raw_dir.is_dir() else []:
        m = FILE.match(p.name)
        if m:
            got.add((int(m[1]), not m[2]))
    return got


def plan(have: set[tuple[int, bool]], first: int, today: date, most: int = PER_RUN) -> list[tuple[int, bool, list[int]]]:
    """(year, whole, months) to ask for, newest first: this year so far (each refresh, until it is whole), then
    whole years not yet held. ERA5's monthly means come out about a week after the month, so last year is
    asked for whole from 10 January."""
    out: list[tuple[int, bool, list[int]]] = []
    if today.month > 1:
        out.append((today.year, False, list(range(1, today.month))))
    last_whole = today.year - 1 if (today.month > 1 or today.day >= 10) else today.year - 2
    if last_whole == today.year - 2 and (today.year - 1, True) not in have:
        out.append((today.year - 1, False, list(range(1, 12))))
    for y in range(last_whole, first - 1, -1):
        if (y, True) not in have:
            out.append((y, True, list(range(1, 13))))
    return out[:most]


# ----------------------------------------------------------------------------- the grid
def standard(a: np.ndarray, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """A grid on any regular lat/lon points as the contract's half-degree grid (361 x 720, rows from 90°N,
    columns from 0°E): each point goes to the square holding it, squares with several points take their mean."""
    rows = np.clip(np.rint((90.0 - lat) / WG.CELL).astype(int), 0, WG.HEIGHT - 1)
    cols = np.rint((np.mod(lon, 360.0)) / WG.CELL).astype(int) % WG.WIDTH
    if len(lat) == WG.HEIGHT and len(lon) == WG.WIDTH and len(set(rows)) == WG.HEIGHT and len(set(cols)) == WG.WIDTH:
        out = np.full((WG.HEIGHT, WG.WIDTH), np.nan)
        out[np.ix_(rows, cols)] = a
        return out
    total = np.zeros((WG.HEIGHT, WG.WIDTH))
    count = np.zeros((WG.HEIGHT, WG.WIDTH))
    rr, cc = np.meshgrid(rows, cols, indexing="ij")
    ok = np.isfinite(a)
    np.add.at(total, (rr[ok], cc[ok]), a[ok])
    np.add.at(count, (rr[ok], cc[ok]), 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(count > 0, total / np.maximum(count, 1), np.nan)


def bands(a: np.ndarray, scale: float) -> list[tuple[int, bytes]]:
    """A standard grid as int16 numbers (value / scale, NO_DATA where none), one zlib blob per band of rows;
    bands with nothing in them are left out."""
    n = np.where(np.isfinite(a), np.rint(np.nan_to_num(a) / scale), WG.NO_DATA)
    n = np.clip(n, -32767, 32767).astype("<i2")
    n[~np.isfinite(a)] = WG.NO_DATA
    out = []
    for b in range(WG.BANDS):
        part = n[b * WG.BAND_ROWS:(b + 1) * WG.BAND_ROWS]
        if part.shape[0] < WG.BAND_ROWS:
            part = np.vstack([part, np.full((WG.BAND_ROWS - part.shape[0], WG.WIDTH), WG.NO_DATA, dtype="<i2")])
        if (part != WG.NO_DATA).any():
            out.append((b, zlib.compress(part.tobytes(), 6)))
    return out


def shown(measure: str, a: np.ndarray, year: int, month: int) -> np.ndarray:
    """ERA5's monthly mean as the figure shown: a month's total for rain, snow and sunshine (the monthly mean
    is a daily mean), else the mean in the shown unit."""
    m = WG.MEASURES[measure]
    if m["how"] == "sum":
        return a * calendar.monthrange(year, month)[1] * m["factor"]
    return a * m["factor"] + m.get("add", 0.0)


def humidity(dew_k: np.ndarray, temp_k: np.ndarray) -> np.ndarray:
    """Relative humidity (%) from dew point and air temperature in kelvin (Magnus formula, over water)."""
    td, t = dew_k - 273.15, temp_k - 273.15
    with np.errstate(invalid="ignore", over="ignore"):
        return np.clip(100 * np.exp(17.625 * td / (243.04 + td)) / np.exp(17.625 * t / (243.04 + t)), 0, 100)


def _measure_of(name: str) -> str | None:
    n = name.lower()
    for k in WG.ERA5_MEASURES:
        if n in [s.lower() for s in WG.MEASURES[k]["short"]]:
            return k
    return None


class Normals:
    """Running sums for each measure and month over 1991-2020, for the normals."""

    def __init__(self) -> None:
        self.sum: dict[tuple[str, int], np.ndarray] = {}
        self.n: dict[tuple[str, int], np.ndarray] = {}
        self.years: dict[tuple[str, int], set[int]] = {}

    def add(self, measure: str, year: int, month: int, a: np.ndarray) -> None:
        if not (WG.NORMAL_YEARS[0] <= year <= WG.NORMAL_YEARS[1]):
            return
        k = (measure, month)
        if k not in self.sum:
            self.sum[k] = np.zeros(a.shape, dtype="float64")
            self.n[k] = np.zeros(a.shape, dtype="int16")
            self.years[k] = set()
        ok = np.isfinite(a)
        self.sum[k][ok] += a[ok]
        self.n[k] += ok
        self.years[k].add(year)

    def grids(self):
        for (measure, month), s in sorted(self.sum.items()):
            if len(self.years[(measure, month)]) < WG.NORMAL_NEEDS:
                continue
            n = self.n[(measure, month)]
            with np.errstate(invalid="ignore", divide="ignore"):
                yield measure, month, np.where(n >= WG.NORMAL_NEEDS, s / np.maximum(n, 1), np.nan)


def grid_rows(raw_dir: Path, scratch: Path, source_id: str) -> tuple[list[tuple], dict[str, set[int]]]:
    """The weather_grids rows from every wg_ file in raw_dir (a whole year's file wins over a year-so-far one),
    with each month's 1991-2020 normal (year 0). Also the years found per measure, for the log."""
    years = {(int(m[1]), not m[2]) for p in raw_dir.iterdir() if (m := FILE.match(p.name))}
    rows: list[tuple] = []
    found: dict[str, set[int]] = {}
    normals = Normals()
    seen: set[tuple[str, int, int]] = set()
    files = nc_files(raw_dir, "wg_", scratch)
    files.sort(key=lambda x: ("_now" in x[1], x[1]))
    for path, label in files:
        m = re.match(r"wg_(\d{4})(_now)?", label)
        if m and m[2] and (int(m[1]), True) in years:
            continue  # the whole year is held: its file wins
        f, grids = grids_in(path)
        try:
            # temperature by month in this file, for humidity (dew point and temperature are both "instant"
            # fields, which the CDS puts in the same file of its zip)
            temps = {mo: (read, i) for name, months, _la, _lo, read in grids if _measure_of(name) == "temp" for i, mo in enumerate(months)}
            for name, months, lat, lon, read in grids:
                measure = _measure_of(name)
                if not measure:
                    continue
                scale = WG.MEASURES[measure]["scale"]
                for i, mo in enumerate(months):
                    if (measure, mo.year, mo.month) in seen:
                        continue
                    if measure == "humid":
                        t = temps.get(mo)
                        if t is None:
                            continue
                        a = standard(humidity(read(i), t[0](t[1])), lat, lon)
                    else:
                        a = standard(shown(measure, read(i), mo.year, mo.month), lat, lon)
                    seen.add((measure, mo.year, mo.month))
                    if not np.isfinite(a).any():
                        continue
                    normals.add(measure, mo.year, mo.month, a)
                    found.setdefault(measure, set()).add(mo.year)
                    rows += [(measure, mo.year, mo.month, b, WG.WIDTH, WG.HEIGHT, WG.BAND_ROWS, scale, blob)
                             for b, blob in bands(a, scale)]
        finally:
            f.close()
    for measure, month, a in normals.grids():
        scale = WG.MEASURES[measure]["scale"]
        rows += [(measure, WG.NORMAL_YEAR, month, b, WG.WIDTH, WG.HEIGHT, WG.BAND_ROWS, scale, blob) for b, blob in bands(a, scale)]
    if not rows:
        log.warning("%s: no rain, temperature, snow, sunshine, soil moisture, wind or humidity grids found in %s", source_id, raw_dir)
    return rows, found


class ERA5Monthly(Connector):
    source_id = "era5_monthly"
    switch = "weather_grid_fetch"
    needs_env = ("CDS_API_KEY",)
    keeps_files = True          # years already fetched are carried into each new vintage
    keep_vintages = 2           # each vintage carries every year, so older ones are not needed
    alongside = "copernicus"    # requests wait in the CDS queue: era5_drought's lane, one at a time
    fetch_every_days = 14       # and at every refresh while requests wait or years are missing (more_due)
    fetch_version = 1
    stage_version = 1
    sleep = staticmethod(time.sleep)

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    @classmethod
    def more_due(cls, raw_dir: Path) -> bool:
        if CDSQueue(_jobs_path(raw_dir, cls.source_id)).jobs:
            return True
        return any(whole for _y, whole, _m in plan(held(raw_dir), from_year(), date.today(), most=10_000))

    def download(self, raw_dir: Path, release: str) -> str:
        s = _settings()
        token = self.env("CDS_API_KEY")
        last = self.last_vintage_dir(raw_dir)
        have = held(last)
        queue = CDSQueue(_jobs_path(raw_dir, self.source_id))
        wanted = {f"wg_{y}{'' if whole else '_now'}.zip": (TEMP_SET, inputs(y, months))
                  for y, whole, months in plan(have, from_year(s), date.today())}
        wait = max(0.0, float(s.get("cds_wait_minutes", QUEUE_WAIT) or 0)) * 60
        got, failed, left = cds_run(self, raw_dir, queue, wanted, token, wait)
        if not got and not have:
            if left:
                raise ConnectorError(f"era5_monthly: {len(left)} requests waiting at Copernicus (in its queue, or to send "
                                     "when the queue has room); the next refresh carries on (nothing to show until then)")
            raise ConnectorError("era5_monthly: nothing fetched from the CDS: " + "; ".join(failed[:3]))
        if not got:
            # nothing new: keep the last vintage's files (keeps_files carries them) under a marker so the fetch is
            # not empty; the content hash then matches and no new vintage is written
            for p in sorted(last.iterdir()) if last else []:
                if FILE.match(p.name):
                    shutil.copy2(p, raw_dir / p.name)
                    break
        waiting = f"; {len(left)} waiting in the CDS queue" if left else ""
        return f"Copernicus CDS ({', '.join(got) or 'nothing new'}{waiting})"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        scratch = Path(tempfile.mkdtemp(prefix="wgrid_"))
        try:
            rows, found = grid_rows(raw_dir, scratch, self.source_id)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        con.execute(DDL)
        for i in range(0, len(rows), 500):
            con.executemany("INSERT INTO wg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows[i:i + 500])
        self.history_queries = {"weather_grids": "SELECT * FROM wg"}
        log.info("era5_monthly: %s", "; ".join(f"{k} {min(v)}-{max(v)} ({len(v)} years)" for k, v in sorted(found.items()))
                 or "no grids")
        self.may_be_empty = not rows
        return Rows().stage(con, self.source_id, vintage)
