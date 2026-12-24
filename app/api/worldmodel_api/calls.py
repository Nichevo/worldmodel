"""Every prediction in one list: the app's own forecasts, your log (yours, experts', crowd chances you
noted) and crowd questions on your key countries, in one shape, each with what came of it.

Where they come from
    model   the app's forecasts saved after each refresh (forecast_scores.py: <data>/forecasts/log.sqlite):
            flu and RSV weeks ahead, yearly figures, this quarter's GDP, recession odds, and (event_models.py)
            deaths in fighting next month, coup chances, fires next week, aftershock chances after a big
            quake and commodity prices in three months. Each is saved once, the first time it is made from
            a set of figures, with the reasons at the time.
    log     your predictions log (predictions.py: <user>/predictions.json)
    crowd   Polymarket, Metaculus and Manifold yes/no questions on your key countries or that you
            follow: open ones for Coming up, resolved ones (their chance 7 days before closing) for
            Look back
    newsdesk  Newsdesk's storyline chances (escalate, calm, end within 30 and 90 days, from GDELT), the newest
            set per storyline for Coming up and every one Newsdesk has scored for Look back and the record
            (newsdesk.py keeps them in <data>/forecasts/newsdesk.json)

Each call has
    the question in words, the call (a chance, or a number with its 80% range), the usual (the simple
    guess it has to beat: same as last time, usual for the time of year, the base rate), when it is
    made and due, why it was made (the reasons kept at the time), and once settled, what came, right
    or wrong, and how big a surprise it was.

Right or wrong
    chance   right when the side given 50% or more happened
    number   right when what came fell inside the 80% range; without a range, when it was nearer
             than the usual
    date     right within the window given (30 days)
Surprise (sorts Look back)
    chance   4 x (chance - outcome)^2: 0 spot on, 1 a coin toss, 4 sure and wrong
    number   (miss / half the 80% range)^2: 1 at the edge of the range
Grade (from the record, never the model's own confidence). It describes the model or forecaster's past
calls, not the call on the card, so its labels say "record":
    proven   "Good track record": beat the simple guess by 10% or more over 20 or more scored calls
    mixed    "Mixed record": beat it, but by less than 10%
    new      "Short record": fewer than 20 scored calls
    weak     "Poor record": no better than the simple guess (hidden by default)
    The app's models are graded on their own running record once it has 20 scored calls, before
    that on their back-test (each made again from the past with only the figures there were then).
    People and crowd sites, on chance calls: skill against a coin toss (1 - Brier / 0.25).

Your lesson notes are kept in <user>/call_notes.json, by call id.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import pickle
import re
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from worldmodel_contract import crowd as crowd_terms
from worldmodel_contract import local

from worldmodel_api import busy
from worldmodel_api import econ_forecasts as EF
from worldmodel_api import forecast_scores as FS
from worldmodel_api import more_forecasts as MF
from worldmodel_api import predictions as P

log = logging.getLogger(__name__)

Q = Callable[..., list[dict]]
_lock = threading.Lock()

LANES = (("48h", "Next 48 hours", 2), ("week", "This week", 7), ("month", "This month", 31), ("later", "Further ahead", None))
TOPICS = {"economics": "Economy", "people": "People", "science": "Health and science", "geopolitics": "Conflict and geopolitics",
          "politics": "Politics", "climate": "Climate and nature", "other": "Other"}
PEOPLE = {"pop_total", "life_expectancy", "tfr", "net_migration", "pop_growth", "median_age", "urban_pct"}
WHO_KIND = {"you": "You", "expert": "Expert", "app": "The app", "crowd": "Crowd", "team": "Team call", "ai": "AI (local)",
            "news": "Newsdesk"}
FAMILY_WHO = {"disease": "App · flu and RSV model", "stat": "App · yearly forecast", "nowcast": "App · nowcast",
              "recession": "App · recession odds", "fighting": "App · fighting model", "fighting_start": "App · fighting starts model", "protest_wave": "App · protest wave model", "currency_crash": "App · currency crash model", "coup": "App · coup risk model",
              "aftershock": "App · aftershock model", "fires": "App · fire model", "price": "App · price model",
              "monthly": "App · monthly figures", "policy": "App · central bank model", "market": "App · market ranges",
              "storage": "App · storage model", "weekly": "App · weekly disease model", "quake": "App · quake chance model",
              "crisis": "App · CrisisWatch model", "crop": "App · crop health model", "port": "App · port traffic model",
              "downturn": "App · downturn odds", "nzcast": "App · NZ nowcast"}
USUAL_LABEL = {"usual": "usual for the week", "last": "last week", "naive": "last figure", "prev": "last quarter",
               "rate": "base rate"}
FAMILY_USUAL = {"fighting": {"last": "last month"}, "fires": {"last": "this week"}, "price": {"naive": "no change"},
                "aftershock": {"rate": "a usual week there"}, "monthly": {"naive": "last month"},
                "policy": {"rate": "base rate"}, "market": {"naive": "now"}, "storage": {"usual": "usual for the date", "last": "now"},
                "weekly": {"last": "last week"}, "quake": {"rate": "base rate there"}, "crisis": {"rate": "base rate"},
                "crop": {"usual": "a usual week (50)", "last": "now"}, "port": {"usual": "normal", "last": "now"},
                "downturn": {"rate": "base rate"}, "nzcast": {"usual": "same month last year, grown as lately"}}
TOPIC_OF = {"fighting": "geopolitics", "fighting_start": "geopolitics", "protest_wave": "politics", "currency_crash": "economics", "coup": "politics", "aftershock": "climate", "fires": "climate", "price": "economics",
            "monthly": "economics", "policy": "economics", "market": "economics", "storage": "energy",
            "weekly": "science", "quake": "climate", "crisis": "geopolitics", "crop": "climate", "port": "economics",
            "downturn": "economics", "nzcast": "economics"}
TOPICS["energy"] = "Energy"
RANGE_ONLY = {"market"}  # calls of "no change" whose worth is the range: graded on how often about 8 in 10 land inside it
MIN_GRADED = 20
GRADE_TEXT = {"proven": "Good track record", "mixed": "Mixed record", "new": "Short record", "weak": "Poor record"}


def cid(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


def _d(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def due_for(family: str, target: str) -> date | None:
    """When the figure a model call is about should be out (roughly: a model call is checked whenever it is)."""
    try:
        if family == "disease":
            return date.fromisoformat(target) + timedelta(days=10)
        if family in ("stat", "downturn"):
            return date(int(target) + 1, 7, 1)
        if family == "nowcast":
            y, qn = int(target[:4]), int(target[-1])
            end = date(y + (qn == 4), 1 if qn == 4 else 3 * qn + 1, 1)
            return end + timedelta(days=60)
        if family in ("recession", "fighting", "coup", "price"):
            y, m = (int(x) for x in target.split("-"))
            later = {"recession": 4, "fighting": 1, "coup": 0, "price": 1}[family]  # months after the target month starts
            d = date(y + (m + later - 1) // 12, (m + later - 1) % 12 + 1, 1)
            return d + timedelta(days={"fighting": 20, "price": 10}.get(family, 0))
        if family in ("fires", "aftershock", "market", "storage"):
            return date.fromisoformat(target[:10]) + timedelta(days=1)
        if family in ("monthly", "nzcast"):  # most monthly figures are out within about six weeks of the month's end
            y, m = (int(x) for x in target.split("-"))
            return date(y + m // 12, m % 12 + 1, 1) + timedelta(days=42)
        if family == "policy":  # the rate for the last of the three months, out early the month after
            y, m = (int(x) for x in target.split("-"))
            return date(y + m // 12, m % 12 + 1, 15)
        if family in ("protest_wave", "currency_crash"):  # the last month, once its figures are in
            y, m = (int(x) for x in target.split("-"))
            return date(y + m // 12, m % 12 + 1, 25)
        if family == "fighting_start":  # the last of the six months, once its events are in
            y, m = (int(x) for x in target.split("-"))
            return date(y + m // 12, m % 12 + 1, 20)
        if family in ("quake", "crisis"):  # once the month is over (CrisisWatch's ratings a few days later)
            y, m = (int(x) for x in target.split("-"))
            return date(y + m // 12, m % 12 + 1, 1) + timedelta(days=1 if family == "quake" else 7)
        if family in ("weekly", "crop"):  # the week's figure, out within about ten days
            return date.fromisoformat(target[:10]) + timedelta(days=10)
        if family == "port":  # the week's end, and PortWatch's week behind
            return date.fromisoformat(target[:10]) + timedelta(days=14)
    except (ValueError, IndexError):
        return None
    return None


# ----------------------------------------------------------------------------- scoring one call
def settle(c: dict) -> dict:
    """Fill result, beat_usual and surprise from c['actual'] (in place; returns c)."""
    a = c.get("actual")
    if a is None:
        return c
    if c["kind"] == "chance":
        yes = 1.0 if a else 0.0
        c["result"] = "right" if (c["value"] >= 0.5) == bool(a) else "wrong"
        c["surprise"] = round(4 * (c["value"] - yes) ** 2, 3)
        if c.get("usual") is not None:
            c["beat_usual"] = (c["value"] - yes) ** 2 < (c["usual"] - yes) ** 2
    elif c["kind"] == "number":
        miss = abs(a - c["value"])
        if c.get("lo") is not None and c.get("hi") is not None:
            c["result"] = "right" if c["lo"] <= a <= c["hi"] else "wrong"
            half = max((c["hi"] - c["lo"]) / 2, 1e-9)
            c["surprise"] = round(min((miss / half) ** 2, 25.0), 3)
        elif c.get("usual") is not None:
            c["result"] = "right" if miss <= abs(a - c["usual"]) else "wrong"
            c["surprise"] = round(min((miss / max(abs(a - c["usual"]), abs(a) * 0.01, 1e-9)) ** 2, 25.0), 3)
        if c.get("usual") is not None:
            c["beat_usual"] = miss < abs(a - c["usual"])
        c["miss"] = a - c["value"]
    else:  # date
        days = (date.fromisoformat(a) - date.fromisoformat(c["value"])).days
        c["result"] = "right" if abs(days) <= (c.get("window_days") or 30) else "wrong"
        c["surprise"] = round(min((days / (c.get("window_days") or 30)) ** 2, 25.0), 3)
        c["miss"] = days
    return c


def news(c: dict) -> float:
    """How far an open call is from the usual: 1 or more means the usual lies outside its likely range."""
    u = c.get("usual")
    if u is None or c["kind"] == "date":
        return 0.0
    if c["kind"] == "chance":
        return round(abs(c["value"] - u) / 0.15, 3)
    if c.get("lo") is not None and c.get("hi") is not None:
        return round(abs(c["value"] - u) / max((c["hi"] - c["lo"]) / 2, 1e-9), 3)
    return round(abs(c["value"] - u) / max(abs(u) * 0.1, 1e-9), 3)


# ----------------------------------------------------------------------------- the three sources
def _when(ym_: str) -> str:
    d = _d(ym_ + "-01") if len(ym_) == 7 else _d(ym_)
    return f"{d:%B %Y}" if d else ym_


def _question(family: str, label: str, name: str, target: str, origin: str, base: dict | None = None) -> str:
    base = base or {}
    if family in EF.FAMILIES:
        return EF.question(family, label, name, target, base)
    if family in MF.FAMILIES:
        return MF.question(family, label, name, target, base)
    if family == "fighting":
        return f"Deaths in fighting in {name}, {_when(target)}"
    if family == "coup":
        return f"A coup attempt in {name} before {_when(target)}"
    if family == "fighting_start":
        return f"Fighting starts in {name} (25 or more deaths) by the end of {_when(target)}"
    if family == "protest_wave":
        return f"A protest wave in {name} (twice the usual protests) by the end of {_when(target)}"
    if family == "currency_crash":
        return f"{name}'s currency loses a quarter of its value against the US dollar by the end of {_when(target)}"
    if family == "aftershock":
        t, quake = _d(target), str(base.get("quake") or "")
        place = quake.split(" - ", 1)[-1] if " - " in quake else name
        mag = f"M{base['mag']:.1f} " if isinstance(base.get("mag"), (int, float)) else ""
        return f"{label.split(' within')[0]} by {t.day} {t:%b} after the {mag}quake {place}" if t else label
    if family == "fires":
        d = _d(target)
        return f"Fires seen in {name}, the 7 days to {d.day} {d:%b %Y}" if d else f"Fires seen in {name}"
    if family == "price":
        return f"{label}, {_when(target)}"
    if family == "disease":
        d = _d(target)
        return f"{label}, {name}, week of {d.day} {d:%b %Y}" if d else f"{label}, {name}"
    if family == "stat":
        return f"{label}, {name}, {target}"
    if family == "nowcast":
        return f"GDP growth in {target}, {name} (before the official figure)"
    return f"A recession starts in {name} within 12 months of {origin}"


def model_calls(q: Q, version: str, names: dict[str, str], made: list[dict] | None = None) -> list[dict]:
    made = FS.kept() if made is None else made
    by: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in made:
        by[(r["family"], r["measure"])].append(r)
    out = []
    pre = _prefetch(q, by)
    for (family, m), rs in by.items():
        busy.step(f"the app's forecasts: {family} {m}")
        try:
            actual = pre["actual"][(family, m)] if (family, m) in pre["actual"] else FS.actuals(q, version, family, m, rs)
        except Exception:  # noqa: BLE001 - a measure gone from the warehouse leaves its calls waiting
            actual = {}
        about = _about(q, family, m, pre["meta"])
        for r in rs:
            base = json.loads(r.get("bases") or "{}")
            pick = next((k for k in ("usual", "naive", "prev", "rate", "last") if base.get(k) is not None), None)
            due = due_for(family, r["target"])
            # one group per model (graded and mixed as one), except flu/RSV and yearly figures, one per measure
            group = (f"aftershock:{m.split('|')[0]}" if family == "aftershock" else f"{family}:all" if family in ("price", "market", "port")
                     else f"{family}:{m}")
            c = {"id": "m" + cid(family, m, r["entity"], r["origin"], r["target"]), "src": "model", "family": family,
                 "measure": m, "group": group, "entity": None if r["entity"] == "world" and family == "aftershock" else r["entity"],
                 "who_kind": "app", "who": FAMILY_WHO.get(family, "App"),
                 "question": _question(family, about["label"], names.get(r["entity"], r["entity"]), r["target"], r["origin"], base),
                 "topic": about["topic"], "kind": "chance" if family in FS.ODDS else "number",
                 "value": r["value"], "lo": r["lo"], "hi": r["hi"], "unit": about.get("unit"), "decimals": about.get("decimals"),
                 "usual": base.get(pick) if pick else None, "model": family,
                 "bases": {k: v for k, v in base.items() if k in USUAL_LABEL and isfinite(v)},
                 "usual_label": FAMILY_USUAL.get(family, {}).get(pick or "") or USUAL_LABEL.get(pick or "", ""),
                 "made": str(r["made_at"])[:10], "origin": r["origin"], "target": r["target"], "horizon": r["horizon"],
                 "due": due.isoformat() if due else None, "why": json.loads(r["why"]) if r.get("why") else [],
                 "href": _href(family, m, r["entity"], base), "actual": actual.get((r["entity"], r["target"])),
                 "others": {k: base[k] for k in ("views", "nyfed") if isfinite(base.get(k))} or None,
                 "raw": base.get("raw") if isfinite(base.get("raw")) else None}
            if c["actual"] is not None and family in FS.ODDS:
                c["actual"] = bool(c["actual"])
            out.append(settle(c))
    return out


def _prefetch(q: Q, by: dict[tuple[str, str], list[dict]]) -> dict:
    """What came for every yearly figure and every price, and their names and units, read in three queries for all
    of them: one measure at a time this was some 550 of the list's 786 queries (33 s of work on the full data)."""
    stat = sorted({m for f, m in by if f == "stat"})
    price = sorted({m for f, m in by if f == "price"})
    out: dict = {"actual": {}, "meta": {}}
    wanted = stat + price
    if not wanted:
        return out
    try:
        ph = ", ".join("?" for _ in wanted)
        meta = {r["indicator_id"]: r for r in q(f"SELECT indicator_id, name, unit, decimals FROM indicators WHERE indicator_id IN ({ph})",
                                                 wanted)}
        if stat:
            ph = ", ".join("?" for _ in stat)
            got = q(f"""WITH first AS (SELECT indicator_id, arg_min(source_id, rank) AS source_id FROM indicator_sources
                                       WHERE indicator_id IN ({ph}) GROUP BY 1)
                        SELECT s.indicator_id AS i, s.entity_id AS e, year(s.period_start) AS y, s.value AS v
                        FROM series s JOIN entities n USING (entity_id)
                             JOIN first f ON f.indicator_id = s.indicator_id AND f.source_id = s.source_id
                        WHERE s.indicator_id IN ({ph}) AND s.freq = 'A' AND s.status = 'E' AND s.variant = 'central'
                          AND s.breakdown = '' AND n.type = 'country' AND s.value IS NOT NULL""", stat + stat)
            yearly: dict[str, dict] = {m: {} for m in stat if m in meta}  # no name: none came (as FS._yearly)
            for r in got:
                if r["i"] in yearly:
                    yearly[r["i"]][(r["e"], str(int(r["y"])))] = float(r["v"])
            for m, a in yearly.items():
                out["actual"][("stat", m)] = a
        if price:
            from worldmodel_api import sectors

            series = sectors._monthly(q, price)
            for m in price:
                e = "NZL" if m.startswith("anz_") else "world"
                out["actual"][("price", m)] = {(e, d): v for d, v in series.get(m, [])}
        out["meta"] = meta
    except Exception as exc:  # noqa: BLE001 - an older warehouse: one measure at a time, as before
        log.info("calls: reading the figures at once failed (%s); one at a time", exc)
        return {"actual": {}, "meta": {}}
    return out


