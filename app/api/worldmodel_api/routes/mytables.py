"""Your tables: Web sources > Add a page. Paste a page's address (or drop the page saved from
your browser), see the tables on it, pick the country, year and figure columns, check a
preview, then keep it as your own source. The data side reads it again on its schedule
(connector my_tables, politely, one page each) and its figures become indicator my_<id>.

The app reads one page when you ask (Find tables), with an honest User-Agent; it keeps that
page a day under warehouse/_my_tables for the preview and copies it to
var/manual/my_tables/<id>.html when you add the table, so the first load needs no second visit."""

from __future__ import annotations

import hashlib
import json
import re
import time
from urllib.parse import urlparse

import httpx
from fastapi import Body, HTTPException, Query, Request

from worldmodel_contract import catalogue
from worldmodel_contract import mytables as mt
from worldmodel_api import upkeep as upkeep_jobs
from worldmodel_api.core import api, rows
from worldmodel_api.wiki import USER_AGENT

PAGE_LIMIT = 20 * 1024 * 1024
KEEP_SECONDS = 86400
EVERY = (1, 7, 30, 91, 365)


def _key(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:16]


def _tidy_cache() -> None:
    folder = mt.cache_dir()
    if not folder.is_dir():
        return
    for p in folder.iterdir():
        try:
            if time.time() - p.stat().st_mtime > KEEP_SECONDS:
                p.unlink()
        except OSError:
            pass


def _keep(page: str, url: str) -> str:
    """Keep a page for the preview; its key."""
    _tidy_cache()
    folder = mt.cache_dir()
    folder.mkdir(parents=True, exist_ok=True)
    key = _key(url + "\n" + page)
    (folder / f"{key}.html").write_text(page, encoding="utf-8")
    (folder / f"{key}.json").write_text(json.dumps({"url": url}), encoding="utf-8")
    return key


def _cached(key: str) -> tuple[str, str]:
    if not re.fullmatch(r"[0-9a-f]{16}", key or ""):
        raise HTTPException(422, "page_key is missing")
    folder = mt.cache_dir()
    try:
        page = (folder / f"{key}.html").read_text(encoding="utf-8")
        url = json.loads((folder / f"{key}.json").read_text(encoding="utf-8")).get("url") or ""
    except (OSError, ValueError):
        raise HTTPException(410, "That page is no longer kept; choose Find tables again.")
    return page, url


def _title(page: str) -> str:
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", page)
    return re.sub(r"\s+", " ", m.group(1)).strip()[:200] if m else ""


def _found(page: str, url: str) -> dict:
    ts = mt.tables(page)
    out = {"page_key": _keep(page, url), "url": url, "title": _title(page), "tables": [mt.describe(t) for t in ts]}
    if not ts:
        out["note"] = ("No tables on this page. If the site builds its table in your browser, save the page "
                       "from your browser once it shows (Save page as, Web page complete) and drop it here.")
    return out


@api.post("/my-tables/find")
def my_tables_find(change: dict = Body(...)):
    """Read one page now ({"url"}) and list the tables on it, each with a guess at its columns."""
    url = str(change.get("url") or "").strip()
    if not re.match(r"(?i)^https?://", url):
        url = "https://" + url if url and "." in url and " " not in url else ""
    if not url or not urlparse(url).netloc:
        raise HTTPException(422, "Paste a page address, like https://en.wikipedia.org/wiki/...")
    try:
        with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT,
                                                                       "Accept": "text/html,*/*;q=0.5"}) as c:
            r = c.get(url)
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Could not reach the page ({type(exc).__name__}). Save it from your browser and drop it here instead.")
    if r.status_code in (401, 403, 429) or (r.status_code == 202 and not r.content):
        raise HTTPException(502, f"The site turned the app away (HTTP {r.status_code}). Open the page in your browser, "
                                 "save it (Save page as) and drop the file here; the app can still read it on its "
                                 "schedule if the site allows, or you save it again when it is due.")
    if r.status_code >= 400:
        raise HTTPException(502, f"The site answered HTTP {r.status_code}; check the address.")
    if len(r.content) > PAGE_LIMIT:
        raise HTTPException(413, "That page is too large to read here.")
    kind = r.headers.get("content-type", "")
    if kind and "html" not in kind and "text" not in kind:
        raise HTTPException(422, f"That address gives a file ({kind.split(';')[0]}), not a web page; "
                                 "load files with Data status or load.bat instead.")
    return _found(r.text, str(r.url))


