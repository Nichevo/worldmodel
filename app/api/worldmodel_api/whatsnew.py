"""What is new for you: the Briefing's "Since you last looked" strip, the Records board and On this day.

* Visits: the last time the Briefing was opened (user visits.json). A visit within 30 minutes of the
  one before is the same visit, so "since you last looked" keeps meaning the visit before this one.
* Figures out: each economic figure of the key countries (contract economy_now.yaml) remembers the
  period it last had and when a newer one was first seen (user figures_seen.json). A figure is "out
  since" a time when its newest period was first seen after it. Each is set against what the app
  expected: its own statistical forecast one step on from the figures before (the same forecast the
  history pop-up draws), with the 80% range. Outside the range is a surprise; a policy rate that moved
  when the forecast said it would stay (or moved the other way) is one too.
* Records: series whose latest figure is the highest or lowest ever (with ten years or more before
  it) or the highest or lowest in ten years. Daily and weekly figures count only on their latest
  point, so a market setting records every day still makes one row. Each record remembers when it
  was first seen (user records_seen.json), so the Briefing can count the new ones.
* On this day: events from the events list that started on today's day and month in past years.
"""

from __future__ import annotations

import functools
import math
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

from worldmodel_contract import forecast as statforecast
from worldmodel_contract import relations
from worldmodel_contract.queries import period_label

from worldmodel_api import userdata

Rows = Callable[..., list[dict]]
SAME_VISIT = timedelta(minutes=30)
KEY_DEFAULT = ["NZL", "AUS", "USA", "GBR"]
# Economy figures checked for "out since" (ids in economy_now.yaml), in the order shown.
FIGURES = ("cpi", "core", "unemp", "gdp_q", "rate", "tb", "emp_change", "wage_growth", "retail", "ip", "hpi", "bci", "cci", "petrol")
RATE_FIGURES = {"rate"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def _parse(s: str | None) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(s))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


# ============================================================================= visits
def visit(now: datetime | None = None, note: bool = True) -> dict:
    """{"last": this visit, "previous": the visit before (None the first time)}. With note=False only reads."""
    now = now or _now()
    with userdata._lock:
        v = userdata._read_json("visits.json", {})
        last = _parse(v.get("last"))
        if note:
            if last is None or now - last > SAME_VISIT:
                v["previous"] = v.get("last")
            v["last"] = _iso(now)
            userdata._write_json("visits.json", v)
    return {"last": v.get("last"), "previous": v.get("previous")}


def since_of(days: int | None, now: datetime | None = None) -> str:
    """The time "since" stands for: the visit before this one, else `days` (default 7) back."""
    now = now or _now()
    if days is None:
        prev = _parse(visit(now, note=False).get("previous"))
        if prev:
            return _iso(prev)
        days = 7
    return _iso(now - timedelta(days=days))


# ============================================================================= first seen
def _first_seen(name: str, current: dict[str, str], now: datetime | None = None) -> dict[str, str]:
    """{key: when its current value was first seen} for a user file of seen values. A key seen for the first time
    ever counts as seen long ago when the file is new (so the first visit doesn't call everything new)."""
    now = now or _now()
    with userdata._lock:
        got = userdata._read_json(name, {})
        fresh_file = not got
        seen = got.get("seen", {})
        changed = False
        for k, val in current.items():
            old = seen.get(k)
            if old and old.get("v") == val:
                continue
            seen[k] = {"v": val, "at": "2000-01-01T00:00:00+00:00" if fresh_file or (old is None and got.get("started") is None)
                       else _iso(now)}
            changed = True
        if changed or fresh_file:
            got = {"started": got.get("started") or _iso(now), "seen": seen}
            userdata._write_json(name, got)
    return {k: seen[k]["at"] for k in current if k in seen}


# ============================================================================= figures out
def expected(values: list[float], unit: str | None) -> dict | None:
    """The app's forecast of the next figure from these (oldest first): mean and 80% range, or None."""
    vals = [v for v in values if v is not None and math.isfinite(v)][-120:]
    try:
        out = statforecast.forecast(list(range(len(vals))), vals, 1, unit)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    p = (out.get("points") or [None])[0]
    if not p:
        return None
    return {"mean": p["mean"], "lo": p.get("lo80"), "hi": p.get("hi80"), "model": out.get("model")}


