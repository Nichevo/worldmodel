"""Crop health by province: NOAA STAR's Vegetation Health Index, weekly, for the main growers of
wheat, maize, rice and soybeans, and New Zealand's farm land.

NOAA works out, every week since 1982, how green (VCI) and how cool (TCI) the land is against the
same week of every past year, and blends them into the Vegetation Health Index (VHI, 0-100): about
50 is a usual week, under 40 is stress (drought or heat), under 20 severe, over 60 a good week. The
province figures are averaged over the land growing one crop (MapSPAM's map), so "wheat in Kansas"
is the wheat land only. Text files, no key:

  https://www.star.nesdis.noaa.gov/smcd/emb/vci/VH/get_TS_admin.php?country=USA&provinceID=17
      &yearlyTag=Weekly&type=Mean&TagCropland=WHEA&year1=2025&year2=2026

Provinces are numbered per country; an unknown number answers with an empty name, which ends the
list. The list is found once per country and kept; the figures are read again once a week
(spotting/crop_health.json in the user folder), a second apart.
"""

from __future__ import annotations

import json
import logging
import re
import statistics
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

from worldmodel_api import quiet
from worldmodel_contract import local

log = logging.getLogger(__name__)

URL = "https://www.star.nesdis.noaa.gov/smcd/emb/vci/VH/get_TS_admin.php"
PAGE = "https://www.star.nesdis.noaa.gov/smcd/emb/vci/VH/vh_adminMeanByCrop.php?type=Province_Weekly_MeanPlot"
ATTRIBUTION = "Vegetation Health Index: NOAA STAR (NESDIS), by province over each crop's land (MapSPAM)"
# commodity -> (NOAA's crop tag, the main growers)
WATCH: dict[str, tuple[str, tuple[str, ...]]] = {
    "wheat": ("WHEA", ("USA", "CAN", "RUS", "UKR", "AUS", "ARG", "IND", "CHN", "FRA", "KAZ")),
    "maize": ("MAIZ", ("USA", "BRA", "ARG", "UKR", "CHN")),
    "rice": ("RICE", ("IND", "CHN", "THA", "VNM", "BGD", "IDN")),
    "soybeans": ("SOYB", ("USA", "BRA", "ARG")),
    "dairy": ("land", ("NZL",)),
}
STRESS = 40      # VHI under this: vegetation under stress
SEVERE = 20
GOOD = 60
MOST_PROVINCES = 120
EVERY_DAYS = 7
GAP = 1.0        # seconds between requests
Get = Callable[[str, dict], str]


def _file() -> Path:
    d = local.user_dir() / "spotting"
    d.mkdir(parents=True, exist_ok=True)
    return d / "crop_health.json"


def kept() -> dict:
    """{"provinces": {iso3: [[id, name], ...]}, "series": {"sector|iso3": {"read": day, "rows": [...]}}}"""
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("provinces", {})
    d.setdefault("series", {})
    return d


def _save(d: dict) -> None:
    p = _file()  # whole or not at all: a reader meeting a half-written file took it as empty, and the next save kept that
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


# ----------------------------------------------------------------------------- reading NOAA's text
_HEAD = re.compile(r"Province=\s*(\d*)\s*:?\s*(.*?),\s*from", re.I)


