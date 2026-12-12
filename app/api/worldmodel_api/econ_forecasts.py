"""Forecasts of economic figures, central bank moves, markets and energy storage.

They work like the event forecasts (event_models.py, which hands these families on to here): each is
made again from the past to see how it would have done (a back-test), saved when it is made with its
reasons, and checked when its figure comes in.

    monthly   next month's inflation, unemployment, industrial output, retail sales and business and
              consumer confidence, for every country with recent monthly figures (OECD, World Bank).
              The last figure plus a share of its recent trend (the share learned per figure from the
              back-test); the 80% range from the back-test's misses. Plain guess: same as last month.
    policy    the chance that a central bank cuts, or raises, its policy rate within three months (BIS
              policy rates). Logistic regression on every country-month since 2000: the rate's change
              over 3 and 12 months, the real rate (rate less inflation) and inflation against 2%.
              Plain guess: the base rate of cuts (or rises) in any three months.
    market    exchange rates, share indices, bond yields and oil a month (30 days) ahead, as a range
              only: daily prices are close to a random walk, so the call is "no change" and the use is
              the 80% range, from the last two years' 30-day moves. Graded on whether about 8 in 10
              land inside the range (see calls.RANGE_ONLY).
    storage   how full gas storage will be in 4 weeks (AGSI, EU countries): today's fill plus the usual
              change over those weeks of the year (last five years); the range from how those changes
              varied. Plain guesses: the usual fill for the date, and no change.
"""

from __future__ import annotations

import logging
import math
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta

import numpy as np

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]

FAMILIES = ("monthly", "policy", "market", "storage")
ODDS = {"policy"}
HORIZONS = {"monthly": (1,), "policy": (3,), "market": (30,), "storage": (28,)}
HORIZON_UNIT = {"monthly": "months", "policy": "months", "market": "days", "storage": "days"}
BASES = {"monthly": ("naive",), "policy": (), "market": ("naive",), "storage": ("usual", "last")}
MONTHLY = ("m_cpi_yoy", "m_unemployment", "m_ip_yoy", "m_retail_yoy", "m_bci", "m_cci")
MONTHLY_ORIGINS = 36      # back-test: the last three years of months are scored ...
MONTHLY_FIT_YEARS = 8     # ... with the trend share learned on the years before them
POLICY = "bis_policy_rate_m"
POLICY_MOVE = 0.05        # a change smaller than this (percentage points) is no move
POLICY_SCORE_MONTHS = 48  # back-test: the last four years scored with a model fitted before them
MARKET_DAYS, MARKET_YEARS = 30, 5
MARKET_RANGE_YEARS = 2  # ranges from the last two years' moves: older calm or wild spells made them too wide or narrow
STORAGE = "gas_storage_fill"
STORAGE_DAYS = 28


def ym(k: int) -> str:
    return f"{k // 12}-{k % 12 + 1:02d}"


def mk(s: str) -> int:
    return int(s[:4]) * 12 + int(s[5:7]) - 1


def _q(vals: list[float], p: float) -> float:
    s = sorted(vals)
    return s[min(len(s) - 1, max(0, int(p * (len(s) - 1))))] if s else 0.0


def _fmt(v, d: int = 3) -> str:
    if v is None:
        return "–"
    v = float(v)
    return f"{v:,.0f}" if abs(v) >= 100 else f"{float(f'{v:.{d}g}'):g}"


