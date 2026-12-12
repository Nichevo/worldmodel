"""Two more kinds of trouble ahead, made like the fighting-starts forecast (a logistic model on each
country's own past and the pressures of What comes before fighting, refitted every six months in the
back-test on what was known then):

    protest_wave   the chance of a protest wave within the next 3 months: a month with at least twice
                   the protests and riots of the country's usual month (the median of the 12 before),
                   and at least 10 more. From ACLED's events. Inputs: protests this month against usual,
                   the last 3 months' trend, inflation and currency, staple food and fuel prices,
                   recession, an election, a coup here or next door.
    currency_crash the chance the currency loses a quarter or more of its value against the US dollar
                   at some point in the next 12 months (Frankel and Rose's line, 25%). From the monthly
                   exchange rates. Inputs: the fall over the last 12 months, consumer price rises,
                   inflation and currency pressure, export price crash, recession, fuel prices and a
                   crash in the 5 years before.

Each is only saved as a forecast when its back-test beats the plain base rate (a lower Brier score);
`gate()` says which, and the Forecast scores page shows the test either way.
"""

from __future__ import annotations

import logging
import math
import statistics
from collections.abc import Callable

from worldmodel_api import econ_forecasts as EF

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]

FAMILIES = ("protest_wave", "currency_crash")
HORIZONS = {"protest_wave": (3,), "currency_crash": (12,)}
HORIZON_UNIT = {"protest_wave": "months", "currency_crash": "months"}
LABELS = {"protest_wave": "Protest wave within 3 months (chance)", "currency_crash": "Currency loses 25% within 12 months (chance)"}
TEST_MONTHS = 48
SHOW = 0.02
WAVE_X, WAVE_PLUS = 2.0, 10.0
CRASH = 0.25

WAVE_ABOUT = [("now", "Protests this month against usual (log ratio)"), ("trend", "Last 3 months against usual (log ratio)"),
              ("level", "Protests this month (log)"), ("inflation_fx", "Inflation and currency (score)"),
              ("staple_prices", "Staple food prices (score)"), ("fuel", "Fuel prices (score)"), ("recession", "Recession (score)"),
              ("elections", "Election now or just before (score)"), ("coups", "Coup here or next door (score)")]
CRASH_ABOUT = [("fall12", "Currency's fall over the last 12 months (log)"), ("cpi", "Consumer prices on a year before (log)"),
               ("inflation_fx", "Inflation and currency (score)"), ("export_prices", "Export price crash (score)"),
               ("recession", "Recession (score)"), ("fuel", "Fuel prices (score)"), ("past", "A crash in the 5 years before")]
_gate: dict[str, tuple[object, dict]] = {}


def _pn(q: Q):
    from worldmodel_api import event_models as EM
    from worldmodel_contract import local
    if not local.load_settings().get("pressures_on", True):
        return None
    pn = EM._panel(q)
    return pn if pn and pn.get("score") is not None else None


def _p(pn: dict, pid: str, e: str, k: int) -> float:
    return max(0.0, float(pn["score"].get(pid, {}).get(e, {}).get(k) or 0.0))


# ----------------------------------------------------------------------------- protest wave
def _usual(s: dict[int, float], k: int) -> float | None:
    got = [s.get(j, 0.0) for j in range(k - 11, k + 1)]
    return statistics.median(got) if len(got) == 12 else None


def wave_rows(pn: dict, lo: int, hi: int, with_outcome: bool = True) -> list[tuple[str, int, list[float], int | None]]:
    """(country, month, inputs, a wave within 3 months) for countries with ACLED months, from their 13th month."""
    out = []
    last = pn["last"]
    for e, s in pn["unrest"].items():
        if not s:
            continue
        start = min(s) + 12
        for k in range(max(lo, start), min(hi, last) + 1):
            u = _usual(s, k - 1)
            if u is None:
                continue
            now = s.get(k, 0.0)
            tr = sum(s.get(j, 0.0) for j in (k - 2, k - 1, k)) / 3
            x = [math.log((now + 1) / (u + 1)), math.log((tr + 1) / (u + 1)), math.log1p(now),
                 _p(pn, "inflation_fx", e, k), _p(pn, "staple_prices", e, k), _p(pn, "fuel", e, k), _p(pn, "recession", e, k),
                 _p(pn, "elections", e, k), _p(pn, "coups", e, k)]
            y = None
            if k + 3 <= last:
                u0 = _usual(s, k)
                y = int(any(s.get(j, 0.0) >= max(WAVE_X * u0, u0 + WAVE_PLUS) for j in (k + 1, k + 2, k + 3)))
            if with_outcome and y is None:
                continue
            out.append((e, k, x, y))
    return out


