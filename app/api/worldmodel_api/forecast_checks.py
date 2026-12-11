"""Checks on the app's forecasts before they are kept, and corrections learned from their own record.

The lessons come from the forecasting-bot contests (Metaculus FutureEval, 2024-2026): the best bots'
makers said their biggest losses came from bugs (a units slip cost one bot about 80 points on a single
question), capping chances away from 0 and 100% was what most set the winners apart, and a correction
learned from a forecaster's own record (Platt scaling) made bot chances better calibrated.

Guard checks (Settings > Forecasts > Guard checks)
    Before a forecast is kept in the running record it is checked. One that fails is held, not kept,
    with the reason, and shown on Predictions > Look back under "Held, not logged":
        not a number       the forecast is missing, infinite or not a number
        chance out of 0-1  a chance below 0% or above 100%
        outside own range  the forecast lies outside its own 80% range
        units              a level figure (population, GDP, a price) 10 times or more away from its latest
                           figure: almost always a units slip, not a forecast
        stale figures      made from figures older than this kind of forecast allows (a monthly figure from
                           a figure 4 months old, a fire count a week old ...)
        due before made    the date it is about is not after the figures it was made from

Cap
    Chances are kept between 2% and 98% (CAP), unless the kind of forecast has a correction learned from
    its record (below), which can move them to 1% and 99%. The raw chance is kept beside it ("raw").

Correction (Settings > Forecasts > Correct chances from their record)
    For each kind of forecast that gives chances (recession odds, coup, aftershocks, central banks,
    CrisisWatch, big quakes ...), a straight line on the log-odds, chance' = 1 / (1 + exp(-(a + b x
    log-odds(chance)))), is fitted to the back-test's older half and tried on its newer half. It is
    only used when it made the newer half's Brier score better; then it is fitted again on all of it
    for the forecasts from then on. b below 1 means the raw chances were too sure (pulled in), above 1
    not sure enough (pushed out); a moves them all up or down. Kept in <data>/forecasts/recal.json.

Calibration bins
    "When it said 30%, it happened ..." : the chances put in ten bins (0-10%, 10-20% ...), each with
    the average chance said, the share that happened and how many.

Causes of misses (Look back's "Biggest misses")
    A wrong call is tagged with its likely cause: units (said 10 times or more away from what came, on a
    level figure), stale figures (made from figures older than this kind of forecast allows), or
    surprise (the world did something the figures did not show). Your own tag on a call wins.
"""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timezone

from worldmodel_contract import local

CAP = (0.02, 0.98)          # chances kept inside this before any correction is learned
CAP_CORRECTED = (0.01, 0.99)
UNITS_RATIO = 10.0          # a level figure this many times away from its latest is held as a likely units slip
LEVEL_FAMILIES = {"price"}  # families whose figures are always levels (stat ones are levels when kept on a log scale)
# how old the figures a forecast is made from may be, in days, by kind (others are not checked)
STALE_DAYS = {"disease": 60, "weekly": 60, "fighting": 125, "monthly": 150, "market": 14, "storage": 21, "fires": 4,
              "port": 35, "crop": 35, "price": 150, "recession": 270, "policy": 120, "quake": 70, "crisis": 100}
RECAL_FILE = "recal.json"
RECAL_MIN = 60              # back-test chances the older half needs before a correction is tried
CAUSES = {"units": "Units slip", "stale": "Stale figures", "surprise": "Surprise", "bug": "Bug", "data": "Data revised",
          "other": "Other"}


# ----------------------------------------------------------------------------- guard checks
def _day(s) -> date | None:
    s = str(s or "")
    try:
        if len(s) == 7:
            return date(int(s[:4]), int(s[5:7]), 1)
        if len(s) >= 10:
            return date.fromisoformat(s[:10])
        if len(s) == 4 and s.isdigit():
            return date(int(s), 12, 31)
    except ValueError:
        return None
    return None


def _ref(r: dict) -> float | None:
    b = r.get("base") or {}
    for k in ("naive", "last", "prev"):
        v = b.get(k)
        if isinstance(v, (int, float)) and math.isfinite(v):
            return float(v)
    return None


