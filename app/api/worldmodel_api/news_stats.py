"""Counts behind the map news panel's "News in numbers" card: what kind of news a country had in the map's
time window (war and attacks, protests, disasters, politics...), next to the world's mix in the same days,
how the count moved day by day and against the same number of days before, good/bad tone, who reported
it, how it was found, which other countries came up with it, and where the country ranks by news count.

The kind is worked out once per item: Wikipedia Current events lines carry their section (Armed conflicts
and attacks, Disasters and accidents...); feed items are sorted by the words in the headline and summary.
GDELT's counts are left out, as in the panel's list."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta

from worldmodel_api import briefing, news

# (key, label), in the order the card shows them. Colours live in the web app (lib/newsKinds.ts).
KINDS = [
    ("conflict", "War and attacks"),
    ("unrest", "Protests and unrest"),
    ("disaster", "Disasters and accidents"),
    ("crime", "Law and crime"),
    ("politics", "Politics and diplomacy"),
    ("economy", "Economy and business"),
    ("health", "Health and environment"),
    ("science", "Science and technology"),
    ("culture", "Culture and sport"),
    ("other", "Other"),
]
KIND_LABEL = dict(KINDS)

# Wikipedia Current events sections.
WIKI_TOPIC = {
    "armed conflicts and attacks": "conflict", "attacks and armed conflicts": "conflict",
    "disasters and accidents": "disaster", "law and crime": "crime",
    "politics and elections": "politics", "international relations": "politics",
    "business and economy": "economy", "health and environment": "health", "health and medicine": "health",
    "science and technology": "science", "arts and culture": "culture", "sports": "culture", "sport": "culture",
}

_UNREST = re.compile(r"\b(protest\w*|demonstrat\w*|riot\w*|unrest|clashes|strike(?:s|rs)? (?:by|over|against)|"
                     r"general strike|rall(?:y|ies)|tear gas|curfew|crackdown|uprising)\b", re.I)

# Tried in this order; the first that matches wins (so "army kills 12 in flood relief clash" is conflict).
_WORDS = [
    ("conflict", r"\b(war|wars|airstrikes?|air strikes?|missiles?|drones?|shell(?:ing|ed)|bomb\w*|militants?|rebels?|"
                 r"insurgen\w*|troops|soldiers|army|armed forces|military|ceasefire|truce|offensive|invasion|"
                 r"gunmen|terror\w*|jihad\w*|hostages?|frontline|front line|artillery|warships?|navy|"
                 r"attack(?:s|ed)?|ambush\w*|massacre\w*|killed in (?:an? )?(?:attack|raid|strike))\b"),
    ("disaster", r"\b(earthquakes?|quakes?|floods?|flooding|landslides?|cyclones?|typhoons?|hurricanes?|storms?|"
                 r"tornado\w*|wildfires?|bushfires?|fires?|blaze|eruptions?|volcan\w*|tsunami|drought|heatwave|"
                 r"explosions?|blast|crash(?:es|ed)?|derail\w*|collaps\w*|capsiz\w*|sinks?|sank|shipwreck|"
                 r"rescuers?|missing|mine (?:accident|disaster)|coal ?mine|stampede)\b"),
    ("crime", r"\b(police|arrest\w*|charged|court|trial|sentenc\w*|convict\w*|jail\w*|prison\w*|murder\w*|"
              r"shooting|stabb\w*|fraud|corruption|smuggl\w*|traffick\w*|cartel|gang\w*|kidnap\w*|lawsuit|"
              r"judge|prosecut\w*|investigation)\b"),
    ("politics", r"\b(election\w*|vote[sd]?|voting|ballot|parliament\w*|senate|congress|president\w*|prime minister|"
                 r"minister\w*|cabinet|government|opposition|party|coalition|referendum|diplomat\w*|summit|"
                 r"talks|treaty|sanctions?|embassy|ambassador|foreign policy|leader|king|queen|monarch|"
                 r"resign\w*|impeach\w*|coup|constitution\w*|bill|law)\b"),
    ("economy", r"\b(econom\w*|gdp|inflation|interest rates?|central bank|reserve bank|budget|tax\w*|tariffs?|"
                r"trade|exports?|imports?|markets?|stocks?|shares|investors?|currency|rupee|dollar|yuan|"
                r"oil price|prices?|jobs|unemployment|wages?|company|companies|firm|bank\w*|deal|merger|"
                r"billion|million|startup|factory|industry|business)\b"),
    ("health", r"\b(health|hospital\w*|disease\w*|outbreak|virus|vaccin\w*|cholera|measles|dengue|malaria|"
               r"covid\w*|flu|influenza|mpox|ebola|pandemic|epidemic|doctors?|medic\w*|pollution|smog|"
               r"climate|emissions|wildlife|species|environment\w*|deforestation)\b"),
    ("science", r"\b(scien\w*|research\w*|space|rocket|satellite|launch(?:es|ed)?|nasa|isro|moon|mars|"
                r"\bai\b|artificial intelligence|tech\w*|chip\w*|semiconductor\w*|internet|cyber\w*|hack\w*|"
                r"software|robot\w*|discover\w*|fossil|archaeolog\w*)\b"),
    ("culture", r"\b(film\w*|movie\w*|oscars?|music\w*|singer|album|festival|museum|art|artist|book|novel|"
                r"actor|actress|celebrit\w*|royal wedding|award\w*|cricket|football|soccer|rugby|tennis|"
                r"olympic\w*|world cup|match|tournament|league|cup|championship|coach|player)\b"),
]
_WORDS_RE = [(k, re.compile(p, re.I)) for k, p in _WORDS]

_kind_cache: dict[str, str] = {}


def kind_of(item: dict) -> str:
    """One of KINDS for a news item; worked out once per item key."""
    key = item.get("key") or ""
    if key and key in _kind_cache:
        return _kind_cache[key]
    text = f"{item.get('headline') or ''} {item.get('detail') or '' if item.get('source') == 'feeds' else ''}"
    topic = (item.get("topic") or "").strip().lower()
    k = WIKI_TOPIC.get(topic)
    if k in (None, "conflict", "politics", "crime") and _UNREST.search(text):
        k = "unrest"
    if k is None:
        if briefing.looks_like_sport(text, topic, item.get("url")) and not briefing.REAL_UNREST.search(text):
            k = "culture"
        else:
            k = next((kk for kk, p in _WORDS_RE if p.search(text)), "other")
    if key:
        if len(_kind_cache) > 50_000:
            _kind_cache.clear()
        _kind_cache[key] = k
    return k


def _day(i: dict) -> str:
    return (i.get("date") or "")[:10]


def _kinds(items: list[dict]) -> dict[str, int]:
    c = Counter(kind_of(i) for i in items)
    return {k: c.get(k, 0) for k, _ in KINDS}


def stats(entity: str, start: str, end: str, items: list[dict] | None = None) -> dict:
    """The counts for the news panel's numbers card (see the module's note)."""
    every = [i for i in (news.items() if items is None else items) if i.get("source") != "gdelt"]
    s0, e0 = date.fromisoformat(start), date.fromisoformat(end)
    span = (e0 - s0).days + 1
    before_lo = (s0 - timedelta(days=span)).isoformat()
    before_hi = (s0 - timedelta(days=1)).isoformat()

    world = [i for i in every if start <= _day(i) <= end]
    mine = [i for i in world if entity in (i.get("entities") or [])]
    before = sum(1 for i in every if before_lo <= _day(i) <= before_hi and entity in (i.get("entities") or []))
    # Was anything kept before the window at all? If not, "before" is unknown rather than zero.
    kept_from = min((_day(i) for i in every if _day(i)), default=None)
    before_known = kept_from is not None and kept_from <= before_lo

    # Day by day over the days news was kept, by week once that is more than 45 days.
    days_seen = sorted({_day(i) for i in world if _day(i)})
    series: list[dict] = []
    step = "day"
    if days_seen:
        lo = max(s0, date.fromisoformat(days_seen[0]))
        hi = min(e0, date.fromisoformat(days_seen[-1]))
        step = "week" if (hi - lo).days + 1 > 45 else "day"
        bucket = (lambda d: d - timedelta(days=d.weekday())) if step == "week" else (lambda d: d)
        per = Counter(bucket(date.fromisoformat(_day(i))) for i in mine)
        bad = Counter(bucket(date.fromisoformat(_day(i))) for i in mine if kind_of(i) in ("conflict", "unrest", "disaster"))
        d = bucket(lo)
        while d <= hi:
            series.append({"date": d.isoformat(), "n": per.get(d, 0), "trouble": bad.get(d, 0)})
            d += timedelta(days=7 if step == "week" else 1)

    tone = Counter(i.get("tone") or "neutral" for i in mine)
    outlets = Counter(i.get("outlet") for i in mine if i.get("outlet"))
    found_by = Counter(i.get("source") for i in mine if i.get("source"))
    with_c = Counter(e for i in mine for e in dict.fromkeys(i.get("entities") or []) if e != entity)
    per_country = Counter(e for i in world for e in dict.fromkeys(i.get("entities") or []))
    n = len(mine)
    rank = 1 + sum(1 for c in per_country.values() if c > n) if n else None

    return {
        "entity": entity, "start": start, "end": end, "total": n, "world_total": len(world),
        "before": before if before_known else None, "before_start": before_lo, "before_end": before_hi,
        "kinds": [{"key": k, "label": lab} for k, lab in KINDS],
        "mine": _kinds(mine), "world": _kinds(world),
        "tone": {t: tone.get(t, 0) for t in ("bad", "neutral", "good")},
        "step": step, "series": series,
        "outlets": [{"name": o, "n": c} for o, c in outlets.most_common(6)], "n_outlets": len(outlets),
        "found_by": [{"source": s, "n": c} for s, c in found_by.most_common()],
        "with": [{"entity": e, "n": c} for e, c in with_c.most_common(6)],
        "rank": rank, "countries": len(per_country),
        "by_key": {i["key"]: kind_of(i) for i in mine if i.get("key")},  # so the panel's list can filter by kind
    }
