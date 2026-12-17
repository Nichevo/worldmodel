"""Lines up with: one religion measure against every figure in the app (the Religion page's third tab).

For each switched-on figure that is a rate, share or per-person value (totals such as GDP in dollars
are left out: they mostly measure a country's size), each country is its average over the years
asked, and the figure is compared with the religion measure the way the Links tab does it:

- plain: the standardised slope between countries;
- after: the same with the chosen factors (income, temperature, region by default) held level, with a
  90% range from re-sampling countries (300 draws) and a false discovery rate over the whole list (from
  robust HC3 errors), since testing hundreds of figures at once turns up some links by chance;
- what each factor alone takes away, so a link that goes away can say what it went with;
- a "rests on a few" check: the link again without each of the five countries furthest out on the
  religion measure (Israel for Jews, India for Sikhs) and without all five; flagged when most of it goes.
  Share measures held by fewer than eight countries are not tested at all (Shinto is Japan).
  Base-year indexes and money totals are left out, and so are figures that are another measure of a
  factor held level (GDP per head with income held level).

Each row gets a status: holds (a link left after the factors), goes (most of the link goes once they are
held level), unclear (about as big, but too uncertain to call), appears (only shows once they are held
level), flips (turns the other way), few (rests on a few countries), chance (a link left, but not once
the number of figures tested is allowed for) or none. The figures'
averages are read once per build and kept on disk (prebuilt.py); a whole scan takes about a second.

Read the other way (figure()), one figure against every religion measure: the "Religion lines up with
this" card on figure pages.
"""

from __future__ import annotations

import math
import re
from datetime import date

import numpy as np

from worldmodel_api import religion_links as RL

Q = RL.Q

SCAN_MIN = 40   # countries a figure needs to be tested
FDR = 0.10
Z90 = 1.645
# A share or "has a community" measure is only tested when at least this many countries have some of it (1% or more,
# or the community): with fewer, every link rests on one or two countries (Shinto = Japan).
MIN_PLACES = 8
PLACE_SHARE = 1.0
# The link is checked again without each of the countries furthest out on the measure, and without them together;
# if any of that takes most of it away, the link "rests on a few countries".
FEW_CHECK = 5

# Figures that can't be set side by side across countries: indexes to a base year (they measure change since then)
# and money totals (they measure a country's size).
_BASE_INDEX = re.compile(r"=\s*100|\bindex\s*\(?\d{4}", re.IGNORECASE)
_MONEY = re.compile(r"(us\$|\$|\busd\b|\bdollars?\b|\bnzd\b|\beuros?\b|\blcu\b|\bmillion\b|\bbillion\b|\btrillion\b)", re.IGNORECASE)
_PER = re.compile(r"\bper\b|%|/|share|ratio|per cent|percent|days|years|rate|\ba (month|year|day|week)\b|\ban hour\b|average|median", re.IGNORECASE)
_LOCAL = re.compile(r"\blcu\b|local currency", re.IGNORECASE)
# Figures too close to a factor to test with that factor held level (income or temperature by another name).
_NEAR_INCOME = re.compile(r"\b(gdp|gni|income|household consumption)\b.*\bper (capita|head|person)\b(?!.*(growth|%))", re.IGNORECASE)
_NEAR_TEMP = re.compile(r"^(average|mean)?\s*(land |air |surface )?temperature\b(?!.*(against|anomaly|change))|\baverage land temperature\b|\bdegree days\b", re.IGNORECASE)

# Figures the scan never tests: the religion measures themselves and the factors held level.
_SKIP_PREFIX = ("rel_", "wvs_religion", "pew_gov_restrictions", "pew_social_hostilities", "relac_")
# Outcomes the Links tab works out itself (not stored as figures), tested too.
EXTRA = ("fighting_deaths_100k", "conflict_years")
# Measures shown on the figure-page card (the presence measures stay on the Religion page).
CARD_MEASURES = ("rel:christian", "rel:muslim", "rel:none", "rel:hindu", "rel:buddhist", "rel:jewish", "rel:folk",
                 "rel_diversity", "wvs_religion_important", "pew_gov_restrictions", "pew_social_hostilities")


def default_years() -> tuple[int, int]:
    """The last ten years with most figures in (two years back from now, as figures come out late)."""
    hi = date.today().year - 2
    return hi - 10, hi


def _factor_ids() -> set[str]:
    return {i for _, inds, _ in RL.FACTORS.values() for i in inds}


