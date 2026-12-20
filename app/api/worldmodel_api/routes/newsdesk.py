"""The Newsdesk link: top stories for the Briefing, stories naming a country, and the link's state."""

from __future__ import annotations

from fastapi import Query

import re

from worldmodel_api import newsdesk, userdata
from worldmodel_api.briefing import place_in
from worldmodel_api.core import _build_id, _has_cities, api, cursor, rows

GROUP_TYPES = ("bloc", "alliance", "group")
_names: dict = {"key": None, "result": None}


def _send_names(s: dict) -> str | None:
    """worldmodel's groups to Newsdesk's names file, once per build and Newsdesk folder."""
    key = (_build_id(), str(newsdesk.folder(s)))
    if _names["key"] == key:
        return _names["result"]
    try:
        groups = cursor().execute(
            f"SELECT entity_id, name, short_name, coalesce(synonyms, '') FROM entities "
            f"WHERE type IN ({', '.join('?' * len(GROUP_TYPES))}) AND valid_to IS NULL ORDER BY entity_id",
            list(GROUP_TYPES)).fetchall()
    except Exception:  # no build yet
        return None
    _names.update(key=key, result=newsdesk.write_names(s, groups))
    return _names["result"]


def _off() -> dict:
    return {"ok": False, "off": True, "error": "The Newsdesk link is off (Settings > Briefing).", "stories": []}


@api.get("/newsdesk/top")
def newsdesk_top(limit: int = Query(8, ge=1, le=30)):
    """Newsdesk's most important stories of the last three days (Briefing: Top stories)."""
    s = userdata.settings()
    if not s.get("newsdesk_on", True):
        return _off()
    got = newsdesk.top(s, limit)
    if got["ok"]:
        _send_names(s)
    return got


@api.get("/newsdesk/about/{entity_id}")
def newsdesk_about(entity_id: str, limit: int = Query(8, ge=1, le=20)):
    """Newsdesk stories naming a country (ISO3) or group in the last three days (country page: In the news)."""
    s = userdata.settings()
    if not s.get("newsdesk_on", True):
        return {**_off(), "entity": entity_id}
    return newsdesk.about(s, entity_id[:40], limit)


def _towns(countries: list[str]) -> dict[str, list[tuple[str, str, float, float, float]]]:
    """Towns of 1,000 people or more in these countries, biggest first: (name, ascii name, lat, lon, people)."""
    if not countries or not _has_cities():
        return {}
    out: dict[str, list[tuple]] = {}
    for r in rows("""SELECT country_id, name, coalesce(ascii_name, name) AS ascii, lat, lon, coalesce(population, 0) AS pop
            FROM cities WHERE population >= 1000 AND country_id IN (SELECT unnest(?)) ORDER BY population DESC""",
                  [sorted(set(countries))]):
        out.setdefault(r["country_id"], []).append((r["name"], r["ascii"], r["lat"], r["lon"], r["pop"]))
    return out


def _clean_place(p: str) -> list[str]:
    """'Kharkiv, Ukraine' -> ['kharkiv', 'kharkiv, ukraine']; 'near Gaza City' -> ['gaza city', ...]."""
    low = re.sub(r"^(near|in|outside|around|the city of|the town of|central|northern|southern|eastern|western)\s+", "",
                 (p or "").strip().lower())
    parts = [x.strip() for x in re.split(r"[,;/(]", low) if x.strip()]
    return list(dict.fromkeys([*parts[:2], low]))


def locator(stories: list[dict]):
    """A locate(story) for newsdesk.map_stories: a town an event names (in the event's or story's countries), else a
    big city named in what happened or the headline, else the story's first country (drawn at its middle by the map)."""
    want = {c for st in stories for c in (st.get("countries") or [])}
    want |= {c for st in stories for e in (st.get("events") or []) for c in (e.get("countries") or [])}
    towns = _towns(sorted(c for c in want if isinstance(c, str) and len(c) == 3))
    exact: dict[tuple[str, str], tuple] = {}
    for c, ts in towns.items():
        for t in ts:                                   # biggest first: the first of a name wins
            for n in {t[0].lower(), str(t[1]).lower()}:
                exact.setdefault((c, n), t)
    big = {c: [(t[0], t[2], t[3]) for t in ts if t[4] >= 100000] for c, ts in towns.items()}

    def locate(st: dict) -> dict | None:
        cs = list(st.get("countries") or [])
        for e in st.get("events") or []:
            ecs = [c for c in (e.get("countries") or []) if c] + cs
            for name in _clean_place(e.get("place") or ""):
                for c in ecs:
                    t = exact.get((c, name))
                    if t:
                        return {"name": t[0], "lat": t[2], "lon": t[3], "how": "town", "country": c, "said": e.get("place")}
        text = " ".join([*(f"{e.get('place') or ''} {e.get('what') or ''}" for e in st.get("events") or []), st.get("title") or ""])
        for c in cs:
            hit = place_in(text, big.get(c, []))
            if hit:
                return {**hit, "how": "city", "country": c, "said": hit["name"]}
        return {"name": None, "lat": None, "lon": None, "how": "country", "country": cs[0] if cs else None, "said": None}

    return locate


_map: dict = {"key": None, "out": None}


@api.get("/newsdesk/map")
def newsdesk_map():
    """Newsdesk's stories of the last three days for the main map's Newsdesk layer, each placed on a town its events
    name, else a big city named in it, else its country. Kept until Newsdesk writes a new summary."""
    s = userdata.settings()
    if not s.get("newsdesk_on", True):
        return {**_off(), "countries": {}}
    got = newsdesk.summary(s)
    pkg = got["pkg"]
    key = (pkg.get("made_at") if pkg else None, got["url"], _build_id())
    if pkg and _map["key"] == key:
        return _map["out"]
    stories = list((pkg or {}).get("stories", {}).values())
    try:
        locate = locator([x for x in stories if isinstance(x, dict)])
    except Exception:  # no build yet: every story at its country
        locate = lambda st: {"name": None, "lat": None, "lon": None, "how": "country",  # noqa: E731
                             "country": (st.get("countries") or [None])[0], "said": None}
    out = newsdesk.map_stories(s, locate)
    if pkg:
        _map.update(key=key, out=out)
    return out


@api.get("/newsdesk/status")
def newsdesk_status():
    """Where the link reads from, when the summary was made, and whether worldmodel's names were sent."""
    s = userdata.settings()
    got = newsdesk.summary(s, force=True)
    pkg = got["pkg"] or {}
    return {"on": bool(s.get("newsdesk_on", True)), "url": got["url"], "folder": got["folder"], "from": got["from"],
            "error": got["error"], "made_at": pkg.get("made_at"), "version": pkg.get("newsdesk_version"),
            "stories": len(pkg.get("stories") or {}), "names": _send_names(s) if got["pkg"] else None}
