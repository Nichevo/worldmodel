"""Travel advisories: what four governments tell their own people about travelling to each country.

- New Zealand, SafeTravel (MFAT): the destinations page carries every country's level as JSON.
- Australia, Smartraveller (DFAT): one RSS file with every destination's level (2/5 to 5/5).
- United Kingdom, FCDO: GOV.UK's content API; the index says when each destination last changed,
  so only changed destinations are read again (226 small JSON files the first time).
- United States, State Department: one RSS file, "Level 1" to "Level 4" in each title.

All four are put on one scale: 1 normal precautions, 2 increased caution, 3 reconsider (or avoid
non-essential travel), 4 do not travel; 0 means the register gives no level. "parts" marks a
country where a stricter level applies to some areas only. The agency's own words are kept.

Read at most once a day (in the background; the page gets the last saved answer at once), saved to
var/live/advisories/state.json. A level that differs from the one saved before is written to
changes.jsonl, which the Briefing and the country card read.
"""

from __future__ import annotations

import html as htmllib
import json
import re
import threading
import time
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree as ET

from worldmodel_contract import local

UA = {"User-Agent": "worldmodel (personal research tool)"}
KEEP = 20 * 3600           # seconds a reading is kept before asking again
RETRY_AFTER = 3 * 3600     # after a failed register, seconds before asking it again
UK_GAP = 0.3               # seconds between GOV.UK pages

REGISTERS = {
    "nz": {"name": "New Zealand (SafeTravel)", "short": "NZ", "url": "https://www.safetravel.govt.nz/destinations"},
    "au": {"name": "Australia (Smartraveller)", "short": "AU", "url": "https://www.smartraveller.gov.au/destinations"},
    "gb": {"name": "United Kingdom (FCDO)", "short": "UK", "url": "https://www.gov.uk/foreign-travel-advice"},
    "us": {"name": "United States (State Department)", "short": "US",
           "url": "https://travel.state.gov/content/travel/en/traveladvisories/traveladvisories.html"},
}
FEEDS = {
    "nz": "https://www.safetravel.govt.nz/destinations",
    "au": "https://www.smartraveller.gov.au/countries/documents/index.rss",
    "gb": "https://www.gov.uk/api/content/foreign-travel-advice",
    "us": "https://travel.state.gov/_res/rss/TAsTWs.xml",
}
LEVELS = {0: "No level given", 1: "Normal precautions", 2: "Increased caution", 3: "Reconsider travel", 4: "Do not travel"}

NZ_LEVEL = {"low": 1, "medium": 2, "high": 3, "avoid": 4, "normal": 0}
NZ_WORDS = {"low": "Exercise normal safety and security precautions", "medium": "Exercise increased caution",
            "high": "Avoid non-essential travel", "avoid": "Do not travel", "normal": "No advice level at this time"}
AU_WORDS = {"do not travel": 4, "reconsider your need to travel": 3, "exercise a high degree of caution": 2,
            "exercise normal safety precautions": 1}
UK_ALERTS = {  # GOV.UK alert_status -> level, parts only, words
    "avoid_all_travel_to_whole_country": (4, False, "Advise against all travel"),
    "avoid_all_but_essential_travel_to_whole_country": (3, False, "Advise against all but essential travel"),
    "avoid_all_travel_to_parts": (2, True, "Advise against all travel to parts"),
    "avoid_all_but_essential_travel_to_parts": (2, True, "Advise against all but essential travel to parts"),
}
# FCDO destinations whose names cover several places, or that the name lookup does not know.
UK_NAMES = {"Cook Islands, Tokelau and Niue": ["COK", "NIU", "TKL"], "St Maarten": ["SXM"], "Pitcairn Island": ["PCN"],
            "St Martin and St Barthélemy": ["MAF", "BLM"], "Bonaire/St Eustatius/Saba": ["BES"]}


def _iso3_by_iso2() -> dict[str, str]:
    from worldmodel_contract import catalogue
    return {e.iso2.upper(): e.entity_id for e in catalogue.entities().values()
            if e.iso2 and e.type == "country" and not e.valid_to}


def _by_name(name: str) -> str | None:
    from worldmodel_contract import catalogue
    return catalogue.country_by_name(name)


