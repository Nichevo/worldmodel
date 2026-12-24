"""New Zealand nowcasts: this month's figures before Stats NZ publishes them, from what can already be seen.

- Visitors: overseas visitor arrivals each month (Stats NZ, nz_visitor_arrivals_m) from the international
  flights landing in New Zealand that the app counts every day (flightlists.py: OpenSky's flights, each with
  the airport it left and the one it landed at). With a year of flights saved, the month is last year's
  arrivals scaled by how many more (or fewer) international flights landed than in the same month last year;
  with less, arrivals per flight over the last three months times this month's flights.
- Trade: goods leaving (exports) and arriving (imports) by sea each month, by value (Stats NZ's monthly
  trade by port, port_goods) from the tonnes handled at New Zealand's ports each week (IMF PortWatch,
  traffic_weekly). The change on the same month last year is fitted on the change in port tonnes, month by
  month since 2019, using only the months known at the time.

Each is checked against the simple guess (same month last year, grown by how much the last three published
months grew on the year before) in a back-test over the last three years, and saved to the running record
as family "nzcast" so it is scored as the figures come in.
"""

from __future__ import annotations

import calendar
import json
import logging
import math
import statistics
from collections import defaultdict
from datetime import date, timedelta
from typing import Callable

from worldmodel_contract import local

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]
MEASURES = {
    "nz_visitors": {"label": "Overseas visitor arrivals to New Zealand", "unit": "arrivals", "decimals": 0,
                    "indicator": "nz_visitor_arrivals_m", "driver": "international flights landing"},
    "nz_exports_sea": {"label": "New Zealand goods exports by sea", "unit": "NZ$", "decimals": 0, "direction": "out",
                       "driver": "tonnes through NZ ports"},
    "nz_imports_sea": {"label": "New Zealand goods imports by sea", "unit": "NZ$", "decimals": 0, "direction": "in",
                       "driver": "tonnes through NZ ports"},
}
BACK_MONTHS = 36
MIN_FIT = 12            # months of history the trade fit needs
MIN_COVER = 0.9         # share of a month's days with flights counted, to treat the month as whole
PART_COVER = 0.33       # least share of the current month counted to nowcast it at all
Z80 = 1.2816
LANDINGS_FILE = "nz_intl_landings.json"


