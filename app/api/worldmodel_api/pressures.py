"""What comes before fighting: pressures scored month by month, lined up against fighting, and tested.

panel()     every pressure in contract pressures.PRESSURES as a monthly score per country (0 = the country's
            usual, 2 = well above it, capped at 4; the contract says how each is made), the deaths in fighting
            and protests by month, and the conditions by year. Worked out once per warehouse build.
map_month() each country's score for one pressure (or how many are high) in a month, with its value in words.
timeline()  one country: a strip per pressure over the months, deaths in fighting, its conditions, and how
            fighting went after months with 3 or more pressures high.
check()     for each pressure, fighting in the 1-6 months after a high month against the same country's other
            months, as a multiple, with an 80% range from resampling countries; also the reverse (fighting in
            the 6 months before), and splits by condition.
watch()     countries with pressures high now, with each condition as a value and the forecasts.
ours()      the app's own result for a research note's `ours` key (pressure.<id>, condition.<id>).

The fighting forecast (event_models.py) takes pressures as inputs through fighting_inputs(); the chance that
fighting starts is fitted here too (start_rows), so both read the same scores.
"""

from __future__ import annotations

import logging
import math
import threading
from collections import defaultdict
from collections.abc import Callable
from datetime import date

import numpy as np
from worldmodel_contract import catalogue, disasters
from worldmodel_contract import pressures as P

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]

FIRST_K = P.FROM_YEAR * 12
LOOK = 6            # months after (and before) a high month that count
MIN_HIGH, MIN_OTHER = 3, 24   # a country enters a check with at least this many high and other months
BOOT = 200
NEAR_KM = 200
# where a monthly figure is held by two sources, the first listed wins
PREFER = {"era5_drought": 0, "speibase": 1}

_cache: dict[str, dict] = {}
_lock = threading.Lock()


def mk(d) -> int:
    d = d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
    return d.year * 12 + d.month - 1


def ym(k: int) -> str:
    return f"{k // 12}-{k % 12 + 1:02d}"


def _has(q: Q, table: str) -> bool:
    try:
        return bool(q("SELECT 1 FROM information_schema.tables WHERE table_name = ? AND table_schema = 'main'", [table]))
    except Exception:  # noqa: BLE001
        return False


def _countries() -> dict[str, str]:
    return {e.entity_id: e.short_name or e.name for e in catalogue.entities().values() if e.type == "country"}


# ============================================================================= reading figures
def monthly(q: Q, ind: str) -> dict[str, dict[int, float]]:
    got = q("""SELECT entity_id AS e, period_start AS d, source_id AS s, value AS v FROM series
               WHERE indicator_id = ? AND freq = 'M' AND breakdown = '' AND variant = 'central' AND value IS NOT NULL""", [ind])
    best: dict[tuple[str, int], tuple[int, float]] = {}
    for r in got:
        k = (r["e"], mk(r["d"]))
        rank = PREFER.get(r["s"], 5)
        if k not in best or rank < best[k][0]:
            best[k] = (rank, float(r["v"]))
    out: dict[str, dict[int, float]] = defaultdict(dict)
    for (e, k), (_r, v) in best.items():
        out[e][k] = v
    return dict(out)


def monthly_many(q: Q, inds: list[str]) -> dict[str, dict[str, dict[int, float]]]:
    """monthly() for many figures in one query: {figure: {entity: {month: value}}} (the export price
    pressure reads about forty world prices; one query each was most of Trouble ahead's time)."""
    inds = sorted({i for i in inds if i})
    if not inds:
        return {}
    ph = ", ".join("?" for _ in inds)
    got = q(f"""SELECT indicator_id AS i, entity_id AS e, period_start AS d, source_id AS s, value AS v FROM series
                WHERE indicator_id IN ({ph}) AND freq = 'M' AND breakdown = '' AND variant = 'central' AND value IS NOT NULL""", inds)
    best: dict[tuple[str, str, int], tuple[int, float]] = {}
    for r in got:
        k = (r["i"], r["e"], mk(r["d"]))
        rank = PREFER.get(r["s"], 5)
        if k not in best or rank < best[k][0]:
            best[k] = (rank, float(r["v"]))
    out: dict[str, dict[str, dict[int, float]]] = {i: defaultdict(dict) for i in inds}
    for (i, e, k), (_r, v) in best.items():
        out[i][e][k] = v
    return {i: dict(v) for i, v in out.items()}


def yearly(q: Q, ind: str) -> dict[str, dict[int, float]]:
    got = q("""SELECT entity_id AS e, year(period_start) AS y, avg(value) AS v FROM series
               WHERE indicator_id = ? AND freq = 'A' AND breakdown = '' AND variant = 'central' AND value IS NOT NULL
               GROUP BY 1, 2""", [ind])
    out: dict[str, dict[int, float]] = defaultdict(dict)
    for r in got:
        out[r["e"]][int(r["y"])] = float(r["v"])
    return dict(out)


def _signed_log(x: float) -> float:
    """Price changes run from -50% to +5,000%: a scale on which 10% and 1,000% both show."""
    return math.copysign(math.log1p(abs(x) / 10), x)