def comparable(name: str, unit: str) -> bool:
    """False for figures that can't be compared across countries: indexes to a base year and money totals."""
    if _BASE_INDEX.search(unit or "") or _LOCAL.search(f"{unit} {name}"):
        return False
    if _MONEY.search(unit or "") and not _PER.search(f"{unit} {name}"):
        return False
    return True


def near_factor(name: str, factors: list[str] | tuple[str, ...] = RL.DEFAULT_FACTORS) -> str | None:
    """The held-level factor a figure is really another measure of, if any."""
    if "income" in factors and _NEAR_INCOME.search(name or ""):
        return "income"
    if "temp" in factors and _NEAR_TEMP.search(name or ""):
        return "temp"
    return None


def _build() -> str:
    from worldmodel_api import prebuilt

    return prebuilt.build_now()


def figures(q: Q) -> dict[str, dict]:
    """Figures the scan tests: id -> {name, unit, area}."""
    def read():
        from worldmodel_contract.discover import category

        if not RL._has(q, "SELECT 1 FROM indicators LIMIT 1"):
            return {}
        got = q("""SELECT indicator_id AS i, name, unit, domain, coalesce(agg_method, '') AS agg FROM indicators
                   WHERE default_on""")
        skip = _factor_ids()
        out = {}
        for r in got:
            i = r["i"]
            if r["agg"] == "sum" or i in skip or i.startswith(_SKIP_PREFIX) or not comparable(r["name"] or "", r["unit"] or ""):
                continue
            out[i] = {"name": r["name"] or i, "unit": r["unit"] or "", "area": category(r["domain"], f"{i} {r['name']}")}
        for i in EXTRA:
            out[i] = {"name": RL.OUTCOMES[i][0], "unit": RL.OUTCOMES[i][1], "area": "Conflict and security"}
        return out
    return RL._kept(q, "scan:figures", read)


def averages(q: Q, lo: int, hi: int) -> dict[str, dict[str, float]]:
    """figure -> country -> average over the years (first-ranked source, estimates, no breakdown)."""
    figs = figures(q)

    def read():
        got = q("""WITH first AS (SELECT indicator_id, arg_min(source_id, rank) AS src FROM indicator_sources GROUP BY 1)
                   SELECT s.indicator_id AS i, s.entity_id AS e, avg(s.value) AS v
                   FROM series s
                   JOIN first f ON f.indicator_id = s.indicator_id AND f.src = s.source_id
                   JOIN indicators ind ON ind.indicator_id = s.indicator_id AND ind.default_on
                   JOIN entities en ON en.entity_id = s.entity_id AND en.type = 'country'
                   WHERE s.breakdown = '' AND s.variant = 'central' AND s.status = 'E' AND s.value IS NOT NULL AND s.freq = 'A'
                     AND year(s.period_start) BETWEEN ? AND ?
                   GROUP BY 1, 2""", [lo, hi])
        out: dict[str, dict[str, float]] = {}
        for r in got:
            if r["i"] in figs and r["v"] is not None and math.isfinite(r["v"]):
                out.setdefault(r["i"], {})[r["e"]] = float(r["v"])
        for i in EXTRA:
            by, _ = RL.series_for(q, i)
            vals = {e: v for e, b in by.items() if (v := RL._avg(b, lo, hi)) is not None}
            if vals:
                out[i] = vals
        return {i: d for i, d in out.items() if len(d) >= SCAN_MIN}

    from worldmodel_api import prebuilt

    def kept():
        return prebuilt.kept(f"religion_scan:avg:{lo}:{hi}", _build(), read)
    return RL._kept(q, f"scan:avg:{lo}:{hi}", kept)


def _measure(q: Q, measure: str, lo: int, hi: int) -> dict[str, float]:
    mx, _ = RL.series_for(q, measure)
    return {e: v for e, by in mx.items() if (v := RL._nearest(by, lo, hi)) is not None}


def _p(t: float) -> float:
    return math.erfc(abs(t) / math.sqrt(2))