def _day(text: str | None) -> str | None:
    """A date in any of the four registers' spellings, as YYYY-MM-DD."""
    t = (text or "").strip()
    if not t:
        return None
    for fmt in ("%d %B %Y", "%d %b %Y", "%a, %d %b %Y"):
        try:
            return datetime.strptime(t, fmt).date().isoformat()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(t.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(t).date().isoformat()
    except (TypeError, ValueError, IndexError):
        pass
    m = re.match(r"(\d{1,2} \w{3} \d{4})", t)  # Smartraveller: "30 Nov 2026 23:00:00 AEDT"
    if m:
        try:
            return datetime.strptime(m.group(1), "%d %b %Y").date().isoformat()
        except ValueError:
            pass
    return None


def _strip(text: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


# ----------------------------------------------------------------------------- the four registers
def parse_nz(page: str) -> dict[str, dict]:
    """SafeTravel's destinations page: the listing's data-content JSON (ISO 2 codes and levels)."""
    m = re.search(r'id="js-country-listing"[^>]*data-content="([^"]*)"', page)
    if not m:
        raise ValueError("the destinations list was not on the page (its layout may have changed)")
    data = json.loads(htmllib.unescape(m.group(1)))
    codes = _iso3_by_iso2()
    out: dict[str, dict] = {}
    for r in data.get("data") or []:
        ent = codes.get(str(r.get("code") or "").upper())
        lv = str(r.get("adviceLevel") or "")
        if not ent or lv not in NZ_LEVEL:
            continue
        href = (r.get("link") or {}).get("href") or ""
        out[ent] = {"level": NZ_LEVEL[lv], "words": NZ_WORDS[lv], "parts": False, "updated": _day(r.get("updatedDate")),
                    "url": f"https://www.safetravel.govt.nz{href}" if href.startswith("/") else REGISTERS["nz"]["url"],
                    "name": (r.get("link") or {}).get("title")}
    return out


def parse_au(xml: str) -> dict[str, dict]:
    """Smartraveller's RSS: each item's ta:warnings label (or its N/5 level) and whether higher levels
    apply in some areas."""
    ns = {"ta": "http://www.smartraveller.gov.au/schema/rss/travel_advisories/", "dc": "http://purl.org/dc/elements/1.1/"}
    root = ET.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    out: dict[str, dict] = {}
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        warns = it.findall("ta:warnings", ns)
        w = next((x for x in warns if (x.findtext("dc:coverage", "", ns) or "").strip().lower() == title.lower()), warns[0] if warns else None)
        label = (w.findtext("dc:description", "", ns) if w is not None else "").strip()
        five = (w.findtext("ta:level", "", ns) if w is not None else "").strip()
        level = AU_WORDS.get(label.lower())
        if level is None:
            m = re.match(r"([1-5])/5$", five)
            level = int(m.group(1)) - 1 if m else None
        ent = _by_name(title)
        if level is None or not ent:
            continue
        desc = _strip(it.findtext("description") or "")
        out[ent] = {"level": level, "words": label or LEVELS[level], "parts": "higher levels apply in some areas" in desc.lower(),
                    "updated": _day(it.findtext("pubDate")), "url": (it.findtext("link") or "").strip() or REGISTERS["au"]["url"],
                    "name": title}
    return out


def parse_us(xml: str) -> dict[str, dict]:
    """The State Department's RSS: "Iran - Level 4: Do Not Travel"; the link ends destination.<iso3>.html."""
    root = ET.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    out: dict[str, dict] = {}
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        m = re.search(r"Level (\d)\s*:\s*(.+)$", title)
        if not m:
            continue
        code = re.search(r"destination\.([a-z]{3})\.html", link)
        name = re.sub(r"\s+(Travel Advisory)?\s*-\s*Level.*$", "", title).strip()
        ent = code.group(1).upper() if code else _by_name(name)
        if ent and code and ent not in _known_entities():
            ent = _by_name(name)
        if not ent:
            continue
        level = int(m.group(1))
        if level not in (1, 2, 3, 4):
            continue
        prev = out.get(ent)
        if prev and prev["level"] >= level:
            continue
        out[ent] = {"level": level, "words": m.group(2).strip(), "parts": False, "updated": _day(it.findtext("pubDate")),
                    "url": link or REGISTERS["us"]["url"], "name": name}
    return out


def _known_entities() -> set[str]:
    from worldmodel_contract import catalogue
    return set(catalogue.entities())


def uk_level(alert_status: list) -> tuple[int, bool, str]:
    """The FCDO's alert_status list as (level, parts only, words); none: normal precautions."""
    hits = [UK_ALERTS[a] for a in alert_status or [] if a in UK_ALERTS]
    if not hits:
        return 1, False, "No FCDO advice against travel"
    best = max(hits, key=lambda h: (h[0], not h[1]))
    return best[0], best[1], best[2]


def read_uk(get_json: Callable[[str], dict], pages: dict[str, dict], gap: float = UK_GAP) -> tuple[dict[str, dict], dict[str, dict]]:
    """Every FCDO destination's level. pages: what was read before, by base path, with the date it was
    published; only destinations published since are read again. Returns (rows by entity, pages)."""
    index = get_json(FEEDS["gb"])
    kids = [c for c in (index.get("links") or {}).get("children") or []
            if str(c.get("base_path") or "").startswith("/foreign-travel-advice/")]
    if len(kids) < 150:
        raise ValueError(f"the FCDO index listed only {len(kids)} destinations")
    new_pages: dict[str, dict] = {}
    for c in kids:
        path, stamp = c["base_path"], c.get("public_updated_at") or ""
        old = pages.get(path)
        if old and old.get("stamp") == stamp:
            new_pages[path] = old
            continue
        doc = get_json(f"https://www.gov.uk/api/content{path}")
        details = doc.get("details") or {}
        level, parts, words = uk_level(details.get("alert_status") or [])
        new_pages[path] = {"stamp": stamp, "name": ((details.get("country") or {}).get("name") or c.get("title") or ""),
                           "level": level, "parts": parts, "words": words, "updated": _day(stamp),
                           "change": details.get("change_description") or ""}
        if gap:
            time.sleep(gap)
    out: dict[str, dict] = {}
    for path, p in new_pages.items():
        for ent in UK_NAMES.get(p["name"]) or [_by_name(p["name"])]:
            if not ent:
                continue
            prev = out.get(ent)
            if prev and prev["level"] >= p["level"]:
                continue
            out[ent] = {"level": p["level"], "words": p["words"], "parts": p["parts"], "updated": p["updated"],
                        "url": f"https://www.gov.uk{path}", "name": p["name"], "note": p.get("change") or None}
    return out, new_pages


# ----------------------------------------------------------------------------- reading and keeping
def changes_between(register: str, before: dict[str, dict], after: dict[str, dict], day: str) -> list[dict]:
    """Countries whose level moved since the last reading (new countries are not changes)."""
    out = []
    for ent, r in sorted(after.items()):
        old = before.get(ent)
        if old and old.get("level") != r["level"]:
            out.append({"date": day, "register": register, "entity": ent, "from": old.get("level"), "to": r["level"],
                        "words": r.get("words"), "url": r.get("url")})
    return out


def strictest(rows: dict[str, dict]) -> dict | None:
    """The strictest level the registers give a country, and which said it."""
    got = [(k, r) for k, r in rows.items() if r and r.get("level")]
    if not got:
        return None
    lv = max(r["level"] for _, r in got)
    return {"level": lv, "by": [k for k, r in got if r["level"] == lv]}


class Advisories:
    def __init__(self, folder: Path | None = None, fetch_text: Callable[[str], str] | None = None,
                 fetch_json: Callable[[str], dict] | None = None, gap: float = UK_GAP) -> None:
        self.folder = folder
        self.lock = threading.Lock()
        self.state: dict | None = None
        self.thread: threading.Thread | None = None
        self.fetch_text = fetch_text
        self.fetch_json = fetch_json
        self.gap = gap

    # -- files
    def _dir(self) -> Path:
        return self.folder or local.home() / "live" / "advisories"

    def _load(self) -> dict:
        if self.state is None:
            try:
                self.state = json.loads((self._dir() / "state.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.state = {"registers": {}, "uk_pages": {}}
        return self.state

    def _save(self) -> None:
        d = self._dir()
        d.mkdir(parents=True, exist_ok=True)
        tmp = local.spare(d / "state.json")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
        local.swap(tmp, d / "state.json")

    def _log(self, changes: list[dict]) -> None:
        if not changes:
            return
        d = self._dir()
        d.mkdir(parents=True, exist_ok=True)
        with (d / "changes.jsonl").open("a", encoding="utf-8") as f:
            for c in changes:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")

    def changes(self, since: str | None = None, entity: str | None = None) -> list[dict]:
        """Level changes saved since a day (newest first), for one country or all."""
        try:
            lines = (self._dir() / "changes.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for ln in lines:
            try:
                c = json.loads(ln)
            except ValueError:
                continue
            if (since and (c.get("date") or "") < since) or (entity and c.get("entity") != entity):
                continue
            out.append(c)
        out.sort(key=lambda c: c.get("date") or "", reverse=True)
        return out

    # -- network
    def _text(self, url: str) -> str:
        if self.fetch_text:
            return self.fetch_text(url)
        import httpx
        r = httpx.get(url, headers=UA, timeout=httpx.Timeout(30, connect=8), follow_redirects=True)
        r.raise_for_status()
        return r.text

    def _json(self, url: str) -> dict:
        if self.fetch_json:
            return self.fetch_json(url)
        import httpx
        r = httpx.get(url, headers={**UA, "Accept": "application/json"}, timeout=httpx.Timeout(30, connect=8), follow_redirects=True)
        r.raise_for_status()
        return r.json()

    def refresh(self, force: bool = False) -> None:
        """Read each register that is due (KEEP since its last good reading, RETRY_AFTER since a failure)."""
        st = self._load()
        now = time.time()
        today = date.today().isoformat()
        for reg in REGISTERS:
            cur = st["registers"].get(reg) or {}
            if not force and (now - cur.get("at", 0) < KEEP or now - cur.get("failed_at", 0) < RETRY_AFTER):
                continue
            try:
                if reg == "nz":
                    got = parse_nz(self._text(FEEDS["nz"]))
                elif reg == "au":
                    got = parse_au(self._text(FEEDS["au"]))
                elif reg == "us":
                    got = parse_us(self._text(FEEDS["us"]))
                else:
                    got, pages = read_uk(self._json, st.get("uk_pages") or {}, self.gap)
                    st["uk_pages"] = pages
                if len(got) < 50:
                    raise ValueError(f"only {len(got)} countries were read (the layout may have changed)")
            except Exception as exc:  # noqa: BLE001 - kept and shown on the page
                with self.lock:
                    cur.update(failed_at=now, error=f"{type(exc).__name__}: {str(exc)[:200]}")
                    st["registers"][reg] = cur
                    self._save()
                continue
            ch = changes_between(reg, cur.get("rows") or {}, got, today)
            with self.lock:
                st["registers"][reg] = {"at": now, "rows": got, "error": None}
                self._save()
                self._log(ch)

    def due(self) -> bool:
        st = self._load()
        now = time.time()
        return any(now - (st["registers"].get(r) or {}).get("at", 0) >= KEEP
                   and now - (st["registers"].get(r) or {}).get("failed_at", 0) >= RETRY_AFTER for r in REGISTERS)

    def ensure(self, on: bool) -> bool:
        """Start a background reading when one is due; True while one runs."""
        if not on:
            return False
        with self.lock:
            if self.thread and self.thread.is_alive():
                return True
            if not self.due():
                return False
            self.thread = threading.Thread(target=self.refresh, name="advisories", daemon=True)
            self.thread.start()
            return True

    # -- answers
    def world(self, on: bool = True) -> dict:
        """Every country's level in each register, plus each register's state."""
        updating = self.ensure(on)
        st = self._load()
        countries: dict[str, dict] = {}
        regs = []
        for reg, meta in REGISTERS.items():
            cur = st["registers"].get(reg) or {}
            rows = cur.get("rows") or {}
            for ent, r in rows.items():
                countries.setdefault(ent, {})[reg] = {k: r.get(k) for k in ("level", "words", "parts", "updated", "url")}
            regs.append({"id": reg, **meta, "read": time.strftime("%Y-%m-%d %H:%M", time.localtime(cur["at"])) if cur.get("at") else None,
                         "count": len(rows), "error": cur.get("error")})
        for ent, rows in countries.items():
            rows["strictest"] = strictest({k: v for k, v in rows.items()})
        return {"on": on, "updating": updating, "registers": regs, "levels": LEVELS, "countries": countries}

    def country(self, entity: str, on: bool = True) -> dict:
        w = self.world(on)
        return {"entity": entity, "registers": w["registers"], "levels": LEVELS, "updating": w["updating"],
                "rows": w["countries"].get(entity) or {}, "changes": self.changes(entity=entity)[:30]}


ADVISORIES = Advisories()


def change_cards(changes: list[dict], keys: list[str], card: Callable, names: dict[str, str] | None = None,
                 entity: str | None = None) -> list[dict]:
    """Briefing cards for level changes: every change New Zealand makes, and the other registers'
    changes for your key countries or to "do not travel" (all of them on a country's own page)."""
    out = []
    for c in changes:
        ent, reg = c.get("entity"), c.get("register")
        if reg not in REGISTERS:
            continue
        if not entity and reg != "nz" and ent not in keys and c.get("to") != 4:
            continue
        worse = (c.get("to") or 0) > (c.get("from") or 0)
        name = (names or {}).get(ent, ent)
        out.append(card("feed", f"adv:{reg}:{ent}:{c.get('date')}",
                        f"{name}: {REGISTERS[reg]['short']} travel advice now {LEVELS.get(c.get('to'), '?').lower()}",
                        detail=f"Was {LEVELS.get(c.get('from'), '?').lower()}. {REGISTERS[reg]['name']}: \"{c.get('words') or ''}\"",
                        day=c.get("date"), entities=[ent], source=REGISTERS[reg]["name"], url=c.get("url"),
                        href=f"/entity/{ent}#advisories", tone="bad" if worse else "good", group="advisory"))
    return out
