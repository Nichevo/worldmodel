"""More forecasts: other diseases week by week, big quakes, conflicts getting worse, crop stress and
port traffic.

They work like the other forecasts (event_models.py hands these families on to here): each is made
again from the past to see how it would have done (a back-test), saved when it is made with its
reasons, and checked when its figure comes in. Each has to beat a plain guess to earn a good record.

    weekly    COVID (wastewater, tests, admissions), measles, dengue, whooping cough and norovirus,
              1, 2 and 4 weeks ahead, wherever the app keeps them by week. No regular season to lean
              on, so: the latest week plus a share of the last two weeks' trend, on a log scale (the
              share learned per measure from the back-test); the 80% range from the back-test's misses.
              Plain guess: same as last week.
    quake     the chance of a quake of magnitude 6 or more in or near a country (within about 100 km of
              its coast or border) next month. Logistic regression on every country-month since 1990:
              how often the area has had one since 1976, and whether it had one in the last 3 and 12
              months (big quakes cluster). From the map's quakes (and the live USGS feed).
              Plain guess: the area's own base rate.
    crisis    the chance that International Crisis Group's CrisisWatch rates a country "Deteriorated"
              next month, for every country it covers. Logistic regression on every country-month:
              last month's rating, how many of the last 12 months were Deteriorated, a conflict risk
              alert, and deaths in fighting (level and change). Plain guess: the base rate.
    crop      crop health (NOAA's Vegetation Health Index, the middle province over each crop's land)
              in 4 weeks, for the main growers kept on the Crop health board. VHI is measured against
              the same week of past years, so it drifts back toward 50: a fitted pull back plus the
              last 4 weeks' trend. Plain guesses: same as now, and 50 (a usual week).
    port      how busy a port will be 2 weeks after the latest week, against its normal for that week
              (ship calls, IMF PortWatch; normal from traffic_weekly). Busy or quiet spells fade: the
              share of this week's and last week's gap still there two weeks on is fitted on every port's
              weeks (most of a week's gap is noise, so it is small). Plain guesses: same as now, and normal.
    downturn  the chance that a country's economy shrinks next year (yearly real GDP growth below 0), for
              every country with yearly growth figures, so the trouble-ahead odds reach the countries
              without the quarterly figures the recession odds need. Logistic regression on every
              country-year since 1980: this year's and last year's growth, the country's usual growth
              (last 10 years), inflation (on a log scale) and the world's middle growth that year.
              Back-test: each of the last 15 years, fitted only on years whose outcome was known by
              then. Plain guess: the base rate (the share of country-years that shrank).
"""

from __future__ import annotations

import logging
import math
import statistics
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta

import numpy as np

from worldmodel_api.econ_forecasts import _fmt, _q, mk, policy_fit, policy_inputs, policy_p, ym

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]

FAMILIES = ("weekly", "quake", "crisis", "crop", "port", "downturn", "nzcast")
ODDS = {"quake", "crisis", "downturn"}
HORIZONS = {"weekly": (1, 2, 4), "quake": (1,), "crisis": (1,), "crop": (4,), "port": (2,), "downturn": (1,), "nzcast": (1, 2)}
HORIZON_UNIT = {"weekly": "weeks", "quake": "months", "crisis": "months", "crop": "weeks", "port": "weeks", "downturn": "years", "nzcast": "months"}
BASES = {"weekly": ("last",), "quake": (), "crisis": (), "crop": ("last", "usual"), "port": ("last", "usual"), "downturn": (), "nzcast": ("usual",)}

DOWNTURN_FROM = 1980
DOWNTURN_SCORE_YEARS = 15

WEEKLY = ("covid_wastewater", "covid_pct_positive", "covid_admissions_per_100k", "measles_cases_weekly", "dengue_cases_weekly",
          "pertussis_cases_weekly", "norovirus_cases_weekly")
WEEKLY_SCORE_WEEKS = 104   # back-test: the last two years of weeks are scored ...
WEEKLY_YEARS = 8           # ... with the trend share learned on the weeks before them (back to this many years)
WEEKLY_SHARES = tuple(round(0.1 * i, 1) for i in range(10))
WEEKLY_DEFAULT = {"k": 0.0, "q": {1: (-0.4, 0.4), 2: (-0.6, 0.6), 4: (-0.9, 0.9)}}

QUAKE_MAG = 6.0
QUAKE_NEAR_DEG = 1.0       # "near": within about this many degrees (about 100 km) of the outline
QUAKE_FROM = 1976          # base rates count from here (the catalogue is near complete for 6+ since the 1970s)
QUAKE_FIT_FROM = 1990
QUAKE_SCORE_MONTHS = 120   # back-test: the last ten years of months
QUAKE_SAVE = 0.01          # outside key countries, saved only when the chance is at least this

CRISIS_SCORE_MONTHS = 48

CROP_DAYS = 28
PORT_WEEKS = 2
PORT_MIN_NORMAL = 30       # saved for ports with at least this many ship calls in a normal week
PORT_SCORE_WEEKS = 52


def _day(v) -> date:
    return v if isinstance(v, date) and not isinstance(v, datetime) else date.fromisoformat(str(v)[:10])


def _ols(X: list[list[float]], y: list[float]) -> list[float] | None:
    if len(y) < 30:
        return None
    A = np.c_[np.ones(len(y)), np.array(X, dtype=float)]
    w, *_ = np.linalg.lstsq(A, np.array(y, dtype=float), rcond=None)
    return [float(v) for v in w]


def _dot(w: list[float], x: list[float]) -> float:
    return w[0] + sum(a * b for a, b in zip(w[1:], x))


