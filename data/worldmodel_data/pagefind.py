"""When a page a scraper reads does not look like before, look for it where pages usually go
when a site is rebuilt, before giving up:

1. frames inside the page (a table moved into an <iframe>);
2. data files the page's own scripts load (a list now built by JavaScript from a .js or .json file);
3. links whose words match what was wanted, not its address (a page moved within the site);
4. the same address with the next year or quarter in it (a yearly file renamed);
5. the site map, for a page that is gone (HTTP 404).

Each place is asked once, politely (the reader's gap between pages), at most MAX_ASKS in all,
and tested with the same pattern the scraper needs. What was found is written to
warehouse/page_finds.json for the Web sources page. Nothing is used until you choose it there
("Use this from now on" writes user/page_moves.json, which PageReader follows).
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlparse

from worldmodel_contract import webpages

log = logging.getLogger(__name__)

MAX_ASKS = 6
STOP_WORDS = {"www", "html", "htm", "php", "aspx", "the", "and", "for", "page", "index", "default", "english", "e", "en"}


def _kind(url: str) -> str:
    """What sort of file an address is: page, script, data or a document."""
    ext = Path(urlparse(url).path).suffix.lower()
    if ext in (".js",):
        return "script"
    if ext in (".json", ".csv"):
        return "data"
    if ext in (".xlsx", ".xls", ".zip", ".pdf"):
        return "file"
    return "page"


def words(text: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOP_WORDS and not w.isdigit()}


def frames(html: str, base: str) -> list[str]:
    return list(dict.fromkeys(urljoin(base, m.replace("&amp;", "&"))
                              for m in re.findall(r"""<i?frame\b[^>]*\bsrc=["']([^"']+)["']""", html, re.I)))


def scripts(html: str, base: str) -> list[str]:
    """Script and data files the page loads from its own site (not shared libraries elsewhere)."""
    host = urlparse(base).netloc
    out = []
    for m in re.findall(r"""<script\b[^>]*\bsrc=["']([^"']+)["']""", html, re.I) + \
            re.findall(r"""["']([^"'\s]+\.json)["']""", html):
        u = urljoin(base, m.replace("&amp;", "&"))
        name = Path(urlparse(u).path).name.lower()
        if urlparse(u).netloc != host or re.search(r"jquery|bootstrap|analytics|gtag|google|polyfill|vendor|bundle|chunk|"
                                                    r"cookie|consent|recaptcha|min\.js$", name):
            continue
        out.append(u)
    return list(dict.fromkeys(out))


def links(html: str, base: str, want: set[str], limit: int = 3) -> list[tuple[str, str, int]]:
    """(address, link text, score) of the links sharing the most words with what was wanted."""
    scored = []
    for href, text in re.findall(r"""<a\b[^>]*\bhref=["']([^"'#]+)["'][^>]*>(.*?)</a>""", html, re.I | re.S):
        label = re.sub(r"<[^>]+>|\s+", " ", text).strip()
        u = urljoin(base, href.replace("&amp;", "&"))
        if not u.startswith("http"):
            continue
        score = len(want & (words(label) | words(urlparse(u).path)))
        if score:
            scored.append((u, label[:120], score))
    scored.sort(key=lambda x: -x[2])
    seen, out = set(), []
    for u, label, score in scored:
        if u not in seen:
            seen.add(u)
            out.append((u, label, score))
    return out[:limit]


def next_years(url: str, today: date | None = None) -> list[str]:
    """The address with each year in it moved on by one (2023-24 to 2024-25, 2024 to 2025),
    up to this year; the newest first."""
    this = (today or date.today()).year
    out = []
    m = re.search(r"(?<!\d)(20\d\d)([-_])(\d\d)(?!\d)", url)
    if m:
        y = int(m.group(1))
        for step in range(1, 3):
            if y + step <= this:
                out.append(url[:m.start()] + f"{y + step}{m.group(2)}{(int(m.group(3)) + step) % 100:02d}" + url[m.end():])
        return out[::-1]
    m = re.search(r"(?<!\d)(20\d\d)(?!\d)", url)
    if m:
        y = int(m.group(1))
        for step in range(1, 3):
            if y + step <= this:
                out.append(url[:m.start()] + str(y + step) + url[m.end():])
    return out[::-1]


def sitemap_hits(xml: str, want: set[str], limit: int = 3) -> list[str]:
    scored = []
    for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml):
        s = len(want & words(urlparse(u).path))
        if s:
            scored.append((s, u))
    scored.sort(key=lambda x: -x[0])
    return [u for _, u in scored[:limit]]


def look(conn, url: str, page_text: str | None, expect: str | None, what: str, problem: str,
         fetch: Callable[[str, Path], str], tmp: Path, root: Path | None = None) -> dict:
    """Look for the page elsewhere; record and return what was found. `fetch(url, dest)` reads
    one address politely and returns its text (raising on failure)."""
    want = words(what) | words(Path(urlparse(url).path).stem.replace("_", " "))
    pattern = re.compile(expect, re.I | re.S) if expect else None
    tries: list[tuple[str, str, str]] = []  # (kind, url, label)
    if page_text:
        tries += [("frame", u, "A frame inside the page") for u in frames(page_text, url)]
        tries += [("script", u, "A data file the page loads") for u in scripts(page_text, url)]
        tries += [("link", u, f'A link: "{label}"') for u, label, _ in links(page_text, url, want)]
    tries += [("newer", u, "The same address with a newer year") for u in next_years(url)]
    found: list[dict] = []
    asked = 0
    seen = {url}
    sitemap_done = page_text is not None  # a page that answered: its own links are better than the site map

    def ask(kind: str, u: str, label: str) -> None:
        nonlocal asked
        asked += 1
        dest = tmp / f"_find{asked}{Path(urlparse(u).path).suffix[:6] or '.html'}"
        try:
            text = fetch(u, dest)
        except Exception as exc:  # noqa: BLE001 - one place not answering is a finding too
            found.append({"kind": kind, "url": u, "label": label, "ok": False, "usable": False,
                          "note": f"did not answer: {str(exc).splitlines()[0][:120]}"})
            return
        finally:
            dest.unlink(missing_ok=True)
        hits = len(pattern.findall(text)) if pattern else 0
        ok = bool(hits) if pattern else len(text) > 2000
        same = _kind(u) == _kind(url)
        note = (f"has what the reader looks for ({hits} times), {len(text) // 1024 or 1} KB" if ok and pattern
                else "answered, " + f"{len(text) // 1024 or 1} KB" if ok else "answered, but without what the reader looks for")
        if ok and not same:
            note += f"; it is a {_kind(u)} file, not a {_kind(url)}: the reader needs a fix to read it, and this is where to point it"
        found.append({"kind": kind, "url": u, "label": label, "ok": ok, "usable": ok and same, "note": note,
                      "size": len(text), "hits": hits})

    for kind, u, label in tries:
        if asked >= MAX_ASKS:
            break
        if u in seen:
            continue
        seen.add(u)
        ask(kind, u, label)
        if found and found[-1]["usable"]:
            break  # good enough: ask the site no more
    if not any(f["ok"] for f in found) and not sitemap_done and asked < MAX_ASKS:
        p = urlparse(url)
        sm = f"{p.scheme}://{p.netloc}/sitemap.xml"
        asked += 1
        try:
            xml = fetch(sm, tmp / "_sitemap.xml")
            for u in sitemap_hits(xml, want):
                if asked >= MAX_ASKS:
                    break
                if u not in seen:
                    seen.add(u)
                    ask("sitemap", u, "A page in the site map")
        except Exception as exc:  # noqa: BLE001
            log.info("%s: no site map (%s)", conn.source_id, exc)
        finally:
            (tmp / "_sitemap.xml").unlink(missing_ok=True)
    found.sort(key=lambda f: (not f["usable"], not f["ok"], -(f.get("hits") or 0)))
    record = {"at": webpages.now(), "url": url, "what": what, "looked_for": expect or "", "problem": problem,
              "asked": asked, "found": found}
    data = webpages.finds(root)
    data[conn.source_id] = record
    try:
        webpages.write_json(webpages.finds_path(root), data)
    except OSError as exc:
        log.warning("page finds not written (%s)", exc)
    return record


def summary(record: dict) -> str:
    good = [f for f in record.get("found", []) if f.get("usable")]
    other = [f for f in record.get("found", []) if f.get("ok") and not f.get("usable")]
    if good:
        return (f"The app looked elsewhere and found a likely new place ({good[0]['url']}). "
                "Check it on the Web sources page and choose Use this from now on.")
    if other:
        return (f"The app looked elsewhere: what it needs now seems to be in {other[0]['url']}, which the reader "
                "cannot read yet (needs a fix); see the Web sources page.")
    return f"The app looked in {record.get('asked', 0)} other place(s) and found nothing like it."
