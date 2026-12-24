"""The link to Newsdesk, the separate news app that runs beside worldmodel on this PC.

Newsdesk collects news from many outlets and languages, groups articles into stories and scores
them. It writes a summary package (var/out/summary.json, also served at GET /summary on its own
port). worldmodel reads only that package, never Newsdesk's database:

* summary(): the package, from Newsdesk's address (a quick call), else the file in its folder,
  kept for a minute. None when Newsdesk is not installed or has written nothing yet.
* The Briefing's "Top stories" card and each country's "In the news" card use it.
* week(): Newsdesk's weekly report, short, for the Briefing's Week digest (kept with the digest).
* war_updates(): the newest war posts from the Telegram channels Newsdesk reads (unchecked), matched to
  worldmodel's wars by country (Wars page, the Fighting map layer).
* sync_forecasts() / forecast_set(): Newsdesk's storyline chances (escalate, calm, end in 30 and 90 days) and every
  one already scored, kept in <data>/forecasts/newsdesk.json so the Predictions record lists and scores them
  (calls.newsdesk_calls) even while Newsdesk is closed.
* write_names(): worldmodel's groups (EU, NATO, ASEAN ...) with their short names go to
  Newsdesk's var/in/names.json, so Newsdesk can tag stories about them. Written only when
  the list changes.

Settings > Briefing: newsdesk_on, newsdesk_url, newsdesk_folder (blank: a Newsdesk folder
beside the worldmodel folder), newsdesk_week, newsdesk_forecasts, newsdesk_war_updates, newsdesk_highlights, newsdesk_upcoming.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from worldmodel_contract import local

log = logging.getLogger(__name__)

KEEP = 60.0          # seconds a summary is kept before asking again
TIMEOUT = 3.0        # Newsdesk answers from a file it already wrote, so this is plenty
FORMATS = {1}        # summary formats this reader knows; fields it does not know are ignored

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "key": None, "pkg": None, "from": None, "error": None}


def folder(settings: dict, root: Path | None = None) -> Path:
    """Newsdesk's folder: the setting, else a Newsdesk folder beside the worldmodel folder."""
    if settings.get("newsdesk_folder"):
        return Path(str(settings["newsdesk_folder"])).expanduser()
    home = (root or local.home()).resolve()
    return home.parent.parent / "Newsdesk"


def _from_url(url: str) -> dict | None:
    r = httpx.get(url.rstrip("/") + "/summary", timeout=TIMEOUT, headers={"Accept": "application/json"})
    if r.status_code == 503:  # running, but no summary written yet
        return None
    r.raise_for_status()
    return r.json()


def _from_file(base: Path) -> dict | None:
    p = base / "var" / "out" / "summary.json"
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _clean(pkg) -> dict | None:
    if not isinstance(pkg, dict) or pkg.get("format") not in FORMATS or not isinstance(pkg.get("stories"), dict):
        return None
    return pkg


def summary(settings: dict, root: Path | None = None, force: bool = False) -> dict:
    """{"pkg": the package or None, "from": "url" | "file" | None, "error": why it is missing, "folder", "url"}."""
    url = str(settings.get("newsdesk_url") or "")
    base = folder(settings, root)
    key = (url, str(base))
    with _lock:
        if not force and _cache["key"] == key and time.monotonic() - _cache["at"] < KEEP:
            return dict(_cache, folder=str(base), url=url)
        pkg, came, errors = None, None, []
        if url:
            try:
                pkg = _clean(_from_url(url))
                came = "url" if pkg else None
            except (httpx.HTTPError, ValueError) as exc:
                errors.append(f"Newsdesk at {url} did not answer ({type(exc).__name__})")
        if pkg is None:
            try:
                pkg = _clean(_from_file(base))
                came = "file" if pkg else None
            except (OSError, ValueError) as exc:
                errors.append(f"Newsdesk's summary file could not be read ({exc})")
        if pkg is None and not base.is_dir():
            errors.append("Newsdesk is not running here and no Newsdesk folder was found")
        elif pkg is None and len(errors) <= 1:
            errors.append("Newsdesk has not written a summary yet")
        _cache.update(at=time.monotonic(), key=key, pkg=pkg, **{"from": came},
                      error=None if pkg else "; ".join(errors))
        return dict(_cache, folder=str(base), url=url)


