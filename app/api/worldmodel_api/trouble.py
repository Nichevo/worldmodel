"""Trouble ahead, then and now: what happened before in each country, and how each forecast moved and why.

* past()      each country's own record of each kind of trouble, from the figures the models learn from: years
              GDP fell, recessions (two quarters down), months CrisisWatch rated it Deteriorated, coup attempts,
              deaths in fighting by month, months with a magnitude 6+ quake in or near it. How often, the last
              time, the worst, and a strip to draw.
* backcast()  the same model run on past months with today's figures, so a forecast's line has years of history
              before the first real call (late November 2026). Always labelled; never scored.
* changes()   each cell's move since a date (the latest call made by then against the latest now) and the
              biggest moves, from the kept calls (first calls in `made`, later ones in `revisions`).
* explain()   why one call moved to the next. The chance models are logistic and fighting is linear on a log
              scale, so the move in log-odds (or log deaths) splits exactly into each input's slope times its
              change plus the part from the refitted model; the parts are then scaled to the move shown.
* around()    what else happened in the country between two calls, from what the app keeps: CrisisWatch notes,
              the deadliest fighting events, coups, disasters and elections, and Wikipedia current-events lines.
"""
from __future__ import annotations

import json
import logging
import math
import threading
from collections import defaultdict
from datetime import date, timedelta
from typing import Callable

from worldmodel_contract import disasters

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]

KINDS = ("downturn", "recession", "currency_crash", "crisis", "coup", "protest_wave", "fighting", "fighting_start", "quake")
LABEL = {"downturn": "Economy shrinks next year", "recession": "Recession in 12 months", "crisis": "CrisisWatch worse next month",
         "coup": "Coup attempt in 12 months", "fighting": "Deaths in fighting next month", "quake": "Big quake nearby next month",
         "fighting_start": "Fighting starts within 6 months", "protest_wave": "Protest wave within 3 months",
         "currency_crash": "Currency loses 25% within 12 months"}
STRIP_MONTHS = 120  # monthly strips cover the last ten years

_cache: dict = {}
_lock = threading.Lock()


def _kept(key: tuple, fn: Callable):
    with _lock:
        if key in _cache:
            return _cache[key]
    got = fn()
    with _lock:
        for k in [k for k in _cache if k[0] == key[0] and k[1:] != key[1:] and len(_cache) > 40]:
            _cache.pop(k, None)
        _cache[key] = got
    return got


def _mon(k: int) -> str:
    return f"{k // 12}-{k % 12 + 1:02d}"


def _mk(d: date) -> int:
    return d.year * 12 + d.month - 1


def _num(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.1f}".rstrip("0").rstrip(".")


# ============================================================================= panels (once per build)
def panels(q: Q, version: str) -> dict:
    """Everything past() and backcast() need, read once per warehouse."""
    def work() -> dict:
        from worldmodel_api import event_models as EM
        from worldmodel_api import more_forecasts as MF
        from worldmodel_api import outlook
        out: dict = {}
        for name, fn in (("growth", lambda: MF.downturn_panel(q)),
                         ("rec", lambda: outlook.fit(q, version)),
                         ("crisis", lambda: MF.crisis_panel(q)),
                         ("deaths", lambda: EM.monthly_deaths(q)[0]),
                         ("quakes", lambda: MF.big_quakes(q)),
                         ("coups", lambda: _coups(q)),
                         ("unrest", lambda: EM._panel(q)["unrest"]),
                         ("fx", lambda: _fx(q))):
            try:
                out[name] = fn()
            except Exception as exc:  # noqa: BLE001 - a warehouse without one of these leaves the others
                log.info("trouble panel %s: %s", name, exc)
                out[name] = None
        return out
    from worldmodel_api import prebuilt
    return _kept(("panels", version), lambda: prebuilt.kept("trouble_panels", prebuilt.build_now(), work))


def _fx(q: Q) -> dict[str, dict[int, float]]:
    from worldmodel_api import pressures as PR
    return PR.monthly(q, "m_fx_usd")