def check(r: dict, odds: bool, today: date | None = None) -> str | None:
    """Why a forecast row should be held instead of kept, or None when it looks sound."""
    f = r.get("f")
    if not isinstance(f, (int, float)) or not math.isfinite(f):
        return "Not a number: the forecast came out empty or infinite"
    if odds:
        if f < 0 or f > 1:
            return f"Chance out of range: {f:.3g} is not between 0 and 1"
    else:
        lo, hi = r.get("lo"), r.get("hi")
        if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and not (lo - 1e-9 <= f <= hi + 1e-9):
            return f"Outside its own range: {f:.4g} is not within {lo:.4g} to {hi:.4g}"
        ref = _ref(r)
        level = r["family"] in LEVEL_FAMILIES or (r["family"] == "stat" and (r.get("scale") or 1.0) != 1.0)
        if level and ref and f and (f > 0) == (ref > 0):
            ratio = max(abs(f / ref), abs(ref / f))
            if ratio >= UNITS_RATIO:
                return f"Units: {f:.4g} is {ratio:.0f} times the latest figure ({ref:.4g}), most likely a units slip"
    o, t = _day(r.get("o")), _day(r.get("t"))
    if o and t and r["family"] not in ("nowcast",) and t <= o and len(str(r.get("t"))) == len(str(r.get("o"))):
        return f"Due before made: it is about {r.get('t')} but made from figures to {r.get('o')}"
    days = STALE_DAYS.get(r["family"])
    if days and o:
        age = ((today or date.today()) - o).days
        if age > days:
            return f"Stale figures: made from figures {age} days old (this kind allows {days})"
    return None


