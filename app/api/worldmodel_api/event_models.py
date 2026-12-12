"""Forecasts of events: fighting, coups, fires, aftershocks and commodity prices.

Each works like the other forecasts in forecast_scores.py: made again from the past to see how it
would have done (a back-test), saved when it is made (with its reasons), and checked when its
figure comes in. All are simple, open models that have to beat a plain guess to be worth anything.

    fighting    deaths in fighting next month, per country with any in the last year. From the
                located events (UCDP, and ACLED where it is set up; the larger of the two each month,
                as they count the same deaths). A weighted mix of last month, the month before and
                the year's average, on a log scale; the 80% range from the back-test's misses.
                Plain guess: same as last month. ViEWS's own forecast is shown beside it.
    coup        the chance of a coup attempt (successful or failed) in the next 12 months, per
                country. Logistic regression on every country-year since 1960: an attempt in the
                last five years, attempts since 1950, income per person and last year's growth
                (Powell and Thyne's list). Plain guess: the base rate of country-years with one.
    aftershock  after an earthquake of magnitude 6 or more (5.5 around New Zealand), the chance of
                an aftershock of 5 or more (and 6 or more after a 6.5) within the next 7 days. The
                Reasenberg and Jones model with its generic values; the rate falls off with time
                since the main shock. Plain guess: the usual chance of such a quake in that circle
                in any week. Back-tested on the map's quakes since 2016.
    fires       fires seen by NASA's MODIS satellites in a country over the next 7 days, from the
                last 7 days' count, pulled a little toward the last month's, and (once a year of
                counts is kept) by how the same weeks went a year before. Plain guess: same as this
                week. Counts are taken once a day while the app runs (Settings > Forecasts).
    price       commodity prices (World Bank Pink Sheet, FAO food index, ANZ for New Zealand) three
                months ahead: monthly changes carry on a little (an AR(1) on the log changes, fitted
                on 15 years); the 80% range from the back-test's misses. Plain guess: no change.

The live parts (fires, aftershocks) keep their own small files beside the forecast log:
<data>/forecasts/fire_weeks.json ({day: {country: fires in the 7 days to then}}) and
<data>/forecasts/quakes.json (the last 400 days of USGS magnitude 4.5+ quakes, and when they were read).
"""

from __future__ import annotations

import json
import logging
import math
import threading
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

import numpy as np
from worldmodel_contract import local
from worldmodel_contract.geo import km

from worldmodel_api import econ_forecasts as EF
from worldmodel_api import more_forecasts as MF
from worldmodel_api import unrest_models as UM

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]

OWN = ("fighting", "fighting_start", "coup", "aftershock", "fires", "price")
# the economic ones (monthly figures, central banks, markets, storage) live in econ_forecasts.py; other diseases by week,
# big quakes, CrisisWatch, crop health and ports in more_forecasts.py
FAMILIES = (*OWN, *UM.FAMILIES, *EF.FAMILIES, *MF.FAMILIES)
ODDS = {"coup", "aftershock", "fighting_start", *UM.FAMILIES, *EF.ODDS, *MF.ODDS}
HORIZONS = {"fighting": (1,), "fighting_start": (6,), "coup": (12,), "aftershock": (7,), "fires": (7,), "price": (3,), **UM.HORIZONS, **EF.HORIZONS, **MF.HORIZONS}
HORIZON_UNIT = {"fighting": "months", "fighting_start": "months", "coup": "months", "aftershock": "days", "fires": "days", "price": "months", **UM.HORIZON_UNIT, **EF.HORIZON_UNIT, **MF.HORIZON_UNIT}
BASES = {"fighting": ("last", "views"), "fighting_start": (), "coup": (), "aftershock": (), "fires": ("last",), "price": ("naive",), "protest_wave": (), "currency_crash": (), **EF.BASES, **MF.BASES}
LABELS = {"fighting": "Deaths in fighting next month", "fighting_start": "Fighting starts within 6 months (chance)", "coup": "Coup attempt within 12 months (chance)",
          "aftershock": "Aftershock within 7 days (chance)", "fires": "Fires seen in the next 7 days"}
VIOLENT = ("state", "nonstate", "onesided", "battle", "explosion", "civilians")
_lock = threading.Lock()


def ym(k: int) -> str:
    return f"{k // 12:04d}-{k % 12 + 1:02d}"


def mk(s: str) -> int:
    return int(s[:4]) * 12 + int(s[5:7]) - 1


def _q(qs: list[float], p: float) -> float:
    """A quantile of the misses; the 10% one never above 0 and the 90% one never below, so the range holds the forecast."""
    v = float(np.quantile(np.array(qs), p)) if qs else 0.0
    return min(v, 0.0) if p < 0.5 else max(v, 0.0)


def _fmt(v, d: int = 3) -> str:
    if v is None:
        return "–"
    v = float(v)
    return f"{v:,.0f}" if abs(v) >= 100 else f"{float(f'{v:.{d}g}'):g}"


def _has(q: Q, table: str) -> bool:
    try:
        q(f"SELECT 1 FROM {table} LIMIT 1")
        return True
    except Exception:  # noqa: BLE001 - an older warehouse
        return False


# ============================================================================= fighting
_DEATHS: dict = {}
_DEATHS_LOCK = threading.Lock()


def monthly_deaths(q: Q) -> tuple[dict[str, dict[int, float]], int | None]:
    """Deaths in fighting per country and month (month key y*12+m-1), over the months the sources cover
    in full: UCDP's (GED, then its monthly candidate list) and ACLED's violent events, the larger each month.
    Kept per warehouse build when asked through the API's own reader (three scans of every conflict event,
    asked by eight forecasts, Trouble ahead and the pressures). Read only: callers must not change it."""
    build = _build_of(q)
    if build is None:
        return _monthly_deaths(q)
    with _DEATHS_LOCK:
        if _DEATHS.get("build") != build:
            _DEATHS.clear()
            _DEATHS.update(build=build, value=_monthly_deaths(q))
        return _DEATHS["value"]


def _build_of(q: Q) -> str | None:
    try:
        from worldmodel_api import core

        if q is not core.rows:
            return None
        p = core.warehouse.current().path
        return f"{p}|{p.stat().st_mtime_ns}"
    except Exception:  # noqa: BLE001 - no warehouse: no keeping
        return None