def _story(pkg: dict, sid) -> dict | None:
    st = pkg["stories"].get(str(sid))
    return st if isinstance(st, dict) else None


def _link(pkg: dict, st: dict, url: str) -> str | None:
    """The story's page in Newsdesk, at the address set here (the package's own may be 127.0.0.1)."""
    return fix_link(st.get("link"), str(pkg.get("api") or ""), url)


def fix_link(link, own: str, url: str) -> str | None:
    """A Newsdesk link moved to the address set here."""
    if not isinstance(link, str):
        return None
    if url and own and link.startswith(own):
        link = url.rstrip("/") + link[len(own):]
    return link if link.startswith(("http://", "https://")) else None


FIELDS = ("id", "title", "started_at", "first_seen", "last_seen", "articles", "outlets", "languages", "score",
          "leaning", "themes", "countries", "entities", "market_moving", "outlet_names")


def story_out(pkg: dict, st: dict, url: str) -> dict:
    d = {k: st.get(k) for k in FIELDS}
    d["link"] = _link(pkg, st, url)
    return d


def top(settings: dict, limit: int = 10) -> dict:
    got = summary(settings)
    pkg = got["pkg"]
    out = {"ok": pkg is not None, "error": got["error"], "made_at": pkg.get("made_at") if pkg else None,
           "from": got["from"], "home": _home(pkg, got["url"]), "stories": []}
    if pkg:
        for sid in pkg.get("top_stories") or []:
            st = _story(pkg, sid)
            if st:
                out["stories"].append(story_out(pkg, st, got["url"]))
            if len(out["stories"]) >= limit:
                break
    return out


def about(settings: dict, entity_id: str, limit: int = 10) -> dict:
    """Stories naming a country (ISO3), or a group/company Newsdesk tags with this id."""
    got = summary(settings)
    pkg = got["pkg"]
    out = {"ok": pkg is not None, "error": got["error"], "made_at": pkg.get("made_at") if pkg else None,
           "entity": entity_id, "home": _home(pkg, got["url"]), "stories": []}
    if pkg:
        ids = (pkg.get("countries") or {}).get(entity_id)
        if ids is None:
            ents = pkg.get("entities") or {}
            ids = ents.get(entity_id) or ents.get(f"group:{entity_id}") or []
        for sid in ids:
            st = _story(pkg, sid)
            if st:
                out["stories"].append(story_out(pkg, st, got["url"]))
            if len(out["stories"]) >= limit:
                break
    return out


EVENT_FIELDS = ("what", "place", "day", "kind", "countries", "reports")


def map_stories(settings: dict, locate, min_outlets: int = 2) -> dict:
    """Every story in the summary that names a country, each with where to draw it (the main map's Newsdesk layer).

    locate(story) -> {"name", "lat", "lon", "how"} or None; "how" says whether it is a town its events name
    or the country's middle. Stories come most important first; each country's own list is in `countries`."""
    got = summary(settings)
    pkg = got["pkg"]
    out = {"ok": pkg is not None, "error": got["error"], "made_at": pkg.get("made_at") if pkg else None,
           "home": _home(pkg, got["url"]), "stories": [], "countries": {}}
    if not pkg:
        return out
    order = [str(i) for i in pkg.get("top_stories") or []] + list(pkg["stories"])
    seen: set[str] = set()
    for sid in order:
        st = _story(pkg, sid)
        if sid in seen or not st or not st.get("countries") or (st.get("outlets") or 0) < min_outlets:
            continue
        seen.add(sid)
        d = story_out(pkg, st, got["url"])
        d["events"] = [{k: e.get(k) for k in EVENT_FIELDS} for e in (st.get("events") or []) if isinstance(e, dict)][:3]
        d["at"] = locate(d)
        out["stories"].append(d)
    out["stories"].sort(key=lambda d: -(d.get("score") or 0))
    for c, ids in (pkg.get("countries") or {}).items():
        out["countries"][c] = [str(i) for i in ids if str(i) in seen]
    return out