def _coups(q: Q) -> dict[str, list[tuple[date, str]]]:
    out: dict[str, list[tuple[date, str]]] = defaultdict(list)
    for r in q("SELECT entity_id AS e, start_date AS d, subkind AS s FROM events WHERE kind = 'coup' AND start_date IS NOT NULL"):
        out[r["e"]].append((date.fromisoformat(str(r["d"])[:10]), r["s"] or ""))
    return {e: sorted(v) for e, v in out.items()}


# ============================================================================= the past
def _runs(flags: list[bool]) -> int:
    best = run = 0
    for f in flags:
        run = run + 1 if f else 0
        best = max(best, run)
    return best


def _past_downturn(g: dict[int, float]) -> dict | None:
    if not g:
        return None
    ys = sorted(g)
    down = [y for y in ys if g[y] < 0]
    worst = min(ys, key=lambda y: g[y])
    first = max(ys[0], 1960)
    return {"n": len(down), "of": len([y for y in ys if y >= first]), "from": str(first), "last": str(down[-1]) if down else None,
            "head": f"Shrank {len(down)} of {len([y for y in ys if y >= first])} years",
            "sub": (f"last {down[-1]} · worst {worst} {g[worst]:+.1f}%" if down else f"never since {first}"),
            "worst": {"when": str(worst), "value": round(g[worst], 2)},
            "strip": {"from": str(first), "step": "year", "v": [None if y not in g else (1 if g[y] < 0 else 0) for y in range(first, ys[-1] + 1)]}}


