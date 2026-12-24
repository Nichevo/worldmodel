"""Country stress now: one 0 to 10 score per country from things the app already gathers, made of 20
parts in five groups (contract catalogues/stress_now.yaml):

    violence     deaths in fighting, fighting next door, coups
    unrest       protests and riots, internet outages, elections, CrisisWatch, travel advice
    money        staple food prices, inflation and currency, fuel prices, export price crash, recession
    nature       drought, heat, floods and storms, earthquakes
    people       refugees arriving, news volume, Wikipedia attention

The counts (deaths, protests, outages, news, attention) and ratings (CrisisWatch, travel advice) are
read here; the rest are the pressures of What comes before fighting (pressures.py), on their own
"unusual for this country" score times 2.5. The score is the weighted mean of the parts, so each part
adds weight x score / total weight points and the points add up to the score: every row carries
each part's figure, its 0-10 score, its points, and whether it jumped this week, so the page can
show where the score comes from.

Over time:
    weeks    the last 26 weekly scores, worked out from the data held (travel advice and attention
             as they are now), with the daily saved scores in their place where kept
    past     a monthly score per country back to `past_from`, from the parts that have a past
             (not travel advice, news or attention), for the Past view and any month's breakdown

`compute` and `past` are pure (rows, news, advisories, the pressures panel passed in), so they can be
tested; `STRESS` keeps one answer per hour and saves the day's scores to <data>/stress/daily.json."""

from __future__ import annotations

import bisect
import json
import logging
import math
import re
import threading
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from worldmodel_contract import catalogue, local, osint
from worldmodel_api import busy

log = logging.getLogger(__name__)
Rows = Callable[..., list[dict]]
UCDP = ("ucdp_ged", "ucdp_candidate")
SPIKE_WORDS = re.compile(r"\bup ([\d.]+) times\b")
ORIGINAL = ("fighting", "unrest", "outages", "advisories", "news", "crisiswatch")  # Settings > stress_parts = original
WEEKS = 26
KEEP_DAYS = 3650
PRESSURE_X = 2.5   # a pressure score (0-4) times this is its 0-10 score
ADVICE = ["no level", "normal", "caution", "reconsider travel", "do not travel"]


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


def mk(d: date) -> int:
    return d.year * 12 + d.month - 1


def ym(k: int) -> str:
    return f"{k // 12}-{k % 12 + 1:02d}"


def part_score(part: dict, value) -> float:
    """A part's value on its own 0-10 scale (pressure parts take the pressure score, 0-4)."""
    if value is None:
        return 0.0
    if part.get("scale") == "steps":
        steps = {str(k): float(v) for k, v in (part.get("steps") or {}).items()}
        return steps.get(str(value), 0.0)
    if part.get("scale") == "pressure":
        return round(min(10.0, max(0.0, float(value)) * PRESSURE_X), 2)
    v = max(0.0, float(value))
    cap = float(part.get("cap") or 1)
    return round(min(10.0, 10 * math.log10(1 + v) / math.log10(1 + cap)), 2)


def how(part: dict) -> str:
    """How a part's figure becomes 0 to 10, in words."""
    sc = part.get("scale")
    if sc == "steps":
        steps = part.get("steps") or {}
        words = {str(k): (ADVICE[int(k)] if part["id"] == "advisories" and str(k).isdigit() and int(k) < len(ADVICE) else str(k).replace("_", " "))
                 for k in steps}
        return "Rating looked up: " + ", ".join(f"{words[str(k)]} {v:g}" for k, v in steps.items() if v) + "; anything else 0"
    if sc == "pressure":
        return "How unusual for this country (0 usual, 4 far above usual) × 2.5; below usual counts as 0"
    cap = float(part.get("cap") or 1)
    half = math.sqrt(1 + cap) - 1
    if part["id"] in ("news", "attention"):  # the figure is the ratio less 1
        return f"10 × log(1 + figure) ÷ log(1 + {cap:g}), on (times usual - 1): 5 at {half + 1:.1f}× usual, 10 at {cap + 1:g}× usual or more"
    return f"10 × log(1 + figure) ÷ log(1 + {cap:,.0f}): 5 at about {half:,.0f}, 10 at {cap:,.0f} or more"