def series(q: Q, inds: list[str], since: date, ids: list[str] | None = None) -> dict[tuple[str, str], list[tuple[date, float]]]:
    """{(indicator, entity): [(day, value)] oldest first}, from each series' best-ranked source."""
    if not inds:
        return {}
    where = "AND s.entity_id IN (SELECT unnest(?))" if ids is not None else ""
    try:
        got = q(f"""SELECT s.indicator_id AS i, s.entity_id AS e, s.period_start AS d, s.value AS v, s.source_id AS src,
                           coalesce(r.rank, 99) AS rk
                    FROM series s LEFT JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
                    WHERE s.indicator_id IN (SELECT unnest(?)) AND s.period_start >= ? {where}
                      AND s.breakdown = '' AND s.variant = 'central' AND s.status = 'E' AND isfinite(s.value)
                    ORDER BY s.period_start""", [inds, since] + ([ids] if ids is not None else []))
    except Exception:  # noqa: BLE001 - an older warehouse without these figures
        return {}
    best: dict[tuple[str, str], int] = {}
    for r in got:
        k = (r["i"], r["e"])
        best[k] = min(best.get(k, 99), r["rk"])
    out: dict[tuple[str, str], dict] = defaultdict(dict)
    for r in got:
        if r["rk"] == best[(r["i"], r["e"])]:
            d = r["d"] if isinstance(r["d"], date) else date.fromisoformat(str(r["d"])[:10])
            out[(r["i"], r["e"])][d] = float(r["v"])
    return {k: sorted(v.items()) for k, v in out.items()}


def _meta(q: Q, inds: list[str]) -> dict[str, dict]:
    try:
        return {r["indicator_id"]: r for r in q("""SELECT indicator_id, name, unit, decimals FROM indicators
                                                    WHERE indicator_id IN (SELECT unnest(?))""", [list(inds)])}
    except Exception:  # noqa: BLE001
        return {}


# ============================================================================= monthly figures
def _monthly(q: Q, today: date) -> dict[tuple[str, str], dict[int, float]]:
    got = series(q, list(MONTHLY), date(today.year - MONTHLY_FIT_YEARS - 4, 1, 1))
    return {k: {d.year * 12 + d.month - 1: v for d, v in pts} for k, pts in got.items()}


def monthly_point(s: dict[int, float], o: int, share: float) -> float | None:
    """Next month from the months up to o: the last figure plus `share` of the average change of the last three."""
    if o not in s:
        return None
    back = [s.get(o - k) for k in range(4)]
    if any(v is None for v in back):
        return s[o]
    trend = (back[0] - back[3]) / 3
    return s[o] + share * trend


def monthly_pairs(by: dict[tuple[str, str], dict[int, float]], ind: str, lo: int, hi: int, share: float) -> list[dict]:
    pairs = []
    for (i, e), s in by.items():
        if i != ind:
            continue
        for o in range(lo, hi):
            f, a = monthly_point(s, o, share), s.get(o + 1)
            if f is None or a is None:
                continue
            pairs.append({"e": e, "h": 1, "o": ym(o), "t": ym(o + 1), "f": f, "a": a, "scale": 1.0, "base": {"naive": s[o]}})
    return pairs


def monthly_fit(by: dict, ind: str, lo: int, hi: int) -> tuple[float, float, float, int]:
    """The trend share that missed least over origins lo..hi, and the 10%/90% misses with it."""
    best = None
    for k in range(11):
        ps = monthly_pairs(by, ind, lo, hi, k / 10)
        if not ps:
            return 0.0, 0.0, 0.0, 0
        miss = sum(abs(p["f"] - p["a"]) for p in ps) / len(ps)
        if best is None or miss < best[1]:
            best = (k / 10, miss, ps)
    share, _m, ps = best
    errs = [p["a"] - p["f"] for p in ps]
    return share, _q(errs, 0.1), _q(errs, 0.9), len(ps)


def _last_month(by: dict, ind: str) -> int | None:
    ks = [max(s) for (i, _e), s in by.items() if i == ind and s]
    return max(ks) if ks else None


def monthly_backtest(q: Q, names: dict[str, str], table: Callable, today: date | None = None) -> dict:
    today = today or date.today()
    by = _monthly(q, today)
    meta = _meta(q, MONTHLY)
    out = {}
    for ind in MONTHLY:
        last = _last_month(by, ind)
        if last is None:
            continue
        cut = last - MONTHLY_ORIGINS
        share, lo, hi, n = monthly_fit(by, ind, cut - 12 * MONTHLY_FIT_YEARS, cut)
        if n < 50:
            continue
        pairs = monthly_pairs(by, ind, cut, last, share)
        for p in pairs:
            p["lo"], p["hi"] = p["f"] + lo, p["f"] + hi
        if pairs:
            m = meta.get(ind, {})
            out[ind] = {"label": m.get("name", ind), "unit": m.get("unit"), "decimals": m.get("decimals"), "share": share,
                        **table(pairs, HORIZONS["monthly"], ("naive",), names)}
    return out


