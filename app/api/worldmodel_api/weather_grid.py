"""Weather by month on half-degree squares (the main map's Weather by month layer and the square card):
map tiles for one measure, year and month from the weather_grids table (ERA5 monthly means, the SPEI-3
drought index), and one square's every month and year with its 1991-2020 normal.

How squares are coloured (show):
  normal  against the month's 1991-2020 normal: amounts (rain, snow, sunshine) as a share of it, dry brown
          to wet blue; levels (temperature, soil moisture) as the difference, cold blue to hot red or dry
          brown to wet green; the drought index is already against usual
  value   the month's own figure on a fixed scale per measure

When the grids are not loaded (no Copernicus key, or the CDS still has the years queued), the square card
asks Open-Meteo's archive (ERA5, the same reanalysis) for that one square, from 1991, and keeps it.
"""

from __future__ import annotations

import calendar
import io
import json
import logging
import math
import threading
import time
import zlib
from collections import OrderedDict, defaultdict
from datetime import UTC, date, datetime
from typing import Callable

import numpy as np
from worldmodel_contract import local
from worldmodel_contract import weather_grid as WG

log = logging.getLogger(__name__)

Q = Callable[[str, list], list[dict]]
TILE = 256
SHOWS = ("normal", "value")
ALPHA = 0.8
OM_FIELDS = {"rain": "precipitation_sum", "temp": "temperature_2m_mean", "snow": "snowfall_sum",
             "sun": "sunshine_duration", "soil": "soil_moisture_0_to_7cm_mean", "wind": "wind_speed_10m_mean",
             "humid": "relative_humidity_2m_mean"}
OM_KEEP_DAYS = 20          # an Open-Meteo square is topped up with the newest days after this many days

# Colour stops (position from 0 to 1, colour) and the range each scale spans, per measure and show.
BROWN_BLUE = [(0, "#8c510a"), (0.25, "#d8b365"), (0.5, "#f5f5f0"), (0.75, "#67a9cf"), (1, "#08306b")]
BLUE_RED = [(0, "#2166ac"), (0.25, "#92c5de"), (0.5, "#f7f7f7"), (0.75, "#f4a582"), (1, "#b2182b")]
BROWN_GREEN = [(0, "#8c510a"), (0.25, "#dfc27d"), (0.5, "#f5f5f0"), (0.75, "#80cdc1"), (1, "#01665e")]
BLUES = [(0, "#eef4fa"), (0.3, "#9ecae1"), (0.6, "#3182bd"), (1, "#08306b")]
SNOWS = [(0, "#f4f0fa"), (0.4, "#bcbddc"), (0.7, "#807dba"), (1, "#3f007d")]
SUNS = [(0, "#4d4d4d"), (0.35, "#b08b3a"), (0.7, "#f0b323"), (1, "#fff3a0")]
WINDS = [(0, "#f7fcfd"), (0.35, "#9ebcda"), (0.7, "#8856a7"), (1, "#4d004b")]
HUMIDS = [(0, "#fff7bc"), (0.4, "#d9f0a3"), (0.7, "#41b6c4"), (1, "#253494")]
SOILS = [(0, "#a6611a"), (0.35, "#dfc27d"), (0.65, "#80cdc1"), (1, "#01665e")]
# measure -> show -> (stops, low, high, how: "ratio" log2 of value/normal, "diff" value-normal, "plain", "sqrt")
SCALES: dict[str, dict[str, tuple]] = {
    "rain": {"normal": (BROWN_BLUE, 0.25, 4.0, "ratio"), "value": (BLUES, 0, 400, "sqrt")},
    "snow": {"normal": (BROWN_BLUE, 0.25, 4.0, "ratio"), "value": (SNOWS, 0, 200, "sqrt")},
    "sun": {"normal": (list(reversed([(1 - p, c) for p, c in BROWN_BLUE])), 0.6, 1 / 0.6, "ratio"), "value": (SUNS, 0, 400, "plain")},
    "temp": {"normal": (BLUE_RED, -5, 5, "diff"), "value": (BLUE_RED, -30, 40, "plain")},
    "soil": {"normal": (BROWN_GREEN, -12, 12, "diff"), "value": (SOILS, 0, 50, "plain")},
    "wind": {"normal": (list(reversed([(1 - p, c) for p, c in BLUE_RED])), -6, 6, "diff"), "value": (WINDS, 0, 40, "plain")},
    "humid": {"normal": (BROWN_GREEN, -15, 15, "diff"), "value": (HUMIDS, 20, 100, "plain")},
    "drought": {"normal": (BROWN_BLUE, -2.5, 2.5, "plain"), "value": (BROWN_BLUE, -2.5, 2.5, "plain")},
}
# Amounts this small (both the month and its normal) are left clear: deserts in the dry season, snow in the tropics.
CLEAR_UNDER = {"rain": 2.0, "snow": 1.0, "sun": 5.0}