def shown(pid: str, v) -> str:
    """A count or rating part's figure in words (pressure parts take pressures.show)."""
    if v is None or v == "":
        return "none" if pid in ("crisiswatch",) else "–"
    if pid == "crisiswatch":
        return str(v).replace("_", " ")
    if pid == "advisories":
        try:
            return ADVICE[int(v)]
        except (ValueError, IndexError):
            return str(v)
    if pid in ("news", "attention"):
        return f"{float(v) + 1:.1f}× usual" if float(v) > 0 else "usual"
    n = round(float(v))
    word = {"fighting": "deaths", "unrest": "protests and riots", "outages": "outages"}.get(pid, "")
    return f"{n:,} {word}".strip()


class Counts:
    """Daily counts per country of deaths, protests and riots, outages and news, for windows."""

    def __init__(self) -> None:
        self.ucdp: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
        self.acled: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
        self.unrest: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
        self.outages: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
        self.news: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
        self.gdelt: dict[str, float] = {}

    _cum: dict[int, tuple[dict, list[date], list[float]]] = {}

    @classmethod
    def between(cls, series: dict[date, float], lo: date, hi: date) -> float:
        """Sum over lo < day <= hi (cumulative sums kept per series, as it is asked for many windows)."""
        if not series:
            return 0.0
        got = cls._cum.get(id(series))
        if got is None or got[0] is not series or len(got[1]) != len(series):
            days = sorted(series)
            cum, t = [0.0], 0.0
            for d in days:
                t += series[d]
                cum.append(t)
            got = (series, days, cum)
            cls._cum[id(series)] = got
        _s, days, cum = got
        return cum[bisect.bisect_right(days, hi)] - cum[bisect.bisect_right(days, lo)]

    def fighting(self, ent: str, lo: date, hi: date) -> float:
        return max(self.between(self.ucdp.get(ent, {}), lo, hi), self.between(self.acled.get(ent, {}), lo, hi))


def gather(rows: Rows, news_items: list[dict], since: date, today: date | None = None) -> Counts:
    Counts._cum = {}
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


def _crisiswatch(rows: Rows) -> tuple[str | None, dict[str, str], dict[str, dict[int, str]]]:
    """The latest month's ratings, and every month's (for the weeks and the Past view)."""
    hist: dict[str, dict[int, str]] = defaultdict(dict)
    for r in _safe(rows, "SELECT entity_id, subkind, start_date FROM events WHERE kind = 'crisiswatch' AND entity_id IS NOT NULL"):
        d = _d(r["start_date"])
        if d:
            hist[r["entity_id"]][mk(d)] = r["subkind"]
    if not hist:
        return None, {}, {}
    last = max(max(s) for s in hist.values())
    return ym(last), {e: s[last] for e, s in hist.items() if last in s}, dict(hist)


def attention_ratios(min_views: int = 500, root: Path | None = None) -> tuple[dict[str, float], str | None]:
    """The last 7 days' Wikipedia readers against usual, per country, from the kept copies (no fetching)."""
    from worldmodel_api import attention

    out, days = {}, []
    base = root or attention.root()
    try:
        files = list(base.glob("*.json"))
    except OSError:
        return {}, None
    for p in files:
        e = p.stem
        if not re.fullmatch(r"[A-Z]{3}", e):
            continue
        kept = attention._read(p)
        j = attention.jump((kept or {}).get("points") or [])
        if j and max(j["week_avg"], j["usual"]) >= min_views:
            out[e] = float(j["week_ratio"])
            days.append(str(j["day"]))
    return out, (max(days) if days else None)