def own_z(series: dict[int, float], up: bool = True) -> dict[int, float]:
    """Robust z-score of each value against the series' own median and spread (needs 24 values)."""
    vals = [v for v in series.values() if v is not None and math.isfinite(v)]
    if len(vals) < 24:
        return {}
    med = float(np.median(vals))
    mad = float(np.median(np.abs(np.asarray(vals) - med))) * 1.4826
    if mad <= 1e-9:
        sd = float(np.std(vals))
        mad = sd if sd > 1e-9 else 0.0
    if not mad:
        return {}
    sign = 1 if up else -1
    return {k: max(-P.CAP, min(P.CAP, sign * (v - med) / mad)) for k, v in series.items() if v is not None and math.isfinite(v)}


def _yoy(s: dict[int, float]) -> dict[int, float]:
    return {k: 100 * (v / s[k - 12] - 1) for k, v in s.items() if s.get(k - 12) and s[k - 12] > 0 and v > 0}


def _spread_year(s: dict[int, float], lag: int = 1) -> dict[int, float]:
    """A yearly figure held over the months of the next year (known by then), so nothing peeks ahead."""
    return {(y + lag) * 12 + m: v for y, v in s.items() for m in range(12)}


# ============================================================================= the panel
def panel(q: Q, build: str = "") -> dict:
    with _lock:
        if build and build in _cache:
            return _cache[build]
    from worldmodel_api import prebuilt
    got = prebuilt.kept("pressures_panel", build, lambda: _make(q))  # read back from disk after a restart
    with _lock:
        if build:
            _cache.clear()
            _cache[build] = got
    return got


def forget() -> None:
    with _lock:
        _cache.clear()


