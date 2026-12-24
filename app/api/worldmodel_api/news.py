"""Major news for Discover's News tab, from free sources read politely and kept locally.

* Wikipedia "Current events": the hand-written summary of each day's main world news
  (Portal:Current_events/<year>_<Month>_<day>), one page a day through the official API.
  The first fetch reads the last 14 days; later ones read only the days since, plus today
  and yesterday again (they are still being written).
* GDELT: how much world news names each key country, day by day for three months. A
  week with several times the usual count is a spike ("News about Fiji up 6 times this
  week"), and its tone (GDELT's average article tone) gives the item's tone. Requests are
  five seconds apart, as GDELT asks.
* News feeds: RSS headlines from RNZ, Stuff, ABC Australia, the BBC and the Guardian.
* ReliefWeb (UN): disasters and crises. Off unless you add an app name ReliefWeb has
  approved (free; Settings > Discover).

Items get a category and tags (countries found in the text) like Discover's finds, and
the same Interesting / Not interesting ratings. Kept in <home>/media/news/items.json for
`news_keep_days` (default two years); fetch times and errors in state.json.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote

import httpx

from worldmodel_contract import discover, local, peoples
from worldmodel_contract.crowd import trie

log = logging.getLogger(__name__)

USER_AGENT = "worldmodel/0.1 (personal local tool; https://github.com/Nichevo/worldmodel) httpx"
WIKI_API = "https://en.wikipedia.org/w/api.php"
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
RELIEFWEB = "https://api.reliefweb.int/v2/disasters"
FEEDS = {  # id: (name, address, country the feed is about when no country is named)
    "rnz": ("RNZ", "https://www.rnz.co.nz/rss/national.xml", "NZL"),
    "rnz_world": ("RNZ world", "https://www.rnz.co.nz/rss/world.xml", None),
    "stuff": ("Stuff", "https://www.stuff.co.nz/rss", "NZL"),
    "abc": ("ABC Australia", "https://www.abc.net.au/news/feed/2942460/rss.xml", "AUS"),
    "bbc": ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml", None),
    "guardian": ("The Guardian, world", "https://www.theguardian.com/world/rss", None),
}
# Sections of a feed that are about somewhere else (none: only the countries named), by their web address.
SECTIONS = {"rnz.co.nz/news/pacific/": None, "rnz.co.nz/news/world/": None, "rnz.co.nz/international/": None,
            "theguardian.com/australia-news/": "AUS", "theguardian.com/us-news/": "USA", "theguardian.com/uk-news/": "GBR"}
NAMED = 2  # how stories are matched to countries; raise it and the stories kept are matched again at the next fetch
SOURCES = {"wikipedia": "Wikipedia Current events", "gdelt": "GDELT news counts", "feeds": "News feeds",
           "reliefweb": "ReliefWeb (UN)"}
FIRST_DAYS = 14
GDELT_GAP = 5.5  # seconds between GDELT requests
GDELT_WAIT = 30  # seconds to wait after GDELT says too many requests, before the one retry
WIKI_GAP = 0.3   # seconds between Wikipedia requests (one at a time, as Wikipedia asks)
SPIKE = 3.0      # a week with this many times the usual news count is a spike
TOPIC_CATEGORY = {
    "armed conflicts and attacks": "Conflict and security", "arts and culture": "Society and laws",
    "business and economy": "Economy", "disasters and accidents": "Climate", "health and environment": "People",
    "international relations": "Government and politics", "law and crime": "Society and laws",
    "politics and elections": "Government and politics", "science and technology": "AI and technology",
    "sports": "Society and laws",
}
BAD_TOPICS = {"armed conflicts and attacks", "disasters and accidents"}

_lock = threading.Lock()
_running = threading.Event()


def root() -> Path:
    return local.home() / "media" / "news"


def _read(name: str, default):
    try:
        return json.loads((root() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(name: str, data) -> None:
    p = root() / name
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = local.spare(p)
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
    local.swap(tmp, p)


GOOD_WORDS = re.compile(r"\b(ceasefires?|truce|peace (deal|agreement|accord|treaty|talks)|rescued|freed|reunited|breakthrough|eradicat\w*|"
                        r"cured?|recover(s|ed|y)|celebrat\w*|landmark|milestone|record (high|harvest|low)|reopen(s|ed)?|restored|"
                        r"lifts? (sanctions|ban|curfew)|lifted|signs? (an? )?(agreement|deal|treaty|accord)|historic (agreement|deal)|"
                        r"vaccines? approved|approves? (a |the )?vaccine|aid arrives|survivors? found|released (unharmed|safely)|hostages? released)\b", re.I)
BAD_WORDS = re.compile(r"\b(kill(s|ed|ing)?|dead|deaths?|dies|died|attacks?|bomb(s|ing|ed)?|airstrikes?|war|invasion|earthquake|floods?|flooding|"
                       r"wildfires?|cyclone|hurricane|typhoon|crash(es|ed)?|shooting|murder\w*|famine|outbreak|epidemic|injur\w*|hostages?|"
                       r"collapse[sd]?|scandal|evacuat\w*|drought|missiles?|massacre|coup|riots?|recession|layoffs?|explosion)\b", re.I)


def word_tone(text: str, base: str = "neutral") -> str:
    """Good, bad or neutral from the words in a headline: news that something got better
    (a ceasefire, people rescued, a disease wiped out) is good; deaths, attacks and disasters bad."""
    good, bad = len(GOOD_WORDS.findall(text)), len(BAD_WORDS.findall(text))
    if good > bad:
        return "good"
    if bad > good or base == "bad":
        return "bad"
    return "neutral"


_items_kept: tuple | None = None  # (file stamp, items with their tone)


def items() -> list[dict]:
    """The news kept, each with its tone. Read and toned once per version of items.json (the briefing,
    Stress now, signals and the country pages all ask; toning ~6,000 headlines each time took a second)."""
    global _items_kept
    path = root() / "items.json"
    try:
        st = path.stat()
        stamp = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    hit = _items_kept
    if stamp is not None and hit is not None and hit[0] == stamp:
        return [dict(i) for i in hit[1]]
    got = _read("items.json", [])
    if not isinstance(got, list):
        return []
    for i in got:  # tone worked out when read, so older items gain it too
        if i.get("source") in ("wikipedia", "feeds"):
            base = "bad" if (i.get("topic") or "").lower() in BAD_TOPICS else "neutral"
            i["tone"] = word_tone(f"{i.get('headline', '')} {i.get('detail', '') if i.get('source') == 'feeds' else ''}", base)
    if stamp is not None:
        _items_kept = (stamp, got)
        return [dict(i) for i in got]
    return got


def state() -> dict:
    s = _read("state.json", {})
    s.setdefault("last", {})
    s.setdefault("errors", {})
    s.setdefault("wiki_days", [])
    s["running"] = _running.is_set()
    return s


def _key(*parts: str) -> str:
    return "news:" + hashlib.sha1("|".join(parts).encode()).hexdigest()[:14]


# ----------------------------------------------------------------------------- matching countries
class Names:
    """Find the countries a piece of text is about: by their names, and by what headlines call their people and places
    (peoples.WORDS), with capitals as written."""

    def __init__(self, pairs: list[tuple[str, str]]):
        self.ids: dict[str, str | None] = {}
        for ent, name in pairs:
            if name and len(name) > 3:
                self.ids[name] = ent
        for ent, _ in pairs:  # after the names: "Congo" alone means the big one
            self.ids.update({w: ent for w in peoples.words(ent)})
        self.ids.update({w: None for w in peoples.nobody()})
        self.pat = re.compile(rf"(?<![\w.])(?:{trie(list(self.ids))})(?![\w$])")
        self.name = dict(pairs)

    def find(self, text: str, limit: int = 6) -> list[str]:
        out: list[str] = []
        text = (text or "").replace("\u2019", "'").replace("\u02bb", "'")
        for m in self.pat.finditer(text):
            e = self.ids[m.group(0)]
            if e and e not in out and not (m.group(0) == "Georgia" and US_GEORGIA.search(text)):
                out.append(e)
        return out[:limit]


US_GEORGIA = re.compile(peoples.US_GEORGIA)


def _tone_cat(text: str, topic: str = "") -> str:
    t = topic.lower()
    if t in TOPIC_CATEGORY:
        return TOPIC_CATEGORY[t]
    return discover.category(None, text)


def _tags(ents: list[str], topic: str, source: str, names: Names) -> list[str]:
    return [*(names.name.get(e, e) for e in ents), *([topic] if topic else []), SOURCES[source]]


def _item(source: str, key: str, day: str, headline: str, names: Names, *, url: str | None = None, detail: str = "",
          topic: str = "", tone: str = "neutral", entities: list[str] | None = None, outlet: str | None = None,
          score: float = 0.4, image: str | None = None, time: str | None = None) -> dict:
    """One news item. image: a picture the source gave with it (feeds); time: when it was
    published, as an ISO time in UTC, when the source says (feeds give the hour, others only the day)."""
    ents = entities if entities is not None else names.find(f"{headline} {detail}")
    out = {"key": key, "kind": "news", "source": source, "outlet": outlet or SOURCES[source], "date": day,
           "headline": headline[:400], "detail": detail[:1200], "url": url, "topic": topic, "category": _tone_cat(f"{headline} {detail}", topic),
           "tone": tone, "entities": ents, "score": score, "tags": _tags(ents, topic, source, names)}
    if image:
        out["image"] = image
    if time:
        out["time"] = time
    return out


# ----------------------------------------------------------------------------- Wikipedia Current events
LINK = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
EXT = re.compile(r"\[(https?://[^\s\]]+)\s*([^\]]*)\]")
TEMPLATE = re.compile(r"\{\{[^{}]*\}\}")
COMMENT = re.compile(r"<!--.*?-->", re.S)
REF = re.compile(r"<ref[^>]*?/>|<ref[^>]*>.*?</ref>", re.S)


def wiki_plain(s: str) -> str:
    s = REF.sub("", COMMENT.sub("", s))
    for _ in range(3):
        s = TEMPLATE.sub("", s)
    s = EXT.sub("", s)
    s = LINK.sub(lambda m: m.group(2) or m.group(1), s)
    s = re.sub(r"'{2,}", "", s)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(" ".join(s.split())).strip(" ()")


def parse_current_events(text: str, day: str, names: Names) -> list[dict]:
    """The day's items: each deepest bullet, with the bullets above it as its context."""
    text = COMMENT.sub("", text)
    out: list[dict] = []
    topic = ""
    stack: list[str] = []
    lines = text.splitlines()
    for n, line in enumerate(lines):
        s = line.strip()
        head = re.fullmatch(r"(?:'''|;)\s*([^']+?)\s*(?:''')?", s)
        if head and not s.startswith("*"):
            topic, stack = wiki_plain(head.group(1)), []
            continue
        m = re.match(r"(\*+)\s*(.*)", s)
        if not m:
            continue
        depth, body = len(m.group(1)), m.group(2)
        stack = stack[:depth - 1] + [body]
        nxt = lines[n + 1].strip() if n + 1 < len(lines) else ""
        deeper = re.match(r"(\*+)", nxt)
        if deeper and len(deeper.group(1)) > depth:
            continue  # a context line: its children are the items
        plain = wiki_plain(body)
        if len(plain) < 25:
            continue
        context = " / ".join(x for x in (wiki_plain(c) for c in stack[:-1]) if x)
        url = next((u for u, _ in EXT.findall(body)), None)
        links = [a for a, _ in LINK.findall(" ".join(stack))]
        ents = names.find(" ".join([plain, context, *links]))
        t = topic.lower()
        out.append(_item("wikipedia", _key("wikipedia", day, plain[:160]), day, plain, names, url=url,
                         detail=context, topic=topic, tone="bad" if t in BAD_TOPICS else "neutral", entities=ents,
                         score=0.45 + (0.1 if t in BAD_TOPICS else 0)))
    return out