def surprise(value: float, before: float, exp: dict | None, rate: bool = False) -> str | None:
    """'above' / 'below' the 80% range, 'cut' / 'raised' for a policy rate move not foreseen, else None."""
    if not exp:
        return None
    if rate:
        move, want = value - before, exp["mean"] - before
        if abs(move) > 1e-9 and (abs(want) < abs(move) / 2 or (want > 0) != (move > 0)):
            return "cut" if move < 0 else "raised"
        return None
    if exp.get("hi") is not None and value > exp["hi"]:
        return "above"
    if exp.get("lo") is not None and value < exp["lo"]:
        return "below"
    return None


def figures_out(q: Rows, keys: list[str], since: str, today: date | None = None, now: datetime | None = None) -> list[dict]:
    """The key countries' economic figures with a new period first seen after `since`, newest first, each with
    what the app expected and whether it was a surprise."""
    from worldmodel_api import economy

    today = today or date.today()
    by_id = {f["id"]: f for f in economy.figures()}
    picks = [by_id[i] for i in FIGURES if i in by_id]
    inds = list(dict.fromkeys(i for f in picks for i in f["use"]))
    pts = economy._points(q, inds, keys, today)
    meta = economy._meta(q, inds)
    names = {r["entity_id"]: r["n"] for r in q("""SELECT entity_id, coalesce(short_name, name) AS n FROM entities
                                                   WHERE entity_id IN (SELECT unnest(?))""", [keys])}
    found = []
    for e in keys:
        for f in picks:
            got = economy._pick(f, pts, e, today)
            if not got or len(got[1]) < 2 or got[1][-1]["f"] == "A":
                continue
            found.append((e, f, *got))
    seen = _first_seen("figures_seen.json", {f"{e}|{f['id']}": p[-1]["p"] for e, f, _i, p in found}, now)
    out = []
    for e, f, ind, p in found:
        at = seen.get(f"{e}|{f['id']}", "")
        if at <= since:
            continue
        unit = meta.get(ind, {}).get("unit", "")
        last, prev = p[-1], p[-2]
        exp = expected([r["v"] for r in p[:-1]], unit)
        out.append({"entity_id": e, "name": names.get(e, e), "figure": f["id"], "label": f["label"], "indicator_id": ind,
                    "period": last["p"], "value": last["v"], "before": prev["v"], "before_period": prev["p"], "seen_at": at,
                    "unit": unit, "decimals": meta.get(ind, {}).get("decimals", 1),
                    "expected": exp, "surprise": surprise(last["v"], prev["v"], exp, f["id"] in RATE_FIGURES)})
    out.sort(key=lambda r: (r["surprise"] is None, r["seen_at"]), reverse=False)
    return out


# ============================================================================= records
RECORD_KINDS = ("high", "low", "high10", "low10")
RECORD_NAMES = {"high": "Highest ever", "low": "Lowest ever", "high10": "Highest in 10 years", "low10": "Lowest in 10 years"}
# How recent the latest figure must be for its record to be news, by frequency (days).
RECENT = {"D": 10, "B": 10, "W": 21, "M": 75, "Q": 160, "A": 730}