def _make(q: Q) -> dict:
    from worldmodel_api import event_models as EM

    names = _countries()
    deaths, last = EM.monthly_deaths(q) if _has(q, "conflict_events") else ({}, None)
    today = date.today()
    last = last if last is not None else today.year * 12 + today.month - 2
    raw: dict[str, dict[str, dict[int, float]]] = {}
    score: dict[str, dict[str, dict[int, float]]] = {}
    unit: dict[str, str] = {}

    from worldmodel_contract import local
    try:
        first = max(FIRST_K, int(local.load_settings().get("pressures_from") or P.FROM_YEAR) * 12)
    except (TypeError, ValueError):
        first = FIRST_K

    def put(pid: str, r: dict[str, dict[int, float]], s: dict[str, dict[int, float]], u: str) -> None:
        r = {e: v for e, v in r.items() if e in names and v}
        s = {e: {k: x for k, x in v.items() if first <= k <= last + 1} for e, v in s.items() if e in names and v}
        if any(s.values()):
            raw[pid], score[pid], unit[pid] = r, {e: v for e, v in s.items() if v}, u

    for pid, fn in BUILDERS.items():
        try:
            r, s, u = fn(q, deaths, last)
            put(pid, r, s, u)
        except Exception as exc:  # noqa: BLE001 - a warehouse without one figure leaves the others
            log.info("pressure %s left out: %s", pid, exc)
    unrest = _unrest(q)
    cond: dict[str, dict[str, dict[int, float]]] = {}
    for c in P.CONDITIONS:
        if c["indicator"]:
            try:
                cond[c["id"]] = yearly(q, c["indicator"])
            except Exception as exc:  # noqa: BLE001
                log.info("condition %s left out: %s", c["id"], exc)
    cond["recent_fighting"] = {e: {y: sum(s.get(k, 0.0) for k in range((y - 1) * 12, (y + 1) * 12)) for y in range(P.FROM_YEAR + 1, last // 12 + 1)}
                               for e, s in deaths.items()}
    return {"names": names, "deaths": deaths, "unrest": unrest, "last": last, "raw": raw, "score": score, "unit": unit,
            "cond": cond, "first": first}


def _unrest(q: Q) -> dict[str, dict[int, float]]:
    if not _has(q, "conflict_events"):
        return {}
    out: dict[str, dict[int, float]] = defaultdict(dict)
    for r in q("""SELECT entity_id AS e, strftime(day, '%Y-%m') AS m, count(*) AS n FROM conflict_events
                  WHERE source_id = 'acled' AND kind IN ('protest', 'riot') AND entity_id IS NOT NULL GROUP BY 1, 2"""):
        out[r["e"]][mk(r["m"] + "-01")] = float(r["n"])
    return dict(out)


# ----------------------------------------------------------------------------- one builder per pressure
def _b_drought(q, deaths, last):
    farm, land = monthly(q, "pr_spei3_farm"), monthly(q, "pr_spei3_land")
    raw = {e: {**land.get(e, {}), **farm.get(e, {})} for e in set(farm) | set(land)}
    return raw, {e: {k: max(-P.CAP, min(P.CAP, -v)) for k, v in s.items()} for e, s in raw.items()}, "SPEI-3"


def _b_heat(q, deaths, last):
    raw = monthly(q, "pr_temp_anom")
    return raw, {e: own_z(s) for e, s in raw.items()}, "°C against usual"


def _b_staple(q, deaths, last):
    raw = monthly(q, "pr_staple_yoy")
    return raw, {e: own_z({k: _signed_log(v) for k, v in s.items()}) for e, s in raw.items()}, "% on a year before"


def _world_yoy(q: Q, ind: str) -> dict[int, float]:
    s = monthly(q, ind).get("world", {})
    return _yoy(s)


def _b_food_index(q, deaths, last):
    yo = _world_yoy(q, "ffpi_food")
    z = own_z({k: _signed_log(v) for k, v in yo.items()})
    names = _countries()
    return {e: yo for e in names}, {e: z for e in names}, "% on a year before (world)"


def _b_fuel(q, deaths, last):
    local = monthly(q, "pr_fuel_yoy")
    world = _world_yoy(q, "pindex_energy")
    wz = own_z({k: _signed_log(v) for k, v in world.items()})
    names = _countries()
    raw, sc = {}, {}
    for e in names:
        own = local.get(e)
        z = own_z({k: _signed_log(v) for k, v in own.items()}) if own else {}
        raw[e] = {**world, **(own or {})}
        sc[e] = {**wz, **z}
    return raw, sc, "% on a year before"


def _b_export_prices(q, deaths, last):
    """Weighted 12-month change in the world prices of what each country exports (Pink Sheet, BACI weights)."""
    from worldmodel_contract import sectors as sec
    by_sector: dict[str, dict[int, float]] = {}
    prices = monthly_many(q, [i for s in sec.sectors() for i in sec.price_ids(s) if i])
    for s in sec.sectors():
        ids = [i for i in sec.price_ids(s) if i]
        chg: dict[int, list[float]] = defaultdict(list)
        for i in ids:
            ser = prices.get(i, {}).get("world", {})
            for k, v in ser.items():
                b = ser.get(k - 12)
                if b and b > 0 and v > 0:
                    chg[k].append(math.log(v / b))
        if chg:
            by_sector[s["id"]] = {k: sum(v) / len(v) for k, v in chg.items()}
    if not by_sector:
        return {}, {}, ""
    stages = {st["id"]: s["id"] for s, st in sec.stages() if s["id"] in by_sector}
    if not stages:
        return {}, {}, ""
    ph = ", ".join("?" for _ in stages)
    ex: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in q(f"""SELECT entity_id AS e, indicator_id AS i, avg(value) AS v FROM series
                   WHERE indicator_id IN ({ph}) AND freq = 'A' AND breakdown = '' AND variant = 'central'
                     AND year(period_start) >= year(current_date) - 6 GROUP BY 1, 2""", [f"sx_{s}" for s in stages]):
        ex[r["e"]][stages[r["i"][3:]]] += float(r["v"] or 0)
    tot = {r["e"]: float(r["v"]) for r in q("""SELECT entity_id AS e, sum(v) AS v FROM (
                SELECT entity_id, indicator_id, avg(value) AS v FROM series WHERE indicator_id LIKE 'tgx\\_%' ESCAPE '\\'
                  AND freq = 'A' AND breakdown = '' AND variant = 'central' AND year(period_start) >= year(current_date) - 6
                GROUP BY 1, 2) GROUP BY 1""")}
    raw, sc = {}, {}
    for e, secs in ex.items():
        total = tot.get(e) or sum(secs.values())
        if not total:
            continue
        w = {s: v / total for s, v in secs.items() if v > 0}
        if sum(w.values()) < 0.05:  # commodities priced are under 5% of its exports
            continue
        ks = set().union(*(by_sector[s].keys() for s in w))
        series = {k: -100 * sum(w[s] * by_sector[s].get(k, 0.0) for s in w) for k in ks}
        raw[e], sc[e] = series, own_z(series)
    return raw, sc, "% fall in export prices (weighted)"


def _b_recession(q, deaths, last):
    g = yearly(q, "gdp_growth")
    raw = {e: _spread_year(s) for e, s in g.items()}
    return raw, {e: _spread_year(own_z({y: v for y, v in s.items()}, up=False) if len(s) >= 24 else {}) for e, s in g.items()}, "% growth last year"


def _b_inflation_fx(q, deaths, last):
    cpi, fx = monthly(q, "m_cpi_yoy"), monthly(q, "m_fx_usd")
    raw, sc = {}, {}
    for e in set(cpi) | set(fx):
        zc = own_z({k: _signed_log(v) for k, v in cpi.get(e, {}).items()})
        fy = _yoy(fx.get(e, {}))
        zf = own_z({k: _signed_log(v) for k, v in fy.items()})
        ks = set(zc) | set(zf)
        sc[e] = {k: max(zc.get(k, -P.CAP), zf.get(k, -P.CAP)) for k in ks}
        raw[e] = cpi.get(e, {}) or fy
    return raw, sc, "% prices on a year before"


def _b_youth(q, deaths, last):
    y = yearly(q, "youth_unemployment")
    return {e: _spread_year(s) for e, s in y.items()}, \
        {e: _spread_year(own_z(s) if len(s) >= 24 else _short_z(s)) for e, s in y.items()}, "% of young people out of work"


def _short_z(s: dict[int, float]) -> dict[int, float]:
    """Yearly series too short for own_z: against its own mean and spread when it has 8 values."""
    if len(s) < 8:
        return {}
    v = np.asarray(list(s.values()), dtype=float)
    sd = float(v.std()) or 0.0
    return {k: max(-P.CAP, min(P.CAP, (x - float(v.mean())) / sd)) for k, x in s.items()} if sd else {}


def _b_refugees(q, deaths, last):
    hosted, pop = yearly(q, "refugees_hosted"), yearly(q, "pop_total")
    raw, sc = {}, {}
    for e, s in hosted.items():
        p = pop.get(e, {})
        arr = {y: 1000 * (v - s[y - 1]) / p[y] for y, v in s.items() if y - 1 in s and p.get(y)}
        if arr:
            raw[e] = _spread_year(arr)
            sc[e] = _spread_year(_short_z(arr) if len(arr) < 24 else own_z(arr))
    return raw, sc, "refugees arriving per 1,000 people last year"


_near: dict[frozenset, dict[str, list[str]]] = {}


def _neighbours(names: dict[str, str]) -> dict[str, list[str]]:
    """Countries within NEAR_KM of each, worked out once per run (borders don't move between builds)."""
    from worldmodel_api import peers
    every = frozenset(names)
    if every in _near:
        return _near[every]
    shapes = {e: a for e, a in peers._outlines().items() if e in every}
    gap = NEAR_KM / 6371.0
    box = {e: (float(a[:, 0].min()), float(a[:, 0].max()), float(a[:, 1].min()), float(a[:, 1].max())) for e, a in shapes.items()}
    out: dict[str, list[str]] = {e: [] for e in names}
    ids = sorted(shapes)
    for i, e in enumerate(ids):
        b1 = box[e]
        for o in ids[i + 1:]:
            b2 = box[o]
            if b2[0] - b1[1] > gap or b1[0] - b2[1] > gap:
                continue  # too far apart north to south
            # east to west, allowing for the date line and for shapes near the poles
            wide = gap / max(0.05, math.cos(max(abs(b1[0]), abs(b1[1]), abs(b2[0]), abs(b2[1]))))
            dlon = max(b2[2] - b1[3], b1[2] - b2[3])
            if dlon > wide and (2 * math.pi - (max(b1[3], b2[3]) - min(b1[2], b2[2]))) > wide:
                continue
            if peers._min_km(shapes[e], shapes[o]) <= NEAR_KM:
                out[e].append(o)
                out[o].append(e)
    _near.clear()
    _near[every] = out
    return out


def _b_next_door(q, deaths, last):
    names = _countries()
    near = _neighbours(names)
    raw, sc = {}, {}
    for e, ns in near.items():
        ns = [n for n in ns if n in deaths]
        if not ns:
            continue
        s = {}
        for k in range(FIRST_K, last + 1):
            s[k] = sum(deaths[n].get(j, 0.0) for n in ns for j in (k - 2, k - 1, k))
        raw[e] = s
        sc[e] = {k: max(0.0, min(P.CAP, math.log10(1 + v) - 1)) for k, v in s.items()}
    return raw, sc, "deaths next door, last 3 months"


def _events(q: Q, where: str) -> dict[str, list[tuple[int, dict]]]:
    if not _has(q, "events"):
        return {}
    out: dict[str, list[tuple[int, dict]]] = defaultdict(list)
    got = q(f"""SELECT entity_id, source_id, kind, start_date, end_date, subkind, size, size_unit, deaths, damage_usd, title, place, url
                FROM events WHERE entity_id IS NOT NULL AND start_date IS NOT NULL AND {where}""")
    for r in disasters.joined(got):  # a flood in both EM-DAT and Wikidata counts once
        out[r["entity_id"]].append((mk(r["start_date"]), r))
    return out


def _b_floods(q, deaths, last):
    ev = _events(q, "kind = 'disaster' AND (lower(coalesce(subkind, '')) LIKE '%flood%' OR lower(coalesce(subkind, '')) LIKE '%storm%' "
                    "OR lower(coalesce(subkind, '')) LIKE '%cyclone%' OR lower(coalesce(subkind, '')) LIKE '%landslide%')")
    raw, sc = {}, {}
    for e, xs in ev.items():
        s: dict[int, float] = {}
        d: dict[int, float] = defaultdict(float)
        for k, r in xs:
            s[k] = max(s.get(k, 0), 3.0 if (r["deaths"] or 0) >= 100 else 2.0)
            d[k] += float(r["deaths"] or 0)
        raw[e], sc[e] = dict(d), _fill_zero(s, last)
    return raw, sc, "deaths in floods and storms"


def _fill_zero(s: dict[int, float], last: int) -> dict[int, float]:
    return {k: s.get(k, 0.0) for k in range(FIRST_K, last + 1)}


def _b_quakes(q, deaths, last):
    from worldmodel_api import more_forecasts as MF
    days = MF.big_quakes(q)
    raw, sc = {}, {}
    for e, ds in days.items():
        s = {}
        for d in ds:
            s[mk(d)] = 2.0
        if s:
            raw[e] = {k: 1.0 for k in s}
            sc[e] = _fill_zero(s, last)
    return raw, sc, "quakes of 6 or more"


def _b_elections(q, deaths, last):
    ev = _events(q, "kind = 'election'")
    raw, sc = {}, {}
    for e, xs in ev.items():
        s = {}
        for k, _r in xs:
            for j in (k, k + 1, k + 2):
                s[j] = 2.0
        raw[e] = {k: 1.0 for k, _r in xs}
        sc[e] = _fill_zero(s, last)
    return raw, sc, "national vote"


def _b_coups(q, deaths, last):
    ev = _events(q, "kind = 'coup'")
    names = _countries()
    near = _neighbours(names) if ev else {}
    raw, sc = {}, {}
    for e in names:
        s = {}
        for k, _r in ev.get(e, []):
            for j in range(k, k + 12):
                s[j] = 3.0
        for n in near.get(e, []):
            for k, _r in ev.get(n, []):
                for j in range(k, k + 6):
                    s[j] = max(s.get(j, 0.0), 2.0)
        if s:
            raw[e] = {k: 1.0 for k, _r in ev.get(e, [])}
            sc[e] = _fill_zero(s, last)
    return raw, sc, "coup or attempt"


def _b_protests(q, deaths, last):
    un = _unrest(q)
    outs = _events(q, "kind = 'outage' AND (lower(coalesce(subkind, '')) LIKE '%shutdown%' OR lower(coalesce(title, '')) LIKE '%shutdown%')")
    raw, sc = {}, {}
    for e in set(un) | set(outs):
        s = un.get(e, {})
        z = own_z({k: math.log1p(v) for k, v in _fill_zero(s, last).items() if k >= min(s, default=last)}) if s else {}
        for k, _r in outs.get(e, []):
            z[k] = max(z.get(k, 0.0), 2.0)
        raw[e], sc[e] = s, z
    return raw, sc, "protests and riots"


BUILDERS: dict[str, Callable] = {
    "drought": _b_drought, "heat": _b_heat, "floods": _b_floods, "quakes": _b_quakes, "staple_prices": _b_staple,
    "food_index": _b_food_index, "fuel": _b_fuel, "export_prices": _b_export_prices, "recession": _b_recession,
    "inflation_fx": _b_inflation_fx, "youth_jobless": _b_youth, "refugees": _b_refugees, "next_door": _b_next_door,
    "elections": _b_elections, "coups": _b_coups, "protests": _b_protests,
}


# ============================================================================= reading the panel
def scores_at(pn: dict, e: str, k: int) -> dict[str, float]:
    return {pid: s[e][k] for pid, s in pn["score"].items() if e in s and k in s[e]}


def high_count(pn: dict, e: str, k: int) -> int:
    return sum(1 for v in scores_at(pn, e, k).values() if v >= P.HIGH)


def latest_month(pn: dict) -> int:
    """The newest month most pressures have scores for (no later than the fighting record's last month)."""
    ends = []
    for s in pn["score"].values():
        ks = [max(v) for v in s.values() if v]
        if ks:
            ends.append(max(ks))
    if not ends:
        return pn["last"]
    ends.sort()
    return min(pn["last"], ends[len(ends) // 2])


def cond_at(pn: dict, cid: str, e: str, year: int) -> float | None:
    s = pn["cond"].get(cid, {}).get(e) or {}
    ys = [y for y in s if y <= year]
    return s[max(ys)] if ys else None


def cond_yes(c: dict, v: float | None) -> bool | None:
    if v is None:
        return None
    return v >= c["split"] if c["risky"] == "high" else v < c["split"]


def show(pid: str, pn: dict, e: str, k: int) -> str:
    """The figure behind a pressure's score, in words."""
    v = pn["raw"].get(pid, {}).get(e, {}).get(k)
    if pid in ("floods", "quakes", "elections", "coups"):
        sc = pn["score"].get(pid, {}).get(e, {}).get(k, 0)
        return {"floods": "flood or storm", "quakes": "quake of 6+ near", "elections": "election", "coups": "coup here or next door"}[pid] \
            if sc >= P.HIGH else "none"
    if v is None:
        return "no figure"
    if pid == "drought":
        return f"SPEI {v:+.1f}"
    if pid == "heat":
        return f"{v:+.1f} °C"
    if pid == "next_door":
        return f"{v:,.0f} deaths"
    if pid == "refugees":
        return f"{v:+.1f} per 1,000"
    if pid == "recession":
        return f"{v:+.1f}% growth"
    if pid == "youth_jobless":
        return f"{v:.0f}%"
    if pid == "protests":
        return f"{v:,.0f} events"
    if pid == "export_prices":
        return f"{-v:+.0f}%"
    return f"{v:+.0f}%"


# ============================================================================= map, timeline, watch
def meta(pn: dict) -> dict:
    return {"pressures": [{**p, "countries": len(pn["score"].get(p["id"], {})), "unit": pn["unit"].get(p["id"], ""),
                           "research": P.research_key(p["id"])} for p in P.PRESSURES],
            "groups": P.GROUPS, "conditions": P.CONDITIONS, "high": P.HIGH, "cap": P.CAP,
            "latest": ym(latest_month(pn)), "first": ym(FIRST_K), "measures": P.MEASURES}


def map_month(pn: dict, month: str | None, pressure: str) -> dict:
    k = mk(month + "-01") if month else latest_month(pn)
    rows = []
    for e, name in pn["names"].items():
        sc = scores_at(pn, e, k)
        if not sc:
            continue
        d3 = sum(pn["deaths"].get(e, {}).get(j, 0.0) for j in (k - 2, k - 1, k))
        high = [pid for pid, v in sc.items() if v >= P.HIGH]
        if pressure == "count":
            val = float(len(high))
        elif pressure in sc:
            val = round(sc[pressure], 2)
        else:
            continue
        rows.append({"entity_id": e, "name": name, "value": val, "high": high, "deaths3": round(d3),
                     "shown": show(pressure, pn, e, k) if pressure != "count" else ", ".join(P.BY_ID[h]["label"] for h in high) or "none"})
    return {"month": ym(k), "pressure": pressure, "rows": rows}


def timeline(pn: dict, e: str, months: int = 240) -> dict:
    last = latest_month(pn)
    lo = max(FIRST_K, last - months + 1)
    ks = list(range(lo, last + 1))
    strips = []
    for p in P.PRESSURES:
        s = pn["score"].get(p["id"], {}).get(e)
        if not s:
            continue
        strips.append({"id": p["id"], "label": p["label"], "group": p["group"],
                       "scores": [round(s[k], 2) if k in s else None for k in ks]})
    d = pn["deaths"].get(e, {})
    conds = []
    for c in P.CONDITIONS:
        v = cond_at(pn, c["id"], e, last // 12)
        conds.append({**c, "value": v, "holds": cond_yes(c, v)})
    own = _country_check(pn, e)
    return {"entity_id": e, "name": pn["names"].get(e, e), "months": [ym(k) for k in ks], "strips": strips,
            "deaths": [d.get(k) for k in ks], "conditions": conds, "own": own,
            "now": [{"id": pid, "label": P.BY_ID[pid]["label"], "score": round(v, 2), "shown": show(pid, pn, e, last)}
                    for pid, v in sorted(scores_at(pn, e, last).items(), key=lambda x: -x[1]) if v >= P.HIGH]}


def _country_check(pn: dict, e: str) -> dict | None:
    d = pn["deaths"].get(e)
    if not d:
        return None
    hi_after, other = [], []
    for k in range(FIRST_K, pn["last"] - LOOK + 1):
        fut = [d.get(j) for j in range(k + 1, k + LOOK + 1)]
        if any(v is None for v in fut):
            continue
        y = sum(math.log1p(v) for v in fut) / LOOK
        (hi_after if high_count(pn, e, k) >= 3 else other).append(y)
    if len(hi_after) < MIN_HIGH or len(other) < MIN_OTHER:
        return None
    r = math.exp(sum(hi_after) / len(hi_after) - sum(other) / len(other))
    return {"ratio": round(r, 2), "n": len(hi_after),
            "text": f"Months after 3 or more pressures were high were followed by {r:.1f} times the usual fighting "
                    f"({len(hi_after)} such months since {P.FROM_YEAR})."}


def watch(pn: dict, forecasts: dict[str, dict] | None = None) -> dict:
    k = latest_month(pn)
    rows = []
    for e, name in pn["names"].items():
        sc = scores_at(pn, e, k)
        high = sorted(((pid, v) for pid, v in sc.items() if v >= P.HIGH), key=lambda x: -x[1])
        if not high:
            continue
        d3 = sum(pn["deaths"].get(e, {}).get(j, 0.0) for j in (k - 2, k - 1, k))
        d12 = sum(pn["deaths"].get(e, {}).get(j, 0.0) for j in range(k - 11, k + 1))
        conds = {c["id"]: cond_at(pn, c["id"], e, k // 12) for c in P.CONDITIONS}
        f = (forecasts or {}).get(e, {})
        rows.append({"entity_id": e, "name": name, "count": len(high),
                     "pressures": [{"id": pid, "label": P.BY_ID[pid]["label"], "score": round(v, 2), "shown": show(pid, pn, e, k)} for pid, v in high],
                     "conditions": conds, "deaths3": round(d3), "quiet": d12 < 10, **f})
    rows.sort(key=lambda r: (-r["count"], -sum(p["score"] for p in r["pressures"])))
    return {"month": ym(k), "rows": rows}


# ============================================================================= the check
def _matrix(pn: dict, measure: str):
    """Countries, an outcome per month (log deaths, any fighting, log unrest), and what counts as
    the window after k: (E, K) arrays from FIRST_K to the last month."""
    names = [e for e in pn["names"] if e in pn["deaths"] or measure == "unrest"]
    K = pn["last"] - FIRST_K + 1
    if K <= LOOK * 2 or not names:
        return [], None, None
    src = pn["unrest"] if measure == "unrest" else pn["deaths"]
    Y = np.full((len(names), K), np.nan)
    for i, e in enumerate(names):
        s = src.get(e, {})
        if not s and measure != "unrest":
            continue
        start = min(s) if s else FIRST_K
        for j in range(max(0, start - FIRST_K), K):
            v = s.get(FIRST_K + j, 0.0 if measure == "unrest" else None)
            if v is None:
                continue
            if measure in ("deaths", "unrest"):
                Y[i, j] = math.log1p(v)
            else:
                Y[i, j] = float(v >= 10)
    return names, Y, K


def _window(Y: np.ndarray, after: bool) -> np.ndarray:
    """Mean of Y over months k+1..k+LOOK (after) or k-LOOK..k-1 (before), NaN where any is missing."""
    E, K = Y.shape
    out = np.full((E, K), np.nan)
    for j in range(K):
        lo, hi = (j + 1, j + LOOK + 1) if after else (j - LOOK, j)
        if lo < 0 or hi > K:
            continue
        w = Y[:, lo:hi]
        ok = ~np.isnan(w).any(axis=1)
        out[ok, j] = w[ok].mean(axis=1)
    return out


def _start_outcome(pn: dict, names: list[str], K: int) -> np.ndarray:
    """Fighting starts: 25 or more deaths in the next 6 months, counted only from months with fewer than 10
    deaths in the year before (else NaN)."""
    out = np.full((len(names), K), np.nan)
    for i, e in enumerate(names):
        s = pn["deaths"].get(e, {})
        if not s:
            continue
        for j in range(12, K - LOOK):
            k = FIRST_K + j
            past = [s.get(x) for x in range(k - 11, k + 1)]
            fut = [s.get(x) for x in range(k + 1, k + LOOK + 1)]
            if any(v is None for v in past + fut):
                continue
            if sum(past) < 10:
                out[i, j] = float(sum(fut) >= 25)
    return out


def _effects(H: np.ndarray, A: np.ndarray, ratio_of_means: bool) -> tuple[list[float], list[float], int]:
    """Per country: (log effect, weight) for countries with enough high and other months; and the high months."""
    effs, wts, n = [], [], 0
    for i in range(H.shape[0]):
        ok = ~np.isnan(A[i]) & ~np.isnan(H[i])
        hi = ok & (H[i] >= P.HIGH)
        lo = ok & (H[i] < P.HIGH)
        if hi.sum() < MIN_HIGH or lo.sum() < MIN_OTHER:
            continue
        a, b = A[i][hi].mean(), A[i][lo].mean()
        if ratio_of_means:
            e = math.log((a * hi.sum() + 0.5) / (hi.sum() + 1) / ((b * lo.sum() + 0.5) / (lo.sum() + 1)))
        else:
            e = a - b
        effs.append(e)
        wts.append(math.sqrt(hi.sum()))
        n += int(hi.sum())
    return effs, wts, n


def _pool(effs: list[float], wts: list[float], seed: int) -> dict | None:
    if len(effs) < 3:
        return None
    e, w = np.asarray(effs), np.asarray(wts)
    mid = float((e * w).sum() / w.sum())
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(BOOT):
        idx = rng.integers(0, len(e), len(e))
        boots.append(float((e[idx] * w[idx]).sum() / w[idx].sum()))
    lo, hi = np.percentile(boots, [10, 90])
    return {"ratio": round(math.exp(mid), 3), "lo": round(math.exp(lo), 3), "hi": round(math.exp(hi), 3), "countries": len(e)}


def check(pn: dict, measure: str = "deaths", where: str = "all", side: str = "yes") -> dict:
    """The league table: each pressure's fighting after (and before) its high months, as a multiple of usual."""
    if measure not in P.MEASURES:
        measure = "deaths"
    names, Y, K = _matrix(pn, "deaths" if measure == "start" else measure)
    if Y is None:
        return {"measure": measure, "where": where, "rows": [], "note": "No fighting record held yet (UCDP or ACLED)."}
    if measure == "start":
        after = _start_outcome(pn, names, K)
        # the reverse for starts: any month of fighting (10+ deaths) in the 6 months before
        before = _window(np.nan_to_num(Y > math.log1p(10), nan=0).astype(float), after=False)
    else:
        after, before = _window(Y, after=True), _window(Y, after=False)
    keep = np.ones(len(names), dtype=bool)
    c = P.CONDITION_BY_ID.get(where)
    if c:
        yr = pn["last"] // 12
        for i, e in enumerate(names):
            vals = [cond_yes(c, cond_at(pn, c["id"], e, y)) for y in range(P.FROM_YEAR, yr + 1, 5)]
            vals = [v for v in vals if v is not None]
            is_yes = bool(vals) and sum(vals) * 2 >= len(vals)
            keep[i] = bool(vals) and (is_yes if side == "yes" else not is_yes)
    rows = []
    groups = {p["id"]: p for p in P.PRESSURES}
    for seed, pid in enumerate([*groups, "count3"]):
        H = np.full((len(names), K), np.nan)
        for i, e in enumerate(names):
            if not keep[i]:
                continue
            if pid == "count3":
                for j in range(K):
                    k = FIRST_K + j
                    sc = scores_at(pn, e, k)
                    if len(sc) >= 4:
                        H[i, j] = 2.0 if sum(v >= P.HIGH for v in sc.values()) >= 3 else 0.0
                continue
            s = pn["score"].get(pid, {}).get(e)
            if not s:
                continue
            for k, v in s.items():
                if FIRST_K <= k < FIRST_K + K:
                    H[i, k - FIRST_K] = v
        ratio_means = measure in ("any", "start")
        effs, wts, n = _effects(H, after, ratio_means)
        pooled = _pool(effs, wts, 7 + seed)
        if not pooled:
            continue
        beffs, bwts, _ = _effects(H, before, ratio_means)
        rev = _pool(beffs, bwts, 101 + seed)
        label = "3 or more pressures at once" if pid == "count3" else groups[pid]["label"]
        rows.append({"id": pid, "label": label, **pooled, "months": n, "before": rev,
                     "clear": pooled["lo"] > 1 or pooled["hi"] < 1, "research": P.research_key(pid) if pid != "count3" else "forecast.fighting_start.count"})
    rows.sort(key=lambda r: -r["ratio"])
    where_label = "All countries" if not c else (c["yes"] if side == "yes" else c["no"])
    return {"measure": measure, "measure_label": P.MEASURES[measure], "where": where, "side": side, "where_label": where_label,
            "after": list(P.AFTER_MONTHS), "rows": rows, "high": P.HIGH}


_check_cache: dict[tuple, dict] = {}


def check_cached(pn: dict, build: str, measure: str = "deaths", where: str = "all", side: str = "yes") -> dict:
    key = (build, measure, where, side)
    with _lock:
        if key in _check_cache:
            return _check_cache[key]
    got = check(pn, measure, where, side)
    with _lock:
        if len(_check_cache) > 60:
            _check_cache.clear()
        _check_cache[key] = got
    return got


def ours(pn: dict, build: str, key: str) -> dict | None:
    """The app's own result for a research note: pressure.<id> -> its row in the check; condition.<id> -> fighting
    after 3 or more pressures, where the condition holds against where it does not."""
    kind, _, rest = key.partition(".")
    if kind == "pressure":
        got = check_cached(pn, build)
        row = next((r for r in got["rows"] if r["id"] == rest), None)
        if not row:
            return None
        return {"text": f"In the app's data, deaths in fighting in the 6 months after a high month were {row['ratio']:.2f} times "
                        f"the country's usual ({row['lo']:.2f} to {row['hi']:.2f}), from {row['months']:,} high months in {row['countries']} countries.",
                "value": row["ratio"], "lo": row["lo"], "hi": row["hi"], "n": row["months"], "unit": "times usual",
                "href": "/wars?tab=pressures#check"}
    if kind == "condition" and rest in P.CONDITION_BY_ID:
        c = P.CONDITION_BY_ID[rest]
        y = next((r for r in check_cached(pn, build, "deaths", rest, "yes")["rows"] if r["id"] == "count3"), None)
        n = next((r for r in check_cached(pn, build, "deaths", rest, "no")["rows"] if r["id"] == "count3"), None)
        if not y and not n:
            return None
        part = lambda r, lab: f"{lab}: {r['ratio']:.2f} times usual ({r['lo']:.2f} to {r['hi']:.2f})" if r else f"{lab}: too few months"  # noqa: E731
        return {"text": "Fighting after 3 or more pressures at once in the app's data. " + part(y, c["yes"]) + "; " + part(n, c["no"]) + ".",
                "value": y["ratio"] if y else None, "lo": y["lo"] if y else None, "hi": y["hi"] if y else None,
                "n": y["months"] if y else None, "unit": "times usual", "href": f"/wars?tab=pressures&where={rest}#check"}
    return None


# ============================================================================= inputs to the forecasts
def inputs_for(pn: dict, e: str, k: int, keep: list[str]) -> list[float]:
    """The kept pressures' scores at month k (only the pressing side: below usual counts as 0)."""
    sc = scores_at(pn, e, k)
    return [max(0.0, sc.get(pid, 0.0)) for pid in keep]


def fit_residual(rows: list[tuple[list[float], float]]) -> tuple[float, list[float]] | None:
    """Least squares of the fighting forecast's miss (log scale) on pressure scores: (intercept, slopes)."""
    if len(rows) < 100:
        return None
    X = np.array([[1.0, *x] for x, _ in rows])
    y = np.array([r for _, r in rows])
    lam = np.eye(X.shape[1]) * 1.0
    lam[0, 0] = 0
    try:
        w = np.linalg.solve(X.T @ X + lam, X.T @ y)
    except np.linalg.LinAlgError:
        return None
    return float(w[0]), [float(v) for v in w[1:]]


def start_features(pn: dict, e: str, k: int) -> list[float] | None:
    """For the chance that fighting starts: [pressures high, fighting next door, staple prices, drought,
    log income, farm jobs, people shut out, fought in the last 10 years]."""
    sc = scores_at(pn, e, k)
    if len(sc) < 3:
        return None
    y = k // 12
    inc = cond_at(pn, "income", e, y)
    d = pn["deaths"].get(e, {})
    fought = float(any(sum(d.get(j, 0.0) for j in range(yy * 12, yy * 12 + 12)) >= 25 for yy in range(y - 10, y)))
    return [float(sum(v >= P.HIGH for v in sc.values())), max(0.0, sc.get("next_door", 0.0)), max(0.0, sc.get("staple_prices", 0.0)),
            max(0.0, sc.get("drought", 0.0)), math.log(inc) if inc and inc > 0 else math.log(4000),
            cond_at(pn, "farm_jobs", e, y) or 0.0, cond_at(pn, "excluded_groups", e, y) or 0.0, fought]


START_ABOUT = [("count", "Pressures high now", None), ("next_door", "Fighting next door (score)", "next_door"),
               ("staple_prices", "Staple food prices (score)", "staple_prices"), ("drought", "Drought on farmland (score)", "drought"),
               ("income", "Income per person (log)", None), ("farm_jobs", "Jobs in farming (%)", None),
               ("excluded_groups", "People in groups shut out of power (%)", None), ("past", "Fought in the last 10 years", None)]


def start_rows(pn: dict, lo: int, hi: int, with_outcome: bool = True) -> list[tuple[str, int, list[float], int | None]]:
    """(country, month, features, fighting started within 6 months) for months with under 10 deaths in the year
    before; the outcome is None where the 6 months are not all in yet."""
    out = []
    for e, d in pn["deaths"].items():
        for k in range(max(lo, FIRST_K + 12), hi + 1):
            past = [d.get(x) for x in range(k - 11, k + 1)]
            if any(v is None for v in past) or sum(past) >= 10:
                continue
            x = start_features(pn, e, k)
            if not x:
                continue
            fut = [d.get(x_) for x_ in range(k + 1, k + LOOK + 1)]
            y = None if any(v is None for v in fut) else int(sum(fut) >= 25)
            if with_outcome and y is None:
                continue
            out.append((e, k, x, y))
    return out