def _cfg(cfg: dict | None, original: bool, have_pressures: bool) -> tuple[dict, list[dict]]:
    cfg = cfg or catalogue.stress_now()
    parts = [p for p in cfg["parts"] if float(p.get("weight", 1)) > 0]
    if original:
        parts = [p for p in parts if p["id"] in ORIGINAL]
    if not have_pressures:
        parts = [p for p in parts if p.get("scale") != "pressure"]
    return cfg, parts


def mean(parts: list[dict], scores: dict[str, float | None]) -> tuple[float, dict[str, float | None]]:
    """The weighted mean and each part's points (None where the part has no figure and is left out)."""
    tw = sum(float(p.get("weight", 1)) for p in parts if scores.get(p["id"]) is not None) or 1.0
    pts = {p["id"]: (None if scores.get(p["id"]) is None else float(p.get("weight", 1)) * scores[p["id"]] / tw) for p in parts}
    return round(sum(v for v in pts.values() if v is not None), 1), pts


def _pressure(pn: dict | None, part: dict, e: str, k: int | None) -> float | None:
    """A pressure part's raw score (0-4) at month k; None for a measured pressure with no figure."""
    if pn is None or k is None:
        return None
    s = pn["score"].get(part["pressure"], {}).get(e, {})
    v = s.get(k)
    if v is None and part.get("missing") != "skip":
        return 0.0
    return v