def _wiki_day(client: httpx.Client, d: date) -> str | None:
    title = f"Portal:Current_events/{d.year}_{d.strftime('%B')}_{d.day}"
    r = client.get(WIKI_API, params={"action": "parse", "page": title, "prop": "wikitext", "format": "json", "formatversion": 2})
    r.raise_for_status()
    data = r.json()
    if "error" in data:
        return None  # no page for that day (yet)
    return data["parse"]["wikitext"]


def fetch_wikipedia(client: httpx.Client, names: Names, st: dict, today: date) -> list[dict]:
    done = set(st.get("wiki_days") or [])
    days = [today - timedelta(days=k) for k in range(FIRST_DAYS)]
    want = [d for d in days if d.isoformat() not in done or (today - d).days <= 1]
    out = []
    failed = []
    for d in sorted(want, reverse=True):  # newest first
        try:
            text = _wiki_day(client, d)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            failed.append(f"{d.isoformat()}: {exc}")
            continue
        if text:
            out += parse_current_events(text, d.isoformat(), names)
            done.add(d.isoformat())
        time.sleep(WIKI_GAP)
    if failed and not out:
        raise RuntimeError(f"{len(failed)} day(s) failed, first {failed[0]}")
    st["wiki_days"] = sorted(done)[-400:]
    return out


