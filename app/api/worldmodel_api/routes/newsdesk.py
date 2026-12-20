"""The Newsdesk link: top stories for the Briefing, stories naming a country, and the link's state."""

from __future__ import annotations

from fastapi import Query

from worldmodel_api import newsdesk, userdata
from worldmodel_api.core import _build_id, api, cursor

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


@api.get("/newsdesk/status")
def newsdesk_status():
    """Where the link reads from, when the summary was made, and whether worldmodel's names were sent."""
    s = userdata.settings()
    got = newsdesk.summary(s, force=True)
    pkg = got["pkg"] or {}
    return {"on": bool(s.get("newsdesk_on", True)), "url": got["url"], "folder": got["folder"], "from": got["from"],
            "error": got["error"], "made_at": pkg.get("made_at"), "version": pkg.get("newsdesk_version"),
            "stories": len(pkg.get("stories") or {}), "names": _send_names(s) if got["pkg"] else None}