def parse(text: str) -> tuple[str | None, list[dict]]:
    """(province name or None, [{year, week, vci, tci, vhi}]). Missing values (-1 or blank) are left out."""
    name = None
    m = _HEAD.search(text or "")
    if m:
        name = m.group(2).strip() or None
    rows = []
    for line in (text or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 7 or not parts[0].isdigit():
            continue
        try:
            y, w = int(parts[0]), int(parts[1])
            vci, tci, vhi = float(parts[4]), float(parts[5]), float(parts[6])
        except ValueError:
            continue
        if not (0 <= vhi <= 100):
            continue
        rows.append({"year": y, "week": w, "vci": round(vci, 1), "tci": round(tci, 1), "vhi": round(vhi, 1)})
    return name, rows


def _get(url: str, params: dict) -> str:
    import httpx

    r = httpx.get(url, params=params, timeout=60, headers={"User-Agent": "worldmodel (personal research tool)"})
    r.raise_for_status()
    return r.text


def _ask(get: Get, iso3: str, pid: int, tag: str, year1: int, year2: int) -> str:
    return get(URL, {"provinceID": pid, "country": iso3, "yearlyTag": "Weekly", "type": "Mean", "TagCropland": tag,
                     "year1": year1, "year2": year2})


def provinces(iso3: str, get: Get | None = None, year: int | None = None, sleep: Callable[[float], None] = time.sleep) -> list[list]:
    """The country's provinces [[id, name], ...], found once by asking 1, 2, 3 ... until a name is empty."""
    d = kept()
    if d["provinces"].get(iso3):
        return d["provinces"][iso3]
    get = get or _get
    year = year or datetime.now(UTC).year
    out = []
    for pid in range(1, MOST_PROVINCES + 1):
        try:
            name, _ = parse(_ask(get, iso3, pid, "land", year, year))
        except Exception as exc:  # noqa: BLE001 - try once more later
            log.warning("crophealth: %s %s: %s", iso3, pid, exc)
            return out
        if not name:
            break
        out.append([pid, name])
        sleep(GAP)
    if out:
        d = kept()
        d["provinces"][iso3] = out
        _save(d)
    return out


def read(sector: str, iso3: str, get: Get | None = None, today: date | None = None, sleep: Callable[[float], None] = time.sleep) -> dict:
    """Every province's weekly VHI for this year and last, for one crop in one country."""
    tag = WATCH[sector][0]
    today = today or datetime.now(UTC).date()
    get = get or _get
    rows = []
    for pid, name in provinces(iso3, get, today.year, sleep):
        try:
            _, series = parse(_ask(get, iso3, pid, tag, today.year - 1, today.year))
        except Exception as exc:  # noqa: BLE001
            log.warning("crophealth: %s %s %s: %s", sector, iso3, pid, exc)
            continue
        if series:
            rows.append({"id": pid, "name": name, "series": series[-60:]})
        sleep(GAP)
    got = {"read": today.isoformat(), "rows": rows}
    d = kept()
    d["series"][f"{sector}|{iso3}"] = got
    _save(d)
    return got


# ----------------------------------------------------------------------------- what it says
def _word(v: float | None) -> str:
    if v is None:
        return "no reading"
    if v < SEVERE:
        return "severe stress"
    if v < STRESS:
        return "stress"
    if v > GOOD:
        return "good"
    return "about usual"


def country(sector: str, iso3: str, d: dict | None = None) -> dict | None:
    """The latest week across a country's provinces: the middle VHI, the provinces under stress,
    and the same week a year before."""
    d = d or kept()
    got = d["series"].get(f"{sector}|{iso3}")
    if not got or not got.get("rows"):
        return None
    latest = max(((r["series"][-1]["year"], r["series"][-1]["week"]) for r in got["rows"] if r["series"]), default=None)
    if not latest:
        return None
    now, before, stressed = [], [], []
    for r in got["rows"]:
        by = {(x["year"], x["week"]): x["vhi"] for x in r["series"]}
        v = by.get(latest)
        if v is None:
            continue
        now.append(v)
        b = by.get((latest[0] - 1, latest[1]))
        if b is not None:
            before.append(b)
        if v < STRESS:
            stressed.append({"name": r["name"], "vhi": v})
    if not now:
        return None
    mid = round(statistics.median(now), 1)
    was = round(statistics.median(before), 1) if before else None
    return {"sector": sector, "country": iso3, "year": latest[0], "week": latest[1], "vhi": mid, "words": _word(mid),
            "year_before": was, "provinces": len(now), "stressed": sorted(stressed, key=lambda x: x["vhi"]),
            "stressed_share": round(len(stressed) / len(now) * 100), "read": got.get("read")}


def board(sector: str | None = None) -> list[dict]:
    d = kept()
    out = []
    for sid, (_, countries) in WATCH.items():
        if sector and sid != sector:
            continue
        for iso in countries:
            c = country(sid, iso, d)
            if c:
                out.append(c)
    return out


def _week_day(year: int, week: int) -> str:
    try:
        return date.fromisocalendar(year, min(max(week, 1), 52), 3).isoformat()
    except ValueError:
        return f"{year}-01-01"


def finds() -> list[dict]:
    """Countries whose crop land is under stress (or having a good season against a poor one last
    year), as finds for the Satellite page and Worth a look."""
    from worldmodel_contract import sectors as sec

    out = []
    for c in board():
        s = sec.sector(c["sector"])
        crop = (s["name"] if s else c["sector"]).lower() if c["sector"] != "dairy" else "farm land"
        stressed, share = c["stressed"], c["stressed_share"]
        if c["vhi"] < STRESS or share >= 30:
            conf = "medium" if c["provinces"] >= 3 and (c["vhi"] < STRESS - 5 or share >= 50) else "low"
            title = f"{crop[0].upper()}{crop[1:]} in {c['country']}: crops under stress"
            why = (f"vegetation health {c['vhi']} (50 is usual for the week, under 40 is stress); {share}% of {c['provinces']} provinces under stress"
                   + (f", worst {', '.join(x['name'] for x in stressed[:3])}" if stressed else "")
                   + (f"; a year before: {c['year_before']}" if c["year_before"] is not None else ""))
            kind = "stress"
        elif c["vhi"] > GOOD and c["year_before"] is not None and c["year_before"] < STRESS + 5:
            conf = "low"
            title = f"{crop[0].upper()}{crop[1:]} in {c['country']}: a good season after a poor one"
            why = f"vegetation health {c['vhi']} against {c['year_before']} a year before"
            kind = "good"
        else:
            continue
        out.append({"id": f"crop:{c['sector']}:{c['country']}:{kind}:{c['year']}-{c['week']}", "watch": "crop", "group": "Fields",
                    "mark_kind": "crop", "mark_id": f"{c['sector']}:{c['country']}:{kind}", "title": title, "confidence": conf, "why": why,
                    "check": None, "check_words": None, "lon": None, "lat": None, "size": 100 - c["vhi"], "country": c["country"],
                    "sector": c["sector"], "open": f"/spotting?tab=home&door=commodity&pick=commodity:{c['sector']}",
                    "open_label": "Every grower", "when": _week_day(c["year"], c["week"]), "when_kind": "week"})
    return out


# ----------------------------------------------------------------------------- once a week
_BUSY = threading.Lock()


def due(today: date | None = None) -> list[tuple[str, str]]:
    today = today or datetime.now(UTC).date()
    d = kept()
    out = []
    for sid, (_, countries) in WATCH.items():
        for iso in countries:
            got = d["series"].get(f"{sid}|{iso}")
            if not got or (today - date.fromisoformat(got["read"])).days >= EVERY_DAYS:
                out.append((sid, iso))
    return out


def start(settings: Callable[[], dict], first_wait: float = 1500, every: float = 6 * 3600) -> None:
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "crop health", "idle")  # waits for a quiet moment (quiet.py)
            if settings().get("watch_crop_health", True) and _BUSY.acquire(blocking=False):
                try:
                    for sid, iso in due():
                        if not settings().get("watch_crop_health", True):
                            break
                        read(sid, iso)
                except Exception as exc:  # noqa: BLE001 - tried again later
                    log.warning("crophealth: %s", exc)
                finally:
                    _BUSY.release()
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="crophealth").start()
