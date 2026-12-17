"""Religion and other things, compared fairly: the Religion page's Links tab.

One religion measure (a group's share of the people, how mixed the country is, how important
people say religion is, Pew's restrictions and hostilities scores) against one outcome (deaths
in fighting, years at war, democracy, income, fertility ... or any indicator), country by
country, and how much of the link is left once other things are taken into account:

- the ladder: the link measured plain, with each factor held level on its own, with all the
  ticked factors together, and within countries over time (5-year steps, each country compared
  only with itself and each step with the others, so region and climate drop out by design).
  Links are standardised slopes (the change in the outcome, in its spreads, for one spread more
  of the measure), so measures on different scales compare; ranges are 90% from re-sampling
  countries (300 draws).
- the split: how much of the difference between countries each factor explains on its own
  (what is lost when it is left out), what the factors explain only together, and what none does.
- the dots: each country plain, and the part of both sides the other factors leave over.
- like-for-like pairs: countries alike on the ticked factors but far apart on the measure.
- the grid: every religion measure against every outcome in the quick list, plain and after.

Countries only, each indicator's first-ranked source, estimates only (no projections); each
country is the average over the years asked. A pattern, not proof of cause: about 190 countries
is a small sample, and grades are strict.
"""

from __future__ import annotations

import math
import threading
from collections import defaultdict
from itertools import combinations
from typing import Callable

import numpy as np

Q = Callable[..., list[dict]]

REL_GROUPS = {"christian": "Christians", "muslim": "Muslims", "none": "No religion", "hindu": "Hindus",
              "buddhist": "Buddhists", "jewish": "Jews", "folk": "Folk religions"}
# Smaller faiths (parts of a main group; Correlates of War to 2010, plus Factbook lines that name them).
SMALL_GROUPS = {"other.sikh": "Sikhs", "other.jain": "Jains", "other.bahai": "Baha'is",
                "other.zoroastrian": "Zoroastrians", "folk.shinto": "Shinto", "folk.chinese": "Taoists and Confucians",
                "folk.traditional": "Traditional and tribal"}
# A community of at least this share counts as "has one" (most countries have none of a small faith).
PRESENT_AT = 0.5
PRESENT = {"jewish": "Jewish", "other.sikh": "Sikh", "other.jain": "Jain", "other.bahai": "Baha'i",
           "other.zoroastrian": "Zoroastrian", "folk.shinto": "Shinto", "folk.chinese": "Taoist or Confucian",
           "folk.traditional": "traditional religion"}

# id -> (label, unit, how it is read)
MEASURES: dict[str, tuple[str, str]] = {
    **{f"rel:{g}": (f"{n} (% of people)" if g != "none" else "No religion (% of people)", "%") for g, n in REL_GROUPS.items()},
    **{f"rel:{g}": (f"{n} (% of people)", "%") for g, n in SMALL_GROUPS.items()},
    **{f"relp:{g}": (f"Has a {a} community ({PRESENT_AT}% or more)", "yes/no") for g, a in PRESENT.items()},
    "rel_diversity": ("Religious mix (0-1)", "index"),
    "rel_largest_share": ("Largest religion's share (%)", "%"),
    "wvs_religion_important": ("Religion very important (% saying so)", "%"),
    "pew_gov_restrictions": ("Government restrictions on religion (0-10)", "index"),
    "pew_social_hostilities": ("Social hostilities over religion (0-10)", "index"),
}

# Outcomes offered first; any stored indicator can be asked for by id too.
OUTCOMES: dict[str, tuple[str, str]] = {
    "fighting_deaths_100k": ("Deaths in fighting per 100,000 people a year", "per 100k"),
    "conflict_years": ("Years with an armed conflict (% of years)", "% of years"),
    "religious_conflict_years": ("Years with a conflict over religious claims (% of years, 1975-2015)", "% of years"),
    "vdem_electoral": ("Democracy (V-Dem electoral, 0-1)", "index"),
    "gdp_ppp_per_capita": ("Income per head (PPP $)", "$"),
    "gdp_growth": ("Economic growth (% a year)", "%"),
    "tfr": ("Children per woman", "births"),
    "women_in_parliament": ("Women in parliament (%)", "%"),
    "homicide_rate": ("Murders per 100,000 people", "per 100k"),
    "life_expectancy": ("Life expectancy (years)", "years"),
    "wic_mys": ("Years of schooling (adults)", "years"),
}
GRID_OUTCOMES = ("fighting_deaths_100k", "conflict_years", "vdem_electoral", "gdp_growth", "tfr", "women_in_parliament",
                 "homicide_rate")