def _home(pkg: dict | None, url: str) -> str | None:
    if url.startswith(("http://", "https://")):
        return url.rstrip("/")
    return pkg.get("api") if pkg else None


# ----------------------------------------------------------------------------- names for Newsdesk
def names_list(groups: list[tuple]) -> dict:
    """worldmodel's groups as Newsdesk name entries: [(entity_id, name, short_name, synonyms)]."""
    ents = []
    for eid, name, short, syn in groups:
        names = {str(x).strip() for x in [short, *(str(syn or "").split("|"))] if x and str(x).strip()}
        names.discard(str(name))
        names = {n for n in names if len(n) >= 2}
        ents.append({"id": f"group:{eid}", "kind": "group", "name": str(name), "worldmodel_id": eid,
                     "names": {"*": sorted(names)} if names else {}})
    return {"from": "worldmodel", "entities": sorted(ents, key=lambda e: e["id"])}


def write_names(settings: dict, groups: list[tuple], root: Path | None = None) -> str:
    """Write var/in/names.json in Newsdesk's folder when it changed. Returns what happened."""
    base = folder(settings, root)
    if not (base / "var").is_dir():
        return "no Newsdesk folder"
    p = base / "var" / "in" / "names.json"
    text = json.dumps(names_list(groups), ensure_ascii=False, indent=1)
    try:
        if p.is_file() and p.read_text(encoding="utf-8") == text:
            return "unchanged"
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.spare(p)
        tmp.write_text(text, encoding="utf-8")
        local.swap(tmp, p)
        return "written"
    except OSError as exc:
        log.warning("Newsdesk names not written: %s", exc)
        return f"not written ({exc})"


# ----------------------------------------------------------------------------- the weekly report (Week digest)
def short_week(body: dict | None, own: str, url: str) -> dict | None:
    """Newsdesk's weekly report cut to what the Week digest shows (the same fields as its summary's `week`)."""
    if not isinstance(body, dict) or not body.get("week"):
        return None
    base = url.rstrip("/") if url.startswith(("http://", "https://")) else own.rstrip("/")

    def link(x: dict, path: str) -> str | None:
        return fix_link(x.get("link"), own, url) or (f"{base}{path}" if base else None)

    ai = body.get("ai") if isinstance(body.get("ai"), dict) else None
    return {"week": body["week"], "from": body.get("from"), "to": body.get("to"), "made_at": body.get("made_at"),
            "totals": body.get("totals") or {},
            "top": [{"id": t.get("id"), "title": t.get("title"), "outlets": t.get("outlets"), "countries": t.get("countries") or [],
                     "link": link(t, f"/story/{t.get('id')}")} for t in (body.get("top") or [])[:8] if isinstance(t, dict)],
            "rising": [{"id": r.get("id"), "title": r.get("title"), "this_week": r.get("this_week"), "last_week": r.get("last_week"),
                        "link": f"{base}/storyline/{r.get('id')}" if base else None} for r in (body.get("rising") or [])[:5] if isinstance(r, dict)],
            "quiet": [{"id": r.get("id"), "title": r.get("title"), "link": f"{base}/storyline/{r.get('id')}" if base else None}
                      for r in (body.get("quiet") or [])[:5] if isinstance(r, dict)],
            "found": [{"kind": str(k.get("kind") or ""), "name": str(k.get("name") or ""), "count": k.get("count"),
                       "lines": [str(x) for x in (k.get("lines") or [])[:3]]}
                      for k in (body.get("found") or [] if isinstance(body.get("found"), list)
                                else (body.get("found") or {}).get("kinds") or []) if isinstance(k, dict)],
            "ai": {"overview": ai.get("overview"), "points": ai.get("points") or [], "model": ai.get("model")} if ai else None,
            "link": link(body, f"/week/{body['week']}")}