def _past_recession(F: dict, e: str) -> dict | None:
    from worldmodel_api import outlook
    g = (F.get("gdp") or {}).get(e)
    if not g:
        return None
    recs = (F.get("recs") or {}).get(e) or []
    qs = sorted(g)
    first, last = qs[0], qs[-1]
    since = outlook.md(first).year
    longest = max(((b - a + 1) // 3 for a, b in recs), default=0)
    flags = {m: any(a <= m <= b for a, b in recs) for m in qs}
    years = range(outlook.md(first).year, outlook.md(last).year + 1)
    yv = [None if not any(outlook.md(m).year == y for m in qs) else (1 if any(flags[m] for m in qs if outlook.md(m).year == y) else 0)
          for y in years]
    lastr = outlook.qlabel(recs[-1][0]) if recs else None
    return {"n": len(recs), "from": str(since), "last": lastr,
            "head": f"{len(recs)} recession{'' if len(recs) == 1 else 's'} since {since}",
            "sub": (f"last began {lastr} · longest {longest} quarters" if recs else "none in the quarterly figures"),
            "list": [[outlook.qlabel(a), outlook.qlabel(b - 2), (b - a + 1) // 3] for a, b in recs],
            "strip": {"from": str(since), "step": "year", "v": yv}}


def _past_crisis(r: dict[int, str], now_k: int) -> dict | None:
    if not r:
        return None
    ks = sorted(r)
    det = [k for k in ks if r[k] == "deteriorated"]
    lo = now_k - STRIP_MONTHS
    tone = {"deteriorated": 1, "risk_alert": 0.6, "unchanged": 0, "improved": 0, "resolution_opportunity": 0}
    longest = _runs([r.get(k) == "deteriorated" for k in range(ks[0], ks[-1] + 1)])
    return {"n": len(det), "of": len(ks), "from": _mon(ks[0]), "last": _mon(det[-1]) if det else None,
            "head": f"Deteriorated {len(det)} of {len(ks)} months listed",
            "sub": (f"last {date(det[-1] // 12, det[-1] % 12 + 1, 1):%b %Y} · longest run {longest} months" if det else f"listed since {_mon(ks[0])}, never rated worse"),
            "strip": {"from": _mon(lo + 1), "step": "month", "v": [tone.get(r[k], 0) if k in r else None for k in range(lo + 1, now_k + 1)]}}


def _past_coup(cs: list[tuple[date, str]], today: date) -> dict:
    cs = [c for c in cs if c[0].year >= 1950]
    ok = [d for d, s in cs if s == "successful"]
    last = cs[-1] if cs else None
    by = defaultdict(int)
    for d, s in cs:
        by[d.year] = max(by[d.year], 2 if s == "successful" else 1)
    return {"n": len(cs), "ok": len(ok), "from": "1950", "last": last[0].isoformat()[:7] if last else None,
            "head": f"{len(cs)} attempt{'' if len(cs) == 1 else 's'} since 1950" if cs else "None since 1950",
            "sub": (f"{len(ok)} succeeded · last {last[0]:%b %Y} ({'successful' if last[1] == 'successful' else 'failed'})" if last else ""),
            "list": [[d.isoformat(), s] for d, s in cs][-20:],
            "strip": {"from": "1950", "step": "year", "v": [by.get(y, 0) / 2 for y in range(1950, today.year + 1)]}}


def _past_fighting(s: dict[int, float], now_k: int) -> dict | None:
    if not s or not any(v > 0 for v in s.values()):
        return None
    ks = sorted(s)
    peak = max(ks, key=lambda k: s[k])
    year = [s.get(k, 0.0) for k in range(ks[-1] - 11, ks[-1] + 1)]
    lo = now_k - STRIP_MONTHS
    return {"peak": {"when": _mon(peak), "value": round(s[peak])}, "year_avg": round(sum(year) / 12), "from": _mon(ks[0]),
            "last_month": {"when": _mon(ks[-1]), "value": round(s[ks[-1]])},
            "head": f"Peak {date(peak // 12, peak % 12 + 1, 1):%b %Y}: {s[peak]:,.0f} deaths",
            "sub": f"{sum(year) / 12:,.0f} a month over the last 12 · {_mon(ks[0])[:4]} on",
            "strip": {"from": _mon(lo + 1), "step": "month",
                      "v": [None if k not in s else round(min(1.0, math.log1p(s[k]) / math.log1p(1000)), 2) for k in range(lo + 1, now_k + 1)]}}


def _past_quake(days: list[date], today: date) -> dict | None:
    from worldmodel_api import more_forecasts as MF
    days = [d for d in days if d.year >= MF.QUAKE_FROM]
    if not days:
        return None
    months = {_mk(d) for d in days}
    total = _mk(today) - MF.QUAKE_FROM * 12
    by = defaultdict(int)
    for d in days:
        by[d.year] += 1
    return {"n": len(days), "months": len(months), "from": str(MF.QUAKE_FROM), "last": days[-1].isoformat(),
            "head": f"M{MF.QUAKE_MAG:g}+ in {100 * len(months) / max(total, 1):.0f}% of months",
            "sub": f"{len(days)} since {MF.QUAKE_FROM} · last {days[-1]:%b %Y}",
            "strip": {"from": str(MF.QUAKE_FROM), "step": "year", "v": [min(1.0, by.get(y, 0) / 3) for y in range(MF.QUAKE_FROM, today.year + 1)]}}


def _past_start(s: dict[int, float], now_k: int) -> dict | None:
    """Fighting starts: a month of 25 or more deaths after 12 months with under 10."""
    if not s:
        return None
    ks = sorted(s)
    starts = [k for k in ks if s[k] >= 25 and all(j in s for j in range(k - 12, k)) and sum(s[j] for j in range(k - 12, k)) < 10]
    lo = now_k - STRIP_MONTHS
    return {"n": len(starts), "from": _mon(ks[0]), "last": _mon(starts[-1]) if starts else None,
            "head": f"Started {len(starts)} time{'' if len(starts) == 1 else 's'} since {_mon(ks[0])[:4]}" if starts else f"No new fighting since {_mon(ks[0])[:4]}",
            "sub": f"last {date(starts[-1] // 12, starts[-1] % 12 + 1, 1):%b %Y}" if starts else "",
            "strip": {"from": _mon(lo + 1), "step": "month", "v": [None if k not in s else (1 if k in starts else 0) for k in range(lo + 1, now_k + 1)]}}


def _past_wave(s: dict[int, float], now_k: int) -> dict | None:
    from worldmodel_api import unrest_models as UM
    if not s:
        return None
    ks = sorted(s)
    waves = []
    for k in range(ks[0] + 12, ks[-1] + 1):
        u = UM._usual(s, k - 1)
        if u is not None and s.get(k, 0.0) >= max(UM.WAVE_X * u, u + UM.WAVE_PLUS):
            waves.append(k)
    lo = now_k - STRIP_MONTHS
    return {"n": len(waves), "from": _mon(ks[0]), "last": _mon(waves[-1]) if waves else None,
            "head": f"Waves in {len(waves)} month{'' if len(waves) == 1 else 's'} since {_mon(ks[0])[:4]}" if waves else f"No wave since {_mon(ks[0])[:4]}",
            "sub": f"last {date(waves[-1] // 12, waves[-1] % 12 + 1, 1):%b %Y}" if waves else "twice the usual protests in a month",
            "strip": {"from": _mon(lo + 1), "step": "month", "v": [None if k < ks[0] else (1 if k in waves else 0) for k in range(lo + 1, now_k + 1)]}}


def _past_crash(s: dict[int, float], today: date) -> dict | None:
    """Years in which the currency lost a quarter of its value against the US dollar within 12 months."""
    from worldmodel_api import unrest_models as UM
    if not s or len(s) < 24:
        return None
    ks = sorted(s)
    starts = []
    for k in ks:
        fut = [s.get(j) for j in range(k + 1, k + 13) if s.get(j)]
        if s[k] and any(s[k] / f <= 1 - UM.CRASH for f in fut) and not (starts and k - starts[-1] < 12):
            starts.append(k)
    y0 = ks[0] // 12
    years = {k // 12 for k in starts}
    return {"n": len(starts), "from": str(y0), "last": _mon(starts[-1]) if starts else None,
            "head": f"{len(starts)} crash{'' if len(starts) == 1 else 'es'} since {y0}" if starts else f"None since {y0}",
            "sub": f"last began {date(starts[-1] // 12, starts[-1] % 12 + 1, 1):%b %Y}" if starts else "a quarter of its value lost within a year",
            "strip": {"from": str(y0), "step": "year", "v": [1 if y in years else 0 for y in range(y0, today.year + 1)]}}


def past_one(P: dict, e: str, today: date | None = None) -> dict:
    """One country's record of each kind of trouble ({} for a kind with nothing to go on)."""
    today = today or date.today()
    now_k = _mk(today) - 1
    out: dict = {}
    if P.get("growth"):
        out["downturn"] = _past_downturn(P["growth"][0].get(e, {}))
    if P.get("rec"):
        out["recession"] = _past_recession(P["rec"], e)
    if P.get("crisis") is not None:
        out["crisis"] = _past_crisis(P["crisis"].get(e, {}), now_k)
    if P.get("coups") and (e in P["coups"] or (P.get("growth") and e in P["growth"][0])):  # none at all: the source is not loaded
        out["coup"] = _past_coup(P["coups"].get(e, []), today)
    if P.get("deaths") is not None:
        out["fighting"] = _past_fighting(P["deaths"].get(e, {}), now_k)
    if P.get("quakes") is not None:
        out["quake"] = _past_quake(P["quakes"].get(e, []), today)
    if P.get("deaths") is not None:
        out["fighting_start"] = _past_start(P["deaths"].get(e, {}), now_k)
    if P.get("unrest"):
        out["protest_wave"] = _past_wave(P["unrest"].get(e, {}), now_k)
    if P.get("fx"):
        out["currency_crash"] = _past_crash(P["fx"].get(e, {}), today)
    return {k: v for k, v in out.items() if v}


def past(q: Q, version: str, entities: list[str]) -> dict[str, dict]:
    P = panels(q, version)
    return _kept(("past", version, date.today().isoformat(), tuple(entities)), lambda: {e: past_one(P, e) for e in entities})


# ============================================================================= back-casts
def _fits(q: Q, version: str) -> dict:
    """Today's fit of each model, the same ones the live calls use."""
    def work() -> dict:
        from worldmodel_api import event_models as EM
        from worldmodel_api import more_forecasts as MF
        P = panels(q, version)
        out: dict = {}
        try:
            if P.get("growth"):
                g, inf = P["growth"]
                world = MF._world_mid(g)
                last = max(max(s) for s in g.values() if s)
                out["downturn"] = (MF.policy_fit([(x, a) for _e, _y, x, a in MF.downturn_rows(g, inf, world, MF.DOWNTURN_FROM, last - 1)]), world)
            if P.get("crisis"):
                panel, deaths = P["crisis"], P.get("deaths") or {}
                last = max(max(r) for r in panel.values())
                first = min(min(r) for r in panel.values())
                out["crisis"] = MF.policy_fit([(x, y) for _e, _m, x, y in MF.crisis_rows(panel, deaths, first, last)])
            if P.get("quakes"):
                by = {e: MF._month_counts(ds) for e, ds in P["quakes"].items()}
                o = _mk(date.today())
                out["quake"] = (MF.policy_fit([(x, y) for _e, _m, x, y in MF.quake_rows(by, MF.QUAKE_FIT_FROM * 12, o - 1)]), by)
            coups, inc, gro = EM._coup_panel(q)
            if coups and inc:
                lastc = EM._coup_last_year(coups)
                out["coup"] = (EM.coup_fit([(x, a) for _, _, x, a in EM._coup_rows(coups, inc, gro, range(1960, lastc + 1))]), coups, inc, gro)
        except Exception as exc:  # noqa: BLE001
            log.info("trouble back-cast fits: %s", exc)
        return out
    return _kept(("fits", version), work)


def backcast(q: Q, version: str, e: str, family: str, start: int = 2000) -> list[list]:
    """[[YYYY-MM or YYYY, value], ...] from `start`: the model as it stands today, run on each past month or year."""
    from worldmodel_api import event_models as EM
    from worldmodel_api import more_forecasts as MF
    from worldmodel_api import outlook
    P, F = panels(q, version), _fits(q, version)
    out: list[list] = []
    try:
        if family == "downturn" and F.get("downturn") and F["downturn"][0]:
            m, world = F["downturn"]
            g, inf = P["growth"]
            s = g.get(e, {})
            for y in sorted(s):
                if y < start - 1:
                    continue
                x = MF.downturn_features(s, inf.get(e, {}), world, y)
                if x is not None:
                    out.append([f"{y}-12", round(MF.policy_p(m, x), 4)])
        elif family == "recession" and P.get("rec"):
            got = outlook.recession_odds(q, [e], version, history_from=start)["countries"]
            out = [[m, round(v / 100, 4)] for m, v in (got[0]["history"] if got else [])]
        elif family == "crisis" and F.get("crisis"):
            r, d = P["crisis"].get(e, {}), (P.get("deaths") or {}).get(e, {})
            out = [[_mon(k), round(MF.policy_p(F["crisis"], MF.crisis_features(r, d, k)), 4)] for k in sorted(r) if k >= start * 12]
        elif family == "quake" and F.get("quake") and F["quake"][0]:
            m, by = F["quake"]
            c = by.get(e)
            if c:
                out = [[_mon(k), round(MF.policy_p(m, MF.quake_features(c, k)), 4)] for k in range(start * 12, _mk(date.today()))]
        elif family == "coup" and F.get("coup") and F["coup"][0]:
            m, coups, inc, gro = F["coup"]
            for y in range(start, date.today().year + 1):
                f = EM.coup_features(coups.get(e, []), inc.get(e, {}), gro.get(e, {}), date(y, 1, 1))
                if f is not None:
                    out.append([f"{y}-01", round(EM.coup_p(m, f), 4)])
        elif family == "fighting" and P.get("deaths") is not None:
            s = P["deaths"].get(e, {})
            for k in sorted(s):
                if k >= start * 12:
                    f = EM.fighting_point(s, k)
                    if f is not None:
                        out.append([_mon(k + 1), round(math.expm1(f), 1)])
    except Exception as exc:  # noqa: BLE001 - one kind failing leaves the others
        log.info("back-cast %s %s: %s", family, e, exc)
    return out


# ============================================================================= how calls moved
def _load(c: dict) -> dict:
    for k in ("why", "inputs"):
        if isinstance(c.get(k), str):
            try:
                c[k] = json.loads(c[k])
            except ValueError:
                c[k] = None
    return c


def series(calls: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """Kept calls by (country, kind), oldest first, without repeats of the same figure for the same month."""
    out: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for c in calls:
        s = out[(c["entity"], c["family"])]
        if s and s[-1]["origin"] == c["origin"] and abs((s[-1]["value"] or 0) - (c["value"] or 0)) <= 1e-6:
            continue
        s.append(c)
    return out


def _link(v: float, family: str) -> float:
    if family == "fighting":
        return math.log1p(max(0.0, v))
    v = min(max(v, 1e-6), 1 - 1e-6)
    return math.log(v / (1 - v))


def explain(old: dict, new: dict, family: str) -> dict:
    """Why `old` became `new`: each input's share of the move (in the units shown), the refitted model's share,
    and words for each. Needs the inputs of both calls; else only the reasons then and now."""
    old, new = _load(dict(old)), _load(dict(new))
    dv = (new["value"] or 0) - (old["value"] or 0)
    out: dict = {"from": old["value"], "to": new["value"], "change": dv, "made_from": str(old["made_at"])[:10],
                 "made_to": str(new["made_at"])[:10], "origin_from": old["origin"], "origin_to": new["origin"],
                 "why_from": old.get("why") or [], "why_to": new.get("why") or [], "parts": [], "exact": False}
    a, b = old.get("inputs"), new.get("inputs")
    if not (isinstance(a, dict) and isinstance(b, dict) and a.get("link") == b.get("link")):
        return out
    pa = {p["k"]: p for p in a.get("parts") or []}
    la, lb = _link(old["value"] or 0, family), _link(new["value"] or 0, family)
    total = lb - la
    raw = []
    for p in b.get("parts") or []:
        q_ = pa.get(p["k"])
        if q_ is None:
            continue
        raw.append((p, q_, p["s"] * (p["z"] - q_["z"])))
    refit = total - sum(r[2] for r in raw)
    scale = dv / total if abs(total) > 1e-9 else 0.0
    parts = [{"k": p["k"], "label": p["label"], "from": q_["show"], "to": p["show"], "share": r * scale, "input": True}
             for p, q_, r in raw if q_["show"] != p["show"] or abs(r * scale) > 1e-4]
    if abs(refit * scale) > 1e-4:
        parts.append({"label": "Model refitted with newer figures, or chance corrected from its record", "from": "", "to": "",
                      "share": refit * scale, "input": False})
    parts.sort(key=lambda x: -abs(x["share"]))
    out.update(parts=parts, exact=abs(total) > 1e-9)
    return out


def reason(x: dict, family: str) -> str:
    """The main reason for a move, in one line."""
    for p in x["parts"]:
        if p["input"] and p["from"] != p["to"]:
            return f"{p['label']}: {p['from']} → {p['to']}"
    if x["parts"]:
        return x["parts"][0]["label"]
    old, new = set(x["why_from"]), [w for w in x["why_to"] if w not in set(x["why_from"])]
    return new[0] if new and old else (x["why_to"][0] if x["why_to"] else "")


def _unlink(x: float, family: str) -> float:
    if family == "fighting":
        return math.expm1(max(0.0, x))
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, x))))


def reasons(newest: dict[tuple[str, str], dict], most: int = 4) -> dict[tuple[str, str], list[dict]]:
    """For each newest call with its inputs: what pushes it up or down most against the average country with the
    same model: each input's slope times its distance from that average, in the call's own units (points of
    chance, or deaths), biggest first."""
    by_fam: dict[str, list[tuple[tuple[str, str], dict]]] = defaultdict(list)
    for key, c in newest.items():
        c = _load(dict(c))
        if isinstance(c.get("inputs"), dict) and c["inputs"].get("parts"):
            by_fam[key[1]].append((key, c))
    out: dict[tuple[str, str], list[dict]] = {}
    for fam, got in by_fam.items():
        zs: dict[str, list[float]] = defaultdict(list)
        for _k, c in got:
            for p in c["inputs"]["parts"]:
                zs[p["k"]].append(float(p["z"]))
        mid = {k: sum(v) / len(v) for k, v in zs.items()}
        for key, c in got:
            v = c.get("value") or 0.0
            lv = _link(v, fam)
            rs = []
            for p in c["inputs"]["parts"]:
                push = float(p["s"]) * (float(p["z"]) - mid[p["k"]])
                pts = v - _unlink(lv - push, fam)
                if abs(pts) < (0.5 if fam == "fighting" else 0.002):
                    continue
                rs.append({"k": p["k"], "label": p["label"], "show": p.get("show"), "push": round(pts if fam == "fighting" else 100 * pts, 1)})
            rs.sort(key=lambda r: -abs(r["push"]))
            out[key] = rs[:most]
    return out


def latest(calls: list[dict]) -> dict[tuple[str, str], dict]:
    """The newest kept call for each (country, kind): a revision can move a month's call after the first was kept."""
    return {k: s[-1] for k, s in series(calls).items() if s}


def changes(calls: list[dict], since_days: int, min_pts: float = 3.0, today: date | None = None) -> tuple[dict, list[dict]]:
    """{(country, kind): {prev, made, change}} for each cell whose latest call differs from the latest made
    `since_days` ago (or the first call, when none is that old), and the biggest moves."""
    today = today or date.today()
    cut = (today - timedelta(days=since_days)).isoformat()
    cells: dict = {}
    moves: list[dict] = []
    for (e, fam), s in series(calls).items():
        if len(s) < 2:
            continue
        now = s[-1]
        before = [c for c in s if str(c["made_at"])[:10] <= cut]
        prev = before[-1] if before else s[0]
        if prev is now:
            continue
        dv = (now["value"] or 0) - (prev["value"] or 0)
        big = (abs(dv) >= 0.25 * max(prev["value"] or 0, 4)) if fam == "fighting" else abs(100 * dv) >= min_pts
        cells[(e, fam)] = {"prev": prev["value"], "prev_made": str(prev["made_at"])[:10], "change": dv, "big": big,
                           "first": not before}
        if big:
            size = abs(math.log1p(now["value"] or 0) - math.log1p(prev["value"] or 0)) * 10 if fam == "fighting" else abs(100 * dv)
            moves.append({"entity": e, "family": fam, "from": prev["value"], "to": now["value"], "made_from": str(prev["made_at"])[:10],
                          "made_to": str(now["made_at"])[:10], "size": size, "_pair": (prev, now)})
    moves.sort(key=lambda m: -m["size"])
    for m in moves[:12]:
        prev, now = m.pop("_pair")
        m["why"] = reason(explain(prev, now, m["family"]), m["family"])
    for m in moves[12:]:
        m.pop("_pair", None)
    return cells, moves[:12]


# ============================================================================= around then
INPUT_KINDS = {"crisis": {"crisiswatch", "fighting"}, "fighting": {"fighting", "crisiswatch"}, "coup": {"coup"},
               "quake": {"quake"}, "downturn": set(), "recession": set(), "fighting_start": {"fighting", "coup"},
               "protest_wave": {"election", "coup"}, "currency_crash": set()}


def around(q: Q, e: str, d0: str, d1: str, family: str, news: bool = True, most: int = 8) -> list[dict]:
    """What happened in the country from d0 to d1 (dates), inputs to this kind of model first."""
    found: list[dict] = []
    ins = INPUT_KINDS.get(family, set())
    # a month's CrisisWatch rating is dated to its month, so look from the month before the first call
    lo = (date.fromisoformat(d0[:10]).replace(day=1) - timedelta(days=1)).replace(day=1).isoformat()
    try:
        for r in disasters.joined(q("""SELECT entity_id, source_id, kind, subkind, title, start_date, end_date, start_date AS d, detail, url,
                             place, size, size_unit, deaths, damage_usd FROM events
                      WHERE entity_id = ? AND start_date BETWEEN ? AND ?
                        AND kind IN ('crisiswatch', 'coup', 'disaster', 'election', 'conflict', 'epidemic', 'outage')
                      ORDER BY start_date DESC LIMIT 20""", [e, lo, d1[:10]])):
            k = r["kind"]
            tag = "crisiswatch" if k == "crisiswatch" else "coup" if k == "coup" else "quake" if "quake" in (r["subkind"] or r["title"] or "").lower() else k
            text = r["title"] or k
            if k == "crisiswatch" and r.get("detail"):
                text = f"CrisisWatch {date.fromisoformat(str(r['d'])[:10]):%B}: {(r['subkind'] or '').replace('_', ' ')}. {r['detail']}"
            found.append({"day": str(r["d"])[:10], "text": text[:400], "url": r.get("url"), "input": tag in ins, "kind": tag})
    except Exception as exc:  # noqa: BLE001
        log.info("around events: %s", exc)
    try:
        for r in q("""SELECT day, deaths, place, admin1, note, kind FROM conflict_events
                      WHERE entity_id = ? AND day BETWEEN ? AND ? AND deaths > 0 ORDER BY deaths DESC LIMIT 3""", [e, d0[:10], d1[:10]]):
            where = ", ".join(x for x in (r["place"], r["admin1"]) if x)
            found.append({"day": str(r["day"])[:10], "text": f"{r['deaths']:,.0f} killed{f' near {where}' if where else ''}"
                          f"{': ' + r['note'][:220] if r.get('note') else ''}", "url": None, "input": "fighting" in ins, "kind": "fighting"})
    except Exception as exc:  # noqa: BLE001
        log.info("around fighting: %s", exc)
    if news:
        try:
            from worldmodel_api import news as N
            got = N.about(e, d0[:10], d1[:10], 30)
            got.sort(key=lambda i: (i.get("source") != "wikipedia", -(len(i.get("entities") or []) == 1)))
            for i in got[:4]:
                found.append({"day": str(i.get("date") or "")[:10], "text": (i.get("headline") or "")[:300],
                              "url": i.get("url"), "input": False, "kind": "news", "source": i.get("outlet") or i.get("source")})
        except Exception as exc:  # noqa: BLE001
            log.info("around news: %s", exc)
    found.sort(key=lambda f: (not f["input"], f["day"]), reverse=False)
    return found[:most]


# ============================================================================= one country's story
def story(q: Q, version: str, e: str, calls: list[dict], backcast_on: bool = True, news: bool = True) -> dict:
    """Each kind of trouble for one country: its past, the forecast's line (back-cast and real calls) and each change."""
    P = panels(q, version)
    pst = past_one(P, e)
    by = series(calls)
    out = {}
    for fam in KINDS:
        s = by.get((e, fam), [])
        ch = []
        for a, b in list(zip(s, s[1:]))[-8:][::-1]:
            x = explain(a, b, fam)
            x["reason"] = reason(x, fam)
            x["around"] = around(q, e, str(a["made_at"])[:10], str(b["made_at"])[:10], fam, news)
            x.pop("why_from", None)
            ch.append(x)
        last = _load(dict(s[-1])) if s else None
        out[fam] = {"label": LABEL[fam], "past": pst.get(fam),
                    "calls": [[str(c["made_at"])[:10], c["origin"], c["value"]] for c in s],
                    "backcast": backcast(q, version, e, fam) if backcast_on else [],
                    "changes": ch, "latest": {"value": last["value"], "lo": last.get("lo"), "hi": last.get("hi"), "origin": last["origin"],
                                              "made": str(last["made_at"])[:10], "why": last.get("why") or []} if last else None}
    return out


def fmt_value(v: float | None, family: str) -> str:
    if v is None:
        return "–"
    return _num(v) if family == "fighting" else f"{round(100 * v)}%"
