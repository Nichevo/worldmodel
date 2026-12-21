"""What the app knows about one market symbol, for a market-watching app on the same PC.

GET /api/v1/marketmonitor/symbol/{symbol} takes a Yahoo Finance style symbol (NZDUSD=X, ^GSPC, GC=F,
BTC-USD, bank:RBNZ, data:NZ-CPI) and answers with:

    series         the main figure: latest value, change over a month and a year, and points
    related        the country's policy rate, bond yields, inflation, jobs, growth and currency index
    matters_to     for a commodity, the countries that sell most of it and how much of their exports it is
    forecast       for a daily series, the app's 30-day 80% range and how often such ranges held
    next_releases  the next official releases for the countries involved (release_calendar.yaml)

The symbols are matched in the contract (market_symbols.yaml); currency pairs are worked out from the
daily US dollar rates (fx_usd_d) of both currencies. Field names are kept stable for other apps.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_left
from collections.abc import Callable
from datetime import date, timedelta

from worldmodel_contract import catalogue

from worldmodel_api import econ_forecasts as ef
from worldmodel_api import economy
from worldmodel_api import markets as mk

Rows = Callable[..., list[dict]]
RANGE_DAYS = 30            # the forecast's horizon
RANGE_YEARS = ef.MARKET_RANGE_YEARS
HOLD_AIM = 0.8             # the share of ranges meant to hold
POINTS_DAYS = 366
POINTS_MOST = 400
RELEASES = 6
PAIR = re.compile(r"^([A-Z]{3})([A-Z]{3})?=X$")
FX_HOME = {"EUR": "eu", "USD": "USA"}   # the entity whose fx_usd_d stands for a shared currency


def _plain(symbol: str) -> str:
    """'currency:NZDUSD=X' -> 'NZDUSD=X'; case does not matter."""
    s = symbol.strip()
    if ":" in s and not s.startswith("^"):
        s = s.split(":", 1)[1]
    return s.upper()


def known() -> dict[str, dict]:
    return {k.upper(): v for k, v in (catalogue.market_symbols().get("symbols") or {}).items()}


def match(symbol: str) -> dict | None:
    """The symbol's entry: kind, label, entity, use, change, price, related_to; None if unknown.
    A currency pair comes back with kind currency and pair = (XXX, YYY): YYY per XXX."""
    s = _plain(symbol)
    got = known().get(s)
    if got:
        return {"symbol": s, "change": "pct", **got}
    m = PAIR.match(s)
    if m:
        base, quote = (m.group(1), m.group(2)) if m.group(2) else ("USD", m.group(1))
        return {"symbol": s, "kind": "currency", "label": f"{quote} per {base}", "pair": (base, quote),
                "change": "pct", "use": ["fx_usd_d"]}
    cat = catalogue.market_symbols()
    m = re.match(r"^([A-Z]{2})[-_ ]([A-Z]+)$", s)
    if m and m.group(1) in (cat.get("data_countries") or {}) and m.group(2) in (cat.get("data_figures") or {}):
        fig = cat["data_figures"][m.group(2)]
        ent = cat["data_countries"][m.group(1)]
        return {"symbol": s, "kind": "data", "entity": ent, "change": "pt", **fig, "label": f"{fig['label']} ({m.group(1)})"}
    return None


# --------------------------------------------------------------------------------- series
def _fx_entity(q: Rows, code: str, today: date) -> str | None:
    if code in FX_HOME:
        return FX_HOME[code]
    ids = [r["entity_id"] for r in catalogue.currencies() if r["currency"] == code and mk.currency_of(r["entity_id"], today) == code]
    if not ids:
        return None
    got = q("""SELECT entity_id AS e, count(*) AS n FROM series WHERE indicator_id = 'fx_usd_d'
               AND entity_id IN (SELECT unnest(?)) GROUP BY 1 ORDER BY n DESC""", [ids])
    return got[0]["e"] if got else None


def _pair_points(q: Rows, base: str, quote: str, today: date) -> tuple[list[tuple[date, float]], list[str], str | None]:
    """Daily YYY per XXX from both currencies' fx_usd_d (local currency per US dollar)."""
    ents = {c: (None if c == "USD" else _fx_entity(q, c, today)) for c in (base, quote)}
    if any(c != "USD" and not e for c, e in ents.items()):
        return [], [], None
    ids = [e for e in ents.values() if e]
    got = economy._points(q, ["fx_usd_d"], ids, today)
    per = {c: ({p["d"]: p["v"] for p in got.get(("fx_usd_d", e), [])} if e else None) for c, e in ents.items()}
    if any(v == {} for v in per.values()):
        return [], ids, None
    days = sorted(set.intersection(*[set(v) for v in per.values() if v is not None]))
    pts = []
    for d in days:
        b = per[base][d] if per[base] is not None else 1.0
        qv = per[quote][d] if per[quote] is not None else 1.0
        if b:
            pts.append((d, qv / b))
    src = next((p["src"] for e in ids for p in got.get(("fx_usd_d", e), [])[-1:]), None)
    return pts, [e for e in (ents[base], ents[quote]) if e and e != "USA"] or ["USA"], src