def screen(rows: list[dict], odds_families: set[str], on: bool = True, today: date | None = None,
           recal: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Rows to keep (chances capped and, where learned, corrected) and rows held (each with its reason).
    `on` switches the checks; the 2-98% cap always applies; pass recal={} to leave chances uncorrected."""
    keep, held = [], []
    recal = load_recal() if recal is None else recal
    for r in rows:
        odds = r["family"] in odds_families
        why = check(r, odds, today) if on else None
        if why:
            held.append(dict(r, reason=why))
            continue
        if odds and isinstance(r.get("f"), (int, float)) and math.isfinite(r["f"]):
            r = dict(r, base=dict(r.get("base") or {}))
            raw = float(r["f"])
            fix = (recal or {}).get(r["family"])
            if fix and fix.get("use"):
                lo, hi = CAP_CORRECTED
                new = min(hi, max(lo, apply_recal(fix, raw)))
            else:
                lo, hi = CAP
                new = min(hi, max(lo, raw))
            if abs(new - raw) > 1e-9:
                r["base"]["raw"] = raw
                r["f"] = new
        keep.append(r)
    return keep, held


# ----------------------------------------------------------------------------- correction from the record
def _logit(p: float) -> float:
    p = min(1 - 1e-4, max(1e-4, p))
    return math.log(p / (1 - p))


def _sig(x: float) -> float:
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, x))))


def fit_platt(pairs: list[dict]) -> dict | None:
    """a and b of chance' = sigmoid(a + b logit(chance)) that best fit what happened (Newton steps on the log loss,
    halved until the loss falls, so very sure raw chances cannot throw the fit off)."""
    xs = [_logit(p["p"]) for p in pairs]
    ys = [1.0 if p["a"] else 0.0 for p in pairs]
    if len(xs) < 10 or not any(ys) or all(ys):
        return None

    def loss(a: float, b: float) -> float:
        t = 0.0
        for x, y in zip(xs, ys):
            q = min(1 - 1e-12, max(1e-12, _sig(a + b * x)))
            t -= y * math.log(q) + (1 - y) * math.log(1 - q)
        return t

    a, b = 0.0, 1.0
    now = loss(a, b)
    for _ in range(100):
        ga = gb = haa = hab = hbb = 0.0
        for x, y in zip(xs, ys):
            p = _sig(a + b * x)
            d, w = p - y, max(p * (1 - p), 1e-9)
            ga += d
            gb += d * x
            haa += w
            hab += w * x
            hbb += w * x * x
        haa += 1e-6
        hbb += 1e-6
        det = haa * hbb - hab * hab
        if abs(det) < 1e-12:
            break
        da, db = (hbb * ga - hab * gb) / det, (haa * gb - hab * ga) / det
        step = 1.0
        while step > 1e-6:
            na, nb = a - step * da, b - step * db
            nl = loss(na, nb)
            if nl < now:
                break
            step /= 2
        else:
            break
        moved = abs(na - a) + abs(nb - b)
        a, b, now = na, nb, nl
        if moved < 1e-7:
            break
    b = max(0.2, min(3.0, b))  # never turn the chances round or blow them up
    return {"a": round(a, 4), "b": round(b, 4)}


def apply_recal(fix: dict, p: float) -> float:
    return _sig(fix["a"] + fix["b"] * _logit(p))


def brier(pairs: list[dict], fn=lambda p: p) -> float | None:
    if not pairs:
        return None
    return sum((fn(p["p"]) - (1.0 if p["a"] else 0.0)) ** 2 for p in pairs) / len(pairs)


def bins(pairs: list[dict], fn=lambda p: p, k: int = 10) -> list[dict]:
    """"When it said X%, it happened Y%": chances in k bins, each {lo, hi, said, happened, n}."""
    out = []
    for i in range(k):
        lo, hi = i / k, (i + 1) / k
        sel = [p for p in pairs if lo <= fn(p["p"]) < hi or (i == k - 1 and fn(p["p"]) == 1.0)]
        if sel:
            out.append({"lo": lo, "hi": hi, "n": len(sel), "said": round(sum(fn(p["p"]) for p in sel) / len(sel), 4),
                        "happened": round(sum(1 for p in sel if p["a"]) / len(sel), 4)})
    return out


def learn(pairs: list[dict]) -> dict:
    """The correction for one kind of forecast, from its back-test chances {p, a (0/1), o}: fitted on the older
    half, tried on the newer, used only if the newer half's Brier score got better; then fitted on all of it."""
    ps = [p for p in pairs if isinstance(p.get("p"), (int, float)) and p.get("a") is not None]
    origins = sorted({str(p.get("o")) for p in ps})
    cut = origins[len(origins) // 2] if len(origins) >= 2 else None
    old = [p for p in ps if cut is not None and str(p.get("o")) < cut]
    new = [p for p in ps if cut is not None and str(p.get("o")) >= cut]
    out = {"n": len(ps), "cut": cut, "use": False, "bins_raw": bins(ps)}
    if len(old) < RECAL_MIN or len(new) < 20:
        out["why"] = f"Too few back-test chances to learn from ({len(old)} older, {len(new)} newer; needs {RECAL_MIN} older)"
        return out
    fit_old = fit_platt(old)
    if not fit_old:
        out["why"] = "Nothing to learn: every older chance came out the same way"
        return out
    raw_new, cal_new = brier(new), brier(new, lambda p: apply_recal(fit_old, p))
    out.update(brier_raw_newer=round(raw_new, 5), brier_corrected_newer=round(cal_new, 5),
               bins_newer_raw=bins(new), bins_newer_corrected=bins(new, lambda p: apply_recal(fit_old, p)))
    if cal_new < raw_new - 1e-4:
        fit = fit_platt(ps) or fit_old
        out.update(use=True, **fit,
                   why=(f"Correction kept: on the newer half it took the Brier score from {raw_new:.3f} to {cal_new:.3f}. "
                        + ("The raw chances were too sure, so they are pulled in." if fit["b"] < 0.95 else
                           "The raw chances were not sure enough, so they are pushed out." if fit["b"] > 1.05 else
                           "The raw chances were a little too high or low all round.")))
    else:
        out["why"] = (f"No correction: learned on the older half it did not help the newer half "
                      f"(Brier {raw_new:.3f} raw, {cal_new:.3f} corrected), so the raw chances are used, kept within 2-98%")
    return out


def _file():
    return local.home() / "forecasts" / RECAL_FILE


def load_recal() -> dict:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_recal(family: str, got: dict) -> None:
    d = load_recal()
    d[family] = {k: got[k] for k in ("use", "a", "b", "n", "why") if k in got}
    d[family]["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    p = _file()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
        tmp.replace(p)
    except OSError:
        pass


# ----------------------------------------------------------------------------- causes of misses
def cause_of(c: dict) -> str | None:
    """The likely cause of a wrong call (Look back's Biggest misses): units, stale or surprise."""
    if c.get("result") != "wrong":
        return None
    a, v = c.get("actual"), c.get("value")
    if c.get("kind") == "number" and isinstance(a, (int, float)) and isinstance(v, (int, float)) and a and v and (a > 0) == (v > 0):
        level = c.get("family") in LEVEL_FAMILIES or (c.get("family") == "stat" and c.get("rel_is_share"))
        if level and max(abs(a / v), abs(v / a)) >= UNITS_RATIO:
            return "units"
    days = STALE_DAYS.get(c.get("family") or "")
    o, made = _day(c.get("origin")), _day(c.get("made"))
    if days and o and made and (made - o).days > days:
        return "stale"
    return "surprise"