GRID_MEASURES = ("rel:christian", "rel:muslim", "rel:none", "rel:hindu", "rel:buddhist", "rel:jewish", "rel:folk",
                 "relp:other.sikh", "relp:other.bahai", "rel:folk.traditional", "rel_diversity",
                 "wvs_religion_important", "pew_gov_restrictions", "pew_social_hostilities")
SPLIT_OUTCOMES = ("fighting_deaths_100k", "vdem_electoral", "tfr", "women_in_parliament", "homicide_rate")

# Factors that can be taken into account: id -> (label, indicator(s), how)
FACTORS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "income": ("Income per head", ("gdp_ppp_per_capita", "gdp_per_capita_constant_usd"), "log"),
    "temp": ("Temperature", ("clim_temp_year",), "plain"),
    "region": ("Region", (), "groups"),
    "school": ("Education", ("wic_mys",), "plain"),
    "oil": ("Oil and gas rents", ("oil_rents_gdp", "natural_resource_rents_gdp"), "log1p"),
    "pop": ("Population size", ("pop_total",), "log"),
    "democracy": ("Democracy", ("vdem_electoral",), "plain"),
    "ethnic": ("Ethnic groups shut out of power", ("pr_epr_excluded_share",), "plain"),
}
DEFAULT_FACTORS = ("income", "temp", "region")

# Eight world regions from the UN M49 groups (bigger groups than subregions, so that each has enough countries).
REGIONS = (("mena", "Middle East and North Africa", ("northern-africa", "western-asia")),
           ("ssa", "Africa south of the Sahara", ("sub-saharan-africa",)),
           ("europe", "Europe", ("europe",)),
           ("namerica", "North America", ("northern-america",)),
           ("latam", "Latin America and the Caribbean", ("latin-america-and-the-caribbean",)),
           ("sasia", "South and Central Asia", ("southern-asia", "central-asia")),
           ("easia", "East and South-East Asia", ("eastern-asia", "south-eastern-asia")),
           ("oceania", "Pacific", ("oceania",)))

DRAWS = 300
MIN_N = 25

_keep_lock = threading.Lock()
_keep: dict = {"key": None, "values": {}}


# ----------------------------------------------------------------------------- reading
def _build_key(q: Q):
    try:
        from worldmodel_api import core

        if q is core.rows:
            p = core.warehouse.current().path
            return f"{p}|{p.stat().st_mtime_ns}"
    except Exception:  # noqa: BLE001 - no warehouse: no keeping
        pass
    return None


def _kept(q: Q, name: str, fn: Callable[[], dict]) -> dict:
    """Readings kept per warehouse build (the grid asks for the same ones many times)."""
    key = _build_key(q)
    if key is None:
        return fn()
    with _keep_lock:
        if _keep["key"] != key:
            _keep.update(key=key, values={})
        if name in _keep["values"]:
            return _keep["values"][name]
    v = fn()
    with _keep_lock:
        if _keep["key"] == key:
            _keep["values"][name] = v
    return v


def _yearly(q: Q, indicator: str, lo: int | None = None, hi: int | None = None) -> dict[str, dict[int, float]]:
    """entity -> year -> value for an indicator's first-ranked source (countries, estimates, no breakdown)."""
    def read():
        got = q("""WITH first AS (SELECT arg_min(source_id, rank) AS src FROM indicator_sources WHERE indicator_id = ?)
                   SELECT s.entity_id AS e, year(s.period_start) AS y, avg(s.value) AS v
                   FROM series s JOIN entities en ON en.entity_id = s.entity_id AND en.type = 'country'
                   WHERE s.indicator_id = ? AND s.source_id = (SELECT src FROM first) AND s.variant = 'central'
                     AND s.breakdown = '' AND s.status = 'E' AND s.value IS NOT NULL
                   GROUP BY 1, 2""", [indicator, indicator])
        out: dict[str, dict[int, float]] = defaultdict(dict)
        for r in got:
            if r["v"] is not None and math.isfinite(r["v"]):
                out[r["e"]][int(r["y"])] = float(r["v"])
        return dict(out)
    data = _kept(q, f"y:{indicator}", read)
    if lo is None and hi is None:
        return data
    return {e: {y: v for y, v in by.items() if (lo is None or y >= lo) and (hi is None or y <= hi)} for e, by in data.items()}