def compute(rows: Rows, news_items: list[dict], advisories: dict | None, adv_changes: list[dict],
            today: date | None = None, cfg: dict | None = None, names: dict[str, str] | None = None,
            pn: dict | None = None, attention: dict[str, float] | None = None, attention_day: str | None = None,
            original: bool = False, saved: dict[str, dict[str, float]] | None = None) -> dict:
    from worldmodel_api import pressures as PR

    cfg, parts = _cfg(cfg, original, pn is not None)
    days = cfg["window_days"]
    today = today or date.today()
    newest = _safe(rows, "SELECT max(day) AS d FROM conflict_events")
    fight_end = min(today, _d(newest[0]["d"]) or today) if newest and newest[0].get("d") else today
    c = gather(rows, news_items, min(today, fight_end) - timedelta(days=days + 7 * WEEKS + 35), today)
    cw_month, cw, cw_hist = _crisiswatch(rows)
    adv = (advisories or {}).get("countries") or {}
    week_ago = (today - timedelta(days=7)).isoformat()
    raised = {ch["entity"] for ch in adv_changes if str(ch.get("date", "")) > week_ago and (ch.get("to") or 0) > (ch.get("from") or 0)}
    pk = PR.latest_month(pn) if pn is not None else None
    att = attention or {}
    by_id = {p["id"]: p for p in parts}

    def news_ratio(ent: str, end: date) -> float | None:
        s = c.news.get(ent)
        week = Counts.between(s, end - timedelta(days=7), end) if s else 0
        before = Counts.between(s, end - timedelta(days=35), end - timedelta(days=7)) / 4 if s else 0
        ratio = max(week / before if before >= 1 else (week if week >= 3 else 0), 0)
        g = c.gdelt.get(ent) if end == today else None
        best = max(ratio, g or 0)
        return best - 1 if best > 1 else 0.0

    def cw_at(ent: str, end: date) -> str | None:
        s = cw_hist.get(ent) or {}
        ks = [k for k in s if k <= mk(end)]
        if not ks or mk(end) - max(ks) > 2:  # a rating older than two months no longer counts
            return None
        return s[max(ks)]

    def values(ent: str, end_fight: date, end: date) -> dict:
        lo_f, lo = end_fight - timedelta(days=days), end - timedelta(days=days)
        lv = (adv.get(ent) or {}).get("strictest") or {}
        a = att.get(ent)
        out = {"fighting": c.fighting(ent, lo_f, end_fight), "unrest": Counts.between(c.unrest.get(ent, {}), lo_f, end_fight),
               "outages": Counts.between(c.outages.get(ent, {}), lo, end), "advisories": lv.get("level") if lv else None,
               "news": news_ratio(ent, end), "crisiswatch": cw.get(ent) if end == today else cw_at(ent, end),
               "attention": max(0.0, a - 1) if a is not None else None}
        k = min(pk, mk(end)) if pk is not None else None
        for p in parts:
            if p.get("scale") == "pressure":
                out[p["id"]] = _pressure(pn, p, ent, k)
        return out

    def scores_of(vals: dict) -> dict[str, float | None]:
        out = {}
        for p in parts:
            v = vals.get(p["id"])
            if p.get("scale") == "pressure" and v is None:
                out[p["id"]] = None  # a measured pressure with no figure: left out
            elif p["id"] == "attention" and v is None:
                out[p["id"]] = None  # no kept views for this country
            else:
                out[p["id"]] = part_score(p, v)
        return out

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
            elif pid == "attention":
                a = att.get(ent)
                if a is not None and a >= float(j.get("ratio", 2)):
                    out.append(pid)
            elif pid == "advisories" and ent in raised:
                out.append(pid)
            elif pid == "crisiswatch" and cw.get(ent) in (j.get("rating") or []) and cw_month and cw_month >= (today - timedelta(days=45)).isoformat()[:7]:
                out.append(pid)
            elif p.get("scale") == "pressure" and pn is not None and pk is not None:
                s = pn["score"].get(p["pressure"], {}).get(ent, {})
                if (s.get(pk) or 0) >= PR.P.HIGH and (s.get(pk - 1) or 0) < PR.P.HIGH:
                    out.append(pid)
        return out

    def score(vals: dict) -> float:
        return mean(parts, scores_of(vals))[0]

    ents = {e.entity_id for e in catalogue.entities().values() if e.type == "country" and not e.valid_to}
    seen = set(c.ucdp) | set(c.acled) | set(c.unrest) | set(c.outages) | set(c.news) | set(c.gdelt) | set(cw) | set(adv) | set(att)
    if pn is not None:
        seen |= {e for p in parts if p.get("scale") == "pressure" for e in pn["score"].get(p["pressure"], {})}
    press_ids = [p["id"] for p in parts if p.get("scale") == "pressure"]
    groups = [g for g in cfg.get("groups") or [] if any(p.get("group") == g["id"] for p in parts)]
    ends = [(fight_end - timedelta(days=7 * w), today - timedelta(days=7 * w)) for w in range(WEEKS - 1, -1, -1)]
    saved = saved or {}
    rows_out = []
    for ent in sorted(ents & seen):
        now_v = values(ent, fight_end, today)
        sc = scores_of(now_v)
        s_now, pts = mean(parts, sc)
        weeks = []
        for ef, et in ends:
            kept = (saved.get(et.isoformat()) or {}).get(ent)
            if kept is not None:
                weeks.append(kept)
                continue
            v = values(ent, ef, et)
            v["advisories"], v["attention"] = now_v["advisories"], now_v["attention"]
            weeks.append(score(v))
        weeks[-1] = s_now
        j = jumps(ent)
        part_rows = {}
        for p in parts:
            pid = p["id"]
            v = now_v.get(pid)
            if p.get("scale") == "pressure":
                txt = PR.show(p["pressure"], pn, ent, pk) if v is not None else "no figure"
                val = None if v is None else round(v, 2)
            else:
                txt, val = shown(pid, v), (round(v, 2) if isinstance(v, float) else v)
            part_rows[pid] = {"value": val, "shown": txt, "score": sc[pid], "points": None if pts[pid] is None else round(pts[pid], 3)}
        gp = {g["id"]: round(sum(pts[p["id"]] or 0 for p in parts if p.get("group") == g["id"]), 2) for g in groups}
        high = sum(1 for pid in press_ids if (now_v.get(pid) or 0) >= PR.P.HIGH)
        deaths3 = sum(pn["deaths"].get(ent, {}).get(k, 0.0) for k in (pk - 2, pk - 1, pk)) if pn is not None and pk is not None else None
        bu = cfg.get("building_up") or {}
        rows_out.append({"entity_id": ent, "name": (names or {}).get(ent) or ent, "score": s_now,
                         "week_change": round(s_now - weeks[-2], 1) if len(weeks) > 1 else 0.0,
                         "parts": part_rows, "groups": gp, "main": max(gp, key=lambda g: gp[g]) if gp and max(gp.values()) > 0 else None,
                         "known": sum(1 for v in sc.values() if v is not None), "of": len(parts),
                         "jumping": j, "together": len(j) >= cfg["together"], "weeks": weeks,
                         "high": high, "deaths3": None if deaths3 is None else round(deaths3),
                         "building_up": bool(pn is not None and high >= int(bu.get("high_pressures", 3)) and (deaths3 or 0) < float(bu.get("max_deaths3", 25)))})
    rows_out.sort(key=lambda r: (-r["score"], r["entity_id"]))
    for i, r in enumerate(rows_out):
        r["rank"] = i + 1

    def words(d: str) -> str:  # 2026-12-24 -> 24 Dec 2026, 2025-02 -> Feb 2025
        return f"{int(d[8:])} {date.fromisoformat(d):%b %Y}" if len(d) == 10 else f"{date.fromisoformat(d + '-01'):%b %Y}" if len(d) == 7 else d

    def upto(p: dict) -> str:
        pid = p["id"]
        if pid in ("fighting", "unrest"):
            return f"{days} days to {words(fight_end.isoformat())}"
        if pid in ("outages", "advisories"):
            return f"{days} days to {words(today.isoformat())}" if pid == "outages" else words(today.isoformat())
        if pid == "news":
            return f"7 days to {words(today.isoformat())}"
        if pid == "attention":
            return f"7 days to {words(str(attention_day))}" if attention_day else "not read yet"
        if pid == "crisiswatch":
            return words(cw_month) if cw_month else "none held"
        if p.get("scale") == "pressure" and pk is not None:
            yearly = PR.P.BY_ID.get(p["pressure"], {}).get("freq") == "A"
            return f"{words(ym(pk))} (from yearly figures)" if yearly else words(ym(pk))
        return ""

    meta = [{"id": p["id"], "name": p["name"], "about": p.get("about", ""), "weight": float(p.get("weight", 1)), "scale": p.get("scale"),
             "cap": p.get("cap"), "group": p.get("group"), "source": p.get("source", ""), "upto": upto(p), "how": how(p),
             "research": p.get("research"), "history": p.get("history", True) is not False,
             "missing": p.get("missing", "zero"), "jump": p.get("jump")} for p in parts]
    return {"day": today.isoformat(), "fighting_to": fight_end.isoformat(), "crisiswatch_month": cw_month, "window_days": days,
            "pressures_month": ym(pk) if pk is not None else None, "together": cfg["together"], "parts": meta, "groups": groups,
            "total_weight": sum(float(p.get("weight", 1)) for p in parts), "week_ends": [e.isoformat() for _f, e in ends],
            "building_up": cfg.get("building_up"), "original": original, "pressures": pn is not None, "countries": rows_out}