def ym(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def add_months(d: date, n: int) -> date:
    k = d.year * 12 + d.month - 1 + n
    return date(k // 12, k % 12 + 1, 1)


def days_in(d: date) -> int:
    return calendar.monthrange(d.year, d.month)[1]


# ----------------------------------------------------------------------------- figures
def published(q: Q, measure: str) -> dict[date, float]:
    """The official monthly figure, by first day of the month."""
    m = MEASURES[measure]
    try:
        if "indicator" in m:
            got = q("""SELECT period_start AS d, value AS v FROM series WHERE indicator_id = ? AND entity_id = 'NZL'
                       AND freq = 'M' AND breakdown = '' AND variant = 'central' AND value IS NOT NULL""", [m["indicator"]])
        else:
            got = q("""SELECT period AS d, sum(value) AS v FROM port_goods
                       WHERE entity_id = 'NZL' AND freq = 'M' AND direction = ? AND kind = 'sea' AND coalesce(partner_id, '') = ''
                         AND value IS NOT NULL GROUP BY 1""", [m["direction"]])
    except Exception:  # noqa: BLE001 - warehouses without the table
        return {}
    return {_first(r["d"]): float(r["v"]) for r in got if r["v"] is not None and r["v"] > 0}


def _first(v) -> date:
    d = v if isinstance(v, date) else date.fromisoformat(str(v)[:10])
    return date(d.year, d.month, 1)


def port_tonnes(q: Q) -> dict[date, tuple[float, int]]:
    """Mean tonnes a week through New Zealand's ports, by month of the week's start, with how many weeks."""
    try:
        got = q("""SELECT week AS w, sum(coalesce(tonnes, 0)) AS t FROM traffic_weekly
                   WHERE place_kind = 'port' AND entity_id = 'NZL' GROUP BY 1""", [])
    except Exception:  # noqa: BLE001
        return {}
    by: dict[date, list[float]] = defaultdict(list)
    for r in got:
        if r["t"]:
            by[_first(r["w"])].append(float(r["t"]))
    return {d: (sum(v) / len(v), len(v)) for d, v in by.items()}


def _landings_path():
    p = local.home() / "forecasts"
    p.mkdir(parents=True, exist_ok=True)
    return p / LANDINGS_FILE


def count_intl_landings(rows: list[list], country_of: Callable[[str], str | None], home: str = "NZ") -> int:
    """Flights in a day's list that landed in the home country from an airport abroad."""
    n = 0
    for r in rows:
        if len(r) < 4 or not r[2] or not r[3]:
            continue
        a, b = country_of(str(r[2]).upper()), country_of(str(r[3]).upper())
        if b == home and a and a != home:
            n += 1
    return n


def landings(q: Q) -> dict[str, int]:
    """International flights landing in New Zealand per UTC day, from the saved daily flight lists (each
    day counted once and kept)."""
    from worldmodel_api import flightlists

    path = _landings_path()
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    todo = [d for d in flightlists.days_saved() if d not in kept or (d in kept.get("_partial", []))]
    if todo:
        aps = flightlists._airports(q)
        iso2 = {}

        def country_of(code: str) -> str | None:
            c = (aps.get(code) or {}).get("country")
            if c is None:
                return None
            if c not in iso2:
                iso2[c] = "NZ" if str(c).upper() in ("NZ", "NZL", "NEW ZEALAND") else str(c).upper()
            return iso2[c]
        partial = []
        for d in todo:
            rows = flightlists.load_day(d)
            if rows is None:
                continue
            kept[d] = count_intl_landings(rows, country_of)
            if not flightlists.has_long(d):
                partial.append(d)  # long flights still to be added: count again later
        kept["_partial"] = partial
        tmp = local.spare(path)
        tmp.write_text(json.dumps(kept), encoding="utf-8")
        local.swap(tmp, path)
    return {k: v for k, v in kept.items() if not k.startswith("_")}


def landings_monthly(days: dict[str, int]) -> dict[date, tuple[float, float]]:
    """(flights scaled to the whole month, share of the month's days counted) by month."""
    by: dict[date, list[int]] = defaultdict(list)
    for d, n in days.items():
        by[_first(d)].append(n)
    return {m: (sum(v) * days_in(m) / len(v), len(v) / days_in(m)) for m, v in by.items()}


# ----------------------------------------------------------------------------- the simple guess
def seasonal_guess(a: dict[date, float], m: date, last: date) -> float | None:
    """Same month last year, grown by how much the last three published months (to `last`) grew on a year before."""
    prev = a.get(add_months(m, -12))
    if prev is None:
        return None
    now = [a.get(add_months(last, -k)) for k in range(3)]
    then = [a.get(add_months(last, -12 - k)) for k in range(3)]
    if any(x is None for x in now + then) or sum(then) <= 0:
        return prev
    return prev * sum(now) / sum(then)


# ----------------------------------------------------------------------------- models
def visitors_call(a: dict[date, float], fl: dict[date, tuple[float, float]], m: date, last: date) -> tuple[float, str] | None:
    """The visitor nowcast for month m knowing arrivals to `last`, and which way it was made."""
    cur = fl.get(m)
    if not cur or cur[1] < PART_COVER:
        return None
    ly, fly = a.get(add_months(m, -12)), fl.get(add_months(m, -12))
    if ly and fly and fly[1] >= MIN_COVER and fly[0] > 0:
        return ly * cur[0] / fly[0], "same month last year x flights now / then"
    ratios = []
    k = last
    while len(ratios) < 3 and k >= add_months(last, -12):
        f = fl.get(k)
        if f and f[1] >= MIN_COVER and a.get(k) and f[0] > 0:
            ratios.append(a[k] / f[0])
        k = add_months(k, -1)
    if len(ratios) >= 3:
        return cur[0] * statistics.median(ratios), "arrivals per flight (last 3 months) x flights now"
    return None


def trade_fit(v: dict[date, float], t: dict[date, tuple[float, int]], upto: date) -> tuple[float, float, float, int] | None:
    """OLS of log(value / a year before) on log(port tonnes / a year before), months to `upto`: (a, b, sd, n)."""
    xs, ys = [], []
    for m, val in v.items():
        if m > upto:
            continue
        p, tm, tp = v.get(add_months(m, -12)), t.get(m), t.get(add_months(m, -12))
        if p and tm and tp and tm[1] >= 3 and tp[1] >= 3 and tm[0] > 0 and tp[0] > 0:
            xs.append(math.log(tm[0] / tp[0]))
            ys.append(math.log(val / p))
    n = len(xs)
    if n < MIN_FIT:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx > 1e-12 else 0.0
    b = max(0.0, min(2.0, b))
    a0 = my - b * mx
    sd = math.sqrt(sum((y - a0 - b * x) ** 2 for x, y in zip(xs, ys)) / max(1, n - 2))
    return a0, b, sd, n


def trade_call(v: dict[date, float], t: dict[date, tuple[float, int]], m: date, last: date) -> tuple[float, str] | None:
    tm, tp, p = t.get(m), t.get(add_months(m, -12)), v.get(add_months(m, -12))
    if not (tm and tp and p) or tm[1] < 2 or tp[1] < 3:
        return None
    fit = trade_fit(v, t, last)
    if not fit:
        return None
    a0, b, _sd, n = fit
    return p * math.exp(a0 + b * math.log(tm[0] / tp[0])), f"same month last year x port tonnes change (fitted on {n} months)"


def _call(measure: str, a, driver, m: date, last: date):
    return visitors_call(a, driver, m, last) if measure == "nz_visitors" else trade_call(a, driver, m, last)


def _driver(q: Q, measure: str):
    if measure == "nz_visitors":
        try:
            return landings_monthly(landings(q))
        except Exception as exc:  # noqa: BLE001 - no flight lists saved
            log.info("nz nowcast: no flight counts (%s)", exc)
            return {}
    return port_tonnes(q)


# ----------------------------------------------------------------------------- back-test
def pairs_for(measure: str, a: dict[date, float], driver, months: int = BACK_MONTHS) -> list[dict]:
    """Each month of the last `months` made again from the past at 1 and 2 months behind the figures."""
    if not a:
        return []
    end = max(a)
    out = []
    for k in range(months):
        m = add_months(end, -k)
        if m not in a:
            continue
        for h in (1, 2):
            last = add_months(m, -h)
            got = _call(measure, {d: x for d, x in a.items() if d <= last}, driver, m, last)
            guess = seasonal_guess({d: x for d, x in a.items() if d <= last}, m, last)
            if got is None or guess is None:
                continue
            out.append({"e": "NZL", "h": h, "o": ym(last), "t": ym(m), "f": got[0], "a": a[m], "scale": guess,
                        "base": {"usual": guess}, "how": got[1]})
    return out


def spread(pairs: list[dict]) -> float:
    """The typical miss in log terms (for the 80% range); 10% until there are six to go on."""
    logs = [math.log(p["a"] / p["f"]) for p in pairs if p["f"] > 0 and p["a"] > 0]
    if len(logs) < 6:
        return 0.10
    return math.sqrt(sum(x * x for x in logs) / len(logs))


def with_range(pairs: list[dict]) -> list[dict]:
    sd = spread(pairs)
    for p in pairs:
        p["lo"], p["hi"] = p["f"] * math.exp(-Z80 * sd), p["f"] * math.exp(Z80 * sd)
    return pairs


def backtest(q: Q, names: dict[str, str], table: Callable) -> dict | None:
    out = {}
    for measure in MEASURES:
        a = published(q, measure)
        ps = with_range(pairs_for(measure, a, _driver(q, measure)))
        if ps:
            out[measure] = {"label": MEASURES[measure]["label"], "unit": MEASURES[measure]["unit"],
                            **table(ps, (1, 2), ("usual",), names)}
    return out or None


# ----------------------------------------------------------------------------- now
def now_rows(q: Q, today: date | None = None) -> list[dict]:
    """This month's and any unpublished past months' nowcasts, for the running record."""
    today = today or date.today()
    rows = []
    for measure, about in MEASURES.items():
        a = published(q, measure)
        if not a:
            continue
        driver = _driver(q, measure)
        last = max(a)
        sd = spread(pairs_for(measure, a, driver, 24))
        m = add_months(last, 1)
        while m <= date(today.year, today.month, 1):
            got = _call(measure, a, driver, m, last)
            guess = seasonal_guess(a, m, last)
            if got and guess:
                f, how = got
                ly = a.get(add_months(m, -12))
                why = [f"{how}", f"Latest published: {ym(last)} ({a[last]:,.0f} {about['unit']})"]
                if ly:
                    why.append(f"Same month last year: {ly:,.0f}; this nowcast is {100 * (f / ly - 1):+.1f}% on it")
                d = driver.get(m)
                if d is not None:
                    why.append(f"{about['driver'].capitalize()}: {d[0]:,.0f}" + (f" ({round(100 * d[1])}% of the month counted)"
                               if measure == "nz_visitors" else f" a week ({d[1]} weeks)"))
                rows.append({"family": "nzcast", "measure": measure, "e": "NZL", "h": (m.year - last.year) * 12 + m.month - last.month,
                             "o": ym(last), "t": ym(m), "f": round(f, 1), "lo": round(f * math.exp(-Z80 * sd), 1),
                             "hi": round(f * math.exp(Z80 * sd), 1), "scale": guess, "base": {"usual": round(guess, 1)},
                             "why": why})
            m = add_months(m, 1)
    return rows


def actuals(q: Q, measure: str) -> dict:
    return {("NZL", ym(d)): v for d, v in published(q, measure).items()}


def overview(q: Q, months: int = 36, today: date | None = None) -> dict:
    """For Forecasts > NZ visitors and trade: each measure's last months, the nowcasts, and how the method did in its back-test."""
    from worldmodel_api import forecast_scores as FS

    today = today or date.today()
    out = []
    for measure, about in MEASURES.items():
        a = published(q, measure)
        driver = _driver(q, measure) if a else {}
        ps = with_range(pairs_for(measure, a, driver)) if a else []
        now = [r for r in now_rows(q, today) if r["measure"] == measure] if a else []
        score = FS.summarise([p for p in ps if p["h"] == 1], ("usual",)) if ps else {"n": 0}
        last = max(a) if a else None
        start = add_months(last, -months + 1) if last else None
        out.append({"measure": measure, **about, "last": ym(last) if last else None,
                    "actual": [[ym(d), v] for d, v in sorted(a.items()) if start and d >= start],
                    "driver": [[ym(d), round(v[0], 1), round(v[1], 2)] for d, v in sorted(driver.items()) if start and d >= start],
                    "backtest": [{k: p[k] for k in ("h", "o", "t", "f", "a", "lo", "hi", "how")} | {"usual": p["base"]["usual"]}
                                 for p in ps if p["h"] == 1],
                    "now": now, "score": {k: score.get(k) for k in ("n", "rel", "skill", "cover", "best_base")} |
                    {"usual_rel": ((score.get("base") or {}).get("usual") or {}).get("rel")},
                    "missing": None if a else ("Monthly visitor arrivals come from Stats NZ (needs STATSNZ_API_KEY, or a table saved "
                                               "by hand into var\\manual\\statsnz)" if measure == "nz_visitors" else
                                               "Monthly trade by port comes with the statsnz_port_trade source (refresh.bat)")})
    return {"measures": out}