# ----------------------------------------------------------------------------- currency crash
def _fx(q: Q) -> tuple[dict[str, dict[int, float]], dict[str, dict[int, float]]]:
    from worldmodel_api import pressures as PR
    return PR.monthly(q, "m_fx_usd"), PR.monthly(q, "m_cpi_yoy")


def _crashed(s: dict[int, float], k: int) -> bool | None:
    """Did the currency lose 25% of its value (local per dollar up a third) at some point in k+1..k+12?"""
    v = s.get(k)
    fut = [s.get(j) for j in range(k + 1, k + 13)]
    if not v or any(f is None for f in fut):
        return None
    return any(v / f <= 1 - CRASH for f in fut if f)


def crash_rows(pn: dict, fx: dict, cpi: dict, lo: int, hi: int, with_outcome: bool = True):
    out = []
    for e, s in fx.items():
        if len(s) < 36:
            continue
        crashes = []
        for k in range(max(lo, min(s) + 12), min(hi, max(s)) + 1):
            v, v12 = s.get(k), s.get(k - 12)
            if not v or not v12:
                continue
            c = cpi.get(e, {}).get(k)
            past = int(any(j < k - 12 and j >= k - 72 for j in crashes))
            x = [math.log(v / v12), math.copysign(math.log1p(abs(c)), c) if c is not None else 0.0,
                 _p(pn, "inflation_fx", e, k), _p(pn, "export_prices", e, k), _p(pn, "recession", e, k), _p(pn, "fuel", e, k), float(past)]
            got = _crashed(s, k)
            if got:
                crashes.append(k)
            y = None if got is None else int(got)
            if with_outcome and y is None:
                continue
            out.append((e, k, x, y))
    return out


# ----------------------------------------------------------------------------- shared
def _data(q: Q, family: str):
    pn = _pn(q)
    if pn is None:
        return None
    if family == "protest_wave":
        if not pn.get("unrest"):
            return None
        return {"pn": pn, "rows": lambda lo, hi, w=True: wave_rows(pn, lo, hi, w), "last": pn["last"], "h": 3}
    fx, cpi = _fx(q)
    if not fx:
        return None
    last = max((max(s) for s in fx.values() if s), default=None)
    if last is None:
        return None
    return {"pn": pn, "fx": fx, "cpi": cpi, "rows": lambda lo, hi, w=True: crash_rows(pn, fx, cpi, lo, hi, w), "last": last, "h": 12}


def _pairs(d: dict, months: int = TEST_MONTHS) -> list[dict]:
    from worldmodel_api.event_models import ym
    h, last = d["h"], d["last"] - d["h"]
    allrows = d["rows"](0, last)
    pairs = []
    for o in range(last - months + 1, last + 1, 6):
        m = EF.policy_fit([(x, y) for _e, k, x, y in allrows if k + h < o])
        if not m:
            continue
        for e, k, x, y in allrows:
            if o <= k < o + 6:
                pairs.append({"e": e, "h": h, "o": ym(k), "t": ym(k + h), "a": y, "base": m["base"], "p": EF.policy_p(m, x)})
    return pairs


def gate(q: Q, family: str) -> dict:
    """Does the back-test beat the base rate? {better, brier, brier_base, n}; kept per pressures panel."""
    d = _data(q, family)
    if d is None:
        return {"better": False, "n": 0, "note": "not enough figures"}
    hit = _gate.get(family)
    if hit is not None and hit[0] is d["pn"]:
        return hit[1]
    pairs = _pairs(d)
    if len(pairs) < 100:
        got = {"better": False, "n": len(pairs), "note": "too few months to test"}
    else:
        b = sum((p["p"] - p["a"]) ** 2 for p in pairs) / len(pairs)
        b0 = sum((p["base"] - p["a"]) ** 2 for p in pairs) / len(pairs)
        got = {"better": b < b0, "brier": round(b, 4), "brier_base": round(b0, 4), "n": len(pairs)}
    _gate[family] = (d["pn"], got)
    return got