# ============================================================================= other diseases by week
def _weekly_series(q: Q, ind: str, since: date) -> dict[str, list[tuple[date, float]]]:
    from worldmodel_api import disease
    got = disease.weekly(q, ind, since=since)
    return {e: [(_day(d), float(v)) for d, v in pts if v is not None and v >= 0] for e, pts in got.items()}


def _offset(pts: list[tuple[date, float]]) -> float | None:
    vs = [v for _d, v in pts]
    m = sum(vs) / len(vs) if vs else 0
    return 0.1 * m if m > 0 else None


def weekly_point(by: dict[date, float], d0: date, h: int, k: float, off: float) -> tuple[float, float] | None:
    """(log forecast, log latest) h weeks after d0: the latest week plus a share k of the trend, fading each week."""
    got = [by.get(d0 - timedelta(days=7 * i)) for i in (0, 2)]
    if any(v is None for v in got):
        return None
    l0, l2 = (math.log(v + off) for v in got)
    trend = (l0 - l2) / 2
    return l0 + trend * sum(k ** i for i in range(1, h + 1)), l0


def _weekly_origins(series: dict[str, list[tuple[date, float]]], lo: date, hi: date):
    """(entity, by-day, d0, offset, scale) for every week in [lo, hi)."""
    for e, pts in series.items():
        off = _offset(pts)
        if off is None or len(pts) < 20:
            continue
        by = dict(pts)
        scale = max(_q([v for _d, v in pts], 0.9), off)
        for d0, _v in pts:
            if lo <= d0 < hi:
                yield e, by, d0, off, scale


def weekly_fit(series: dict, lo: date, hi: date) -> dict:
    """The trend share with the smallest misses (as shares of each series' high weeks) over weeks [lo, hi), and the
    10%/90% log misses per horizon. With too few weeks, no trend (same as last week)."""
    best, best_k = None, WEEKLY_DEFAULT["k"]
    origins = list(_weekly_origins(series, lo, hi))
    for k in WEEKLY_SHARES:
        miss, n = 0.0, 0
        for _e, by, d0, off, scale in origins:
            for h in HORIZONS["weekly"]:
                a = by.get(d0 + timedelta(days=7 * h))
                p = weekly_point(by, d0, h, k, off) if a is not None else None
                if p:
                    miss += abs(max(0.0, math.exp(p[0]) - off) - a) / scale
                    n += 1
        if n >= 100 and (best is None or miss / n < best - 1e-9):
            best, best_k = miss / n, k
    qs = {}
    for h in HORIZONS["weekly"]:
        errs = []
        for _e, by, d0, off, _s in origins:
            a = by.get(d0 + timedelta(days=7 * h))
            p = weekly_point(by, d0, h, best_k, off) if a is not None else None
            if p:
                errs.append(math.log(a + off) - p[0])
        qs[h] = (_q(errs, 0.1), _q(errs, 0.9)) if len(errs) >= 50 else WEEKLY_DEFAULT["q"][h]
    return {"k": best_k, "q": qs, "fitted": best is not None}


def weekly_pairs(series: dict, fit: dict, lo: date, hi: date) -> list[dict]:
    out = []
    for e, by, d0, off, scale in _weekly_origins(series, lo, hi):
        for h in HORIZONS["weekly"]:
            t = d0 + timedelta(days=7 * h)
            if t not in by:
                continue
            p = weekly_point(by, d0, h, fit["k"], off)
            if not p:
                continue
            lo_q, hi_q = fit["q"][h]
            out.append({"e": e, "h": h, "o": d0.isoformat(), "t": t.isoformat(), "f": max(0.0, math.exp(p[0]) - off),
                        "lo": max(0.0, math.exp(p[0] + lo_q) - off), "hi": max(0.0, math.exp(p[0] + hi_q) - off),
                        "a": by[t], "scale": scale, "base": {"last": by[d0]}})
    return out


def _weekly_label(q: Q, ind: str) -> tuple[str, str | None]:
    from worldmodel_contract import disease as D
    m = next((m for m in D.MEASURES if m["id"] == ind), None)
    if m:
        return m["label"], m.get("unit")
    got = q("SELECT name, unit FROM indicators WHERE indicator_id = ?", [ind])
    return (got[0]["name"], got[0]["unit"]) if got else (ind, None)


def weekly_backtest(q: Q, names: dict[str, str], table: Callable, today: date | None = None) -> dict | None:
    today = today or date.today()
    out = {}
    for ind in WEEKLY:
        series = _weekly_series(q, ind, date(today.year - WEEKLY_YEARS, 1, 1))
        last = max((pts[-1][0] for pts in series.values() if pts), default=None)
        if not last:
            continue
        cut = last - timedelta(days=7 * WEEKLY_SCORE_WEEKS)
        fit = weekly_fit(series, date(1900, 1, 1), cut - timedelta(days=28))
        pairs = weekly_pairs(series, fit, cut, last)
        if pairs:
            label, unit = _weekly_label(q, ind)
            out[ind] = {"label": label, "unit": unit, "trend_share": fit["k"], **table(pairs, HORIZONS["weekly"], ("last",), names)}
    return out or None