def _religion(q: Q, group: str) -> dict[str, dict[int, float]]:
    """A religious group's share by country and year: Pew where it has the year, else Correlates of War."""
    def read():
        got = q("""SELECT s.entity_id AS e, year(s.period_start) AS y, s.source_id AS src, avg(s.value) AS v
                   FROM series s JOIN entities en ON en.entity_id = s.entity_id AND en.type = 'country'
                   WHERE s.indicator_id = 'rel_share' AND s.breakdown = ? AND s.variant = 'central' AND s.status = 'E'
                   GROUP BY 1, 2, 3""", [f"rel={group}"])
        out: dict[str, dict[int, tuple[int, float]]] = defaultdict(dict)
        for r in got:
            rank = 0 if r["src"] == "pew_religion" else 1
            old = out[r["e"]].get(int(r["y"]))
            if r["v"] is not None and (old is None or rank < old[0]):
                out[r["e"]][int(r["y"])] = (rank, float(r["v"]))
        if "." in group:  # smaller faiths: Factbook lines that name them add later years (Pew has none)
            from worldmodel_api.people import factbook_all

            for e, pts in factbook_all(q).items():
                for p in pts:
                    if group in p["shares"] and int(p["year"]) not in out[e]:
                        out[e][int(p["year"])] = (2, float(p["shares"][group]))
        return {e: {y: v for y, (_, v) in by.items()} for e, by in out.items() if by}
    return _kept(q, f"rel:{group}", read)


def _has(q: Q, sql: str) -> bool:
    try:
        q(sql)
        return True
    except Exception:  # noqa: BLE001 - an older warehouse
        return False


def _conflict_years(q: Q) -> dict[str, set[int]]:
    """Years each country had an armed conflict on its ground (UCDP/PRIO, 25+ battle deaths a year)."""
    def read():
        if not _has(q, "SELECT 1 FROM events LIMIT 1"):
            return {}
        got = q("""SELECT entity_id AS e, year(start_date) AS a, year(coalesce(end_date, current_date)) AS b FROM events
                   WHERE source_id = 'ucdp_acd' AND kind = 'conflict' AND entity_id IS NOT NULL""")
        out: dict[str, set[int]] = defaultdict(set)
        for r in got:
            out[r["e"]].update(range(int(r["a"]), int(r["b"]) + 1))
        return {"years": dict(out), "any": bool(got)}
    return _kept(q, "conflict_years", read)


def series_for(q: Q, ind: str) -> tuple[dict[str, dict[int, float]], dict]:
    """entity -> year -> value for a measure, outcome or factor id, with how it is shown."""
    if ind.startswith("rel:"):
        return _religion(q, ind[4:]), {"skew": False}
    if ind.startswith("relp:"):
        return ({e: {y: 1.0 if v >= PRESENT_AT else 0.0 for y, v in by.items()} for e, by in _religion(q, ind[5:]).items()},
                {"skew": False})
    if ind == "fighting_deaths_100k":
        deaths = _yearly(q, "fighting_deaths")
        pop = _yearly(q, "pop_total")
        if not deaths:
            return {}, {"skew": True}
        years = {y for by in deaths.values() for y in by}
        lo, hi = min(years), max(years)
        out: dict[str, dict[int, float]] = {}
        for e, by in pop.items():  # a country with no deaths recorded had none in the years covered
            got = {y: deaths.get(e, {}).get(y, 0.0) / p * 1e5 for y, p in by.items() if lo <= y <= hi and p}
            if got:
                out[e] = got
        return out, {"skew": True}
    if ind == "conflict_years":
        cy = _conflict_years(q)
        if not cy or not cy.get("any"):
            return {}, {"share_years": True}
        pop = _yearly(q, "pop_total")
        return ({e: {y: 100.0 if y in cy["years"].get(e, ()) else 0.0 for y in by if 1946 <= y} for e, by in pop.items()},
                {"share_years": True})
    if ind == "religious_conflict_years":
        claims = _yearly(q, "relac_claim_conflicts")
        if not claims:
            return {}, {"share_years": True}
        pop = _yearly(q, "pop_total")
        return ({e: {y: 100.0 if claims.get(e, {}).get(y, 0) > 0 else 0.0 for y in by if 1975 <= y <= 2015}
                 for e, by in pop.items()}, {"share_years": True})
    return _yearly(q, ind), {"skew": False}


def _avg(by: dict[int, float], lo: int, hi: int) -> float | None:
    vals = [v for y, v in by.items() if lo <= y <= hi]
    return sum(vals) / len(vals) if vals else None


def _nearest(by: dict[int, float], lo: int, hi: int, slack: int = 10) -> float | None:
    """The window's average, else the nearest value within `slack` years of it (religion is counted
    every 5 or 10 years, and slow to change)."""
    got = _avg(by, lo, hi)
    if got is not None or not by:
        return got
    y = min(by, key=lambda y: min(abs(y - lo), abs(y - hi)))
    return by[y] if min(abs(y - lo), abs(y - hi)) <= slack else None


