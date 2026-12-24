"""The Briefing page, the "Latest on" strip on country pages, and news watch words.

Everything the app hears about arrives as one of five kinds, shown on one shared card:
feeds (news and CrisisWatch), finds (Discover), events (dated things that happened),
due (things coming up) and yours (what you kept). The Briefing sorts them into four
lanes: Happening, Found, Due and Yours.

Watch words: news that names one of your watch words (coup, protest, assassination...)
and a country becomes a "reported" item. Items about the same word, country and day
from several outlets are merged, placed on a city named in the text where one matches
(else the country), and marked confirmed once a dataset holds a matching event within
three days. The map draws reported items hollow and confirmed ones solid.

The functions here are pure (lists in, lists out) so they can be tested without a
warehouse; main.py feeds them.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from worldmodel_contract import discover

# Which kind of dataset event confirms a news item about each watch word.
WORD_KIND = {
    "coup": {"coup"}, "assassination": {"leader", "notable", "conflict"}, "assassinated": {"leader", "notable", "conflict"},
    "invasion": {"conflict"}, "airstrike": {"conflict"}, "air strike": {"conflict"}, "massacre": {"conflict"},
    "ceasefire": {"conflict"}, "hostage": {"conflict"}, "blockade": {"conflict"},
    "tsunami": {"disaster", "earthquake"}, "eruption": {"disaster"}, "earthquake": {"disaster", "earthquake"},
    "cyclone": {"disaster", "storm"}, "hurricane": {"disaster", "storm"}, "typhoon": {"disaster", "storm"},
    "flood": {"disaster"}, "floods": {"disaster"}, "wildfire": {"disaster"}, "famine": {"disaster"},
    "outbreak": {"epidemic"}, "sanctions": {"sanction"}, "default": {"crisis"}, "impeachment": {"leader"},
    "resigns": {"leader"}, "protest": {"protest"}, "protests": {"protest"}, "riot": {"protest"}, "riots": {"protest"},
    "uprising": {"protest", "conflict"}, "martial law": {"coup", "conflict"}, "state of emergency": {"disaster", "conflict"},
}

# The colour family of each kind of marker on the map (the app maps these to its palette).
KIND_GROUP = {
    "coup": "conflict", "conflict": "conflict", "protest": "conflict", "sanction": "politics", "election": "politics",
    "leader": "politics", "summit": "politics", "un": "politics", "court": "politics", "treaty": "politics",
    "disaster": "hazard", "earthquake": "hazard", "storm": "hazard", "epidemic": "hazard",
    "crisis": "economy", "recession": "economy", "imf": "economy", "trade_dispute": "economy",
    "outage": "outage",  # a colour of its own: a cable cut or a power cut is not a conflict
}
# An internet outage goes on the map and in the Briefing from this many hours; the country's own list has them all.
OUTAGE_HOURS = 12

# Kinds that are not news on a map or in a briefing: long episodes worked out from yearly data,
# and holidays (every country has dozens).
QUIET_KINDS = {"recession", "boom", "inflation", "debt", "holiday", "independence", "notable", "law", "crisiswatch"}


def words(setting: str) -> list[str]:
    """The watch words from the setting, in order."""
    return [w.strip() for w in (setting or "").split(",") if w.strip()]


def _pattern(ws: list[str]) -> re.Pattern | None:
    if not ws:
        return None
    alts = sorted(ws, key=len, reverse=True)
    return re.compile(r"\b(" + "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in alts) + r")\b", re.I)


# Watch words that news also uses in a figurative or sporting sense ("a recruitment coup", "pitch invasion",
# "flood of signings", "character assassination"). An occurrence inside one of these phrases never counts, and in
# a sport story these words count only when the text also reads as real unrest (troops, army, government...).
FIGURATIVE = re.compile(
    r"\b(?:(?:recruitment|recruiting|signing|transfer|major|massive|big|huge|real|stunning|coaching|marketing|pr|"
    r"publicity|public relations|diplomatic|commercial|ratings|box[- ]office|fashion|design|style|retail|tactical|"
    r"selection|scouting|boardroom|branding|media)\s+coup|coup\s+(?:de\s+(?:gr[aâ]ce|th[eé][aâ]tre|de\s+foudre|"
    r"de\s+ma[iî]tre|d'?oeil)|for\s+(?:the\s+)?(?:club|team|side|franchise|network|label|brand))|"
    r"pitch\s+invasion|field\s+invasion|court\s+invasion|stage\s+invasion|home\s+invasion|"
    r"character\s+assassination|(?:try|goal|run|trophy|title|medal|win|points?|rain|news)\s+famine|"
    r"(?:tsunami|flood|riot|famine|uprising)s?\s+of\s+(?!people\b)|outbreaks?\s+of\s+(?:the\s+)?(?:\w+\s+){0,2}"
    r"(?:war|wars|fighting|violence|hostilities|unrest|laughter)|eruptions?\s+of\s+(?:violence|fighting|anger|joy|protest\w*)|"
    r"(?:eruption|outbreak|massacre|blockade)\s+of\s+(?:colou?rs?|emotions?|support|"
    r"signings?|offers|goals|tries|runs|praise|tributes|messages|applications|complaints|orders|interest|"
    r"injuries|wickets|laughter|anger|joy|cheers|boos|criticism|fans)|by\s+default|default\s+(?:setting|option|"
    r"choice|mode|browser|app)|hostage\s+to\s+fortune|held\s+hostage\s+by\s+(?:the\s+)?(?:weather|injur\w*|form)|"
    r"(?:coach|captain|manager|chairman|ceo|chief executive|host|presenter|editor)\s+resigns)\b",
    re.I)
# Words that sport (and other light) stories borrow: these need a sign of real unrest to count there.
SPORT_PRONE = {"coup", "invasion", "massacre", "blockade", "hostage", "uprising", "riot", "riots", "resigns",
               "default", "sanctions", "assassination", "assassinated", "famine", "outbreak", "protest", "protests",
               "airstrike", "air strike", "ceasefire", "martial law", "state of emergency"}
SPORT_CUES = re.compile(
    r"\b(?:nrl|afl|nfl|nba|mlb|nhl|epl|a-league|super rugby|rugby|league|football|soccer|cricket|netball|tennis|golf|"
    r"basketball|baseball|hockey|surfing|cycling|athletics|olympics?|world cup|premiership|grand final|"
    r"season|club|clubs|squad|coach|captain|striker|winger|halfback|five-eighth|centre|prop|fullback|batter|bowler|"
    r"wicket|innings|test match|fixture|derby|playoffs?|semi-final|quarter-final|match|matches|game|tournament|"
    r"championship|title|medal|signing|signs|re-sign|re-signs|re-signed|contract|transfer|recruitment|"
    r"premiers?|referee|umpire|try|tries|goal|goals|scored|teammates?|fans)\b", re.I)
REAL_UNREST = re.compile(
    r"\b(?:troops|soldiers|military|army|junta|general|generals|president|prime minister|government|parliament|"
    r"rebels?|militia|gunmen|police|curfew|tanks|killed|dead|deaths|casualties|state television|martial)\b", re.I)


# One of these is enough: nothing else is called a T20 series or a grand prix.
SURELY_SPORT = re.compile(
    r"\b(?:t20|t20i|odi|odis|the ashes|test series|t20 series|state of origin|six nations|super rugby|all blacks|wallabies|black caps|"
    r"black ferns|wimbledon|grand prix|formula (?:1|one)|f1|ufc|premier league|champions league|fifa|super bowl|melbourne cup|"
    r"tour de france|ryder cup|davis cup)\b", re.I)


def looks_like_sport(text: str, topic: str = "", url: str | None = None) -> bool:
    """A sport story: topic says so, the link sits under /sport, or the text names a sporting event
    or has three or more sport words."""
    if "sport" in (topic or "").lower():
        return True
    if url and re.search(r"/sports?(?:/|-|$)|//sports?\.", url, re.I):
        return True
    if SURELY_SPORT.search(text or ""):
        return True
    return len({m.group(0).lower() for m in SPORT_CUES.finditer(text or "")}) >= 3


def matched(text: str, ws: list[str], *, topic: str = "", url: str | None = None) -> list[str]:
    """The watch words found in a piece of text, each once, in the order of the list.
    Figurative uses ("recruitment coup", "pitch invasion") never count; in a sport story the words in
    SPORT_PRONE count only when the text also names real unrest (troops, army, government...)."""
    p = _pattern(ws)
    if not p:
        return []
    text = text or ""
    skip = [(m.start(), m.end()) for m in FIGURATIVE.finditer(text)]
    sporty = None
    found: set[str] = set()
    for m in p.finditer(text):
        if any(a <= m.start() < b for a, b in skip):
            continue
        w = " ".join(m.group(1).lower().split())
        if w in SPORT_PRONE:
            if sporty is None:
                sporty = looks_like_sport(text, topic, url) and not REAL_UNREST.search(text)
            if sporty:
                continue
        found.add(w)
    return [w for w in ws if w in found]


def _day(s: str | None) -> date | None:
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def place_in(text: str, cities: list[tuple[str, float, float]]) -> dict | None:
    """The biggest city of the country named in the text (cities come biggest first)."""
    low = f" {(text or '').lower()} "
    for name, lat, lon in cities:
        n = name.lower()
        # the plain substring test first: a regex per city was most of the Newsdesk map's 30 s (hundreds of stories
        # against hundreds of big cities each)
        if len(n) >= 4 and n in low and re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", low):
            return {"name": name, "lat": lat, "lon": lon}
    return None


ARTICLE_FIELDS = ("key", "source", "outlet", "date", "time", "headline", "detail", "url", "topic", "image")


def watch_hits(items: list[dict], ws: list[str], since: str, *, until: str | None = None, min_outlets: int = 1,
               cities: dict[str, list[tuple[str, float, float]]] | None = None,
               confirm: list[dict] | None = None, headline_only: bool = True) -> list[dict]:
    """News items naming a watch word and a country, merged by word, country and day.
    headline_only: the word must be in the headline (a summary's last line often gives the background: "since the
    invasion", "amid protests last year"). The whole text still decides whether a story is sport.
    confirm: dataset events (entity_id, kind, start_date) that turn a report solid."""
    if not ws:
        return []
    groups: dict[tuple, dict] = {}
    for it in items:
        if it.get("kind") != "news" or it.get("source") == "gdelt":  # GDELT items are counts, not reports
            continue
        day = (it.get("date") or "")[:10]
        if not day or day < since[:10] or (until and day > until[:10]):
            continue
        text = f"{it.get('headline', '')} {it.get('detail', '')}"
        hit = matched(text, ws, topic=it.get("topic") or "", url=it.get("url"))
        if headline_only:
            named = matched(it.get("headline", ""), ws)
            hit = [w for w in hit if w in named]
        ents = it.get("entities") or []
        if not hit or not ents:
            continue
        key = (hit[0], ents[0], day)
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "key": f"watch:{hit[0]}:{ents[0]}:{day}", "word": hit[0], "words": list(hit), "date": day,
                "entity_id": ents[0], "entities": list(ents), "headline": it.get("headline", ""), "detail": it.get("detail", ""),
                "url": it.get("url"), "outlets": [], "urls": [], "score": it.get("score", 0.4), "place": None,
                "confirmed": False, "tone": "bad" if hit[0] not in ("ceasefire",) else "good",
                "image": it.get("image"), "time": it.get("time"), "outlet": it.get("outlet") or it.get("source"),
                "source": it.get("source"), "articles": [],
            }
        outlet = it.get("outlet") or it.get("source") or ""
        if outlet and outlet not in g["outlets"]:
            g["outlets"].append(outlet)
        if it.get("url") and it["url"] not in g["urls"]:
            g["urls"].append(it["url"])
        if len(g["articles"]) < 12 and all(a["url"] != it.get("url") or not a["url"] for a in g["articles"]):
            # every report merged into this one, for the news panel's list and related links
            g["articles"].append({k: it.get(k) for k in ARTICLE_FIELDS})
        g["words"] = list(dict.fromkeys([*g["words"], *hit]))
        if it.get("score", 0) > g["score"]:
            g.update(headline=it.get("headline", ""), detail=it.get("detail", ""), url=it.get("url"), score=it.get("score", 0),
                     time=it.get("time"), outlet=it.get("outlet") or it.get("source"), source=it.get("source"),
                     image=it.get("image"))
        if g["place"] is None and cities:
            g["place"] = place_in(text, cities.get(ents[0], []))
    out = [g for g in groups.values() if len(g["outlets"]) >= min_outlets]
    by_entity: dict[str, list[dict]] = {}
    for e in confirm or []:
        by_entity.setdefault(e["entity_id"], []).append(e)
    for g in out:
        want = set().union(*(WORD_KIND.get(w, set()) for w in g["words"]))
        d = _day(g["date"])
        for e in by_entity.get(g["entity_id"], []):
            ed = _day(str(e.get("start_date")))
            if e.get("kind") in want and d and ed and abs((ed - d).days) <= 3:
                g["confirmed"] = True
                g["confirmed_by"] = e.get("title")
                break
        g["n_outlets"] = len(g["outlets"])
        g["group"] = next((KIND_GROUP[k] for w in g["words"] for k in sorted(WORD_KIND.get(w, ())) if k in KIND_GROUP), "news")
    out.sort(key=lambda g: (g["date"], g["n_outlets"], g["score"]), reverse=True)
    return out


# ----------------------------------------------------------------------------- the shared card
def card(kind: str, key: str, title: str, *, detail: str = "", day: str | None = None, entities: list[str] | None = None,
         source: str = "", url: str | None = None, href: str | None = None, tone: str = "neutral", group: str | None = None,
         **extra) -> dict:
    """One item on the shared card. kind: feed, find, event, due or yours."""
    return {"kind": kind, "key": key, "title": title, "detail": detail, "date": day, "entities": entities or [],
            "source": source, "url": url, "href": href, "tone": tone, "group": group, **extra}


CW_WORDS = {"deteriorated": "Deteriorated", "risk_alert": "Conflict risk alert", "improved": "Improved",
            "resolution_opportunity": "Resolution opportunity", "unchanged": "Unchanged"}


def crisiswatch_cards(rows: list[dict], month: str | None, keys: list[str]) -> list[dict]:
    """The month's changed CrisisWatch situations, key countries and alerts first."""
    order = {"risk_alert": 0, "deteriorated": 1, "resolution_opportunity": 2, "improved": 3}
    changed = [r for r in rows if r.get("subkind") in order]
    changed.sort(key=lambda r: (r["entity_id"] not in keys, order[r["subkind"]], r.get("name") or ""))
    return [card("feed", f"cw:{month}:{r['entity_id']}:{r.get('place') or ''}",
                 f"{r.get('name') or r['entity_id']}{' (' + r['place'] + ')' if r.get('place') else ''}: {CW_WORDS[r['subkind']].lower()}",
                 detail=r.get("detail") or "", day=f"{month}-01" if month else None, entities=[r["entity_id"]],
                 source="CrisisWatch", url=r.get("url"), href=f"/entity/{r['entity_id']}#crisiswatch",
                 tone="good" if r["subkind"] in ("improved", "resolution_opportunity") else "bad", group="crisiswatch",
                 rating=r["subkind"]) for r in changed]


def event_cards(events: list[dict], *, due: bool = False) -> list[dict]:
    """Dated events as cards, newest first (or soonest first for things due)."""
    out = []
    for e in events:
        if e.get("kind") in QUIET_KINDS:
            continue
        size = ""
        if e.get("deaths"):
            size = f"{int(e['deaths']):,} deaths"
        elif e.get("size") and e.get("size_unit"):
            size = f"{e['size']:g} {e['size_unit']}"
        detail = " · ".join(x for x in (e.get("place") or "", size, (e.get("detail") or "")[:300]) if x)
        out.append(card("due" if due else "event", f"ev:{e['event_id']}:{e['entity_id']}", e["title"], detail=detail,
                        day=str(e["start_date"])[:10], entities=[e["entity_id"]], source=e.get("source_id") or "",
                        url=e.get("url"), href=f"/events?entity={e['entity_id']}&year={str(e['start_date'])[:4]}", group=e.get("kind"),
                        tone="neutral" if due or e.get("kind") in ("election", "sport", "summit") else "bad"))
    out.sort(key=lambda c: c["date"] or "", reverse=not due)
    return out


def watch_cards(hits: list[dict]) -> list[dict]:
    return [card("feed", h["key"], h["headline"], detail=f"{', '.join(h['outlets'])}", day=h["date"], entities=h["entities"],
                 source="Reported in the news", url=h["url"], href="/?w=7d", tone=h["tone"], group="watch", word=h["word"],
                 confirmed=h["confirmed"], n_outlets=h["n_outlets"]) for h in hits]


def news_cards(items: list[dict], since: str, limit: int, entity: str | None = None) -> list[dict]:
    """Top news (Wikipedia Current events and the feeds) since a day, best first."""
    keep = [i for i in items if i.get("kind") == "news" and i.get("source") != "gdelt" and (i.get("date") or "") >= since
            and (entity is None or entity in (i.get("entities") or []))]
    # newest day first, the most important first within a day: by score alone, a week-old Wikipedia
    # or ReliefWeb item (scored higher) pushed every one of today's headlines off the list
    keep.sort(key=lambda i: (i.get("date") or "", i.get("score", 0)), reverse=True)
    return [card("feed", i["key"], i["headline"], detail=i.get("detail") or "", day=i.get("date"), entities=i.get("entities") or [],
                 source=i.get("outlet") or "News", url=i.get("url"), href="/discover?tab=news", tone=i.get("tone", "neutral"),
                 group="news") for i in keep[:limit]]


def find_cards(finds: list[dict], limit: int) -> list[dict]:
    return [card("find", f["key"], f["headline"], detail=f.get("detail") or "", entities=f.get("entities") or [],
                 source=discover.KINDS.get(f.get("kind", ""), ""), href=f"/discover?q={f['headline'][:60]}", tone=f.get("tone", "neutral"),
                 group=f.get("category"), new=bool(f.get("new")), rating=f.get("rating", 0),
                 find_kind=f.get("kind"), chart=f.get("chart")) for f in finds[:limit]]


def yours_cards(items: list[dict], limit: int) -> list[dict]:
    return [card("yours", f"hl:{h['id']}", h.get("title") or h.get("text", "")[:80] or "Kept item", detail=(h.get("note") or h.get("text") or "")[:300],
                 day=(h.get("created_at") or "")[:10], entities=h.get("entities") or [], source="Highlights",
                 href=f"/highlights?q={h['id']}", group=h.get("kind")) for h in items[:limit]]


def window(days: int, today: date | None = None) -> tuple[str, str]:
    t = today or date.today()
    return (t - timedelta(days=days)).isoformat(), t.isoformat()
