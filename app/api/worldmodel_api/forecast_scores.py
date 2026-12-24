"""How good are the app's forecasts? Back-tests and a running record, for every kind of forecast it makes.

Four kinds of forecast are scored:

    disease    the flu and RSV season forecasts (disease_forecast.py), 1, 2, 4 and 8 weeks ahead
    stat       the statistical forecast of yearly figures (the Forecast button on charts,
               contract forecast.py), 1, 2, 3 and 5 years ahead
    nowcast    this quarter's GDP growth before the official figure (outlook.py)
    recession  the odds of a recession starting within twelve months (outlook.py)
    fighting, coup, aftershock, fires, price
               deaths in fighting next month, coup attempts within 12 months, aftershocks within 7
               days of a big quake, fires next week and commodity prices in 3 months (event_models.py,
               which says how each is made and back-tested)
    monthly, policy, market, storage
               next month's economic figures, central bank cuts and rises within 3 months, market ranges
               30 days ahead and gas storage in 4 weeks (econ_forecasts.py, through event_models.py)
    weekly, quake, crisis, crop, port
               COVID, measles, dengue and other weekly diseases, big quakes near a country next month,
               CrisisWatch rating a country Deteriorated, crop health in 4 weeks and port traffic in 2
               weeks (more_forecasts.py, through event_models.py)

Back-test ("rolling origin")
    The forecast is made again at each past point using only the figures there were then, and set
    against what came. Flu and RSV: every week of the last few years (Settings > Forecasts, 3 by
    default). Yearly figures: each of the last ten years. Nowcasts: each of the last 20 quarters.
    Recession odds: every third month of the last 15 years, the model refitted each time on the
    recessions known by then.

Baselines (the forecast has to beat these to be worth anything)
    disease    "same as last week" and "usual for this week of the year" (the 2015-2019 average)
    stat       "last value carries on"
    nowcast    "last quarter's growth again"
    recession  the share of months a recession followed (the model's own base rate)

Scores
    typical miss   mean absolute miss: in the figure's own units for one country; pooled across
                   countries as a share of the usual peak (disease) or of the figure (levels such
                   as population), else in its units (rates such as growth)
    skill          how much smaller the typical miss is than the best baseline's (0% = no better,
                   negative = worse)
    in range       how often what came fell inside the forecast's 80% range (80% is right; less
                   means the ranges are too narrow)
    Brier score    for the recession odds: (chance - outcome)^2, 0 perfect; skill against the base rate

Running record
    After each new build (refresh) the forecasts of the moment are saved to
    <data folder>/forecasts/log.sqlite, the first one made from each set of figures, and each is
    scored once its figure comes in. Settings > Forecasts can stop the saving.

Everything is worked out in one background thread after each new build, kept on disk per build
(<data folder>/forecasts/scores-<build>.json), and read by the Forecasts page's Scores tab.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import threading
import time
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from worldmodel_contract import disease as D
from worldmodel_contract import forecast as statforecast
from worldmodel_contract import local

from worldmodel_api import quiet
from worldmodel_api import disease_forecast as DF
from worldmodel_api import event_models as EM
from worldmodel_api import forecast_checks as FC
from worldmodel_api import outlook
from worldmodel_api.disease import split_week, usual_for_week, weekly

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]

HORIZONS = {"disease": (1, 2, 4, 8), "stat": (1, 2, 3, 5), "nowcast": (0,), "recession": (12,), **EM.HORIZONS}
HORIZON_UNIT = {"disease": "weeks", "stat": "years", "nowcast": "quarters", "recession": "months", **EM.HORIZON_UNIT}
ODDS = {"recession", *EM.ODDS}  # forecasts that are chances, scored by Brier score
STAT_DEFAULT = ("gdp_growth", "inflation", "unemployment", "pop_total", "life_expectancy", "tfr", "govt_debt_gdp",
                "gdp_per_capita_usd")
STAT_ORIGINS = 10        # yearly figures: forecasts made from each of the last ten years
SCORES_VERSION = 3       # bump when a model or score changes, so saved scores are worked out again without a new build
STAT_METHODS_FILE = "stat_methods.json"  # yearly figures: the method that did best over every country, per figure
RECESSION_YEARS = 15     # recession odds: origins over the last fifteen years ...
RECESSION_STEP = 3       # ... every third month
KEY = D.KEY
YEARLY_MAX = 200         # Settings > Forecasts: yearly figures whose forecasts are saved (the headline eight, then the most covered)
PARTS_DEFAULT = ("disease", "nowcast", "recession", *(f"stat:{i}" for i in STAT_DEFAULT), *EM.FAMILIES, "live")
BASE_NAMES = {"last": "Same as last time", "usual": "Usual for the time of year", "naive": "Last value carries on",
              "prev": "Last quarter's growth again", "rate": "Base rate"}


# ============================================================================= scoring
def summarise(pairs: list[dict], bases: tuple[str, ...]) -> dict:
    """Scores of a set of pairs {f, lo, hi, a, scale, base: {name: value}}: n, mae (own units),
    rel (mean miss / scale), bias, cover (share inside lo-hi), base mae and rel per baseline, skill."""
    n = len(pairs)
    if not n:
        return {"n": 0}
    rel = sum(abs(p["f"] - p["a"]) / p["scale"] for p in pairs) / n
    out = {"n": n, "mae": sum(abs(p["f"] - p["a"]) for p in pairs) / n, "rel": rel,
           "bias": sum(p["f"] - p["a"] for p in pairs) / n, "base": {}}
    ranged = [p for p in pairs if p.get("lo") is not None and p.get("hi") is not None]
    out["cover"] = sum(1 for p in ranged if p["lo"] <= p["a"] <= p["hi"]) / len(ranged) if ranged else None
    best = None
    for b in bases:
        got = [p for p in pairs if p["base"].get(b) is not None]
        if len(got) < n:  # a baseline missing for some pairs is scored on the pairs it has, but never "best"
            if got:
                out["base"][b] = {"mae": sum(abs(p["base"][b] - p["a"]) for p in got) / len(got),
                                  "rel": sum(abs(p["base"][b] - p["a"]) / p["scale"] for p in got) / len(got), "n": len(got)}
            continue
        r = sum(abs(p["base"][b] - p["a"]) / p["scale"] for p in pairs) / n
        out["base"][b] = {"mae": sum(abs(p["base"][b] - p["a"]) for p in pairs) / n, "rel": r, "n": n}
        if best is None or r < out["base"][best]["rel"]:
            best = b
    out["best_base"] = best
    out["skill"] = (1 - rel / out["base"][best]["rel"]) if best and out["base"][best]["rel"] > 0 else None
    return out


def summarise_odds(pairs: list[dict]) -> dict:
    """Scores of chances {p, a (0/1), base}: Brier score, the base rate's, skill, events, mean chance."""
    n = len(pairs)
    if not n:
        return {"n": 0}
    brier = sum((p["p"] - p["a"]) ** 2 for p in pairs) / n
    base = sum((p["base"] - p["a"]) ** 2 for p in pairs) / n
    hits = [p for p in pairs if p["a"] == 1]
    return {"n": n, "brier": brier, "base_brier": base, "skill": (1 - brier / base) if base > 0 else None,
            "events": len(hits), "mean_p": sum(p["p"] for p in pairs) / n, "rate": len(hits) / n,
            "mean_p_events": sum(p["p"] for p in hits) / len(hits) if hits else None,
            "mean_p_none": sum(p["p"] for p in pairs if p["a"] == 0) / (n - len(hits)) if n > len(hits) else None}