_lock = threading.Lock()
_meta: dict[str, dict] = {}
_bands: OrderedDict = OrderedDict()
_tiles: OrderedDict = OrderedDict()
_squares: OrderedDict = OrderedDict()
BANDS_KEPT = 400   # bands of 40 x 720 numbers (~58 kB each)


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _ramp(stops: list[tuple[float, str]]) -> np.ndarray:
    """256 colours along the stops."""
    xs = np.array([p for p, _ in stops])
    cs = np.array([_hex(c) for _, c in stops], dtype=float)
    t = np.linspace(0, 1, 256)
    return np.stack([np.interp(t, xs, cs[:, i]) for i in range(3)], axis=1).astype(np.uint8)


def meta(q: Q, build: str) -> dict:
    """measure -> first and last year, last month held, and which months have a normal; kept for the build."""
    with _lock:
        if build in _meta:
            return _meta[build]
    try:
        got = q("""SELECT measure, min(year) FILTER (WHERE year > 0) AS first, max(year * 100 + month) FILTER (WHERE year > 0) AS last,
                          list(DISTINCT month) FILTER (WHERE year = 0) AS normals, count(DISTINCT year) FILTER (WHERE year > 0) AS years,
                          any_value(source_id) AS source_id, max(vintage) AS vintage
                   FROM weather_grids GROUP BY measure""", [])
    except Exception:  # noqa: BLE001 - warehouses before 1.25.0
        got = []
    out = {r["measure"]: {"first": r["first"], "last": f"{r['last'] // 100}-{r['last'] % 100:02d}" if r["last"] else None,
                          "years": r["years"], "normals": sorted(r["normals"] or []), "source_id": r["source_id"],
                          "vintage": r["vintage"]} for r in got if r["measure"] in WG.MEASURES}
    with _lock:
        _meta.clear()
        _meta[build] = out
    return out


def choices(q: Q, build: str) -> dict:
    """What the layer can show, with each measure's years and key."""
    info = meta(q, build)
    measures = []
    for k, m in WG.MEASURES.items():
        i = info.get(k)
        measures.append({"id": k, "name": m["name"], "unit": m["unit"], "about": m["about"], "kind": m["kind"],
                         "loaded": bool(i), "first": i["first"] if i else None, "last": i["last"] if i else None,
                         "normals": len(i["normals"]) == 12 if i else False,
                         "keys": {s: key(k, s) for s in SHOWS}})
    vintage = max((i["vintage"] or "" for i in info.values()), default="") or None
    return {"loaded": bool(info), "measures": measures, "vintage": vintage,
            "source": "ERA5 monthly means, Copernicus Climate Change Service (CC BY 4.0)",
            "note": None if info else ("Not loaded yet: with a Copernicus key (Settings > Keys, the same one as drought), "
                                       "a refresh asks for the years from 1991 (the first fill takes about three refreshes). "
                                       "Until then a clicked square is read from Open-Meteo.")}


def key(measure: str, show: str) -> dict:
    """The key under the map: the colour stops with labels at the ends and middle."""
    stops, lo, hi, how = SCALES[measure][show]
    unit = WG.MEASURES[measure]["unit"]
    if how == "ratio":
        labels = [f"{round(lo * 100)}% of normal", "normal", f"{round(hi * 100)}%"]
    elif how == "diff":
        u = "°C" if unit == "°C" else " km/h" if unit == "km/h" else " points"
        labels = [f"{lo:+g}{u}", "normal", f"{hi:+g}{u}"]
    elif measure == "drought":
        labels = ["-2.5 extreme drought", "0 usual", "+2.5 very wet"]
    else:
        labels = [f"{lo:g} {unit}", f"{(lo + hi) / 2:g}" if how == "plain" else f"{hi / 4:g}", f"{hi:g}+ {unit}"]
    return {"stops": [{"at": p, "colour": c} for p, c in stops], "labels": labels}


