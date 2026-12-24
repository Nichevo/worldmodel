"""Markets, currencies and commodity links: the second half of the monthly economy work.

* markets(): the Markets tab (Sectors): bond yields, currencies, share prices and main
  commodities, each with its latest level and the change on the week, month and year
  (economy_now.yaml markets). Daily where FRED, the ECB or the Fed has it, else monthly.
* currencies(): the Currencies page: every currency priced in the one picked (from fx_usd_d,
  units per US dollar), with the BIS real trade-weighted index, how cheap or dear that is against
  its own ten-year average, the policy-rate gap, and the commodity its country sells whose price
  it has followed most closely over five years ("tied to", see tie()).
* links(): a country's own commodity export and import price indexes (each price's traded stage
  weighted by what the country sold or bought of it in the latest BACI year; ANZ's own index for New
  Zealand, whose dairy the World Bank does not price), in US dollars and its own money, the commodity
  terms of trade, and its currency set against the commodity it is tied to.
* matters(): for one commodity price, the countries it matters most to (share of their exports
  and of GDP), with their currency's year change and growth now.
* calendar_values(): the release calendar's actual, previous and "our forecast" figures.
* alerts: figures you asked to hear about; a Briefing card when a new period arrives.

Each function takes `q`, the API's rows(sql, params) helper.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from statistics import median

from worldmodel_contract import catalogue, local
from worldmodel_contract import sectors as sec

from worldmodel_api import economy
from worldmodel_api import markets as mk

Rows = Callable[..., list[dict]]
SPARK_DAYS = 366
INDEX_MONTHS = 60
THIN = 10           # % of a country's goods imports its priced goods must be for an import price index
TRACK_PERIODS = 24  # releases the calendar's track record looks back over


# --------------------------------------------------------------------------------- helpers
def _back(pts: list[tuple[date, float]], days: int) -> float | None:
    """The last value on or before `days` before the latest point."""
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


def _spark(pts: list[tuple[date, float]], days: int = SPARK_DAYS, most: int = 60) -> list[list]:
    if not pts:
        return []
    lo = pts[-1][0] - timedelta(days=days)
    got = [(d, v) for d, v in pts if d >= lo]
    step = max(1, math.ceil(len(got) / most))
    thin = got[::-1][::step][::-1]
    return [[d.isoformat(), round(v, 6)] for d, v in thin]


def _label(d: date, freq: str) -> str:
    return {"A": str(d.year), "Q": f"{d.year}-Q{(d.month - 1) // 3 + 1}", "M": d.strftime("%Y-%m")}.get(freq, d.isoformat())


def _meta(q: Rows, inds: list[str]) -> dict[str, dict]:
    if not inds:
        return {}
    return {r["indicator_id"]: r for r in q("""SELECT indicator_id, name, unit, decimals, frequency FROM indicators
                                                WHERE indicator_id IN (SELECT unnest(?))""", [inds])}


def _monthly(pts: list[tuple[date, float]]) -> dict[date, float]:
    """Month averages (for daily rates); monthly series pass through."""
    acc: dict[date, list[float]] = defaultdict(list)
    for d, v in pts:
        acc[d.replace(day=1)].append(v)
    return {m: sum(vs) / len(vs) for m, vs in acc.items()}


def _corr(a: dict[date, float], b: dict[date, float], months: int) -> tuple[float | None, int]:
    """Correlation of month-on-month log changes over the last `months` months both have."""
    common = sorted(set(a) & set(b))[-(months + 1):]
    xs, ys = [], []
    for p, n in zip(common, common[1:]):
        if a[p] > 0 and a[n] > 0 and b[p] > 0 and b[n] > 0:
            xs.append(math.log(a[n] / a[p]))
            ys.append(math.log(b[n] / b[p]))
    if len(xs) < 24:
        return None, len(xs)
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return (round(sxy / (sx * sy), 3) if sx and sy else None), len(xs)


def _series(q: Rows, inds: list[str], ids: list[str], today: date) -> dict[tuple[str, str], list[tuple[date, float]]]:
    return {k: [(r["d"], r["v"]) for r in rows] for k, rows in economy._points(q, inds, ids, today).items()}


# --------------------------------------------------------------------------------- markets
def markets(q: Rows, today: date | None = None) -> dict:
    """The Markets tab: groups of rows, each with level, week/month/year change and a one-year line."""
    today = today or date.today()
    board = catalogue.economy_now()["markets"]
    inds = list(dict.fromkeys(i for g in board for r in g["rows"] for i in r["use"]))
    ids = list(dict.fromkeys(r["entity"] for g in board for r in g["rows"]))
    got = economy._points(q, inds, ids, today)
    meta, names = _meta(q, inds), economy._sources(q)
    out = []
    for g in board:
        rows = []
        for r in g["rows"]:
            ind = next((i for i in r["use"] if got.get((i, r["entity"]))), None)
            if not ind:
                continue
            raw = got[(ind, r["entity"])]
            pts = [(p["d"], 1 / p["v"] if r.get("invert") else p["v"]) for p in raw if p["v"]]
            if not pts:
                continue
            last_d, last = pts[-1]
            freq = raw[-1]["f"]
            kind = g.get("change", "pct")
            m = meta.get(ind, {})
            rows.append({
                "label": r["label"], "entity_id": r["entity"], "indicator_id": ind, "freq": freq,
                "value": last, "date": last_d.isoformat(), "period": raw[-1]["p"],
                "unit": "" if r.get("invert") else (m.get("unit") or ""),
                "decimals": 4 if r.get("invert") else m.get("decimals"),
                "week": _chg(kind, last, _back(pts, 7)) if freq in ("D", "W") else None,
                "month": _chg(kind, last, _back(pts, 28)), "year": _chg(kind, last, _back(pts, 365)),
                "stale": last_d < today - timedelta(days=120),
                "spark": _spark(pts), "source": names.get(raw[-1]["src"], raw[-1]["src"]),
            })
        out.append({"name": g["name"], "note": g.get("note", ""), "change": g.get("change", "pct"), "rows": rows})
    return {"groups": out}


# ------------------------------------------------------------------------------- currencies
def _users_with_rates(q: Rows, today: date) -> dict[str, str]:
    """currency -> the entity its daily rate is read from (the euro: "eu"), for currencies with a
    rate in the last 60 days."""
    have = {r["e"] for r in q("""SELECT DISTINCT entity_id AS e FROM series WHERE indicator_id = 'fx_usd_d'
                                  AND period_start >= ?""", [today - timedelta(days=60)])}
    out: dict[str, str] = {}
    for r in catalogue.currencies():
        e, c = r["entity_id"], r["currency"]
        if e in have and mk.currency_of(e, today) == c:
            out.setdefault(c, "eu" if c == "EUR" and "eu" in have else e)
    out.setdefault("USD", "USA")
    return out


def _price_months(q: Rows, pids: list[str], today: date) -> dict[str, dict[date, float]]:
    got = _series(q, [f"price_{p}" for p in pids], ["world"], today)
    return {p: _monthly(got[(f"price_{p}", "world")]) for p in pids if got.get((f"price_{p}", "world"))}


def _usd_value(per_usd: list[tuple[date, float]]) -> dict[date, float]:
    """A currency's value in US dollars, month by month (a rise: the currency strengthened)."""
    return {m: 1 / v for m, v in _monthly(per_usd).items() if v}