def weekly_now(q: Q, today: date | None = None) -> list[dict]:
    today = today or date.today()
    out = []
    for ind in WEEKLY:
        series = _weekly_series(q, ind, date(today.year - WEEKLY_YEARS, 1, 1))
        if not series:
            continue
        fit = weekly_fit(series, date(1900, 1, 1), today)
        if fit["fitted"] and fit["k"] == 0:  # no trend helps: the forecast is "same as last week", worth nothing to save
            continue
        unit = _weekly_label(q, ind)[1]
        for e, pts in series.items():
            off = _offset(pts)
            if off is None or len(pts) < 20 or pts[-1][0] < today - timedelta(days=21):
                continue
            by = dict(pts)
            d0, v0 = pts[-1]
            scale = max(_q([v for _d, v in pts], 0.9), off)
            prev = by.get(d0 - timedelta(days=14))
            for h in HORIZONS["weekly"]:
                p = weekly_point(by, d0, h, fit["k"], off)
                if not p:
                    continue
                lo_q, hi_q = fit["q"][h]
                why = [f"Latest week ({d0.isoformat()}): {_fmt(v0)} {unit or ''}".strip(),
                       f"Two weeks before: {_fmt(prev)}" if prev is not None else None,
                       f"Carries on {round(100 * fit['k'])}% of the recent trend each week (learned from past weeks)",
                       "Ranges from how far off it was in the past"]
                out.append({"family": "weekly", "measure": ind, "e": e, "h": h, "o": d0.isoformat(),
                            "t": (d0 + timedelta(days=7 * h)).isoformat(), "f": max(0.0, math.exp(p[0]) - off),
                            "lo": max(0.0, math.exp(p[0] + lo_q) - off), "hi": max(0.0, math.exp(p[0] + hi_q) - off),
                            "scale": scale, "base": {"last": v0}, "why": [w for w in why if w]})
    return out


def weekly_actuals(q: Q, m: str) -> dict:
    got = _weekly_series(q, m, date(date.today().year - 2, 1, 1))
    return {(e, d.isoformat()): v for e, pts in got.items() for d, v in pts}


# ============================================================================= big quakes near a country
_near: dict = {}


def _near_shapes():
    """(iso3, name, outline grown by QUAKE_NEAR_DEG) and a search tree over them."""
    if "tree" not in _near:
        from shapely import STRtree

        from worldmodel_api import spotting
        rows, _t = spotting._country_shapes()
        grown = []
        for iso, name, g in rows:
            if not iso:
                continue
            try:
                grown.append((iso, name, g.simplify(0.05).buffer(QUAKE_NEAR_DEG)))
            except Exception:  # noqa: BLE001 - a broken outline is skipped
                continue
        _near["rows"] = grown
        _near["tree"] = STRtree([r[2] for r in grown]) if grown else None
    return _near["rows"], _near["tree"]


def countries_near(lon: float, lat: float) -> list[str]:
    from shapely.geometry import Point
    rows, tree = _near_shapes()
    if tree is None:
        return []
    pt = Point(lon, lat)
    return [rows[i][0] for i in tree.query(pt) if rows[i][2].contains(pt)]


def big_quakes(q: Q, near: Callable[[float, float], list[str]] | None = None) -> dict[str, list[date]]:
    """Days of every quake of QUAKE_MAG or more near each country: the map's (since 1900) and the live feed's."""
    from worldmodel_api import event_models as EM
    near = near or countries_near
    seen, out = set(), defaultdict(list)
    quakes = [dict(r) for r in EM.catalogue(q) if r["mag"] >= QUAKE_MAG]
    try:
        for k, r in (EM._read(EM.QUAKES_FILE, {}).get("quakes") or {}).items():
            if (r.get("mag") or 0) >= QUAKE_MAG and r.get("t"):
                quakes.append({"id": k, "t": EM._ts(r["t"]), "mag": r["mag"], "lat": r["lat"], "lon": r["lon"]})
    except Exception as exc:  # noqa: BLE001 - no live file
        log.debug("no live quakes: %s", exc)
    for r in quakes:
        key = r.get("id") or (r["t"].date(), round(r["lat"], 1), round(r["lon"], 1))
        if key in seen:
            continue
        seen.add(key)
        for iso in near(r["lon"], r["lat"]):
            out[iso].append(r["t"].date() if isinstance(r["t"], datetime) else _day(r["t"]))
    return {e: sorted(ds) for e, ds in out.items()}


def _month_counts(days: list[date]) -> dict[int, int]:
    out: dict[int, int] = defaultdict(int)
    for d in days:
        out[d.year * 12 + d.month - 1] += 1
    return out


def quake_features(counts: dict[int, int], m: int) -> list[float]:
    """At the end of month m: the base rate's log odds (months with one since 1976), one in the last 3 months, in the last 12."""
    n = m - (QUAKE_FROM * 12) + 1
    hit = sum(1 for k in counts if QUAKE_FROM * 12 <= k <= m)
    base = (hit + 0.5) / (n + 1)
    return [math.log(base / (1 - base)), float(any(counts.get(m - i) for i in range(3))),
            float(any(counts.get(m - i) for i in range(12)))]


def quake_rows(by: dict[str, dict[int, int]], lo: int, hi: int) -> list[tuple[str, int, list[float], int]]:
    """(country, month, features at its end, a quake the month after) for months lo..hi-1."""
    return [(e, m, quake_features(c, m), int(c.get(m + 1, 0) > 0)) for e, c in by.items() for m in range(lo, hi)]


def quake_backtest(q: Q, names: dict[str, str], table: Callable, today: date | None = None) -> dict | None:
    today = today or date.today()
    by = {e: _month_counts(ds) for e, ds in big_quakes(q).items()}
    if not by:
        return None
    last = today.year * 12 + today.month - 2  # the last full month
    m = policy_fit([(x, y) for _e, _m, x, y in quake_rows(by, QUAKE_FIT_FROM * 12, last - QUAKE_SCORE_MONTHS)])
    if not m:
        return None
    pairs = [{"e": e, "h": 1, "o": ym(mo), "t": ym(mo + 1), "p": policy_p(m, x), "a": y,
              "base": 1 / (1 + math.exp(-x[0]))}
             for e, mo, x, y in quake_rows(by, last - QUAKE_SCORE_MONTHS, last)]
    return {"label": f"A quake of {QUAKE_MAG:g} or more in or near the country next month (chance)",
            **table(pairs, HORIZONS["quake"], (), names, odds=True)} if pairs else None


