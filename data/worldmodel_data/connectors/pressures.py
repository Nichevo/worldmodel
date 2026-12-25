"""Pressures that come before fighting: drought, heat, local food and fuel prices, and groups shut out of power.

era5_drought
    Copernicus Climate Data Store (CDS), free account: the Standardised Precipitation-Evapotranspiration
    Index (SPEI) worked out from ERA5, over 3 and 12 months, every month from 1940 to about a month ago on a
    0.25 degree grid (dataset derived-drought-historical-monthly, CC BY 4.0), and ERA5's monthly mean
    temperature at 2 m (reanalysis-era5-single-levels-monthly-means, asked for on a 0.5 degree grid). Needs
    CDS_API_KEY in .env (or Settings > Keys): the personal access token on your CDS profile page, after
    accepting the CC BY licence on each dataset's Download tab once. Requests (a year of one dataset each,
    at most YEARS_PER_RUN at once, newest first) are put in the CDS queue, which can take hours; a refresh
    watches the queue for cds_wait_minutes, collects what is ready and moves on, noting the rest in
    raw\\era5_drought\\cds_jobs.json for a later refresh to collect (years already held are kept, not asked for
    again). Each month
    is averaged over every country's land (cos-latitude weights) and over its farmland (weighted by the
    crop land of MapSPAM 2020, when the farm_grid source has been fetched), and the share of its farmland
    in drought (SPEI-3 below -1) is counted. Heat is the country's mean temperature against its own mean
    for that calendar month over 1991-2020, so it needs those years held (it is left out until 20 of them
    are). Drought off (Settings drought_fetch) skips the SPEI; heat off (heat_fetch) skips temperature.
speibase
    SPEIbase 2.11 (CSIC, ODbL): SPEI over 1 to 48 months on a 0.5 degree grid, 1901 to December 2024,
    from CRU TS 4.09. Saved by hand (the two files spei03.nc and spei12.nc) into var\\manual\\speibase, for
    those without a Copernicus account. The same country figures as above, from FROM_YEAR, shown beside the
    ERA5 ones.
wfp_prices
    World Food Programme market prices on HDX (Humanitarian Data Exchange), keyless: every market and
    commodity WFP follows, monthly, per country (about 100 countries; one CSV each, found through HDX's
    CKAN API). Each country's staple price change is the middle (median) of the 12-month changes of every
    market's cereals and tubers (and pulses, oil and bread) priced that month in local currency; fuel the
    same for petrol, diesel and kerosene.
epr
    Ethnic Power Relations core dataset (ETH Zurich, GROWup), keyless: every politically relevant ethnic
    group in each country and year since 1946 with its share of people and its access to power. The share
    of people in groups shut out of power (powerless, discriminated or self-excluded) and how many such
    groups, by country and year.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import statistics
import time
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import httpx
import numpy as np

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.internet import COUNTRIES_FILE, COUNTRIES_URL, country_grid
from worldmodel_data.connectors.markets import DatedRows
from worldmodel_data.connectors.tabular import Rows, indicator, num

log = logging.getLogger(__name__)

FROM_YEAR = 1989


def _settings() -> dict:
    try:
        from worldmodel_contract.local import load_settings
        from worldmodel_data.config import paths
        return load_settings(paths().home)
    except Exception:  # noqa: BLE001 - settings unreadable: defaults
        return {}


def _from_year() -> int:
    try:
        return max(1950, min(2026, int(_settings().get("pressures_from", FROM_YEAR))))
    except (TypeError, ValueError):
        return FROM_YEAR


def _home_of(raw_dir: Path) -> Path | None:
    """The data folder above raw/<source>/<release>/<fetched>."""
    p = Path(raw_dir).resolve()
    for _ in range(4):
        p = p.parent
    return p if (p / "raw").is_dir() else None


# ============================================================================= the Copernicus Climate Data Store
CDS = "https://cds.climate.copernicus.eu/api"
DROUGHT_SET = "derived-drought-historical-monthly"
TEMP_SET = "reanalysis-era5-single-levels-monthly-means"
YEARS_PER_RUN = 8            # requests kept in the CDS queue at once (each a year of one dataset), newest years first
JOB_WAIT = 45 * 60           # cds_retrieve (one request, waited for): a request still queued after this long is left
QUEUE_WAIT = 10              # minutes a refresh watches the queue (setting cds_wait_minutes) before moving on
JOBS_FILE = "cds_jobs.json"  # beside the source's vintages: requests sent and not yet collected, for the next refresh
DONE = ("successful", "failed", "rejected", "dismissed")


class CDSError(ConnectorError):
    pass


def _cds_headers(client: httpx.Client, token: str) -> dict:
    return {"PRIVATE-TOKEN": token, "User-Agent": client.headers.get("User-Agent", "worldmodel")}


def cds_submit(client: httpx.Client, dataset: str, inputs: dict, token: str) -> dict:
    """Put a request for `inputs` of `dataset` in the CDS queue; the job as the CDS describes it (jobID, status)."""
    r = client.post(f"{CDS}/retrieve/v1/processes/{dataset}/execution", json={"inputs": inputs},
                    headers=_cds_headers(client, token), timeout=120)
    if r.status_code in (401, 403):
        text = r.text[:400]
        if "licen" in text.lower():
            raise CDSError(f"CDS: accept the licence of {dataset} once (sign in at https://cds.climate.copernicus.eu/datasets/"
                           f"{dataset}?tab=download and tick the licence at the bottom), then refresh again")
        raise CDSError(f"CDS refused the key (HTTP {r.status_code}); check CDS_API_KEY (your profile's personal access token)")
    if r.status_code >= 400:
        raise CDSError(f"CDS: {dataset} request refused (HTTP {r.status_code}): {r.text[:300]}")
    job = r.json()
    if not (job.get("jobID") or job.get("id")):
        raise CDSError(f"CDS: no job id in the answer for {dataset}")
    return {**job, "jobID": job.get("jobID") or job.get("id")}


def cds_status(client: httpx.Client, jid: str, token: str) -> dict:
    """The job's state now; status "gone" when the CDS no longer knows it (results expire after some days)."""
    g = client.get(f"{CDS}/retrieve/v1/jobs/{jid}", headers=_cds_headers(client, token), timeout=60)
    if g.status_code == 404:
        return {"jobID": jid, "status": "gone"}
    g.raise_for_status()
    return g.json()