def records(q: Rows, entities: list[str] | None, today: date | None = None, limit: int = 400) -> list[dict]:
    """Series whose latest figure is a record: highest or lowest ever (ten years or more of figures before it) or
    in the last ten years. entities=None looks at every country and group (slower). A year, quarter or month that is
    not over yet is left out: half a year's rain is no record low."""
    today = today or date.today()
    where = "AND s.entity_id IN (SELECT unnest(?))" if entities is not None else ""
    params: list = [entities] if entities is not None else []
    oldest = today - timedelta(days=max(RECENT.values()) + 31)
    got = q(f"""
        WITH b AS (
            SELECT s.indicator_id AS i, s.entity_id AS e, s.period_start AS d, s.freq AS f, s.value AS v,
                   {period_label('s.')} AS p
            FROM series s JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
            WHERE s.breakdown = '' AND s.variant = 'central' AND s.status = 'E' AND isfinite(s.value) {where}
              AND NOT (s.freq = 'A' AND year(s.period_start) >= {today.year})
              AND NOT (s.freq = 'M' AND s.period_start >= DATE '{today.replace(day=1).isoformat()}')
              AND NOT (s.freq = 'Q' AND s.period_start >= DATE '{date(today.year, 3 * ((today.month - 1) // 3) + 1, 1).isoformat()}')
            QUALIFY row_number() OVER (PARTITION BY s.indicator_id, s.entity_id, s.period_start ORDER BY r.rank) = 1),
        l AS (SELECT i, e, max(d) AS ld FROM b GROUP BY i, e HAVING max(d) >= ?),
        j AS (SELECT b.*, l.ld FROM b JOIN l USING (i, e)),
        a AS (SELECT i, e, any_value(ld) AS ld, any_value(f) AS f, max(v) FILTER (WHERE d = ld) AS lv,
                     max(p) FILTER (WHERE d = ld) AS lp, min(d) AS first_d,
                     max(v) FILTER (WHERE d < ld) AS pmax, min(v) FILTER (WHERE d < ld) AS pmin,
                     max(v) FILTER (WHERE d < ld AND d >= ld - INTERVAL 10 YEAR) AS pmax10,
                     min(v) FILTER (WHERE d < ld AND d >= ld - INTERVAL 10 YEAR) AS pmin10
              FROM j GROUP BY i, e),
        r AS (SELECT * FROM a WHERE first_d <= ld - INTERVAL 10 YEAR
              AND (lv > pmax OR lv < pmin OR lv > pmax10 OR lv < pmin10))
        SELECT r.i, r.e, r.ld, r.f, r.lv, r.lp, r.first_d, r.pmax, r.pmin, r.pmax10, r.pmin10,
               max(j.d) FILTER (WHERE j.d < r.ld AND j.v >= r.lv) AS last_hi,
               max(j.d) FILTER (WHERE j.d < r.ld AND j.v <= r.lv) AS last_lo,
               list(j.v ORDER BY j.d) FILTER (WHERE j.d >= r.ld - INTERVAL 10 YEAR) AS spark
        FROM r JOIN j ON j.i = r.i AND j.e = r.e
        GROUP BY ALL""", [*params, oldest])
    out = []
    for g in got:
        ld = g["ld"] if isinstance(g["ld"], date) else date.fromisoformat(str(g["ld"])[:10])
        if (today - ld).days > RECENT.get(g["f"], 730):
            continue
        lv = g["lv"]
        kind = ("high" if lv > g["pmax"] else "low" if lv < g["pmin"]
                else "high10" if g["pmax10"] is not None and lv > g["pmax10"] else "low10")
        then = g["last_hi"] if kind == "high10" else g["last_lo"] if kind == "low10" else None
        spark = g["spark"] or []
        out.append({"indicator_id": g["i"], "entity_id": g["e"], "period": g["lp"], "date": ld.isoformat(), "freq": g["f"],
                    "value": lv, "kind": kind, "kind_name": RECORD_NAMES[kind], "since": str(g["first_d"])[:4],
                    "last_time": str(then)[:10] if then else None, "spark": spark[-60:] if len(spark) > 60 else spark})
    out.sort(key=lambda r: r["date"], reverse=True)
    return out[:limit]


def fold_same(rs: list[dict]) -> list[dict]:
    """Records of one place that say the same thing once: people, men and women all at their highest is one row, with the
    others named under `also`. rs carry indicator_name (relations.built_from judges by names and ids)."""
    out: list[dict] = []
    kept: dict[tuple, list[dict]] = {}
    for r in rs:
        key = (r["entity_id"], r["kind"][:3], r["freq"])
        twin = next((k for k in kept.get(key, []) if _same_thing(k["indicator_id"], k["indicator_name"], r["indicator_id"], r["indicator_name"])), None)
        if twin:
            if r["indicator_name"] not in twin["also"]:
                twin["also"].append(r["indicator_name"])
            continue
        r = {**r, "also": []}
        kept.setdefault(key, []).append(r)
        out.append(r)
    return out