def _about(q: Q, family: str, m: str, meta: dict | None = None) -> dict:
    got = (meta or {}).get(m) if family in ("stat", "price") else None
    if got is None:
        a = FS._about(q, family, m)
    elif family == "stat":
        a = {"label": got["name"], "unit": got["unit"], "decimals": got["decimals"],
             "rel_is_share": FS.statforecast.use_log([1.0], got["unit"])}
    else:
        a = {"label": got["name"], "unit": got["unit"], "decimals": got["decimals"], "rel_is_share": True}
    if family in TOPIC_OF:
        a["topic"] = TOPIC_OF[family]
    elif family == "disease":
        a["topic"] = "science"
    elif family == "stat":
        a["topic"] = "people" if m in PEOPLE else "economics"
    else:
        a["topic"] = "economics"
    return a


def _href(family: str, m: str, e: str, base: dict | None = None) -> str:
    if family == "disease":
        return f"/disease?country={e}&measure={m}"
    if family == "stat":
        return f"/indicator/{m}?country={e}"
    if family == "nowcast":
        return "/outlook?tab=nowcasts"
    if family in ("fighting", "coup"):
        return f"/entity/{e}"
    if family == "fighting_start":
        return f"/wars?tab=pressures&country={e}"
    if family in ("protest_wave", "currency_crash"):
        return f"/stress?pick={e}"
    if family == "price":
        return f"/indicator/{m}"
    if family == "monthly":
        return f"/indicator/{m}?country={e}"
    if family == "policy":
        return f"/indicator/bis_policy_rate_m?country={e}"
    if family == "market":
        return "/sectors?tab=markets"
    if family == "storage":
        return f"/indicator/gas_storage_fill?country={e}"
    if family == "weekly":
        return f"/disease?country={e}&measure={m}"
    if family == "quake":
        return "/?show=earthquakes"
    if family == "crisis":
        return "/crisiswatch"
    if family == "crop":
        return f"/spotting?tab=home&door=commodity&pick=commodity:{m.split('|', 1)[-1]}"
    if family == "port":
        return "/transport?tab=pressure"
    if family == "downturn":
        return f"/indicator/gdp_growth?country={e}"
    if family == "nzcast":
        return "/outlook?tab=nzcast"
    if family == "fires":
        return "/?show=fires_week"
    if family == "aftershock":
        b = base or {}
        return f"/?at={b['lon']},{b['lat']},7&show=earthquakes" if b.get("lat") is not None and b.get("lon") is not None else "/?show=earthquakes"
    return f"/outlook?tab=recession&country={e}"