def _fit(x: np.ndarray, y: np.ndarray, C: np.ndarray) -> tuple[float, float] | None:
    """Slope of y on x with C held level, and its standard error."""
    A = np.column_stack([np.ones(len(y)), x, C]) if C.size else np.column_stack([np.ones(len(y)), x])
    k = A.shape[1]
    if len(y) <= k + 2:
        return None
    beta, *_ = np.linalg.lstsq(A, y, rcond=None)
    res = y - A @ beta
    inv = np.linalg.pinv(A.T @ A)
    if float(inv[1, 1]) <= 0:
        return None
    # HC3 (robust) standard error: countries differ in spread, and a few far-out ones should not make a link look sure
    h = np.einsum("ij,jk,ik->i", A, inv, A)
    w = (res / np.clip(1 - h, 1e-6, None)) ** 2
    row = inv[1] @ A.T
    se = math.sqrt(max(float((row ** 2) @ w), 0.0))
    if not math.isfinite(se) or se == 0:
        return None
    return float(beta[1]), se


def _test(rows: list[str], x: np.ndarray, y: np.ndarray, blocks: list[np.ndarray], factors: list[str]) -> dict | None:
    n = len(rows)
    sx, sy = float(x.std()), float(y.std())
    if sx == 0 or sy == 0:
        return None
    k = sy / sx
    plain = _fit(x, y, np.zeros((n, 0)))
    C = RL._stack(blocks, n)
    after = _fit(x, y, C)
    if plain is None or after is None:
        return None
    b0, b1, se1 = plain[0] / k, after[0] / k, after[1] / k
    only = {}
    for f, b in zip(factors, blocks):
        got = _fit(x, y, b) if b.size else None
        if got is not None:
            only[f] = got[0] / k
    return {"n": n, "raw": b0, "after": b1, "se": se1, "p": _p(b1 / se1) if se1 > 0 else 1.0, "only": only,
            "lo": b1 - Z90 * se1, "hi": b1 + Z90 * se1, "C": C}


def _frame(xs: dict[str, float], ys: dict[str, float], fvals: list[dict], factors: list[str]):
    rows = sorted(e for e in xs if e in ys and all(e in fv for fv in fvals))
    x = np.array([xs[e] for e in rows], dtype=float)
    y = np.array([ys[e] for e in rows], dtype=float)
    logged = False
    if len(y) and RL._skewed(y) and y.min() >= 0:
        y, logged = np.log1p(y), True
    kinds = ["groups" if RL.FACTORS[f][2] == "groups" else "plain" for f in factors]
    blocks = RL._design(rows, fvals, kinds) if rows else []
    return rows, x, y, blocks, logged


def _boot(x, y, C, k, seed) -> tuple[float, float] | None:
    rng = np.random.default_rng(seed)
    n = len(y)
    A = np.column_stack([np.ones(n), x, C]) if C.size else np.column_stack([np.ones(n), x])
    got = []
    for _ in range(RL.DRAWS):
        i = rng.integers(0, n, n)
        beta, *_ = np.linalg.lstsq(A[i], y[i], rcond=None)
        if math.isfinite(beta[1]):
            got.append(float(beta[1]) / k)
    if len(got) < RL.DRAWS // 2:
        return None
    return float(np.percentile(got, 5)), float(np.percentile(got, 95))


def _bh(ps: list[float]) -> list[float]:
    """Benjamini-Hochberg q-values."""
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    q = [1.0] * m
    best = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        best = min(best, ps[i] * m / rank)
        q[i] = best
    return q


def _status(r: dict) -> str:
    b0, b1, g = r["raw"], r["after"], r["grade"]
    if g in ("weak", "some", "strong"):
        if r["chance"]:
            return "chance"
        if b0 * b1 < 0 and abs(b0) >= 0.1:
            return "flips"
        if abs(b0) < 0.1 and g in ("some", "strong"):
            return "appears"
        return "holds"
    if abs(b0) >= 0.2:
        # it "goes" only when the factors take most of it away; a link as big as before but less certain is unclear
        return "goes" if abs(b1) < abs(b0) / 2 else "unclear"
    return "none"


