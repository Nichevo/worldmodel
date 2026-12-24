"""The Economy hub: the World now front page, a full economy page for every country and a board for
every economic figure (contract economy_now.yaml).

* world(): headline tiles (world growth, the middle country's inflation, central banks cutting or
  raising in the last six months, Brent oil), the latest monthly figures out for the key countries,
  and what is coming up in the release calendar.
* country(): the Economy now card's groups, each with findings written from the data (where the
  figure stands against its own past, a year ago, the 2% mark for inflation, two falls in a row for
  GDP) and its rank among the country's peers, plus links to the app's related pages.
* board(): one figure for every country of a set over the last months or years: a heat table, the
  share of countries above a line over time, and the biggest moves on a year.
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median

from worldmodel_contract import catalogue

from worldmodel_api.economy import (
    RECENT_DAYS,
    Rows,
    _change,
    _meta,
    _pick,
    _points,
    _sources,
    _year_before,
    figures,
    next_releases,
    now,
    set_members,
)

KEY = ["NZL", "AUS", "USA", "GBR", "eu", "euro-area", "JPN", "CHN", "CAN"]

# Related pages for each group of the country page ({e} = the country's id). Links only: those pages
# stay where they are.
LINKS: dict[str, list[tuple[str, str]]] = {
    "GDP": [("Recession odds", "/outlook?tab=recession&country={e}"), ("Statistical forecast", "/forecasts?tab=stat&e={e}&ind=gdp_growth")],
    "Output by industry": [("Sectors", "/sectors?tab=country&country={e}")],
    "Labour": [("Country page: people", "/entity/{e}#people")],
    "Prices": [("Commodity prices", "/sectors?tab=prices")],
    "Money and credit": [("Debt cycles", "/entity/{e}#debtcycle"), ("Financial crises", "/crises")],
    "Trade": [("Flows in and out", "/entity/{e}#flows"), ("Commodity links", "/entity/{e}#commodity-links")],
    "Currency": [("Currencies", "/currencies"), ("Currency card", "/entity/{e}#currency")],
    "Government": [("Episodes", "/episodes"), ("Long history: debt cycles", "/long?tab=bigcycles")],
    "Housing": [("Regions inside the country", "/regions?country={e}")],
    "Markets": [("Markets", "/sectors?tab=markets")],
}

GROUP_FOR = {"OECD": "OECD", "eu": "EU", "asean": "ASEAN"}


def _fmt(v: float | None, unit: str = "", dec: int | None = 1) -> str:
    if v is None:
        return "–"
    d = 1 if dec is None else max(0, min(2, dec))
    s = f"{v:,.{d}f}"
    return f"{s}%" if unit in ("%", "percent") or unit.startswith("% ") else s


def _ordinal(n: int) -> str:
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def _good_rank(good: str | None, vals: dict[str, float], entity: str) -> tuple[int, int] | None:
    """(rank, of) with 1 = best, where the figure has a better direction."""
    if entity not in vals or not good or len(vals) < 5:
        return None
    if good == "up":
        key = lambda e: -vals[e]
    elif good == "down":
        key = lambda e: vals[e]
    else:
        try:
            t = float(good)
        except ValueError:
            return None
        key = lambda e: abs(vals[e] - t)
    order = sorted(vals, key=key)
    return order.index(entity) + 1, len(order)


def peers_of(q: Rows, entity: str) -> tuple[str, list[str]]:
    """The set a country is compared with: the OECD for members, else G20 and key, else every country."""
    sets = {s["name"]: s for s in catalogue.economy_now()["sets"]}
    for name in ("OECD", "G20 and key"):
        s = sets.get(name)
        if s:
            m = set_members(q, s)
            if entity in m:
                return name, m
    s = sets.get("Every country")
    return ("every country", set_members(q, s)) if s else ("", [])


def findings(f: dict, rank: tuple[int, int] | None, peer_name: str) -> list[str]:
    """Sentences about one figure, from its own numbers."""
    out = []
    unit, dec = f["unit"], f["decimals"]
    v = f["latest"]["value"]
    pts = [p[1] for p in f.get("spark") or []]
    if f["id"] in ("cpi", "core", "hicp"):
        side = "above" if v > 3 else "below" if v < 1 else "inside"
        out.append(f"{f['label']} is {_fmt(v, unit, dec)}, {side} the 1–3% band most central banks aim for"
                   + (f"; it was {_fmt(f['year_ago']['value'], unit, dec)} a year before." if f.get("year_ago") else "."))
    if f["id"] == "gdp_q" and len(pts) >= 2 and pts[-1] < 0 and pts[-2] < 0:
        out.append("GDP has fallen two quarters in a row (a common rule of thumb for a recession).")
    if len(pts) >= 8 and f["id"] not in ("cpi_index",):
        hi, lo = max(pts), min(pts)
        if v >= hi > lo:
            out.append(f"{f['label']}: the highest in the last {len(pts)} {_per(f['freq'])}.")
        elif v <= lo and hi > lo:
            out.append(f"{f['label']}: the lowest in the last {len(pts)} {_per(f['freq'])}.")
    cy = f.get("change_year")
    if cy is not None and f["change_kind"] == "pt" and abs(cy) >= 1 and f["id"] in ("unemp", "rate", "bond", "cpi", "gdp_y", "debt"):
        out.append(f"{f['label']}: {'up' if cy > 0 else 'down'} {abs(cy):.1f} points on a year before.")
    if rank:
        r, n = rank
        if r <= 3 or r > n - 3:
            out.append(f"{f['label']}: {_ordinal(r)} of {n} in {peer_name} (1st is best).")
    return out


def _per(freq: str) -> str:
    return {"M": "months", "Q": "quarters", "D": "readings"}.get(freq, "years")


def country(q: Rows, entity: str, today: date | None = None) -> dict:
    """A full economy page: the card's groups with findings, ranks among peers and links out."""
    today = today or date.today()
    card = now(q, entity, today)
    peer_name, peers = peers_of(q, entity)
    shown = [f for g in card["groups"] for f in g["figures"] if f.get("good")]
    by_id = {f["id"]: f for f in figures()}
    inds = list(dict.fromkeys(i for f in shown for i in by_id[f["id"]].get("use") or []))
    pts = _points(q, inds, peers, today) if peers else {}
    units = {i: m["unit"] or "" for i, m in _meta(q, inds).items()}
    cutoff = today - timedelta(days=RECENT_DAYS)
    ranks: dict[str, tuple[int, int]] = {}
    for f in shown:
        vals = {}
        for e in peers:
            got = _pick(by_id[f["id"]], pts, e, today)
            # in the same unit only: petrol is in cents a litre here and dollars a gallon there
            if got and got[1][-1]["d"] >= cutoff and units.get(got[0]) == f["unit"]:
                vals[e] = got[1][-1]["v"]
        r = _good_rank(f.get("good"), vals, entity)
        if r:
            ranks[f["id"]] = r
    groups = []
    for g in card["groups"]:
        found = [s for f in g["figures"] for s in findings(f, ranks.get(f["id"]), peer_name)]
        groups.append({**g, "findings": found[:6],
                       "ranks": {k: {"rank": v[0], "of": v[1]} for k, v in ranks.items() if any(f["id"] == k for f in g["figures"])},
                       "links": [{"label": lb, "href": h.format(e=entity)} for lb, h in LINKS.get(g["name"], [])]})
    name = next((r["n"] for r in q("SELECT coalesce(short_name, name) AS n FROM entities WHERE entity_id = ?", [entity])), entity)
    top = [s for g in groups for s in g["findings"]][:5]
    return {"entity": entity, "name": name, "peers": peer_name, "count": card["count"], "groups": groups,
            "missing": card["missing"], "top": top}