def cds_reason(client: httpx.Client, jid: str, token: str) -> str:
    """Why the CDS rejected or failed a job: the job itself says only "rejected"; its results answer carries the
    reason (title, detail and the end of the traceback)."""
    try:
        r = client.get(f"{CDS}/retrieve/v1/jobs/{jid}/results", headers=_cds_headers(client, token), timeout=60)
        e = r.json()
    except (httpx.HTTPError, ValueError):
        return ""
    if not isinstance(e, dict):
        return ""
    parts = [str(e.get(k)) for k in ("title", "detail") if e.get(k)]
    tb = str(e.get("traceback") or "").strip().splitlines()
    if tb:
        parts.append(tb[-1])
    return " - ".join(dict.fromkeys(parts))


def cds_cancel(client: httpx.Client, jid: str, token: str) -> None:
    """Take a request no longer wanted out of the CDS queue, so it does not hold one of the few places the CDS
    keeps per person and dataset. Best effort: a job already finished or gone needs nothing."""
    try:
        client.delete(f"{CDS}/retrieve/v1/jobs/{jid}", headers=_cds_headers(client, token), timeout=60)
    except httpx.HTTPError:
        pass


QUEUE_FULL = "maximum number queued requests"  # the CDS's reason when too many of one person's requests wait


def _queue_full(client: httpx.Client, job: dict, token: str) -> bool:
    """Was this job rejected only because too many requests for its dataset were already waiting?"""
    if job.get("status") != "rejected":
        return False
    detail = job.get("detail") or job.get("message") or job.get("title") or cds_reason(client, job.get("jobID") or job.get("id"), token)
    if detail and not job.get("detail"):
        job["detail"] = detail  # asked once; cds_collect reuses it if the job is a real failure
    return QUEUE_FULL in str(detail).lower()


def cds_collect(client: httpx.Client, dataset: str, job: dict, token: str, dest: Path) -> Path:
    """Save a finished job's file at dest (a .zip if the CDS sends one)."""
    jid = job.get("jobID") or job.get("id")
    if job.get("status") != "successful":
        detail = job.get("detail") or job.get("message") or job.get("title") or cds_reason(client, jid, token)
        raise CDSError(f"CDS: {dataset} job {jid} {job.get('status')}: {str(detail)[:300]}")
    res = client.get(f"{CDS}/retrieve/v1/jobs/{jid}/results", headers=_cds_headers(client, token), timeout=60)
    res.raise_for_status()
    asset = (res.json().get("asset") or {}).get("value") or {}
    href = asset.get("href")
    if not href:
        raise CDSError(f"CDS: job {jid} finished but gave no file")
    with client.stream("GET", href, timeout=600) as d:
        d.raise_for_status()
        first = b""
        tmp = dest.with_suffix(".part")
        with tmp.open("wb") as f:
            for chunk in d.iter_bytes():
                if not first:
                    first = chunk[:4]
                f.write(chunk)
    out = dest.with_suffix(".zip") if first.startswith(b"PK") else dest
    tmp.replace(out)
    return out


def cds_retrieve(client: httpx.Client, dataset: str, inputs: dict, token: str, dest: Path,
                 sleep=time.sleep, wait: float = JOB_WAIT) -> Path:
    """Ask the CDS for `inputs` of `dataset`, wait for the job and save its file at dest (a .zip if the CDS sends one)."""
    job = cds_submit(client, dataset, inputs, token)
    jid = job["jobID"]
    waited, step = 0.0, 5.0
    while job.get("status") not in DONE:
        if waited > wait:
            raise CDSError(f"CDS: {dataset} job {jid} still {job.get('status')} after {int(wait // 60)} minutes; the next refresh tries again")
        sleep(step)
        waited += step
        step = min(step * 1.5, 60)
        job = cds_status(client, jid, token)
        if job.get("status") == "gone":
            raise CDSError(f"CDS: {dataset} job {jid} is no longer known to the CDS")
    return cds_collect(client, dataset, job, token, dest)


class CDSQueue:
    """Requests sent to the CDS and not yet collected, kept in a small file so a refresh can send them, move
    on, and collect them on a later run instead of waiting for the CDS queue (which can take hours)."""

    def __init__(self, path: Path):
        self.path = path
        try:
            self.jobs: dict[str, dict] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (OSError, ValueError):
            self.jobs = {}

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.jobs, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            log.warning("era5_drought: could not save the CDS requests to collect later (%s)", exc)

    def queued(self) -> list[str]:
        return [n for n, j in self.jobs.items() if j.get("status") not in DONE]


def _jobs_path(raw_dir: Path, source_id: str = "era5_drought") -> Path:
    """cds_jobs.json in the source's own raw folder (raw/<source>), beside its releases and vintages."""
    root = Path(raw_dir).parent.parent
    return (root if root.name == source_id else Path(raw_dir).parent) / JOBS_FILE