def _reading(r: dict, factors: list[str]) -> str:
    fl = [RL.FACTORS[f][0].lower() for f in factors]
    names = fl[0] if len(fl) == 1 else ", ".join(fl[:-1]) + " and " + fl[-1] if fl else "nothing"
    way = "higher" if r["after"] > 0 else "lower"
    s = r["status"]
    if s == "holds":
        kept = r["after"] / r["raw"] if abs(r["raw"]) >= 0.05 else None
        if kept is None or kept >= 0.85:
            return f"{way}; the link is still there after {names}"
        return f"{way}; about {round(min(kept, 1) * 100 / 5) * 5:.0f}% of the link is left after {names}"
    if s == "goes":
        if r["only"]:
            f = min(r["only"], key=lambda f: abs(r["only"][f]))
            return (f"goes away once {RL.FACTORS[f][0].lower()} is held level (it travels with it, or may work "
                    f"through it)")
        return "goes away"
    if s == "unclear":
        return f"about as big after {names}, but too uncertain to call (the range takes in no link)"
    if s == "few":
        return f"{way}, but rests on a few countries: without them most of it goes"
    if s == "appears":
        return f"{way}, but only once {names} are held level"
    if s == "flips":
        return f"turns round: {way} once {names} are held level"
    if s == "chance":
        return f"{way} after {names}, but with this many figures tested it may be chance"
    if r["grade"] == "unclear" and abs(r["after"]) >= 0.1:
        return "unclear: the range takes in no link at all"
    return "hardly lines up"


def _without(rows, x, y, C, k, b1) -> list[str] | None:
    """The countries furthest out on the measure that the link rests on: the link is worked out again without each
    of the FEW_CHECK furthest out, and without all of them; any that takes most of it away (or turns it round) is
    named. None when it stands without them."""
    far = list(np.argsort(-np.abs(x - np.median(x)))[:FEW_CHECK])

    def gone(drop: list[int]) -> bool:
        keep = np.ones(len(rows), dtype=bool)
        keep[drop] = False
        if float(x[keep].std()) == 0:
            return True
        got = _fit(x[keep], y[keep], C[keep] if C.size else C)
        if got is None:
            return True
        b = got[0] / k
        return b * b1 < 0 or abs(b) < abs(b1) / 2
    single = [rows[i] for i in far if gone([i])]
    if single:
        return single
    return [rows[i] for i in far] if gone(far) else None


def places(xs: dict[str, float], measure: str) -> int | None:
    """Countries with some of a share or presence measure (1% or more, or the community); None for other measures."""
    if measure.startswith("relp:"):
        return sum(1 for v in xs.values() if v >= 0.5)
    if measure.startswith("rel:"):
        return sum(1 for v in xs.values() if v >= PLACE_SHARE)
    return None


def scan(q: Q, measure: str, factors: list[str], lo: int, hi: int) -> dict:
    """One religion measure against every figure."""
    def make():
        figs = figures(q)
        xs = _measure(q, measure, lo, hi)
        name, unit = RL._name(q, measure)
        n_places = places(xs, measure)
        if n_places is not None and n_places < MIN_PLACES:
            return {"measure": {"id": measure, "name": name, "unit": unit}, "lo": lo, "hi": hi,
                    "factors": [{"id": f, "name": RL.FACTORS[f][0]} for f in factors], "tested": 0, "countries": len(xs),
                    "places": n_places, "counts": {}, "areas": [], "rows": [],
                    "note": (f"Only {n_places} {'country has' if n_places == 1 else 'countries have'} "
                             f"{'such a community' if measure.startswith('relp:') else f'{PLACE_SHARE:g}% or more'}, "
                             f"so every link would rest on {'it' if n_places == 1 else 'them'} alone; at least {MIN_PLACES} are needed. "
                             "Try the country cards, or the group this faith is counted in.")}
        avgs = averages(q, lo, hi)
        fvals = [RL.factor_values(q, f, lo, hi) for f in factors]
        out = []
        for i, ys in avgs.items():
            if i == measure or near_factor(figs.get(i, {}).get("name", ""), factors):
                continue
            rows, x, y, blocks, logged = _frame(xs, ys, fvals, factors)
            if len(rows) < SCAN_MIN:
                continue
            t = _test(rows, x, y, blocks, factors)
            if t is None or not math.isfinite(t["after"]):
                continue
            t.update(id=i, logged=logged, _rows=rows, _x=x, _y=y)
            out.append(t)
        qs = _bh([t["p"] for t in out])
        for t, qv in zip(out, qs):
            t["q"] = qv
        out.sort(key=lambda t: -abs(t["after"]))
        for j, t in enumerate(out):
            k = float(t["_y"].std()) / float(t["_x"].std())
            got = _boot(t["_x"], t["_y"], t["C"], k, 13 + j)
            if got:
                t["lo"], t["hi"] = got
            t["grade"] = RL.grade(t["after"], t["lo"], t["hi"], t["n"])
            t["chance"] = t["q"] > FDR and t["grade"] in ("weak", "some", "strong")
            t["status"] = _status(t)
            t["depends"] = (_without(t["_rows"], t["_x"], t["_y"], t["C"], k, t["after"])
                            if t["status"] in ("holds", "appears", "flips") else None)
            if t["depends"]:
                t["status"] = "few"
        rows = []
        for t in out:
            f = figs.get(t["id"], {"name": t["id"], "unit": "", "area": "Economy"})
            rows.append({"id": t["id"], "name": f["name"], "unit": f["unit"], "area": f["area"], "n": t["n"],
                         "raw": RL._r(t["raw"]), "after": RL._r(t["after"]), "lo": RL._r(t["lo"]), "hi": RL._r(t["hi"]),
                         "grade": t["grade"], "q": RL._r(t["q"], 4), "chance": t["chance"], "status": t["status"],
                         "depends": t["depends"], "logged": t["logged"],
                         "only": {f: RL._r(v) for f, v in t["only"].items()}, "reading": _reading(t, factors)})
        counts: dict[str, int] = {}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        return {"measure": {"id": measure, "name": name, "unit": unit}, "lo": lo, "hi": hi,
                "factors": [{"id": f, "name": RL.FACTORS[f][0]} for f in factors],
                "tested": len(rows), "countries": len(xs), "places": n_places, "counts": counts, "note": None,
                "areas": sorted({r["area"] for r in rows}), "rows": rows}
    return RL._kept(q, f"scan:{measure}:{','.join(factors)}:{lo}:{hi}", make)