@api.post("/my-tables/find-file")
async def my_tables_find_file(request: Request, name: str = Query("page.html", max_length=200),
                              url: str = Query("", max_length=2000)):
    """A page you saved from your browser (the request body): list its tables. Give the page's
    address too (url) so the app can read it again on its schedule."""
    body = await request.body()
    if not body:
        raise HTTPException(422, "The file is empty.")
    if len(body) > PAGE_LIMIT:
        raise HTTPException(413, "That file is too large to read here.")
    if not re.search(r"\.(html?|xhtml|mhtml?)$", name, re.I):
        raise HTTPException(422, "Drop a saved web page (.html or .htm).")
    page = body.decode("utf-8", errors="replace")
    if not url:  # browsers write the address into saved pages
        m = re.search(r"<!-- saved from url=\(\d+\)(\S+?) -->", page) or \
            re.search(r'<link[^>]+rel="canonical"[^>]+href="([^"]+)"', page) or \
            re.search(r'<meta[^>]+property="og:url"[^>]+content="([^"]+)"', page)
        url = m.group(1) if m else ""
    return _found(page, url)


def _entity_names() -> dict[str, str]:
    return {e.entity_id: e.short_name or e.name for e in catalogue.entities().values()}


def _spec(raw: dict) -> dict:
    spec = {k: raw.get(k) for k in ("table", "headers", "country", "year_mode", "value_cols", "year_col",
                                     "value_col", "year", "scale", "names") if raw.get(k) is not None}
    if spec.get("year_mode") not in ("headings", "column", "fixed"):
        raise HTTPException(422, "year_mode is headings, column or fixed")
    names = spec.get("names") or {}
    known = catalogue.entities()
    spec["names"] = {str(k): str(v) for k, v in names.items() if v and str(v) in known}
    if not spec["names"]:
        spec.pop("names")
    return spec


@api.post("/my-tables/preview")
def my_tables_preview(change: dict = Body(...)):
    """What a choice of columns gives: {"page_key", "spec"} -> rows, names not matched, counts."""
    page, _url = _cached(str(change.get("page_key") or ""))
    spec = _spec(change.get("spec") or {})
    t = mt.find(page, spec)
    if t is None:
        raise HTTPException(404, "That table is not on the page.")
    got, missed = mt.extract(t, spec)
    names = _entity_names()
    years = sorted({y for _n, _e, y, _v in got})
    return {"count": len(got), "countries": len({e for _n, e, _y, _v in got}), "years": years, "missed": missed,
            "rows": [{"name": n, "entity_id": e, "entity": names.get(e, e), "year": y, "value": v}
                     for n, e, y, v in got[:400]]}


def _loaded() -> dict[str, dict]:
    try:
        return {r["indicator_id"]: r for r in rows(
            "SELECT indicator_id, count(*) AS n, count(DISTINCT entity_id) AS countries, min(year(period_start)) AS first, "
            "max(year(period_start)) AS last FROM observations WHERE source_id = ? GROUP BY indicator_id", [mt.SOURCE_ID])}
    except Exception:  # noqa: BLE001 - before the first build
        return {}


def _view(item: dict, loaded: dict[str, dict]) -> dict:
    saved = mt.saved_page(item["id"])
    got = loaded.get(mt.indicator_id(item["id"])) or {}
    at = saved.stat().st_mtime if saved.is_file() else None
    every = int(item.get("every_days") or 30)
    return {**{k: item.get(k) for k in ("id", "name", "unit", "url", "every_days", "domain", "decimals", "added_at", "note")},
            "indicator_id": mt.indicator_id(item["id"]), "site": urlparse(item.get("url") or "").netloc,
            "read_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at)) if at else None,
            "due": at is None or time.time() - at >= every * 86400 - 3600,
            "rows": got.get("n") or 0, "countries": got.get("countries") or 0,
            "first": got.get("first"), "last": got.get("last")}