def monthly_now(q: Q, today: date | None = None) -> list[dict]:
    today = today or date.today()
    by = _monthly(q, today)
    meta = _meta(q, MONTHLY)
    now_k = today.year * 12 + today.month - 1
    out = []
    for ind in MONTHLY:
        last = _last_month(by, ind)
        if last is None:
            continue
        share, lo, hi, n = monthly_fit(by, ind, last - 12 * MONTHLY_FIT_YEARS, last)
        if n < 50:
            continue
        unit = (meta.get(ind) or {}).get("unit") or ""
        for (i, e), s in by.items():
            if i != ind or not s:
                continue
            o = max(s)
            if o < now_k - 4:  # older than four months: not "now"
                continue
            f = monthly_point(s, o, share)
            if f is None:
                continue
            prev3 = s.get(o - 3)
            why = [f"Latest ({ym(o)}): {_fmt(s[o])}{unit if unit == '%' else ''}",
                   f"Three months before: {_fmt(prev3)}" if prev3 is not None else None,
                   f"Recent trend carried on at {round(100 * share)}% (learned from the last {MONTHLY_FIT_YEARS} years)",
                   f"Range from how far off this was over {n:,} past months"]
            out.append({"family": "monthly", "measure": ind, "e": e, "h": 1, "o": ym(o), "t": ym(o + 1), "f": round(f, 4),
                        "lo": round(f + lo, 4), "hi": round(f + hi, 4), "scale": 1.0, "base": {"naive": s[o]},
                        "why": [w for w in why if w]})
    return out


def monthly_actuals(q: Q, m: str) -> dict:
    got = series(q, [m], date(date.today().year - 3, 1, 1))
    return {(e, f"{d.year}-{d.month:02d}"): v for (_i, e), pts in got.items() for d, v in pts}


# ============================================================================= central bank moves
def _policy_panel(q: Q, today: date) -> tuple[dict[str, dict[int, float]], dict[str, dict[int, float]]]:
    rates = series(q, [POLICY], date(1995, 1, 1))
    infl_m = series(q, ["m_cpi_yoy"], date(1995, 1, 1))
    infl_a = series(q, ["inflation"], date(1994, 1, 1))
    r = {e: {d.year * 12 + d.month - 1: v for d, v in pts} for (_i, e), pts in rates.items()}
    inf: dict[str, dict[int, float]] = {}
    for e in r:
        s: dict[int, float] = {}
        for d, v in infl_a.get(("inflation", e), []):  # a year's figure stands for its months, known the next year
            for mo in range(12):
                s[(d.year + 1) * 12 + mo] = v
        for d, v in infl_m.get(("m_cpi_yoy", e), []):  # monthly where there is one, known a month later
            s[d.year * 12 + d.month] = v
        inf[e] = s
    return r, inf


def policy_features(r: dict[int, float], inf: dict[int, float], m: int) -> list[float] | None:
    if any(k not in r for k in (m, m - 3, m - 12)) or m not in inf:
        return None
    return [r[m] - r[m - 3], r[m] - r[m - 12], r[m] - inf[m], inf[m] - 2.0]


def policy_label(r: dict[int, float], m: int, kind: str) -> int | None:
    if any(m + k not in r for k in (1, 2, 3)):
        return None
    ahead = [r[m + k] for k in (1, 2, 3)]
    return int(min(ahead) < r[m] - POLICY_MOVE) if kind == "cut" else int(max(ahead) > r[m] + POLICY_MOVE)