def log_calls(names: dict[str, str]) -> list[dict]:
    out = []
    for p in P.items():
        kind = {"binary": "chance", "number": "number", "date": "date"}[p["kind"]]
        o = p.get("outcome")
        c = {"id": "p" + p["id"], "src": "log", "family": "log", "measure": p.get("indicator"), "log_id": p["id"],
             "group": f"who:{p['who_kind']}:{p['who']}", "entity": p.get("entity"), "who_kind": p["who_kind"],
             "who": p["who"] if p["who_kind"] != "you" else "You", "question": p["question"],
             "topic": p.get("category") if p.get("category") in TOPICS else "other", "kind": kind,
             "value": p.get("chance") if kind == "chance" else p.get("value") if kind == "number" else p.get("date_call"),
             "lo": p.get("low"), "hi": p.get("high"), "unit": p.get("unit"), "window_days": p.get("window_days"),
             "usual": None, "usual_label": "", "made": p["made"], "due": p["due"], "why": [p["why"]] if p.get("why") else [],
             "href": p.get("link") or "/predictions?tab=log", "actual": o["actual"] if o else None,
             "model": f"who:{p['who_kind']}:{p['who']}",
             "crowd_key": p.get("crowd_key"), "about": p.get("about"), "ai_model": p.get("ai_model"),
             "target": (p.get("about") or {}).get("target") or (str(p["year"]) if p.get("year") else None)}
        out.append(settle(c) if c["value"] is not None else c)
    return out


# Words in a crowd question's title that settle its topic (the sites' own categories are loose: Fed rate
# questions filed under politics, measles cases under climate). First match wins.
TOPIC_WORDS = (
    ("economics", r"\b(fed|fomc|rate (cut|hike)s?|interest rate|inflation|cpi|recession|gdp|unemployment|jobs report|tariffs?|"
                  r"stocks?|s&p|nasdaq|dow|bitcoin|btc|ethereum|oil price|gold price|bond|yield|central bank|ecb|rba|rbnz|boe)\b"),
    ("science", r"\b(measles|flu|influenza|covid|bird flu|h5n1|pandemic|vaccines?|outbreak|disease|virus|mpox|ebola|cases)\b"),
    ("climate", r"\b(hurricane|typhoon|cyclone|earthquake|temperature|hottest|climate|wildfire|flood|el ni[nñ]o|la ni[nñ]a|snow)\b"),
    ("geopolitics", r"\b(war|invade|invasion|strike on|airstrike|ceasefire|military|clash|troops|nuclear|missile|nato|blockade|"
                    r"annex|sanctions?)\b"),
    ("politics", r"\b(election|elected|president|prime minister|parliament|senate|congress|resign|impeach|pardon|vote|"
                 r"cabinet|minister|party|leader|out as|leave the)\b"),
)


def crowd_topic(title: str, category: str | None) -> str:
    t = (title or "").lower()
    for topic, rx in TOPIC_WORDS:
        if re.search(rx, t):
            return topic
    return category if category in TOPICS else "other"


def crowd_calls(q: Q, keys: list[str], follow: list[str], today: date, score_days: int = 7) -> list[dict]:
    """Open yes/no crowd questions closing within a year, and ones resolved in the last two years, on key countries or followed."""
    try:
        got = q(f"""SELECT q.question_key, q.site, q.title, q.url, q.category, q.countries, q.created, q.closes, q.status,
                q.resolution, q.chance, q.volume,
                (SELECT p.chance FROM crowd_points p WHERE p.question_key = q.question_key
                   AND p.at_time <= coalesce(q.closes, q.resolved_at) - INTERVAL {int(score_days)} DAY
                 ORDER BY p.at_time DESC LIMIT 1) AS before_close,
                (SELECT p.chance FROM crowd_points p WHERE p.question_key = q.question_key
                   AND p.at_time <= CAST(? AS DATE) - INTERVAL 7 DAY ORDER BY p.at_time DESC LIMIT 1) AS week_ago
            FROM crowd_questions q
            WHERE q.kind = 'binary' AND (q.question_key IN (SELECT unnest(?))
              OR len(list_intersect(string_split(coalesce(q.countries, ''), ','), ?)) > 0)
              AND ((q.status = 'open' AND q.closes <= ?) OR (q.resolution IN ('yes', 'no') AND q.closes >= ?))
            ORDER BY q.volume DESC NULLS LAST LIMIT 600""",
                [today.isoformat(), follow, keys, (today + timedelta(days=366)).isoformat(), (today - timedelta(days=730)).isoformat()])
    except Exception:  # noqa: BLE001 - warehouses before 1.11.0 have no crowd tables
        return []
    out = []
    for r in got:
        resolved = r["resolution"] in ("yes", "no")
        chance = r["before_close"] if resolved else r["chance"]
        if chance is None:
            continue
        ents = [e for e in (r["countries"] or "").split(",") if e]
        closes = _d(r["closes"])
        c = {"id": "c" + cid(r["question_key"]), "src": "crowd", "family": "crowd", "measure": None,
             "group": f"crowd:{r['site']}", "entity": next((e for e in ents if e in keys), ents[0] if ents else None),
             "who_kind": "crowd", "who": crowd_terms.SITES.get(r["site"], r["site"]), "question": r["title"],
             "topic": crowd_topic(r["title"], r["category"]), "kind": "chance", "value": chance, "model": f"crowd:{r['site']}",
             "week_ago": None if resolved else r.get("week_ago"), "volume": r.get("volume"), "closes": str(r["closes"] or "")[:10],
             "lo": None, "hi": None, "unit": None, "usual": None, "usual_label": "",
             "made": (closes - timedelta(days=score_days)).isoformat() if resolved and closes else str(r["created"] or "")[:10] or None,
             "due": closes.isoformat() if closes else None, "why": [f"{crowd_terms.SITES.get(r['site'], r['site'])} traders' chance"
                                                                     + (f" {score_days} days before it closed" if resolved else " now")],
             "href": f"/crowd/question?key={r['question_key']}", "actual": (r["resolution"] == "yes") if resolved else None,
             "crowd_key": r["question_key"]}
        out.append(settle(c))
    return out


# Newsdesk's storyline forecasts. What each outcome means (Newsdesk's forecast.py, method gdelt-base-v1).
ND_VERB = {"escalate": "escalates", "calm": "calms down", "end": "ends"}
ND_MEANS = {"escalate": "the share of its countries' GDELT events that are force is at least 1.25 times the 30 days before",
            "calm": "that share falls to 0.8 times the 30 days before or less",
            "end": "violent events in the horizon's last 30 days are a third of the 30 days before or fewer"}


def _nd_backtest(bt: dict) -> tuple[int, float | None]:
    rs = [v for v in (bt or {}).values() if isinstance(v, dict) and v.get("cases") and v.get("skill") is not None]
    n = sum(int(v["cases"]) for v in rs)
    return n, (sum(v["skill"] * v["cases"] for v in rs) / n if n else None)


