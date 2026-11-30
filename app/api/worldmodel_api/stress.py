"""Country stress now: one 0 to 10 score per country from things the app already gathers (deaths in
fighting, protests and riots, internet outages, travel advice, news volume against normal and
CrisisWatch), each part shown on its own, and a flag where three or more parts jump in the same
week. Parts, scales and weights are in contract catalogues/stress_now.yaml.

`compute` is pure (rows, news items and advisories passed in), so it can be tested; `STRESS`
keeps one answer per hour."""

from __future__ import annotations

import math
import re
import threading
import time
from collections import defaultdict
from datetime import date, timedelta
from typing import Callable

from worldmodel_contract import catalogue, osint

Rows = Callable[..., list[dict]]
UCDP = ("ucdp_ged", "ucdp_candidate")
SPIKE_WORDS = re.compile(r"\bup ([\d.]+) times\b")


def _safe(rows: Rows, sql: str, params: list | None = None) -> list[dict]:
    try:
        return rows(sql, params or [])
    except Exception:  # noqa: BLE001 - a warehouse without the table answers empty
        return []


def _d(v) -> date | None:
    if v is None:
        return None
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def part_score(part: dict, value) -> float:
    """A part's value on its own 0-10 scale."""
    if value is None:
        return 0.0
    if part.get("scale") == "steps":
        steps = {str(k): float(v) for k, v in (part.get("steps") or {}).items()}
        return steps.get(str(value), 0.0)
    v = max(0.0, float(value))
    cap = float(part.get("cap") or 1)
    return round(min(10.0, 10 * math.log10(1 + v) / math.log10(1 + cap)), 2)


class Counts:
    """Daily counts per country of deaths, protests and riots, outages and news, for windows."""

    def __init__(self) -> None:
        self.ucdp: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
        self.acled: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
        self.unrest: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
        self.outages: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
        self.news: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
        self.gdelt: dict[str, float] = {}

    @staticmethod
    def between(series: dict[date, float], lo: date, hi: date) -> float:
        return sum(v for d, v in series.items() if lo < d <= hi)

    def fighting(self, ent: str, lo: date, hi: date) -> float:
        return max(self.between(self.ucdp.get(ent, {}), lo, hi), self.between(self.acled.get(ent, {}), lo, hi))


def gather(rows: Rows, news_items: list[dict], since: date, today: date | None = None) -> Counts:
    c = Counts()
    for r in _safe(rows, """SELECT entity_id, day, source_id, kind, count(*) AS n, sum(coalesce(deaths, 0)) AS deaths
            FROM conflict_events WHERE day > ? AND entity_id IS NOT NULL GROUP BY 1, 2, 3, 4""", [since]):
        d = _d(r["day"])
        if not d:
            continue
        ent = r["entity_id"]
        if r["source_id"] in UCDP:
            c.ucdp[ent][d] += r["deaths"] or 0
        elif r["source_id"] == "acled":
            if r["kind"] in osint.VIOLENCE:
                c.acled[ent][d] += r["deaths"] or 0
            elif r["kind"] in ("protest", "riot"):
                c.unrest[ent][d] += r["n"]
    for r in _safe(rows, """SELECT entity_id, start_date AS day, count(*) AS n FROM events
            WHERE kind = 'outage' AND start_date > ? AND entity_id IS NOT NULL GROUP BY 1, 2""", [since]):
        d = _d(r["day"])
        if d:
            c.outages[r["entity_id"]][d] += r["n"]
    for i in news_items:
        d = _d(i.get("date"))
        if not d or d <= since:
            continue
        ents = i.get("entities") or []
        if i.get("source") == "gdelt":
            if today and d <= today - timedelta(days=7):
                continue
            m = i.get("ratio")
            if m is None and (hit := SPIKE_WORDS.search(i.get("headline") or "")):
                m = float(hit.group(1))
            for e in ents[:1]:
                if isinstance(m, (int, float)):
                    c.gdelt[e] = max(c.gdelt.get(e, 0.0), float(m))
            continue
        for e in ents[:3]:
            c.news[e][d] += 1
    return c


def _crisiswatch(rows: Rows) -> tuple[str | None, dict[str, str]]:
    got = _safe(rows, "SELECT entity_id, subkind, start_date FROM events WHERE kind = 'crisiswatch' AND start_date = "
                      "(SELECT max(start_date) FROM events WHERE kind = 'crisiswatch')")
    if not got:
        return None, {}
    return str(got[0]["start_date"])[:7], {r["entity_id"]: r["subkind"] for r in got}