def quake_now(q: Q, today: date | None = None, keys: tuple[str, ...] = ()) -> list[dict]:
    today = today or date.today()
    quakes = big_quakes(q)
    by = {e: _month_counts(ds) for e, ds in quakes.items()}
    if not by:
        return []
    o = today.year * 12 + today.month - 1  # this month, so far
    m = policy_fit([(x, y) for _e, _m, x, y in quake_rows(by, QUAKE_FIT_FROM * 12, o - 1)])
    if not m:
        return []
    out = []
    for e, c in by.items():
        x = quake_features(c, o)
        p = policy_p(m, x)
        if p < QUAKE_SAVE and e not in keys:
            continue
        base = 1 / (1 + math.exp(-x[0]))
        last = quakes[e][-1]
        why = [f"Months with a quake of {QUAKE_MAG:g}+ in or near it since {QUAKE_FROM}: {100 * base:.1f}%",
               f"Last one: {last:%d %b %Y}",
               "One in the last 3 months raises the chance (big quakes cluster)" if x[1] else None]
        ins = policy_inputs(m, x, [("rate", "Share of months with one since %d" % QUAKE_FROM, f"{100 * base:.1f}%"),
                                   ("q3", "A big quake in the last 3 months", "yes" if x[1] else "no"),
                                   ("q12", "A big quake in the last 12 months", "yes" if x[2] else "no")])
        out.append({"family": "quake", "measure": f"m{QUAKE_MAG:g}_month", "e": e, "h": 1, "o": ym(o), "t": ym(o + 1),
                    "f": round(p, 4), "scale": 1.0, "base": {"rate": base}, "why": [w for w in why if w], "inputs": ins})
    return out


def quake_actuals(q: Q, rs: list[dict]) -> dict:
    by = {e: _month_counts(ds) for e, ds in big_quakes(q).items()}
    now = date.today()
    done = now.year * 12 + now.month - 1  # a month is settled once it is over
    out = {}
    for r in rs:
        t = mk(r["target"])
        if t < done:
            out[(r["entity"], r["target"])] = int(by.get(r["entity"], {}).get(t, 0) > 0)
    return out


# ============================================================================= CrisisWatch: getting worse
def crisis_panel(q: Q) -> dict[str, dict[int, str]]:
    """{country: {month: rating}} from the CrisisWatch events."""
    try:
        got = q("SELECT entity_id AS e, start_date AS d, subkind AS s FROM events WHERE kind = 'crisiswatch' AND entity_id IS NOT NULL")
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, dict[int, str]] = defaultdict(dict)
    rank = {"deteriorated": 3, "risk_alert": 2, "improved": 1, "resolution_opportunity": 1, "unchanged": 0}
    for r in got:
        d = _day(r["d"])
        k = d.year * 12 + d.month - 1
        if rank.get(r["s"] or "", -1) >= rank.get(out[r["e"]].get(k, ""), -1):
            out[r["e"]][k] = r["s"] or "unchanged"
    return out


def crisis_features(r: dict[int, str], deaths: dict[int, float], m: int) -> list[float]:
    d0 = deaths.get(m, 0.0)
    before = [deaths.get(m - i, 0.0) for i in (1, 2, 3)]
    return [float(r.get(m) == "deteriorated"), float(sum(r.get(m - i) == "deteriorated" for i in range(12))),
            float(r.get(m) == "risk_alert"), float(r.get(m) in ("improved", "resolution_opportunity")),
            math.log1p(d0), math.log1p(d0) - math.log1p(sum(before) / 3)]


def crisis_rows(panel, deaths, lo: int, hi: int) -> list[tuple[str, int, list[float], int]]:
    """(country, month, features, rated Deteriorated the month after) for countries listed in month m (lo..hi-1)."""
    return [(e, m, crisis_features(r, deaths.get(e, {}), m), int(r.get(m + 1) == "deteriorated"))
            for e, r in panel.items() for m in range(lo, hi) if m in r]


def _deaths(q: Q) -> dict[str, dict[int, float]]:
    from worldmodel_api import event_models as EM
    try:
        return EM.monthly_deaths(q)[0]
    except Exception:  # noqa: BLE001
        return {}


def crisis_backtest(q: Q, names: dict[str, str], table: Callable, today: date | None = None) -> dict | None:
    panel = crisis_panel(q)
    if not panel:
        return None
    deaths = _deaths(q)
    last = max(max(r) for r in panel.values())
    first = min(min(r) for r in panel.values())
    m = policy_fit([(x, y) for _e, _m, x, y in crisis_rows(panel, deaths, first, last - CRISIS_SCORE_MONTHS)])
    if not m:
        return None
    pairs = [{"e": e, "h": 1, "o": ym(mo), "t": ym(mo + 1), "p": policy_p(m, x), "a": y, "base": m["base"]}
             for e, mo, x, y in crisis_rows(panel, deaths, last - CRISIS_SCORE_MONTHS, last)]
    return {"label": "CrisisWatch rates the country Deteriorated next month (chance)",
            **table(pairs, HORIZONS["crisis"], (), names, odds=True)} if pairs else None


WORD = {"deteriorated": "Deteriorated", "risk_alert": "Conflict risk alert", "improved": "Improved",
        "resolution_opportunity": "Resolution opportunity", "unchanged": "Unchanged"}