def regions(q: Q) -> dict[str, str]:
    def read():
        from worldmodel_contract import catalogue

        order = {g: (n, rid) for n, (rid, _, gs) in enumerate(REGIONS) for g in gs}
        best: dict[str, tuple[int, str]] = {}
        for m in catalogue.memberships():
            if m.get("valid_to") or m["group_id"] not in order:
                continue
            got = order[m["group_id"]]
            if m["member_id"] not in best or got < best[m["member_id"]]:
                best[m["member_id"]] = got  # the first region in REGIONS wins (Sudan: North Africa, not south of the Sahara)
        return {e: rid for e, (_, rid) in best.items()}
    return _kept(q, "regions", read)


def _transform(v: float, how: str) -> float | None:
    if how == "log":
        return math.log(v) if v > 0 else None
    if how == "log1p":
        return math.log1p(v) if v > -1 else None
    return v


def factor_values(q: Q, factor: str, lo: int, hi: int) -> dict[str, object]:
    """entity -> value (or region id) for a factor over the window."""
    label, inds, how = FACTORS[factor]
    if how == "groups":
        return dict(regions(q))
    out: dict[str, object] = {}
    for ind in inds:
        for e, by in _yearly(q, ind).items():
            if e in out:
                continue
            v = _nearest(by, lo, hi, 15)
            if v is not None:
                t = _transform(v, how)
                if t is not None and math.isfinite(t):
                    out[e] = t
    return out


# ----------------------------------------------------------------------------- the maths
def _design(rows: list[str], cols: list[dict[str, object]], kinds: list[str]) -> list[np.ndarray]:
    """One block of columns per factor (region as 0/1 columns, the largest region left out)."""
    blocks = []
    for vals, kind in zip(cols, kinds):
        if kind == "groups":
            labels = [vals[e] for e in rows]
            counts = defaultdict(int)
            for lb in labels:
                counts[lb] += 1
            keep = sorted(counts, key=lambda k: -counts[k])[1:]
            blocks.append(np.array([[1.0 if lb == k else 0.0 for k in keep] for lb in labels]).reshape(len(rows), len(keep)))
        else:
            blocks.append(np.array([float(vals[e]) for e in rows]).reshape(-1, 1))
    return blocks