def _monthly_deaths(q: Q) -> tuple[dict[str, dict[int, float]], int | None]:
    if not _has(q, "conflict_events"):
        return {}, None
    spans = {r["s"]: (r["lo"], r["hi"]) for r in q("""SELECT CASE WHEN source_id = 'acled' THEN 'acled' ELSE 'ucdp' END AS s,
                                                       min(day) AS lo, max(day) AS hi FROM conflict_events
                                                       WHERE source_id IN ('acled', 'ucdp_ged', 'ucdp_candidate') GROUP BY 1""")}
    if not spans:
        return {}, None
    cover: dict[str, tuple[int, int]] = {}
    for s, (lo, hi) in spans.items():
        lo, hi = date.fromisoformat(str(lo)[:10]), date.fromisoformat(str(hi)[:10])
        last = hi.year * 12 + hi.month - 1 - (0 if (hi + timedelta(days=3)).month != hi.month else 1)
        cover[s] = (lo.year * 12 + lo.month - 1, last)
    # A month inside a source's span may still be missing from it (UCDP's monthly candidate lists skip
    # months now and then): such a month has far fewer events worldwide than usual and is left out,
    # rather than read as a month of no deaths.
    thin: dict[str, set[int]] = {s: set() for s in cover}
    counts: dict[str, dict[int, int]] = defaultdict(dict)
    for r in q("""SELECT CASE WHEN source_id = 'acled' THEN 'acled' ELSE 'ucdp' END AS s, strftime(day, '%Y-%m') AS m,
                  count(*) AS n FROM conflict_events WHERE source_id IN ('acled', 'ucdp_ged', 'ucdp_candidate') GROUP BY 1, 2"""):
        counts[r["s"]][mk(r["m"])] = int(r["n"] or 0)
    for s, (lo, hi) in cover.items():
        got = counts.get(s, {})
        ns = sorted(got.get(k, 0) for k in range(max(lo, hi - 35), hi + 1))
        usual = ns[len(ns) // 2] if ns else 0
        thin[s] = {k for k in range(lo, hi + 1) if got.get(k, 0) < THIN_SHARE * usual}
    got = q(f"""SELECT entity_id AS e, strftime(day, '%Y-%m') AS m,
                CASE WHEN source_id = 'acled' THEN 'acled' ELSE 'ucdp' END AS s, sum(coalesce(deaths, 0)) AS d
              FROM conflict_events WHERE entity_id IS NOT NULL AND source_id IN ('acled', 'ucdp_ged', 'ucdp_candidate')
                AND (source_id <> 'acled' OR kind IN ({', '.join(repr(k) for k in VIOLENT)}))
              GROUP BY 1, 2, 3""")
    raw: dict[str, dict[int, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    for r in got:
        raw[r["e"]][mk(r["m"])][r["s"]] = float(r["d"] or 0)
    first = min(c[0] for c in cover.values())
    last = max(c[1] for c in cover.values())
    out: dict[str, dict[int, float]] = {}
    for e, by in raw.items():
        start = max(first, min(by))
        series = {}
        for k in range(start, last + 1):
            vals = [by.get(k, {}).get(s, 0.0) for s, (lo, hi) in cover.items() if lo <= k <= hi and k not in thin[s]]
            if vals:
                series[k] = max(vals)
        out[e] = series
    return out, last


W_LAST, W_PREV, W_YEAR = 0.55, 0.2, 0.25
THIN_SHARE = 0.3  # a month with under this share of a source's usual events worldwide is taken as missing from it


def fighting_point(s: dict[int, float], o: int) -> float | None:
    """The forecast for month o+1 from the months up to o, on a log scale (None without last month or
    without 8 of the year's months). A missing month before last counts as last month."""
    year = [s.get(k) for k in range(o - 11, o + 1)]
    if year[-1] is None or sum(v is not None for v in year) < 8:
        return None
    prev = year[-2] if year[-2] is not None else year[-1]
    lv = [math.log1p(v) for v in year if v is not None]
    return W_LAST * math.log1p(year[-1]) + W_PREV * math.log1p(prev) + W_YEAR * sum(lv) / len(lv)


def _band(f: float) -> int:
    return 0 if f < math.log1p(10) else 1 if f < math.log1p(100) else 2


def fighting_pairs(by: dict[str, dict[int, float]], last: int, months: int = 48) -> list[dict]:
    pairs = []
    for e, s in by.items():
        for o in range(last - months, last):
            f = fighting_point(s, o)
            a = s.get(o + 1)
            if f is None or a is None or (s[o] == 0 and a == 0 and s.get(o - 1, 0) == 0):
                continue  # quiet months on end tell nothing
            pairs.append({"e": e, "h": 1, "o": ym(o), "t": ym(o + 1), "lf": f, "f": math.expm1(f), "a": a,
                          "scale": max(sum(s.get(k, 0) for k in range(o - 2, o + 1)) / 3, 10.0), "base": {"last": s[o]}})
    return pairs


def _ranges(pairs: list[dict]) -> dict[int, tuple[float, float]]:
    """10% and 90% of the log misses, by size of forecast."""
    miss: dict[int, list[float]] = defaultdict(list)
    for p in pairs:
        miss[_band(p["lf"])].append(math.log1p(p["a"]) - p["lf"])
    every = [m for ms in miss.values() for m in ms]
    return {b: (_q(miss.get(b) or every, 0.1), _q(miss.get(b) or every, 0.9)) for b in (0, 1, 2)}


def fighting_backtest(q: Q, names: dict[str, str], table: Callable) -> dict | None:
    by, last = monthly_deaths(q)
    if last is None:
        return None
    pairs = fighting_pairs(by, last)
    if not pairs:
        return None
    extra = fighting_extra(q, by, last)
    if extra and extra["keep"]:
        _push(pairs, extra, extra["tested"])
    rg = _ranges(pairs)
    for p in pairs:
        lo, hi = rg[_band(p["lf"])]
        p["lo"], p["hi"] = max(0.0, math.expm1(p["lf"] + lo)), math.expm1(p["lf"] + hi)
    return {"label": LABELS["fighting"], "unit": "deaths", "decimals": 0, "months": 48,
            **({"pressures": extra["about"]} if extra else {}),
            **table(pairs, HORIZONS["fighting"], ("last",), names)}


def views_for(q: Q) -> dict[tuple[str, str], float]:
    if not _has(q, "conflict_forecasts"):
        return {}
    return {(r["e"], r["m"]): float(r["d"]) for r in q("""SELECT entity_id AS e, strftime(month, '%Y-%m') AS m, sum(deaths) AS d
                                                          FROM conflict_forecasts WHERE deaths IS NOT NULL GROUP BY 1, 2""")}


def fighting_now(q: Q) -> list[dict]:
    by, last = monthly_deaths(q)
    if last is None:
        return []
    pairs = fighting_pairs(by, last)
    extra = fighting_extra(q, by, last)
    if extra and extra["keep"]:
        _push(pairs, extra, extra["tested"])
    rg = _ranges(pairs)
    views = views_for(q)
    out = []
    for e, s in by.items():
        if not any(s.get(k, 0) > 0 for k in range(last - 11, last + 1)):
            continue
        f = fighting_point(s, last)
        if f is None:
            continue
        add = []
        if extra and extra["keep"]:
            f, add = _pressure_parts(extra, e, last, f)
        lo, hi = rg[_band(f)]
        year = [s.get(k, 0) for k in range(last - 11, last + 1)]
        v = views.get((e, ym(last + 1)))
        why = [f"Last month ({ym(last)}): {_fmt(s[last])} deaths", f"The month before: {_fmt(s.get(last - 1)) if s.get(last - 1) is not None else 'missing from the sources'}",
               f"Average of the last 12 months: {_fmt(sum(year) / 12)}"]
        if v is not None:
            why.append(f"ViEWS expects {_fmt(v)} (fighting involving a state)")
        why.append("Counted from UCDP and ACLED events (the larger of the two each month)")
        prev = s.get(last - 1) if s.get(last - 1) is not None else s[last]
        lv = [math.log1p(v) for v in (s.get(k) for k in range(last - 11, last + 1)) if v is not None]
        ins = {"link": "log1p", "b": 0.0, "parts": [
            {"k": "last", "label": "Deaths last month", "show": _fmt(s[last]), "z": round(math.log1p(s[last]), 5), "s": W_LAST},
            {"k": "prev", "label": "Deaths the month before", "show": _fmt(prev), "z": round(math.log1p(prev), 5), "s": W_PREV},
            {"k": "year", "label": "Usual level (last 12 months)", "show": _fmt(math.expm1(sum(lv) / len(lv))),
             "z": round(sum(lv) / len(lv), 5), "s": W_YEAR}]}
        if add:
            ins["b"] = round(extra["final"][0], 5)
            ins["parts"] += add
            high = [p for p in add if p["z"] >= 1.5]
            why.insert(3, "Pressures high now: " + ", ".join(f"{p['label'].lower()} ({p['show']})" for p in high) if high
                       else "No pressure in the model is high now")
        out.append({"family": "fighting", "measure": "deaths", "e": e, "h": 1, "o": ym(last), "t": ym(last + 1), "inputs": ins,
                    "f": round(math.expm1(f), 1), "lo": round(max(0.0, math.expm1(f + lo)), 1), "hi": round(math.expm1(f + hi), 1),
                    "scale": max(sum(year[-3:]) / 3, 10.0), "base": {"last": s[last], **({"views": v} if v is not None else {})},
                    "why": why})
    return out


def fighting_actuals(q: Q) -> dict:
    by, _ = monthly_deaths(q)
    return {(e, ym(k)): v for e, s in by.items() for k, v in s.items()}


# ============================================================================= coups
COUP_FEATURES = ("recent", "past", "income", "growth")


def _coup_panel(q: Q) -> tuple[dict[str, list[date]], dict[str, dict[int, float]], dict[str, dict[int, float]]]:
    if not _has(q, "events"):
        return {}, {}, {}
    coups: dict[str, list[date]] = defaultdict(list)
    for r in q("SELECT entity_id AS e, start_date AS d FROM events WHERE kind = 'coup' AND start_date IS NOT NULL"):
        coups[r["e"]].append(date.fromisoformat(str(r["d"])[:10]))
    from worldmodel_api.forecast_scores import _yearly
    _, inc = _yearly(q, "gdp_per_capita_usd")
    _, gro = _yearly(q, "gdp_growth")
    return dict(coups), {e: dict(s) for e, s in inc.items()}, {e: dict(s) for e, s in gro.items()}


def _near(s: dict[int, float], y: int, back: int = 3) -> float | None:
    for k in range(y, y - back - 1, -1):
        if k in s:
            return s[k]
    return None


def coup_features(coups: list[date], inc: dict[int, float], gro: dict[int, float], before: date) -> dict | None:
    """What was known just before a date: attempts in the five years before, attempts since 1950,
    log income per person and growth in the year before."""
    y = before.year - 1
    i, g = _near(inc, y), _near(gro, y)
    if i is None or i <= 0:
        return None
    past = [d for d in coups if d < before]
    return {"recent": float(any(d >= before - timedelta(days=5 * 365) for d in past)),
            "past": math.log1p(sum(d.year >= 1950 for d in past)), "income": math.log(i),
            "growth": max(-20.0, min(20.0, g if g is not None else 0.0))}


def coup_fit(rows: list[tuple[list[float], int]]) -> dict | None:
    from worldmodel_api import outlook
    if len(rows) < 200 or sum(y for _, y in rows) < 10:
        return None
    X = np.array([x for x, _ in rows], dtype=float)
    y = np.array([a for _, a in rows], dtype=float)
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1
    w = outlook.logit(np.c_[np.ones(len(X)), (X - mu) / sd], y)
    return {"w": w, "mu": mu, "sd": sd, "base": float(y.mean())}


def coup_p(m: dict, f: dict) -> float:
    x = (np.array([f[k] for k in COUP_FEATURES]) - m["mu"]) / m["sd"]
    return float(1 / (1 + math.exp(-float(np.clip(m["w"][0] + x @ m["w"][1:], -30, 30)))))


def _coup_rows(coups, inc, gro, years: range) -> list[tuple[str, int, list[float], int]]:
    out = []
    for e in set(inc) | set(coups):
        cs = coups.get(e, [])
        for y in years:
            f = coup_features(cs, inc.get(e, {}), gro.get(e, {}), date(y, 1, 1))
            if f is not None:
                out.append((e, y, [f[k] for k in COUP_FEATURES], int(any(d.year == y for d in cs))))
    return out


def _coup_last_year(coups: dict[str, list[date]]) -> int:
    newest = max((d for cs in coups.values() for d in cs), default=date(2000, 1, 1))
    return min(date.today().year - 1, max(newest.year, date.today().year - 2))


def coup_backtest(q: Q, names: dict[str, str], table: Callable, years: int = 15) -> dict | None:
    coups, inc, gro = _coup_panel(q)
    if not coups or not inc:
        return None
    last = _coup_last_year(coups)
    rows = _coup_rows(coups, inc, gro, range(1960, last + 1))
    pairs = []
    for y in range(last - years + 1, last + 1):
        m = coup_fit([(x, a) for _, yy, x, a in rows if yy < y])
        if not m:
            continue
        for e, yy, x, a in rows:
            if yy == y:
                pairs.append({"e": e, "h": 12, "o": f"{y}-01", "t": f"{y + 1}-01", "a": a, "base": m["base"],
                              "p": coup_p(m, dict(zip(COUP_FEATURES, x)))})
    if not pairs:
        return None
    return {"label": LABELS["coup"], "unit": "chance", "years": years, **table(pairs, HORIZONS["coup"], (), names, odds=True)}


COUP_SHOW = 0.02  # chances below this are not saved (most countries, most years)


def coup_now(q: Q, today: date | None = None) -> list[dict]:
    today = today or date.today()
    coups, inc, gro = _coup_panel(q)
    if not coups or not inc:
        return []
    last = _coup_last_year(coups)
    m = coup_fit([(x, a) for _, _, x, a in _coup_rows(coups, inc, gro, range(1960, last + 1))])
    if not m:
        return []
    o = today.year * 12 + today.month - 1
    out = []
    for e in inc:
        cs = coups.get(e, [])
        f = coup_features(cs, inc[e], gro.get(e, {}), today.replace(day=1))
        if f is None:
            continue
        p = coup_p(m, f)
        if p < COUP_SHOW:
            continue
        lastc = max(cs) if cs else None
        why = [f"Coup attempts since 1950: {sum(d.year >= 1950 for d in cs)}" + (f", the latest {lastc:%b %Y}" if lastc else ""),
               "An attempt in the last five years" if f["recent"] else "No attempt in the last five years",
               f"Income per person about US${_fmt(math.exp(f['income']))}", f"Growth last year {_fmt(f['growth'], 2)}%",
               f"Base rate {100 * m['base']:.1f}% of country-years since 1960"]
        out.append({"family": "coup", "measure": "attempt_12m", "e": e, "h": 12, "o": ym(o), "t": ym(o + 12),
                    "f": round(p, 4), "scale": 1.0, "base": {"rate": m["base"]}, "why": why,
                    "inputs": EF.policy_inputs(m, [f[k] for k in COUP_FEATURES], [
                        ("recent", "An attempt in the last five years", "yes" if f["recent"] else "no"),
                        ("past", "Attempts since 1950", str(sum(d.year >= 1950 for d in cs))),
                        ("income", "Income per person", f"US${_fmt(math.exp(f['income']))}"),
                        ("growth", "Growth last year", f"{_fmt(f['growth'], 2)}%")])})
    return out


COUP_LAG_DAYS = 90  # the list is updated now and then: a "no" is only settled this long after the window ends


def coup_actuals(q: Q, rs: list[dict], today: date | None = None) -> dict:
    today = today or date.today()
    coups, _, _ = _coup_panel(q)
    out = {}
    for r in rs:
        o, t = date.fromisoformat(r["origin"] + "-01"), date.fromisoformat(r["target"] + "-01")
        hit = any(o <= d < t for d in coups.get(r["entity"], []))
        if hit:
            out[(r["entity"], r["target"])] = 1
        elif today >= t + timedelta(days=COUP_LAG_DAYS):
            out[(r["entity"], r["target"])] = 0
    return out


# ============================================================================= pressures as inputs (pressures.py)
# The fighting forecast above uses only the country's own past. Pressures (drought, prices, fighting next door...)
# join it as a correction on the log scale, each kept only if it makes the forecast better on months it was not
# fitted on (Settings > Forecasts: pressures_in_forecast = better / all / none).
TEST_MONTHS = 48
MIN_GAIN = 0.002  # a pressure must cut the mean miss (log scale) by this share to be added
_extra: dict[tuple, tuple[dict, dict]] = {}


def _panel(q: Q) -> dict:
    from worldmodel_api import pressures as PR
    try:
        from worldmodel_api.core import _build_id
        build = _build_id()
    except Exception:  # noqa: BLE001 - outside the server (tests, the build) the panel is made afresh
        build = ""
    return PR.panel(q, build)


def _mae(R: np.ndarray, X: np.ndarray, fit: tuple[float, list[float]] | None) -> float:
    if fit is None:
        return float(np.abs(R).mean())
    b, w = fit
    return float(np.abs(R - b - X @ np.asarray(w)).mean())


def _fit(R: np.ndarray, X: np.ndarray) -> tuple[float, list[float]] | None:
    from worldmodel_api import pressures as PR
    return PR.fit_residual([(list(x), float(r)) for x, r in zip(X, R)])


def fighting_extra(q: Q, by: dict[str, dict[int, float]], last: int) -> dict | None:
    """Which pressures join the fighting forecast, with their weights: chosen one at a time on the 48 months
    before the test months, then kept only if the test months (the last 48) go better with them than without."""
    st = local.load_settings()
    mode = st.get("pressures_in_forecast", "better")
    if not st.get("pressures_on", True) or mode == "none":
        return None
    pn = _panel(q)
    ids = list(pn["score"])
    if not ids:
        return None
    key = (last, mode, tuple(ids))
    hit = _extra.get(key)
    if hit is not None and hit[0] is pn:  # the same panel (one warehouse build): no need to choose again
        return hit[1]
    from worldmodel_api import pressures as PR
    O, R, X, E = [], [], [], []
    first = max(PR.FIRST_K + 12, min((min(s) for s in by.values() if s), default=last) + 12)
    for e, s in by.items():
        for o in range(first, last):
            f = fighting_point(s, o)
            a = s.get(o + 1)
            if f is None or a is None or (s[o] == 0 and a == 0 and s.get(o - 1, 0) == 0):
                continue
            O.append(o)
            E.append(e)
            R.append(math.log1p(a) - f)
            X.append(PR.inputs_for(pn, e, o, ids))
    if len(R) < 300:
        return None
    O, R, X = np.asarray(O), np.asarray(R), np.asarray(X, dtype=float)
    t0, v0 = last - TEST_MONTHS, last - 2 * TEST_MONTHS
    tr_v, va, tr_t, te = O < v0, (O >= v0) & (O < t0), O < t0, O >= t0
    if mode == "all":
        keep = list(range(len(ids)))
    else:
        keep = []
        best = _mae(R[va], X[va][:, []], _fit(R[tr_v], X[tr_v][:, []])) if tr_v.sum() >= 100 else float("inf")
        while tr_v.sum() >= 100 and va.sum() >= 50:
            tries = []
            for j in range(len(ids)):
                if j in keep:
                    continue
                cols = [*keep, j]
                m = _fit(R[tr_v], X[tr_v][:, cols])
                if m and m[1][-1] > 0:  # a pressure that lowers fighting is left to the check page
                    tries.append((_mae(R[va], X[va][:, cols], m), j))
            if not tries:
                break
            mae, j = min(tries)
            if mae > best * (1 - MIN_GAIN):
                break
            keep.append(j)
            best = mae
    tested = _fit(R[tr_t], X[tr_t][:, keep]) if keep and tr_t.sum() >= 100 else None
    plain = float(np.abs(R[te]).mean()) if te.any() else None
    withp = _mae(R[te], X[te][:, keep], tested) if tested and te.any() else None
    if mode == "better" and (withp is None or plain is None or withp >= plain):
        keep, tested = [], None
    final = _fit(R, X[:, keep]) if keep else None
    names = [ids[j] for j in keep]
    about = {"mode": mode, "kept": [{"id": pid, "label": PR.P.BY_ID[pid]["label"], "weight": round(w, 4), "research": PR.P.research_key(pid)}
                                    for pid, w in zip(names, final[1] if final else [])],
             "tried": ids, "miss_without": round(plain, 4) if plain is not None else None,
             "miss_with": round(withp, 4) if withp is not None and names else None, "test_months": TEST_MONTHS}
    got = {"keep": names, "tested": tested, "final": final, "pn": pn, "about": about} if names else {"keep": [], "about": about}
    with _lock:
        _extra.clear()
        _extra[key] = (pn, got)
    return got


def _push(pairs: list[dict], extra: dict, fit: tuple[float, list[float]] | None) -> None:
    """Move back-test pairs by the pressures' correction (fitted before the test months, so nothing peeks)."""
    if not fit:
        return
    from worldmodel_api import pressures as PR
    b, w = fit
    for p in pairs:
        x = PR.inputs_for(extra["pn"], p["e"], mk(p["o"]), extra["keep"])
        p["lf"] = max(0.0, p["lf"] + b + sum(wi * xi for wi, xi in zip(w, x)))
        p["f"] = math.expm1(p["lf"])


def _pressure_parts(extra: dict, e: str, o: int, f: float) -> tuple[float, list[dict]]:
    from worldmodel_api import pressures as PR
    b, w = extra["final"]
    x = PR.inputs_for(extra["pn"], e, o, extra["keep"])
    parts = [{"k": pid, "label": PR.P.BY_ID[pid]["label"], "show": PR.show(pid, extra["pn"], e, o), "z": round(xi, 5), "s": round(wi, 5)}
             for pid, xi, wi in zip(extra["keep"], x, w)]
    return max(0.0, f + b + sum(wi * xi for wi, xi in zip(w, x))), parts


# ----------------------------------------------------------------------------- fighting starts
START_SHOW = 0.02  # chances below this are not saved


def _start_data(q: Q):
    from worldmodel_api import pressures as PR
    st = local.load_settings()
    if not st.get("pressures_on", True):
        return None, None
    pn = _panel(q)
    if not pn["deaths"]:
        return None, None
    return PR, pn


def fighting_start_backtest(q: Q, names: dict[str, str], table: Callable, months: int = TEST_MONTHS) -> dict | None:
    PR, pn = _start_data(q)
    if pn is None:
        return None
    last = pn["last"] - PR.LOOK  # the newest month whose six months after are all in
    rows = PR.start_rows(pn, PR.FIRST_K, last)
    pairs = []
    for o in range(last - months + 1, last + 1, 6):  # refitted every six months on what was known then
        m = EF.policy_fit([(x, y) for _e, k, x, y in rows if k + PR.LOOK < o])
        if not m:
            continue
        for e, k, x, y in rows:
            if o <= k < o + 6:
                pairs.append({"e": e, "h": 6, "o": ym(k), "t": ym(k + PR.LOOK), "a": y, "base": m["base"], "p": EF.policy_p(m, x)})
    if not pairs:
        return None
    return {"label": LABELS["fighting_start"], "unit": "chance", "months": months,
            **table(pairs, HORIZONS["fighting_start"], (), names, odds=True)}


def fighting_start_now(q: Q) -> list[dict]:
    PR, pn = _start_data(q)
    if pn is None:
        return []
    last = pn["last"]
    m = EF.policy_fit([(x, y) for _e, _k, x, y in PR.start_rows(pn, PR.FIRST_K, last - PR.LOOK)])
    if not m:
        return []
    out = []
    for e, k, x, _y in PR.start_rows(pn, last, last, with_outcome=False):
        p = EF.policy_p(m, x)
        if p < START_SHOW:
            continue
        shown = [str(int(x[0])), PR.show("next_door", pn, e, k), PR.show("staple_prices", pn, e, k), PR.show("drought", pn, e, k),
                 f"US${_fmt(math.exp(x[4]))}", f"{x[5]:.0f}%", f"{x[6]:.0f}%", "yes" if x[7] else "no"]
        high = [PR.P.BY_ID[pid]["label"].lower() for pid, v in PR.scores_at(pn, e, k).items() if v >= PR.P.HIGH]
        why = [f"Fewer than 10 deaths in fighting in the 12 months to {ym(k)}",
               "Pressures high now: " + (", ".join(high) if high else "none"),
               f"Income per person about US${_fmt(math.exp(x[4]))}",
               "Fought in the last 10 years" if x[7] else "No fighting of 25 or more deaths in a year in the last 10 years",
               f"Base rate {100 * m['base']:.1f}% of quiet country-months since {PR.P.FROM_YEAR}"]
        out.append({"family": "fighting_start", "measure": "start_6m", "e": e, "h": 6, "o": ym(k), "t": ym(k + PR.LOOK),
                    "f": round(p, 4), "scale": 1.0, "base": {"rate": m["base"]}, "why": why,
                    "inputs": EF.policy_inputs(m, x, [(k_, label, sh) for (k_, label, _r), sh in zip(PR.START_ABOUT, shown)])})
    return out


def fighting_start_actuals(q: Q, rs: list[dict]) -> dict:
    """1 once 25 deaths are counted in the six months; 0 once all six months are in without."""
    by, last = monthly_deaths(q)
    out = {}
    for r in rs:
        o, t = mk(r["origin"]), mk(r["target"])
        s = by.get(r["entity"], {})
        got = sum(s.get(k, 0.0) for k in range(o + 1, t + 1))
        if got >= 25:
            out[(r["entity"], r["target"])] = 1
        elif last is not None and last >= t:
            out[(r["entity"], r["target"])] = 0
    return out


# ============================================================================= aftershocks
RJ = {"a": -1.67, "b": 0.91, "p": 1.08, "c": 0.05}  # Reasenberg and Jones (1989), generic values
MAIN_MIN, MAIN_MIN_NZ = 6.0, 5.5
WINDOW_DAYS = 7
USGS_FEED = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_month.geojson"
QUAKES_FILE = "quakes.json"
QUAKE_KEEP_DAYS = 400


def radius_km(mag: float) -> float:
    """Where aftershocks are counted: one and a half rupture lengths (Wells and Coppersmith), at least 50 km."""
    return max(50.0, 1.5 * 10 ** (-2.44 + 0.59 * mag))


def rj_chance(main: float, at_least: float, t1: float, t2: float, rj: dict = RJ) -> float:
    """Chance of one or more aftershocks of at_least or more between t1 and t2 days after the main shock."""
    p, c = rj["p"], rj["c"]
    integral = (math.log((t2 + c) / (t1 + c)) if abs(p - 1) < 1e-9
                else ((t1 + c) ** (1 - p) - (t2 + c) ** (1 - p)) / (p - 1))
    n = 10 ** (rj["a"] + rj["b"] * (main - at_least)) * integral
    return 1 - math.exp(-n)


def thresholds(main: float) -> list[float]:
    return [m for m in (4.5, 5.0, 6.0) if (m == 4.5 and main < 6) or (m == 5.0 and main >= 6) or (m == 6.0 and main >= 6.5)]


def _measure(at_least: float, qid: str) -> str:
    return f"m{str(at_least).replace('.0', '').replace('.', '')}|{qid}"


def at_least_of(measure: str) -> float:
    s = measure.split("|")[0][1:]
    return {"45": 4.5, "5": 5.0, "6": 6.0}.get(s, 5.0)


def in_nz(lon: float, lat: float) -> bool:
    return -52.0 <= lat <= -28.0 and (lon >= 160.0 or lon <= -174.0)


def _ts(s: str) -> datetime:
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def catalogue(q: Q) -> list[dict]:
    """The map's quakes (magnitude 4.5 or more since 2016, 6 or more since 1900) as {id, t, mag, lat, lon}, oldest first."""
    try:
        got = q("SELECT geojson FROM layers WHERE layer_id = 'earthquakes'")
    except Exception:  # noqa: BLE001
        return []
    if not got or not got[0].get("geojson"):
        return []
    try:
        feats = json.loads(got[0]["geojson"]).get("features", [])
    except (TypeError, ValueError):
        return []
    out = []
    for f in feats:
        p = f.get("properties") or {}
        c = (f.get("geometry") or {}).get("coordinates") or []
        if p.get("mag") is None or not p.get("date") or len(c) < 2:
            continue
        out.append({"id": p.get("id"), "t": datetime.fromisoformat(str(p["date"])[:10]).replace(tzinfo=timezone.utc) + timedelta(hours=12),
                    "mag": float(p["mag"]), "lat": float(c[1]), "lon": float(c[0]), "name": p.get("name")})
    out.sort(key=lambda r: r["t"])
    return out


def is_main(qk: dict, others: list[dict]) -> bool:
    """A quake is a main shock unless one as big or bigger came within its circle in the 30 days before."""
    r = radius_km(qk["mag"])
    return not any(o is not qk and o["mag"] >= qk["mag"] and timedelta(0) < qk["t"] - o["t"] <= timedelta(days=30)
                   and km(qk["lat"], qk["lon"], o["lat"], o["lon"]) <= max(r, radius_km(o["mag"])) for o in others)


_grids: dict[int, tuple[list, dict]] = {}


def _grid(cat: list[dict]) -> dict[tuple[int, int], list[dict]]:
    """The catalogue by whole degree of latitude and longitude, so a circle is looked up, not the whole list."""
    hit = _grids.get(id(cat))
    if hit and hit[0] is cat:
        return hit[1]
    g: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for c in cat:
        g[(math.floor(c["lat"]), math.floor(c["lon"]))].append(c)
    _grids.clear()
    _grids[id(cat)] = (cat, g)
    return g


def _around(cat: list[dict], lat: float, lon: float, radius: float) -> list[dict]:
    g = _grid(cat)
    dlat = int(radius / 111) + 1
    dlon = min(180, int(radius / (111 * max(0.1, math.cos(math.radians(lat))))) + 1)
    out = []
    for a in range(math.floor(lat) - dlat, math.floor(lat) + dlat + 1):
        for b in range(math.floor(lon) - dlon, math.floor(lon) + dlon + 1):
            out += g.get((a, (b + 180) % 360 - 180), [])
    return [c for c in out if km(lat, lon, c["lat"], c["lon"]) <= radius]


def background(cat: list[dict], lat: float, lon: float, at_least: float, before: datetime, radius: float, years: int = 8) -> float | None:
    """The usual chance of a quake of at_least or more in the circle in any 7 days, from the years before
    (quakes in the 30 days after a bigger one left out, so a past sequence does not count as usual)."""
    since = before - timedelta(days=365 * years)
    if not cat or cat[0]["t"] > since + timedelta(days=365) and at_least < 6:
        return None
    near = [c for c in _around(cat, lat, lon, radius) if since <= c["t"] < before]
    bigs = [c for c in near if c["mag"] >= 6]
    n = sum(1 for c in near if c["mag"] >= at_least and not any(timedelta(0) < c["t"] - b["t"] <= timedelta(days=30) for b in bigs))
    rate = n / (years * 365.0)
    return 1 - math.exp(-rate * WINDOW_DAYS)


def aftershock_pairs(cat: list[dict], since: datetime | None = None) -> list[dict]:
    """Every main shock in the catalogue since 2016 (4.5 and up are complete from then), its chances for the
    7 days from a day after it, and whether one came."""
    since = since or datetime(2016, 6, 1, tzinfo=timezone.utc)
    last = cat[-1]["t"] if cat else None
    out = []
    for i, m in enumerate(cat):
        if m["t"] < since or m["mag"] < (MAIN_MIN_NZ if in_nz(m["lon"], m["lat"]) else MAIN_MIN):
            continue
        start, end = m["t"] + timedelta(days=1), m["t"] + timedelta(days=1 + WINDOW_DAYS)
        if end > last:
            break
        before = [c for c in cat[max(0, i - 400):i] if m["t"] - c["t"] <= timedelta(days=30)]
        if not is_main(m, before):
            continue
        r = radius_km(m["mag"])
        after = [c for c in cat[i + 1:i + 3000] if c["t"] <= end]
        for th in thresholds(m["mag"]):
            hit = any(start <= c["t"] <= end and c["mag"] >= th and km(m["lat"], m["lon"], c["lat"], c["lon"]) <= r for c in after)
            base = background(cat, m["lat"], m["lon"], th, m["t"], r)
            out.append({"e": f"M{th:g}", "h": WINDOW_DAYS, "o": m["t"].date().isoformat(), "t": end.date().isoformat(),
                        "p": rj_chance(m["mag"], th, 1.0, 1.0 + WINDOW_DAYS), "a": int(hit),
                        "base": base if base is not None else 0.01})
    return out


def aftershock_backtest(q: Q, names: dict[str, str], table: Callable) -> dict | None:
    pairs = aftershock_pairs(catalogue(q))
    if not pairs:
        return None
    labels = {"M4.5": "aftershocks of 4.5 or more", "M5": "aftershocks of 5 or more", "M6": "aftershocks of 6 or more"}
    return {"label": LABELS["aftershock"], "unit": "chance", **table(pairs, HORIZONS["aftershock"], (), labels, odds=True)}


def _file(name: str):
    return local.home() / "forecasts" / name


def _read(name: str, default):
    try:
        return json.loads(_file(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(name: str, data) -> None:
    p = _file(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(p)


def keep_quakes(geojson: dict, now: datetime | None = None) -> dict:
    """Add a USGS feed's quakes to the kept list and note when it was read."""
    now = now or datetime.now(timezone.utc)
    with _lock:
        kept = _read(QUAKES_FILE, {"quakes": {}, "reads": []})
        for f in geojson.get("features", []):
            p = f.get("properties") or {}
            c = (f.get("geometry") or {}).get("coordinates") or []
            if p.get("mag") is None or p.get("time") is None or len(c) < 2 or not f.get("id"):
                continue
            t = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=p["time"])
            kept["quakes"][f["id"]] = {"t": t.isoformat(timespec="seconds"), "mag": float(p["mag"]), "lat": float(c[1]),
                                       "lon": float(c[0]), "name": p.get("title") or p.get("place") or "Earthquake"}
        cut = now - timedelta(days=QUAKE_KEEP_DAYS)
        kept["quakes"] = {k: v for k, v in kept["quakes"].items() if _ts(v["t"]) >= cut}
        span = max(1, int(geojson.get("days") or 30))
        kept["reads"] = [r for r in kept.get("reads", []) if _ts(r["at"]) >= cut][-500:] + [
            {"at": now.isoformat(timespec="seconds"), "from": (now - timedelta(days=span)).isoformat(timespec="seconds")}]
        _write(QUAKES_FILE, kept)
    return kept


def _recent(kept: dict) -> list[dict]:
    out = [{"id": k, **v, "t": _ts(v["t"])} for k, v in kept.get("quakes", {}).items()]
    out.sort(key=lambda r: r["t"])
    return out


def aftershock_now(q: Q, kept: dict | None = None, now: datetime | None = None,
                   country_of: Callable[[float, float], str | None] | None = None) -> list[dict]:
    """Chances for the next 7 days after each main shock of the last 3 days."""
    now = now or datetime.now(timezone.utc)
    kept = kept if kept is not None else _read(QUAKES_FILE, {"quakes": {}})
    recent = _recent(kept)
    cat = None
    out = []
    for m in recent:
        if now - m["t"] > timedelta(days=3) or m["t"] > now or m["mag"] < (MAIN_MIN_NZ if in_nz(m["lon"], m["lat"]) else MAIN_MIN):
            continue
        if not is_main(m, [o for o in recent if o is not m]):
            continue
        cat = catalogue(q) if cat is None else cat
        t1 = (now - m["t"]).total_seconds() / 86400
        start, end = now.replace(minute=0, second=0, microsecond=0), now.replace(minute=0, second=0, microsecond=0) + timedelta(days=WINDOW_DAYS)
        e = (country_of(m["lon"], m["lat"]) if country_of else None) or "world"
        r = radius_km(m["mag"])
        for th in thresholds(m["mag"]):
            p = rj_chance(m["mag"], th, t1, t1 + WINDOW_DAYS)
            base = background(cat, m["lat"], m["lon"], th, m["t"], r)
            seen = sum(1 for o in recent if m["t"] < o["t"] <= now and o["mag"] >= th and km(m["lat"], m["lon"], o["lat"], o["lon"]) <= r)
            why = [f"{m['name']} on {m['t']:%d %b %Y %H:%M} UTC, magnitude {m['mag']:.1f}",
                   f"{t1:.1f} days after the main shock: the rate of aftershocks falls off with time",
                   f"Counted within {r:.0f} km of it", f"Aftershocks of {th:g} or more so far: {seen}",
                   "Reasenberg and Jones model with its generic values"]
            if base is not None:
                why.append(f"In a usual week there: {100 * base:.1f}% chance")
            out.append({"family": "aftershock", "measure": _measure(th, m["id"]), "e": e, "h": WINDOW_DAYS,
                        "o": start.isoformat(timespec="minutes"), "t": end.isoformat(timespec="minutes"), "f": round(p, 4), "scale": 1.0,
                        "base": {"rate": base, "quake": m["name"], "mag": m["mag"],
                                                                         "lat": round(m["lat"], 3), "lon": round(m["lon"], 3)}, "why": why})
    return out


def aftershock_actuals(rs: list[dict], kept: dict | None = None) -> dict:
    """Yes once a big enough aftershock came in the window; no once a read covers the whole window and none came."""
    kept = kept if kept is not None else _read(QUAKES_FILE, {"quakes": {}, "reads": []})
    quakes = kept.get("quakes", {})
    reads = [(_ts(r["from"]), _ts(r["at"])) for r in kept.get("reads", [])]
    out = {}
    for r in rs:
        qid = r["measure"].split("|", 1)[-1]
        m = quakes.get(qid)
        if not m:
            continue
        th, start, end = at_least_of(r["measure"]), _ts(r["origin"]), _ts(r["target"])
        rad = radius_km(m["mag"])
        hit = any(k != qid and start <= _ts(o["t"]) <= end and o["mag"] >= th and km(m["lat"], m["lon"], o["lat"], o["lon"]) <= rad
                  for k, o in quakes.items())
        if hit:
            out[(r["entity"], r["target"])] = 1
        elif any(f <= start and a >= end + timedelta(hours=6) for f, a in reads):
            out[(r["entity"], r["target"])] = 0
    return out


# ============================================================================= fires
FIRES_FILE = "fire_weeks.json"
FIRE_MIN = 30  # a country needs this many fires in the week for a forecast
FIRE_KEEP_DAYS = 800


def keep_fires(by_country: dict[str, int], day: str | None = None) -> dict:
    day = day or datetime.now(timezone.utc).date().isoformat()
    with _lock:
        kept = _read(FIRES_FILE, {})
        kept[day] = {k: int(v) for k, v in by_country.items() if v}
        cut = (date.fromisoformat(day) - timedelta(days=FIRE_KEEP_DAYS)).isoformat()
        kept = {d: v for d, v in sorted(kept.items()) if d >= cut}
        _write(FIRES_FILE, kept)
    return kept


def _near_day(kept: dict, d: date, slack: int = 1) -> dict | None:
    for k in (0, -1, 1, -2, 2)[: 2 * slack + 1]:
        got = kept.get((d + timedelta(days=k)).isoformat())
        if got is not None:
            return got
    return None


def fire_point(kept: dict, e: str, d: date) -> tuple[float, list[str]] | None:
    """The log forecast of fires in the 7 days to d+7, from the counts kept up to d, and its reasons."""
    now = _near_day(kept, d, 0)
    if now is None:
        return None
    n = now.get(e, 0)
    l = math.log1p(n)
    month = [w.get(e, 0) for w in (_near_day(kept, d - timedelta(days=7 * k)) for k in range(1, 4)) if w is not None]
    why = [f"Fires in the last 7 days: {n:,}"]
    f = l
    if month:
        lm = sum(math.log1p(v) for v in month) / len(month)
        f = 0.75 * l + 0.25 * lm
        why.append(f"Weekly average over the 3 weeks before: {_fmt(sum(month) / len(month))}")
    ly_now, ly_next = _near_day(kept, d - timedelta(days=364), 2), _near_day(kept, d - timedelta(days=357), 2)
    if ly_now is not None and ly_next is not None:
        a, b = ly_now.get(e, 0), ly_next.get(e, 0)
        f += 0.6 * (math.log1p(b) - math.log1p(a))
        why.append(f"A year ago the next week went from {a:,} to {b:,}")
    else:
        why.append("Not yet a year of counts kept, so the time of year is not used")
    return f, why


def fire_pairs(kept: dict) -> list[dict]:
    out = []
    for day, now in kept.items():
        d = date.fromisoformat(day)
        nxt = _near_day(kept, d + timedelta(days=7), 1)
        if nxt is None:
            continue
        for e, n in now.items():
            if n < FIRE_MIN:
                continue
            got = fire_point(kept, e, d)
            if got:
                out.append({"e": e, "h": 7, "o": day, "t": (d + timedelta(days=7)).isoformat(), "lf": got[0], "f": math.expm1(got[0]),
                            "a": nxt.get(e, 0), "scale": max(n, 10), "base": {"last": n}})
    return out


def fire_range(pairs: list[dict]) -> tuple[float, float]:
    miss = [math.log1p(p["a"]) - p["lf"] for p in pairs]
    return (_q(miss, 0.1), _q(miss, 0.9)) if len(miss) >= 50 else (-0.7, 0.7)


def fires_backtest(names: dict[str, str], table: Callable) -> dict | None:
    kept = _read(FIRES_FILE, {})
    pairs = fire_pairs(kept)
    if not pairs:
        return None
    lo, hi = fire_range(pairs)
    for p in pairs:
        p["lo"], p["hi"] = math.expm1(p["lf"] + lo), math.expm1(p["lf"] + hi)
    return {"label": LABELS["fires"], "unit": "fires", "decimals": 0, **table(pairs, HORIZONS["fires"], ("last",), names)}


def fires_now(kept: dict | None = None, day: str | None = None, keys: tuple[str, ...] = ()) -> list[dict]:
    kept = kept if kept is not None else _read(FIRES_FILE, {})
    if not kept:
        return []
    day = day or max(kept)
    now = kept.get(day) or {}
    lo, hi = fire_range(fire_pairs(kept))
    d = date.fromisoformat(day)
    out = []
    for e, n in now.items():
        if n < FIRE_MIN and not (e in keys and n >= 5):
            continue
        got = fire_point(kept, e, d)
        if not got:
            continue
        f, why = got
        out.append({"family": "fires", "measure": "modis_7d", "e": e, "h": 7, "o": day, "t": (d + timedelta(days=7)).isoformat(),
                    "f": round(math.expm1(f)), "lo": round(max(0.0, math.expm1(f + lo))), "hi": round(math.expm1(f + hi)),
                    "scale": max(n, 10), "base": {"last": n}, "why": why + ["NASA FIRMS, MODIS fires of the last 7 days"]})
    return out


def fires_actuals(rs: list[dict]) -> dict:
    kept = _read(FIRES_FILE, {})
    out = {}
    for r in rs:
        got = _near_day(kept, date.fromisoformat(r["target"]), 1)
        if got is not None:
            out[(r["entity"], r["target"])] = got.get(r["entity"], 0)
    return out


_tries: dict[str, datetime] = {}


def _due(kind: str, hours: float = 2) -> bool:
    """At most one try every two hours of each read, so a site that is down is not asked every few minutes."""
    now = datetime.now(timezone.utc)
    if kind in _tries and now - _tries[kind] < timedelta(hours=hours):
        return False
    _tries[kind] = now
    return True


def daily(q: Q, settings: dict, fires_fn: Callable[[], dict] | None = None, quakes_fn: Callable[[], dict] | None = None,
          country_of: Callable[[float, float], str | None] | None = None, keys: tuple[str, ...] = ()) -> list[dict]:
    """Once a day while the app runs: read the fires and quakes of the last days, keep the counts, and
    make the fire and aftershock forecasts (returned as rows to save). Off with Settings > Forecasts."""
    if not settings.get("event_forecasts_live", True):
        return []
    rows: list[dict] = []
    today = datetime.now(timezone.utc).date().isoformat()
    if fires_fn and _read(FIRES_FILE, {}).get(today) is None and _due("fires"):
        try:
            got = fires_fn()
            if got.get("countries") and not got.get("note"):
                kept = keep_fires(got["countries"], today)
                rows += fires_now(kept, today, keys)
        except Exception as exc:  # noqa: BLE001 - tried again tomorrow
            log.info("fire counts not read: %s", exc)
    if quakes_fn:
        last = _read(QUAKES_FILE, {}).get("reads") or []
        if (not last or datetime.now(timezone.utc) - _ts(last[-1]["at"]) >= timedelta(hours=6)) and _due("quakes"):
            try:
                kept = keep_quakes(quakes_fn())
                rows += aftershock_now(q, kept, country_of=country_of)
            except Exception as exc:  # noqa: BLE001
                log.info("quakes not read: %s", exc)
    return rows


# ============================================================================= prices
PRICE_YEARS = 15
PRICE_ORIGINS = 120


def _ar1(r: np.ndarray) -> tuple[float, float]:
    """mean and persistence of monthly log changes"""
    mu = float(r.mean())
    x, y = r[:-1] - mu, r[1:] - mu
    den = float((x * x).sum())
    phi = float((x * y).sum() / den) if den > 0 else 0.0
    return mu, max(-0.5, min(0.8, phi))


def price_point(logs: list[float], h: int = 3) -> float | None:
    """The log price h months after the last, from the 15 years before."""
    if len(logs) < 61:
        return None
    r = np.diff(np.array(logs[-(PRICE_YEARS * 12 + 1):]))
    mu, phi = _ar1(r)
    out, last = logs[-1], float(r[-1]) - mu
    for _ in range(h):
        last *= phi
        out += mu + last
    return out


def price_pairs(points: list[list], h: int = 3, origins: int = PRICE_ORIGINS) -> list[dict]:
    """The model made again at each of the last ten years' months, from the months before only."""
    vals = [(d, v) for d, v in points if v is not None and v > 0]
    logs = [math.log(v) for _, v in vals]
    out = []
    for i in range(max(61, len(vals) - origins - h), len(vals) - h):
        f = price_point(logs[: i + 1], h)
        if f is None:
            continue
        out.append({"h": h, "o": vals[i][0], "t": vals[i + h][0], "lf": f, "f": math.exp(f), "a": vals[i + h][1],
                    "scale": vals[i][1], "base": {"naive": vals[i][1]}})
    return out


def _price_ids(q: Q) -> list[str]:
    from worldmodel_api import sectors
    try:
        return sectors._all_price_ids(q)
    except Exception:  # noqa: BLE001
        return []


def price_series(q: Q) -> tuple[dict[str, dict], dict[str, list[list]]]:
    from worldmodel_api import sectors
    ids = _price_ids(q)
    return sectors._price_meta(q, ids), sectors._monthly(q, ids)


def price_backtest(q: Q, names: dict[str, str], table: Callable) -> dict:
    meta, series = price_series(q)
    out = {}
    for i, pts in series.items():
        pairs = price_pairs(pts)
        if len(pairs) < 24 or i not in meta:
            continue
        lo, hi = _q([math.log(p["a"]) - p["lf"] for p in pairs], 0.1), _q([math.log(p["a"]) - p["lf"] for p in pairs], 0.9)
        e = "NZL" if i.startswith("anz_") else "world"
        for p in pairs:
            p["e"] = e
            p["lo"], p["hi"] = math.exp(p["lf"] + lo), math.exp(p["lf"] + hi)
        out[i] = {"label": meta[i]["name"], "unit": meta[i]["unit"], "decimals": meta[i].get("decimals"),
                  "rel_is_share": True, **table(pairs, HORIZONS["price"], ("naive",), names)}
    return out


def _month_name(s: str) -> str:
    return date.fromisoformat(s + "-01").strftime("%b %Y")


def price_now(q: Q) -> list[dict]:
    meta, series = price_series(q)
    out = []
    for i, pts in series.items():
        vals = [(d, v) for d, v in pts if v is not None and v > 0]
        if i not in meta or len(vals) < 61 or mk(vals[-1][0]) < mk(date.today().isoformat()[:7]) - 6:
            continue
        pairs = price_pairs(vals)
        if len(pairs) < 24:
            continue
        miss = [math.log(p["a"]) - p["lf"] for p in pairs]
        lo, hi = _q(miss, 0.1), _q(miss, 0.9)
        logs = [math.log(v) for _, v in vals]
        f = price_point(logs)
        d0, v0 = vals[-1]
        prev = dict(vals).get(ym(mk(d0) - 3))
        unit = meta[i]["unit"] or ""
        why = [f"Latest ({_month_name(d0)}): {_fmt(v0)} {unit}".strip(),
               f"Change over the 3 months before: {100 * (v0 / prev - 1):+.1f}%" if prev else None,
               "Monthly changes tend to carry on a little (fitted on the last 15 years)",
               f"Ranges from how far off it was over the last {len(pairs) // 12} years"]
        out.append({"family": "price", "measure": i, "e": "NZL" if i.startswith("anz_") else "world", "h": 3, "o": d0,
                    "t": ym(mk(d0) + 3), "f": math.exp(f), "lo": math.exp(f + lo), "hi": math.exp(f + hi), "scale": v0,
                    "base": {"naive": v0}, "why": [w for w in why if w]})
    return out


def price_actuals(q: Q, m: str) -> dict:
    from worldmodel_api import sectors
    series = sectors._monthly(q, [m])
    e = "NZL" if m.startswith("anz_") else "world"
    return {(e, d): v for d, v in series.get(m, [])}


def price_about(q: Q, m: str) -> dict:
    got = q("SELECT name, unit, decimals FROM indicators WHERE indicator_id = ?", [m])
    if got:
        return {"label": got[0]["name"], "unit": got[0]["unit"], "decimals": got[0]["decimals"], "rel_is_share": True}
    return {"label": m, "rel_is_share": True}


# ============================================================================= glue
def now_rows(q: Q) -> list[dict]:
    """The forecasts made at each new build (fires and aftershocks are made by daily() instead)."""
    rows = []
    for fn in (fighting_now, fighting_start_now, coup_now, price_now):
        try:
            rows += fn(q)
        except Exception as exc:  # noqa: BLE001 - one model failing leaves the others
            log.warning("event forecasts %s failed: %s", fn.__name__, exc)
    return rows + UM.now_rows(q) + EF.now_rows(q) + MF.now_rows(q)


def actuals(q: Q, family: str, m: str, rs: list[dict]) -> dict:
    if family in UM.FAMILIES:
        return UM.actuals(q, family, rs)
    if family in EF.FAMILIES:
        return EF.actuals(q, family, m, rs)
    if family in MF.FAMILIES:
        return MF.actuals(q, family, m, rs)
    if family == "fighting":
        return fighting_actuals(q)
    if family == "coup":
        return coup_actuals(q, rs)
    if family == "fighting_start":
        return fighting_start_actuals(q, rs)
    if family == "aftershock":
        return aftershock_actuals(rs)
    if family == "fires":
        return fires_actuals(rs)
    if family == "price":
        return price_actuals(q, m)
    return {}


def about(q: Q, family: str, m: str) -> dict:
    if family in UM.FAMILIES:
        return UM.about(family)
    if family in EF.FAMILIES:
        return EF.about(q, family, m)
    if family in MF.FAMILIES:
        return MF.about(q, family, m)
    if family == "fighting":
        return {"label": LABELS["fighting"], "unit": "deaths", "decimals": 0}
    if family == "coup":
        return {"label": LABELS["coup"], "unit": "chance"}
    if family == "fighting_start":
        return {"label": LABELS["fighting_start"], "unit": "chance"}
    if family == "aftershock":
        return {"label": f"Aftershock of {at_least_of(m):g} or more within 7 days (chance)", "unit": "chance"}
    if family == "fires":
        return {"label": LABELS["fires"], "unit": "fires", "decimals": 0}
    return price_about(q, m)


def backtest(q: Q, family: str, names: dict[str, str], table: Callable):
    if family in UM.FAMILIES:
        return UM.backtest(q, family, names, table)
    if family in EF.FAMILIES:
        return EF.backtest(q, family, names, table)
    if family in MF.FAMILIES:
        return MF.backtest(q, family, names, table)
    if family == "fighting":
        return fighting_backtest(q, names, table)
    if family == "coup":
        return coup_backtest(q, names, table)
    if family == "fighting_start":
        return fighting_start_backtest(q, names, table)
    if family == "aftershock":
        return aftershock_backtest(q, names, table)
    if family == "fires":
        return fires_backtest(names, table)
    if family == "price":
        return price_backtest(q, names, table)
    raise ValueError(family)