# ============================================================================= the Past view
def _outages_by_month(rows: Rows) -> dict[str, dict[int, float]]:
    out: dict[str, dict[int, float]] = defaultdict(dict)
    for r in _safe(rows, """SELECT entity_id AS e, strftime(start_date, '%Y-%m') AS m, count(*) AS n FROM events
            WHERE kind = 'outage' AND entity_id IS NOT NULL GROUP BY 1, 2"""):
        out[r["e"]][mk(date.fromisoformat(r["m"] + "-01"))] = float(r["n"])
    return dict(out)


def past(rows: Rows, pn: dict | None, cfg: dict | None = None, names: dict[str, str] | None = None,
         original: bool = False, today: date | None = None) -> dict:
    """Every country's monthly score from `past_from` to the latest month, from the parts that have a past.
    Returns the months, the parts used and, per country, its scores by month and by part."""
    cfg, parts = _cfg(cfg, original, pn is not None)
    parts = [p for p in parts if p.get("history", True) is not False]
    today = today or date.today()
    last = (pn["last"] if pn is not None else mk(today) - 1)
    first = cfg.get("past_from", 2018) * 12
    if last < first:
        return {"months": [], "parts": [], "countries": {}}
    deaths = pn["deaths"] if pn is not None else {}
    unrest = pn["unrest"] if pn is not None else {}
    outs = _outages_by_month(rows)
    _m, _cw, cw_hist = _crisiswatch(rows)
    ks = list(range(first, last + 1))
    ents = set(deaths) | set(unrest) | set(outs) | set(cw_hist)
    if pn is not None:
        ents |= {e for p in parts if p.get("scale") == "pressure" for e in pn["score"].get(p["pressure"], {})}
    countries = {e.entity_id for e in catalogue.entities().values() if e.type == "country" and not e.valid_to}
    out = {}
    for e in sorted(ents & countries):
        by_part: dict[str, list[float | None]] = {p["id"]: [] for p in parts}
        total = []
        cws = cw_hist.get(e) or {}
        for k in ks:
            vals = {}
            for p in parts:
                pid = p["id"]
                if pid == "fighting":
                    v = deaths.get(e, {}).get(k)
                    vals[pid] = part_score(p, v or 0.0)
                elif pid == "unrest":
                    vals[pid] = part_score(p, unrest.get(e, {}).get(k, 0.0))
                elif pid == "outages":
                    vals[pid] = part_score(p, outs.get(e, {}).get(k, 0.0))
                elif pid == "crisiswatch":
                    got = [j for j in cws if k - 2 <= j <= k]
                    vals[pid] = part_score(p, cws[max(got)] if got else None)
                elif p.get("scale") == "pressure":
                    raw = _pressure(pn, p, e, k)
                    vals[pid] = None if raw is None else part_score(p, raw)
            s, _pts = mean(parts, vals)
            total.append(s)
            for pid, v in vals.items():
                by_part[pid].append(v)
        out[e] = {"name": (names or {}).get(e, e), "scores": total, "parts": by_part}
    return {"months": [ym(k) for k in ks], "parts": [p["id"] for p in parts], "countries": out}