def _dollar(values: dict[str, dict[date, float]], skip: str) -> dict[date, float]:
    """What the US dollar itself did, month by month, as an index: the middle of the main currencies'
    changes in value against it, other than `skip` (the middle, so one currency's own story does not
    count). Empty when there are too few to tell."""
    use = [v for c, v in values.items() if c != skip and v]
    months = sorted(set.intersection(*(set(v) for v in use))) if len(use) >= 3 else []
    out, level = {}, 0.0
    for before, m in zip([None, *months], months):
        if before:
            level += median(math.log(v[m] / v[before]) for v in use)
        out[m] = math.exp(level)
    return out


def _apart_from(a: dict[date, float], b: dict[date, float], c: dict[date, float], months: int) -> tuple[float | None, int]:
    """The correlation of the monthly changes in a and b with what each shares with c taken out."""
    if not c:
        return _corr(a, b, months)
    common = set(a) & set(b) & set(c)
    a, b, c = ({m: s[m] for m in common} for s in (a, b, c))
    (ab, n), (ac, _), (bc, _) = _corr(a, b, months), _corr(a, c, months), _corr(b, c, months)
    if ab is None or ac is None or bc is None or (1 - ac * ac) * (1 - bc * bc) < 1e-6:
        return None, n
    return round((ab - ac * bc) / math.sqrt((1 - ac * ac) * (1 - bc * bc)), 3), n