def policy_fit(rows: list[tuple[list[float], int]]) -> dict | None:
    from worldmodel_api import outlook
    if len(rows) < 200 or sum(y for _x, y in rows) < 10:
        return None
    X = np.array([x for x, _y in rows], dtype=float)
    y = np.array([y for _x, y in rows], dtype=float)
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1
    w = outlook.logit(np.c_[np.ones(len(X)), (X - mu) / sd], y)
    return {"w": w.tolist(), "mu": mu.tolist(), "sd": sd.tolist(), "base": float(y.mean()), "n": len(y)}


def policy_p(m: dict, x: list[float]) -> float:
    z = m["w"][0] + sum(w * (v - mu) / sd for w, v, mu, sd in zip(m["w"][1:], x, m["mu"], m["sd"]))
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


def policy_inputs(m: dict, x: list[float], about: list[tuple[str, str, str]]) -> dict:
    """A logistic call's inputs as numbers, to say later why it moved (trouble.py): log-odds = b + sum(s * z).
    about: (key, label, the value in words) for each input, in the model's order."""
    w, mu, sd = [float(v) for v in m["w"]], [float(v) for v in m["mu"]], [float(v) for v in m["sd"]]
    b = w[0] - sum(wi * mi / si for wi, mi, si in zip(w[1:], mu, sd))
    return {"link": "logit", "b": round(b, 5),
            "parts": [{"k": k, "label": label, "show": show, "z": round(float(z), 5), "s": round(wi / si, 5)}
                      for (k, label, show), z, wi, si in zip(about, x, w[1:], sd)]}


def _policy_rows(r, inf, kind: str, lo: int, hi: int) -> list[tuple[str, int, list[float], int]]:
    out = []
    for e, s in r.items():
        for m in range(lo, hi + 1):
            x = policy_features(s, inf.get(e, {}), m)
            y = policy_label(s, m, kind) if x else None
            if x and y is not None:
                out.append((e, m, x, y))
    return out


def policy_backtest(q: Q, names: dict[str, str], table: Callable, today: date | None = None) -> dict | None:
    today = today or date.today()
    r, inf = _policy_panel(q, today)
    if not r:
        return None
    last = max(max(s) for s in r.values() if s)
    out = {}
    for kind in ("cut", "hike"):
        train = _policy_rows(r, inf, kind, 2000 * 12, last - POLICY_SCORE_MONTHS - 3)
        m = policy_fit([(x, y) for _e, _m, x, y in train])
        if not m:
            continue
        pairs = [{"e": e, "h": 3, "o": ym(mo), "t": ym(mo + 3), "p": policy_p(m, x), "a": y, "base": m["base"]}
                 for e, mo, x, y in _policy_rows(r, inf, kind, last - POLICY_SCORE_MONTHS - 3, last - 3)]
        if pairs:
            out[kind] = {"label": f"Central bank {'cuts' if kind == 'cut' else 'raises'} rates within 3 months (chance)",
                         **table(pairs, HORIZONS["policy"], (), names, odds=True)}
    return out or None


def policy_now(q: Q, today: date | None = None) -> list[dict]:
    today = today or date.today()
    r, inf = _policy_panel(q, today)
    if not r:
        return []
    now_k = today.year * 12 + today.month - 1
    out = []
    for kind in ("cut", "hike"):
        m = policy_fit([(x, y) for _e, _m, x, y in _policy_rows(r, inf, kind, 2000 * 12, now_k)])
        if not m:
            continue
        for e, s in r.items():
            o = max(s) if s else None
            if o is None or o < now_k - 3:
                continue
            x = policy_features(s, inf.get(e, {}), o)
            if not x:
                continue
            p = policy_p(m, x)
            why = [f"Policy rate {_fmt(s[o])}% ({ym(o)})", f"Change over 3 months {x[0]:+.2f} points, over 12 months {x[1]:+.2f}",
                   f"Real rate (rate less inflation) {x[2]:+.2f} points", f"Inflation {_fmt(x[3] + 2)}%",
                   f"Base rate {100 * m['base']:.0f}% of three-month spells since 2000"]
            out.append({"family": "policy", "measure": f"{kind}_3m", "e": e, "h": 3, "o": ym(o), "t": ym(o + 3),
                        "f": round(p, 4), "scale": 1.0, "base": {"rate": m["base"], "rate_now": s[o]}, "why": why})
    return out


