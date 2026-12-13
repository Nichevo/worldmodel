"""Watch anything: the watchlist's newer kinds of line on a figure, and watching a place.

Figure watches (kind "indicator") always had "above" and "below" a line. They now also have:
  move      the latest figure moved at least `threshold` per cent from the one before
  record    the latest figure is the highest or lowest on record (ten years or more of figures)
  surprise  the latest figure came out outside the 80% range of the app's own forecast from the figures before
All of them read the latest two periods of the best-ranked source, whatever the frequency.

A place watch (kind "place") is a country, or a circle on the map (lat, lon, km), with checks:
  fighting  located fighting or unrest in the last 7 days, against its weekly usual over the year before
            (alerts at three or more and twice the usual)
  quakes    a magnitude 6 or more quake in the circle in the last 7 days (circles only)
  events    a coup, disaster, quake, storm, epidemic or internet outage in the country in the last 7 days
  crisis    CrisisWatch rated the country Deteriorated this month
  stress    the country's Stress now score rose 1.5 or more in a week
  signals   military planes or GPS interference over the country at twice its 30-day usual
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

from worldmodel_contract import local
from worldmodel_contract.geo import km as km_between
from worldmodel_contract.queries import period_label

from worldmodel_api import whatsnew

Rows = Callable[..., list[dict]]
FIGURE_OPS = ("above", "below", "move", "record", "surprise")
PLACE_CHECKS = ("fighting", "quakes", "events", "crisis", "stress", "signals")
DEFAULT_CHECKS = ("fighting", "quakes", "events", "crisis", "stress")
EVENT_KINDS = ("coup", "disaster", "earthquake", "storm", "epidemic", "outage")


def _safe(fn, default):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - one missing table or file never stops the watchlist
        return default


# ============================================================================= figures
def latest_points(rows: Rows, indicator: str, entity: str, n: int = 240) -> list[dict]:
    """The last n figures of the best-ranked source, oldest first: {p (label), v, d}."""
    got = rows(f"""SELECT {period_label('s.')} AS p, s.value AS v, s.period_start AS d
        FROM series s JOIN indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
        WHERE s.indicator_id = ? AND s.entity_id = ? AND s.breakdown = '' AND s.variant = 'central' AND s.status = 'E'
          AND isfinite(s.value)
        QUALIFY row_number() OVER (PARTITION BY s.period_start ORDER BY r.rank) = 1
        ORDER BY s.period_start DESC LIMIT ?""", [indicator, entity, n])
    return list(reversed(got))


def check_figure(w: dict, pts: list[dict], unit: str | None = None) -> dict:
    """State of a figure watch from its points (oldest first): value, period, alert and a line of text."""
    if not pts:
        return {"text": "No figures yet"}
    last = pts[-1]
    prev = pts[-2] if len(pts) > 1 else None
    v, op, x = last["v"], w.get("op", "above"), w.get("threshold")
    out = {"value": v, "period": last["p"], "date": str(last["d"])[:10]}
    num = f"{v:.4g} in {last['p']}"
    if op in ("above", "below"):
        now_ok = v > x if op == "above" else v < x
        before = prev is not None and (prev["v"] > x if op == "above" else prev["v"] < x)
        out.update(alert=now_ok and not before,
                   text=f"{num}, {'now ' if now_ok and not before else ''}{'above' if v > x else 'below'} {x:g}")
    elif op == "move":
        if prev is None or not prev["v"]:
            return {**out, "text": f"{num}; needs a figure before it"}
        ch = 100 * (v / prev["v"] - 1)
        out.update(alert=abs(ch) >= (x or 5), text=f"{num}, {ch:+.1f}% on {prev['p']}")
    elif op == "record":
        before = [p["v"] for p in pts[:-1]]
        if len(before) < 10:
            return {**out, "text": f"{num}; too few figures for records"}
        hi, lo = v > max(before), v < min(before)
        out.update(alert=hi or lo, text=f"{num}, {'the highest on record' if hi else 'the lowest on record' if lo else 'not a record'}")
    elif op == "surprise":
        if prev is None:
            return {**out, "text": f"{num}; needs figures before it"}
        exp = whatsnew.expected([p["v"] for p in pts[:-1]], unit)
        s = whatsnew.surprise(v, prev["v"], exp)
        rng = f" (expected {exp['mean']:.3g}, range {exp['lo']:.3g} to {exp['hi']:.3g})" if exp and exp.get("lo") is not None else ""
        out.update(alert=bool(s), expected=exp, text=f"{num}{', ' + s + ' the expected range' if s else ', as expected'}{rng}")
    return out


# ============================================================================= places
def _usual(weekly: list[int]) -> float:
    return sum(weekly) / len(weekly) if weekly else 0.0


def _fighting(rows: Rows, w: dict, today: date) -> dict | None:
    where, params = ("entity_id = ?", [w["entity"]]) if not w.get("km") else (
        "lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?", [w["lat"] - w["km"] / 111, w["lat"] + w["km"] / 111,
                                                         w["lon"] - w["km"] / (111 * max(0.1, math.cos(math.radians(w["lat"])))),
                                                         w["lon"] + w["km"] / (111 * max(0.1, math.cos(math.radians(w["lat"]))))])
    got = rows(f"""SELECT day, lat, lon, coalesce(deaths, 0) AS deaths FROM conflict_events
                   WHERE {where} AND day >= ? AND day <= ?""", [*params, today - timedelta(days=371), today])
    if w.get("km"):
        got = [r for r in got if r["lat"] is not None and km_between(w["lat"], w["lon"], r["lat"], r["lon"]) <= w["km"]]
    if not got:
        return None
    cut = today - timedelta(days=7)
    week = [r for r in got if r["day"] > cut]
    weeks = [0] * 52
    for r in got:
        if r["day"] <= cut:
            i = (cut - r["day"]).days // 7
            if i < 52:
                weeks[i] += 1
    usual = _usual(weeks)
    n, deaths = len(week), sum(r["deaths"] for r in week)
    return {"check": "fighting", "alert": n >= 3 and n >= 2 * max(usual, 0.5),
            "text": f"{n} fighting or unrest events in 7 days ({deaths} deaths); usually {usual:.1f} a week"}


def _quakes(w: dict, today: date) -> dict | None:
    if not w.get("km"):
        return None
    try:
        kept = json.loads((local.home() / "forecasts" / "quakes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    cut = datetime.combine(today - timedelta(days=7), datetime.min.time(), tzinfo=timezone.utc)
    near = []
    for q in (kept.get("quakes") or {}).values():
        try:
            t = datetime.fromisoformat(q["t"])
        except (KeyError, ValueError):
            continue
        if t >= cut and q.get("mag", 0) >= 6 and km_between(w["lat"], w["lon"], q["lat"], q["lon"]) <= w["km"]:
            near.append(q)
    big = max((q["mag"] for q in near), default=None)
    return {"check": "quakes", "alert": bool(near),
            "text": f"{len(near)} quakes M6+ in 7 days" + (f", largest M{big:.1f}" if big else "")}


def _events(rows: Rows, w: dict, today: date) -> dict | None:
    got = rows("""SELECT kind, title, start_date FROM events WHERE entity_id = ? AND kind IN (SELECT unnest(?))
                  AND start_date >= ? ORDER BY start_date DESC LIMIT 5""", [w["entity"], list(EVENT_KINDS), today - timedelta(days=7)])
    return {"check": "events", "alert": bool(got),
            "text": "; ".join(f"{r['title']} ({str(r['start_date'])[:10]})" for r in got[:3]) if got else "No coups, disasters or outages in 7 days"}


def _crisis(rows: Rows, w: dict, today: date) -> dict | None:
    got = rows("""SELECT subkind, title, start_date FROM events WHERE entity_id = ? AND kind = 'crisiswatch'
                  ORDER BY start_date DESC LIMIT 1""", [w["entity"]])
    if not got:
        return None
    r = got[0]
    month = str(r["start_date"])[:7]
    worse = "deterior" in (r.get("subkind") or "").lower() or "deterior" in (r.get("title") or "").lower()
    fresh = month >= (today - timedelta(days=40)).isoformat()[:7]
    return {"check": "crisis", "alert": worse and fresh, "text": f"CrisisWatch {month}: {r.get('subkind') or r.get('title')}"}


def _stress(w: dict, today: date) -> dict | None:
    got = [m for m in whatsnew.stress_moves((today - timedelta(days=7)).isoformat(), min_move=0, limit=10_000)
           if m["entity_id"] == w["entity"]]
    if not got:
        return None
    m = got[0]
    return {"check": "stress", "alert": m["change"] >= 1.5, "text": f"Stress now {m['before']:.1f} → {m['now']:.1f} in a week"}


def _signals(w: dict, today: date) -> dict | None:
    import sqlite3
    path = local.home() / "forecasts" / "signals.sqlite"
    if not path.exists():
        return None
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        out = []
        for sig, name in (("mil_planes", "military planes"), ("gps_jam_share", "GPS interference")):
            got = con.execute("SELECT day, value FROM signals WHERE entity = ? AND signal = ? AND day >= ? ORDER BY day",
                              [w["entity"], sig, (today - timedelta(days=31)).isoformat()]).fetchall()
            if len(got) < 8:
                continue
            last, before = got[-1][1], [v for _, v in got[:-1]]
            usual = sum(before) / len(before)
            out.append((name, last, usual, last >= 2 * usual and last > 0))
    finally:
        con.close()
    if not out:
        return None
    return {"check": "signals", "alert": any(a for *_, a in out),
            "text": "; ".join(f"{n} {v:.3g} (usual {u:.3g})" for n, v, u, _ in out)}


def check_place(rows: Rows, w: dict, today: date | None = None) -> dict:
    """A place watch's checks, each {check, alert, text}, and alert when any of them is."""
    today = today or date.today()
    checks = w.get("checks") or list(DEFAULT_CHECKS)
    found = []
    for c in checks:
        if c == "fighting":
            r = _safe(lambda: _fighting(rows, w, today), None) if (w.get("entity") or w.get("km")) else None
        elif c == "quakes":
            r = _safe(lambda: _quakes(w, today), None)
        elif not w.get("entity"):
            r = None
        elif c == "events":
            r = _safe(lambda: _events(rows, w, today), None)
        elif c == "crisis":
            r = _safe(lambda: _crisis(rows, w, today), None)
        elif c == "stress":
            r = _safe(lambda: _stress(w, today), None)
        elif c == "signals":
            r = _safe(lambda: _signals(w, today), None)
        else:
            r = None
        if r:
            found.append(r)
    hits = [r for r in found if r["alert"]]
    text = "; ".join(r["text"] for r in hits) if hits else (f"Quiet: {len(found)} check{'' if len(found) == 1 else 's'}, nothing unusual in 7 days"
                                                             if found else "Nothing to check yet for this place")
    return {"alert": bool(hits), "checks": found, "text": text, "date": today.isoformat() if hits else None}


def clean_place(d: dict) -> dict:
    """The parts of a new place watch, checked."""
    out: dict = {}
    if d.get("entity"):
        out["entity"] = " ".join(str(d["entity"]).split())[:40]
    if d.get("lat") not in (None, "") and d.get("lon") not in (None, ""):
        lat, lon, km = float(d["lat"]), float(d["lon"]), float(d.get("km") or 300)
        if not (-90 <= lat <= 90 and -180 <= lon <= 360 and 1 <= km <= 3000):
            raise ValueError("lat -90 to 90, lon -180 to 180, km 1 to 3000")
        out.update(lat=round(lat, 4), lon=round(((lon + 180) % 360) - 180, 4), km=round(km))
    if not out:
        raise ValueError("Pick a country or a spot on the map")
    checks = [c for c in (d.get("checks") or DEFAULT_CHECKS) if c in PLACE_CHECKS]
    out["checks"] = checks or list(DEFAULT_CHECKS)
    out["name"] = " ".join(str(d.get("name") or "").split())[:80] or None
    return out