# ----------------------------------------------------------------------------- GDELT
def spikes(timeline: list[dict], tones: list[dict] | None = None) -> dict | None:
    """The last week's news count against the 60 days before it: {ratio, week, usual, tone}."""
    vals = [float(p.get("value") or 0) for p in timeline]
    if len(vals) < 40:
        return None
    week, before = vals[-7:], vals[-67:-7]
    usual = sum(before) / len(before) if before else 0
    now = sum(week) / 7
    if usual <= 0:
        return None
    t = None
    if tones:
        tv = [float(p.get("value") or 0) for p in tones]
        if len(tv) >= 14:
            t = sum(tv[-7:]) / 7 - sum(tv[:-7]) / max(1, len(tv) - 7)
    return {"ratio": now / usual, "week": now, "usual": usual, "tone": t}


class Slowed(RuntimeError):
    """GDELT asked for fewer requests (429) twice running."""


def _gdelt(client: httpx.Client, query: str, mode: str) -> list[dict]:
    params = {"query": query, "mode": mode, "timespan": "3m", "format": "json"}
    r = client.get(GDELT, params=params)
    if r.status_code == 429:
        time.sleep(GDELT_WAIT)
        r = client.get(GDELT, params=params)
        if r.status_code == 429:
            raise Slowed("GDELT asked for fewer requests; the rest of the countries are tried on the next fetch")
    r.raise_for_status()
    try:
        data = r.json()
    except ValueError:  # GDELT answers a refused or malformed query with plain text
        raise RuntimeError(r.text[:200]) from None
    series = data.get("timeline") or []
    return series[0].get("data", []) if series else []