def _back(pts: list[tuple[date, float]], days: int) -> float | None:
    if not pts:
        return None
    want = pts[-1][0] - timedelta(days=days)
    for d, v in reversed(pts):
        if d <= want:
            return v
    return None


def _chg(kind: str, now: float, then: float | None) -> float | None:
    if then is None:
        return None
    if kind == "pct":
        return round(100 * (now / then - 1), 3) if then else None
    return round(now - then, 4)


def _thin(pts: list[tuple[date, float]], days: int, most: int) -> list[list]:
    if not pts:
        return []
    lo = pts[-1][0] - timedelta(days=days)
    got = [(d, v) for d, v in pts if d >= lo]
    step = max(1, math.ceil(len(got) / most))
    keep = got[::-1][::step][::-1]
    return [[d.isoformat(), round(v, 6)] for d, v in keep]


def _label(d: date, freq: str) -> str:
    return {"A": str(d.year), "Q": f"{d.year}-Q{(d.month - 1) // 3 + 1}", "M": d.strftime("%Y-%m")}.get(freq, d.isoformat())


# ------------------------------------------------------------------------------- forecast
def _at(pts: list[tuple[date, float]], d: date, slack: int = 4) -> float | None:
    i = bisect_left(pts, (d, -math.inf))
    if i < len(pts) and pts[i][0] <= d + timedelta(days=slack):
        return pts[i][1]
    return None


def _move(kind: str, a: float, b: float) -> float | None:
    if kind == "pt":
        return b - a
    return math.log(b / a) if a > 0 and b > 0 else None


def _apply(kind: str, v: float, m: float) -> float:
    return v + m if kind == "pt" else v * math.exp(m)


def _moves(pts: list[tuple[date, float]], since: date, until: date, kind: str) -> list[float]:
    out = []
    for d, v in pts:
        if d < since or d >= until:
            continue
        a = _at(pts, d + timedelta(days=RANGE_DAYS))
        m = _move(kind, v, a) if a is not None else None
        if m is not None:
            out.append(m)
    return out


def range_30d(pts: list[tuple[date, float]], kind: str, today: date) -> dict | None:
    """The app's market call: no change, with the 80% range of the last two years' 30-day moves, and
    how often that range held over the last year (each day's range from the two years before it)."""
    if len(pts) < 500 or pts[-1][0] < today - timedelta(days=10):
        return None
    d0, v0 = pts[-1]
    moves = _moves(pts, d0 - timedelta(days=365 * RANGE_YEARS), d0, kind)
    if len(moves) < 200:
        return None
    lo, hi = ef._q(moves, 0.1), ef._q(moves, 0.9)
    cut = d0 - timedelta(days=365 + RANGE_DAYS)
    train = _moves(pts, cut - timedelta(days=365 * RANGE_YEARS), cut, kind)
    hits = tried = 0
    if len(train) >= 200:
        tlo, thi = ef._q(train, 0.1), ef._q(train, 0.9)
        for d, v in pts:
            if d < cut:
                continue
            a = _at(pts, d + timedelta(days=RANGE_DAYS))
            if a is None:
                continue
            tried += 1
            hits += _apply(kind, v, tlo) <= a <= _apply(kind, v, thi)
    return {"kind": "range_30d", "made": d0.isoformat(), "target": (d0 + timedelta(days=RANGE_DAYS)).isoformat(),
            "central": round(v0, 6), "low": round(_apply(kind, v0, lo), 6), "high": round(_apply(kind, v0, hi), 6),
            "aim": HOLD_AIM, "hit_rate": round(hits / tried, 3) if tried else None, "tested": tried,
            "how": f"No change, with the range 8 in 10 of the last {RANGE_YEARS} years' {RANGE_DAYS}-day moves fell in; "
                   "hit_rate is how often such ranges held over the last year."}


# -------------------------------------------------------------------------------- related
def related(q: Rows, ents: list[str], today: date, skip: set[tuple[str, str]] = frozenset()) -> list[dict]:
    want = catalogue.market_symbols().get("related") or []
    inds = list(dict.fromkeys(i for r in want for i in r["use"]))
    got = economy._points(q, inds, ents, today)
    meta = economy._meta(q, inds)
    cutoff = today - timedelta(days=economy.RECENT_DAYS)
    out = []
    for e in ents:
        for r in want:
            ind = next((i for i in r["use"] if got.get((i, e)) and got[(i, e)][-1]["d"] >= cutoff), None)
            if not ind or (ind, e) in skip:
                continue
            p = got[(ind, e)][-1]
            m = meta.get(ind, {})
            out.append({"id": ind, "entity": e, "label": r["label"], "latest": p["v"], "period": p["p"],
                        "date": p["d"].isoformat(), "freq": p["f"], "unit": m.get("unit") or ""})
    return out


