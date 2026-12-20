"""The link to Newsdesk, the separate news app that runs beside worldmodel on this PC.

Newsdesk collects news from many outlets and languages, groups articles into stories and scores
them. It writes a summary package (var/out/summary.json, also served at GET /summary on its own
port). worldmodel reads only that package, never Newsdesk's database:

* summary(): the package, from Newsdesk's address (a quick call), else the file in its folder,
  kept for a minute. None when Newsdesk is not installed or has written nothing yet.
* The Briefing's "Top stories" card and each country's "In the news" card use it.
* write_names(): worldmodel's groups (EU, NATO, ASEAN ...) with their short names go to
  Newsdesk's var/in/names.json, so Newsdesk can tag stories about them. Written only when
  the list changes.

Settings > Briefing: newsdesk_on, newsdesk_url, newsdesk_folder (blank: a Newsdesk folder
beside the worldmodel folder).
"""

from __future__ import annotations

import json
import logging
import threading
import time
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
    link = st.get("link")
    if not isinstance(link, str):
        return None
    own = str(pkg.get("api") or "")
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
        tmp = p.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(p)
        return "written"
    except OSError as exc:
        log.warning("Newsdesk names not written: %s", exc)
        return f"not written ({exc})"