def fetch_gdelt(client: httpx.Client, names: Names, countries: list[str], today: date, st: dict | None = None) -> list[dict]:
    """News-count spikes for the key countries. Starts where the last fetch stopped, so a
    refusal part way through still gets every country checked over a few fetches."""
    out: list[dict] = []
    st = st if st is not None else {}
    todo = [e for e in countries if names.name.get(e)]
    start = int(st.get("gdelt_next", 0)) % len(todo) if todo else 0
    for n, ent in enumerate(todo[start:] + todo[:start]):
        name = names.name[ent]
        q = f'"{name}"'
        try:
            vol = _gdelt(client, q, "timelinevolraw")
            time.sleep(GDELT_GAP)
            tones = _gdelt(client, q, "timelinetone")
            time.sleep(GDELT_GAP)
        except Slowed:
            st["gdelt_next"] = (start + n) % len(todo)
            if out or n:
                return out  # some countries done: keep them, the rest next time
            raise
        st["gdelt_next"] = 0
        s = spikes(vol, tones)
        if not s or s["ratio"] < SPIKE:
            continue
        tone = "neutral" if s["tone"] is None or abs(s["tone"]) < 1 else ("bad" if s["tone"] < 0 else "good")
        week = (today - timedelta(days=today.weekday())).isoformat()
        out.append(_item("gdelt", _key("gdelt", ent, week), today.isoformat(), f"News about {name} up {s['ratio']:.0f} times this week",
                         names, detail=f"About {s['week']:.0f} articles a day in the last week, against {s['usual']:.0f} a day in the two months before "
                                       f"(GDELT's count of world news naming {name})."
                                       + (f" Their tone is {'darker' if s['tone'] < 0 else 'brighter'} than usual." if s["tone"] is not None and abs(s["tone"]) >= 1 else ""),
                         url=f"{GDELT}?query={quote(q)}&mode=artlist&timespan=7d&sort=hybridrel",
                         topic="News spike", tone=tone, entities=[ent], score=0.5 + 0.1 * min(4, s["ratio"] - SPIKE)))
    return out