def board(q: Rows, fig_id: str, set_name: str | None = None, periods: int = 24, line: float | None = None,
          today: date | None = None) -> dict | None:
    """One figure for every country of a set: rows of the last `periods` values, share above a line, biggest moves."""
    today = today or date.today()
    by_id = {f["id"]: f for f in figures()}
    f = by_id.get(fig_id)
    if not f:
        return None
    sets = catalogue.economy_now()["sets"]
    chosen = next((s for s in sets if s["name"] == set_name), sets[0])
    members = set_members(q, chosen)
    inds = list(f.get("use") or [])
    pts = _points(q, inds, members, today)
    meta = _meta(q, inds)
    names = {r["entity_id"]: r["n"] for r in q("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
                                                   WHERE entity_id IN (SELECT unnest(?))""", [members])}
    srcs = _sources(q)
    cutoff = today - timedelta(days=RECENT_DAYS)
    rows, freq_count = [], {}
    for e in members:
        got = _pick(f, pts, e, today) if e in names else None
        if not got or got[1][-1]["d"] < cutoff:
            continue
        ind, p = got
        freq = p[-1]["f"]
        freq_count[freq] = freq_count.get(freq, 0) + 1
        ago = _year_before(p)
        rows.append({"entity_id": e, "name": names[e], "indicator_id": ind, "freq": freq,
                     "points": [[x["p"], x["v"]] for x in p[-periods:]], "latest": {"period": p[-1]["p"], "value": p[-1]["v"]},
                     "change_year": _change(f.get("change", "pt"), p[-1]["v"], ago["v"] if ago else None),
                     "source": srcs.get(p[-1]["src"], p[-1]["src"])})
    freq = max(freq_count, key=freq_count.get) if freq_count else "A"
    # Columns: the periods of the most common frequency, newest last.
    cols = sorted({pt[0] for r in rows if r["freq"] == freq for pt in r["points"]})[-periods:]
    vals = [r["latest"]["value"] for r in rows]
    if line is None and vals:
        good = f.get("good")
        line = float(good) + 1 if good not in (None, "up", "down") else round(median(vals), 1)
    share = []
    for c in cols:
        here = [pt[1] for r in rows for pt in r["points"] if pt[0] == c]
        if len(here) >= 3 and line is not None:
            share.append([c, round(100 * sum(1 for v in here if v > line) / len(here), 1), len(here)])
    moves = sorted([r for r in rows if r["change_year"] is not None], key=lambda r: -abs(r["change_year"]))[:10]
    unit = next((meta[i]["unit"] for i in inds if i in meta), "")
    dec = next((meta[i]["decimals"] for i in inds if i in meta), 1)
    return {"figure": {"id": f["id"], "label": f["label"], "group": f["group"], "good": str(f["good"]) if f.get("good") is not None else None,
                       "change_kind": f.get("change", "pt"), "unit": unit, "decimals": dec, "indicators": inds},
            "set": chosen["name"], "sets": [s["name"] for s in sets], "freq": freq, "columns": cols, "rows": rows,
            "line": line, "share": share,
            "moves": [{"entity_id": r["entity_id"], "name": r["name"], "value": r["latest"]["value"], "change_year": r["change_year"]} for r in moves],
            "figures": [{"id": x["id"], "label": x["label"], "group": x["group"]} for x in figures()]}


def _movers(q: Rows, ind: str, today: date, months: int = 6) -> tuple[int, int, list[dict]]:
    """Central banks that cut or raised their policy rate in the last `months` months."""
    got = q("""SELECT entity_id AS e, period_start AS d, value AS v FROM series
               WHERE indicator_id = ? AND breakdown = '' AND variant = 'central' AND period_start >= ? AND isfinite(value)
               ORDER BY period_start""", [ind, today - timedelta(days=31 * (months + 2))])
    by: dict[str, list[tuple[date, float]]] = {}
    for r in got:
        by.setdefault(r["e"], []).append((r["d"], r["v"]))
    cut = raised = 0
    moves = []
    for e, p in by.items():
        if len(p) < 2 or p[-1][0] < today - timedelta(days=120):
            continue
        then = next((v for d, v in p if d >= p[-1][0] - timedelta(days=31 * months)), p[0][1])
        ch = p[-1][1] - then
        if ch < -0.01:
            cut += 1
        elif ch > 0.01:
            raised += 1
        if abs(ch) > 0.01:
            moves.append({"entity_id": e, "rate": p[-1][1], "change": round(ch, 2)})
    return cut, raised, moves


def _latest(q: Rows, ind: str, entity: str) -> list[dict]:
    return q("""SELECT period_start AS d, value AS v FROM series WHERE indicator_id = ? AND entity_id = ?
                AND breakdown = '' AND variant = 'central' AND isfinite(value) ORDER BY period_start DESC LIMIT 400""", [ind, entity])


def world(q: Rows, today: date | None = None) -> dict:
    """The World now front page."""
    today = today or date.today()
    tiles = []
    # the year and the one before it from the same source: the IMF and the World Bank both give the world's growth
    g = q("""WITH w AS (SELECT s.period_start AS d, s.value AS v, s.source_id AS src, coalesce(r.rank, 99) AS rk
                        FROM series s LEFT JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
                        WHERE s.indicator_id = 'gdp_growth' AND s.entity_id = 'world' AND s.freq = 'A' AND s.breakdown = ''
                          AND s.variant = 'central' AND isfinite(s.value) AND year(s.period_start) <= ?)
             SELECT d, any_value(v) AS v FROM w WHERE src = (SELECT src FROM w ORDER BY d DESC, rk LIMIT 1)
             GROUP BY d ORDER BY d DESC LIMIT 2""", [today.year])
    if g:
        tiles.append({"id": "world_growth", "label": f"World growth ({g[0]['d'].year})", "value": g[0]["v"], "unit": "%",
                      "note": f"{g[0]['v'] - g[1]['v']:+.1f} on {g[1]['d'].year}" if len(g) > 1 else "", "indicator": "gdp_growth",
                      "entity": "world"})
    by_id = {f["id"]: f for f in figures()}
    sets = {s["name"]: s for s in catalogue.economy_now()["sets"]}
    members = set_members(q, sets["G20 and key"]) if "G20 and key" in sets else KEY
    cpi = by_id.get("cpi")
    if cpi:
        pts = _points(q, cpi["use"], members, today)
        now_v, ago_v = [], []
        for e in members:
            got = _pick(cpi, pts, e, today)
            if got and got[1][-1]["d"] >= today - timedelta(days=200):
                now_v.append(got[1][-1]["v"])
                a = _year_before(got[1])
                if a:
                    ago_v.append(a["v"])
        if now_v:
            m = median(now_v)
            tiles.append({"id": "cpi_middle", "label": "Inflation, middle G20 country", "value": round(m, 1), "unit": "%",
                          "note": f"{m - median(ago_v):+.1f} in a year" if ago_v else "", "figure": "cpi"})
    cut, raised, moves = _movers(q, "bis_policy_rate_m", today)
    if cut or raised:
        tiles.append({"id": "rates", "label": "Central banks cutting / raising", "text": f"{cut} / {raised}", "note": "last 6 months",
                      "figure": "rate"})
    for ind, label in (("price_crude_brent", "Brent oil (US$ a barrel)"), ("mk_bitcoin", "Bitcoin (US$)")):
        p = _latest(q, ind, "world")
        if p:
            month = next((r["v"] for r in p if r["d"] <= p[0]["d"] - timedelta(days=28)), None)
            tiles.append({"id": ind, "label": label, "value": p[0]["v"], "unit": "", "indicator": ind, "entity": "world",
                          "note": f"{100 * (p[0]['v'] / month - 1):+.0f}% in a month" if month else ""})
    # The latest monthly or quarterly figures out for the key countries, newest first.
    names = {r["entity_id"]: r["n"] for r in q("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
                                                   WHERE entity_id IN (SELECT unnest(?))""", [KEY])}
    picks = [by_id[i] for i in ("cpi", "unemp", "gdp_q", "rate", "tb", "emp_change") if i in by_id]
    inds = list(dict.fromkeys(i for f in picks for i in f["use"]))
    pts = _points(q, inds, KEY, today)
    meta = _meta(q, inds)
    fresh = []
    for e in KEY:
        for f in picks:
            got = _pick(f, pts, e, today)
            if not got or len(got[1]) < 2 or got[1][-1]["f"] == "A" or got[1][-1]["d"] < today - timedelta(days=150):
                continue
            ind, p = got
            fresh.append({"entity_id": e, "name": names.get(e, e), "figure": f["id"], "label": f["label"], "indicator_id": ind,
                          "period": p[-1]["p"], "date": p[-1]["d"].isoformat(), "value": p[-1]["v"], "before": p[-2]["v"],
                          "change": _change(f.get("change", "pt"), p[-1]["v"], p[-2]["v"]), "change_kind": f.get("change", "pt"),
                          "unit": meta.get(ind, {}).get("unit", ""), "decimals": meta.get(ind, {}).get("decimals", 1)})
    fresh.sort(key=lambda r: r["date"], reverse=True)
    coming = sorted(({"date": v["date"], "title": v["title"], "entity_id": k[0], "estimated": v["estimated"]}
                     for k, v in next_releases(today).items() if v["date"] <= (today + timedelta(days=21)).isoformat()),
                    key=lambda r: r["date"])[:12]
    moves.sort(key=lambda m: -abs(m["change"]))
    more = {r["entity_id"]: r["n"] for r in q("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
                                                  WHERE entity_id IN (SELECT unnest(?))""", [[m["entity_id"] for m in moves[:12]]])}
    return {"tiles": tiles, "latest": fresh[:16], "coming": coming, "rate_moves": moves[:12], "key": KEY,
            "names": {**more, **names}}