def _r(v, k: int = 4):
    return None if v is None else round(v, k)


def _tidy(s: dict) -> dict:
    """Round a summary for the page."""
    out = {k: (_r(v) if isinstance(v, float) else v) for k, v in s.items() if k != "base"}
    if "base" in s:
        out["base"] = {b: {"mae": _r(v["mae"]), "rel": _r(v["rel"]), "n": v["n"]} for b, v in s["base"].items()}
    return out


def table(pairs: list[dict], horizons: tuple[int, ...], bases: tuple[str, ...], names: dict[str, str],
          odds: bool = False) -> dict:
    """Pooled scores by horizon (all countries, and the key four), and each country's by horizon."""
    score = (lambda ps: _tidy(summarise_odds(ps))) if odds else (lambda ps: _tidy(summarise(ps, bases)))
    by_h: dict[int, list] = defaultdict(list)
    by_eh: dict[tuple[str, int], list] = defaultdict(list)
    for p in pairs:
        by_h[p["h"]].append(p)
        by_eh[(p["e"], p["h"])].append(p)
    pooled = []
    for h in horizons:
        ps = by_h.get(h, [])
        if ps:
            pooled.append({"h": h, "group": "all", **score(ps)})
            key = [p for p in ps if p["e"] in KEY]
            if key:
                pooled.append({"h": h, "group": "key", **score(key)})
    ents = sorted({e for e, _ in by_eh}, key=lambda e: (e not in KEY, KEY.index(e) if e in KEY else 0, names.get(e, e)))
    countries = [{"e": e, "name": names.get(e, e), "h": h, **score(by_eh[(e, h)])} for e in ents for h in horizons if (e, h) in by_eh]
    when = sorted(p["t"] for p in pairs if p.get("t"))
    return {"pooled": pooled, "countries": countries, "from": when[0] if when else None, "to": when[-1] if when else None,
            "n": len(pairs)}


# ============================================================================= disease
def _signal(everyone, south: bool, when: date, cache: dict) -> float | None:
    key = (south, when.year, when.month)
    if key not in cache:
        cache[key] = DF.hemisphere_signal(everyone, south, date(when.year, when.month, 1))["ratio"]
    return cache[key]


def disease_pairs(pts: list[tuple[date, float]], everyone: dict, origins_from: date, e: str, cache: dict,
                  horizons: tuple[int, ...] = HORIZONS["disease"]) -> list[dict]:
    """The season forecast made after each week from origins_from on, from the weeks before, against what came."""
    if len(pts) < 52 * 4:
        return []
    dates = [d for d, _ in pts]
    actual = dict(pts)
    out = []
    start = bisect_right(dates, origins_from - timedelta(days=1))
    for i in range(start, len(pts)):
        d0 = dates[i]
        if all(d0 + timedelta(weeks=h) not in actual for h in horizons):
            continue
        before = pts[: i + 1]
        south = split_week(before) == 1
        f = DF.forecast(before, _signal(everyone, not south, d0, cache), d0, calib=False)
        if not f:
            continue
        fc = {p[1]: p for p in f["points"]}
        scale = f["normal_peak"] or 1.0
        seen = f["weeks_seen"] > 0  # the blend with the latest week is only made once the season has weeks seen
        for h in horizons:
            t = d0 + timedelta(weeks=h)
            p = fc.get(t.isoformat())
            if t not in actual or not p:
                continue
            out.append({"e": e, "h": h, "o": d0.isoformat(), "t": t.isoformat(), "f": p[2], "lo": p[3], "hi": p[4],
                        "m": p[5], "seen": seen,
                        "a": actual[t], "scale": scale, "base": {"last": before[-1][1], "usual": usual_for_week(before, t)}})
    return out


CALIB_MIN = 200  # back-test pairs a number of weeks ahead needs before its own blend and range are used


def _q(vals: list[float], p: float) -> float:
    s = sorted(vals)
    return s[min(len(s) - 1, max(0, int(p * (len(s) - 1))))]


def fit_calib(pairs: list[dict]) -> dict:
    """The share given to the latest week and the 10%/90% log misses, for each number of weeks ahead, from
    back-test pairs (paths' median m, the latest week, what came)."""
    out = {}
    for h in sorted({p["h"] for p in pairs}):
        ps = [p for p in pairs if p["h"] == h and p["seen"]]
        if len(ps) < CALIB_MIN:
            out[h] = dict(DF._cal(DF.DEFAULT_CALIB, h), n=len(ps), default=True)
            continue
        best = None
        for i in range(21):
            w = i / 20
            cal = {"w": w, "lo": 0.0, "hi": 0.0}
            miss = sum(abs(DF.blend(p["base"]["last"], p["m"], cal)[0] - p["a"]) / p["scale"] for p in ps)
            if best is None or miss < best[1]:
                best = (w, miss)
        w = best[0]
        logs = [math.log(p["a"] + DF.OFFSET) - math.log(DF.blend(p["base"]["last"], p["m"], {"w": w, "lo": 0, "hi": 0})[0] + DF.OFFSET)
                for p in ps]
        out[h] = {"w": w, "lo": round(_q(logs, 0.1), 4), "hi": round(_q(logs, 0.9), 4), "n": len(ps)}
    return out


def apply_calib(pairs: list[dict], cal: dict) -> None:
    """The blended forecast and range on each pair (in place); pairs before the season's first weeks keep the paths'."""
    for p in pairs:
        if p["seen"]:
            p["f"], p["lo"], p["hi"] = DF.blend(p["base"]["last"], p["m"], DF._cal(cal, p["h"]))