def tie(cur_usd: dict[date, float], prices: dict[str, dict[date, float]], months: int, least: float,
        dollar: dict[date, float] | None = None) -> dict | None:
    """The price a currency's value has followed most closely, of `prices` (the goods its country sells).
    The dollar's own moves are taken out first: when it falls, every currency and most prices in
    dollars rise together, and without this fifteen currencies would be tied to gold."""
    best = None
    for pid, p in prices.items():
        r, n = _apart_from(cur_usd, p, dollar or {}, months)
        if r is not None and r >= least and (best is None or r > best["r"]):
            best = {"price_id": pid, "name": _price_name(pid), "r": r, "months": n}
    return best


def _own_index(entity: str) -> dict | None:
    """The price index made for a country whose exports the World Bank's prices miss (economy_now.yaml)."""
    return catalogue.economy_now()["own_index"].get(entity)


def _price_name(pid: str) -> str:
    own = {p["price"]: f"{p['name']} ({o['by']})" for o in catalogue.economy_now()["own_index"].values() for p in o["parts"]}
    return own.get(pid) or sec.prices().get(pid.removeprefix("price_"), pid)


def _own_weights(q: Rows, entity: str, own: dict) -> tuple[dict[str, float], int | None]:
    """What the country sold of the goods each part of its own index prices (US$, by trade chapter), and the year."""
    got = q("""SELECT indicator_id AS i, year(period_start) AS y, value AS v FROM series WHERE entity_id = ?
               AND indicator_id IN (SELECT unnest(?)) AND breakdown = '' AND variant = 'central' AND freq = 'A' AND value > 0""",
            [entity, sorted({f"tgx_{c}" for p in own["parts"] for c in p["chapters"]})])
    year = max((r["y"] for r in got), default=None)
    sold = {r["i"]: r["v"] for r in got if r["y"] == year}
    out = {p["price"]: sum(sold.get(f"tgx_{c}", 0.0) for c in p["chapters"]) for p in own["parts"]}
    return {k: v for k, v in out.items() if v}, year


def _sells(q: Rows, ents: list[str], key: str) -> dict[str, list[str]]:
    """entity -> the prices its currency could follow: of goods that are tie_sold % or more of its goods exports."""
    conf = catalogue.economy_now()["currencies"]
    least = conf.get("tie_sold", 1.0)
    stages = {p: s for p, s in _price_stages(q, key).items() if p in (conf.get("tie_to") or [])}
    year = max((s["year"] for s in stages.values()), default=None)
    totals = {r["e"]: r["v"] for r in q("""SELECT entity_id AS e, sum(value) AS v FROM series WHERE indicator_id LIKE 'tgx\\_%' ESCAPE '\\'
                                           AND breakdown = '' AND variant = 'central' AND freq = 'A' AND period_start = make_date(?, 1, 1)
                                           AND entity_id IN (SELECT unnest(?)) GROUP BY 1""", [year, ents])} if year else {}
    out = {}
    for e in ents:
        total = totals.get(e)
        if not total:
            continue
        own = _own_index(e)
        sold = _own_weights(q, e, own)[0] if own else {}
        sold |= {f"price_{p}": s["x"].get(e, 0.0) for p, s in stages.items()}
        out[e] = [p for p, v in sold.items() if 100 * v / total >= least]
    return out


def _tie_prices(q: Rows, pids: set[str], today: date) -> dict[str, dict[date, float]]:
    """Monthly prices by full id: the World Bank's are the world's, a country's own index is the country's."""
    where = {p: e for e, o in catalogue.economy_now()["own_index"].items() for p in (x["price"] for x in o["parts"])}
    got = _series(q, sorted(pids), sorted({where.get(p, "world") for p in pids}), today) if pids else {}
    return {p: _monthly(got[(p, where.get(p, "world"))]) for p in pids if got.get((p, where.get(p, "world")))}


