"""Part 7 analysis tools: two periods side by side, leaders and outcomes, if a supplier stopped selling,
where one number came from, and the world (or a country) as 100 people.

Everything is worked out from what the warehouse already holds: the best-ranked source for each figure
(indicator_sources.rank), leaders from the events table (kind 'leader'), BACI trade by sector stage and partner
(sx_<stage> with breakdown partner=<importer>, sm_<stage> imports), and the sources and vintages tables.
"""

from __future__ import annotations

from collections import defaultdict
from statistics import mean
from typing import Callable

from worldmodel_contract import sectors as S
from worldmodel_contract.discover import better_when

Rows = Callable[..., list[dict]]

PERIOD_FIGURES = ["gdp_growth", "inflation", "unemployment", "life_expectancy", "net_migration", "tfr",
                  "gdp_per_capita_usd", "govt_debt_gdp", "pop_growth_rate"]
LEADER_FIGURES = [("gdp_growth", "mean"), ("inflation", "mean"), ("unemployment", "change"), ("govt_debt_gdp", "change"),
                  ("life_expectancy", "change")]
LEADER_PEERS = ["AUS", "GBR", "USA", "CAN", "oecd"]
EVENT_SPAN = 5  # years before and after an event
# Which way is better where the words of a figure's name don't say (better_when reads the name); your own
# Settings choices (discover_better) still win.
WAY = {"gdp_growth": "higher", "gdp_per_capita_usd": "higher", "gdp_usd": "higher", "govt_debt_gdp": "lower",
       "inflation": "lower", "unemployment": "lower", "life_expectancy": "higher"}


def way(ind: str, name: str, overrides: dict | None) -> str:
    o = (overrides or {}).get(ind)
    return o if o in ("higher", "lower", "neither") else WAY.get(ind) or better_when(ind, name)


def _marks(xs) -> str:
    return ", ".join("?" for _ in xs)


def yearly(q: Rows, inds: list[str], entities: list[str], since: int | None = None, until: int | None = None) -> dict:
    """indicator -> entity -> {year: value}, the best-ranked source each (yearly, central)."""
    if not inds or not entities:
        return {}
    span = ""
    args: list = list(inds) + list(entities)
    if since is not None:
        span += " AND year(s.period_start) >= ?"
        args.append(since)
    if until is not None:
        span += " AND year(s.period_start) <= ?"
        args.append(until)
    got = q(f"""
        SELECT s.indicator_id AS i, s.entity_id AS e, year(s.period_start) AS y, s.value AS v
        FROM series s JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
        WHERE s.indicator_id IN ({_marks(inds)}) AND s.entity_id IN ({_marks(entities)})
          AND s.breakdown = '' AND s.variant = 'central' AND s.freq = 'A' AND s.value IS NOT NULL {span}
        QUALIFY row_number() OVER (PARTITION BY s.indicator_id, s.entity_id, s.period_start ORDER BY r.rank) = 1""", args)
    out: dict = defaultdict(lambda: defaultdict(dict))
    for r in got:
        out[r["i"]][r["e"]][int(r["y"])] = float(r["v"])
    return out


def meta(q: Rows, inds: list[str]) -> dict[str, dict]:
    if not inds:
        return {}
    return {r["indicator_id"]: {"name": r["name"], "unit": r["unit"] or "", "decimals": r["decimals"]}
            for r in q(f"SELECT indicator_id, name, unit, decimals FROM indicators WHERE indicator_id IN ({_marks(inds)})", inds)}