def calibrate(pairs: list[dict]) -> dict:
    """Learn the blend and ranges, and score them fairly: each half of the back-test (older and newer origins)
    is scored with what was learned from the other half; what is kept is learned from all of it."""
    cut = sorted(p["o"] for p in pairs)[len(pairs) // 2] if pairs else ""
    old, new = [p for p in pairs if p["o"] < cut], [p for p in pairs if p["o"] >= cut]
    apply_calib(new, fit_calib(old) if old else DF.DEFAULT_CALIB)
    apply_calib(old, fit_calib(new) if new else DF.DEFAULT_CALIB)
    return {h: v for h, v in fit_calib(pairs).items()}


def disease_backtest(q: Q, years: int, names: dict[str, str], measures: list[str] | None = None) -> dict:
    """Back-test each measure; the blend with the latest week and the ranges are learned here (and kept for
    the live forecasts), scored fairly (see calibrate), with the paths alone ("paths_only") beside them."""
    out, learned = {}, {}
    for m in measures or list(DF.SIGNAL):
        own = weekly(q, m)
        if not own:
            continue
        everyone = own if DF.SIGNAL[m] == m else weekly(q, DF.SIGNAL[m])
        last = max(p[-1][0] for p in own.values() if p)
        since = last - timedelta(days=round(365.25 * years))
        cache: dict = {}
        pairs = []
        for e, pts in own.items():
            if pts and pts[-1][0] >= since:
                pairs += disease_pairs(pts, everyone, since, e, cache)
        if pairs:
            paths_only = table([dict(p, f=p["m"]) for p in pairs], HORIZONS["disease"], ("last", "usual"), names)
            cal = calibrate(pairs)
            learned[m] = {str(h): {k: v[k] for k in ("w", "lo", "hi")} for h, v in cal.items() if not v.get("default")}
            meta = D.MEASURE.get(m, {"label": m, "unit": ""})
            out[m] = {"label": meta["label"], "unit": meta.get("unit", ""), "years": years,
                      **table(pairs, HORIZONS["disease"], ("last", "usual"), names),
                      "calib": {str(h): v for h, v in cal.items()},
                      "paths_only": [r for r in paths_only["pooled"] if r["group"] == "all"]}
    if learned:
        DF.save_calib({m: v for m, v in learned.items() if v})
    return out


# ============================================================================= yearly figures (the Forecast button)
def _yearly(q: Q, indicator: str) -> tuple[dict, dict[str, list[tuple[int, float]]]]:
    meta = q("SELECT name, unit, decimals, bound_min, bound_max FROM indicators WHERE indicator_id = ?", [indicator])
    if not meta:
        return {}, {}
    got = q("""SELECT s.entity_id AS e, year(s.period_start) AS y, s.value AS v FROM series s JOIN entities n USING (entity_id)
               WHERE s.indicator_id = ? AND s.freq = 'A' AND s.status = 'E' AND s.variant = 'central' AND s.breakdown = ''
                 AND n.type = 'country' AND s.value IS NOT NULL
                 AND s.source_id = (SELECT source_id FROM indicator_sources WHERE indicator_id = ? ORDER BY rank LIMIT 1)
               ORDER BY 1, 2""", [indicator, indicator])
    by: dict[str, list] = defaultdict(list)
    for r in got:
        by[r["e"]].append((int(r["y"]), float(r["v"])))
    return meta[0], dict(by)


def _bounds(meta: dict) -> tuple[float, float]:
    return (meta["bound_min"] if meta.get("bound_min") is not None else -1e18,
            meta["bound_max"] if meta.get("bound_max") is not None else 1e18)


def stat_pairs(series: list[tuple[int, float]], meta: dict, e: str, origins: int = STAT_ORIGINS,
               horizons: tuple[int, ...] = HORIZONS["stat"], model: str | None = None) -> list[dict]:
    """The yearly forecast made from each of the last `origins` years, from the years before, against what came."""
    ys, vs = statforecast.recent_run([y for y, _ in series], [v for _, v in series])
    if len(vs) < statforecast.MIN_POINTS + 1:
        return []
    actual = dict(zip(ys, vs))
    log_scale = statforecast.use_log(vs, meta.get("unit"))
    out = []
    for cut in range(max(statforecast.MIN_POINTS, len(ys) - origins), len(ys)):
        o = ys[cut - 1]
        try:
            f = statforecast.forecast(ys[:cut], vs[:cut], max(horizons), meta.get("unit"), _bounds(meta), model=model)
        except ValueError:
            continue
        pts = {p["year"]: p for p in f["points"]}
        for h in horizons:
            if o + h in actual and o + h in pts:
                a, p = actual[o + h], pts[o + h]
                out.append({"e": e, "h": h, "o": str(o), "t": str(o + h), "f": p["mean"], "lo": p["lo80"], "hi": p["hi80"],
                            "lo95": p["lo95"], "hi95": p["hi95"], "a": a, "scale": abs(a) if log_scale and a else 1.0,
                            "base": {"naive": vs[cut - 1]}})
    return out


def _near_skill(pairs: list[dict]) -> float | None:
    """Pooled skill against "no change" one and two years ahead: what decides a figure's method."""
    ps = [p for p in pairs if p["h"] in (1, 2)]
    f = sum(abs(p["f"] - p["a"]) / p["scale"] for p in ps)
    b = sum(abs(p["base"]["naive"] - p["a"]) / p["scale"] for p in ps)
    return 1 - f / b if ps and b > 0 else None


def stat_methods() -> dict[str, str]:
    try:
        return json.loads((local.home() / "forecasts" / STAT_METHODS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_method(indicator: str, method: str | None) -> None:
    got = stat_methods()
    if method:
        got[indicator] = method
    else:
        got.pop(indicator, None)
    p = local.home() / "forecasts" / STAT_METHODS_FILE
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(got), encoding="utf-8")
    except OSError:
        pass


def pick_honestly(tried: dict[str, list[dict]], default: str = "auto", margin: float = 0.02) -> dict:
    """Which method to use, chosen the fair way: picked on the older half of the back-test's forecast dates and
    scored on the newer half, which had no say in the pick (as FutureEval ranks bots on one set of questions and
    compares them on another). Also the pick from all of it, for the forecasts made from now on.

    A method has to beat the default by `margin` to be picked. Returns {picked_on_older, score_pairs (the newer
    half, with the method picked on the older), cut (the first newer date), for_future, skills_all, skills_older,
    skills_newer}."""
    def best_of(sk: dict[str, float | None]) -> str:
        b = max((m for m in sk if sk[m] is not None), key=lambda m: sk[m], default=default)
        if b != default and (sk.get(default) is None or sk[b] >= sk[default] + margin):
            return b
        return default
    origins = sorted({p["o"] for p in tried.get(default, [])})
    cut = origins[len(origins) // 2] if len(origins) >= 2 else None
    older = {m: [p for p in ps if cut is None or p["o"] < cut] for m, ps in tried.items()}
    newer = {m: [p for p in ps if cut is not None and p["o"] >= cut] for m, ps in tried.items()}
    sk_all = {m: _near_skill(ps) for m, ps in tried.items()}
    sk_old = {m: _near_skill(ps) for m, ps in older.items()}
    sk_new = {m: _near_skill(ps) for m, ps in newer.items()}
    on_older = best_of(sk_old)
    return {"picked_on_older": on_older, "score_pairs": newer.get(on_older) or tried.get(on_older, []), "cut": cut,
            "for_future": best_of(sk_all), "skills_all": sk_all, "skills_older": sk_old, "skills_newer": sk_new}


def stat_backtest(q: Q, indicator: str, names: dict[str, str], light: bool | None = None) -> dict | None:
    """Each country's own best method (the default, "auto"), the team of the three best, and each method used for
    every country, made again from the past. The method is picked fairly (pick_honestly): on the older half of the
    forecast dates, and the scores shown are of the newer half only, which had no say in the pick. For the saved
    forecasts from then on the pick over all of it is used (stat_methods.json)."""
    meta, by = _yearly(q, indicator)
    if not by:
        return None
    tried: dict[str, list[dict]] = {}
    light = indicator not in STAT_DEFAULT if light is None else light  # the wider list: fewer methods tried, to keep it quick
    for m in ((None, "naive", "team") if light else (None, *statforecast.MODELS, "team")):
        ps = []
        for e, s in by.items():
            ps += stat_pairs(s, meta, e, model=m)
        tried[m or "auto"] = ps
    if not tried["auto"]:
        return None
    pick = pick_honestly(tried)
    best = pick["for_future"]
    _save_method(indicator, None if best == "auto" else best)
    pairs = pick["score_pairs"]
    t = table(pairs, HORIZONS["stat"], ("naive",), names)
    t["method"] = best
    t["method_scored"] = pick["picked_on_older"]
    t["honest"] = {"picked_on": f"forecasts made before {pick['cut']}" if pick["cut"] else None,
                   "scored_on": f"forecasts made from {pick['cut']} on" if pick["cut"] else None,
                   "flattering_skill": _r(pick["skills_all"].get(best)),
                   "fair_skill": _r(pick["skills_newer"].get(pick["picked_on_older"]))}
    t["methods"] = {m: (round(s, 3) if s is not None else None) for m, s in pick["skills_newer"].items()}
    t["method_names"] = {**statforecast.MODEL_NAMES, "auto": "Each country's own best method"}
    for row in t["pooled"] + t["countries"]:  # the 95% range too
        sel = [p for p in pairs if p["h"] == row["h"] and (row.get("e") == p["e"] if "e" in row
                                                            else row["group"] == "all" or p["e"] in KEY)]
        row["cover95"] = _r(sum(1 for p in sel if p["lo95"] <= p["a"] <= p["hi95"]) / len(sel)) if sel else None
    return {"indicator": indicator, "label": meta["name"], "unit": meta["unit"], "decimals": meta["decimals"],
            "rel_is_share": statforecast.use_log([1.0], meta["unit"]), "origins": STAT_ORIGINS, **t}


# ============================================================================= nowcasts and recession odds
def nowcast_pairs(track: list[dict], e: str) -> list[dict]:
    """The nowcast track (each quarter estimated from those before) as pairs; the 80% range from the misses before each."""
    out = []
    for i, t in enumerate(track):
        prior = [x["actual"] - x["estimate"] for x in track[:i]]
        rmse = math.sqrt(sum(v * v for v in prior) / len(prior)) if len(prior) >= 6 else None
        out.append({"e": e, "h": 0, "o": t["quarter"], "t": t["quarter"], "f": t["estimate"], "a": t["actual"], "scale": 1.0,
                    "lo": t["estimate"] - 1.2816 * rmse if rmse else None, "hi": t["estimate"] + 1.2816 * rmse if rmse else None,
                    "base": {"prev": t.get("before")}})
    return out


def nowcast_backtest(q: Q, version: str, names: dict[str, str]) -> dict | None:
    F = outlook.fit(q, version)
    pairs = []
    for e in F["gdp"]:
        n = outlook.nowcast(q, e, version, remember=False)
        pairs += nowcast_pairs(n.get("track") or [], e)
    if not pairs:
        return None
    return {"label": "GDP growth this quarter (nowcast)", "unit": "%", **table(pairs, HORIZONS["nowcast"], ("prev",), names)}


def recession_pairs(F: dict, years: int = RECESSION_YEARS, step: int = RECESSION_STEP) -> list[dict]:
    """The pooled recession model refitted at each origin on what was known then, and its odds for every country."""
    panel, gdp = F["panel"], F["gdp"]
    if not panel:
        return []
    last = max((max(r) for r in panel.values() if r), default=None)
    if last is None:
        return []
    full = {e: outlook.recessions(g) for e, g in gdp.items()}
    out = []
    for o in range(last - years * 12, last - 11, step):
        known = {}
        for e, g in gdp.items():
            gk = {m: v for m, v in g.items() if m + 5 <= o}
            if gk:
                known[e] = (outlook.recessions(gk), max(gk))
        models = {}
        for name, feats in outlook.MODELS:
            X, y = [], []
            for e, rows in panel.items():
                if e not in known:
                    continue
                recs, lq = known[e]
                for m, f in rows.items():
                    if m > o or any(f[k] is None for k in feats):
                        continue
                    lab = outlook._label(m, recs, lq)
                    if lab is not None:
                        X.append([f[k] for k in feats])
                        y.append(lab)
            if len(y) < 60 or sum(y) < 5:
                continue
            Xa = np.array(X, dtype=float)
            mu, sd = Xa.mean(0), Xa.std(0)
            sd[sd == 0] = 1
            w = outlook.logit(np.c_[np.ones(len(Xa)), (Xa - mu) / sd], np.array(y, dtype=float))
            models[name] = {"features": feats, "w": w.tolist(), "mu": mu.tolist(), "sd": sd.tolist(), "base": float(np.mean(y))}
        if not models:
            continue
        for e, rows in panel.items():
            f = rows.get(o)
            name = outlook._pick(models, f) if f else None
            if not name or e not in gdp:
                continue
            a = outlook._label(o, full[e], max(gdp[e]))
            if a is None:
                continue
            p, _ = outlook._prob(models[name], f)
            out.append({"e": e, "h": 12, "o": outlook.md(o).isoformat()[:7], "t": outlook.md(o + 12).isoformat()[:7],
                        "p": p, "a": a, "base": models[name]["base"]})
    return out


def recession_backtest(q: Q, version: str, names: dict[str, str], tab: Callable | None = None) -> dict | None:
    pairs = recession_pairs(outlook.fit(q, version))
    if not pairs:
        return None
    return {"label": "Recession starting within 12 months (odds)", "unit": "chance", "years": RECESSION_YEARS,
            **(tab or table)(pairs, HORIZONS["recession"], (), names, odds=True)}


def odds_backtest(q: Q, part: str, version: str, names: dict[str, str], correct: bool = True) -> dict | None:
    """A chance model's back-test, and from its chances the correction learned (forecast_checks.learn) and kept for
    the forecasts saved from now on (only when it helped the newer half); with the "when it said X%" bins."""
    got: list[dict] = []

    def tab(pairs, *a, **k):
        got.extend(pairs)
        return table(pairs, *a, **k)
    res = recession_backtest(q, version, names, tab) if part == "recession" else EM.backtest(q, part, names, tab)
    if res and got:
        cal = FC.learn(got)
        if not correct:
            cal = dict(cal, use=False, why="Correction switched off in Settings > Forecasts; raw chances kept within 2-98%")
        FC.save_recal(part, cal)
        res["calibration"] = cal
    return res


# ============================================================================= the running record
def _db() -> sqlite3.Connection:
    p = local.home() / "forecasts" / "log.sqlite"
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=30)
    con.execute("""CREATE TABLE IF NOT EXISTS made (
        family TEXT, measure TEXT, entity TEXT, origin TEXT, target TEXT, horizon INTEGER,
        value REAL, lo REAL, hi REAL, scale REAL, bases TEXT, made_at TEXT, build TEXT,
        PRIMARY KEY (family, measure, entity, origin, target))""")
    if "why" not in {r[1] for r in con.execute("PRAGMA table_info(made)")}:
        con.execute("ALTER TABLE made ADD COLUMN why TEXT")  # the reasons at the time (kept from December 2026)
    if "inputs" not in {r[1] for r in con.execute("PRAGMA table_info(made)")}:
        con.execute("ALTER TABLE made ADD COLUMN inputs TEXT")  # the model's inputs as numbers, to say why a call moved (trouble.py)
    con.execute("""CREATE TABLE IF NOT EXISTS revisions (
        family TEXT, measure TEXT, entity TEXT, origin TEXT, target TEXT, value REAL, lo REAL, hi REAL,
        made_at TEXT, build TEXT, why TEXT, inputs TEXT)""")  # every later call that differs from the one before (trouble.py)
    con.execute("CREATE INDEX IF NOT EXISTS revisions_key ON revisions (family, entity, made_at)")
    con.execute("""CREATE TABLE IF NOT EXISTS held (
        family TEXT, measure TEXT, entity TEXT, origin TEXT, target TEXT, horizon INTEGER,
        value REAL, lo REAL, hi REAL, reason TEXT, held_at TEXT, build TEXT,
        PRIMARY KEY (family, measure, entity, origin, target))""")  # forecasts the guard checks stopped (forecast_checks.py)
    return con


def _setting(key: str) -> bool:
    try:
        return bool((SCORES.settings() if SCORES.settings else {}).get(key, True))
    except Exception:  # noqa: BLE001
        return True


def _guards_on() -> bool:
    return _setting("forecast_guards")


def save(rows: list[dict], build: str, con: sqlite3.Connection | None = None) -> int:
    """Keep forecasts not kept before (the first made from each set of figures). Returns how many were new."""
    if not rows:
        return 0
    own = con is None
    con = con or _db()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows, held = FC.screen(rows, ODDS, on=_guards_on(), recal=None if _setting("forecast_recalibrate") else {})
    if held:
        con.executemany("""INSERT OR REPLACE INTO held (family, measure, entity, origin, target, horizon, value, lo, hi, reason,
                           held_at, build) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        [(r["family"], r["measure"], r["e"], r["o"], r["t"], r["h"],
                          r["f"] if isinstance(r.get("f"), (int, float)) and math.isfinite(r["f"]) else None,
                          r.get("lo"), r.get("hi"), r["reason"], now, build) for r in held])
        log.info("%d forecasts held by the guard checks (first: %s)", len(held), held[0]["reason"])
    before = con.total_changes
    con.executemany("""INSERT OR IGNORE INTO made (family, measure, entity, origin, target, horizon, value, lo, hi, scale,
                       bases, made_at, build, why, inputs) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [(r["family"], r["measure"], r["e"], r["o"], r["t"], r["h"], r["f"], r.get("lo"), r.get("hi"),
                      r.get("scale", 1.0), json.dumps(r.get("base", {})), now, build,
                      json.dumps(r["why"]) if r.get("why") else None,
                      json.dumps(r["inputs"]) if r.get("inputs") else None) for r in rows])
    n = con.total_changes - before
    if _setting("trouble_revisions"):
        _revise(con, rows, now, build)
    con.commit()
    if own:
        con.close()
    return n


REVISED = ("downturn", "recession", "currency_crash", "crisis", "coup", "protest_wave", "fighting", "fighting_start", "quake")  # the Trouble ahead kinds


def _revise(con: sqlite3.Connection, rows: list[dict], now: str, build: str) -> int:
    """Keep each Trouble ahead call that differs from the last one kept for its country and kind (a new month's call,
    or the same month's call moved by revised figures or a refitted model), so the page can show how it moved."""
    rows = [r for r in rows if r["family"] in REVISED and isinstance(r.get("f"), (int, float))]
    if not rows:
        return 0
    last: dict[tuple, tuple] = {}
    for fam, m, e, o, v in con.execute(
            """SELECT family, measure, entity, origin, value FROM (
                 SELECT family, measure, entity, origin, value, made_at FROM revisions
                 UNION ALL SELECT family, measure, entity, origin, value, made_at FROM made WHERE family IN (%s))
               ORDER BY made_at""" % ", ".join("?" * len(REVISED)), REVISED):
        last[(fam, m, e)] = (o, v)
    new = []
    for r in rows:
        o, v = last.get((r["family"], r["measure"], r["e"]), (None, None))
        f = float(r["f"])
        if o == r["o"] and v is not None and abs(f - v) <= max(1e-4, 1e-3 * abs(v)):
            continue
        new.append((r["family"], r["measure"], r["e"], r["o"], r["t"], f, r.get("lo"), r.get("hi"), now, build,
                    json.dumps(r["why"]) if r.get("why") else None, json.dumps(r["inputs"]) if r.get("inputs") else None))
    con.executemany("""INSERT INTO revisions (family, measure, entity, origin, target, value, lo, hi, made_at, build, why, inputs)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", new)
    return len(new)


def trouble_calls(con: sqlite3.Connection | None = None, entity: str | None = None) -> list[dict]:
    """Every Trouble ahead call kept (first calls and later revisions), oldest first, for one country or all."""
    own = con is None
    con = con or _db()
    try:
        ph = ", ".join("?" * len(REVISED))
        where, args = (" AND entity = ?", [entity]) if entity else ("", [])
        cur = con.execute(f"""SELECT family, measure, entity, origin, target, value, lo, hi, made_at, why, inputs FROM made
                              WHERE family IN ({ph}){where}
                              UNION ALL SELECT family, measure, entity, origin, target, value, lo, hi, made_at, why, inputs
                              FROM revisions WHERE family IN ({ph}){where} ORDER BY made_at""",
                          [*REVISED, *args, *REVISED, *args])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        if own:
            con.close()


def held(con: sqlite3.Connection | None = None, since: str = "") -> list[dict]:
    """Forecasts the guard checks held back, newest first."""
    own = con is None
    con = con or _db()
    cur = con.execute("SELECT family, measure, entity, origin, target, horizon, value, lo, hi, reason, held_at FROM held "
                      "WHERE held_at >= ? ORDER BY held_at DESC LIMIT 2000", [since])
    cols = [c[0] for c in cur.description]
    out = [dict(zip(cols, r)) for r in cur.fetchall()]
    if own:
        con.close()
    return out


def kept(con: sqlite3.Connection | None = None) -> list[dict]:
    own = con is None
    con = con or _db()
    cur = con.execute("SELECT family, measure, entity, origin, target, horizon, value, lo, hi, scale, bases, made_at, why FROM made")
    cols = [c[0] for c in cur.description]
    out = [dict(zip(cols, r)) for r in cur.fetchall()]
    if own:
        con.close()
    return out


def _fmt(v, d: int = 3) -> str:
    """A figure in a reason: a few significant digits."""
    if v is None:
        return "–"
    v = float(v)
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{float(f'{v:.{d}g}'):g}"


def disease_now(q: Q, measure: str, today: date) -> list[dict]:
    """Today's flu or RSV forecasts, every country with recent figures, as rows to keep."""
    own = weekly(q, measure)
    everyone = own if DF.SIGNAL[measure] == measure else weekly(q, DF.SIGNAL[measure])
    cache: dict = {}
    out = []
    for e, pts in own.items():
        if len(pts) < 52 * 4 or pts[-1][0] < today - timedelta(days=60):
            continue
        d0 = pts[-1][0]
        f = DF.forecast(pts, _signal(everyone, split_week(pts) != 1, today, cache), today, measure=measure)
        if not f:
            continue
        fc = {p[1]: p for p in f["points"]}
        why = [f"Latest week {_fmt(pts[-1][1])}", f"Usual peak {_fmt(f['normal_peak'])}" if f.get("normal_peak") else None,
               f"Peak expected about {_fmt(f['vs_normal'], 2)} times the usual" if f.get("vs_normal") else None,
               f"Other hemisphere's last season counted as {f['signal_used']} times usual" if f.get("signal_used") else None,
               f"{f['weeks_seen']} weeks of this season seen" if f.get("weeks_seen") else "Season not started yet",
               f"Built from seasons {', '.join(f['from_seasons'][-4:])}" if f.get("from_seasons") else None]
        for h in HORIZONS["disease"]:
            t = d0 + timedelta(weeks=h)
            p = fc.get(t.isoformat())
            if p:
                out.append({"family": "disease", "measure": measure, "e": e, "h": h, "o": d0.isoformat(), "t": t.isoformat(),
                            "f": p[2], "lo": p[3], "hi": p[4], "scale": f["normal_peak"] or 1.0,
                            "base": {"last": pts[-1][1], "usual": usual_for_week(pts, t)}, "why": [w for w in why if w]})
    return out


YEARLY_MIN_COUNTRIES = 20  # a yearly figure needs recent figures for this many countries to be forecast and kept


def stat_list(q: Q, most: int) -> list[str]:
    """The yearly figures whose forecasts are saved and scored: the eight headline ones, then those with recent
    figures (the last four years) for the most countries, up to `most` (Settings > Forecasts > Yearly figures kept)."""
    out = list(STAT_DEFAULT)
    if most <= len(out):
        return out[: max(most, 0)] if most < len(out) else out
    try:
        got = q("""SELECT s.indicator_id AS i, count(DISTINCT s.entity_id) AS n FROM series s JOIN entities e USING (entity_id)
                   WHERE s.freq = 'A' AND s.status = 'E' AND s.variant = 'central' AND s.breakdown = '' AND e.type = 'country'
                     AND s.value IS NOT NULL AND year(s.period_start) >= year(current_date) - 4
                   GROUP BY 1 HAVING count(DISTINCT s.entity_id) >= ? ORDER BY 2 DESC, 1 LIMIT ?""",
                [YEARLY_MIN_COUNTRIES, most + len(out)])
    except Exception as exc:  # noqa: BLE001 - an older warehouse: the headline ones only
        log.info("yearly figure list: %s", exc)
        return out
    for r in got:
        if r["i"] not in out and len(out) < most:
            out.append(r["i"])
    return out


def stat_now(q: Q, indicator: str) -> list[dict]:
    meta, by = _yearly(q, indicator)
    method = stat_methods().get(indicator)
    out = []
    for e, s in by.items():
        ys, vs = statforecast.recent_run([y for y, _ in s], [v for _, v in s])
        if len(vs) < statforecast.MIN_POINTS or ys[-1] < date.today().year - 4:
            continue
        try:
            f = statforecast.forecast(ys, vs, max(HORIZONS["stat"]), meta["unit"], _bounds(meta), model=method)
        except ValueError:
            continue
        log_scale = statforecast.use_log(vs, meta["unit"])
        how = ("picked for this figure because it did best over every country's past forecasts (picked on older ones, "
               "checked on newer)" if method else "the best of several tried on this country's past")
        name = f.get("model_name") or f.get("model")
        if f.get("model") == "team" and f.get("team"):
            name += ": " + ", ".join(statforecast.MODEL_NAMES[m].lower() for m in f["team"])
        why = [f"Latest figure {_fmt(vs[-1])} ({ys[-1]})", f"Method: {name}, {how}",
               f"Figures from {ys[0]} to {ys[-1]}"]
        for p in f["points"]:
            h = p["year"] - ys[-1]
            if h in HORIZONS["stat"]:
                out.append({"family": "stat", "measure": indicator, "e": e, "h": h, "o": str(ys[-1]), "t": str(p["year"]),
                            "f": p["mean"], "lo": p["lo80"], "hi": p["hi80"], "scale": abs(vs[-1]) if log_scale else 1.0,
                            "base": {"naive": vs[-1]}, "why": why})
    return out


def nowcast_now(q: Q, version: str) -> list[dict]:
    F = outlook.fit(q, version)
    out = []
    for e in F["gdp"]:
        n = outlook.nowcast(q, e, version, remember=False)
        if n.get("estimate") is None or n.get("official") is not None:
            continue
        out.append({"family": "nowcast", "measure": "gdp_growth_q", "e": e, "h": 0, "o": n["last_quarter"], "t": n["quarter"],
                    "f": n["estimate"], "lo": n.get("low"), "hi": n.get("high"), "scale": 1.0, "base": {"prev": n["last_actual"]},
                    "why": [f"Last quarter ({n['last_quarter']}) grew {_fmt(n['last_actual'], 2)}%", n.get("note")]})
    return out


def recession_now(q: Q, version: str) -> list[dict]:
    F = outlook.fit(q, version)
    got = outlook.recession_odds(q, list(F["panel"]), version)
    base = {k: v["base"] for k, v in F["models"].items()}
    out = []
    for c in got["countries"]:
        if c.get("odds") is None or c.get("in_recession"):
            continue
        y, mo = (int(x) for x in c["month"].split("-"))
        t = outlook.md(y * 12 + mo - 1 + 12).isoformat()[:7]
        why = [f"{d.get('about') or d.get('feature')}: {_fmt(d.get('value'), 2)}{'' if (d.get('unit') or '%') == '%' else ' '}{d.get('unit') or ''}"
               f" ({'raises' if (d.get('push') or 0) > 0 else 'lowers'} the odds)" for d in (c.get("drivers") or [])[:4]]
        if base.get(c["model"]) is not None:
            why.append(f"Base rate {round(100 * base[c['model']])}% of months")
        b = {"rate": base.get(c["model"])}
        if (c.get("yield_curve") or {}).get("odds") is not None:  # the New York Fed's yield-curve model: a second voice (team calls)
            b["nyfed"] = c["yield_curve"]["odds"] / 100
            why.append(f"New York Fed yield-curve model: {c['yield_curve']['odds']:.0f}%")
        ins = None
        mod = F["models"].get(c["model"])
        if mod:
            w, mu, sd = [float(v) for v in mod["w"]], [float(v) for v in mod["mu"]], [float(v) for v in mod["sd"]]
            val = {d["feature"]: d for d in c.get("drivers") or []}
            if all(k in val for k in mod["features"]):
                ins = {"link": "logit", "b": round(w[0] - sum(a * b_ / c_ for a, b_, c_ in zip(w[1:], mu, sd)), 5),
                       "parts": [{"k": k, "label": val[k].get("about") or k, "show": f"{_fmt(val[k].get('value'), 2)}{val[k].get('unit') or ''}",
                                  "z": float(val[k]["value"]), "s": round(wi / si, 5)} for k, wi, si in zip(mod["features"], w[1:], sd)]}
        out.append({"family": "recession", "measure": "recession_12m", "e": c["entity"], "h": 12, "o": c["month"], "t": t,
                    "f": c["odds"] / 100, "scale": 1.0, "base": b, "why": why, **({"inputs": ins} if ins else {})})
    return out


def actuals(q: Q, version: str, family: str, m: str, rs: list[dict]) -> dict:
    """What came, for kept forecasts of one measure: {(entity, target): figure (or 0/1 for recession odds)}."""
    actual: dict = {}
    if family in EM.FAMILIES:
        return EM.actuals(q, family, m, rs)
    if family == "disease":
        actual = {(e, d.isoformat()): v for e, pts in weekly(q, m, sorted({r["entity"] for r in rs})).items() for d, v in pts}
    elif family == "stat":
        _, by = _yearly(q, m)
        actual = {(e, str(y)): v for e, s in by.items() for y, v in s}
    elif family == "nowcast":
        F = outlook.fit(q, version)
        actual = {(e, outlook.qlabel(k)): v for e, g in F["gdp"].items() for k, v in g.items()}
    elif family == "recession":
        F = outlook.fit(q, version)
        for e, g in F["gdp"].items():
            recs, lq = F["recs"].get(e, []), max(g)
            for r in rs:
                if r["entity"] == e:
                    y, mo = (int(x) for x in r["origin"].split("-"))
                    lab = outlook._label(y * 12 + mo - 1, recs, lq)
                    if lab is not None:
                        actual[(e, r["target"])] = lab
    return actual


def score_kept(q: Q, version: str, made: list[dict], names: dict[str, str]) -> dict:
    """Each kept forecast whose figure has come in, scored like the back-tests."""
    fam: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for r in made:
        fam[r["family"]][r["measure"]].append(r)
    out: dict = {"saved": len(made), "first": min((r["made_at"] for r in made), default=None), "families": {}}
    for family, by_m in fam.items():
        res = {}
        for m, rs in by_m.items():
            actual = actuals(q, version, family, m, rs)
            pairs, waiting = [], 0
            for r in rs:
                a = actual.get((r["entity"], r["target"]))
                if a is None:
                    waiting += 1
                    continue
                base = json.loads(r["bases"] or "{}")
                if family in ODDS:
                    pairs.append({"e": r["entity"], "h": r["horizon"], "t": r["target"], "p": r["value"], "a": a,
                                  "base": base.get("rate") if base.get("rate") is not None else 0.1})
                else:
                    pairs.append({"e": r["entity"], "h": r["horizon"], "t": r["target"], "f": r["value"], "lo": r["lo"],
                                  "hi": r["hi"], "a": a, "scale": r["scale"] or 1.0, "base": base})
            bases = {"disease": ("last", "usual"), "stat": ("naive",), "nowcast": ("prev",), "recession": (), **EM.BASES}[family]
            res[m] = {"waiting": waiting, "first": min(r["made_at"] for r in rs), **_about(q, family, m),
                      **table(pairs, HORIZONS[family], bases, names, odds=family in ODDS)}
        out["families"][family] = res
    return out


def _about(q: Q, family: str, m: str) -> dict:
    """Label and units of a kept forecast's measure, for the page."""
    if family in EM.FAMILIES:
        return EM.about(q, family, m)
    if family == "disease":
        meta = D.MEASURE.get(m, {"label": m, "unit": ""})
        return {"label": meta["label"], "unit": meta.get("unit", "")}
    if family == "stat":
        got = q("SELECT name, unit, decimals FROM indicators WHERE indicator_id = ?", [m])
        if got:
            return {"label": got[0]["name"], "unit": got[0]["unit"], "decimals": got[0]["decimals"],
                    "rel_is_share": statforecast.use_log([1.0], got[0]["unit"])}
        return {"label": m}
    if family == "nowcast":
        return {"label": "GDP growth this quarter (nowcast)", "unit": "%", "decimals": 2}
    return {"label": "Recession starting within 12 months (odds)", "unit": "chance"}


def live(q: Q, version: str, build: str, names: dict[str, str], keep: bool, most: int = len(STAT_DEFAULT)) -> dict:
    """Save this build's forecasts (unless switched off), then score everything kept. `most`: how many yearly figures."""
    con = _db()
    try:
        added = 0
        if keep:
            today = date.today()
            for m in DF.SIGNAL:
                added += save(disease_now(q, m, today), build, con)
            for ind in stat_list(q, most):
                try:
                    added += save(stat_now(q, ind), build, con)
                except Exception as exc:  # noqa: BLE001 - one odd figure must not stop the rest
                    log.info("yearly forecasts of %s not saved: %s", ind, exc)
            added += save(nowcast_now(q, version), build, con)
            added += save(recession_now(q, version), build, con)
            added += save(EM.now_rows(q), build, con)
        out = score_kept(q, version, kept(con), names)
        out.update(added=added, keeping=keep)
        return out
    finally:
        con.close()


# ============================================================================= the background worker
class Scores:
    """Works the parts out one at a time in a background thread, once per build, and keeps them on disk."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.queue: list[str] = []
        self.done: dict[str, dict] = {}    # part -> result, for self.build
        self.failed: dict[str, str] = {}
        self.working: str | None = None
        self.build: str | None = None
        self.thread: threading.Thread | None = None
        self.q: Q | None = None
        self.version: Callable[[], str] | None = None
        self.build_id: Callable[[], str] | None = None
        self.settings: Callable[[], dict] | None = None
        self.wide_queued: str | None = None  # the build whose wider yearly back-tests are queued

    def _file(self, build: str) -> Path:
        return local.home() / "forecasts" / f"scores-{build}-v{SCORES_VERSION}.json"

    def _load(self, build: str) -> None:
        try:
            self.done = json.loads(self._file(build).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.done = {}

    def _store(self) -> None:
        try:
            p = self._file(self.build or "none")
            p.parent.mkdir(parents=True, exist_ok=True)
            for old in p.parent.glob("scores-*.json"):  # only the current build's are kept
                if old != p:
                    old.unlink(missing_ok=True)
            tmp = local.spare(p)
            tmp.write_text(json.dumps(self.done), encoding="utf-8")
            local.swap(tmp, p)
        except OSError:
            pass

    def configure(self, q: Q, build_id: Callable[[], str], version: Callable[[], str], settings: Callable[[], dict]) -> None:
        self.q, self.build_id, self.version, self.settings = q, build_id, version, settings

    def _sync(self) -> None:
        """A new build: drop the old results, read any kept for it, queue the rest."""
        b = self.build_id()
        if b != self.build:
            self.build = b
            self._load(b)
            self.failed = {}
            self.queue = [p for p in PARTS_DEFAULT if p not in self.done]

    def ask(self, part: str) -> dict:
        """The part's result, or its state while it is worked out (queued first if asked for)."""
        with self.lock:
            self._sync()
            if part in self.done:
                return {"status": "ready", **self.done[part]}
            if part in self.failed:
                return {"status": "failed", "error": self.failed[part]}
            if part != self.working:
                if part in self.queue:
                    self.queue.remove(part)
                self.queue.insert(0, part)
            self._start()
            return {"status": "working", "working_on": self.working, "queued": len(self.queue)}

    def state(self) -> dict:
        with self.lock:
            self._sync()
            return {"build": self.build, "ready": sorted(self.done), "working_on": self.working, "queued": list(self.queue),
                    "failed": dict(self.failed)}

    def league(self) -> list[dict]:
        """Each kind of forecast on one line, from the parts worked out so far: how many measures it has, how many beat
        the better plain guess, and the skill and range over them all (each measure counts by its number of checks)."""
        with self.lock:
            self._sync()
            done = {p: d.get("result") for p, d in self.done.items() if p != "live"}
            waiting = {p.split(":")[0] for p in [*self.queue, self.working or ""] if p}
            failed = {p.split(":")[0] for p in self.failed}
        by: dict[str, list[dict]] = {p: [] for p in dict.fromkeys(p.split(":")[0] for p in PARTS_DEFAULT) if p != "live"}
        for part, res in done.items():
            fam = part.split(":")[0]
            tables = [res] if (res or {}).get("pooled") else [t for t in (res or {}).values() if isinstance(t, dict) and t.get("pooled")]
            for t in tables:  # the nearest horizon, over every country
                row = next((r for r in t["pooled"] if r.get("group") == "all"), t["pooled"][0])
                by.setdefault(fam, []).append({"label": t.get("label"), **{k: row.get(k) for k in ("h", "n", "skill", "cover", "events")}})
        out = []
        for fam, ms in by.items():
            def over(key: str) -> float | None:
                got = [m for m in ms if m[key] is not None and m["n"]]
                return _r(sum(m[key] * m["n"] for m in got) / sum(m["n"] for m in got)) if got else None  # noqa: B023 - called at once
            judged = [m for m in ms if m["skill"] is not None]
            out.append({"family": fam, "odds": fam in ODDS, "measures": len(ms), "better": sum(1 for m in judged if m["skill"] > 0.02),
                        "worse": sum(1 for m in judged if m["skill"] < -0.02), "judged": len(judged), "n": sum(m["n"] or 0 for m in ms),
                        "h": ms[0]["h"] if ms else None, "unit": HORIZON_UNIT.get(fam), "skill": over("skill"), "cover": over("cover"),
                        "state": "ready" if ms else "working" if fam in waiting else "failed" if fam in failed else "none"})
        return sorted(out, key=lambda r: (r["skill"] is None, -(r["skill"] or 0)))

    def _start(self) -> None:
        if (self.queue or self.wide_queued != self.build) and not (self.thread and self.thread.is_alive()):
            self.thread = threading.Thread(target=self._run, name="forecast-scores", daemon=True)
            self.thread.start()

    def kick(self) -> None:
        """Start on a new build's parts, if any wait (called now and then while the app runs)."""
        with self.lock:
            self._sync()
            self._start()

    def _wide(self) -> list[str]:
        """The wider yearly figures' back-tests, after the default parts (Settings > Forecasts), once per build."""
        s = self.settings() if self.settings else {}
        if not s.get("forecast_backtest_wide", True) or self.q is None:
            return []
        try:
            return [f"stat:{i}" for i in stat_list(self.q, int(s.get("forecast_yearly_max", YEARLY_MAX)))]
        except Exception as exc:  # noqa: BLE001
            log.info("wider back-tests not queued: %s", exc)
            return []

    def _run(self) -> None:
        while True:
            with self.lock:
                build = self.build
                need_wide = not self.queue and self.wide_queued != build
            if need_wide:
                more = self._wide()
                with self.lock:
                    self.wide_queued = build
                    self.queue += [p for p in more if p not in self.done and p not in self.queue and p not in self.failed]
            with self.lock:
                if not self.queue:
                    self.working = None
                    return
                part = self.working = self.queue.pop(0)
                build = self.build
            t0 = time.monotonic()
            try:
                res = self.work_elsewhere(part, build)
                res = {"part": part, "seconds": round(time.monotonic() - t0, 1),
                       "computed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "result": res}
                with self.lock:
                    if build == self.build:
                        self.done[part] = res
                        self._store()
            except Exception as exc:  # noqa: BLE001 - shown on the page
                log.warning("forecast scores %s failed: %s", part, exc)
                with self.lock:
                    self.failed[part] = f"{type(exc).__name__}: {exc}"

    def work_elsewhere(self, part: str, build: str | None):
        """work(part), in the helper program beside the API when the scores read the app's own
        warehouse (offload.py): back-tests are long stretches of Python that slowed the pages."""
        from worldmodel_api import core, offload

        if self.q is core.rows:
            return offload.run(work_part, part, build)
        return self.work(part)

    def work(self, part: str):
        q, version = self.q, self.version()
        names = {r["e"]: r["n"] for r in q("SELECT entity_id AS e, coalesce(short_name, name) AS n FROM entities")}
        s = self.settings() if self.settings else {}
        if part == "disease":
            return disease_backtest(q, int(s.get("forecast_backtest_years", 3)), names)
        if part.startswith("stat:"):
            return stat_backtest(q, part[5:], names)
        if part == "nowcast":
            return nowcast_backtest(q, version, names)
        if part in ODDS:
            return odds_backtest(q, part, version, names, bool(s.get("forecast_recalibrate", True)))
        if part in EM.FAMILIES:
            return EM.backtest(q, part, names, table)
        if part == "live":
            return live(q, version, self.build or "", names, bool(s.get("forecast_scores_keep", True)),
                        int(s.get("forecast_yearly_max", YEARLY_MAX)))
        raise ValueError(f"no part {part}")


SCORES = Scores()


def work_part(part: str, build: str | None):
    """In the helper program: one part worked out on that program's own warehouse connection."""
    from worldmodel_api import core, userdata
    from worldmodel_api.routes.forecasts import _wh_version

    if SCORES.q is None:
        SCORES.configure(core.rows, core._build_id, _wh_version, userdata.settings)
    SCORES.build = build
    return SCORES.work(part)


def _fires_7d() -> dict:
    from worldmodel_api import hazards
    return hazards.fires("7d")


def _quakes_month() -> dict:
    from worldmodel_api import hazards
    return {**json.loads(hazards._get(EM.USGS_FEED, timeout=60)), "days": 30}


def daily_events() -> int:
    """Fire counts and quakes for the fire and aftershock forecasts: read about once a day (quakes every
    six hours) while the app runs, the forecasts made from them saved."""
    q, settings = SCORES.q, SCORES.settings() if SCORES.settings else {}
    if q is None or not settings.get("forecast_scores_keep", True) or not settings.get("event_forecasts_live", True):
        return 0
    from worldmodel_api import hazards
    rows = EM.daily(q, settings, fires_fn=_fires_7d, quakes_fn=_quakes_month, country_of=hazards.country_of, keys=tuple(KEY))
    return save(rows, SCORES.build or "", None) if rows else 0


def start(q: Q, build_id: Callable[[], str], version: Callable[[], str], settings: Callable[[], dict], every: int = 600) -> None:
    """Work the scores out after each new build: now (after a pause for the app to settle) and on a timer."""
    SCORES.configure(q, build_id, version, settings)

    def loop() -> None:
        time.sleep(90)
        while True:
            quiet.wait_turn(settings, "forecast scores", "idle")  # waits for a quiet moment (quiet.py)
            try:
                SCORES.kick()
            except Exception as exc:  # noqa: BLE001 - no warehouse yet, say
                log.info("forecast scores waiting: %s", exc)
            try:
                daily_events()
            except Exception as exc:  # noqa: BLE001
                log.info("event forecasts waiting: %s", exc)
            time.sleep(every)

    threading.Thread(target=loop, name="forecast-scores-timer", daemon=True).start()
