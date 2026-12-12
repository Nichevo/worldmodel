"""A monthly check of the research library's links (Settings > Research links > Check study links monthly).

For studies with a DOI it asks OpenAlex (free, no key, api.openalex.org) in batches of 50, which gives how often each is
cited and a newer free copy where one has appeared. Studies without a DOI get one plain request to their link, to spot a
link that has died. About 20 requests a month, one second apart; it stops at the first refusal. Kept in the user folder
as research_check.json; the library page shows it, and the typed-in links in the contract are never changed.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from worldmodel_contract import local
from worldmodel_contract import research as R

OPENALEX = "https://api.openalex.org/works"
USER_AGENT = "worldmodel/0.1 (personal local tool; https://github.com/Nichevo/worldmodel) httpx"
EVERY = timedelta(days=30)
RETRY = timedelta(days=1)
PAUSE = 1.0
BATCH = 50


def path() -> Path:
    return local.user_dir() / "research_check.json"


def kept() -> dict | None:
    try:
        return json.loads(path().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _save(d: dict) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def due(now: datetime | None = None) -> bool:
    """A month since the last full check, and a day since the last try (a failed try is retried the next day)."""
    k = kept()
    now = now or datetime.now(timezone.utc)
    try:
        if k and k.get("tried") and now - datetime.fromisoformat(k["tried"]) < RETRY:
            return False
        return not (k and k.get("checked")) or now - datetime.fromisoformat(k["checked"]) >= EVERY
    except ValueError:
        return True


def read_openalex(found: list[dict], by_doi: dict[str, str], today: str) -> dict[str, dict]:
    """OpenAlex works -> {study id: {cited_by, oa_url, checked}}, matched on the DOI (case does not matter)."""
    out = {}
    for w in found:
        doi = str(w.get("doi") or "").lower().removeprefix("https://doi.org/")
        sid = by_doi.get(doi)
        if not sid:
            continue
        loc = w.get("best_oa_location") or {}
        oa = loc.get("landing_page_url") or (w.get("open_access") or {}).get("oa_url")
        out[sid] = {"cited_by": w.get("cited_by_count"), "oa_url": oa, "checked": today, "broken": False}
    return out


def run(get: Callable[[str, dict], httpx.Response] | None = None, pause: float = PAUSE) -> dict:
    st = R.studies()
    today = datetime.now(timezone.utc).date().isoformat()
    by_doi = {str(s["doi"]).lower(): sid for sid, s in st.items() if s.get("doi")}
    old = (kept() or {}).get("works") or {}
    works: dict[str, dict] = {}
    note = None
    client = None
    if get is None:
        client = httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT})

        def get(url: str, params: dict) -> httpx.Response:  # noqa: F811 - the real fetcher when none is given
            return client.get(url, params=params)
    try:
        dois = list(by_doi)
        for i in range(0, len(dois), BATCH):
            part = dois[i:i + BATCH]
            r = get(OPENALEX, {"filter": "doi:" + "|".join(part), "per_page": str(BATCH),
                               "select": "doi,cited_by_count,best_oa_location,open_access"})
            if r.status_code != 200:
                note = f"OpenAlex answered {r.status_code}; trying again tomorrow."
                break
            works.update(read_openalex(r.json().get("results") or [], by_doi, today))
            time.sleep(pause)
        if note is None:
            for sid, s in st.items():
                if s.get("doi"):
                    continue
                try:
                    r = get(s["url"], {})
                    works[sid] = {"checked": today, "broken": r.status_code in (404, 410), "status": r.status_code}
                except httpx.HTTPError as exc:
                    works[sid] = {"checked": today, "broken": False, "error": type(exc).__name__}
                time.sleep(pause)
    except httpx.HTTPError as exc:
        note = f"Could not reach OpenAlex ({type(exc).__name__}); trying again tomorrow."
    finally:
        if client is not None:
            client.close()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    before = kept() or {}
    out = {"checked": before.get("checked") if note else now, "tried": now, "works": {**old, **works}, "note": note,
           "asked": len(works)}
    _save(out)
    return out


_lock = threading.Lock()
_thread: threading.Thread | None = None


def start_if_due(on: bool) -> None:
    """Start the month's check in the background, when switched on and a month has passed."""
    global _thread
    if not on or not due():
        return
    with _lock:
        if _thread and _thread.is_alive():
            return
        _thread = threading.Thread(target=run, daemon=True, name="research-check")
        _thread.start()