def week(settings: dict, wid: str | None = None) -> dict | None:
    """Newsdesk's report for a week (2026-W51): the summary's when it is that week, else asked of Newsdesk's
    /api/week. None when Newsdesk has none for it (or is off, or not running for a past week)."""
    if not settings.get("newsdesk_on", True) or not settings.get("newsdesk_week", True):
        return None
    got = summary(settings)
    pkg = got["pkg"] or {}
    own, url = str(pkg.get("api") or ""), got["url"]
    have = pkg.get("week") if isinstance(pkg.get("week"), dict) else None
    if have and (wid is None or have.get("week") == wid):
        return short_week(have, own, url)
    if not wid or not url:
        return None
    try:
        r = httpx.get(url.rstrip("/") + "/api/week", params={"week": wid}, timeout=TIMEOUT * 2)
        if r.status_code != 200:
            return None
        body = r.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(body, dict) or body.get("week") != wid:
        return None
    return short_week(body, own or url, url)


# ----------------------------------------------------------------------------- war updates (Wars, Fighting layer)
UPDATE_KINDS = ("escalation", "calming", "development")
UPDATE_FIELDS = ("id", "at", "channel", "text", "original", "language", "countries", "kind", "url")


def war_updates(settings: dict, countries: list[str] | None = None, limit: int = 100) -> dict:
    """The summary's war updates (Telegram posts of the last 24 hours, unchecked), newest first, optionally only
    those naming one of the countries."""
    out = {"ok": False, "off": False, "error": None, "made_at": None, "home": None, "updates": []}
    if not settings.get("newsdesk_on", True) or not settings.get("newsdesk_war_updates", True):
        return {**out, "off": True, "error": "Newsdesk war updates are off (Settings > Briefing)."}
    got = summary(settings)
    pkg = got["pkg"]
    out.update(ok=pkg is not None, error=got["error"], made_at=pkg.get("made_at") if pkg else None, home=_home(pkg, got["url"]))
    if not pkg:
        return out
    want = {c.upper() for c in countries} if countries else None
    for u in pkg.get("war_updates") or []:
        if not isinstance(u, dict) or u.get("kind") not in UPDATE_KINDS:
            continue
        cs = [str(c) for c in u.get("countries") or []]
        if want is not None and not want.intersection(cs):
            continue
        d = {k: u.get(k) for k in UPDATE_FIELDS}
        d["countries"] = cs
        if not str(d.get("url") or "").startswith(("http://", "https://")):
            d["url"] = None
        out["updates"].append(d)
        if len(out["updates"]) >= limit:
            break
    return out


# ----------------------------------------------------------------------------- Worth a look, Coming up, alerts
HIGHLIGHT_KINDS = ("signs", "blind", "campaign", "link", "under", "first")
UPCOMING_KINDS = ("scheduled", "deadline", "expiry", "threat", "prediction")
ALERT_KINDS = ("jump", "worse", "due")


def _iso3s(v) -> list[str]:
    return [str(c) for c in (v or []) if isinstance(c, str) and len(c) == 3] if isinstance(v, list) else []


def alert_words(what: str) -> str:
    """Newsdesk's words for a jump, as plain counts: "jumped to 110.0x its usual day (110 articles in 24 h)" ->
    "110 articles in 24 hours, against 1 or none on a usual day"."""
    m = re.fullmatch(r"jumped to ([\d.]+)x its usual day \((\d+) articles in 24 h\)", what)
    if not m or not float(m[1]):
        return what.replace(" -> ", " to ")
    usual = round(int(m[2]) / float(m[1]))
    return f"{int(m[2]):,} articles in 24 hours, against {usual if usual > 1 else '1 or none'} on a usual day"