def past_summary(got: dict, cfg: dict | None = None, at_least: float = 5.0) -> list[dict]:
    """Per country: months at `at_least` or more, the last such month, the worst month and its two biggest groups."""
    cfg = cfg or catalogue.stress_now()
    part_group = {p["id"]: p.get("group") for p in cfg["parts"]}
    weights = {p["id"]: float(p.get("weight", 1)) for p in cfg["parts"]}
    gname = {g["id"]: g["name"] for g in cfg.get("groups") or []}
    months = got["months"]
    rows_out = []
    for e, c in got["countries"].items():
        s = c["scores"]
        if not s:
            continue
        hi = [i for i, v in enumerate(s) if v >= at_least]
        w = max(range(len(s)), key=lambda i: s[i])
        gp: dict[str, float] = defaultdict(float)
        known = [pid for pid in c["parts"] if c["parts"][pid][w] is not None]
        tw = sum(weights[pid] for pid in known) or 1
        for pid in known:
            gp[part_group.get(pid) or ""] += weights[pid] * c["parts"][pid][w] / tw
        top = [gname.get(g, g).lower() for g, v in sorted(gp.items(), key=lambda x: -x[1])[:2] if v > 0.05]
        rows_out.append({"entity_id": e, "name": c["name"], "months_high": len(hi), "last_high": months[hi[-1]] if hi else None,
                         "worst": {"month": months[w], "score": s[w], "groups": top}, "strip": s,
                         "mean": round(sum(s) / len(s), 2)})
    rows_out.sort(key=lambda r: (-r["months_high"], -r["mean"]))
    return rows_out