def newsdesk_calls(keys: list[str], today: date, kept: dict | None = None) -> list[dict]:
    """Newsdesk's storyline chances as calls: the newest set per storyline (open) and every scored one."""
    from worldmodel_api import newsdesk as ND
    from worldmodel_api import userdata

    s = userdata.settings()
    if not s.get("newsdesk_on", True) or not s.get("newsdesk_forecasts", True):
        return []
    d = ND.forecast_set() if kept is None else kept
    bt = _nd_backtest(d.get("backtest") or {})
    method = d.get("method") or "gdelt-base-v1"
    out: dict[str, dict] = {}

    def one(line, title, countries, made_at, kind, h, chance, base, cases, link, outcome=None):
        made = _d(made_at)
        if made is None or kind not in ND_VERB or not isfinite(chance):
            return
        cs = [c for c in countries or [] if c]
        c = {"id": "n" + cid(line, str(made_at)[:19], kind, h), "src": "newsdesk", "family": "newsdesk", "measure": f"{kind}_{h}",
             "group": "newsdesk", "entity": next((e for e in cs if e in keys), cs[0] if cs else None), "who_kind": "news",
             "who": "Newsdesk", "model": "newsdesk", "question": f"{title or 'Storyline'}: {ND_VERB[kind]} within {h} days",
             "topic": "geopolitics", "kind": "chance", "value": float(chance), "lo": None, "hi": None, "unit": None,
             "usual": float(base) if isfinite(base) else None, "usual_label": "base rate", "made": made.isoformat(),
             "due": (made + timedelta(days=int(h))).isoformat(), "horizon": int(h), "storyline": line, "countries": cs,
             "why": [f"Newsdesk ({method}): how often this followed in {int(cases or 0):,} past cases with the same trend and level "
                     f"of fighting in GDELT's events" + (f"; base rate {round(100 * base)}%" if isfinite(base) else ""),
                     f"{ND_VERB[kind].capitalize()} means {ND_MEANS[kind]}."],
             "href": link or "/predictions?tab=coming", "actual": None if outcome is None else bool(outcome),
             "target": None, "backtest": bt}
        out[c["id"]] = settle(c)

    for f in d.get("settled") or []:
        one(f.get("storyline"), f.get("title"), f.get("countries"), f.get("made_at"), f.get("kind"), f.get("horizon_days"),
            f.get("chance"), f.get("base"), f.get("cases"), None, f.get("outcome"))
    for f in d.get("open") or []:
        for k, v in (f.get("chances") or {}).items():
            kind, _, h = str(k).partition("_")
            if not h.isdigit():
                continue
            cid_ = "n" + cid(f.get("storyline"), str(f.get("made_at"))[:19], kind, int(h))
            if cid_ in out:  # already scored
                continue
            one(f.get("storyline"), f.get("title"), f.get("countries"), f.get("made_at"), kind, int(h),
                v.get("chance"), v.get("base"), v.get("cases"), f.get("link"))
    return list(out.values())


EXPERTS = ("imf_weo", "oecd_eo", "wb_gep")
EXPERT_FIGURES = ("gdp_growth", "inflation", "unemployment", "govt_debt_gdp", "gdp_per_capita_usd")
EXPERT_YEARS = 8  # past releases this far back are scored for the record


def expert_calls(q: Q, keys: list[str], names: dict[str, str], today: date, everywhere: bool = True) -> list[dict]:
    """The IMF's, OECD's and World Bank's published forecasts (growth, inflation, unemployment, government debt,
    income per person) for this year and next, for every country (or only your key countries): the latest
    release's still open, the last few years' scored against what came. The plain guess is the release's own
    figure for the year before (no change)."""
    from worldmodel_contract.queries import forecast_pairs_sql
    if not keys and not everywhere:
        return []
    out = []
    for src in EXPERTS:
        try:
            srcname = (q("SELECT coalesce(short_name, name) AS n FROM sources WHERE source_id = ?", [src]) or [{"n": src}])[0]["n"]
        except Exception:  # noqa: BLE001 - an older warehouse
            srcname = src
        for ind in EXPERT_FIGURES:
            try:
                if not q("SELECT 1 FROM indicator_sources WHERE indicator_id = ? AND source_id = ?", [ind, src]):
                    continue
                sql, params = forecast_pairs_sql(ind, None if everywhere else keys, countries_only=everywhere, source_id=src)
                got = q(sql, params)
                meta = (q("SELECT name, unit, decimals FROM indicators WHERE indicator_id = ?", [ind]) or [{}])[0]
            except Exception:  # noqa: BLE001 - a forecaster this warehouse does not have
                continue
            latest = max((r["release"] for r in got), default=None)
            if everywhere and keys:  # key countries' first (and also for groups, as before)
                try:
                    sql, params = forecast_pairs_sql(ind, keys, countries_only=False, source_id=src)
                    seen = {(r["entity_id"], r["release"], r["year"]) for r in got}
                    got += [r for r in q(sql, params) if (r["entity_id"], r["release"], r["year"]) not in seen]
                except Exception:  # noqa: BLE001
                    pass
            prior = {(r["entity_id"], r["release"]): r["forecast"] for r in got if r["horizon"] == -1}
            for r in got:
                if r["horizon"] not in (0, 1) or r["forecast"] is None or int(r["release"][:4]) < today.year - EXPERT_YEARS:
                    continue
                open_ = r["actual"] is None
                if open_ and r["release"] != latest:
                    continue
                rel = date.fromisoformat(r["release"] + "-01")
                due = date(int(r["year"]) + 1, 4, 30)
                c = {"id": "e" + cid(src, ind, r["entity_id"], r["release"], r["year"]), "src": "expert", "family": "expert",
                     "measure": ind, "group": f"expert:{src}", "model": f"expert:{src}", "entity": r["entity_id"],
                     "who_kind": "expert", "who": f"{srcname} ({rel:%b %Y})",
                     "question": f"{meta.get('name') or ind}, {names.get(r['entity_id'], r['entity_id'])}, {r['year']}",
                     "topic": "economics", "kind": "number", "value": r["forecast"], "lo": None, "hi": None,
                     "unit": meta.get("unit"), "decimals": meta.get("decimals"),
                     "usual": prior.get((r["entity_id"], r["release"])), "usual_label": "the year before (no change)",
                     "bases": {k: v for k, v in (("naive", prior.get((r["entity_id"], r["release"]))),) if isfinite(v)},
                     "made": rel.isoformat(), "origin": r["release"], "target": str(r["year"]), "horizon": r["horizon"],
                     "due": due.isoformat(), "why": [f"Published in the {srcname} of {rel:%B %Y}"],
                     "href": f"/indicator/{ind}?country={r['entity_id']}", "actual": r["actual"]}
                if c["usual"] is None:
                    c["usual_label"] = ""
                out.append(settle(c))
    return out


# ----------------------------------------------------------------------------- grades and patterns
def _skill_numbers(cs: list[dict]) -> float | None:
    """Skill against the better of the plain guesses the calls carry (say "usual for the week" and "same as last
    week"), so a model is never graded only against the weaker one."""
    got = [c for c in cs if c.get("usual") is not None and c["kind"] == "number"]
    if not got:
        return None
    miss = sum(abs(c["actual"] - c["value"]) for c in got)
    names = set.intersection(*(set((c.get("bases") or {"usual": c["usual"]})) for c in got))
    skills = []
    for b in names or {"usual"}:
        base = sum(abs(c["actual"] - ((c.get("bases") or {}).get(b, c["usual"]))) for c in got)
        if base > 0:
            skills.append(1 - miss / base)
    return min(skills) if skills else None


def _skill_range(cs: list[dict]) -> float | None:
    """For range-only calls: 0.1 or more when 75-85% landed inside the 80% range, above 0 within 70-90%, else below."""
    got = [c for c in cs if c.get("lo") is not None and c.get("hi") is not None and isfinite(c.get("actual"))]
    if not got:
        return None
    return range_skill(sum(c["lo"] <= c["actual"] <= c["hi"] for c in got) / len(got))


def range_skill(cover: float) -> float:
    return 0.2 - 2 * abs(cover - 0.8)


def _skill_chances(cs: list[dict], against_coin: bool) -> float | None:
    got = [c for c in cs if c["kind"] == "chance"]
    if not got:
        return None
    br = sum((c["value"] - (1.0 if c["actual"] else 0.0)) ** 2 for c in got)
    if against_coin:
        return 1 - br / (0.25 * len(got))
    usual = [c for c in got if c.get("usual") is not None]
    if len(usual) < len(got):
        return None
    base = sum((c["usual"] - (1.0 if c["actual"] else 0.0)) ** 2 for c in got)
    return (1 - br / base) if base > 0 else None


def grade_of(n: int, skill: float | None) -> str:
    if n < MIN_GRADED or skill is None:
        return "new"
    return "proven" if skill >= 0.10 else "mixed" if skill > 0 else "weak"