def policy_actuals(q: Q, rs: list[dict]) -> dict:
    got = series(q, [POLICY], date(date.today().year - 3, 1, 1), sorted({r["entity"] for r in rs}))
    by = {e: {d.year * 12 + d.month - 1: v for d, v in pts} for (_i, e), pts in got.items()}
    out = {}
    for r in rs:
        s, o = by.get(r["entity"], {}), mk(r["origin"])
        kind = r["measure"].split("_")[0]
        y = policy_label(s, o, kind) if o in s else None
        if y is not None:
            out[(r["entity"], r["target"])] = y
    return out


# ============================================================================= markets, as ranges
def market_rows() -> list[dict]:
    """The Markets board's daily rows: {indicator, entity, label, invert}."""
    from worldmodel_contract import catalogue
    out = []
    for g in catalogue.economy_now().get("markets", []):
        for r in g["rows"]:
            daily = [i for i in r["use"] if i == "fx_usd_d" or i.startswith("mk_")]
            if daily:
                out.append({"indicator": daily[0], "entity": r["entity"], "label": r["label"], "invert": bool(r.get("invert"))})
    return out


def _market_series(q: Q, today: date) -> dict[tuple[str, str], list[tuple[date, float]]]:
    rows = market_rows()
    got = series(q, sorted({r["indicator"] for r in rows}), date(today.year - MARKET_YEARS - 1, 1, 1),
                 sorted({r["entity"] for r in rows}))
    out = {}
    for r in rows:
        pts = got.get((r["indicator"], r["entity"]), [])
        out[(r["indicator"], r["entity"])] = [(d, 1 / v if r["invert"] else v) for d, v in pts if v]
    return out


def _at(pts: list[tuple[date, float]], d: date, slack: int = 7) -> float | None:
    """The first value on or after d (within `slack` days)."""
    i = bisect_left(pts, (d, -math.inf))
    if i < len(pts) and pts[i][0] <= d + timedelta(days=slack):
        return pts[i][1]
    return None


def market_moves(pts: list[tuple[date, float]], since: date) -> list[float]:
    """Log changes over MARKET_DAYS from every day since `since`."""
    out = []
    for d, v in pts:
        if d < since:
            continue
        a = _at(pts, d + timedelta(days=MARKET_DAYS), 4)
        if a and v > 0 and a > 0:
            out.append(math.log(a / v))
    return out


def market_backtest(q: Q, names: dict[str, str], table: Callable, today: date | None = None) -> dict:
    today = today or date.today()
    out = {}
    for (ind, e), pts in _market_series(q, today).items():
        if len(pts) < 500:
            continue
        cut = pts[-1][0] - timedelta(days=365)
        train = market_moves([p for p in pts if p[0] < cut], cut - timedelta(days=365 * MARKET_RANGE_YEARS))
        if len(train) < 200:
            continue
        lo, hi = _q(train, 0.1), _q(train, 0.9)
        pairs = []
        for d, v in pts:
            a = _at(pts, d + timedelta(days=MARKET_DAYS), 4) if d >= cut else None
            if a:
                pairs.append({"e": e, "h": MARKET_DAYS, "o": d.isoformat(), "t": (d + timedelta(days=MARKET_DAYS)).isoformat(),
                              "f": v, "lo": v * math.exp(lo), "hi": v * math.exp(hi), "a": a, "scale": v, "base": {"naive": v}})
        if pairs:
            out[f"{ind}|{e}"] = {"label": next((r["label"] for r in market_rows() if (r["indicator"], r["entity"]) == (ind, e)), ind),
                                 "rel_is_share": True, **table(pairs, HORIZONS["market"], ("naive",), names)}
    return out