def _band(q: Q, build: str, measure: str, year: int, month: int, b: int) -> tuple[np.ndarray | None, float]:
    """One band as numbers (NaN for none), the last BANDS_KEPT kept."""
    k = (build, measure, year, month, b)
    with _lock:
        if k in _bands:
            _bands.move_to_end(k)
            return _bands[k]
    got = q("SELECT grid, scale FROM weather_grids WHERE measure = ? AND year = ? AND month = ? AND band = ?",
            [measure, year, month, b])
    if got:
        g = np.frombuffer(zlib.decompress(bytes(got[0]["grid"])), dtype="<i2").reshape(WG.BAND_ROWS, WG.WIDTH)
        arr = np.where(g == WG.NO_DATA, np.nan, g.astype("float32") * float(got[0]["scale"]))
        out = (arr, float(got[0]["scale"]))
    else:
        out = (None, 1.0)
    with _lock:
        _bands[k] = out
        while len(_bands) > BANDS_KEPT:
            _bands.popitem(last=False)
    return out


def _values(q: Q, build: str, measure: str, year: int, month: int, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """Values at grid rows x cols (2-D, NaN for none)."""
    out = np.full((len(rows), len(cols)), np.nan, dtype="float32")
    for b in np.unique(rows // WG.BAND_ROWS):
        arr, _ = _band(q, build, measure, year, month, int(b))
        if arr is None:
            continue
        sel = np.where(rows // WG.BAND_ROWS == b)[0]
        out[sel] = arr[rows[sel] - b * WG.BAND_ROWS][:, cols]
    return out


def _tile_rows_cols(z: int, x: int, y: int) -> tuple[np.ndarray, np.ndarray]:
    """Grid rows and columns under a Web Mercator tile's pixels."""
    n = 2 ** z
    x %= n
    lon = (x * TILE + np.arange(TILE) + 0.5) / (TILE * n) * 360 - 180
    py = (y * TILE + np.arange(TILE) + 0.5) / (TILE * n)
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * py))))
    rows = np.clip(np.rint((90 - lat) / WG.CELL).astype(int), 0, WG.HEIGHT - 1)
    cols = np.rint(np.mod(lon, 360) / WG.CELL).astype(int) % WG.WIDTH
    return rows, cols


def position(measure: str, show: str, v: np.ndarray, normal: np.ndarray | None) -> np.ndarray:
    """Where each value sits on its colour scale, 0 to 1 (NaN: left clear)."""
    _stops, lo, hi, how = SCALES[measure][show]
    with np.errstate(invalid="ignore", divide="ignore"):
        if how == "ratio":
            if normal is None:
                return np.full(v.shape, np.nan)
            small = CLEAR_UNDER.get(measure, 0.0)
            r = np.where(normal >= small, v / np.maximum(normal, 1e-9), np.where(v >= small, hi, np.nan))
            t = (np.log2(np.clip(r, lo, hi)) - math.log2(lo)) / (math.log2(hi) - math.log2(lo))
        elif how == "diff":
            if normal is None:
                return np.full(v.shape, np.nan)
            t = (np.clip(v - normal, lo, hi) - lo) / (hi - lo)
        elif how == "sqrt":
            t = np.sqrt(np.clip(v, lo, hi) - lo) / math.sqrt(hi - lo)
            t = np.where(v < CLEAR_UNDER.get(measure, 0.0), np.nan, t)
        else:
            t = (np.clip(v, lo, hi) - lo) / (hi - lo)
            if measure in CLEAR_UNDER:
                t = np.where(v < CLEAR_UNDER[measure], np.nan, t)
        return np.where(np.isfinite(v), t, np.nan)