def _backtest(done: dict, family: str, m: str) -> tuple[int, float | None]:
    """A model's back-test from the Scores worker: scored pairs and their pooled skill (weighted by n)."""
    try:
        if family == "disease":
            r = done["disease"]["result"][m]
        elif family == "stat":
            r = done[f"stat:{m}"]["result"]
        elif family == "price":  # every price pooled
            r = {"pooled": [p for t in done["price"]["result"].values() for p in t.get("pooled", [])]}
        elif family in ("monthly", "weekly"):
            r = done[family]["result"][m]
        elif family == "crop":
            r = done["crop"]["result"][m.split("|", 1)[-1]]
        elif family == "policy":
            r = done["policy"]["result"][m.split("_")[0]]
        else:
            r = done[family]["result"]
    except (KeyError, TypeError, AttributeError):
        return 0, None
    if family in RANGE_ONLY:  # every series pooled, graded on its range
        ps = [p for t in (r or {}).values() if isinstance(t, dict) for p in t.get("pooled", [])
              if p.get("group") == "all" and p.get("cover") is not None]
        n = sum(p["n"] for p in ps)
        return n, (range_skill(sum(p["cover"] * p["n"] for p in ps) / n) if n else None)
    rows_ = [p for p in (r or {}).get("pooled", []) if p.get("group") == "all" and p.get("skill") is not None]
    n = sum(p["n"] for p in rows_)
    return n, (sum(p["skill"] * p["n"] for p in rows_) / n if n else None)


def grades(calls: list[dict], done: dict | None = None) -> dict[str, dict]:
    """Each group's grade (a model, or a forecaster): from its record, else (models) its back-test."""
    by: dict[str, list[dict]] = defaultdict(list)
    for c in calls:
        by[c["group"]].append(c)
    out = {}
    for g, cs in by.items():
        settled = sorted([c for c in cs if c.get("result")], key=lambda c: (c.get("due") or "", c["id"]))
        model = cs[0]["src"] in ("model", "team", "newsdesk")  # scored against their own simple guess
        if model and cs[0]["family"] in RANGE_ONLY:
            skill = _skill_range(settled)
        elif cs[0]["src"] == "expert":
            skill = _skill_numbers(settled)
        elif model:
            skill = _skill_chances(settled, False) if cs[0]["kind"] == "chance" else _skill_numbers(settled)
        else:
            skill = _skill_chances(settled, True)
            if skill is None and settled:  # number and date calls: right four times in five or more counts as skill
                skill = sum(c["result"] == "right" for c in settled) / len(settled) - 0.6
        n, src = len(settled), "record"
        if model and n < MIN_GRADED and (done or cs[0].get("backtest")):
            bn, bs = cs[0].get("backtest") or _backtest(done, cs[0]["family"], cs[0]["measure"])
            if bn >= MIN_GRADED:
                n, skill, src = bn, bs, "back-test"
        key = grade_of(n, skill)
        right = sum(c["result"] == "right" for c in settled)
        whose = "this team" if cs[0]["src"] == "team" else "this model" if model else "this forecaster"
        past = (f"{n:,} past forecasts made again from older figures (back-test)" if src == "back-test"
                else f"{n:,} past forecasts already checked")
        if key == "new":
            text = (f"Track record of {whose}, not this forecast: only {len(settled)} past forecast"
                    f"{'' if len(settled) == 1 else 's'} checked so far; judged from {MIN_GRADED}")
        elif model or cs[0]["kind"] != "chance":
            text = (f"Track record of {whose}, not this forecast: "
                    f"{'beat' if (skill or 0) > 0 else 'did no better than'} the simple guess"
                    f"{f' by {round(100 * skill)}%' if (skill or 0) > 0 else ''} over {past}")
        else:
            text = (f"Track record of {whose}, not this forecast: Brier skill {round(100 * skill)}% "
                    f"against a coin toss over {past}")
        out[g] = {"key": key, "label": GRADE_TEXT[key], "n": n, "skill": None if skill is None else round(skill, 3),
                  "from": src, "text": text, "right": right, "settled": len(settled),
                  "last5": [c["result"] for c in settled[-5:]]}
    return out


def patterns(calls: list[dict], names: dict[str, str]) -> list[dict]:
    """Patterns in the misses, by model or forecaster: which way they miss, further ahead, time of year,
    place, ranges too narrow or wide, chances too sure."""
    by: dict[str, list[dict]] = defaultdict(list)
    for c in calls:
        if c.get("result"):
            by[c["group"]].append(c)
    out = []
    for g, cs in by.items():
        if len(cs) < 8:
            continue
        who = _group_name(cs[0])
        rate = sum(c["result"] == "right" for c in cs) / len(cs)
        wrong = [c for c in cs if c["result"] == "wrong" and c["kind"] == "number"]
        if len(wrong) >= 5:
            high = sum(c["value"] > c["actual"] for c in wrong)
            for n, word in ((high, "high"), (len(wrong) - high, "low")):
                if n / len(wrong) >= 0.7:
                    out.append({"group": g, "who": who, "kind": "direction", "weight": n,
                                "text": f"Runs {word}: {n} of its {len(wrong)} misses were too {word}"})
        hs: dict[int, list] = defaultdict(list)
        for c in cs:
            if c.get("horizon") is not None:
                hs[c["horizon"]].append(c["result"] == "right")
        hs = {h: v for h, v in hs.items() if len(v) >= 4}
        if len(hs) >= 2:
            near, far = min(hs), max(hs)
            rn, rf = sum(hs[near]) / len(hs[near]), sum(hs[far]) / len(hs[far])
            if rn - rf >= 0.25:
                unit = FS.HORIZON_UNIT.get(cs[0]["family"], "")
                out.append({"group": g, "who": who, "kind": "horizon", "weight": len(hs[far]),
                            "text": f"Weaker further ahead: right {round(100 * rn)}% at {near} {unit}, {round(100 * rf)}% at {far} {unit}"})
        ms: dict[int, list] = defaultdict(list)
        for c in cs:
            d = _d(c.get("target") if c["family"] == "disease" else c.get("due"))
            if d and c["family"] not in ("stat",):
                ms[d.month].append(c["result"] == "right")
        for mo, v in ms.items():
            if len(v) >= 4 and rate - sum(v) / len(v) >= 0.3:
                out.append({"group": g, "who": who, "kind": "season", "weight": len(v),
                            "text": f"Misses bunch in {date(2000, mo, 1):%B}: right {round(100 * sum(v) / len(v))}% then, {round(100 * rate)}% overall"})
        es: dict[str, list] = defaultdict(list)
        for c in cs:
            if c.get("entity"):
                es[c["entity"]].append(c["result"] == "right")
        for e, v in sorted(es.items(), key=lambda x: -len(x[1])):
            if len(v) >= 5 and rate - sum(v) / len(v) >= 0.3:
                out.append({"group": g, "who": who, "kind": "place", "weight": len(v), "entity": e,
                            "text": f"Weak for {names.get(e, e)}: right {round(100 * sum(v) / len(v))}% there, {round(100 * rate)}% overall"})
        ranged = [c for c in cs if c["kind"] == "number" and c.get("lo") is not None]
        if len(ranged) >= 10:
            inside = sum(c["result"] == "right" for c in ranged) / len(ranged)
            if inside < 0.65:
                out.append({"group": g, "who": who, "kind": "ranges", "weight": len(ranged),
                            "text": f"Ranges too narrow: {round(100 * inside)}% landed inside, where about 80% should"})
            elif inside > 0.95:
                out.append({"group": g, "who": who, "kind": "ranges", "weight": len(ranged),
                            "text": f"Ranges wider than needed: {round(100 * inside)}% landed inside, where about 80% should"})
        sure = [c for c in cs if c["kind"] == "chance" and abs(c["value"] - 0.5) >= 0.2]
        if len(sure) >= 8:
            hit = sum(c["result"] == "right" for c in sure) / len(sure)
            said = sum(max(c["value"], 1 - c["value"]) for c in sure) / len(sure)
            if said - hit >= 0.15:
                out.append({"group": g, "who": who, "kind": "sure", "weight": len(sure),
                            "text": f"Too sure: said about {round(100 * said)}% on its firm calls, right {round(100 * hit)}% of the time"})
    out.sort(key=lambda p: -p["weight"])
    return out


def _group_name(c: dict) -> str:
    if c["src"] == "team":
        return "Team call · " + c["question"].split(",")[0] if c["group"].startswith("team:yearly") else \
            {"team:fighting": "Team call · fighting (app and ViEWS)", "team:recession": "Team call · recession (app and NY Fed)"}.get(c["group"], "Team call")
    if c["src"] == "model":
        if c["family"] in ("disease", "stat"):
            return c["question"].split(",")[0]
        if c["family"] == "aftershock":
            return f"Aftershock model ({c['question'].split(' by ')[0].lower().replace('aftershock of ', '')})"
        return FAMILY_WHO.get(c["family"], "App").split("· ")[-1].capitalize()
    return c["who"]