# ----------------------------------------------------------------------------- feeds
MEDIA = "{http://search.yahoo.com/mrss/}"
IMG_TAG = re.compile(r"""<img[^>]+src=["']([^"']+)["']""", re.I)


def _https(u: str | None) -> str | None:
    u = (u or "").strip()
    return u if u.startswith(("https://", "http://")) else None


def feed_image(it: ET.Element) -> str | None:
    """The picture a feed item comes with: media:content or media:thumbnail (the widest),
    an image enclosure, or the first picture in its description."""
    best, width = None, -1
    for tag in ("content", "thumbnail"):
        for el in [*it.iter(MEDIA + tag)]:
            u = _https(el.get("url"))
            kind = el.get("medium") or el.get("type") or "image"
            if not u or not (kind == "image" or kind.startswith("image/")):
                continue
            try:
                w = int(el.get("width") or 0)
            except ValueError:
                w = 0
            if w > width:
                best, width = u, w
    if best:
        return best
    for el in it.iter("enclosure"):
        if (el.get("type") or "").startswith("image/") and _https(el.get("url")):
            return _https(el.get("url"))
    m = IMG_TAG.search(html.unescape(it.findtext("description") or ""))
    return _https(m.group(1)) if m else None


def story_countries(feed_id: str, head: str, desc: str, link: str | None, names: Names) -> list[str]:
    """The countries a feed's story is about: those it names, and the feed's own country first unless the headline names
    another ("Saipan declares emergency" from RNZ is not New Zealand's news; "Police charge man" is)."""
    home = next((ent for part, ent in SECTIONS.items() if part in (link or "")), FEEDS[feed_id][2])
    found = names.find(f"{head} {desc}")
    if home and home not in found and not names.find(head):
        found = [home, *found]
    return found[:6]


def _match_again(names: Names) -> int:
    """Match the feeds' stories kept from before the matching last changed: a story stays for up to two years."""
    by_title = {title: fid for fid, (title, _, _) in FEEDS.items()}
    with _lock:
        kept = items()
        old = [i for i in kept if i.get("source") == "feeds" and i.get("named") != NAMED and i.get("outlet") in by_title]
        for i in old:
            i["entities"] = story_countries(by_title[i["outlet"]], i.get("headline", ""), i.get("detail", ""), i.get("url"), names)
            i["tags"], i["named"] = _tags(i["entities"], i.get("topic", ""), "feeds", names), NAMED
        if old:
            _write("items.json", kept)
    return len(old)