def highlights(settings: dict, country: str | None = None) -> dict:
    """Newsdesk's Worth a look (its analysis pages' best finds of the last day or three) and the news share against
    the harm share for every country it has figures for. With a country: only the finds naming it."""
    out = {"ok": False, "off": False, "error": None, "made_at": None, "home": None, "from": None, "to": None,
           "items": [], "under_covered": []}
    if not settings.get("newsdesk_on", True) or not settings.get("newsdesk_highlights", True):
        return {**out, "off": True, "error": "Newsdesk's Worth a look is off (Settings > Briefing)."}
    got = summary(settings)
    pkg = got["pkg"]
    out.update(ok=pkg is not None, error=got["error"], made_at=pkg.get("made_at") if pkg else None, home=_home(pkg, got["url"]))
    h = (pkg or {}).get("highlights")
    if not isinstance(h, dict):
        if pkg is not None:
            out["error"] = "This Newsdesk does not send Worth a look yet (run its update.bat)"
        return out
    own, url = str(pkg.get("api") or ""), got["url"]
    out.update({"from": h.get("from"), "to": h.get("to")})
    want = country.upper() if country else None
    for it in h.get("items") or []:
        if not isinstance(it, dict) or it.get("kind") not in HIGHLIGHT_KINDS:
            continue
        cs = _iso3s(it.get("countries"))
        if want and want not in cs:
            continue
        out["items"].append({"kind": it["kind"], "name": str(it.get("name") or it["kind"]), "what": str(it.get("what") or ""),
                             "link": fix_link(it.get("link"), own, url), "countries": cs})
    for r in h.get("under_covered") or []:
        if isinstance(r, dict) and isinstance(r.get("country"), str) and isinstance(r.get("ratio"), (int, float)):
            out["under_covered"].append({"country": r["country"], "ratio": float(r["ratio"]),
                                         "harm": r.get("harm"), "news": r.get("news")})
    return out


def coming_up(settings: dict, country: str | None = None, limit: int = 100) -> dict:
    """What the news says is coming (dates, deadlines, expiries, threats, predictions in the next 30 days) and alerts on
    Newsdesk's watched storylines (last 3 days). With a country: only items whose story names it (alerts have no country)."""
    out = {"ok": False, "off": False, "error": None, "made_at": None, "home": None, "items": [], "alerts": []}
    if not settings.get("newsdesk_on", True) or not settings.get("newsdesk_upcoming", True):
        return {**out, "off": True, "error": "Newsdesk's Coming up is off (Settings > Briefing)."}
    got = summary(settings)
    pkg = got["pkg"]
    out.update(ok=pkg is not None, error=got["error"], made_at=pkg.get("made_at") if pkg else None, home=_home(pkg, got["url"]))
    if not pkg:
        return out
    own, url = str(pkg.get("api") or ""), got["url"]
    want = country.upper() if country else None
    for u in pkg.get("upcoming") or []:
        if not isinstance(u, dict) or u.get("kind") not in UPCOMING_KINDS or not isinstance(u.get("day"), str):
            continue
        cs = _iso3s(u.get("countries"))
        if want and want not in cs:
            continue
        out["items"].append({"day": u["day"][:10], "day_to": str(u.get("day_to") or u["day"])[:10], "what": str(u.get("what") or ""),
                             "kind": u["kind"], "approx": bool(u.get("approx")), "by": u.get("by"),
                             "outlets": u.get("outlets") if isinstance(u.get("outlets"), int) else None,
                             "countries": cs, "link": fix_link(u.get("link"), own, url)})
        if len(out["items"]) >= limit:
            break
    if not want:
        for a in pkg.get("alerts") or []:
            if isinstance(a, dict) and a.get("kind") in ALERT_KINDS:
                out["alerts"].append({"kind": a["kind"], "title": str(a.get("title") or ""), "what": alert_words(str(a.get("what") or "")),
                                      "at": a.get("at"), "link": fix_link(a.get("link"), own, url)})
    return out


def people(settings: dict, country: str) -> dict:
    """The people and organisations of a country most named in Newsdesk's last 7 days, matched on Wikidata there."""
    out = {"ok": False, "off": False, "error": None, "home": None, "people": []}
    if not settings.get("newsdesk_on", True):
        return {**out, "off": True, "error": "The Newsdesk link is off (Settings > Briefing)."}
    got = summary(settings)
    pkg = got["pkg"]
    out.update(ok=pkg is not None, error=got["error"], home=_home(pkg, got["url"]))
    rows = ((pkg or {}).get("people") or {}).get(country.upper()) if isinstance((pkg or {}).get("people"), dict) else None
    own, url = str((pkg or {}).get("api") or ""), got["url"]
    for p in rows or []:
        if isinstance(p, dict) and isinstance(p.get("name"), str):
            out["people"].append({"id": str(p.get("id") or ""), "kind": str(p.get("kind") or "person"), "name": p["name"],
                                  "who": p.get("who") if isinstance(p.get("who"), str) else None,
                                  "articles": p.get("articles") if isinstance(p.get("articles"), int) else None,
                                  "link": fix_link(p.get("link"), own, url)})
    return out