# ============================================================================= cache + saved days
def _saved_path() -> Path:
    return local.home() / "stress" / "daily.json"


def load_saved() -> dict[str, dict[str, float]]:
    try:
        return json.loads(_saved_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def save_day(day: str, scores: dict[str, float], keep_days: int = KEEP_DAYS) -> None:
    try:
        p = _saved_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        got = load_saved()
        got[day] = scores
        cut = (date.fromisoformat(day) - timedelta(days=keep_days)).isoformat()
        got = {d: v for d, v in got.items() if d >= cut}
        tmp = local.spare(p)
        tmp.write_text(json.dumps(got, separators=(",", ":")), encoding="utf-8")
        local.swap(tmp, p)
    except OSError as exc:
        log.info("stress scores not saved: %s", exc)


def _settings() -> dict:
    try:
        return local.load_settings()
    except Exception:  # noqa: BLE001
        return {}


def _panel(rows: Rows):
    st = _settings()
    if st.get("pressures_on", True) is False or st.get("stress_parts", "all") == "original":
        return None
    try:
        from worldmodel_api import event_models as EM
        return EM._panel(rows)
    except Exception as exc:  # noqa: BLE001 - without the pressures the score keeps its own parts
        log.info("stress without pressures: %s", exc)
        return None


class Stress:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        # Worked out once on a thread of its own (busy.py): after a new build the first answer can take minutes while
        # the warm-up runs, and each request used to start its own copy of the work until one outlasted the web app's
        # wait. Now the others wait for that one; while a newer build's or hour's answer is made the last one is
        # answered, and with none yet the API says 503 "still working" and the page asks again by itself.
        self.kept = busy.Kept("the stress scores",
                              stale_ok=lambda old, new: old is not None and old[1:3] == new[1:3])
        self.past_cache: tuple[str, dict] | None = None

    def clear(self) -> None:
        self.kept.clear()
        with self.lock:
            self.past_cache = None

    def get(self, rows: Rows, build: str = "") -> dict:
        st = _settings()
        key = (build, st.get("stress_parts", "all"), st.get("pressures_on", True), int(time.time() // 3600))
        return self.kept.get(key, lambda: self._make(rows, st))

    def _make(self, rows: Rows, st: dict) -> dict:
        from worldmodel_api import advisories, news

        busy.step("names and attention")
        names = {e.entity_id: e.short_name or e.name for e in catalogue.entities().values() if e.type == "country"}
        original = st.get("stress_parts", "all") == "original"
        att, att_day = ({}, None) if original or st.get("attention_on", True) is False else attention_ratios()
        saved = load_saved()
        busy.step("pressures")
        pn = _panel(rows)
        busy.step("scores")
        got = compute(rows, news.items(), advisories.ADVISORIES.world(on=False), advisories.ADVISORIES.changes(), names=names,
                      pn=pn, attention=att, attention_day=att_day, original=original, saved=saved)
        save_day(got["day"], {r["entity_id"]: r["score"] for r in got["countries"]})
        return got

    def past(self, rows: Rows, build: str = "") -> dict:
        st = _settings()
        key = f"{build}:{st.get('stress_parts', 'all')}:{st.get('pressures_on', True)}"
        with self.lock:
            if self.past_cache and self.past_cache[0] == key:
                return self.past_cache[1]
        names = {e.entity_id: e.short_name or e.name for e in catalogue.entities().values() if e.type == "country"}
        from worldmodel_api import prebuilt  # kept on disk for the build, so a restart reads it back

        got = prebuilt.kept(f"stress_past:{key.split(':', 1)[1]}:{date.today():%Y-%m}", build,
                            lambda: past(rows, _panel(rows), names=names, original=st.get("stress_parts", "all") == "original"))
        with self.lock:
            self.past_cache = (key, got)
        return got


STRESS = Stress()