# ----------------------------------------------------------------------------- notes
def notes() -> dict[str, dict]:
    try:
        d = json.loads((local.user_dir() / "call_notes.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def apply_notes(got: dict) -> None:
    """Your notes and miss tags put on a kept list, read again when call_notes.json changed: a note shows at once,
    without working out the whole list again. In place."""
    from worldmodel_api import forecast_checks as FC

    p = local.user_dir() / "call_notes.json"
    try:
        stamp = p.stat().st_mtime_ns
    except OSError:
        stamp = 0
    with _lock:
        if got.get("_notes_at") == stamp:
            return
        nts = notes()
        for c in got.get("calls") or []:
            n = nts.get(c["id"]) or {}
            c["note"] = n.get("note")
            if c.get("result") == "wrong":
                c["cause"] = n.get("cause") or FC.cause_of(c)
                c["cause_by"] = "you" if n.get("cause") else "app"
        got["_notes_at"] = stamp


def set_note(call_id: str, text: str, cause: str | None = None) -> dict:
    """Your lesson note on a call, and (optionally) your tag for what caused a miss (forecast_checks.CAUSES).
    An empty note and no cause removes it; cause "" clears only the tag."""
    from worldmodel_api import forecast_checks as FC

    text = str(text or "").strip()[:2000]
    with _lock:
        d = notes()
        old = d.get(call_id) or {}
        cause = old.get("cause") if cause is None else (cause if cause in FC.CAUSES else None)
        if text or cause:
            d[call_id] = {"note": text, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          **({"cause": cause} if cause else {})}
        else:
            d.pop(call_id, None)
        p = local.user_dir() / "call_notes.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.spare(p)
        tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
        local.swap(tmp, p)
    return d.get(call_id) or {"note": ""}


# ----------------------------------------------------------------------------- everything, and the views
def everything(q: Q, version: str, names: dict[str, str], keys: list[str], follow: list[str], done: dict | None,
               today: date | None = None, teams_on: bool = True, experts_everywhere: bool = True) -> dict:
    """All calls, each with its state, lane, grade and note; plus team calls, the grades, patterns and the
    "when it said X%" calibration of each forecaster."""
    from worldmodel_api import forecast_checks as FC
    from worldmodel_api import teams as T

    today = today or date.today()
    calls = model_calls(q, version, names)
    busy.step("your log")
    calls += log_calls(names)
    busy.step("crowd questions")
    calls += crowd_calls(q, keys, follow, today)
    busy.step("experts' forecasts")
    calls += expert_calls(q, keys, names, today, experts_everywhere)
    busy.step("Newsdesk's forecasts")
    calls += newsdesk_calls(keys, today)
    busy.step("matching answers")
    link_answers(calls)
    if teams_on:
        busy.step("team calls")
        calls += [settle(c) for c in T.team_calls(calls)]
    busy.step("grades")
    g = grades(calls, done)
    nts = notes()
    t = today.isoformat()
    for c in calls:
        c["state"] = "settled" if c.get("result") else "waiting" if (c.get("due") or "9999") <= t else "open"
        c["lane"] = lane(c.get("due"), today) if c["state"] == "open" else None
        c["grade"] = {k: v for k, v in g[c["group"]].items()}
        n = nts.get(c["id"]) or {}
        c["note"] = n.get("note")
        if c.get("result") == "wrong":
            c["cause"] = n.get("cause") or FC.cause_of(c)
            c["cause_by"] = "you" if n.get("cause") else "app"
        c["news"] = news(c) if c["state"] == "open" else None
    busy.step("patterns")
    return {"calls": calls, "grades": g, "patterns": patterns(calls, names), "calibration": calibration(calls, g)}


def link_answers(calls: list[dict]) -> None:
    """Calls in your log that answer one of the app's questions (the AI forecaster's, made from a card) take that
    question's simple guess, and settle when it does. In place."""
    from worldmodel_api import teams as T

    by_fam: dict[tuple, dict] = {}
    by_q: dict[tuple, dict] = {}
    for c in calls:
        if c["src"] == "log":
            continue
        k = (c.get("family"), c.get("measure"), c.get("entity"), str(c.get("target")))
        if k not in by_fam or (c.get("actual") is not None and by_fam[k].get("actual") is None):
            by_fam[k] = c
        qk = T.question_key(c)
        if qk and (qk not in by_q or (c.get("actual") is not None and by_q[qk].get("actual") is None)):
            by_q[qk] = c
    for c in calls:
        a = c.get("about")
        if c["src"] != "log" or not a:
            continue
        twin = by_fam.get((a.get("family"), a.get("measure"), a.get("entity"), str(a.get("target")))) or \
            by_q.get(T.about_key(a) or ())
        if twin is None:
            continue
        if c.get("usual") is None and twin.get("usual") is not None:
            c["usual"], c["usual_label"] = twin["usual"], twin.get("usual_label") or ""
        if c.get("actual") is None and twin.get("actual") is not None:
            c["actual"] = twin["actual"]
        c["topic"] = twin.get("topic") or c["topic"]
        c["due"] = c.get("due") or twin.get("due")
        if c["value"] is not None:
            for k in ("result", "surprise", "beat_usual", "miss"):
                c.pop(k, None)
            settle(c)


def calibration(calls: list[dict], g: dict[str, dict] | None = None) -> list[dict]:
    """Each forecaster's chance calls that came due, in bins: "when it said 30%, it happened ...". Only forecasters
    with 10 or more checked chances; with its Brier score and how far its bins sit from the diagonal."""
    from worldmodel_api import forecast_checks as FC

    by: dict[str, list[dict]] = defaultdict(list)
    for c in calls:
        if c["kind"] == "chance" and c.get("result") and isfinite(c.get("value")):
            by[c["group"]].append({"p": c["value"], "a": bool(c["actual"])})
    out = []
    for grp, ps in by.items():
        if len(ps) < 10:
            continue
        bs = FC.bins(ps)
        gap = sum(b["n"] * abs(b["said"] - b["happened"]) for b in bs) / len(ps)
        first = next(c for c in calls if c["group"] == grp)
        out.append({"group": grp, "who": _group_name(first), "who_kind": first["who_kind"], "n": len(ps), "bins": bs,
                    "brier": round(FC.brier(ps), 4), "gap": round(gap, 4),
                    "events": sum(1 for p in ps if p["a"]), "grade": (g or {}).get(grp)})
    out.sort(key=lambda r: -r["n"])
    return out


def lane(due: str | None, today: date) -> str:
    d = _d(due)
    if d is None:
        return "later"
    days = (d - today).days
    for key, _label, upto in LANES:
        if upto is not None and days <= upto:
            return key
    return "later"


WORLD = (None, "world")
ELSEWHERE = {"fighting": 3, "coup": 3, "crisis": 3, "quake": 2, "port": 2, "crop": 2, "newsdesk": 3}  # with Key countries: the most notable calls elsewhere from these models
CROWD_ELSEWHERE = 2  # with Key countries: the most worth a look crowd questions elsewhere, per topic
SURE, SURE_MOVED = crowd_terms.SURE, crowd_terms.SURE_MOVED  # crowd chances this near 0 or 1 are hidden, unless they moved
MODEL_CAP = 2        # at most this many cards from one model in a lane's first page
TOP_N = 6            # cards in "Worth a look"


def _place_ok(c: dict, place: str, keys: list[str]) -> bool:
    if place == "all":
        return True
    if place == "key":
        return (c.get("entity") in keys or c.get("entity") in WORLD and c["src"] != "log" or
                (c["src"] == "log" and not c.get("entity")))
    return c.get("entity") == place


def interest(c: dict) -> float:
    """0 to 1: how much a call is worth a look. Models: how far from the usual. Crowd questions (which have no
    usual): how much the chance moved in a week, else how open the question is (near 50%) and how much is traded."""
    if c["src"] != "crowd":
        n = c.get("news") or 0.0
        return round(min(1.0, n / 2), 3)
    v = c["value"] or 0.0
    moved = abs(v - c["week_ago"]) if c.get("week_ago") is not None else 0.0
    open_ = 1 - abs(v - 0.5) * 2
    traded = min(1.0, math.log10(max(float(c.get("volume") or 0), 1.0)) / 7)  # $10m or more counts in full
    return round(min(1.0, max(moved / 0.15, 0.8 * open_ * (0.5 + 0.5 * traded))), 3)


def _stem(title: str) -> str:
    return re.sub(r"\d+(\.\d+)?", "#", (title or "").lower()).strip()


def fold_ladders(cs: list[dict]) -> list[dict]:
    """Questions on one site that differ only by a number and close together ("Will 3 Fed rate cuts happen in 2026?",
    "... 4 ...") become one card: the likeliest rung when the rungs are either-or (their chances add to about 1),
    else the one nearest 50%. The card says how many it stands for."""
    by: dict[tuple, list[dict]] = defaultdict(list)
    out = []
    for c in cs:
        if c["src"] == "crowd":
            by[(c["who"], _stem(c["question"]), c.get("closes"))].append(c)
        else:
            out.append(c)
    for rungs in by.values():
        if len(rungs) < 3:
            out += rungs
            continue
        total = sum(r["value"] or 0 for r in rungs)
        pick = (max(rungs, key=lambda r: r["value"] or 0) if 0.8 <= total <= 1.2
                else min(rungs, key=lambda r: abs((r["value"] or 0) - 0.5)))
        out.append(dict(pick, folded=len(rungs) - 1, interest=max(r["interest"] for r in rungs)))
    return out


def _series_key(c: dict) -> tuple:
    if c["src"] != "model":
        return (c["id"],)
    return (c["family"], c["group"], c["measure"], c.get("entity"))


def fold_series(cs: list[dict]) -> list[dict]:
    """One card per series (a model's figure for one place): the call due first, with the later ones in "ahead"
    ({target, due, value, lo, hi}) for a small path; aftershock windows keep the newest call instead."""
    by: dict[tuple, list[dict]] = defaultdict(list)
    for c in cs:
        by[_series_key(c)].append(c)
    out = []
    for g in by.values():
        if len(g) == 1:
            out.append(g[0])
            continue
        g.sort(key=lambda c: (c.get("due") or "9999", c["id"]))
        lead = max(g, key=lambda c: c.get("origin") or "") if g[0]["family"] == "aftershock" else g[0]
        rest = [c for c in g if c is not lead]
        out.append(dict(lead, interest=max(c["interest"] for c in g),
                        ahead=[{k: c.get(k) for k in ("target", "due", "value", "lo", "hi")} for c in rest]))
    return out


def mix(cs: list[dict], cap: int = MODEL_CAP, page: int = 12) -> list[dict]:
    """Most worth a look first, taking turns between models (flu and RSV is one model, each crowd site one) so none
    fills a lane: in the first page a model has at most `cap` cards while others are waiting."""
    def score(c):
        return (-(c.get("interest") if c.get("interest") is not None else interest(c)), c.get("due") or "", c["id"])
    by: dict[str, list[dict]] = defaultdict(list)
    for c in sorted(cs, key=score):
        by[c.get("model") or c["group"]].append(c)
    turns = sorted(((i, *score(c)), c) for g in by.values() for i, c in enumerate(g))
    ranked = [c for _k, c in turns]
    first, later, n = [], [], defaultdict(int)
    for c in ranked:
        m = c.get("model") or c["group"]
        if len(first) < page and n[m] < cap:
            first.append(c)
            n[m] += 1
        else:
            later.append(c)
    if len(first) < page:  # too few models to fill the page under the cap: fill it in turn order
        take = later[: page - len(first)]
        first += take
        later = later[len(take):]
        first.sort(key=lambda c: ranked.index(c))
    return first + later


def worth_a_look(cs: list[dict], n: int = TOP_N) -> list[dict]:
    """The top row: one card per topic, most worth a look first, no model twice, due within 60 days."""
    pick, topics, models = [], set(), set()
    for c in sorted(cs, key=lambda c: (-(c.get("interest") or 0), c.get("due") or "", c["id"])):
        m = c.get("model") or c["group"]
        if c["topic"] in topics or m in models:
            continue
        pick.append(c)
        topics.add(c["topic"])
        models.add(m)
        if len(pick) == n:
            break
    return pick


def coming(calls: list[dict], *, place: str, keys: list[str], topic: str | None, who: str | None, hide_weak: bool,
           per_lane: int = 12, today: date | None = None) -> dict:
    """Open calls in time lanes: the latest call on each question, one card per series, ladders of crowd questions
    folded and near-sure ones hidden, most worth a look first taking turns between models; plus a top row."""
    today = today or date.today()
    latest: dict[tuple, dict] = {}
    elsewhere: dict[str, list[dict]] = defaultdict(list)
    for c in calls:
        if c["state"] != "open":
            continue
        if topic and c["topic"] != topic or who and c["who_kind"] != who:
            continue
        if not _place_ok(c, place, keys):
            if place == "key" and c["src"] in ("model", "newsdesk") and c["family"] in ELSEWHERE:
                elsewhere[c["family"]].append(c)
            elif place == "key" and c["src"] == "crowd" and not (c["value"] <= SURE or c["value"] >= 1 - SURE):
                elsewhere[f"crowd:{c['topic']}"].append(c)
            continue
        k = (c["group"], c.get("entity"), c.get("target")) if c["src"] == "model" else (c["id"],)
        if k not in latest or (c.get("origin") or "") > (latest[k].get("origin") or ""):
            latest[k] = c
    for fam, cs in elsewhere.items():  # the most notable few from models whose places are rarely key countries
        for c in sorted(cs, key=lambda c: -interest(c))[: ELSEWHERE.get(fam, CROWD_ELSEWHERE)]:
            latest[("elsewhere", c["id"])] = dict(c, elsewhere=True)
    hidden = hidden_sure = 0
    pool = []
    for c in latest.values():
        if hide_weak and c["grade"]["key"] == "weak":
            hidden += 1
            continue
        if c["src"] == "crowd" and (c["value"] <= SURE or c["value"] >= 1 - SURE) and \
                not (c.get("week_ago") is not None and abs(c["value"] - c["week_ago"]) >= SURE_MOVED):
            hidden_sure += 1
            continue
        pool.append(dict(c, interest=interest(c)))
    pool = fold_series(fold_ladders(pool))
    for c in pool:
        c["lane"] = lane(c.get("due"), today)
    lanes = {k: [] for k, _l, _u in LANES}
    for c in pool:
        lanes[c["lane"]].append(c)
    out = []
    for key, label, _u in LANES:
        cs = mix(lanes[key], page=per_lane)
        out.append({"key": key, "label": label, "total": len(cs), "calls": cs[:per_lane]})
    soon = [c for c in pool if (c.get("due") or "9999") <= (today + timedelta(days=60)).isoformat()]
    return {"lanes": out, "top": worth_a_look(soon), "hidden_weak": hidden, "hidden_sure": hidden_sure}


def look_back(calls: list[dict], *, place: str, keys: list[str], topic: str | None, who: str | None, outcome: str | None,
              days: int | None, sort: str, today: date, limit: int = 200, cause: str | None = None) -> dict:
    """Calls that came due: what we thought, what happened, right or wrong, why, and your lesson. Also the
    biggest misses (the most surprising wrong calls) with their likely cause, and a count of misses by cause."""
    since = (today - timedelta(days=days)).isoformat() if days else ""
    t = today.isoformat()
    sel, pool = [], []
    for c in calls:
        if c["state"] == "open" or not _place_ok(c, place, keys) or (c.get("due") or "") < since or (c.get("due") or "") > t:
            continue
        if topic and c["topic"] != topic or who and c["who_kind"] != who:
            continue
        pool.append(c)
        if outcome == "waiting" and c["state"] != "waiting" or outcome in ("right", "wrong") and c.get("result") != outcome \
                or outcome == "settled" and c["state"] != "settled" or cause and c.get("cause") != cause:
            continue
        sel.append(c)
    count = Counter(c.get("result") or "waiting" for c in pool)  # the tally ignores the outcome filter
    if sort == "newest":
        sel.sort(key=lambda c: (c.get("due") or "", c["id"]), reverse=True)
    elif sort == "noted":
        sel.sort(key=lambda c: (not c.get("note"), -(c.get("surprise") or 0)))
    else:  # biggest surprise first; waiting ones last
        sel.sort(key=lambda c: (c.get("surprise") is None, -(c.get("surprise") or 0), c.get("due") or ""))
    beat = [c["beat_usual"] for c in pool if c.get("beat_usual") is not None]
    wrong = sorted((c for c in pool if c.get("result") == "wrong" and c["src"] != "team"),
                   key=lambda c: (-(c.get("surprise") or 0), c.get("due") or ""))
    return {"total": len(pool), "shown": len(sel), "right": count["right"], "wrong": count["wrong"], "waiting": count["waiting"],
            "beat_usual": (sum(beat) / len(beat)) if beat else None, "beat_n": len(beat), "calls": sel[:limit],
            "misses": wrong[:8], "causes": dict(Counter(c.get("cause") or "surprise" for c in wrong))}


def briefing(calls: list[dict], keys: list[str], hide_weak: bool, today: date) -> dict:
    """The Briefing: the five open calls within a month furthest from usual, and what came due in the last week."""
    pool = coming(calls, place="key" if keys else "all", keys=keys, topic=None, who="app", hide_weak=hide_weak, per_lane=50,
                  today=today)
    soon = mix([c for ln in pool["lanes"] if ln["key"] != "later" for c in ln["calls"] if (c.get("news") or 0) > 0], page=5)
    back = look_back(calls, place="key" if keys else "all", keys=keys, topic=None, who=None, outcome=None, days=7,
                     sort="surprise", today=today, limit=6)
    return {"expects": soon[:5], "came_due": back}


def then_and_now(q: Q, version: str, c: dict) -> dict:
    """The figures around a call: before it was made (what it knew), and since; with the call and its range."""
    from worldmodel_api import outlook
    from worldmodel_api.disease import weekly

    e, fam = c.get("entity"), c["family"]
    out = {"unit": c.get("unit"), "decimals": c.get("decimals"), "points": [], "split": c.get("origin"), "target": c.get("target"),
           "note": "Figures as they stand today, so any revisions since the call are already in."}
    try:
        if fam == "stat" or (fam == "log" and c.get("measure") and e):
            _, by = FS._yearly(q, c["measure"])
            out["points"] = [[str(y), v] for y, v in by.get(e, [])]
            if fam == "log":
                out["split"] = c["made"][:4]
                out["target"] = c.get("due", "")[:4]
        elif fam == "disease":
            pts = weekly(q, c["measure"], [e]).get(e, [])
            lo, hi = _d(c["origin"]) - timedelta(weeks=26), _d(c["target"]) + timedelta(weeks=8)
            out["points"] = [[d.isoformat(), v] for d, v in pts if lo <= d <= hi]
        elif fam == "nowcast":
            F = outlook.fit(q, version)
            g = F["gdp"].get(e, {})
            ks = sorted(g)[-24:]
            out["points"] = [[outlook.qlabel(k), g[k]] for k in ks]
        elif fam == "recession":
            got = outlook.recession_odds(q, [e], version)["countries"][0]
            out["points"] = [[m, v / 100] for m, v in got["history"][-120:]]
            out["recessions"] = got["recessions"]
            out["unit"] = "chance"
        elif fam == "fighting":
            from worldmodel_api import event_models as EM
            by, _ = EM.monthly_deaths(q)
            s = by.get(e, {})
            ks = sorted(s)[-36:]
            out["points"] = [[EM.ym(k), s[k]] for k in ks]
        elif fam == "price":
            from worldmodel_api import sectors
            pts = sectors._monthly(q, [c["measure"]]).get(c["measure"], [])
            out["points"] = [[d, v] for d, v in pts[-60:]]
        elif fam == "fires":
            from worldmodel_api import event_models as EM
            kept = EM._read(EM.FIRES_FILE, {})
            out["points"] = [[d, v.get(e, 0)] for d, v in sorted(kept.items())[-120:]]
        elif fam in ("crowd", "log") and c.get("crowd_key"):
            got = q("SELECT strftime(at_time, '%Y-%m-%d') AS d, avg(chance) AS v FROM crowd_points WHERE question_key = ? GROUP BY 1 ORDER BY 1",
                    [c["crowd_key"]])
            out["points"] = [[r["d"], r["v"]] for r in got if r["v"] is not None]
            out["unit"] = "chance"
            out["split"] = c.get("made")
            out["target"] = c.get("due")
    except Exception as exc:  # noqa: BLE001 - say why there is no chart
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def cached(key: tuple, fn: Callable[[], dict], keep: tuple | None = None) -> dict:
    """One result per key (the build, the files' times and the day): the list is worked out once, not per request,
    on a thread of its own (busy.Kept). While a new one is made, the last list is answered (updating() says so),
    also the one kept on disk from before a restart; only with no list at all does a request wait a few seconds and
    then get busy.StillWorking. The full list takes minutes on a full warehouse, so the page shows the last one
    rather than nothing."""
    home = str(local.home())
    if not _kept.has_value:
        _load_kept(home)
    return _kept.get((home, key, keep), fn, wait=8)


def updating() -> str | None:
    """When the list answered is older than the one being made: what is happening, for the page."""
    if not _kept.working():
        return None
    so_far = f" ({busy._mins(time.monotonic() - _kept.started)} so far)" if _kept.started else ""
    return f"Showing the last list while a new one is worked out{so_far}."


def _soft_change(old, new) -> bool:
    return old is not None and old[0] == new[0]  # the same data folder


def _disk() -> Path:
    return local.home() / "forecasts" / "calls_list.pickle"


def _keep_on_disk(key, value) -> None:
    p = _disk()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = local.spare(p)
    with tmp.open("wb") as fh:
        pickle.dump({"version": DISK_VERSION, "key": key, "value": value}, fh, protocol=pickle.HIGHEST_PROTOCOL)
    local.swap(tmp, p)


def _load_kept(home: str) -> None:
    try:
        with _disk().open("rb") as fh:
            d = pickle.load(fh)  # the app's own file, written above
        if d.get("version") == DISK_VERSION and d["key"][0] == home:
            _kept.seed(d["key"], d["value"])
    except Exception:  # noqa: BLE001 - none yet, or from another version: worked out afresh
        pass


DISK_VERSION = 1  # raise when the list's shape changes
_kept = busy.Kept("the list of forecasts", stale_ok=_soft_change, on_done=_keep_on_disk)


def stamp() -> tuple:
    """When the files behind the list last changed."""
    out = []
    for p in (local.home() / "forecasts" / "log.sqlite", local.user_dir() / "predictions.json", local.user_dir() / "call_notes.json",
              local.home() / "forecasts" / "fire_weeks.json", local.home() / "forecasts" / "quakes.json",
              local.home() / "forecasts" / "newsdesk.json"):
        try:
            out.append(p.stat().st_mtime_ns)
        except OSError:
            out.append(0)
    return tuple(out)


def isfinite(v) -> bool:
    return isinstance(v, (int, float)) and math.isfinite(v)


# ----------------------------------------------------------------------------- forecast health
EVERY_DAYS = {"disease": 10, "weekly": 10, "stat": 400, "nowcast": 100, "recession": 45, "fighting": 45, "coup": 400,
              "fires": 3, "price": 45, "monthly": 45, "policy": 45, "market": 10, "storage": 10, "quake": 45, "crisis": 45,
              "crop": 10, "port": 10, "downturn": 400, "nzcast": 45}  # a kind of forecast with no new call for longer than this looks stale
BACKTEST_PART = {"stat": "stat:gdp_growth"}


def health(calls: list[dict], grades_: dict, made: list[dict], held: list[dict], state: dict, settings: dict,
           today: date | None = None) -> dict:
    """One row per kind of the app's forecasts: is it running, is it fresh, has it a grade and from what."""
    today = today or date.today()
    last: dict[str, str] = {}
    for r in made:
        f = r["family"]
        if (r.get("made_at") or "") > last.get(f, ""):
            last[f] = r["made_at"]
    held_by: dict[str, list[dict]] = defaultdict(list)
    for r in held:
        held_by[r["family"]].append(r)
    by: dict[str, list[dict]] = defaultdict(list)
    for c in calls:
        if c["src"] == "model":
            by[c["family"]].append(c)
    ready, failed = set(state.get("ready") or []), state.get("failed") or {}
    queued = set(state.get("queued") or []) | ({state["working_on"]} if state.get("working_on") else set())
    out = []
    for fam in sorted(set(FAMILY_WHO) | set(by) | set(last)):
        cs = by.get(fam, [])
        part = BACKTEST_PART.get(fam, fam)
        bt = ("ready" if part in ready or (fam == "disease" and "disease" in ready) else "failed" if part in failed
              else "working" if part in queued else "none")
        gs = [grades_[g] for g in {c["group"] for c in cs} if g in grades_]
        src = Counter(g.get("from") for g in gs if g.get("key") != "new")
        lm = last.get(fam)
        age = (today - date.fromisoformat(lm[:10])).days if lm else None
        every = EVERY_DAYS.get(fam)
        stale = bool(every and age is not None and age > every)
        problems = []
        if not lm:
            problems.append("No forecast saved yet: its figures may be missing (refresh), or it is switched off in Settings")
        if stale:
            problems.append(f"No new forecast for {age} days (this kind should make one every {every} days or so)")
        if bt == "failed":
            problems.append(f"Back-test failed: {failed.get(part)}")
        if bt == "none" and fam not in ("aftershock",):
            problems.append("No back-test grade yet: graded only on its own record once 20 calls are checked")
        if held_by.get(fam):
            problems.append(f"{len(held_by[fam])} forecast{'s' if len(held_by[fam]) != 1 else ''} held by the guard checks, "
                            f"latest: {held_by[fam][0]['reason']}")
        out.append({"family": fam, "who": FAMILY_WHO.get(fam, fam), "last_made": lm, "age_days": age, "stale": stale,
                    "open": sum(c.get("state") == "open" for c in cs), "waiting": sum(c.get("state") == "waiting" for c in cs),
                    "settled": sum(bool(c.get("result")) for c in cs), "held": len(held_by.get(fam, [])),
                    "backtest": bt, "graded_from": dict(src),
                    "grades": dict(Counter(g["label"] for g in gs)), "problems": problems,
                    "ok": not problems or problems == ["No back-test grade yet: graded only on its own record once 20 calls are checked"]})
    return {"families": out, "keeping": bool(settings.get("forecast_scores_keep", True)),
            "guards": bool(settings.get("forecast_guards", True)), "build": state.get("build")}


def you_vs(calls: list[dict]) -> dict:
    """Your yearly-figure calls against every other voice on the same figure and year: who came closer."""
    def key(c):
        if c.get("kind") != "number":
            return None
        if c["src"] == "log":
            return (c.get("measure"), c.get("entity"), str(c.get("target"))) if c.get("measure") and c.get("target") else None
        if c["src"] in ("model", "expert", "team") and (c["family"] in ("stat", "expert", "team")):
            return (c.get("measure"), c.get("entity"), str(c.get("target")))
        return None
    others: dict[tuple, list[dict]] = defaultdict(list)
    for c in calls:
        k = key(c)
        if k and not (c["src"] == "log" and c.get("who_kind") == "you"):
            others[k].append(c)
    rows, tally = [], defaultdict(lambda: {"you": 0, "them": 0, "n": 0})
    for c in calls:
        if c["src"] != "log" or c.get("who_kind") != "you" or c.get("actual") is None:
            continue
        k = key(c)
        if not k:
            continue
        mine = abs(c["actual"] - c["value"])
        vs = []
        for o in others.get(k, []):
            if not isinstance(o.get("value"), (int, float)):
                continue
            theirs = abs(c["actual"] - o["value"])
            vs.append({"who": o["who"], "value": o["value"], "miss": theirs, "closer": "you" if mine < theirs else
                       "them" if theirs < mine else "tie"})
            t = tally[o.get("group") if o["src"] != "expert" else "expert:" + o["who"].split(" (")[0]]
            t["who"] = o["who"].split(" (")[0]
            t["n"] += 1
            if mine < theirs:
                t["you"] += 1
            elif theirs < mine:
                t["them"] += 1
        rows.append({"id": c["id"], "question": c["question"], "value": c["value"], "actual": c["actual"], "miss": mine,
                     "unit": c.get("unit"), "vs": vs})
    return {"rows": rows, "tally": sorted(tally.values(), key=lambda t: -t["n"])}