@api.get("/my-tables")
def my_tables_list():
    """Your tables, with when each page was last read and what is loaded from it."""
    loaded = _loaded()
    return {"tables": [_view(i, loaded) for i in mt.read()], "every": list(EVERY)}


def _read_now(table_id: str, done: str = "Reading it now and adding it to your data.") -> str:
    job = upkeep_jobs.status()
    if job.get("running"):
        return f"{job.get('label')} is running; your tables are read on the next refresh, or choose Read now later."
    try:
        upkeep_jobs.start("scrape", [mt.SOURCE_ID])
    except (RuntimeError, ValueError, OSError) as exc:
        return f"Added; reading it failed to start ({exc})."
    return done


@api.post("/my-tables")
def my_tables_add(change: dict = Body(...)):
    """Keep a table as your own source: {"page_key", "spec", "name", "unit", "every_days", "domain",
    "decimals", "url"}. The page you looked at is kept as its first copy, then it is loaded."""
    page, url = _cached(str(change.get("page_key") or ""))
    url = str(change.get("url") or url or "").strip()
    name = re.sub(r"\s+", " ", str(change.get("name") or "")).strip()[:80]
    if not name:
        raise HTTPException(422, "Give the figure a name.")
    spec = _spec(change.get("spec") or {})
    t = mt.find(page, spec)
    if t is None:
        raise HTTPException(404, "That table is not on the page.")
    got, _missed = mt.extract(t, spec)
    if not got:
        raise HTTPException(422, "Those columns give no figures for any country; pick other columns.")
    items = mt.read()
    if url and any(i.get("url") == url and i.get("headers") == t.headers and i.get("value_col") == spec.get("value_col")
                   and i.get("value_cols") == spec.get("value_cols") for i in items):
        raise HTTPException(409, "You already have that table and figure.")
    every = int(change.get("every_days") or 30)
    item = {"id": mt.slug(name, {i["id"] for i in items}), "name": name,
            "unit": str(change.get("unit") or "").strip()[:40], "url": url, "every_days": max(1, min(every, 3650)),
            "domain": str(change.get("domain") or "mine").strip()[:40] or "mine",
            "decimals": max(0, min(int(change.get("decimals") if change.get("decimals") is not None else 2), 6)),
            **spec, "headers": t.headers, "added_at": mt.now()}
    if not url:
        item["note"] = "No address: save the page again by hand into var\\manual\\my_tables when you want newer figures."
    saved = mt.saved_page(item["id"])
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(page, encoding="utf-8")
    mt.write(items + [item])
    note = _read_now(item["id"])
    return {"added": _view(item, _loaded()), "note": note}


@api.patch("/my-tables/{table_id}")
def my_tables_edit(table_id: str, change: dict = Body(...)):
    """Rename, change the unit or how often it is read ({"name", "unit", "every_days"})."""
    items = mt.read()
    item = next((i for i in items if i["id"] == table_id), None)
    if not item:
        raise HTTPException(404, "No such table.")
    if change.get("name"):
        item["name"] = re.sub(r"\s+", " ", str(change["name"])).strip()[:80]
    if "unit" in change:
        item["unit"] = str(change.get("unit") or "").strip()[:40]
    if change.get("every_days"):
        item["every_days"] = max(1, min(int(change["every_days"]), 3650))
    mt.write(items)
    return my_tables_list()


@api.post("/my-tables/{table_id}/read")
def my_tables_read(table_id: str):
    """Read the page again now (also when it is not due)."""
    if not any(i["id"] == table_id for i in mt.read()):
        raise HTTPException(404, "No such table.")
    saved = mt.saved_page(table_id)
    if saved.is_file():  # make it due
        old = time.time() - 3650 * 86400
        import os
        os.utime(saved, (old, old))
    return {"note": _read_now(table_id)}


@api.delete("/my-tables/{table_id}")
def my_tables_delete(table_id: str):
    """Stop using a table: its figures go when your tables are read next (started now if nothing else
    is running); its saved page stays in var\\manual\\my_tables."""
    items = mt.read()
    left = [i for i in items if i["id"] != table_id]
    if len(left) == len(items):
        raise HTTPException(404, "No such table.")
    mt.write(left)
    return {**my_tables_list(), "note": _read_now(table_id, "Removed; taking its figures out of your data now.")}
