"""Economy now (a country's latest economic figures) and the World grid (every country's), from
contract economy_now.yaml.

Each figure lists indicators to try in order (a monthly source first, yearly ones to fall back on).
For one country the first indicator with a figure in the last three years is used; within it, the
best-ranked source that has the country (the OECD's monthly figures cover about 45 countries, the
World Bank's monitor about 150). Each figure carries its latest value and period, the one before,
the change (points or per cent), the value a year before, the last 24 points for a small line, and
the next release date where release_calendar.yaml has one.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta

from worldmodel_contract import catalogue
from worldmodel_contract.queries import period_label

Rows = Callable[..., list[dict]]
RECENT_DAYS = 3 * 366  # a figure older than this is not "now"
STOPPED_DAYS = 2 * 366  # a monthly or quarterly series this far behind has stopped, and is left out
STALE_GAP_DAYS = 70  # a source more than about two months behind another gives way to it
LOOK_BACK_YEARS = 6


def figures() -> list[dict]:
    """Every figure of the card, each with its group."""
    return [{**f, "group": g["name"]} for g in catalogue.economy_now()["groups"] for f in g.get("figures") or []]


def _points(q: Rows, inds: list[str], ids: list[str] | None, today: date) -> dict[tuple[str, str], list[dict]]:
    """{(indicator, entity): rows of its best-ranked source, oldest first}."""
    if not inds:
        return {}
    where = "AND s.entity_id IN (SELECT unnest(?))" if ids is not None else ""
    params: list = [inds, today.replace(year=today.year - LOOK_BACK_YEARS, day=1)] + ([ids] if ids is not None else [])
    got = q(f"""SELECT s.indicator_id AS i, s.entity_id AS e, s.period_start AS d, {period_label('s.')} AS p, s.freq AS f,
                       s.value AS v, s.source_id AS src, r.rank AS rk
                FROM series s JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
                WHERE s.indicator_id IN (SELECT unnest(?)) AND s.period_start >= ? {where}
                  AND s.breakdown = '' AND s.variant = 'central' AND s.status = 'E' AND isfinite(s.value)
                ORDER BY s.period_start""", params)
    by: dict[tuple[str, str], dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    rank: dict[tuple[str, str], int] = {}  # a source's place is its own for each figure
    for r in got:
        by[(r["i"], r["e"])][r["src"]].append(r)
        rank[(r["i"], r["src"])] = r["rk"] or 99
    out = {}
    cutoff = today - timedelta(days=RECENT_DAYS)
    for k, srcs in by.items():
        ranked = sorted(srcs, key=lambda s: rank.get((k[0], s), 99))
        fresh = [s for s in ranked if srcs[s][-1]["d"] >= cutoff] or ranked
        pick = fresh[0]
        # a lower-ranked source wins when the first has stopped well behind it (the OECD's EU prices
        # end in December 2025; Eurostat and the World Bank go on)
        newest = max(fresh, key=lambda s: srcs[s][-1]["d"])
        if srcs[newest][-1]["d"] > srcs[pick][-1]["d"] + timedelta(days=STALE_GAP_DAYS):
            pick = newest
        # one rhythm: Australia's prices came by the quarter until 2025 and come by the month since
        same = [p for p in srcs[pick] if p["f"] == srcs[pick][-1]["f"]]
        out[k] = same if len(same) > 1 else srcs[pick]
    return out


def _year_before(pts: list[dict]) -> dict | None:
    last = pts[-1]["d"]
    want = last.replace(year=last.year - 1)
    return next((p for p in reversed(pts) if p["d"] == want), None)


def _change(kind: str, now: float, before: float | None) -> float | None:
    if before is None:
        return None
    if kind == "pct":  # of a figure that can be below nothing (a balance, a change in stocks) a percentage says nothing
        return round(100 * (now / before - 1), 3) if before > 0 and now >= 0 else None
    return round(now - before, 4)


def _pick(fig: dict, pts: dict, entity: str, today: date) -> tuple[str, list[dict]] | None:
    cutoff = today - timedelta(days=RECENT_DAYS)
    tried = [(i, pts.get((i, entity))) for i in fig.get("use") or []]
    tried = [(i, p) for i, p in tried if p and (p[-1]["f"] == "A" or p[-1]["d"] >= today - timedelta(days=STOPPED_DAYS))]
    for i, p in tried:
        if p and p[-1]["d"] >= cutoff:
            return i, p
    return next(((i, p) for i, p in tried if p), None)


def next_releases(today: date) -> dict[tuple[str, str], dict]:
    """{(country, indicator): the soonest release on or after today} from release_calendar.yaml."""
    out: dict[tuple[str, str], dict] = {}
    for r in catalogue.release_calendar():
        try:
            d = date.fromisoformat(str(r.get("date")))
        except ValueError:
            continue
        k = (r.get("country"), r.get("indicator"))
        if d >= today and (k not in out or d < date.fromisoformat(out[k]["date"])):
            out[k] = {"date": d.isoformat(), "title": r.get("title"), "period": r.get("period"),
                      "estimated": bool(r.get("estimated")), "url": r.get("url")}
    return out


def _meta(q: Rows, inds: list[str]) -> dict[str, dict]:
    if not inds:
        return {}
    return {r["indicator_id"]: r for r in q("""SELECT indicator_id, name, CASE unit WHEN '%' THEN 'percent' ELSE unit END AS unit, decimals, frequency FROM indicators
                                                WHERE indicator_id IN (SELECT unnest(?))""", [inds])}


def _sources(q: Rows) -> dict[str, str]:
    try:
        return {r["source_id"]: r["n"] for r in q("SELECT source_id, coalesce(short_name, name) AS n FROM sources")}
    except Exception:  # noqa: BLE001 - an older warehouse without short names
        return {}


def now(q: Rows, entity: str, today: date | None = None) -> dict:
    """One country's card: groups of figures, each with its latest value and what it is set against."""
    today = today or date.today()
    figs = figures()
    inds = list(dict.fromkeys(i for f in figs for i in f.get("use") or []))
    pts = _points(q, inds, [entity], today)
    meta, names, cal = _meta(q, inds), _sources(q), next_releases(today)
    groups: dict[str, list[dict]] = {}
    missing = []
    for f in figs:
        got = _pick(f, pts, entity, today)
        if not got:
            missing.append({"id": f["id"], "label": f["label"], "group": f["group"]})
            continue
        ind, p = got
        last, prev, ago = p[-1], (p[-2] if len(p) > 1 else None), _year_before(p)
        m = meta.get(ind, {})
        groups.setdefault(f["group"], []).append({
            "id": f["id"], "label": f["label"], "key": bool(f.get("key")), "indicator_id": ind,
            "good": str(f["good"]) if f.get("good") is not None else None,
            "name": m.get("name") or ind, "unit": m.get("unit") or "", "decimals": m.get("decimals"), "freq": last["f"],
            "latest": {"period": last["p"], "value": last["v"]},
            "previous": {"period": prev["p"], "value": prev["v"]} if prev else None,
            "change": _change(f.get("change", "pt"), last["v"], prev["v"] if prev else None), "change_kind": f.get("change", "pt"),
            "year_ago": {"period": ago["p"], "value": ago["v"]} if ago else None,
            "change_year": _change(f.get("change", "pt"), last["v"], ago["v"] if ago else None),
            "spark": [[x["p"], x["v"]] for x in p[-24:]],
            "source_id": last["src"], "source": names.get(last["src"], last["src"]),
            "stale": last["d"] < today - timedelta(days=RECENT_DAYS),
            "next": cal.get((entity, f.get("calendar"))) if f.get("calendar") else None,
        })
    return {"entity": entity, "groups": [{"name": g, "figures": fs} for g, fs in groups.items()], "missing": missing,
            "count": sum(len(fs) for fs in groups.values())}