def backtest(q: Q, family: str, names: dict[str, str], table: Callable) -> dict | None:
    d = _data(q, family)
    if d is None:
        return None
    pairs = _pairs(d)
    if not pairs:
        return None
    return {"label": LABELS[family], "unit": "chance", "months": TEST_MONTHS, "gate": gate(q, family),
            **table(pairs, HORIZONS[family], (), names, odds=True)}


def now_rows(q: Q) -> list[dict]:
    from worldmodel_api.event_models import ym
    out = []
    for family in FAMILIES:
        try:
            d = _data(q, family)
            if d is None or not gate(q, family).get("better"):
                continue
            h, last = d["h"], d["last"]
            m = EF.policy_fit([(x, y) for _e, _k, x, y in d["rows"](0, last - h)])
            if not m:
                continue
            about = WAVE_ABOUT if family == "protest_wave" else CRASH_ABOUT
            newest: dict[str, tuple[int, list[float]]] = {}
            for e, k, x, _y in d["rows"](last - 2, last, False):  # each country's own newest month, up to 2 behind
                if e not in newest or k > newest[e][0]:
                    newest[e] = (k, x)
            for e, (k, x) in newest.items():
                p = EF.policy_p(m, x)
                if p < SHOW:
                    continue
                shown = _shown(family, x)
                why = [f"{label}: {sh}" for (_k, label), sh in zip(about, shown)][:4] + \
                      [f"Base rate {100 * m['base']:.1f}% of country-months"]
                out.append({"family": family, "measure": "wave_3m" if family == "protest_wave" else "crash_12m", "e": e, "h": h,
                            "o": ym(k), "t": ym(k + h), "f": round(p, 4), "scale": 1.0, "base": {"rate": m["base"]}, "why": why,
                            "inputs": EF.policy_inputs(m, x, [(k_, label, sh) for (k_, label), sh in zip(about, shown)])})
        except Exception as exc:  # noqa: BLE001 - one model failing leaves the others
            log.warning("%s forecasts failed: %s", family, exc)
    return out


def _shown(family: str, x: list[float]) -> list[str]:
    if family == "protest_wave":
        return [f"{math.exp(x[0]):.1f}× usual", f"{math.exp(x[1]):.1f}× usual", f"{math.expm1(x[2]):,.0f} events",
                *(f"{v:.1f}" for v in x[3:])]
    return [f"{100 * (1 - math.exp(-x[0])):+.0f}% value lost" if x[0] > 0 else f"{100 * (math.exp(-x[0]) - 1):+.0f}% value gained",
            f"{math.copysign(math.expm1(abs(x[1])), x[1]):+.0f}%", *(f"{v:.1f}" for v in x[2:6]), "yes" if x[6] else "no"]


def actuals(q: Q, family: str, rs: list[dict]) -> dict:
    from worldmodel_api.event_models import mk
    d = _data(q, family)
    if d is None:
        return {}
    out = {}
    for r in rs:
        e, o, t = r["entity"], mk(r["origin"]), mk(r["target"])
        if family == "protest_wave":
            s = d["pn"]["unrest"].get(e, {})
            u0 = _usual(s, o)
            if u0 is None:
                continue
            hit = any(s.get(j, 0.0) >= max(WAVE_X * u0, u0 + WAVE_PLUS) for j in range(o + 1, t + 1))
            if hit:
                out[(e, r["target"])] = 1
            elif d["last"] >= t:
                out[(e, r["target"])] = 0
        else:
            s = d["fx"].get(e, {})
            v = s.get(o)
            seen = [s.get(j) for j in range(o + 1, t + 1) if s.get(j)]
            if v and any(v / f <= 1 - CRASH for f in seen):
                out[(e, r["target"])] = 1
            elif d["last"] >= t and len(seen) == t - o:
                out[(e, r["target"])] = 0
    return out


def about(family: str) -> dict:
    return {"label": LABELS[family], "unit": "chance"}