def _main_values(q: Rows, users: dict[str, str], today: date) -> dict[str, dict[date, float]]:
    """The main currencies' values in US dollars, month by month (for _dollar)."""
    main = {c: users[c] for c in catalogue.economy_now()["currencies"].get("majors") or [] if c in users and c != "USD"}
    fx = _series(q, ["fx_usd_d"], sorted(set(main.values())), today)
    return {c: _usd_value(fx[("fx_usd_d", e)]) for c, e in main.items() if fx.get(("fx_usd_d", e))}


def currencies(q: Rows, base: str = "NZD", today: date | None = None, key: str = "") -> dict:
    """Every currency priced in `base`, with changes, trade-weighted index, cheap or dear, rate gap and tie."""
    today = today or date.today()
    conf = catalogue.economy_now()["currencies"]
    users = _users_with_rates(q, today)
    if base not in users:
        base = "USD"
    ents = sorted(set(users.values()))
    fx = _series(q, ["fx_usd_d"], ents, today)
    extra = _series(q, ["bis_eer_real_m", "bis_policy_rate_m", "bis_policy_rate"], ents, today)
    eer_hist = {r["e"]: r["v"] for r in q("""SELECT entity_id AS e, avg(value) AS v FROM series WHERE indicator_id = 'bis_eer_real_m'
                                             AND breakdown = '' AND period_start >= ? AND entity_id IN (SELECT unnest(?))
                                             GROUP BY 1""", [today.replace(year=today.year - 10, day=1), ents])}
    sells = _sells(q, ents, key)
    prices = _tie_prices(q, {p for ps in sells.values() for p in ps}, today)
    main = _main_values(q, users, today)
    names = {r["entity_id"]: r["n"] for r in q("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
                                                   WHERE entity_id IN (SELECT unnest(?))""", [ents])}
    b_ent = users[base]
    b = dict(fx.get(("fx_usd_d", b_ent), [])) if base != "USD" else None

    def rate(e: str) -> float | None:
        pts = extra.get(("bis_policy_rate_m", e)) or extra.get(("bis_policy_rate", e))
        return pts[-1][1] if pts else None

    base_rate = rate(b_ent)
    rows = []
    for c, e in sorted(users.items()):
        if c == base:
            continue
        own = fx.get(("fx_usd_d", e), []) if c != "USD" else [(d, 1.0) for d in (b or {})]
        if not own:
            continue
        # one unit of c in base money: base per USD / c per USD
        pts = [(d, (b[d] if b is not None else 1.0) / v) for d, v in own if v and (b is None or d in b)]
        if not pts:
            continue
        last_d, last = pts[-1]
        eer = extra.get(("bis_eer_real_m", e))
        avg10 = eer_hist.get(e)
        r_own = rate(e)
        t = tie(_usd_value(fx.get(("fx_usd_d", e), [])), {p: prices[p] for p in sells.get(e, []) if p in prices},
                conf.get("tie_months", 60), conf.get("tie_min", 0.25), _dollar(main, c)) if c != "USD" else None
        rows.append({
            "currency": c, "name": mk.currency_name(c), "entity_id": e, "country": names.get(e, e),
            "value": last, "date": last_d.isoformat(),
            "day": _chg("pct", last, pts[-2][1] if len(pts) > 1 else None),
            "month": _chg("pct", last, _back(pts, 30)), "year": _chg("pct", last, _back(pts, 365)),
            "spark": _spark(pts, most=48),
            "twi": {"value": eer[-1][1], "period": _label(eer[-1][0], "M"), "year": _chg("pct", eer[-1][1], _back(eer, 365))}
            if eer else None,
            "cheap_dear": round(100 * (eer[-1][1] / avg10 - 1), 1) if eer and avg10 else None,
            "rate": r_own, "rate_gap": round(r_own - base_rate, 2) if r_own is not None and base_rate is not None else None,
            "tie": t, "major": c in (conf.get("majors") or []),
        })
    bases = [x for x in conf.get("bases") or [] if x in users]
    return {"base": base, "base_name": mk.currency_name(base), "bases": [{"code": x, "name": mk.currency_name(x)} for x in bases],
            "base_rate": base_rate, "rows": rows}


# -------------------------------------------------------------------------- commodity links
_stages: dict[str, dict] = {}


def _price_stages(q: Rows, key: str) -> dict[str, dict]:
    """price id -> {stage, x: {entity: exports}, m: {entity: imports}, year} for the board's prices,
    one price per traded stage, in the latest trade year. Read in one go, once per warehouse."""
    if _stages.get("key") == key and _stages.get("data"):
        return _stages["data"]
    from worldmodel_api import sectors as secapi
    pids = list(dict.fromkeys([*(catalogue.economy_now()["currencies"].get("tie_to") or []),
                               *(p for g in sec.price_board() for p in g.get("prices") or [])]))
    by: dict[str, dict[str, float]] = defaultdict(dict)
    year = None
    for r in q("""SELECT s.indicator_id AS i, s.entity_id AS e, year(s.period_start) AS y, s.value AS v
                  FROM series s JOIN entities en USING (entity_id)
                  WHERE (s.indicator_id LIKE 'sx\\_%' ESCAPE '\\' OR s.indicator_id LIKE 'sm\\_%' ESCAPE '\\') AND s.breakdown = ''
                    AND s.variant = 'central' AND s.freq = 'A' AND s.value > 0 AND en.type IN ('country', 'historical_country')
                    AND s.period_start = (SELECT max(period_start) FROM series WHERE indicator_id LIKE 'sx\\_%' ESCAPE '\\' AND freq = 'A')"""):
        by[r["i"]][r["e"]], year = r["v"], r["y"]
    worth = {i.removeprefix("sx_"): sum(v.values()) for i, v in by.items() if i.startswith("sx_")}
    out, seen = {}, set()
    for pid in pids:
        got = secapi._quoted(f"price_{pid}", worth)
        if not got or got[0]["id"] in seen:
            continue
        st = got[0]
        seen.add(st["id"])
        out[pid] = {"stage": st["id"], "stage_name": st["name"], "year": year, "x": by[f"sx_{st['id']}"], "m": by.get(f"sm_{st['id']}", {})}
    _stages.update({"key": key, "data": out})
    return out


def _index(weights: dict[str, float], prices: dict[str, dict[date, float]], fx: dict[date, float] | None) -> list[list]:
    """A fixed-weight price index, 100 in the first month all weighted prices have (last INDEX_MONTHS months)."""
    use = {p: w for p, w in weights.items() if w > 0 and prices.get(p)}
    if not use:
        return []
    months = sorted(set.intersection(*(set(prices[p]) for p in use)))[-INDEX_MONTHS:]
    if fx is not None:
        months = [m for m in months if fx.get(m)]
    if not months:
        return []
    m0, tot = months[0], sum(use.values())
    out = []
    for m in months:
        v = sum(w * prices[p][m] / prices[p][m0] for p, w in use.items()) / tot * 100
        if fx is not None:
            v *= fx[m] / fx[m0]
        out.append([m.strftime("%Y-%m"), round(v, 2)])
    return out


def _rebased(pts: dict[date, float]) -> list[list]:
    """The last INDEX_MONTHS months of an index as it stands, with the first of them at 100."""
    months = sorted(pts)[-INDEX_MONTHS:]
    return [[m.strftime("%Y-%m"), round(100 * pts[m] / pts[months[0]], 2)] for m in months if pts[months[0]]]


def _own_exports(q: Rows, entity: str, own: dict, today: date) -> dict | None:
    """The export side of links() from the index made for the country: its total, in US dollars and its
    own money, and the parts weighted by what the country sold of each."""
    parts = {p["price"]: p["name"] for p in own["parts"]}
    got = _series(q, [own["index"], own["local"], *parts], [entity], today)
    if not got.get((own["index"], entity)):
        return None
    sold, year = _own_weights(q, entity, own)
    sold = {p: v for p, v in sold.items() if got.get((p, entity))}
    total = sum(sold.values())
    goods = _goods_total(q, entity, "tgx_", year) if year else None
    return {"usd": _rebased(_monthly(got[(own["index"], entity)])), "local": _rebased(_monthly(got.get((own["local"], entity), []))),
            "basket": [{"price_id": p, "name": parts[p], "stage": parts[p], "share": round(100 * v / total, 1),
                        "year": _chg("pct", got[(p, entity)][-1][1], _back(got[(p, entity)], 365))}
                       for p, v in sorted(sold.items(), key=lambda kv: -kv[1])],
            "year": year, "covers": round(100 * total / goods, 1) if goods and total else None, "source": own["name"]}


def _goods_total(q: Rows, entity: str, prefix: str, year: int) -> float | None:
    got = q(f"""SELECT sum(value) AS v FROM series WHERE entity_id = ? AND indicator_id LIKE '{prefix}%' AND breakdown = ''
                AND variant = 'central' AND freq = 'A' AND period_start = make_date(?, 1, 1)""", [entity, year])
    return got[0]["v"] if got and got[0]["v"] else None


def links(q: Rows, entity: str, key: str = "", today: date | None = None) -> dict:
    """A country's commodity export and import price indexes, terms of trade and currency tie."""
    today = today or date.today()
    stages = _price_stages(q, key)
    prices = _price_months(q, list(stages), today)
    cur = mk.currency_of(entity, today)
    fx_pts = _series(q, ["fx_usd_d"], [entity], today).get(("fx_usd_d", entity), [])
    fx_m = _monthly(fx_pts) if fx_pts else None
    out: dict = {"entity": entity, "currency": cur, "currency_name": mk.currency_name(cur) if cur else None}
    for side, tot_prefix in (("x", "tgx_"), ("m", "tgm_")):
        w = {p: s[side].get(entity, 0.0) for p, s in stages.items()}
        w = {p: v for p, v in w.items() if v and prices.get(p)}
        total = sum(w.values())
        year = max((stages[p]["year"] for p in w), default=None)
        goods = _goods_total(q, entity, tot_prefix, year) if year else None
        basket = []
        for p, v in sorted(w.items(), key=lambda kv: -kv[1])[:10]:
            pm = sorted(prices[p].items())
            yr = _chg("pct", pm[-1][1], _back(pm, 365)) if pm else None
            basket.append({"price_id": f"price_{p}", "name": sec.prices().get(p, p), "stage": stages[p]["stage_name"],
                           "share": round(100 * v / total, 1), "year": yr})
        name = "exports" if side == "x" else "imports"
        out[name] = {"usd": _index(w, prices, None), "local": _index(w, prices, fx_m) if fx_m and cur != "USD" else [],
                     "basket": basket, "year": year, "covers": round(100 * total / goods, 1) if goods and total else None, "source": None}
    own = _own_index(entity)
    if own and (mine := _own_exports(q, entity, own, today)):
        out["exports"] = mine
    if (out["imports"]["covers"] or 0) < THIN:  # New Zealand's are 4% of what it buys: no measure of its import prices
        out["imports"].update({"usd": [], "local": []})
    xs, ms = dict(map(tuple, out["exports"]["usd"])), dict(map(tuple, out["imports"]["usd"]))
    out["terms"] = [[m, round(100 * xs[m] / ms[m], 2)] for m in sorted(set(xs) & set(ms)) if ms[m]]
    conf = catalogue.economy_now()["currencies"]
    t = None
    if fx_pts and cur != "USD":
        usd = _usd_value(fx_pts)
        tie_prices = _tie_prices(q, set(_sells(q, [entity], key).get(entity, [])), today)
        t = tie(usd, tie_prices, conf.get("tie_months", 60), conf.get("tie_min", 0.25), _dollar(_main_values(q, _users_with_rates(q, today), today), cur))
        if t:
            pid = t["price_id"]
            months = sorted(set(usd) & set(tie_prices[pid]))[-INDEX_MONTHS:]
            if months:
                m0 = months[0]
                t["currency_line"] = [[m.strftime("%Y-%m"), round(100 * usd[m] / usd[m0], 2)] for m in months]
                t["price_line"] = [[m.strftime("%Y-%m"), round(100 * tie_prices[pid][m] / tie_prices[pid][m0], 2)] for m in months]
    out["tie"] = t
    return out


def matters(q: Rows, pid: str, today: date | None = None) -> dict | None:
    """Who a price matters to: its biggest sellers, how much of their exports and GDP it is, their
    currency's change on the year (against the US dollar) and their growth now."""
    from worldmodel_api import sectors as secapi
    today = today or date.today()
    got = secapi.price_trade(q, pid)
    if not got:
        return None
    sellers = got.get("sellers") or []
    ids = [r["entity_id"] for r in sellers]
    figs = _series(q, ["gdp_usd", "fx_usd_d", "gdp_growth_q", "gdp_growth"], ids, today)
    rows = []
    for r in sellers:
        e = r["entity_id"]
        gdp = figs.get(("gdp_usd", e))
        fx = figs.get(("fx_usd_d", e))
        gq, gy = figs.get(("gdp_growth_q", e)), figs.get(("gdp_growth", e))
        cur_year = None
        if fx and mk.currency_of(e, today) != "USD":
            then = _back(fx, 365)
            cur_year = round(100 * (then / fx[-1][1] - 1), 2) if then and fx[-1][1] else None
        g = gy or gq
        rows.append({**r, "of_gdp": round(100 * r["value"] / gdp[-1][1], 2) if gdp and gdp[-1][1] else None,
                     "currency_year": cur_year,
                     "growth": {"value": g[-1][1], "what": "on a year ago" if gy else "on the quarter",
                                "period": _label(g[-1][0], "A" if gy else "Q")} if g else None})
    rows.sort(key=lambda r: -(r.get("of_own") or 0))
    return {"price_id": pid, "stage_name": got.get("stage_name"), "year": got.get("sellers_year"), "rows": rows}


# ------------------------------------------------------------------------- release calendar
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]


def period_of(text: str) -> str | None:
    """A release's period words as a series period label: "October 2026" -> 2026-10,
    "2026 Q3" or "September 2026 quarter" -> 2026-Q3."""
    t = (text or "").lower()
    y = re.search(r"(19|20)\d\d", t)
    if not y:
        return None
    year = y.group(0)
    m = re.search(r"\bq([1-4])\b", t)
    if m:
        return f"{year}-Q{m.group(1)}"
    mon = next((i for i, n in enumerate(MONTHS) if n in t or re.search(rf"\b{n[:3]}\b", t)), None)
    if mon is None:
        return None
    if "quarter" in t:
        return f"{year}-Q{mon // 3 + 1}"
    return f"{year}-{mon + 1:02d}"


def forecast(vals: list[float], hold: bool = False) -> float | None:
    """The app's simple forecast of the next value: the last one plus half the average change of
    the last three periods (a damped trend); rates are assumed to stay where they are."""
    if not vals:
        return None
    if hold or len(vals) < 4:
        return vals[-1]
    d = [b - a for a, b in zip(vals[-4:-1], vals[-3:])]
    return vals[-1] + 0.5 * sum(d) / len(d)


def calendar_values(q: Rows, items: list[dict], today: date | None = None) -> list[dict]:
    """Adds to each release with an indicator its actual figure (once out), the one before, the
    app's forecast (the GDP nowcast where there is one) and the surprise (actual less forecast)."""
    today = today or date.today()
    for r in items:
        r.setdefault("worldmodel_forecast", None)
        r.setdefault("worldmodel_track_record", None)
    figs = {f["calendar"]: f for f in economy.figures() if f.get("calendar")}
    want = [r for r in items if r.get("indicator") in figs]
    if not want:
        return items
    inds = list(dict.fromkeys(i for r in want for i in figs[r["indicator"]]["use"]))
    pts = economy._points(q, inds, list({r["country"] for r in want}), today)
    meta = _meta(q, inds)
    for r in want:
        fig = figs[r["indicator"]]
        got = economy._pick(fig, pts, r["country"], today)
        if not got:
            continue
        ind, p = got
        labels = [x["p"] for x in p]
        target = period_of(r.get("period", ""))
        hold = ind.startswith("bis_policy_rate")
        m = meta.get(ind, {})
        info: dict = {"indicator_id": ind, "unit": m.get("unit") or "", "decimals": m.get("decimals")}
        if target and target in labels:
            i = labels.index(target)
            info["actual"] = {"period": target, "value": p[i]["v"]}
            info["before"] = {"period": labels[i - 1], "value": p[i - 1]["v"]} if i else None
            prior = [x["v"] for x in p[:i]]
        else:
            info["actual"] = None
            info["before"] = {"period": labels[-1], "value": p[-1]["v"]}
            prior = [x["v"] for x in p]
        if r.get("expected"):  # the GDP nowcast
            info["forecast"] = {"value": r["expected"]["value"], "how": "the app's nowcast"}
        else:
            f = forecast(prior, hold)
            info["forecast"] = {"value": round(f, 3), "how": "no change assumed" if hold else "recent trend"} if f is not None else None
        if info["actual"] and info.get("forecast"):
            info["surprise"] = round(info["actual"]["value"] - info["forecast"]["value"], 3)
        r["figure"] = {"id": fig["id"], "label": fig["label"], **info}
        # Stable fields for other apps (a market-watching app's calendar shows them as its own column).
        r["worldmodel_forecast"] = info["forecast"]["value"] if info.get("forecast") else None
        r["worldmodel_track_record"] = None if r.get("expected") else track_record(prior, hold)
    return items


def track_record(vals: list[float], hold: bool = False, periods: int = TRACK_PERIODS) -> dict | None:
    """How the calendar's forecast rule would have done over the last `periods` releases: the average
    miss, the plain guess's (no change) average miss, and how often the rule was the closer of the two."""
    if hold:
        return None
    misses, plain, closer = [], [], 0
    for i in range(max(4, len(vals) - periods), len(vals)):
        f = forecast(vals[:i])
        if f is None:
            continue
        misses.append(abs(vals[i] - f))
        plain.append(abs(vals[i] - vals[i - 1]))
        closer += misses[-1] <= plain[-1]
    if len(misses) < 6:
        return None
    return {"periods": len(misses), "mean_miss": round(sum(misses) / len(misses), 3),
            "no_change_mean_miss": round(sum(plain) / len(plain), 3), "closer_share": round(closer / len(misses), 3)}


# ---------------------------------------------------------------------------------- alerts
ALERTS = "economy_alerts.json"


def _alerts_path():
    return local.user_dir() / ALERTS


def alerts() -> list[dict]:
    try:
        return json.loads(_alerts_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _save(items: list[dict]) -> None:
    p = _alerts_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = local.spare(p)
    tmp.write_text(json.dumps(items, indent=1), encoding="utf-8")
    local.swap(tmp, p)


def set_alert(entity: str, figure: str, on: bool, period: str | None = None) -> list[dict]:
    """Switch an alert on (remembering the latest period seen) or off."""
    items = [a for a in alerts() if not (a["entity"] == entity and a["figure"] == figure)]
    if on:
        items.append({"entity": entity, "figure": figure, "period": period, "noticed": None})
    _save(items)
    return items


def alert_news(q: Rows, today: date | None = None, keep_days: int = 7) -> list[dict]:
    """The alerts whose figure has a newer period than the one seen; each stays news for a week."""
    today = today or date.today()
    items = alerts()
    if not items:
        return []
    by_id = {f["id"]: f for f in economy.figures()}
    inds = list(dict.fromkeys(i for a in items if a["figure"] in by_id for i in by_id[a["figure"]]["use"]))
    pts = economy._points(q, inds, list({a["entity"] for a in items}), today)
    names = {r["entity_id"]: r["n"] for r in q("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
                                                   WHERE entity_id IN (SELECT unnest(?))""", [[a["entity"] for a in items]])}
    meta = _meta(q, inds)
    out, changed = [], False
    now = datetime.now(timezone.utc)
    for a in items:
        fig = by_id.get(a["figure"])
        got = economy._pick(fig, pts, a["entity"], today) if fig else None
        if not got:
            continue
        ind, p = got
        last = p[-1]
        if a.get("period") != last["p"]:
            a.update({"before": a.get("period"), "period": last["p"], "noticed": now.isoformat()})
            changed = True
        if a.get("noticed") and a.get("before") and now - datetime.fromisoformat(a["noticed"]) <= timedelta(days=keep_days):
            prev = p[-2] if len(p) > 1 else None
            out.append({"entity": a["entity"], "name": names.get(a["entity"], a["entity"]), "figure": fig["id"],
                        "label": fig["label"], "period": last["p"], "value": last["v"],
                        "previous": prev["v"] if prev else None, "unit": meta.get(ind, {}).get("unit") or ""})
    if changed:
        _save(items)
    return out