def names(q: Rows, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    return {r["entity_id"]: r["short_name"] or r["name"]
            for r in q(f"SELECT entity_id, name, short_name FROM entities WHERE entity_id IN ({_marks(ids)})", ids)}


def members(q: Rows, group: str) -> list[str]:
    """A group's countries now (no end date)."""
    return [r["member_id"] for r in q("SELECT DISTINCT member_id FROM memberships WHERE group_id = ? AND valid_to IS NULL", [group])]


def _avg(by_year: dict[int, float], a: int, b: int) -> float | None:
    vals = [v for y, v in by_year.items() if a <= y <= b]
    return mean(vals) if vals else None


def _rank(vals: dict[str, float], e: str, better: str) -> int | None:
    if e not in vals or better == "neither":
        return None
    v = vals[e]
    return 1 + sum(1 for w in vals.values() if (w < v if better == "lower" else w > v))


# ----------------------------------------------------------------------------- two periods
def periods(q: Rows, entity: str, a: tuple[int, int], b: tuple[int, int], inds: list[str] | None = None,
            peers: str | None = "oecd", overrides: dict | None = None) -> dict:
    """Averages of each figure in two spans of years, the change, which way is better, and the rank
    among a peer group's countries in each span."""
    inds = [i for i in (inds or PERIOD_FIGURES) if i][:30]
    m = meta(q, inds)
    inds = [i for i in inds if i in m]
    group = members(q, peers) if peers else []
    who = list(dict.fromkeys([entity] + group))
    lo, hi = min(a[0], b[0]), max(a[1], b[1])
    got = yearly(q, inds, who, lo, hi)
    rows = []
    for i in inds:
        own = got.get(i, {}).get(entity, {})
        va, vb = _avg(own, *a), _avg(own, *b)
        if va is None and vb is None:
            continue
        better = way(i, m[i]["name"], overrides)
        change = None if va is None or vb is None else vb - va
        ra = rb = None
        if group:
            pa = {e: x for e in who if (x := _avg(got.get(i, {}).get(e, {}), *a)) is not None}
            pb = {e: x for e in who if (x := _avg(got.get(i, {}).get(e, {}), *b)) is not None}
            ra, rb = _rank(pa, entity, better), _rank(pb, entity, better)
            na, nb = len(pa), len(pb)
        else:
            na = nb = 0
        good = None if change is None or better == "neither" or change == 0 else (change > 0) == (better == "higher")
        rows.append({"indicator_id": i, **m[i], "a": va, "b": vb, "change": change, "better": better, "good": good,
                     "a_years": sorted(y for y in own if a[0] <= y <= a[1]), "b_years": sorted(y for y in own if b[0] <= y <= b[1]),
                     "rank_a": ra, "rank_b": rb, "of_a": na, "of_b": nb})
    return {"entity": entity, "name": names(q, [entity]).get(entity, entity), "a": list(a), "b": list(b),
            "peers": peers, "peers_name": names(q, [peers]).get(peers) if peers else None, "rows": rows}


def around_event(q: Rows, event_id: str) -> dict | None:
    """The five years before and after an event: (entity, (a), (b), title)."""
    got = q("SELECT entity_id, title, start_date FROM events WHERE event_id = ?", [event_id])
    if not got or not got[0]["start_date"]:
        return None
    y = got[0]["start_date"].year
    return {"entity": got[0]["entity_id"], "title": got[0]["title"], "year": y,
            "a": (y - EVENT_SPAN, y - 1), "b": (y + 1, y + EVENT_SPAN)}


# ----------------------------------------------------------------------------- leaders and outcomes
def terms(q: Rows, entity: str, office: str = "government") -> list[dict]:
    """Each head of government's (or state's) time in office, oldest first; each lasts until the next starts."""
    got = q("""SELECT title, start_date, end_date, detail, color FROM events
               WHERE kind = 'leader' AND entity_id = ? AND subkind LIKE ? ORDER BY start_date""", [entity, f"%{office}"])
    out = []
    for i, r in enumerate(got):
        nxt = got[i + 1]["start_date"] if i + 1 < len(got) else None
        end = nxt if nxt and (r["end_date"] is None or nxt < r["end_date"]) else r["end_date"]
        name = r["title"].replace(" (head of government)", "").replace(" (head of state)", "")
        if out and out[-1]["leader"] == name and out[-1]["to"] == r["start_date"].isoformat():  # back-to-back entries of one person
            out[-1]["to"] = end.isoformat() if end else None
            continue
        out.append({"leader": name, "party": r["detail"], "color": r["color"], "from": r["start_date"].isoformat(),
                    "to": end.isoformat() if end else None})
    return out


def leaders(q: Rows, entity: str, peers: list[str] | None = None, figures: list[tuple[str, str]] | None = None,
            since: int = 1960, today_year: int | None = None, overrides: dict | None = None) -> dict:
    """What changed in each leader's time: for growth-like figures the yearly average, for levels the change
    from the year before they took office to their last full year; beside the same for peers over the same
    years, and whether it went better or worse than the peers' average."""
    from datetime import date
    today_year = today_year or date.today().year
    figures = figures or LEADER_FIGURES
    peers = [p for p in (peers or LEADER_PEERS) if p != entity]
    office = "government"
    ts = terms(q, entity, office)
    if not ts:
        office = "state"
        ts = terms(q, entity, office)
    inds = [f for f, _ in figures]
    m = meta(q, inds)
    got = yearly(q, inds, [entity] + peers, since - 1)
    out = []
    for t in ts:
        y0 = int(t["from"][:4])
        y1 = int(t["to"][:4]) if t["to"] else today_year
        if y1 < since:
            continue
        first, last = y0 + (1 if t["from"][5:] > "06-30" else 0), (y1 - 1 if t["to"] and t["to"][5:] < "07-01" else y1)
        if last < first:
            continue
        cells = []
        for ind, how in figures:
            if ind not in m:
                continue
            better = way(ind, m[ind]["name"], overrides)

            def measure(series: dict[int, float]) -> float | None:
                if how == "mean":
                    vals = [series[y] for y in range(first, last + 1) if y in series]
                    return mean(vals) if vals else None
                start, end = series.get(first - 1), series.get(last)
                return None if start is None or end is None else end - start

            own = measure(got.get(ind, {}).get(entity, {}))
            peer_vals = [x for p in peers if (x := measure(got.get(ind, {}).get(p, {}))) is not None]
            peer = mean(peer_vals) if peer_vals else None
            vs = None if own is None or peer is None or better == "neither" or own == peer else (own > peer) == (better == "higher")
            cells.append({"indicator_id": ind, "how": how, "value": own, "peers": peer, "better": better, "vs_peers": vs})
        wins = [c["vs_peers"] for c in cells if c["vs_peers"] is not None]
        out.append({**t, "first": first, "last": last, "cells": cells, "better_of": sum(1 for w in wins if w), "of": len(wins)})
    return {"entity": entity, "office": office, "peers": peers, "peer_names": names(q, peers), "figures": [
        {"indicator_id": f, "how": h, **m[f]} for f, h in figures if f in m], "terms": out}


# ----------------------------------------------------------------------------- if a supplier stopped
def supplier(q: Rows, who: str, stage_id: str, year: int | None = None, top: int = 12) -> dict:
    """If one country stopped selling one sector stage: the buyers that leaned on it most (its share of each
    buyer's imports of that stage, from BACI routes) and the other sellers that could fill the gap."""
    found = S.stage(stage_id)
    if not found:
        raise ValueError(f"No sector stage {stage_id}")
    sec, st = found
    ind = f"sx_{stage_id}"
    years = [r["y"] for r in q("SELECT DISTINCT year(period_start) AS y FROM series WHERE indicator_id = ? ORDER BY y DESC", [ind])]
    base = {"supplier": who, "supplier_name": names(q, [who]).get(who, who), "stage": stage_id, "stage_name": st["name"],
            "sector": sec["id"], "sector_name": sec["name"], "years": years, "unit": S.TRADE_UNIT}
    if not years:
        return {**base, "year": None, "buyers": [], "others": [], "note": "No trade by route stored for this yet (BACI, a refresh reads it)."}
    year = year if year in years else years[0]
    got = q("""SELECT entity_id AS e, breakdown AS b, value AS v FROM series
               WHERE indicator_id = ? AND year(period_start) = ? AND variant = 'central' AND value > 0
                 AND entity_id IN (SELECT entity_id FROM entities WHERE type = 'country')""", [ind, year])
    routes = [(r["e"], r["b"][len(S.PARTNER):], float(r["v"])) for r in got if (r["b"] or "").startswith(S.PARTNER)]
    totals = {r["e"]: float(r["v"]) for r in got if not r["b"]}
    if not totals:  # only routes stored: a seller's total is the sum of its routes
        for e, _, v in routes:
            totals[e] = totals.get(e, 0.0) + v
    bought: dict[str, float] = defaultdict(float)
    from_them: dict[str, float] = {}
    for e, p, v in routes:
        bought[p] += v
        if e == who:
            from_them[p] = v
    buyers = sorted(({"entity_id": p, "value": v, "share": v / bought[p] if bought[p] else None} for p, v in from_them.items()),
                    key=lambda r: -r["value"])
    world = sum(totals.values())
    them = totals.get(who, sum(from_them.values()))
    others = sorted(({"entity_id": e, "value": v, "share": v / world if world else None} for e, v in totals.items() if e != who),
                    key=lambda r: -r["value"])[:top]
    rest = world - them
    ids = [r["entity_id"] for r in buyers[:40]] + [r["entity_id"] for r in others]
    nm = names(q, ids)
    for r in buyers + others:
        r["name"] = nm.get(r["entity_id"], r["entity_id"])
    by_share = sorted((b for b in buyers if b["share"] is not None and b["value"] >= 0.002 * them), key=lambda r: -r["share"])[:top]
    return {**base, "year": year, "total": them, "world": world, "share_of_world": them / world if world else None,
            "rest_vs_them": rest / them if them else None, "buyers": buyers[:top], "most_reliant": by_share, "others": others}


# ----------------------------------------------------------------------------- where one number came from
def provenance(q: Rows, entity: str, indicator: str, year: int, freq: str = "A") -> dict:
    """Every source's value for one figure, place and year, the one the app shows first (lowest rank),
    with the source, its series code, the vintage it came in, when that was fetched, and the steps applied."""
    from datetime import date
    m = meta(q, [indicator]).get(indicator)
    if not m:
        raise ValueError(f"No figure {indicator}")
    got = q("""SELECT s.source_id, s.value, s.status, s.vintage, s.period_start, s.is_aggregate, r.rank, r.series, r.scale, r.notes,
                      src.name AS source_name, src.url, src.publisher, src.licence, v.retrieved_at, v.release, v.origin
               FROM series s
               LEFT JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
               LEFT JOIN sources src ON src.source_id = s.source_id
               LEFT JOIN vintages v ON v.source_id = s.source_id AND v.vintage = s.vintage
               WHERE s.entity_id = ? AND s.indicator_id = ? AND s.breakdown = '' AND s.variant = 'central' AND s.freq = ?
                 AND year(s.period_start) = ?
               ORDER BY coalesce(r.rank, 99), s.period_start DESC""", [entity, indicator, freq, year])
    est = q("""SELECT method, from_year, to_year, other_source FROM estimates
               WHERE entity_id = ? AND indicator_id = ? AND breakdown = '' AND year(period_start) = ? LIMIT 1""",
            [entity, indicator, year]) if _has(q, "estimates") else []
    built = q("SELECT value FROM meta WHERE key = 'built_at'") if _has(q, "meta") else []
    rows = []
    for r in got:
        steps = []
        if r["scale"] not in (None, 1, 1.0):
            steps.append(f"multiplied by {r['scale']:g} to the app's unit")
        if r["is_aggregate"]:
            steps.append("added up (or averaged) from the group's members")
        if r["status"] == "P":
            steps.append("a projection, not a measured figure")
        rows.append({"source_id": r["source_id"], "source_name": r["source_name"] or r["source_id"], "publisher": r["publisher"],
                     "url": r["url"], "licence": r["licence"], "series": r["series"], "rank": r["rank"], "notes": r["notes"],
                     "value": r["value"], "status": r["status"], "vintage": r["vintage"], "release": r["release"],
                     "fetched": r["retrieved_at"].isoformat() if hasattr(r["retrieved_at"], "isoformat") else r["retrieved_at"],
                     "origin": r["origin"], "period": r["period_start"].isoformat() if isinstance(r["period_start"], date) else r["period_start"],
                     "steps": steps})
    shown = rows[0] if rows else None
    if not shown and est:
        e = est[0]
        shown = {"source_id": "estimate", "source_name": "The app's own estimate", "steps": [
            f"worked out by {e['method']}" + (f" between {e['from_year']} and {e['to_year']}" if e["from_year"] else "")]}
    return {"entity": entity, "name": names(q, [entity]).get(entity, entity), "indicator_id": indicator,
            "indicator_name": m["name"], "unit": m["unit"], "decimals": m["decimals"], "year": year,
            "shown": shown, "others": rows[1:], "estimate": est[0] if est else None,
            "built_at": built[0]["value"] if built else None}


def _has(q: Rows, table: str) -> bool:
    return bool(q("SELECT 1 FROM information_schema.tables WHERE table_name = ? LIMIT 1", [table]))


# ----------------------------------------------------------------------------- 100 people
HUNDRED_ROWS = [
    ("where", "Where they live", None),
    ("age", "How old they are", None),
    ("urban_share", "Live in a town or city", "urban"),
    ("electricity_access", "Have electricity at home", "electricity"),
    ("fb_internet_users_share", "Use the internet", "internet"),
    ("literacy_rate", "Can read and write (adults)", "read"),
    ("poverty_extreme", "Live on under $3 a day", "poor"),
]
REGIONS = [("asia", "Asia"), ("africa", "Africa"), ("europe", "Europe"), ("latin-america-and-the-caribbean", "Latin America"),
           ("northern-america", "North America"), ("oceania", "Oceania")]


def _split(parts: list[tuple[str, float]]) -> list[dict]:
    """Shares (adding to about 1) as whole people out of 100, biggest remainders rounded up."""
    tot = sum(v for _, v in parts) or 1.0
    raw = [(k, 100 * v / tot) for k, v in parts]
    whole = [[k, int(x), x - int(x)] for k, x in raw]
    short = 100 - sum(w[1] for w in whole)
    for w in sorted(whole, key=lambda w: -w[2])[:max(0, short)]:
        w[1] += 1
    return [{"label": k, "people": n} for k, n, _ in whole]


def hundred(q: Rows, entity: str = "world") -> dict:
    """The world (or one country or group) as 100 people, row by row, each with its source year."""
    inds = ["pop_total", "pop_share_0_14", "pop_share_65_plus"] + [i for i, _, k in HUNDRED_ROWS if k]
    ents = [entity] + ([r for r, _ in REGIONS] if entity == "world" else [])
    got = yearly(q, inds, ents, 1990)

    def latest(ind: str, e: str = entity) -> tuple[float, int] | None:
        s = got.get(ind, {}).get(e, {})
        if not s:
            return None
        from datetime import date
        y = max((y for y in s if y <= date.today().year), default=max(s))
        return s[y], y

    rows = []
    if entity == "world":
        parts = [(name, v[0]) for r, name in REGIONS if (v := latest("pop_total", r))]
        if parts:
            rows.append({"key": "where", "title": "Where they live", "groups": _split(parts), "year": latest("pop_total", "asia")[1] if latest("pop_total", "asia") else None})
    kids, old = latest("pop_share_0_14"), latest("pop_share_65_plus")
    if kids and old:
        rows.append({"key": "age", "title": "How old they are", "year": kids[1],
                     "groups": _split([("Under 15", kids[0]), ("15 to 64", max(0.0, 100 - kids[0] - old[0])), ("65 and over", old[0])])})
    for ind, title, key in HUNDRED_ROWS:
        if not key:
            continue
        v = latest(ind)
        if v is None:
            continue
        share = max(0.0, min(100.0, v[0]))
        rows.append({"key": key, "title": title, "indicator_id": ind, "year": v[1],
                     "groups": _split([("Yes", share), ("No", 100 - share)])})
    pop = latest("pop_total")
    return {"entity": entity, "name": names(q, [entity]).get(entity, entity), "people": pop[0] if pop else None,
            "each": pop[0] / 100 if pop else None, "rows": rows}