def crisis_now(q: Q, today: date | None = None) -> list[dict]:
    panel = crisis_panel(q)
    if not panel:
        return []
    deaths = _deaths(q)
    last = max(max(r) for r in panel.values())
    first = min(min(r) for r in panel.values())
    m = policy_fit([(x, y) for _e, _m, x, y in crisis_rows(panel, deaths, first, last)])
    if not m:
        return []
    out = []
    for e, r in panel.items():
        if last not in r:
            continue
        x = crisis_features(r, deaths.get(e, {}), last)
        p = policy_p(m, x)
        why = [f"CrisisWatch for {date(last // 12, last % 12 + 1, 1):%B %Y}: {WORD.get(r[last], r[last])}",
               f"Deteriorated in {int(x[1])} of the last 12 months",
               f"Deaths in fighting that month: {math.expm1(x[4]):,.0f}" if x[4] else None,
               f"Base rate {100 * m['base']:.0f}% of listed country-months"]
        ins = policy_inputs(m, x, [("det", "CrisisWatch rated it Deteriorated this month", "yes" if x[0] else "no"),
                                   ("det12", "Months rated Deteriorated in the last 12", f"{int(x[1])}"),
                                   ("alert", "Conflict risk alert this month", "yes" if x[2] else "no"),
                                   ("better", "Rated Improved or a resolution chance", "yes" if x[3] else "no"),
                                   ("deaths", "Deaths in fighting that month", f"{math.expm1(x[4]):,.0f}"),
                                   ("rise", "Deaths against the 3 months before", f"{math.expm1(x[4]):,.0f} vs {sum(deaths.get(e, {}).get(last - i, 0.0) for i in (1, 2, 3)) / 3:,.0f}")])
        out.append({"family": "crisis", "measure": "deteriorated", "e": e, "h": 1, "o": ym(last), "t": ym(last + 1),
                    "f": round(p, 4), "scale": 1.0, "base": {"rate": m["base"]}, "why": [w for w in why if w], "inputs": ins})
    return out


def crisis_actuals(q: Q, rs: list[dict]) -> dict:
    panel = crisis_panel(q)
    if not panel:
        return {}
    last = max(max(r) for r in panel.values())
    out = {}
    for r in rs:
        t = mk(r["target"])
        if t <= last:  # the month's page is in: not listed counts as not Deteriorated
            out[(r["entity"], r["target"])] = int(panel.get(r["entity"], {}).get(t) == "deteriorated")
    return out


# ============================================================================= crop health
def crop_series(kept: dict | None = None) -> dict[tuple[str, str], list[tuple[date, float]]]:
    """{(crop, country): [(week's day, middle province VHI)]} from the Crop health board's kept readings."""
    from worldmodel_api import crophealth
    kept = kept if kept is not None else crophealth.kept()
    out = {}
    for key, got in (kept.get("series") or {}).items():
        sector, _, iso = key.partition("|")
        weeks: dict[tuple[int, int], list[float]] = defaultdict(list)
        for r in got.get("rows") or []:
            for x in r.get("series") or []:
                weeks[(x["year"], x["week"])].append(x["vhi"])
        pts = sorted((date.fromisoformat(crophealth._week_day(y, w)), statistics.median(vs)) for (y, w), vs in weeks.items() if vs)
        if pts:
            out[(sector, iso)] = pts
    return out


def crop_x(by: dict[date, float], d0: date) -> list[float] | None:
    v0, v4 = by.get(d0), by.get(d0 - timedelta(days=CROP_DAYS))
    return None if v0 is None or v4 is None else [v0, v0 - v4]


def crop_fit(series: dict, lo: date, hi: date) -> dict | None:
    X, y = [], []
    for pts in series.values():
        by = dict(pts)
        for d0, _v in pts:
            t = d0 + timedelta(days=CROP_DAYS)
            x = crop_x(by, d0)
            if lo <= d0 < hi and x and t in by and t < hi:
                X.append(x)
                y.append(by[t])
    w = _ols(X, y)
    if not w:
        return None
    errs = [a - _dot(w, x) for x, a in zip(X, y)]
    return {"w": w, "lo": _q(errs, 0.1), "hi": _q(errs, 0.9), "n": len(y)}


def _clip(v: float) -> float:
    return min(100.0, max(0.0, v))