def set_members(q: Rows, s: dict) -> list[str]:
    """The countries of a World grid set: listed ids, a group's current members, or every country."""
    if s.get("all"):
        return [r["entity_id"] for r in q("SELECT entity_id FROM entities WHERE type = 'country' AND (valid_to IS NULL)")]
    if s.get("group"):
        return [r["member_id"] for r in q("""SELECT DISTINCT member_id FROM memberships WHERE group_id = ?
                                              AND (valid_to IS NULL OR valid_to >= current_date)""", [s["group"]])]
    return list(s.get("ids") or [])


def grid(q: Rows, set_name: str | None = None, ids: list[str] | None = None, cols: list[str] | None = None,
         today: date | None = None) -> dict:
    """Every country of a set (or the ids given) against the chosen figures (default: the grid ones)."""
    today = today or date.today()
    figs = figures()
    sets = catalogue.economy_now()["sets"]
    chosen = next((s for s in sets if s["name"] == set_name), sets[0] if sets else {"ids": []})
    members = ids or set_members(q, chosen)
    by_id = {f["id"]: f for f in figs}
    use = [by_id[c] for c in (cols or []) if c in by_id] or [f for f in figs if f.get("grid")]
    inds = list(dict.fromkeys(i for f in use for i in f.get("use") or []))
    pts = _points(q, inds, members, today)
    meta, srcs = _meta(q, inds), _sources(q)
    names = {r["entity_id"]: r["n"] for r in q("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
                                                   WHERE entity_id IN (SELECT unnest(?))""", [members])}
    rows = []
    for e in members:
        if e not in names:
            continue
        cells = {}
        for f in use:
            got = _pick(f, pts, e, today)
            if got:
                ind, p = got
                ago = _year_before(p)
                cells[f["id"]] = {"value": p[-1]["v"], "period": p[-1]["p"], "indicator_id": ind,
                                  "change": _change(f.get("change", "pt"), p[-1]["v"], p[-2]["v"] if len(p) > 1 else None),
                                  "change_year": _change(f.get("change", "pt"), p[-1]["v"], ago["v"] if ago else None),
                                  "spark": [[x["p"], x["v"]] for x in p[-13:]],
                                  "source": srcs.get(p[-1]["src"], p[-1]["src"]),
                                  "stale": p[-1]["d"] < today - timedelta(days=RECENT_DAYS)}
        rows.append({"entity_id": e, "name": names[e], "cells": cells})
    columns = [{"id": f["id"], "label": f["label"], "group": f["group"], "change_kind": f.get("change", "pt"),
                "good": str(f["good"]) if f.get("good") is not None else None,
                "unit": next((meta[i]["unit"] for i in f.get("use") or [] if i in meta), ""),
                "decimals": next((meta[i]["decimals"] for i in f.get("use") or [] if i in meta), 1)} for f in use]
    return {"set": chosen.get("name"), "sets": [s["name"] for s in sets], "columns": columns, "rows": rows,
            "figures": [{"id": f["id"], "label": f["label"], "group": f["group"]} for f in figs]}