def parse_feed(text: str, feed_id: str, names: Names) -> list[dict]:
    title = FEEDS[feed_id][0]
    try:
        root_el = ET.fromstring(text.encode() if isinstance(text, str) else text)
    except ET.ParseError:
        return []
    out = []
    for it in root_el.iter("item"):
        head = html.unescape((it.findtext("title") or "").strip())
        link = (it.findtext("link") or "").strip() or None
        desc = " ".join(re.sub(r"<[^>]+>", " ", html.unescape(it.findtext("description") or "")).split())
        when = it.findtext("pubDate")
        stamp = None
        try:
            at = parsedate_to_datetime(when) if when else None
            day = at.date().isoformat() if at else date.today().isoformat()
            if at and at.tzinfo:
                stamp = at.astimezone(timezone.utc).isoformat(timespec="minutes").replace("+00:00", "Z")
        except (TypeError, ValueError):
            day = date.today().isoformat()
        if not head:
            continue
        out.append({**_item("feeds", _key("feeds", link or head), day, head, names, url=link, detail=desc[:800],
                            entities=story_countries(feed_id, head, desc, link, names), outlet=title, score=0.35,
                            image=feed_image(it), time=stamp), "named": NAMED})
    return out


def fetch_feeds(client: httpx.Client, names: Names, ids: list[str]) -> list[dict]:
    """Each chosen feed; one that fails or is not a feed is named in the error, the others still count."""
    out, bad = [], []
    for f in ids:
        if f not in FEEDS:
            continue
        try:
            r = client.get(FEEDS[f][1])
            r.raise_for_status()
        except httpx.HTTPError as exc:
            bad.append(f"{FEEDS[f][0]}: {str(exc).splitlines()[0][:120]}")
            continue
        got = parse_feed(r.text, f, names)
        if not got:
            bad.append(f"{FEEDS[f][0]}: no headlines in the reply (the feed may have moved)")
        out += got
    if bad and not out:
        raise RuntimeError("; ".join(bad))
    if bad:
        log.warning("news feeds: %s", "; ".join(bad))
    return out


# ----------------------------------------------------------------------------- ReliefWeb
def parse_reliefweb(data: dict, names: Names) -> list[dict]:
    out = []
    for d in data.get("data", []):
        f = d.get("fields") or {}
        name = f.get("name") or ""
        ents = [c.get("iso3", "").upper() for c in f.get("country") or [] if c.get("iso3")]
        day = ((f.get("date") or {}).get("created") or "")[:10] or date.today().isoformat()
        kinds = ", ".join(t.get("name", "") for t in f.get("type") or [])
        out.append(_item("reliefweb", _key("reliefweb", str(d.get("id") or name)), day, name, names,
                         url=f.get("url_alias") or f.get("url"), detail=f"{kinds}. Status: {f.get('status', '')}." if kinds else "",
                         topic="Disasters and accidents", tone="bad", entities=ents[:6], score=0.5))
    return out


def fetch_reliefweb(client: httpx.Client, names: Names, app: str) -> list[dict]:
    params = [("appname", app), ("preset", "latest"), ("limit", "50"),
              *(("fields[include][]", f) for f in ("name", "country", "date", "type", "status", "url_alias"))]
    r = client.get(RELIEFWEB, params=params)
    r.raise_for_status()
    return parse_reliefweb(r.json(), names)


# ----------------------------------------------------------------------------- run
def is_due(settings: dict, st: dict | None = None) -> bool:
    st = st or state()
    last = st.get("finished_at")
    if not last:
        return True
    try:
        at = datetime.fromisoformat(last)
    except ValueError:
        return True
    return datetime.now(timezone.utc) - at >= timedelta(hours=float(settings.get("news_every_hours", 6)))


