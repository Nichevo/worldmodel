"""Economy hub trackers: central banks, where each economy is in its cycle, and how much early
figures get revised.

* central_banks(): every central bank in the BIS monthly policy rates: its rate, last move, change
  on a year, real rate (less the latest inflation), next decision from release_calendar.yaml, and
  for every month of the last ten years how many banks cut and how many raised.
* cycles(): the OECD leading indicator clock (above or below 100, rising or falling: expansion,
  slowdown, contraction, recovery) and yield curves (10-year bond less 3-month rate, inverted or
  not, months inverted in the last two years).
* revisions(): a country's figures as first published against today's, from the stored vintages.
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from datetime import date, timedelta

from worldmodel_contract import catalogue

from worldmodel_api.economy import Rows, _pick, _points, figures


def _names(q: Rows, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    return {r["entity_id"]: r["n"] for r in q("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
                                                 WHERE entity_id IN (SELECT unnest(?))""", [ids])}


def _monthly(q: Rows, ind: str, since: date, ids: list[str] | None = None) -> dict[str, list[tuple[date, float]]]:
    where = "AND entity_id IN (SELECT unnest(?))" if ids else ""
    got = q(f"""SELECT entity_id AS e, period_start AS d, avg(value) AS v FROM series
                WHERE indicator_id = ? AND breakdown = '' AND variant = 'central' AND period_start >= ? AND isfinite(value) {where}
                GROUP BY 1, 2 ORDER BY 2""", [ind, since] + ([ids] if ids else []))
    out: dict[str, list[tuple[date, float]]] = defaultdict(list)
    for r in got:
        out[r["e"]].append((r["d"], r["v"]))
    return out


def _next_decisions(today: date) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in catalogue.release_calendar():
        if r.get("indicator") != "bis_policy_rate_m" and r.get("kind") != "rates":
            continue
        try:
            d = date.fromisoformat(str(r.get("date")))
        except ValueError:
            continue
        c = r.get("country")
        if d >= today and (c not in out or d.isoformat() < out[c]["date"]):
            out[c] = {"date": d.isoformat(), "title": r.get("title"), "estimated": bool(r.get("estimated"))}
    return out


def central_banks(q: Rows, today: date | None = None, years: int = 10) -> dict:
    today = today or date.today()
    pts = _monthly(q, "bis_policy_rate_m", date(today.year - years - 1, 1, 1))
    cpi = next((f for f in figures() if f["id"] == "cpi"), None)
    ids = list(pts)
    infl = {}
    if cpi and ids:
        cp = _points(q, cpi["use"], ids, today)
        for e in ids:
            got = _pick(cpi, cp, e, today)
            if got and got[1][-1]["d"] >= today - timedelta(days=400):
                infl[e] = got[1][-1]["v"]
    names = _names(q, ids)
    nxt = _next_decisions(today)
    banks = []
    net: dict[date, list[int]] = defaultdict(lambda: [0, 0])
    for e, p in pts.items():
        for (d0, v0), (d1, v1) in itertools.pairwise(p):
            if v1 < v0 - 1e-6:
                net[d1][0] += 1
            elif v1 > v0 + 1e-6:
                net[d1][1] += 1
        if not p or p[-1][0] < today - timedelta(days=200):
            continue
        d, v = p[-1]
        move = next(((p[i][0], round(p[i][1] - p[i - 1][1], 4)) for i in range(len(p) - 1, 0, -1) if abs(p[i][1] - p[i - 1][1]) > 1e-6), None)
        ago = next((x for dd, x in p if dd >= d.replace(year=d.year - 1)), None)
        banks.append({"entity_id": e, "name": names.get(e, e), "rate": v, "month": d.isoformat()[:7],
                      "last_move": {"month": move[0].isoformat()[:7], "change": move[1]} if move else None,
                      "year_change": round(v - ago, 4) if ago is not None else None,
                      "inflation": infl.get(e), "real_rate": round(v - infl[e], 2) if e in infl else None,
                      "next": nxt.get(e)})
    banks.sort(key=lambda b: b["name"])
    months = sorted(m for m in net if m >= date(today.year - years, 1, 1))
    return {"banks": banks, "moves": [[m.isoformat()[:7], net[m][0], net[m][1]] for m in months]}