def tile(q: Q, build: str, z: int, x: int, y: int, measure: str, year: int, month: int, show: str = "normal") -> bytes | None:
    """A 256-pixel PNG tile of one measure, year and month; None when that measure is not loaded."""
    info = meta(q, build).get(measure)
    if not info:
        return None
    k = (build, z, x % (2 ** z), y, measure, year, month, show)
    with _lock:
        if k in _tiles:
            _tiles.move_to_end(k)
            return _tiles[k]
    rows, cols = _tile_rows_cols(z, x, y)
    v = _values(q, build, measure, year, month, rows, cols)
    normal = None
    if show == "normal" and SCALES[measure]["normal"][3] in ("ratio", "diff"):
        normal = _values(q, build, measure, WG.NORMAL_YEAR, month, rows, cols) if month in info["normals"] else None
    t = position(measure, show, v, normal)
    rgba = np.zeros((TILE, TILE, 4), dtype=np.uint8)
    ok = np.isfinite(t)
    pal = _ramp(SCALES[measure][show][0])
    idx = np.clip(np.nan_to_num(t) * 255, 0, 255).astype(int)
    rgba[..., :3] = pal[idx]
    rgba[..., 3] = np.where(ok, int(255 * ALPHA), 0)
    png = _png(rgba)
    with _lock:
        _tiles[k] = png
        while len(_tiles) > 1500:
            _tiles.popitem(last=False)
    return png


def _png(rgba: np.ndarray) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG", compress_level=6)
    return buf.getvalue()


# ----------------------------------------------------------------------------- one square
def square(q: Q, build: str, lat: float, lon: float, measure: str, online: bool = True) -> dict:
    """One square's every month and year of a measure, with the 1991-2020 normal: from the grids, else
    (not loaded) from Open-Meteo for this square."""
    r, c = WG.row_col(lat, lon)
    clat, clon = WG.centre(r, c)
    m = WG.MEASURES[measure]
    base = {"measure": measure, "name": m["name"], "unit": m["unit"], "about": m["about"], "kind": m["kind"],
            "lat": clat, "lon": clon, "size_deg": WG.CELL, "km": round(WG.CELL * 111.2), "km_across": round(WG.CELL * 111.2 * math.cos(math.radians(clat)))}
    info = meta(q, build).get(measure)
    if info:
        k = (build, measure, r, c)
        with _lock:
            if k in _squares:
                return _squares[k]
        b = r // WG.BAND_ROWS
        got = q("SELECT year, month, grid, scale FROM weather_grids WHERE measure = ? AND band = ? ORDER BY year, month", [measure, b])
        years: dict[int, list] = defaultdict(lambda: [None] * 12)
        normal: list = [None] * 12
        for g in got:
            a = np.frombuffer(zlib.decompress(bytes(g["grid"])), dtype="<i2").reshape(WG.BAND_ROWS, WG.WIDTH)
            v = int(a[r - b * WG.BAND_ROWS, c])
            val = None if v == WG.NO_DATA else round(v * float(g["scale"]), 2)
            if g["year"] == WG.NORMAL_YEAR:
                normal[g["month"] - 1] = val
            else:
                years[g["year"]][g["month"] - 1] = val
        out = {**base, "from": "grid", "source": "ERA5 monthly means (Copernicus, CC BY 4.0)",
               "years": {str(y): v for y, v in sorted(years.items()) if any(x is not None for x in v)},
               "normal": normal if any(x is not None for x in normal) else None, "last": info["last"]}
        with _lock:
            _squares[k] = out
            while len(_squares) > 300:
                _squares.popitem(last=False)
        return out
    if measure not in OM_FIELDS:
        return {**base, "from": None, "years": {}, "normal": None,
                "note": "The drought index on squares comes with the drought source (Copernicus key); not loaded yet."}
    if not online:
        return {**base, "from": None, "years": {}, "normal": None, "note": "Not loaded yet."}
    try:
        monthly = om_square(clat, clon)
    except Exception as exc:  # noqa: BLE001 - shown on the card
        return {**base, "from": None, "years": {}, "normal": None,
                "note": f"The grids are not loaded yet and Open-Meteo could not be read ({exc})."}
    return {**base, **_from_monthly(monthly, measure), "from": "open-meteo",
            "source": "ERA5 through Open-Meteo's archive, for this square only (the grids are not loaded yet)"}