def _ols(y: np.ndarray, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Coefficients (with a constant first) and residuals."""
    A = np.column_stack([np.ones(len(y)), X]) if X.size else np.ones((len(y), 1))
    beta, *_ = np.linalg.lstsq(A, y, rcond=None)
    return beta, y - A @ beta


def _r2(y: np.ndarray, X: np.ndarray) -> float:
    if not X.size:
        return 0.0
    _, res = _ols(y, X)
    tot = float(((y - y.mean()) ** 2).sum())
    return 0.0 if tot <= 0 else max(0.0, 1 - float((res ** 2).sum()) / tot)


def _slope(x: np.ndarray, y: np.ndarray, C: np.ndarray, sx: float, sy: float, check: bool = True) -> float | None:
    """The standardised slope of y on x with the columns C held level."""
    X = np.column_stack([x, C]) if C.size else x.reshape(-1, 1)
    if check and np.linalg.matrix_rank(np.column_stack([np.ones(len(y)), X])) < X.shape[1] + 1:
        return None
    beta, _ = _ols(y, X)
    return float(beta[1] * sx / sy) if sy > 0 else None


def _boot(x: np.ndarray, y: np.ndarray, C: np.ndarray, sx: float, sy: float, seed: int) -> tuple[float | None, float | None]:
    rng = np.random.default_rng(seed)
    got = []
    n = len(y)
    for _ in range(DRAWS):
        i = rng.integers(0, n, n)
        b = _slope(x[i], y[i], C[i] if C.size else C, sx, sy, check=False)
        if b is not None and math.isfinite(b):
            got.append(b)
    if len(got) < DRAWS // 2:
        return None, None
    return float(np.percentile(got, 5)), float(np.percentile(got, 95))


def grade(b: float | None, lo: float | None, hi: float | None, n: int) -> str:
    """Strict words for a standardised slope: too few countries, unclear when the 90% range
    crosses zero, then none / weak / some / strong by size."""
    if b is None or n < MIN_N:
        return "too few"
    if lo is not None and hi is not None and lo <= 0 <= hi:
        return "unclear"
    a = abs(b)
    return "none" if a < 0.1 else "weak" if a < 0.25 else "some" if a < 0.45 else "strong"


def _skewed(v: np.ndarray) -> bool:
    if len(v) < 5 or v.min() < 0:
        return False
    med = float(np.median(v))
    return float(v.max()) > 20 * max(med, 1e-9) and float(v.mean()) > 2 * max(med, 1e-9)


def _frame(q: Q, measure: str, outcome: str, factors: list[str], lo: int, hi: int):
    """Countries with the measure, the outcome and every ticked factor, averaged over the window."""
    mx, _ = series_for(q, measure)
    oy, oinfo = series_for(q, outcome)
    xs = {e: v for e, by in mx.items() if (v := _nearest(by, lo, hi)) is not None}
    ys = {e: v for e, by in oy.items() if (v := _avg(by, lo, hi)) is not None}
    fvals = [factor_values(q, f, lo, hi) for f in factors]
    rows = sorted(e for e in xs if e in ys and all(e in fv for fv in fvals))
    x = np.array([xs[e] for e in rows], dtype=float)
    y = np.array([ys[e] for e in rows], dtype=float)
    logged = False
    if len(y) and (oinfo.get("skew") or _skewed(y)) and y.min() >= 0:
        y, logged = np.log1p(y), True
    kinds = [FACTORS[f][2] if FACTORS[f][2] == "groups" else "plain" for f in factors]
    blocks = _design(rows, fvals, kinds) if rows else []
    return rows, x, y, blocks, logged, fvals


def _stack(blocks: list[np.ndarray], n: int) -> np.ndarray:
    blocks = [b for b in blocks if b.size]
    return np.column_stack(blocks) if blocks else np.zeros((n, 0))


def link(q: Q, measure: str, outcome: str, factors: list[str], lo: int, hi: int, *, draws: bool = True) -> dict:
    """The ladder, the split, the dots and the pairs for one measure and outcome."""
    rows, x, y, blocks, logged, fvals = _frame(q, measure, outcome, factors, lo, hi)
    n = len(rows)
    out: dict = {"n": n, "logged": logged, "ladder": [], "split": None, "dots": [], "pairs": [], "within": None}
    if n < 8 or float(x.std()) == 0 or float(y.std()) == 0:
        return out
    sx, sy = float(x.std()), float(y.std())
    none = np.zeros((n, 0))
    steps: list[tuple[str, str, np.ndarray]] = [("plain", "Plain, between countries", none)]
    for f, b in zip(factors, blocks):
        steps.append((f"only:{f}", f"After {FACTORS[f][0].lower()}", b))
    if len(factors) > 1:
        steps.append(("all", "After all of them", _stack(blocks, n)))
    for i, (k, label, C) in enumerate(steps):
        b = _slope(x, y, C, sx, sy)
        blo, bhi = _boot(x, y, C, sx, sy, 7 + i) if draws and b is not None else (None, None)
        out["ladder"].append({"key": k, "label": label, "b": _r(b), "lo": _r(blo), "hi": _r(bhi), "n": n,
                              "grade": grade(b, blo, bhi, n)})
    within = _within(q, measure, outcome, lo, hi, draws)
    if within:
        out["within"] = within
        out["ladder"].append(within)
    # The split: what each factor explains on its own (lost when it is left out), together, and not at all.
    players = [("religion", "Religion", x.reshape(-1, 1))] + [(f, FACTORS[f][0], b) for f, b in zip(factors, blocks)]
    full = _r2(y, _stack([p[2] for p in players], n))
    own = {}
    for k, label, _ in players:
        rest = _stack([p[2] for p in players if p[0] != k], n)
        own[k] = max(0.0, full - _r2(y, rest))
    shared = max(0.0, full - sum(own.values()))
    out["split"] = {"parts": [{"key": k, "label": label, "share": round(own[k] * 100, 1)} for k, label, _ in players],
                    "shared": round(shared * 100, 1), "unexplained": round((1 - full) * 100, 1),
                    "religion_alone": round(_r2(y, x.reshape(-1, 1)) * 100, 1)}
    # The dots: plain, and what the factors leave over of each side.
    C = _stack(blocks, n)
    rx = _ols(x, C)[1] if C.size else x - x.mean()
    ry = _ols(y, C)[1] if C.size else y - y.mean()
    reg = regions(q)
    out["dots"] = [{"entity_id": e, "x": _r(float(x[i]), 3), "y": _r(float(y[i]), 4), "rx": _r(float(rx[i]), 3),
                    "ry": _r(float(ry[i]), 4), "region": reg.get(e)} for i, e in enumerate(rows)]
    out["pairs"] = _pairs(rows, x, y, factors, fvals, logged)
    return out


def _r(v: float | None, d: int = 3) -> float | None:
    return None if v is None or not math.isfinite(v) else round(v, d)


def _pairs(rows: list[str], x: np.ndarray, y: np.ndarray, factors: list[str], fvals: list[dict], logged: bool,
           top: int = 8) -> list[dict]:
    """Countries alike on the ticked factors (same region where region is ticked) but far apart on the measure."""
    num = [(f, np.array([float(fv[e]) for e in rows])) for f, fv in zip(factors, fvals) if FACTORS[f][2] != "groups"]
    grp = [fv for f, fv in zip(factors, fvals) if FACTORS[f][2] == "groups"]
    z = [(v - v.mean()) / (v.std() or 1) for _, v in num]
    sx = float(x.std()) or 1
    cands = []
    for i, j in combinations(range(len(rows)), 2):
        if any(g[rows[i]] != g[rows[j]] for g in grp):
            continue
        gap = abs(x[i] - x[j]) / sx
        if gap < 1.2:
            continue
        d = math.sqrt(sum(float(zz[i] - zz[j]) ** 2 for zz in z)) if z else 0.0
        if d > 0.6:
            continue
        cands.append((d - 0.15 * gap, i, j))
    cands.sort()
    used: set[int] = set()
    out = []
    for _, i, j in cands:
        if i in used or j in used:
            continue
        used.update((i, j))
        a, b = (i, j) if x[i] >= x[j] else (j, i)
        ya, yb = (math.expm1(y[a]), math.expm1(y[b])) if logged else (y[a], y[b])
        out.append({"a": rows[a], "b": rows[b], "xa": _r(float(x[a]), 2), "xb": _r(float(x[b]), 2),
                    "ya": _r(float(ya), 3), "yb": _r(float(yb), 3),
                    "alike": [FACTORS[f][0] for f in factors]})
        if len(out) >= top:
            break
    return out


def _within(q: Q, measure: str, outcome: str, lo: int, hi: int, draws: bool) -> dict | None:
    """Each country against itself over 5-year steps (country and step averages taken out)."""
    mx, _ = series_for(q, measure)
    oy, oinfo = series_for(q, outcome)
    step = lambda y: y - y % 5  # noqa: E731
    cells: dict[tuple[str, int], list] = {}
    for e, by in mx.items():
        for y, v in by.items():
            if lo <= y <= hi:
                cells.setdefault((e, step(y)), [[], []])[0].append(v)
    for e, by in oy.items():
        for y, v in by.items():
            if lo <= y <= hi and (e, step(y)) in cells:
                cells[(e, step(y))][1].append(v)
    keys = [k for k, (a, b) in cells.items() if a and b]
    per: dict[str, int] = defaultdict(int)
    for e, _ in keys:
        per[e] += 1
    keys = [k for k in keys if per[k[0]] >= 2]
    countries = sorted({e for e, _ in keys})
    if len(countries) < MIN_N or len({s for _, s in keys}) < 2:
        return None
    x = np.array([np.mean(cells[k][0]) for k in keys])
    y = np.array([np.mean(cells[k][1]) for k in keys])
    if oinfo.get("skew") or _skewed(y):
        y = np.log1p(np.clip(y, 0, None))
    sx, sy = float(x.std()), float(y.std())
    if sx == 0 or sy == 0:
        return None
    ent = [k[0] for k in keys]

    ent_code = np.unique([k[0] for k in keys], return_inverse=True)[1]
    step_code = np.unique([k[1] for k in keys], return_inverse=True)[1]

    def demean(v, a, b, rounds=30):
        v = v.astype(float).copy()
        for _ in range(rounds):
            for g in (a, b):
                v = v - (np.bincount(g, v) / np.maximum(np.bincount(g), 1))[g]
        return v

    def fe(idx):
        a = np.unique(ent_code[idx], return_inverse=True)[1]
        b = np.unique(step_code[idx], return_inverse=True)[1]
        dx, dy = demean(x[idx], a, b), demean(y[idx], a, b)
        if float((dx ** 2).sum()) < 1e-12:
            return None
        return float((dx @ dy) / (dx @ dx)) * sx / sy

    b = fe(np.arange(len(keys)))
    blo = bhi = None
    if draws and b is not None:
        rng = np.random.default_rng(11)
        by_c: dict[str, list[int]] = defaultdict(list)
        for i, e in enumerate(ent):
            by_c[e].append(i)
        got = []
        for _ in range(DRAWS // 3):
            pick = rng.integers(0, len(countries), len(countries))
            idx = np.array([i for p in pick for i in by_c[countries[p]]])
            # a country drawn twice counts as two countries
            v = fe(idx)
            if v is not None and math.isfinite(v):
                got.append(v)
        if len(got) > 20:
            blo, bhi = float(np.percentile(got, 5)), float(np.percentile(got, 95))
    return {"key": "within", "label": "Within countries over time", "b": _r(b), "lo": _r(blo), "hi": _r(bhi),
            "n": len(countries), "grade": grade(b, blo, bhi, len(countries)), "steps": len(keys)}


# ----------------------------------------------------------------------------- the answers
def _name(q: Q, i: str) -> tuple[str, str]:
    if i in MEASURES:
        return MEASURES[i]
    if i in OUTCOMES:
        return OUTCOMES[i]
    got = q("SELECT name, unit FROM indicators WHERE indicator_id = ?", [i]) if _has(q, "SELECT 1 FROM indicators LIMIT 1") else []
    return (got[0]["name"], got[0]["unit"] or "") if got else (i, "")


def measure_is_group(name: str) -> bool:
    return name.endswith("(% of people)") and name.split(" (")[0] in (*REL_GROUPS.values(), *SMALL_GROUPS.values())


def _reading(d: dict, mname: str, oname: str, factors: list[str]) -> str | None:
    lad = {s["key"]: s for s in d["ladder"]}
    plain = lad.get("plain")
    if not plain or plain["b"] is None:
        return None
    o = oname.split(" (")[0]
    o = o[0].lower() + o[1:]
    m = mname.split(" (")[0]
    more = ("more people of no religion" if m == "No religion" else f"more {m}" if measure_is_group(mname)
            else m[4:] if m.startswith("Has a ") else f"a higher {m[0].lower() + m[1:]}")
    if m.startswith("Has a "):
        m = "Having" + m[3:]
    if plain["grade"] in ("none", "unclear", "too few"):
        first = f"Across countries, {m[0].lower() + m[1:]} and {o} hardly line up ({plain['b']:+.2f}, {plain['grade']})."
    else:
        first = f"Countries with {more} tend to have {'more' if plain['b'] > 0 else 'less'} {o} ({plain['b']:+.2f}, {plain['grade']})."
    parts = [first]
    after = lad.get("all") or next((s for s in d["ladder"] if s["key"].startswith("only:")), None)
    if after and after["b"] is not None and abs(plain["b"]) >= 0.1:
        kept = after["b"] / plain["b"] if plain["b"] else 0
        fl = [FACTORS[f][0].lower() for f in factors]
        names = fl[0] if len(fl) == 1 else ", ".join(fl[:-1]) + " and " + fl[-1]
        if kept <= 0.05:
            parts.append(f"Once {names} {'are' if len(factors) > 1 else 'is'} taken into account, the link goes away.")
        elif kept < 0.5:
            parts.append(f"About {round((1 - kept) * 100 / 5) * 5:.0f}% of it goes once {names} "
                         f"{'are' if len(factors) > 1 else 'is'} taken into account ({after['b']:+.2f} left, {after['grade']}).")
        else:
            parts.append(f"Most of it is left after {names} ({after['b']:+.2f}, {after['grade']}).")
        worst = min((s for s in d["ladder"] if s["key"].startswith("only:") and s["b"] is not None),
                    key=lambda s: abs(s["b"]), default=None)
        if worst and len(factors) > 1:
            parts.append(f"{worst['label'].replace('After ', '').capitalize()} on its own takes away the most.")
    w = d.get("within")
    if w and w["b"] is not None:
        parts.append("Within countries, changes in one " + (
            "don't line up with changes in the other." if w["grade"] in ("none", "unclear") else
            f"do go with changes in the other ({w['b']:+.2f}, {w['grade']})."))
    parts.append("A pattern, not proof of cause.")
    return " ".join(parts)


def page(q: Q, measure: str, outcome: str, factors: list[str], lo: int, hi: int) -> dict:
    d = link(q, measure, outcome, factors, lo, hi)
    mname, munit = _name(q, measure)
    oname, ounit = _name(q, outcome)
    d.update({"measure": {"id": measure, "name": mname, "unit": munit},
              "outcome": {"id": outcome, "name": oname, "unit": ounit},
              "factors": [{"id": f, "name": FACTORS[f][0]} for f in factors], "lo": lo, "hi": hi,
              "regions": [{"id": r, "name": n} for r, n, _ in REGIONS],
              "reading": _reading(d, mname, oname, factors)})
    return d


def meta() -> dict:
    return {"measures": [{"id": k, "name": v[0], "unit": v[1]} for k, v in MEASURES.items()],
            "outcomes": [{"id": k, "name": v[0], "unit": v[1]} for k, v in OUTCOMES.items()],
            "factors": [{"id": k, "name": v[0], "default": k in DEFAULT_FACTORS} for k, v in FACTORS.items()],
            "regions": [{"id": r, "name": n} for r, n, _ in REGIONS],
            "grid": {"measures": list(GRID_MEASURES), "outcomes": list(GRID_OUTCOMES)}, "split_outcomes": list(SPLIT_OUTCOMES)}


def grid(q: Q, factors: list[str], lo: int, hi: int, outcomes: list[str] | None = None) -> dict:
    """Every measure in the grid against every outcome (the quick list, or the ones asked for): plain and
    after all the ticked factors."""
    outs = list(outcomes or GRID_OUTCOMES)
    cells = []
    for m in GRID_MEASURES:
        for o in outs:
            rows, x, y, blocks, _, _ = _frame(q, m, o, factors, lo, hi)
            n = len(rows)
            raw = adj = None
            if n >= MIN_N and float(x.std()) > 0 and float(y.std()) > 0:
                sx, sy = float(x.std()), float(y.std())
                raw = _slope(x, y, np.zeros((n, 0)), sx, sy)
                adj = _slope(x, y, _stack(blocks, n), sx, sy)
            flag = None
            if raw is not None and adj is not None:
                if abs(raw) >= 0.2 and abs(adj) < abs(raw) / 3:
                    flag = "mostly goes"
                elif raw * adj < 0 and abs(adj) >= 0.1:
                    flag = "flips"
            cells.append({"measure": m, "outcome": o, "n": n, "raw": _r(raw), "after": _r(adj), "flag": flag})
    return {"measures": [{"id": m, "name": MEASURES[m][0]} for m in GRID_MEASURES],
            "outcomes": [{"id": o, "name": _name(q, o)[0]} for o in outs], "cells": cells,
            "factors": [{"id": f, "name": FACTORS[f][0]} for f in factors], "lo": lo, "hi": hi}


def splits(q: Q, measure: str, factors: list[str], lo: int, hi: int) -> dict:
    """The split for each outcome in the short list, for one measure."""
    out = []
    for o in SPLIT_OUTCOMES:
        d = link(q, measure, o, factors, lo, hi, draws=False)
        if d["split"]:
            out.append({"outcome": o, "name": OUTCOMES[o][0], "n": d["n"], **d["split"]})
    return {"measure": measure, "rows": out}


def religion_fighting(q: Q, entity: str) -> dict:
    """A country's years of armed conflict (UCDP/PRIO), the ones over religious claims (RELAC), its
    religious mix, and Pew's restrictions and hostilities scores: the country card strip."""
    cy = _conflict_years(q) or {}
    years = sorted(cy.get("years", {}).get(entity, set()))
    claims = _yearly(q, "relac_claim_conflicts").get(entity, {})
    ident = _yearly(q, "relac_identity_conflicts").get(entity, {})
    gri = _yearly(q, "pew_gov_restrictions").get(entity, {})
    shi = _yearly(q, "pew_social_hostilities").get(entity, {})
    mix = _yearly(q, "rel_diversity").get(entity, {})
    return {"entity_id": entity, "conflict_years": years,
            "claim_years": sorted(y for y, v in claims.items() if v > 0),
            "identity_years": sorted(y for y, v in ident.items() if v > 0),
            "relac_loaded": bool(_yearly(q, "relac_conflicts") or _yearly(q, "relac_claim_conflicts")),
            "restrictions": [{"year": y, "gri": gri.get(y), "shi": shi.get(y)} for y in sorted(set(gri) | set(shi))],
            "mix": [{"year": y, "value": round(v, 3)} for y, v in sorted(mix.items())]}


def religious_claims(q: Q) -> dict[str, int]:
    """UCDP conflict id -> 1 when RELAC marks it as fought over religious claims in any year."""
    got = q("""SELECT substr(breakdown, 10) AS cid, max(value) AS v FROM series WHERE indicator_id = 'relac_claim'
               AND breakdown LIKE 'conflict=%' GROUP BY 1""") if _has(q, "SELECT 1 FROM series LIMIT 1") else []
    return {r["cid"]: int(r["v"] or 0) for r in got}


def share_by_year(q: Q) -> list[dict]:
    """For each year 1975-2015: armed conflicts in RELAC, how many were over religious claims, how many
    between sides of different religions."""
    got = q("""SELECT year(period_start) AS y, indicator_id AS i, count(*) AS n, sum(value) AS k FROM series
               WHERE indicator_id IN ('relac_claim', 'relac_identity') AND breakdown LIKE 'conflict=%'
               GROUP BY 1, 2 ORDER BY 1""")
    by: dict[int, dict] = {}
    for r in got:
        d = by.setdefault(int(r["y"]), {"year": int(r["y"]), "conflicts": 0, "claims": 0, "identity": 0})
        d["conflicts"] = max(d["conflicts"], int(r["n"]))
        d["claims" if r["i"] == "relac_claim" else "identity"] = int(r["k"] or 0)
    return [by[y] for y in sorted(by)]