def figure(q: Q, indicator: str, factors: list[str], lo: int, hi: int) -> dict:
    """One figure against each religion measure: the card on figure pages."""
    name, unit = RL._name(q, indicator)
    near = near_factor(name, factors) or ("income" if indicator in _factor_ids() and "income" in factors else None)
    if near or not comparable(name, unit):
        return {"indicator": {"id": indicator, "name": name, "unit": unit}, "lo": lo, "hi": hi,
                "factors": [{"id": f, "name": RL.FACTORS[f][0]} for f in factors], "rows": [],
                "note": (f"Not tested: this figure is another measure of {RL.FACTORS[near][0].lower()}, which the comparison holds level."
                         if near else "Not tested: this figure can't be compared across countries (an index to a base year or a money total).")}
    by, _ = RL.series_for(q, indicator)
    ys = {e: v for e, b in by.items() if (v := RL._avg(b, lo, hi)) is not None}
    fvals = [RL.factor_values(q, f, lo, hi) for f in factors]
    rows = []
    for j, m in enumerate(CARD_MEASURES):
        xs = _measure(q, m, lo, hi)
        if (p := places(xs, m)) is not None and p < MIN_PLACES:
            continue
        ents, x, y, blocks, logged = _frame(xs, ys, fvals, factors)
        if len(ents) < RL.MIN_N:
            continue
        t = _test(ents, x, y, blocks, factors)
        if t is None:
            continue
        k = float(y.std()) / float(x.std())
        got = _boot(x, y, t["C"], k, 29 + j)
        if got:
            t["lo"], t["hi"] = got
        t["grade"] = RL.grade(t["after"], t["lo"], t["hi"], t["n"])
        t.update(_rows=ents, _x=x, _y=y, _k=k, m=m, logged=logged)
        rows.append(t)
    # the card tests several measures at once, so the same false discovery rate rule applies
    for t, qv in zip(rows, _bh([t["p"] for t in rows])):
        t["chance"] = qv > FDR and t["grade"] in ("weak", "some", "strong")
        t["status"] = _status(t)
        dep = (_without(t["_rows"], t["_x"], t["_y"], t["C"], t["_k"], t["after"])
               if t["status"] in ("holds", "appears", "flips") else None)
        if dep:
            t["status"] = "few"
        t["depends"] = dep
    rows = [{"measure": t["m"], "name": RL.MEASURES[t["m"]][0], "n": t["n"], "raw": RL._r(t["raw"]),
             "after": RL._r(t["after"]), "lo": RL._r(t["lo"]), "hi": RL._r(t["hi"]), "grade": t["grade"],
             "status": t["status"], "depends": t["depends"], "logged": t["logged"]} for t in rows]
    rows.sort(key=lambda r: -abs(r["after"] or 0))
    return {"indicator": {"id": indicator, "name": name, "unit": unit}, "lo": lo, "hi": hi,
            "factors": [{"id": f, "name": RL.FACTORS[f][0]} for f in factors], "rows": rows}