def run(settings: dict, names: Names, client: httpx.Client | None = None, today: date | None = None) -> dict:
    """Fetch every switched-on source; one failing never stops the others. Returns the state."""
    if _running.is_set():
        return state()
    _running.set()
    return _run(settings, names, client, today)


def _run(settings: dict, names: Names, client: httpx.Client | None, today: date | None) -> dict:
    own = client is None
    client = client or httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    today = today or date.today()
    try:
        _match_again(names)
        st = state()
        on = [w for w in str(settings.get("news_sources") or "").split(",") if w in SOURCES]
        jobs = {
            "wikipedia": lambda: fetch_wikipedia(client, names, st, today),
            "feeds": lambda: fetch_feeds(client, names, str(settings.get("news_feeds") or "").split(",")),
            "reliefweb": lambda: fetch_reliefweb(client, names, str(settings.get("news_reliefweb_app") or "")),
            "gdelt": lambda: fetch_gdelt(client, names, [k for k in str(settings.get("discover_key_countries") or "").split(",") if k], today, st),
        }
        keep_from = (today - timedelta(days=int(settings.get("news_keep_days", 730)))).isoformat()

        def save(found: list[dict], done: bool) -> None:
            # Saved after each source, so the News tab fills in while the slow ones (GDELT) are still going.
            with _lock:
                by = {i["key"]: i for i in items() if i.get("date", "") >= keep_from}
                for i in found:
                    if i["date"] >= keep_from:
                        old = by.setdefault(i["key"], {**i, "first_seen": today.isoformat()})
                        for f in ("image", "time"):  # items kept from before pictures were read gain them
                            if i.get(f) and not old.get(f):
                                old[f] = i[f]
                _write("items.json", sorted(by.values(), key=lambda i: (i["date"], i["key"]), reverse=True))
                if done:
                    st["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                _write("state.json", {k: v for k, v in st.items() if k != "running"})
        for src in ("feeds", "wikipedia", "reliefweb", "gdelt"):  # quickest first, GDELT (5 s a request) last
            if src not in on or (src == "reliefweb" and not settings.get("news_reliefweb_app")):
                continue
            try:
                found = jobs[src]()
                st["last"][src] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "items": len(found)}
                st["errors"].pop(src, None)
            except Exception as exc:  # noqa: BLE001 - one source down must not stop the others
                found = []
                log.warning("news: %s failed: %s", src, exc)
                st["errors"][src] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "error": str(exc)[:300]}
            save(found, False)
        save([], True)
        return state()
    finally:
        if own:
            client.close()
        _running.clear()


def start(settings: dict, names: Names) -> bool:
    """Fetch in the background; False when a fetch is already running."""
    with _lock:
        if _running.is_set():
            return False
        _running.set()
    threading.Thread(target=_run, args=(settings, names, None, None), daemon=True, name="news").start()
    return True


# ----------------------------------------------------------------------------- link previews
# When a news item is opened on the map, its article's own page is read once for the picture and
# summary it offers link previews (og:image, og:description). Only the page clicked, never in bulk;
# kept in previews.json so the same article is never read twice.
PREVIEW_MAX_BYTES = 1_500_000
PREVIEW_KEEP = 4000
PREVIEW_RETRY_HOURS = 24  # a page that failed is tried again after this long
META = re.compile(r"<meta\s+[^>]*>", re.I)
ATTR = re.compile(r"""([a-zA-Z_:.-]+)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""")
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_preview_lock = threading.Lock()