def phase(level: float, change: float) -> str:
    """The cycle clock's quarter: above or below 100 (the long-run trend) and rising or falling."""
    if level >= 100:
        return "expansion" if change >= 0 else "slowdown"
    return "recovery" if change >= 0 else "contraction"


def cycles(q: Rows, today: date | None = None) -> dict:
    today = today or date.today()
    since = date(today.year - 3, 1, 1)
    cli = _monthly(q, "oecd_cli", since)
    bond = _monthly(q, "m_bond_10y", since)
    short = _monthly(q, "m_rate_3m", since)
    names = _names(q, sorted(set(cli) | set(bond)))
    clock = []
    for e, p in cli.items():
        if len(p) < 4 or p[-1][0] < today - timedelta(days=200):
            continue
        lvl, ch = p[-1][1], p[-1][1] - p[-4][1]
        clock.append({"entity_id": e, "name": names.get(e, e), "month": p[-1][0].isoformat()[:7], "level": round(lvl, 2),
                      "change_3m": round(ch, 2), "phase": phase(lvl, ch), "trail": [[d.isoformat()[:7], round(v, 2)] for d, v in p[-13:]]})
    curves = []
    for e in sorted(set(bond) & set(short)):
        s = dict(short[e])
        spread = [(d, round(v - s[d], 3)) for d, v in bond[e] if d in s]
        if not spread or spread[-1][0] < today - timedelta(days=200):
            continue
        last24 = [x for d, x in spread if d >= spread[-1][0] - timedelta(days=731)]
        run = 0
        for _, x in reversed(spread):
            if x >= 0:
                break
            run += 1
        curves.append({"entity_id": e, "name": names.get(e, e), "month": spread[-1][0].isoformat()[:7], "spread": spread[-1][1],
                       "inverted": spread[-1][1] < 0, "months_inverted_2y": sum(1 for x in last24 if x < 0), "run": run,
                       "points": [[d.isoformat()[:7], x] for d, x in spread[-36:]]})
    order = {"expansion": 0, "slowdown": 1, "contraction": 2, "recovery": 3}
    clock.sort(key=lambda c: (order[c["phase"]], c["name"]))
    curves.sort(key=lambda c: c["spread"])
    return {"clock": clock, "curves": curves}


REVISED = ["gdp_q", "gdp_yq", "cpi", "unemp", "emp_change"]


def revisions(q: Rows, entity: str, periods: int = 12) -> dict:
    """For each figure, the last `periods` periods: the value first published and today's, with how many
    releases held it. Uses the vintages kept by the pipeline (only figures loaded more than once differ)."""
    by_id = {f["id"]: f for f in figures()}
    out = []
    for fid in REVISED:
        f = by_id.get(fid)
        if not f:
            continue
        try:
            rows = q("""WITH v AS (SELECT source_id, vintage, retrieved_at FROM vintages),
                         o AS (SELECT o.indicator_id AS i, o.source_id AS s, o.period_start AS d, o.value AS x, v.retrieved_at AS t
                               FROM observations o JOIN v ON v.source_id = o.source_id AND v.vintage = o.vintage
                               WHERE o.entity_id = ? AND o.indicator_id IN (SELECT unnest(?)) AND o.variant = 'central'
                                 AND o.breakdown = '' AND o.status = 'E' AND o.freq <> 'A')
                         SELECT i, s, d, arg_min(x, t) AS first, arg_max(x, t) AS now, count(DISTINCT t) AS n
                         FROM o GROUP BY 1, 2, 3 ORDER BY 3""", [entity, f["use"]])
        except Exception:  # noqa: BLE001 - a warehouse without vintages or observations
            rows = []
        if not rows:
            continue
        ind = next((i for i in f["use"] if any(r["i"] == i for r in rows)), None)
        src = max({r["s"] for r in rows if r["i"] == ind}, key=lambda s: sum(1 for r in rows if r["i"] == ind and r["s"] == s))
        mine = [r for r in rows if r["i"] == ind and r["s"] == src][-periods:]
        diffs = [r["now"] - r["first"] for r in mine if r["n"] > 1]
        out.append({"figure": fid, "label": f["label"], "indicator_id": ind, "source_id": src,
                    "rows": [{"period": r["d"].isoformat()[:7], "first": r["first"], "now": r["now"], "releases": r["n"]} for r in mine],
                    "mean_abs": round(sum(abs(x) for x in diffs) / len(diffs), 3) if diffs else None, "revised": len(diffs)})
    return {"entity": entity, "figures": out}