def _minutes(seconds: float) -> str:
    m = int(seconds // 60)
    return "under a minute" if m < 1 else f"{m} minute{'s' if m != 1 else ''}"


def cds_run(conn: Connector, raw_dir: Path, queue: CDSQueue, wanted: dict[str, tuple[str, dict]], token: str,
            wait: float) -> tuple[list[str], list[str], list[str]]:
    """Send `wanted` (file name -> (dataset, inputs)) to the CDS queue, keeping requests sent earlier, then watch
    the queue for `wait` seconds collecting whatever is ready into raw_dir, and move on: a request still queued
    stays in cds_jobs.json for a later refresh. Returns (collected, failed, still queued).

    The CDS keeps only a few requests per person and dataset waiting; one more is rejected with "Maximum number
    queued requests ... reached". Such a request is not a failure: no more are sent this time, and it is sent
    again by a later refresh, once the ones ahead of it are done (it is counted as still queued)."""
    sid = conn.source_id
    # a request sent earlier for what is no longer wanted (held now, or the year so far has grown) is dropped,
    # and taken out of the CDS queue too, where it would hold a place
    for name in [n for n, j in queue.jobs.items() if wanted.get(n) != (j.get("dataset"), j.get("inputs"))]:
        j = queue.jobs.pop(name)
        log.info("%s: no longer needs CDS request %s (%s)", sid, j.get("jobID"), name)
        if j.get("jobID") and j.get("status") not in DONE:
            cds_cancel(conn.client, j["jobID"], token)
    got: list[str] = []
    failed: list[str] = []
    later: list[str] = []  # not sent, or rejected, because the CDS queue for the dataset is full
    for name, (dataset, inputs) in wanted.items():
        if name in queue.jobs:
            continue
        if later:
            later.append(name)
            continue
        try:
            job = cds_submit(conn.client, dataset, inputs, token)
            if job.get("status") in ("accepted", "rejected"):
                try:  # a request over the limit is rejected straight away: look once before sending the next
                    job = {**job, **cds_status(conn.client, job["jobID"], token)}
                except httpx.HTTPError:
                    pass
            if _queue_full(conn.client, job, token):
                later.append(name)
                continue
        except CDSError as exc:
            if "licen" in str(exc).lower() or "refused the key" in str(exc):
                queue.save()
                raise
            failed.append(f"{name}: {exc}")
            log.warning("%s: %s", sid, exc)
            continue
        except httpx.HTTPError as exc:
            failed.append(f"{name}: {exc}")
            log.warning("%s: %s not asked for (%s)", sid, name, exc)
            continue
        queue.jobs[name] = {"dataset": dataset, "inputs": inputs, "jobID": job["jobID"], "status": job.get("status"),
                            "sent_at": datetime.now().astimezone().isoformat(timespec="seconds")}
        queue.save()
    sent = len(queue.jobs)
    t0, step = time.monotonic(), 5.0
    while True:
        for name in list(queue.jobs):
            j = queue.jobs[name]
            try:
                job = cds_status(conn.client, j["jobID"], token)
            except httpx.HTTPError as exc:
                log.warning("%s: could not ask the CDS about %s (%s); asked again next time", sid, name, exc)
                continue
            j["status"] = job.get("status")
            if j["status"] == "gone":
                log.info("%s: the CDS no longer knows request %s (%s); it is sent again next time", sid, j["jobID"], name)
                queue.jobs.pop(name)
            elif j["status"] == "rejected" and _queue_full(conn.client, job, token):
                queue.jobs.pop(name)
                later.append(name)
            elif j["status"] in DONE:
                try:
                    cds_collect(conn.client, j["dataset"], job, token, raw_dir / name)
                    got.append(name)
                except (CDSError, httpx.HTTPError) as exc:
                    failed.append(f"{name}: {exc}")
                    log.warning("%s: %s", sid, exc)
                queue.jobs.pop(name)
            queue.save()
        left = queue.queued()
        spent = time.monotonic() - t0
        state = (f"{len(got)} of {sent} Copernicus requests collected"
                 + (f", {len(left)} still in the CDS queue" if left else "")
                 + (f", {len(later)} to send next time (the CDS queue is full)" if later else ""))
        conn.note(state + (f" (watching {_minutes(spent)} of {_minutes(wait)})" if left and spent < wait else ""))
        if not left or spent >= wait:
            break
        log.info("%s: %s; watching the queue for up to %s more", sid, state, _minutes(wait - spent))
        conn.sleep(min(step, max(1.0, wait - spent)))
        step = min(step * 1.5, 60)
    if left:
        oldest = min((queue.jobs[n].get("sent_at") or "" for n in left), default="")
        log.warning("%s: %d request%s still in the Copernicus queue (oldest sent %s); the next refresh "
                    "collects %s", sid, len(left), "" if len(left) == 1 else "s", oldest[:16].replace("T", " ") or "now",
                    "it" if len(left) == 1 else "them")
    if later:
        log.warning("%s: the Copernicus queue for this dataset is full (the CDS lets only a few requests per person "
                    "wait); %d request%s sent by a later refresh", sid, len(later), "" if len(later) == 1 else "s")
    return got, failed, left + later


def drought_inputs(year: int, months: list[int], consolidated: bool) -> dict:
    return {"variable": ["standardised_precipitation_evapotranspiration_index"], "accumulation_period": ["3", "12"],
            "version": "1_0", "product_type": ["reanalysis"],
            "dataset_type": "consolidated_dataset" if consolidated else "intermediate_dataset",
            "year": [str(year)], "month": [f"{m:02d}" for m in months]}


def temp_inputs(year: int, months: list[int]) -> dict:
    return {"product_type": ["monthly_averaged_reanalysis"], "variable": ["2m_temperature"], "year": [str(year)],
            "month": [f"{m:02d}" for m in months], "time": ["00:00"], "data_format": "netcdf",
            "download_format": "unarchived", "grid": ["0.5", "0.5"]}


# file names: spei_<year>.nc (a whole year, consolidated), spei_<year>_now.nc (the year so far, or a year
# not yet consolidated), the same with temp_
FILE = re.compile(r"^(spei|temp)_(\d{4})(_now)?\.(nc|zip)$")


def plan_years(have: set[tuple[str, int, bool]], kinds: list[str], first: int, today: date, most: int = YEARS_PER_RUN) -> list[tuple[str, int, bool]]:
    """(kind, year, whole) to ask for this refresh, newest first: the year so far each time (and last year
    until it is consolidated, about three months on), then whole years not yet held."""
    out: list[tuple[str, int, bool]] = []
    settled = today.year - 1 if today.month >= 4 else today.year - 2  # consolidated SPEI lags 2-3 months
    for k in kinds:
        out.append((k, today.year, False)) if today.month > 1 else None
        if settled < today.year - 1:
            out.append((k, today.year - 1, False))
    for y in range(min(settled, today.year - 1), first - 1, -1):
        for k in kinds:
            if (k, y, True) not in have:
                out.append((k, y, True))
    return out[:most]


def _held(raw_dir: Path) -> set[tuple[str, int, bool]]:
    got = set()
    for p in raw_dir.iterdir() if raw_dir and raw_dir.is_dir() else []:
        m = FILE.match(p.name)
        if m:
            got.add((m[1], int(m[2]), not m[3]))
    return got


# ----------------------------------------------------------------------------- reading NetCDF (HDF5) files
def _time_values(ds, attrs: dict) -> list[date]:
    units = attrs.get("units", b"")
    units = units.decode() if isinstance(units, bytes) else str(units)
    m = re.match(r"\s*(seconds|minutes|hours|days|months)\s+since\s+(\d{4})-(\d{1,2})-(\d{1,2})", units)
    vals = np.asarray(ds[...], dtype="float64").ravel()
    if not m:
        raise ConnectorError(f"time units not understood: {units!r}")
    kind, base = m[1], datetime(int(m[2]), int(m[3]), int(m[4]))
    out = []
    for v in vals:
        if kind == "months":
            k = base.year * 12 + base.month - 1 + int(round(v))
            out.append(date(k // 12, k % 12 + 1, 1))
        else:
            sec = v * {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400}[kind]
            d = base + timedelta(seconds=float(sec))
            out.append(date(d.year, d.month, 1))
    return out


def grids_in(path: Path):
    """Each 3-D variable (time, lat, lon) in a NetCDF-4 file: (name, months, lat, lon, read(i) -> 2-D array).
    Fill values become NaN."""
    import h5py

    f = h5py.File(path, "r")
    names = list(f.keys())
    lat_n = next((n for n in names if n.lower() in ("lat", "latitude")), None)
    lon_n = next((n for n in names if n.lower() in ("lon", "longitude")), None)
    t_n = next((n for n in names if n.lower() in ("time", "valid_time", "date")), None)
    if not (lat_n and lon_n and t_n):
        f.close()
        raise ConnectorError(f"{path.name}: no latitude, longitude or time in the file ({', '.join(names)})")
    lat = np.asarray(f[lat_n][...], dtype="float64")
    lon = np.asarray(f[lon_n][...], dtype="float64")
    months = _time_values(f[t_n], dict(f[t_n].attrs))
    out = []
    for n in names:
        ds = f[n]
        if n in (lat_n, lon_n, t_n) or not hasattr(ds, "shape") or len(ds.shape) not in (3, 4) or ds.dtype.kind != "f":
            continue
        fill = [ds.attrs.get(k) for k in ("_FillValue", "missing_value") if ds.attrs.get(k) is not None]
        scale, offset = float(np.ravel(ds.attrs.get("scale_factor", [1.0]))[0]), float(np.ravel(ds.attrs.get("add_offset", [0.0]))[0])

        def read(i, ds=ds, fill=fill, scale=scale, offset=offset):
            a = np.asarray(ds[i] if len(ds.shape) == 3 else ds[i, 0], dtype="float64")
            for fv in fill:
                a[a == float(np.ravel(fv)[0])] = np.nan
            a[np.abs(a) > 1e20] = np.nan
            return a * scale + offset

        if ds.shape[0] == len(months) and ds.shape[-2] == len(lat) and ds.shape[-1] == len(lon):
            out.append((n, months, lat, lon, read))
    return f, out


def accumulation(name: str, path_name: str) -> int | None:
    """Months an SPEI grid covers, from its variable or file name (SPEI3, spei03, spei_12, ..._3_...)."""
    for s in (name, path_name):
        m = re.search(r"spei[_\-]?0?(\d{1,2})(?!\d)", s, re.I) or re.search(r"(?:^|[_\-])0?(\d{1,2})(?:m|mon|month)?(?:[_\-.]|$)", s, re.I)
        if m and int(m[1]) in (1, 3, 6, 12, 24, 36, 48):
            return int(m[1])
    return None


def nc_files(raw_dir: Path, prefix: str, scratch: Path) -> list[tuple[Path, str]]:
    """The NetCDF files of one kind, (path, name to read the accumulation from), unzipping any .zip into scratch."""
    out = []
    for p in sorted(raw_dir.iterdir()):
        if not p.name.lower().startswith(prefix):
            continue
        if p.suffix == ".nc":
            out.append((p, p.name))
        elif p.suffix == ".zip":
            with zipfile.ZipFile(p) as z:
                for m in z.namelist():
                    if m.lower().endswith(".nc"):
                        dest = scratch / f"{p.stem}__{Path(m).name}"
                        if not dest.exists():
                            dest.write_bytes(z.read(m))
                        out.append((dest, f"{p.stem}__{Path(m).name}"))
    return out


# ----------------------------------------------------------------------------- countries and farmland on a grid
class Weights:
    """For one grid (lat, lon arrays): the country number of each point, land weights (cos latitude)
    and farmland weights (crop hectares near the point), with the country codes."""

    def __init__(self, lat: np.ndarray, lon: np.ndarray, countries_geojson: Path, crops: np.ndarray | None):
        cell = float(abs(lat[1] - lat[0])) if len(lat) > 1 else 0.5
        grid, self.codes = country_grid(countries_geojson, cell, 0)
        lon = np.where(lon > 180, lon - 360, lon)
        ri = np.clip(((90 - lat) / cell).astype(int), 0, grid.shape[0] - 1)
        ci = np.clip(((lon + 180) / cell).astype(int), 0, grid.shape[1] - 1)
        self.country = grid[ri][:, ci].astype(np.int64)
        self.land = np.cos(np.radians(lat))[:, None] * (self.country > 0)
        self.farm = None
        if crops is not None:
            f = crops.shape[0] // grid.shape[0] if crops.shape[0] >= grid.shape[0] else 1
            if f >= 1 and crops.shape[0] % grid.shape[0] == 0:
                blocks = crops.reshape(grid.shape[0], f, grid.shape[1], f).sum(axis=(1, 3))
                self.farm = blocks[ri][:, ci] * (self.country > 0)
        self.n = len(self.codes) + 1

    def means(self, a: np.ndarray, w: np.ndarray) -> np.ndarray:
        """Weighted mean of a per country (NaN where there is nothing)."""
        ok = np.isfinite(a) & (w > 0)
        idx = self.country[ok]
        tot = np.bincount(idx, weights=w[ok], minlength=self.n)
        s = np.bincount(idx, weights=(a[ok] * w[ok]), minlength=self.n)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(tot > 0, s / tot, np.nan)

    def share_below(self, a: np.ndarray, w: np.ndarray, cut: float) -> np.ndarray:
        ok = np.isfinite(a) & (w > 0)
        idx = self.country[ok]
        tot = np.bincount(idx, weights=w[ok], minlength=self.n)
        dry = np.bincount(idx, weights=w[ok] * (a[ok] < cut), minlength=self.n)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(tot > 0, 100 * dry / tot, np.nan)


def crop_land(home: Path | None) -> np.ndarray | None:
    """Hectares of crop land in each 5 arc-minute square (MapSPAM 2020, all crops), from the newest stored
    farm_grid vintage; None when that source has not been fetched."""
    if not home:
        return None
    found = sorted((home / "vintages" / "farm_grid").glob("*/farm_grids.parquet"), key=lambda p: p.parent.name)
    if not found:
        return None
    import zlib

    from worldmodel_contract.crops import GRID_H, GRID_W, grid_value

    lut = np.array([grid_value(i) for i in range(256)], dtype="float64")
    out = np.zeros((GRID_H, GRID_W), dtype="float64")
    try:
        con = duckdb.connect()
        rows = con.execute(f"SELECT item, band, band_rows, width, grid FROM read_parquet('{found[-1].as_posix()}') "
                           "WHERE kind = 'crop' AND item NOT LIKE '\\_%' ESCAPE '\\'").fetchall()
        con.close()
    except duckdb.Error as exc:
        log.info("farm land weights unreadable (%s); drought is averaged over all land only", exc)
        return None
    for _item, band, br, w, blob in rows:
        if w != GRID_W:
            continue
        codes = np.frombuffer(zlib.decompress(blob), dtype=np.uint8).reshape(-1, w)
        r0 = band * br
        out[r0:r0 + codes.shape[0]] += lut[codes]
    return out if out.any() else None


def spei_rows(raw_dir: Path, scratch: Path, countries: Path, crops: np.ndarray | None, from_year: int,
              source_id: str, prefix: str = "spei") -> DatedRows:
    """Country figures from every SPEI grid file: mean SPEI over land and farmland, and the share of farmland
    in drought, for 3 and 12 months."""
    rows = DatedRows()
    weights: dict[tuple, Weights] = {}
    files = nc_files(raw_dir, prefix, scratch)
    if not files:
        raise ConnectorError(f"{source_id}: no SPEI NetCDF files in {raw_dir}")
    # whole consolidated years before the year-so-far files, so the newer release of a month wins
    files.sort(key=lambda x: ("_now" in x[1], x[1]))
    for path, label in files:
        f, grids = grids_in(path)
        try:
            for name, months, lat, lon, read in grids:
                acc = accumulation(name, label)
                if acc not in (3, 12):
                    if acc is None:
                        log.warning("%s: %s in %s: could not tell how many months it covers; left out", source_id, name, label)
                    continue
                k = (len(lat), len(lon), float(lat[0]), float(lon[0]))
                if k not in weights:
                    weights[k] = Weights(lat, lon, countries, crops)
                W = weights[k]
                for i, mo in enumerate(months):
                    if mo.year < from_year:
                        continue
                    a = read(i)
                    put = [(f"pr_spei{acc}_land", W.means(a, W.land))]
                    if W.farm is not None:
                        put.append((f"pr_spei{acc}_farm", W.means(a, W.farm)))
                        if acc == 3:
                            put.append(("pr_drought_farm_share", W.share_below(a, W.farm, -1.0)))
                    elif acc == 3:
                        put.append(("pr_drought_land_share", W.share_below(a, W.land, -1.0)))
                    for ind, vals in put:
                        for n, code in enumerate(W.codes, start=1):
                            v = vals[n]
                            if np.isfinite(v):
                                rows.add("iso3", code, ind, mo, round(float(v), 4 if "spei" in ind else 2), freq="M")
        finally:
            f.close()
    return _latest_only(rows)


def spei_grid_rows(raw_dir: Path, scratch: Path) -> list[tuple]:
    """SPEI over 3 months on the contract's half-degree squares (weather_grids rows, measure "drought"), for the
    map's Weather by month layer; a newer release of a month wins."""
    from worldmodel_contract import weather_grid as WG
    from worldmodel_data.connectors.weather_grid import bands, standard

    got: dict[tuple[int, int], list[tuple]] = {}
    files = nc_files(raw_dir, "spei", scratch)
    files.sort(key=lambda x: ("_now" in x[1], x[1]))
    scale = WG.MEASURES["drought"]["scale"]
    for path, label in files:
        f, grids = grids_in(path)
        try:
            for name, months, lat, lon, read in grids:
                if accumulation(name, label) != 3:
                    continue
                for i, mo in enumerate(months):
                    a = standard(read(i), lat, lon)
                    got[(mo.year, mo.month)] = [("drought", mo.year, mo.month, b, WG.WIDTH, WG.HEIGHT, WG.BAND_ROWS, scale, blob)
                                                for b, blob in bands(a, scale)]
        finally:
            f.close()
    return [r for k in sorted(got) for r in got[k]]


def _latest_only(rows: DatedRows) -> DatedRows:
    """A month met twice (a whole year's file and a year-so-far file): the one added last."""
    keep: dict[tuple, tuple] = {}
    for r in rows.rows:
        keep[(r[0], r[1], r[2], r[3], r[5])] = r
    out = DatedRows()
    out.rows = list(keep.values())
    return out


def temp_rows(raw_dir: Path, scratch: Path, countries: Path, from_year: int, source_id: str) -> DatedRows:
    """Each country's temperature against its own 1991-2020 mean for the same calendar month (deg C)."""
    means: dict[tuple[str, date], float] = {}
    weights: dict[tuple, Weights] = {}
    for path, label in sorted(nc_files(raw_dir, "temp", scratch), key=lambda x: ("_now" in x[1], x[1])):
        f, grids = grids_in(path)
        try:
            for name, months, lat, lon, read in grids:
                if name.lower() not in ("t2m", "2t", "tas", "2m_temperature"):
                    continue
                k = (len(lat), len(lon), float(lat[0]), float(lon[0]))
                if k not in weights:
                    weights[k] = Weights(lat, lon, countries, None)
                W = weights[k]
                for i, mo in enumerate(months):
                    vals = W.means(read(i), W.land)
                    for n, code in enumerate(W.codes, start=1):
                        if np.isfinite(vals[n]):
                            means[(code, mo)] = float(vals[n])
        finally:
            f.close()
    base: dict[tuple[str, int], list[float]] = defaultdict(list)
    for (code, mo), v in means.items():
        if 1991 <= mo.year <= 2020:
            base[(code, mo.month)].append(v)
    rows = DatedRows()
    years = {mo.year for (_c, mo) in means if 1991 <= mo.year <= 2020}
    if len(years) < 20:
        log.info("%s: heat needs 20 of the years 1991-2020 held (has %s); left out until then", source_id, len(years))
        return rows
    for (code, mo), v in means.items():
        b = base.get((code, mo.month))
        if mo.year >= from_year and b and len(b) >= 15:
            rows.add("iso3", code, "pr_temp_anom", mo, round(v - sum(b) / len(b), 3), freq="M")
    return rows


SPEI_INDICATORS = {
    "pr_spei3_land": ("Drought index over 3 months (SPEI-3), all land",
                      "The Standardised Precipitation-Evapotranspiration Index over the last 3 months, averaged over the "
                      "country's land: 0 is usual, below -1 drought, below -2 extreme drought; above 1 unusually wet.", "index"),
    "pr_spei3_farm": ("Drought index over 3 months (SPEI-3), farmland",
                      "SPEI over the last 3 months, averaged over the country's crop land (weighted by MapSPAM 2020 crop "
                      "area): 0 is usual, below -1 drought, below -2 extreme drought.", "index"),
    "pr_spei12_land": ("Drought index over 12 months (SPEI-12), all land",
                       "SPEI over the last 12 months, averaged over the country's land: long, slow droughts.", "index"),
    "pr_spei12_farm": ("Drought index over 12 months (SPEI-12), farmland",
                       "SPEI over the last 12 months, averaged over the country's crop land.", "index"),
    "pr_drought_farm_share": ("Farmland in drought", "Share of the country's crop land with SPEI over 3 months below -1.", "%"),
    "pr_drought_land_share": ("Land in drought", "Share of the country's land with SPEI over 3 months below -1 "
                              "(given where crop land is not known).", "%"),
}


def spei_listed(source_id: str, found: set[str]) -> list[dict]:
    return [indicator(k, n, d, u, "climate", source_id, k, decimals=2 if u == "index" else 0, frequency="M",
                      bounds=(-6, 6) if u == "index" else (0, 100)) for k, (n, d, u) in SPEI_INDICATORS.items() if k in found]


class ERA5Drought(Connector):
    source_id = "era5_drought"
    switch = "pressures_on"
    needs_env = ("CDS_API_KEY",)
    keeps_files = True          # years already fetched are carried into each new vintage
    alongside = "copernicus"    # requests wait in the CDS queue: their own lane beside the other sources
    fetch_every_days = 14       # and at every refresh while requests wait in the CDS queue (more_due)
    fetch_version = 1
    stage_version = 2           # 2: the SPEI-3 grid for the map's Weather by month layer
    sleep = staticmethod(time.sleep)

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    @classmethod
    def more_due(cls, raw_dir: Path) -> bool:
        if CDSQueue(_jobs_path(raw_dir)).jobs:
            return True  # requests sent to the CDS wait to be collected
        s = _settings()
        kinds = [k for k, on in (("spei", s.get("drought_fetch", True)), ("temp", s.get("heat_fetch", True))) if on]
        first = min(_from_year(), 1991) if "temp" in kinds else _from_year()
        want = plan_years(_held(raw_dir), kinds, first, date.today(), most=10_000)
        return any(whole for _k, _y, whole in want)

    def download(self, raw_dir: Path, release: str) -> str:
        """Send this refresh's requests to the CDS queue (and keep those sent earlier), watch the queue for a
        few minutes (setting cds_wait_minutes) collecting whatever is ready, then move on: a request still
        queued is noted in cds_jobs.json and collected by a later refresh, never waited on for hours."""
        s = _settings()
        kinds = [k for k, on in (("spei", s.get("drought_fetch", True)), ("temp", s.get("heat_fetch", True))) if on]
        if not kinds:
            raise ConnectorError("era5_drought: drought and heat are both off in Settings")
        token = self.env("CDS_API_KEY")
        last = self.last_vintage_dir(raw_dir)
        have = _held(last) if last else set()
        first = min(_from_year(), 1991) if "temp" in kinds else _from_year()
        today = date.today()
        queue = CDSQueue(_jobs_path(raw_dir))
        wanted: dict[str, tuple[str, dict]] = {}
        for kind, year, whole in plan_years(have, kinds, first, today):
            months = list(range(1, 13)) if whole or year < today.year else list(range(1, today.month))
            if kind == "spei" and year == today.year:
                months = months[:-1] or months  # the newest month comes out about a month late
            if kind == "spei" and year < _from_year():
                continue
            name = f"{kind}_{year}{'' if whole else '_now'}.nc"
            inputs = drought_inputs(year, months, whole) if kind == "spei" else temp_inputs(year, months)
            wanted[name] = (DROUGHT_SET if kind == "spei" else TEMP_SET, inputs)
        wait = max(0.0, float(s.get("cds_wait_minutes", QUEUE_WAIT) or 0)) * 60
        got, failed, left = cds_run(self, raw_dir, queue, wanted, token, wait)
        if not (raw_dir / COUNTRIES_FILE).exists() and not (last and (last / COUNTRIES_FILE).exists()):
            self.get(COUNTRIES_URL, raw_dir / COUNTRIES_FILE)
        if not got and not have:
            if left:
                raise ConnectorError(f"era5_drought: {len(left)} requests waiting at Copernicus (in its queue, or to send "
                                     "when the queue has room); the next refresh carries on (nothing to show until then)")
            raise ConnectorError("era5_drought: nothing fetched from the CDS: " + "; ".join(failed[:3]))
        waiting = f"; {len(left)} waiting in the CDS queue" if left else ""
        return f"Copernicus CDS ({', '.join(got) or 'nothing new'}{waiting})"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        countries = raw_dir / COUNTRIES_FILE
        if not countries.exists():
            raise ConnectorError(f"era5_drought: {COUNTRIES_FILE} is needed beside the grids (from {COUNTRIES_URL})")
        scratch = raw_dir.parent / f".{raw_dir.name}_unzipped"
        scratch.mkdir(exist_ok=True)
        try:
            rows = DatedRows()
            if any(p.name.startswith("spei") for p in raw_dir.iterdir()):
                rows = spei_rows(raw_dir, scratch, countries, crop_land(_home_of(raw_dir)), _from_year(), self.source_id)
            if any(p.name.startswith("temp") for p in raw_dir.iterdir()):
                rows.rows += temp_rows(raw_dir, scratch, countries, _from_year(), self.source_id).rows
            grid = spei_grid_rows(raw_dir, scratch) if any(p.name.startswith("spei") for p in raw_dir.iterdir()) else []
        finally:
            for p in scratch.glob("*"):
                p.unlink(missing_ok=True)
            scratch.rmdir()
        if grid:  # the drought index on squares, for the map's Weather by month layer
            con.execute("CREATE TABLE wg (measure VARCHAR, year INTEGER, month INTEGER, band INTEGER, width INTEGER, "
                        "height INTEGER, band_rows INTEGER, scale DOUBLE, grid BLOB)")
            for i in range(0, len(grid), 500):
                con.executemany("INSERT INTO wg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", grid[i:i + 500])
            self.history_queries = {"weather_grids": "SELECT * FROM wg"}
        found = {r[2] for r in rows.rows}
        self.listed_indicators = spei_listed(self.source_id, found)
        if "pr_temp_anom" in found:
            self.listed_indicators.append(indicator(
                "pr_temp_anom", "Temperature against usual for the month",
                "The country's mean temperature that month (ERA5, over its land) minus its mean for the same month over "
                "1991-2020, in degrees C.", "°C", "climate", self.source_id, "pr_temp_anom", decimals=2, frequency="M",
                bounds=(-20, 20)))
        if not rows:
            self.may_be_empty = True
            return EMPTY_OBSERVATIONS
        return rows.stage(con, self.source_id, vintage)


class SPEIBase(Connector):
    source_id = "speibase"
    manual = True
    switch = "drought_fetch"

    def default_release(self, fetched_at: datetime) -> str:
        return "2.11"

    def release_from_files(self, files: list[Path]) -> str | None:
        return "2.11"

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError("speibase: saved by hand (spei03.nc and spei12.nc from https://spei.csic.es/database.html "
                             "into var\\manual\\speibase)")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        countries = raw_dir / COUNTRIES_FILE
        if not countries.exists():
            home = _home_of(raw_dir)
            found = sorted(home.glob(f"raw/*/*/*/{COUNTRIES_FILE}")) if home else []
            if not found:
                raise ConnectorError(f"speibase: {COUNTRIES_FILE} is needed; refresh any source that brings it "
                                     "(era5_drought, ookla, koppen_beck) once, then load again")
            countries = found[-1]
        scratch = raw_dir.parent / f".{raw_dir.name}_unzipped"
        scratch.mkdir(exist_ok=True)
        try:
            rows = spei_rows(raw_dir, scratch, countries, crop_land(_home_of(raw_dir)), _from_year(), self.source_id)
        finally:
            for p in scratch.glob("*"):
                p.unlink(missing_ok=True)
            scratch.rmdir()
        self.listed_indicators = spei_listed(self.source_id, {r[2] for r in rows.rows})
        return rows.stage(con, self.source_id, vintage)


# ============================================================================= WFP market prices (HDX)
HDX = "https://data.humdata.org/api/3/action/"
# No fl= field list: with one, CKAN answers from its search index, where groups are bare names and
# resources are left out, instead of the full records read below.
WFP_SEARCH = HDX + "package_search?q=name:wfp-food-prices-for-*&rows=500"
STAPLE_CATEGORIES = ("cereals and tubers", "pulses and nuts", "oil and fats", "miscellaneous food")
STAPLE_WORDS = re.compile(r"\b(maize|wheat|rice|sorghum|millet|bread|flour|teff|cassava|beans|lentils|oil|potatoes|barley)\b", re.I)
FUEL_WORDS = re.compile(r"\b(fuel|petrol|gasoline|diesel|kerosene)\b", re.I)
WFP_FILE = re.compile(r"^wfp_food_prices_([a-z]{3})\.csv$", re.I)


def wfp_changes(text: str) -> dict[tuple[str, date], list[float]]:
    """(kind, month) -> each market-commodity's 12-month change (%) that month, kind 'staple' or 'fuel'. Rows
    are WFP's HDX CSV (a header row, often a second row of HXL tags starting with '#')."""
    rdr = csv.DictReader(io.StringIO(text))
    series: dict[tuple[str, str, str, str], dict[date, float]] = defaultdict(dict)
    for r in rdr:
        d = (r.get("date") or "").strip()
        if not d or d.startswith("#"):
            continue
        try:
            day = date.fromisoformat(d[:10])
        except ValueError:
            continue
        if (r.get("pricetype") or "Retail").strip().lower() != "retail":
            continue
        cat, com = (r.get("category") or "").lower(), r.get("commodity") or ""
        kind = "fuel" if FUEL_WORDS.search(com) or "non-food" in cat and FUEL_WORDS.search(cat) else \
            "staple" if cat in STAPLE_CATEGORIES and STAPLE_WORDS.search(com) else None
        price = num(r.get("price"))
        if not kind or price is None or price <= 0:
            continue
        key = (kind, r.get("market") or "", com, r.get("unit") or "")
        series[key][date(day.year, day.month, 1)] = price
    out: dict[tuple[str, date], list[float]] = defaultdict(list)
    for (kind, *_rest), s in series.items():
        for d, p in s.items():
            b = s.get(date(d.year - 1, d.month, 1))
            if b:
                ch = 100 * (p / b - 1)
                if -95 < ch < 5000:
                    out[(kind, d)].append(ch)
    return out


class WFPPrices(Connector):
    source_id = "wfp_prices"
    switch = "food_prices_fetch"
    keeps_files = True
    fetch_every_days = 30

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        r = self.client.get(WFP_SEARCH, timeout=120)
        if r.status_code != 200:
            raise ConnectorError(f"wfp_prices: HDX search answered HTTP {r.status_code}")
        pkgs = (r.json().get("result") or {}).get("results") or []
        n = 0
        for p in pkgs:
            if not isinstance(p, dict):
                continue
            groups = [g.get("name", "") if isinstance(g, dict) else str(g) for g in p.get("groups") or []]
            iso = next((g.upper() for g in groups if len(g) == 3), None)
            res = next((x for x in p.get("resources") or [] if isinstance(x, dict)
                        and str(x.get("url", "")).lower().endswith(".csv")
                        and "quickchart" not in (x.get("name") or "").lower() and "quickchart" not in str(x.get("url")).lower()), None)
            if not iso or not res:
                continue
            try:
                self.get(res["url"], raw_dir / f"wfp_food_prices_{iso.lower()}.csv")
                n += 1
            except (httpx.HTTPError, ConnectorError) as exc:
                log.warning("wfp_prices: %s not fetched (%s)", iso, exc)
            time.sleep(1)
        if not n:
            raise ConnectorError(f"wfp_prices: no country price files found on HDX ({len(pkgs)} datasets listed)")
        return f"HDX WFP food prices ({n} countries)"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows = DatedRows()
        for p in sorted(raw_dir.iterdir()):
            m = WFP_FILE.match(p.name)
            if not m:
                continue
            ch = wfp_changes(p.read_text(encoding="utf-8-sig", errors="replace"))
            for (kind, d), vals in ch.items():
                if len(vals) >= (3 if kind == "staple" else 1):
                    rows.add("iso3", m[1].upper(), f"pr_{kind}_yoy", d, round(statistics.median(vals), 2), freq="M")
        if not rows:
            raise ConnectorError(f"wfp_prices: no prices read from {raw_dir}")
        found = {r[2] for r in rows.rows}
        self.listed_indicators = [i for i in (
            indicator("pr_staple_yoy", "Staple food prices, change over 12 months (WFP markets)",
                      "The middle of the 12-month price changes of every market's staples (cereals, tubers, pulses, oil, "
                      "bread) that WFP priced that month, in local currency.", "%", "prices", self.source_id, "pr_staple_yoy",
                      decimals=1, frequency="M", bounds=(-95, 5000)),
            indicator("pr_fuel_yoy", "Fuel prices, change over 12 months (WFP markets)",
                      "The middle of the 12-month price changes of petrol, diesel and kerosene in the markets WFP follows.",
                      "%", "prices", self.source_id, "pr_fuel_yoy", decimals=1, frequency="M", bounds=(-95, 5000)),
        ) if i["id"] in found]
        return rows.stage(con, self.source_id, vintage)


# ============================================================================= Ethnic Power Relations
EPR_PAGE = "https://icr.ethz.ch/data/epr/core/"
EPR_FALLBACK = "https://icr.ethz.ch/data/epr/core/EPR-2021.csv"
EPR_LINK = re.compile(r"(EPR-(\d{4})\.csv)", re.I)
EXCLUDED = {"POWERLESS", "DISCRIMINATED", "SELF-EXCLUSION"}


def epr_rows(text: str, country_of) -> tuple[Rows, set[str]]:
    """Share of people (%) in groups shut out of power, and how many such groups, by country and year."""
    share: dict[tuple[str, int], float] = defaultdict(float)
    count: dict[tuple[str, int], int] = defaultdict(int)
    known: set[tuple[str, int]] = set()
    unmatched: set[str] = set()
    for r in csv.DictReader(io.StringIO(text)):
        name = (r.get("statename") or "").strip()
        y0, y1 = num(r.get("from")), num(r.get("to"))
        if not name or y0 is None or y1 is None:
            continue
        for y in range(int(y0), int(y1) + 1):
            e = country_of(name, date(y, 7, 1))
            if not e:
                unmatched.add(name)
                continue
            known.add((e, y))
            if (r.get("status") or "").strip().upper() in EXCLUDED:
                share[(e, y)] += 100 * (num(r.get("size")) or 0)
                count[(e, y)] += 1
    rows = Rows()
    for e, y in known:
        rows.add("iso3", e, "pr_epr_excluded_share", y, round(min(100.0, share.get((e, y), 0.0)), 2))
        rows.add("iso3", e, "pr_epr_excluded_groups", y, float(count.get((e, y), 0)))
    return rows, unmatched


class EPR(Connector):
    source_id = "epr"
    switch = "epr_fetch"
    fetch_every_days = 180

    def default_release(self, fetched_at: datetime) -> str:
        return str(fetched_at.year)

    def release_from_files(self, files: list[Path]) -> str | None:
        for f in files:
            m = EPR_LINK.search(f.name)
            if m:
                return m[2]
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        url = EPR_FALLBACK
        try:
            page = self.client.get(EPR_PAGE, timeout=60)
            links = sorted({(int(m[2]), m[1]) for m in EPR_LINK.finditer(page.text)}) if page.status_code == 200 else []
            if links:
                url = EPR_PAGE + links[-1][1]
        except httpx.HTTPError as exc:
            log.info("epr: the downloads page did not answer (%s); trying %s", exc, EPR_FALLBACK)
        self.get(url, raw_dir / url.rsplit("/", 1)[-1])
        return url

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        from worldmodel_contract import catalogue

        files = sorted(p for p in raw_dir.iterdir() if p.suffix.lower() == ".csv")
        if not files:
            raise ConnectorError(f"epr: no EPR CSV in {raw_dir}")
        rows, unmatched = epr_rows(files[-1].read_text(encoding="utf-8-sig", errors="replace"), catalogue.country_by_name)
        if unmatched:
            log.warning("epr: %s country names not matched, left out: %s", len(unmatched), ", ".join(sorted(unmatched)[:30]))
        if not rows:
            raise ConnectorError("epr: no groups read; the CSV layout may have changed")
        self.listed_indicators = [
            indicator("pr_epr_excluded_share", "People in ethnic groups shut out of power",
                      "Share of the population in politically relevant ethnic groups that are powerless, discriminated "
                      "against or have excluded themselves from central power (Ethnic Power Relations).", "%", "governance",
                      self.source_id, "pr_epr_excluded_share", decimals=1, bounds=(0, 100)),
            indicator("pr_epr_excluded_groups", "Ethnic groups shut out of power",
                      "How many politically relevant ethnic groups are powerless, discriminated against or self-excluded "
                      "(Ethnic Power Relations).", "groups", "governance", self.source_id, "pr_epr_excluded_groups",
                      decimals=0, bounds=(0, 100)),
        ]
        return rows.stage(con, self.source_id, vintage)