def page_meta(text: str, base: str) -> dict:
    """The link-preview fields of a web page: title, description, image, site name and publish time."""
    from urllib.parse import urljoin
    got: dict[str, str] = {}
    head = text[: text.lower().find("</head>") + 7] if "</head>" in text.lower() else text[:300_000]
    for tag in META.findall(head):
        a = {k.lower(): v.strip("\"'") for k, v in ATTR.findall(tag)}
        name = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
        if name and "content" in a and name not in got:
            got[name] = html.unescape(a["content"]).strip()
    pick = lambda *ks: next((got[k] for k in ks if got.get(k)), None)  # noqa: E731
    title = pick("og:title", "twitter:title")
    if not title:
        m = TITLE.search(head)
        title = html.unescape(" ".join(m.group(1).split())) if m else None
    image = pick("og:image:secure_url", "og:image", "og:image:url", "twitter:image", "twitter:image:src", "thumbnailurl")
    image = urljoin(base, image) if image else None
    out = {"title": title, "description": pick("og:description", "twitter:description", "description"),
           "image": _https(image), "site": pick("og:site_name", "application-name"),
           "published": pick("article:published_time", "og:published_time", "datepublished", "date", "pubdate")}
    return {k: (v[:1200] if isinstance(v, str) else v) for k, v in out.items() if v}


def _public_host(url: str) -> bool:
    """Only pages on the open internet: never this PC or the local network."""
    import ipaddress
    import socket
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except OSError:
        return True  # let the fetch report it (and behind a proxy names may not resolve here)
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return True


def preview(url: str, client: httpx.Client | None = None) -> dict:
    """The picture and summary an article's page offers, read once and kept. {url, ...fields} or {url, error}."""
    url = (url or "").strip()
    if not _https(url):
        return {"url": url, "error": "Not a web address"}
    with _preview_lock:
        kept = _read("previews.json", {})
        if not isinstance(kept, dict):
            kept = {}
        old = kept.get(url)
    if old and not old.get("error"):
        return {"url": url, **old}
    if old and old.get("at"):
        try:
            if datetime.now(timezone.utc) - datetime.fromisoformat(old["at"]) < timedelta(hours=PREVIEW_RETRY_HOURS):
                return {"url": url, **old}
        except ValueError:
            pass
    if not _public_host(url):
        return {"url": url, "error": "Only pages on the open internet are read"}
    own = client is None
    client = client or httpx.Client(timeout=10, follow_redirects=True, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
    now_ = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        with client.stream("GET", url) as r:
            if r.status_code >= 400:
                found = {"error": f"The site answered {r.status_code}", "at": now_}
            elif "html" not in (r.headers.get("content-type") or "html").lower():
                found = {"error": "Not a web page", "at": now_}
            else:
                buf = b""
                for chunk in r.iter_bytes():
                    buf += chunk
                    if len(buf) >= PREVIEW_MAX_BYTES or b"</head>" in buf.lower():
                        break
                found = page_meta(buf.decode(r.encoding or "utf-8", errors="replace"), str(r.url))
                found["at"] = now_
                if not (found.get("image") or found.get("description")):
                    found.setdefault("note", "The page gives no picture or summary")
    except httpx.HTTPError as exc:
        found = {"error": str(exc).splitlines()[0][:160] or type(exc).__name__, "at": now_}
    finally:
        if own:
            client.close()
    with _preview_lock:
        kept = _read("previews.json", {})
        if not isinstance(kept, dict):
            kept = {}
        kept[url] = found
        if len(kept) > PREVIEW_KEEP:
            kept = dict(sorted(kept.items(), key=lambda kv: kv[1].get("at", ""))[-PREVIEW_KEEP:])
        _write("previews.json", kept)
    return {"url": url, **found}


def about(entity: str, start: str, end: str, limit: int = 40) -> list[dict]:
    """News items naming a country between two days, newest first (not GDELT's counts), with any picture kept."""
    out = [i for i in items() if i.get("source") != "gdelt" and entity in (i.get("entities") or [])
           and start <= (i.get("date") or "")[:10] <= end]
    out.sort(key=lambda i: (i.get("time") or i.get("date") or "", i.get("score", 0)), reverse=True)
    keep = ("key", "source", "outlet", "date", "time", "headline", "detail", "url", "topic", "tone", "entities", "image")
    return [{k: i.get(k) for k in keep} for i in out[:limit]]
