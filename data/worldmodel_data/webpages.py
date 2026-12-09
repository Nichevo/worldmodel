"""The sources read from web pages, in one list: what `scrape` (scrape.bat) reads and the
short names you may type for it, the one page `scrape --check` asks each site for, and the
pages `verify` (verify.bat, and the app's Pages to save) opens in your own browser. Both
tools and the app's Web sources page work from this list, so a name typed for one works
for the other.

`write_list` saves it, with when each verify page was last saved, to
warehouse/web_sources.json for the app (the app does not run data-side code).
"""

from __future__ import annotations

import difflib
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from worldmodel_contract import webpages

from worldmodel_data.config import Paths


@dataclass(frozen=True)
class Scraped:
    source: str
    names: tuple[str, ...]  # short names you may type (scrape.bat vetoes)
    label: str


# Sources `scrape` runs (in this order) when none are named.
SCRAPED = (
    Scraped("world_prison_brief", ("prisons", "wpb"), "World Prison Brief"),
    Scraped("crisiswatch", ("cw",), "CrisisWatch"),
    Scraped("un_vetoes", ("vetoes",), "UN vetoes"),
    Scraped("wto_disputes", ("wto",), "WTO disputes"),
    Scraped("un_treaties", ("treaties",), "UN treaties"),
    Scraped("nz_corrections", ("corrections",), "NZ Corrections"),
    Scraped("nz_election_turnout", ("elections", "turnout"), "NZ election turnout"),
    Scraped("my_tables", ("mine", "my"), "Your tables"),
)
SCRAPE_ORDER = tuple(s.source for s in SCRAPED)
ALIASES = {n: s.source for s in SCRAPED for n in s.names}


def check_page(source: str, today: date | None = None) -> tuple[str, str, str]:
    """(address, pattern the real page has, what it is) of the one page `scrape --check` reads."""
    today = today or date.today()
    if source == "world_prison_brief":
        from worldmodel_data.connectors.laws import wpb_url
        return wpb_url(), r"views-row", "Highest to Lowest page"
    if source == "crisiswatch":
        from worldmodel_data.connectors.crisiswatch import BASE, month_pages, months_back
        m = months_back(today, 1)[0]
        return BASE + month_pages(m)[0], r"crisiswatch", f"{m:%B %Y} page"
    if source == "un_vetoes":
        from worldmodel_data.connectors.world_bodies import VETO_PAGE
        return VETO_PAGE, r"veto", "vetoes list"
    if source == "wto_disputes":
        from worldmodel_data.connectors.world_bodies import WTO_CASES
        return WTO_CASES, r"ds_array\[\d+\]", "cases data"
    if source == "un_treaties":
        from worldmodel_data.connectors.world_bodies import TREATIES, UNTC
        k, _, no, ch = TREATIES[0]
        return UNTC.format(no=no, ch=ch), r"participant", k
    if source == "nz_corrections":
        from worldmodel_data.connectors.nz import CORRECTIONS_INDEX
        return CORRECTIONS_INDEX, r"prison", "statistics index"
    if source == "nz_election_turnout":
        from worldmodel_data.connectors.voters import NZ_PAGE
        return NZ_PAGE, r"elect", "Statistics page"
    if source == "my_tables":
        from worldmodel_contract import mytables
        items = mytables.read()
        if not items:
            return "", "", "no tables added yet"
        head = next((h for h in items[0].get("headers") or [] if h and not h.startswith("Column ")), "")
        import re
        return items[0]["url"], re.escape(head[:40]) if head else r"<table", items[0]["name"]
    raise KeyError(source)


def suggest(name: str, choices) -> str:
    """ ' (did you mean x?)' for a mistyped name, else ''."""
    close = difflib.get_close_matches(name.lower(), list(choices), n=1, cutoff=0.6)
    return f" (did you mean {close[0]}?)" if close else ""


def verify_name(name: str, keys: set[str]) -> str:
    """A name typed for verify: a verify key as it is, else a scrape short name for the same source."""
    n = name.lower()
    if n in keys:
        return n
    sid = ALIASES.get(n, n)
    return sid if sid in keys else n


def _saved_at(p: Paths, t) -> str | None:
    """When the file a verify page saves was last saved (None: never)."""
    from worldmodel_data import manual

    folder = manual.folder(p, t.source)
    if not folder.is_dir():
        return None
    if t.keep_name or t.pdf_archive:
        files = [f for f in folder.glob(f"*{t.save_as}") if f.is_file()]
    else:
        files = [folder / t.save_as] if (folder / t.save_as).is_file() else []
    if not files:
        return None
    newest = max(f.stat().st_mtime for f in files)
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(newest))


def target_id(t) -> str:
    """One verify page, uniquely (a source can open several pages)."""
    import re
    return f"{t.source}:{re.sub(r'[^A-Za-z0-9._-]+', '_', t.save_as or t.what)[:60]}"


def write_list(p: Paths, connectors: dict) -> dict:
    """Write warehouse/web_sources.json: the scraping sources and every verify page."""
    from worldmodel_data import methods, verify

    ways = methods.Methods(p, connectors)
    keep = {s: connectors[s].fetch_every_days or 30 for s in connectors}
    by_you = set(needs_you(p, connectors, ways))
    pages = []
    for t in verify.targets():
        saved = _saved_at(p, t)
        days = keep.get(t.source, 30)
        fresh = bool(saved) and verify.fresh(p, t, days)
        pages.append({"id": target_id(t), "key": t.key, "source": t.source, "what": t.what,
                      "url": webpages.moved(t.source, t.url, p.home), "file": t.save_as,
                      "how": "file" if (t.download or t.link) else "page", "by_hand": t.by_hand,
                      "only_by_name": t.only_by_name, "pdf_archive": t.pdf_archive, "saved_at": saved,
                      "fresh_days": days, "due": not fresh and not t.only_by_name and t.source in by_you,
                      "method": ways.method(t.source) if t.source in connectors else None,
                      "hint": hint(t)})
    data = {"written_at": webpages.now(), "scrape": [
        {"source": s.source, "names": list(s.names), "label": s.label, "check": check_page(s.source)[0],
         "method": ways.method(s.source) if s.source in connectors else None} for s in SCRAPED],
        "verify": pages}
    webpages.write_json(webpages.web_sources_path(p.home), data)
    return data


def needs_you(p: Paths, connectors: dict, ways=None) -> list[str]:
    """The sources whose pages you save now: set to verify.bat (by you or automatically), or
    refused by their site last time. The pages a plain verify.bat opens."""
    from worldmodel_contract import fetch_methods as fm
    from worldmodel_contract import local

    from worldmodel_data import methods, verify

    ways = ways or methods.Methods(p, connectors)
    known = {t.source for t in verify.targets()}
    try:
        refused = {x["source_id"] for x in local.problems(p.home) if x.get("kind") == "fetch" and x.get("open")}
    except Exception:  # noqa: BLE001 - no refresh log yet
        refused = set()
    return sorted(s for s in known if s in connectors and (
        ways.method(s) == "verify" or s in refused
        or (ways.entry(s).get("last_error") and fm.classify(ways.entry(s).get("last_error") or "") == "blocked")))


def hint(t) -> str:
    """What to do in your browser for one page."""
    if t.pdf_archive:
        return "Save the archive page (Ctrl+S); the app then opens each PDF"
    if t.download:
        return "The file downloads by itself once any check is passed"
    if t.link:
        return "Click the spreadsheet link on the page; it downloads"
    return "Wait for the real page, then save it (Ctrl+S)"