# ----------------------------------------------------------------------------- storyline forecasts (Predictions)
FORECAST_KINDS = ("escalate", "calm", "end")
HORIZONS = (30, 90)
SETTLED_EVERY = 6 * 3600   # seconds between asks for the scored forecasts
SETTLED_YEARS = 3          # scored forecasts this far back are kept
_tried: dict = {"at": None}


def forecasts_file(root: Path | None = None) -> Path:
    return (root or local.home()) / "forecasts" / "newsdesk.json"


def forecast_set(root: Path | None = None) -> dict:
    """What is kept: {"open": [newest set per storyline], "settled": [...], "backtest": {kind_h: {cases, skill}},
    "method"}."""
    try:
        d = json.loads(forecasts_file(root).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _open_rows(pkg: dict, url: str) -> list[dict]:
    own = str(pkg.get("api") or "")
    out = []
    for f in (pkg.get("forecasts") or {}).values():
        if not isinstance(f, dict) or not isinstance(f.get("chances"), dict):
            continue
        out.append({"storyline": f.get("id"), "title": f.get("title"), "countries": [str(c) for c in f.get("countries") or []],
                    "made_at": f.get("made_at"), "as_of": f.get("as_of"), "cell": f.get("cell"), "method": f.get("method"),
                    "link": fix_link(f.get("link"), own, url), "chances": {
                        k: {"chance": v.get("chance"), "base": v.get("base"), "cases": v.get("cases")}
                        for k, v in f["chances"].items() if isinstance(v, dict) and isinstance(v.get("chance"), (int, float))}})
    out.sort(key=lambda r: (str(r["storyline"]), str(r["made_at"])))
    return out


def sync_forecasts(settings: dict, root: Path | None = None, now: float | None = None) -> str:
    """Keep Newsdesk's newest chances (from its summary) and, every few hours when Newsdesk answers, every scored
    forecast and its back-test. The file is written only when something changed, so the Predictions list is
    worked out again only then. Returns what happened."""
    if not settings.get("newsdesk_on", True) or not settings.get("newsdesk_forecasts", True):
        return "off"
    got = summary(settings, root)
    pkg = got["pkg"]
    have = forecast_set(root)
    new = dict(have)
    if pkg is not None and "forecasts" in pkg:
        new["open"] = _open_rows(pkg, got["url"])
    url = got["url"]
    now = time.monotonic() if now is None else now
    if url and (_tried["at"] is None or now - _tried["at"] > SETTLED_EVERY):
        _tried["at"] = now
        since = (datetime.now(timezone.utc) - timedelta(days=365 * SETTLED_YEARS)).date().isoformat()
        try:
            r = httpx.get(url.rstrip("/") + "/api/forecasts/settled", params={"since": since, "limit": 10000}, timeout=TIMEOUT * 3)
            if r.status_code == 200 and isinstance(r.json(), list):
                new["settled"] = [x for x in r.json() if isinstance(x, dict) and x.get("outcome") in (0, 1)]
            b = httpx.get(url.rstrip("/") + "/api/forecasts", timeout=TIMEOUT * 3)
            if b.status_code == 200 and isinstance(b.json(), dict):
                body = b.json()
                res = (body.get("backtest") or {}).get("results") or {}
                new["backtest"] = {k: {"cases": v.get("cases"), "skill": v.get("skill")} for k, v in res.items() if isinstance(v, dict)}
                new["method"] = body.get("method")
        except (httpx.HTTPError, ValueError) as exc:
            log.info("Newsdesk forecasts not read: %s", exc)
    if new == have:
        return "unchanged"
    p = forecasts_file(root)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.spare(p)
        tmp.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
        local.swap(tmp, p)
        return "written"
    except OSError as exc:
        log.warning("Newsdesk forecasts not kept: %s", exc)
        return f"not kept ({exc})"