def _from_monthly(monthly: dict, measure: str) -> dict:
    """years and normal for one measure from an Open-Meteo square's months ({"YYYY-MM": {measure: value}})."""
    years: dict[int, list] = defaultdict(lambda: [None] * 12)
    for ym, vals in monthly.items():
        v = vals.get(measure)
        if v is not None:
            years[int(ym[:4])][int(ym[5:7]) - 1] = v
    normal = []
    for i in range(12):
        got = [years[y][i] for y in range(WG.NORMAL_YEARS[0], WG.NORMAL_YEARS[1] + 1) if y in years and years[y][i] is not None]
        normal.append(round(sum(got) / len(got), 2) if len(got) >= WG.NORMAL_NEEDS else None)
    last = max(monthly) if monthly else None
    return {"years": {str(y): v for y, v in sorted(years.items())}, "normal": normal if any(x is not None for x in normal) else None,
            "last": last}


def _om_dir():
    d = local.home() / "live" / "weather_squares"
    d.mkdir(parents=True, exist_ok=True)
    return d


def monthly_from_daily(daily: dict) -> dict:
    """Open-Meteo's daily figures as months: rain and snow summed (cm of snow taken as mm of water),
    sunshine summed in hours, temperature and soil moisture averaged. A month needs 25 days."""
    days = daily.get("time") or []
    acc: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for k, field in OM_FIELDS.items():
        for d, v in zip(days, daily.get(field) or []):
            if v is not None:
                acc[d[:7]][k].append(float(v))
    out: dict[str, dict] = {}
    for ym, by in acc.items():
        n_days = calendar.monthrange(int(ym[:4]), int(ym[5:7]))[1]
        row = {}
        for k, vals in by.items():
            if len(vals) < min(25, n_days):
                continue
            if k == "rain":
                row[k] = round(sum(vals), 1)
            elif k == "snow":
                row[k] = round(sum(vals), 1)  # cm of fresh snow is about the same number of mm of water (a tenth of its depth)
            elif k == "sun":
                row[k] = round(sum(vals) / 3600, 1)
            elif k in ("temp", "wind", "humid"):
                row[k] = round(sum(vals) / len(vals), 2)
            else:
                row[k] = round(sum(vals) / len(vals) * 100, 1)
        if row:
            out[ym] = row
    return out


def om_square(lat: float, lon: float, get=None, today: date | None = None) -> dict:
    """Months since 1991 for one square from Open-Meteo, kept on disk and topped up with the newest days."""
    from worldmodel_api import regionwatch as RW

    get = get or RW._get
    today = today or datetime.now(UTC).date()
    f = _om_dir() / f"{lat:.2f}_{lon:.2f}.json"
    kept = {}
    try:
        kept = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        kept = {}
    months = kept.get("months") or {}
    if months and time.time() - kept.get("at", 0) < OM_KEEP_DAYS * 86400:
        return months
    start = date(WG.NORMAL_YEARS[0], 1, 1)
    if months:  # top up from the start of the newest month kept (it may have been part of a month)
        last = max(months)
        start = date(int(last[:4]), int(last[5:7]), 1)
    fields = ",".join(OM_FIELDS.values())
    RW.om_spend(RW.om_weight((today - start).days + 1, len(OM_FIELDS)))
    r = get(RW.ARCHIVE, {"latitude": lat, "longitude": lon, "start_date": start.isoformat(), "end_date": today.isoformat(),
                         "daily": fields, "timezone": "GMT", "models": "era5"})
    if getattr(r, "status_code", 0) == 429:
        RW.om_spend(0, status=429, check=False)
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"Open-Meteo answered {getattr(r, 'status_code', '?')}")
    new = monthly_from_daily(r.json().get("daily") or {})
    months.update(new)
    try:
        f.write_text(json.dumps({"at": time.time(), "lat": lat, "lon": lon, "months": months}), encoding="utf-8")
    except OSError as exc:
        log.warning("weather squares: could not keep %s (%s)", f.name, exc)
    return months