def crop_backtest(q: Q, names: dict[str, str], table: Callable, kept: dict | None = None) -> dict | None:
    series = crop_series(kept)
    days = sorted({d for pts in series.values() for d, _v in pts})
    if len(days) < 30:
        return None
    cut = days[len(days) * 3 // 5]
    fit = crop_fit(series, days[0], cut)
    if not fit:
        return None
    out: dict[str, list] = defaultdict(list)
    for (sector, iso), pts in series.items():
        by = dict(pts)
        for d0, v0 in pts:
            t = d0 + timedelta(days=CROP_DAYS)
            x = crop_x(by, d0)
            if d0 >= cut and x and t in by:
                f = _dot(fit["w"], x)
                out[sector].append({"e": iso, "h": 4, "o": d0.isoformat(), "t": t.isoformat(), "f": _clip(f),
                                    "lo": _clip(f + fit["lo"]), "hi": _clip(f + fit["hi"]), "a": by[t], "scale": 100.0,
                                    "base": {"last": v0, "usual": 50.0}})
    return {s: {"label": f"Crop health, {s}, in 4 weeks", "unit": "VHI", **table(ps, HORIZONS["crop"], BASES["crop"], names)}
            for s, ps in out.items() if ps} or None


def crop_now(q: Q, today: date | None = None, kept: dict | None = None) -> list[dict]:
    today = today or date.today()
    series = crop_series(kept)
    fit = crop_fit(series, date(1900, 1, 1), today + timedelta(days=1))
    if not fit or fit["n"] < 100:
        return []
    out = []
    for (sector, iso), pts in series.items():
        by = dict(pts)
        d0, v0 = pts[-1]
        x = crop_x(by, d0)
        if not x or d0 < today - timedelta(days=30):
            continue
        f = _dot(fit["w"], x)
        why = [f"Crop health now (week of {d0.isoformat()}): {v0:.0f} (50 is a usual week, under 40 stress)",
               f"Change over the last 4 weeks: {x[1]:+.0f}",
               "Health is measured against past years, so it drifts back toward 50; fitted on every crop and country kept"]
        out.append({"family": "crop", "measure": f"vhi|{sector}", "e": iso, "h": 4, "o": d0.isoformat(),
                    "t": (d0 + timedelta(days=CROP_DAYS)).isoformat(), "f": round(_clip(f), 1),
                    "lo": round(_clip(f + fit["lo"]), 1), "hi": round(_clip(f + fit["hi"]), 1), "scale": 100.0,
                    "base": {"last": v0, "usual": 50.0}, "why": why})
    return out


def crop_actuals(m: str, kept: dict | None = None) -> dict:
    sector = m.split("|", 1)[-1]
    return {(iso, d.isoformat()): v for (s, iso), pts in crop_series(kept).items() if s == sector for d, v in pts}


# ============================================================================= port traffic against normal
_port_kept: dict[tuple, tuple[float, dict]] = {}
_port_lock = threading.Lock()
PORT_KEEP_S = 300  # the list of calls asks for one port at a time (hundreds of ports); read the table once for all of them


def port_series(q: Q, since: date) -> dict[str, dict]:
    """{port id: {entity, normal (typical calls a week), by: {week: log(calls / normal)}}} (read-only: shared for
    a few minutes between callers)."""
    key = (id(q), since)
    with _port_lock:
        hit = _port_kept.get(key)
        if hit and time.monotonic() - hit[0] < PORT_KEEP_S:
            return hit[1]
        out = _port_series(q, since)
        for k in [k for k, (t, _) in _port_kept.items() if time.monotonic() - t >= PORT_KEEP_S]:
            _port_kept.pop(k, None)
        _port_kept[key] = (time.monotonic(), out)
        return out


def _port_series(q: Q, since: date) -> dict[str, dict]:
    try:
        got = q("""SELECT place_id AS p, entity_id AS e, week AS w, ratio AS r, normal AS n FROM traffic_weekly
                   WHERE place_kind = 'port' AND week >= ? AND normal > 0 AND ratio IS NOT NULL""", [since])
    except Exception:  # noqa: BLE001 - warehouses before 1.16.0
        return {}
    out: dict[str, dict] = {}
    for r in got:
        s = out.setdefault(r["p"], {"entity": r["e"], "normals": [], "by": {}})
        s["by"][_day(r["w"])] = math.log(min(20.0, max(0.05, r["r"])))
        s["normals"].append(r["n"])
    for s in out.values():
        s["normal"] = statistics.median(s.pop("normals"))
    return out


def port_x(by: dict[date, float], d0: date) -> list[float] | None:
    a, b = by.get(d0), by.get(d0 - timedelta(days=7))
    return None if a is None or b is None else [a, b]


def port_fit(series: dict, lo: date, hi: date) -> dict | None:
    """How much of this week's and last week's gap from normal is left two weeks on: the shares with the smallest
    misses in ship calls (a grid, as most of a week's gap is noise), and the 10%/90% log misses."""
    X, y = [], []
    for s in series.values():
        if s["normal"] < 5:
            continue
        for d0 in s["by"]:
            t = d0 + timedelta(days=7 * PORT_WEEKS)
            x = port_x(s["by"], d0)
            if lo <= d0 and t < hi and x and t in s["by"]:
                X.append(x)
                y.append(s["by"][t])
    if len(y) < 30:
        return None
    xa, ya = np.array(X), np.exp(np.array(y))
    best = None
    for b1 in np.arange(0, 0.65, 0.05):
        for b2 in np.arange(0, 0.45, 0.05):
            miss = float(np.abs(np.exp(xa @ np.array([b1, b2])) - ya).mean())
            if best is None or miss < best[0] - 1e-12:
                best = (miss, float(b1), float(b2))
    w = [0.0, best[1], best[2]]
    errs = [a - _dot(w, x) for x, a in zip(X, y)]
    return {"w": w, "lo": _q(errs, 0.1), "hi": _q(errs, 0.9), "n": len(y)}


def _port_names(q: Q) -> dict[str, str]:
    from worldmodel_api import ports
    return {k: (v.get("name") or k) for k, v in ports._layer_props(q, "ports").items()}


def port_backtest(q: Q, names: dict[str, str], table: Callable, today: date | None = None) -> dict | None:
    today = today or date.today()
    series = port_series(q, date(today.year - 4, 1, 1))
    last = max((max(s["by"]) for s in series.values() if s["by"]), default=None)
    if not last:
        return None
    cut = last - timedelta(days=7 * PORT_SCORE_WEEKS)
    fit = port_fit(series, date(1900, 1, 1), cut)
    if not fit:
        return None
    pairs = []
    for s in series.values():
        if s["normal"] < PORT_MIN_NORMAL:
            continue
        for d0, r0 in s["by"].items():
            t = d0 + timedelta(days=7 * PORT_WEEKS)
            x = port_x(s["by"], d0)
            if d0 >= cut and x and t in s["by"]:
                f = _dot(fit["w"], x)
                pairs.append({"e": s["entity"] or "", "h": PORT_WEEKS, "o": d0.isoformat(), "t": t.isoformat(),
                              "f": 100 * math.exp(f), "lo": 100 * math.exp(f + fit["lo"]), "hi": 100 * math.exp(f + fit["hi"]),
                              "a": 100 * math.exp(s["by"][t]), "scale": 100.0,
                              "base": {"last": 100 * math.exp(r0), "usual": 100.0}})
    return {"label": "Port ship calls in 2 weeks, % of normal", "unit": "% of normal",
            **table(pairs, HORIZONS["port"], BASES["port"], names)} if pairs else None


def port_now(q: Q, today: date | None = None) -> list[dict]:
    today = today or date.today()
    series = port_series(q, date(today.year - 4, 1, 1))
    fit = port_fit(series, date(1900, 1, 1), today + timedelta(days=1))
    if not fit or fit["n"] < 200:
        return []
    names = _port_names(q)
    out = []
    for pid, s in series.items():
        if s["normal"] < PORT_MIN_NORMAL or not s["by"]:
            continue
        d0 = max(s["by"])
        x = port_x(s["by"], d0)
        if not x or d0 < today - timedelta(days=28):
            continue
        f = _dot(fit["w"], x)
        name = names.get(pid, pid)
        why = [f"Week of {d0.isoformat()}: {100 * math.exp(x[0]):.0f}% of normal ({s['normal']:.0f} ship calls in a normal week)",
               f"The week before: {100 * math.exp(x[1]):.0f}%",
               "Busy and quiet spells fade; how fast is fitted on every port's weeks"]
        out.append({"family": "port", "measure": f"calls|{pid}|{name}", "e": s["entity"] or "world", "h": PORT_WEEKS,
                    "o": d0.isoformat(), "t": (d0 + timedelta(days=7 * PORT_WEEKS)).isoformat(),
                    "f": round(100 * math.exp(f), 1), "lo": round(100 * math.exp(f + fit["lo"]), 1),
                    "hi": round(100 * math.exp(f + fit["hi"]), 1), "scale": 100.0,
                    "base": {"last": round(100 * math.exp(x[0]), 1), "usual": 100.0, "port": name}, "why": why})
    return out


def port_actuals(q: Q, m: str) -> dict:
    pid = m.split("|")[1] if "|" in m else m
    since = date(date.today().year - 1, 1, 1)
    s = port_series(q, date(date.today().year - 4, 1, 1)).get(pid)  # the same read the forecasts use
    if not s:
        return {}
    return {(s["entity"] or "world", d.isoformat()): 100 * math.exp(v) for d, v in s["by"].items() if d >= since}


# ============================================================================= glue (called from event_models)
# ============================================================================= downturn: GDP shrinks next year, every country
def downturn_panel(q: Q) -> tuple[dict[str, dict[int, float]], dict[str, dict[int, float]]]:
    """Yearly real GDP growth and inflation by country (estimates only, each figure's first-ranked source)."""
    def yearly(ind: str) -> dict[str, dict[int, float]]:
        got = q("""SELECT s.entity_id AS e, year(s.period_start) AS y, s.value AS v FROM series s JOIN entities n USING (entity_id)
                   WHERE s.indicator_id = ? AND s.freq = 'A' AND s.status = 'E' AND s.variant = 'central' AND s.breakdown = ''
                     AND n.type = 'country' AND s.value IS NOT NULL
                     AND s.source_id = (SELECT source_id FROM indicator_sources WHERE indicator_id = ? ORDER BY rank LIMIT 1)""",
                [ind, ind])
        out: dict[str, dict[int, float]] = defaultdict(dict)
        for r in got:
            out[r["e"]][int(r["y"])] = float(r["v"])
        return dict(out)
    try:
        return yearly("gdp_growth"), yearly("inflation")
    except Exception as exc:  # noqa: BLE001 - a warehouse without the figures
        log.info("downturn panel: %s", exc)
        return {}, {}


def _world_mid(g: dict[str, dict[int, float]]) -> dict[int, float]:
    by: dict[int, list[float]] = defaultdict(list)
    for s in g.values():
        for y, v in s.items():
            by[y].append(v)
    return {y: statistics.median(v) for y, v in by.items() if len(v) >= 20}


def downturn_features(g: dict[int, float], inf: dict[int, float], world: dict[int, float], y: int) -> list[float] | None:
    if y not in g or y - 1 not in g or y not in world:
        return None
    past = [g[k] for k in range(y - 9, y + 1) if k in g]
    if len(past) < 5:
        return None
    i = inf.get(y, inf.get(y - 1))
    i = 0.0 if i is None else math.copysign(math.log1p(min(abs(i), 1e4)), i)
    return [max(-30.0, min(30.0, g[y])), max(-30.0, min(30.0, g[y - 1])), statistics.median(past), i, world[y]]


def downturn_rows(g, inf, world, lo: int, hi: int) -> list[tuple[str, int, list[float], int]]:
    """(country, year, features at the year's end, 1 if the next year shrank) for years lo to hi."""
    out = []
    for e, s in g.items():
        for y in range(lo, hi + 1):
            if y + 1 not in s:
                continue
            x = downturn_features(s, inf.get(e, {}), world, y)
            if x is not None:
                out.append((e, y, x, int(s[y + 1] < 0)))
    return out


def downturn_backtest(q: Q, names: dict[str, str], table: Callable) -> dict | None:
    g, inf = downturn_panel(q)
    if not g:
        return None
    world = _world_mid(g)
    last = max(max(s) for s in g.values() if s)
    rows = downturn_rows(g, inf, world, DOWNTURN_FROM, last - 1)
    pairs = []
    for y in range(last - DOWNTURN_SCORE_YEARS, last):
        m = policy_fit([(x, a) for _e, yy, x, a in rows if yy + 1 <= y])  # only outcomes known by the end of year y
        if not m:
            continue
        pairs += [{"e": e, "h": 1, "o": str(y), "t": str(y + 1), "p": policy_p(m, x), "a": a, "base": m["base"]}
                  for e, yy, x, a in rows if yy == y]
    if not pairs:
        return None
    return {"label": "Economy shrinks next year (chance)", "unit": "chance", "years": DOWNTURN_SCORE_YEARS,
            **table(pairs, HORIZONS["downturn"], (), names, odds=True)}


def downturn_now(q: Q, today: date | None = None) -> list[dict]:
    g, inf = downturn_panel(q)
    if not g:
        return []
    today = today or date.today()
    world = _world_mid(g)
    last = max(max(s) for s in g.values() if s)
    m = policy_fit([(x, a) for _e, _y, x, a in downturn_rows(g, inf, world, DOWNTURN_FROM, last - 1)])
    if not m:
        return []
    out = []
    for e, s in g.items():
        y = max(s)
        if y < today.year - 2:
            continue
        x = downturn_features(s, inf.get(e, {}), world, y)
        if x is None:
            continue
        p = policy_p(m, x)
        why = [f"Growth {s[y]:.1f}% in {y}, {s[y - 1]:.1f}% the year before",
               f"Usual growth (middle of the last 10 years): {x[2]:.1f}%",
               f"World's middle growth in {y}: {x[4]:.1f}%",
               f"Base rate {100 * m['base']:.0f}% of country-years shrank"]
        infl = inf.get(e, {}).get(y, inf.get(e, {}).get(y - 1))
        ins = policy_inputs(m, x, [("g", f"Growth in {y}", f"{x[0]:.1f}%"), ("g1", f"Growth in {y - 1}", f"{x[1]:.1f}%"),
                                   ("usual", "Usual growth (middle of 10 years)", f"{x[2]:.1f}%"),
                                   ("infl", "Inflation", "–" if infl is None else f"{infl:.1f}%"),
                                   ("world", f"World's middle growth in {y}", f"{x[4]:.1f}%")])
        out.append({"family": "downturn", "measure": "gdp_shrinks", "e": e, "h": 1, "o": str(y), "t": str(y + 1),
                    "f": round(p, 4), "scale": 1.0, "base": {"rate": m["base"]}, "why": why, "inputs": ins})
    return out


def downturn_actuals(q: Q, rs: list[dict]) -> dict:
    g, _inf = downturn_panel(q)
    out = {}
    for r in rs:
        v = g.get(r["entity"], {}).get(int(r["target"]))
        if v is not None:
            out[(r["entity"], r["target"])] = int(v < 0)
    return out


def now_rows(q: Q, keys: tuple[str, ...] | None = None) -> list[dict]:
    if keys is None:
        from worldmodel_contract import disease as D
        keys = tuple(D.KEY)
    rows = []
    from worldmodel_api import nz_nowcasts as NZ

    for fn in (weekly_now, crisis_now, crop_now, port_now, downturn_now, NZ.now_rows, lambda q: quake_now(q, keys=keys)):
        try:
            rows += fn(q)
        except Exception as exc:  # noqa: BLE001 - one model failing leaves the others
            log.warning("more forecasts %s failed: %s", getattr(fn, "__name__", "quake_now"), exc)
    return rows


def actuals(q: Q, family: str, m: str, rs: list[dict]) -> dict:
    if family == "weekly":
        return weekly_actuals(q, m)
    if family == "quake":
        return quake_actuals(q, rs)
    if family == "crisis":
        return crisis_actuals(q, rs)
    if family == "crop":
        return crop_actuals(m)
    if family == "port":
        return port_actuals(q, m)
    if family == "downturn":
        return downturn_actuals(q, rs)
    if family == "nzcast":
        from worldmodel_api import nz_nowcasts as NZ
        return NZ.actuals(q, m)
    return {}


def about(q: Q, family: str, m: str) -> dict:
    if family == "weekly":
        label, unit = _weekly_label(q, m)
        return {"label": label, "unit": unit, "decimals": 1}
    if family == "quake":
        return {"label": f"A quake of {QUAKE_MAG:g} or more in or near the country next month (chance)", "unit": "chance"}
    if family == "crisis":
        return {"label": "CrisisWatch: Deteriorated next month (chance)", "unit": "chance"}
    if family == "crop":
        return {"label": f"Crop health, {m.split('|', 1)[-1]} (VHI, 50 usual)", "unit": "VHI", "decimals": 0}
    if family == "downturn":
        return {"label": "Economy shrinks next year (chance)", "unit": "chance"}
    if family == "nzcast":
        from worldmodel_api import nz_nowcasts as NZ
        a = NZ.MEASURES.get(m, {})
        return {"label": a.get("label", m), "unit": a.get("unit"), "decimals": a.get("decimals", 0)}
    return {"label": f"Ship calls at {m.split('|')[-1]}, % of normal", "unit": "% of normal", "decimals": 0}


def backtest(q: Q, family: str, names: dict[str, str], table: Callable):
    if family == "nzcast":
        from worldmodel_api import nz_nowcasts as NZ
        return NZ.backtest(q, names, table)
    return {"weekly": weekly_backtest, "quake": quake_backtest, "crisis": crisis_backtest, "crop": crop_backtest,
            "port": port_backtest, "downturn": downturn_backtest}[family](q, names, table)


def question(family: str, label: str, name: str, target: str, base: dict) -> str:
    if family == "nzcast":
        t = date.fromisoformat(target + "-01")
        return f"{label}, {t:%B %Y} (before Stats NZ publishes it)"
    if family == "downturn":
        return f"{name}'s economy shrinks in {target} (real GDP growth below 0)"
    if family in ("quake", "crisis"):
        t = date.fromisoformat(target + "-01")
        if family == "quake":
            return f"A magnitude {QUAKE_MAG:g}+ quake in or near {name} in {t:%B %Y}"
        return f"CrisisWatch rates {name} Deteriorated for {t:%B %Y}"
    t = date.fromisoformat(target[:10])
    when = f"week of {t.day} {t:%b %Y}"
    if family == "port":
        return f"Ship calls at {base.get('port') or name}, {when} (% of normal)"
    if family == "crop":
        return f"{label.split(' (')[0]} in {name}, {when}"
    return f"{label}, {name}, {when}"