def releases(ents: list[str], today: date) -> list[dict]:
    out = []
    for r in catalogue.release_calendar():
        try:
            d = date.fromisoformat(str(r.get("date")))
        except ValueError:
            continue
        if d >= today and r.get("country") in ents:
            out.append({"date": d.isoformat(), "title": r.get("title"), "entity": r.get("country"),
                        "period": r.get("period"), "figure": r.get("indicator"), "estimated": bool(r.get("estimated"))})
    out.sort(key=lambda r: r["date"])
    return out[:RELEASES]


def matters_to(q: Rows, price: str, today: date) -> list[dict]:
    from worldmodel_api import econ_links
    try:
        got = econ_links.matters(q, price, today)
    except Exception:  # noqa: BLE001 - no trade figures in this build
        return []
    return [{"entity": r["entity_id"], "name": r.get("name"), "share_of_exports": r.get("of_own"),
             "share_of_gdp": r.get("of_gdp"), "share_of_world": r.get("share"), "year": got.get("year")}
            for r in (got or {}).get("rows", [])]


# ---------------------------------------------------------------------------------- answer
def symbol(q: Rows, sym: str, today: date | None = None, days: int = POINTS_DAYS) -> dict | None:
    today = today or date.today()
    m = match(sym)
    if not m:
        return None
    kind = m.get("change", "pct")
    names = economy._sources(q)
    series: list[dict] = []
    if m["kind"] == "currency":
        base, quote = m["pair"]
        pts, ents, src = _pair_points(q, base, quote, today)
        ind, ent, freq = "fx_usd_d", (ents[0] if ents else None), "D"
    else:
        ents = list(dict.fromkeys([m["entity"]] + (m.get("related_to") or [])))
        got = economy._points(q, m["use"], [m["entity"]], today)
        ind = next((i for i in m["use"] if got.get((i, m["entity"]))), None)
        raw = got.get((ind, m["entity"]), []) if ind else []
        pts = [(p["d"], p["v"]) for p in raw]
        ent, freq, src = m["entity"], (raw[-1]["f"] if raw else None), (raw[-1]["src"] if raw else None)
    if pts:
        d, v = pts[-1]
        series.append({"id": ind, "entity": ent, "label": m["label"], "freq": freq, "latest": round(v, 6),
                       "period": _label(d, freq or "D"), "date": d.isoformat(), "change_kind": kind,
                       "change_1m": _chg(kind, v, _back(pts, 28)), "change_1y": _chg(kind, v, _back(pts, 365)),
                       "stale": d < today - timedelta(days=120), "source": names.get(src, src),
                       "points": _thin(pts, days, POINTS_MOST)})
    rel_ents = [e for e in ents if e and e != "world"]
    skip = {(ind, ent)} if ind and ent else set()
    return {"symbol": m["symbol"], "kind": m["kind"], "label": m["label"], "matched": bool(series),
            "series": series,
            "related": related(q, rel_ents, today, skip) if rel_ents else [],
            "matters_to": matters_to(q, m["price"], today) if m.get("price") else [],
            "forecast": range_30d(pts, kind, today) if pts and freq == "D" else None,
            "next_releases": releases(rel_ents, today)}


def symbols() -> list[dict]:
    """Every symbol in market_symbols.yaml (currency pairs work without being listed)."""
    return [{"symbol": k, "kind": v.get("kind"), "label": v.get("label"), "entity": v.get("entity")}
            for k, v in (catalogue.market_symbols().get("symbols") or {}).items()]


# ----------------------------------------------------------------------------- daily file
BUNDLE = ("out", "marketmonitor.json")
BUNDLE_FORMAT = 1


def bundle_path():
    from worldmodel_contract import local
    return local.home().joinpath(*BUNDLE)


def bundle(q: Rows, build: str | None = None, today: date | None = None) -> dict:
    """Every listed symbol and currency pair, as the symbol call answers them, in one file."""
    today = today or date.today()
    cat = catalogue.market_symbols()
    out, failed = {}, {}
    for s in list(cat.get("symbols") or {}) + list(cat.get("bundle_pairs") or []):
        try:
            got = symbol(q, s, today)
        except Exception as exc:  # noqa: BLE001 - one bad symbol does not stop the file
            failed[s] = str(exc)
            continue
        if got:
            out[got["symbol"]] = got
    return {"format": BUNDLE_FORMAT, "made": today.isoformat(), "build": build, "symbols": out, "failed": failed}


def write_bundle(q: Rows, build: str | None = None) -> int:
    from worldmodel_contract import local
    got = bundle(q, build)
    local.save_json(bundle_path(), got)
    return len(got["symbols"])