def market_now(q: Q, today: date | None = None) -> list[dict]:
    today = today or date.today()
    out = []
    labels = {(r["indicator"], r["entity"]): r["label"] for r in market_rows()}
    for (ind, e), pts in _market_series(q, today).items():
        if len(pts) < 500 or pts[-1][0] < today - timedelta(days=10):
            continue
        moves = market_moves(pts, pts[-1][0] - timedelta(days=365 * MARKET_RANGE_YEARS))
        if len(moves) < 200:
            continue
        d0, v0 = pts[-1]
        lo, hi = _q(moves, 0.1), _q(moves, 0.9)
        why = [f"Latest ({d0.isoformat()}): {_fmt(v0, 4)}", "Markets are close to a random walk, so the call is no change",
               f"8 in 10 of the last {MARKET_RANGE_YEARS} years' 30-day moves were between {100 * (math.exp(lo) - 1):+.1f}% "
               f"and {100 * (math.exp(hi) - 1):+.1f}%"]
        out.append({"family": "market", "measure": f"{ind}|{labels.get((ind, e), ind)}", "e": e, "h": MARKET_DAYS,
                    "o": d0.isoformat(), "t": (d0 + timedelta(days=MARKET_DAYS)).isoformat(), "f": v0,
                    "lo": v0 * math.exp(lo), "hi": v0 * math.exp(hi), "scale": v0, "base": {"naive": v0}, "why": why})
    return out


def market_actuals(q: Q, m: str, rs: list[dict]) -> dict:
    ind = m.split("|")[0]
    got = _market_series(q, date.today())
    out = {}
    for r in rs:
        pts = got.get((ind, r["entity"]), [])
        a = _at(pts, date.fromisoformat(r["target"][:10]), 4)
        if a is not None:
            out[(r["entity"], r["target"])] = a
    return out


# ============================================================================= gas storage
def _years_before(d: date, years: int) -> list[date]:
    """The same day in each of the years before (28 February for 29 February)."""
    return [d.replace(year=d.year - k, day=28 if (d.month, d.day) == (2, 29) else d.day) for k in range(1, years + 1)]


def storage_point(pts: dict[date, float], d0: date, years: int = 5) -> tuple[float, float, float, float | None] | None:
    """The fill STORAGE_DAYS after d0: today's plus the usual change then; its 10%/90%; and the usual fill then."""
    if d0 not in pts:
        return None
    changes, levels = [], []
    for past in _years_before(d0, years):
        for s in range(-3, 4):
            a, b = past + timedelta(days=s), past + timedelta(days=s + STORAGE_DAYS)
            if a in pts and b in pts:
                changes.append(pts[b] - pts[a])
        t = past + timedelta(days=STORAGE_DAYS)
        if t in pts:
            levels.append(pts[t])
    if len(changes) < 10:
        return None
    mean = sum(changes) / len(changes)
    f = pts[d0] + mean
    return (min(100.0, max(0.0, f)), min(100.0, max(0.0, pts[d0] + _q(changes, 0.1))),
            min(100.0, max(0.0, pts[d0] + _q(changes, 0.9))), sum(levels) / len(levels) if levels else None)


def storage_backtest(q: Q, names: dict[str, str], table: Callable, today: date | None = None) -> dict | None:
    today = today or date.today()
    got = series(q, [STORAGE], date(today.year - 8, 1, 1))
    pairs = []
    for (_i, e), pts in got.items():
        d = dict(pts)
        for d0, v in pts:
            if d0 < today - timedelta(days=730) or d0.weekday() != 0:
                continue
            t = d0 + timedelta(days=STORAGE_DAYS)
            got_p = storage_point(d, d0) if t in d else None
            if got_p:
                f, lo, hi, usual = got_p
                pairs.append({"e": e, "h": STORAGE_DAYS, "o": d0.isoformat(), "t": t.isoformat(), "f": f, "lo": lo, "hi": hi,
                              "a": d[t], "scale": 1.0, "base": {"last": v, **({"usual": usual} if usual is not None else {})}})
    if not pairs:
        return None
    return {"label": "Gas storage fill in 4 weeks", "unit": "%", **table(pairs, HORIZONS["storage"], ("usual", "last"), names)}