def compute(rows: Rows, news_items: list[dict], advisories: dict | None, adv_changes: list[dict],
            today: date | None = None, cfg: dict | None = None, names: dict[str, str] | None = None) -> dict:
    cfg = cfg or catalogue.stress_now()
    parts = [p for p in cfg["parts"] if float(p.get("weight", 1)) > 0]
    days = cfg["window_days"]
    today = today or date.today()
    newest = _safe(rows, "SELECT max(day) AS d FROM conflict_events")
    fight_end = min(today, _d(newest[0]["d"]) or today) if newest and newest[0].get("d") else today
    c = gather(rows, news_items, min(today, fight_end) - timedelta(days=days + 7 + 35), today)
    cw_month, cw = _crisiswatch(rows)
    adv = (advisories or {}).get("countries") or {}
    week_ago = (today - timedelta(days=7)).isoformat()
    raised = {ch["entity"] for ch in adv_changes if str(ch.get("date", "")) > week_ago and (ch.get("to") or 0) > (ch.get("from") or 0)}

    def news_ratio(ent: str, end: date) -> float | None:
        s = c.news.get(ent)
        week = Counts.between(s, end - timedelta(days=7), end) if s else 0
        before = Counts.between(s, end - timedelta(days=35), end - timedelta(days=7)) / 4 if s else 0
        ratio = max(week / before if before >= 1 else (week if week >= 3 else 0), 0)
        g = c.gdelt.get(ent)
        best = max(ratio, g or 0)
        return best - 1 if best > 1 else 0.0

    def values(ent: str, end_fight: date, end: date) -> dict[str, float | str | None]:
        lo_f, lo = end_fight - timedelta(days=days), end - timedelta(days=days)
        lv = (adv.get(ent) or {}).get("strictest") or {}
        return {"fighting": c.fighting(ent, lo_f, end_fight), "unrest": Counts.between(c.unrest.get(ent, {}), lo_f, end_fight),
                "outages": Counts.between(c.outages.get(ent, {}), lo, end), "advisories": lv.get("level") if lv else None,
                "news": news_ratio(ent, end), "crisiswatch": cw.get(ent)}

    def weekly(series_fn: Callable[[date, date], float], end: date) -> tuple[float, float]:
        week = series_fn(end - timedelta(days=7), end)
        before = series_fn(end - timedelta(days=35), end - timedelta(days=7)) / 4
        return week, before

    def jumps(ent: str) -> list[str]:
        out = []
        for p in parts:
            j = p.get("jump") or {}
            pid = p["id"]
            if pid in ("fighting", "unrest", "outages"):
                end = fight_end if pid != "outages" else today
                fn = ((lambda lo, hi: c.fighting(ent, lo, hi)) if pid == "fighting"
                      else (lambda lo, hi, s=(c.unrest if pid == "unrest" else c.outages).get(ent, {}): Counts.between(s, lo, hi)))
                week, before = weekly(fn, end)
                if week >= float(j.get("min", 1)) and week >= float(j.get("ratio", 1.5)) * before:
                    out.append(pid)
            elif pid == "news":
                r = news_ratio(ent, today)
                if r is not None and r + 1 >= float(j.get("ratio", 2)) and Counts.between(c.news.get(ent, {}), today - timedelta(days=7), today) >= float(j.get("min", 3)):
                    out.append(pid)
            elif pid == "advisories" and ent in raised:
                out.append(pid)
            elif pid == "crisiswatch" and cw.get(ent) in (j.get("rating") or []) and cw_month and cw_month >= (today - timedelta(days=45)).isoformat()[:7]:
                out.append(pid)
        return out

    def score(vals: dict) -> float:
        tw = sum(float(p.get("weight", 1)) for p in parts) or 1
        return round(sum(float(p.get("weight", 1)) * part_score(p, vals.get(p["id"])) for p in parts) / tw, 1)

    ents = {e.entity_id for e in catalogue.entities().values() if e.type == "country" and not e.valid_to}
    seen = set(c.ucdp) | set(c.acled) | set(c.unrest) | set(c.outages) | set(c.news) | set(c.gdelt) | set(cw) | set(adv)
    rows_out = []
    for ent in sorted(ents & seen):
        now_v = values(ent, fight_end, today)
        then_v = values(ent, fight_end - timedelta(days=7), today - timedelta(days=7))
        then_v["advisories"], then_v["crisiswatch"] = now_v["advisories"], now_v["crisiswatch"]
        s_now, s_then = score(now_v), score(then_v)
        j = jumps(ent)
        rows_out.append({"entity_id": ent, "name": (names or {}).get(ent) or ent, "score": s_now, "week_change": round(s_now - s_then, 1),
                         "parts": {p["id"]: {"value": now_v.get(p["id"]), "score": part_score(p, now_v.get(p["id"]))} for p in parts},
                         "jumping": j, "together": len(j) >= cfg["together"]})
    rows_out.sort(key=lambda r: (-r["score"], r["entity_id"]))
    for i, r in enumerate(rows_out):
        r["rank"] = i + 1
    return {"day": today.isoformat(), "fighting_to": fight_end.isoformat(), "crisiswatch_month": cw_month, "window_days": days,
            "together": cfg["together"], "parts": [{k: p.get(k) for k in ("id", "name", "about", "weight", "scale", "cap")} for p in parts],
            "countries": rows_out}


class Stress:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.cache: tuple[float, str, dict] | None = None

    def get(self, rows: Rows, build: str = "") -> dict:
        with self.lock:
            if self.cache and time.time() - self.cache[0] < 3600 and self.cache[1] == build:
                return self.cache[2]
        from worldmodel_api import advisories, news

        names = {e.entity_id: e.short_name or e.name for e in catalogue.entities().values() if e.type == "country"}
        got = compute(rows, news.items(), advisories.ADVISORIES.world(on=False), advisories.ADVISORIES.changes(), names=names)
        with self.lock:
            self.cache = (time.time(), build, got)
        return got


STRESS = Stress()