# Two figures that move together but are not one figure told twice: a record in each is worth its own line.
_NOT_A_COPY = ("a per-person figure and", "a share of GDP", "a ratio and", "length of life", "two measures of what a currency", "an index and")


@functools.lru_cache(maxsize=200_000)
def _same_thing(x: str, x_name: str, y: str, y_name: str) -> bool:
    why = relations.built_from(x, x_name, y, y_name)
    return why is not None and not why.startswith(_NOT_A_COPY)


def records_seen(rs: list[dict], scope: str = "key", now: datetime | None = None) -> list[dict]:
    """The records with when each was first seen (seen_at); one file per scope, so looking at every country first
    doesn't make the key countries' records look new."""
    # A daily or weekly series can set a new record day after day: it counts as new at most once a month.
    def mark(r: dict) -> str:
        return r["date"][:7] if r.get("freq") in ("D", "B", "W") else r["period"]
    seen = _first_seen(f"records_seen_{scope}.json", {f"{r['indicator_id']}|{r['entity_id']}|{r['kind']}": mark(r) for r in rs}, now)
    return [{**r, "seen_at": seen.get(f"{r['indicator_id']}|{r['entity_id']}|{r['kind']}", "")} for r in rs]


# ============================================================================= on this day
ON_THIS_DAY_KINDS = ("coup", "conflict", "election", "leader", "disaster", "earthquake", "storm", "treaty", "summit",
                     "crisis", "independence", "court", "un", "epidemic", "sanction", "protest", "trade_dispute")


def on_this_day(q: Rows, day: date | None = None, keys: list[str] | None = None, limit: int = 8) -> list[dict]:
    """Events that started on this day and month in past years: key countries first, then the biggest."""
    day = day or date.today()
    got = q("""SELECT e.entity_id, e.kind, e.title, e.start_date, e.deaths, n.short_name AS name
               FROM events e LEFT JOIN entities n USING (entity_id)
               WHERE month(e.start_date) = ? AND day(e.start_date) = ? AND year(e.start_date) < ?
                 AND e.precision = 'day' AND e.kind IN (SELECT unnest(?))
               ORDER BY e.start_date DESC LIMIT 400""", [day.month, day.day, day.year, list(ON_THIS_DAY_KINDS)])
    keys = keys or []
    got.sort(key=lambda r: (r["entity_id"] not in keys, -(r["deaths"] or 0), -int(str(r["start_date"])[:4])))
    out, titles = [], set()
    for r in got:
        t = (r["title"] or "").strip()
        if not t or t.lower() in titles:
            continue
        titles.add(t.lower())
        out.append({"year": int(str(r["start_date"])[:4]), "title": t, "kind": r["kind"], "entity_id": r["entity_id"],
                    "name": r["name"]})
        if len(out) >= limit:
            break
    out.sort(key=lambda r: r["year"])
    return out


# ============================================================================= Stress now moves
def stress_moves(since: str, min_move: float = 1.5, limit: int = 6) -> list[dict]:
    """Countries whose Stress now score moved at least min_move since the saved day nearest before `since`."""
    try:
        from worldmodel_api import stress
        saved = stress.load_saved()
    except Exception:  # noqa: BLE001 - no saved scores yet
        return []
    days = sorted(saved)
    if len(days) < 2:
        return []
    then_d = next((d for d in reversed(days) if d <= since[:10]), days[0])
    now_d = days[-1]
    if then_d == now_d:
        return []
    a, b = saved[then_d], saved[now_d]
    out = [{"entity_id": e, "before": a[e], "now": v, "change": round(v - a[e], 2), "from": then_d, "to": now_d}
           for e, v in b.items() if e in a and isinstance(v, (int, float)) and isinstance(a[e], (int, float))
           and abs(v - a[e]) >= min_move]
    out.sort(key=lambda r: -abs(r["change"]))
    return out[:limit]