def storage_now(q: Q, today: date | None = None) -> list[dict]:
    today = today or date.today()
    out = []
    for (_i, e), pts in series(q, [STORAGE], date(today.year - 6, 1, 1)).items():
        if not pts or pts[-1][0] < today - timedelta(days=10):
            continue
        d = dict(pts)
        d0, v0 = pts[-1]
        got = storage_point(d, d0)
        if not got:
            continue
        f, lo, hi, usual = got
        why = [f"Now ({d0.isoformat()}): {v0:.1f}% full", f"Usual change over these 4 weeks: {f - v0:+.1f} points (last 5 years)",
               f"Usual fill on {(d0 + timedelta(days=STORAGE_DAYS)).isoformat()[5:]}: {usual:.1f}%" if usual is not None else None]
        out.append({"family": "storage", "measure": STORAGE, "e": e, "h": STORAGE_DAYS, "o": d0.isoformat(),
                    "t": (d0 + timedelta(days=STORAGE_DAYS)).isoformat(), "f": round(f, 2), "lo": round(lo, 2), "hi": round(hi, 2),
                    "scale": 1.0, "base": {"last": v0, **({"usual": usual} if usual is not None else {})},
                    "why": [w for w in why if w]})
    return out


def storage_actuals(q: Q) -> dict:
    got = series(q, [STORAGE], date(date.today().year - 2, 1, 1))
    return {(e, d.isoformat()): v for (_i, e), pts in got.items() for d, v in pts}


# ============================================================================= glue (called from event_models)
def now_rows(q: Q) -> list[dict]:
    rows = []
    for fn in (monthly_now, policy_now, market_now, storage_now):
        try:
            rows += fn(q)
        except Exception as exc:  # noqa: BLE001 - one model failing leaves the others
            log.warning("economic forecasts %s failed: %s", fn.__name__, exc)
    return rows


def actuals(q: Q, family: str, m: str, rs: list[dict]) -> dict:
    if family == "monthly":
        return monthly_actuals(q, m)
    if family == "policy":
        return policy_actuals(q, rs)
    if family == "market":
        return market_actuals(q, m, rs)
    if family == "storage":
        return storage_actuals(q)
    return {}


def about(q: Q, family: str, m: str) -> dict:
    if family == "monthly":
        got = _meta(q, [m]).get(m) or {}
        return {"label": got.get("name") or m, "unit": got.get("unit"), "decimals": got.get("decimals")}
    if family == "policy":
        return {"label": f"Central bank {'cuts' if m.startswith('cut') else 'raises'} its rate within 3 months (chance)",
                "unit": "chance"}
    if family == "market":
        return {"label": m.split("|", 1)[-1], "unit": None, "decimals": 4, "rel_is_share": True}
    return {"label": "Gas storage fill", "unit": "%", "decimals": 1}


def backtest(q: Q, family: str, names: dict[str, str], table: Callable):
    return {"monthly": monthly_backtest, "policy": policy_backtest, "market": market_backtest,
            "storage": storage_backtest}[family](q, names, table)


def question(family: str, label: str, name: str, target: str, base: dict) -> str:
    if family == "monthly":
        t = date.fromisoformat(target + "-01")
        return f"{label}, {name}, {t:%B %Y}"
    if family == "policy":
        t = date.fromisoformat(target + "-01")
        return f"{name}'s central bank {'cuts' if label.startswith('Central bank cuts') else 'raises'} its rate by end of {t:%B %Y}"
    if family == "market":
        t = date.fromisoformat(target[:10])
        return f"{label} on {t.day} {t:%b %Y}"
    t = date.fromisoformat(target[:10])
    return f"Gas storage in {name}, {t.day} {t:%b %Y}"
