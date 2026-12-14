"""Timetables: which sources the scheduled refresh fetches when.

With timetables on (setting timetables_on), the Windows task wakes every hour and runs
`refresh.bat --due`, which fetches only the groups whose time has come:

  live       sources fetched daily or more often (markets, front lines, quakes...)   hourly
  releases   sources behind the dates on the release calendar                      the day after a release
  everything every other source (each still waits its own fetch_every_days)        as "Scheduled refresh" says
  big        sources whose last download was over 200 MB (land cover, grids...)    monthly, on the 1st
  zones      My zones (each zone on its own timetable)                             as each zone says
  fields     your fields' greenness (Satellite > Fields)                           every 5 days

A source can be moved to another group (Settings > Looking after the data > Timetables). The
timetables and the last run of each group are kept in <your folder>/timetables.json.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from worldmodel_contract import local

GROUPS: dict[str, dict] = {
    "live": {"label": "Live and markets", "what": "Sources fetched daily: markets, front lines, quakes, port weather. Looked at "
                                                 "every hour; each is fetched once its own wait (a day) is over",
             "every": "hourly"},
    "releases": {"label": "Monthly releases", "what": "Sources behind the release calendar (Stats NZ, ABS, ONS, BLS...)",
                 "every": "release"},
    "everything": {"label": "Everything else", "what": "All other sources; each still waits its own days between fetches",
                   "every": "schedule"},
    "big": {"label": "Big map files", "what": "Sources whose last download was over 200 MB", "every": "monthly"},
    "zones": {"label": "My zones", "what": "Each zone is checked on its own timetable (Satellite > My zones)", "every": "zones"},
    "fields": {"label": "Your fields", "what": "Greenness of the fields you watch (Satellite > Fields)", "every": "5days"},
}
EVERY = ("hourly", "3hours", "6hours", "daily", "weekly", "monthly", "release", "schedule", "zones", "5days", "off")
EVERY_LABEL = {"hourly": "Every hour", "3hours": "Every 3 hours", "6hours": "Every 6 hours", "daily": "Every day",
               "weekly": "Every week", "monthly": "Every month (the 1st)", "release": "The day after each release",
               "schedule": "As the scheduled refresh", "zones": "Per zone", "5days": "Every 5 days", "off": "Not by itself"}
SOURCE_GROUPS = ("live", "releases", "everything", "big")
BIG_BYTES = 200 * 1024 ** 2
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# Release calendar kinds -> the sources that bring those figures in.
RELEASE_SOURCES = {
    "USA": ("fred_us", "us_unemployment"), "NZL": ("statsnz", "rbnz"), "AUS": ("oecd_kei", "oecd_econ"), "GBR": ("oecd_kei", "oecd_econ"),
}


def _file(root: Path | None = None) -> Path:
    import os

    base = root / "user" if root and not os.environ.get("WORLDMODEL_USER_DIR") else local.user_dir()
    return base / "timetables.json"


def load(root: Path | None = None) -> dict:
    """{"groups": {group: {"every", "at", "day"}}, "moved": {source: group}, "runs": {group: {"at", "result"}}}"""
    try:
        d = json.loads(_file(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("groups", {})
    d.setdefault("moved", {})
    d.setdefault("runs", {})
    return d


def save(d: dict, root: Path | None = None) -> None:
    local.save_json(_file(root), d, indent=1)


def group_setting(d: dict, g: str) -> dict:
    base = {"every": GROUPS[g]["every"], "at": "03:00" if g in ("big", "everything") else "06:00", "day": "sun"}
    return {**base, **{k: v for k, v in (d.get("groups") or {}).get(g, {}).items() if k in ("every", "at", "day")}}


def set_group(d: dict, g: str, every: str | None = None, at: str | None = None, day: str | None = None) -> dict:
    if g not in GROUPS:
        raise ValueError(f"no timetable called {g}")
    cur = (d.setdefault("groups", {})).setdefault(g, {})
    if every is not None:
        if every not in EVERY:
            raise ValueError(f"how often must be one of {', '.join(EVERY)}")
        cur["every"] = every
    if at is not None:
        if not (len(at) == 5 and at[2] == ":" and at[:2].isdigit() and at[3:].isdigit() and int(at[:2]) < 24 and int(at[3:]) < 60):
            raise ValueError("time as HH:MM")
        cur["at"] = at
    if day is not None:
        if day not in DAYS:
            raise ValueError("day as mon..sun")
        cur["day"] = day
    return d


def move(d: dict, source: str, group: str | None) -> dict:
    if group is None or group == "":
        d.setdefault("moved", {}).pop(source, None)
    elif group not in SOURCE_GROUPS:
        raise ValueError(f"a source can go in {', '.join(SOURCE_GROUPS)}")
    else:
        d.setdefault("moved", {})[source] = group
    return d


def release_sources(today: date, calendar: list[dict], known: set[str]) -> tuple[set[str], list[str]]:
    """Sources with a release yesterday or today (fetched the day after), and the names of those releases."""
    due, names = set(), []
    for r in calendar or []:
        try:
            d = date.fromisoformat(str(r.get("date"))[:10])
        except ValueError:
            continue
        if 0 <= (today - d).days <= 1:
            for s in RELEASE_SOURCES.get(str(r.get("country")), ()):
                if s in known:
                    due.add(s)
            names.append(f"{r.get('country')}: {r.get('title')}")
    return due, names


def all_release_sources(known: set[str]) -> set[str]:
    return {s for v in RELEASE_SOURCES.values() for s in v if s in known}


def default_group(source_id: str, fetch_every_days: int | None, last_bytes: int, release: set[str]) -> str:
    if source_id in release:
        return "releases"
    if fetch_every_days is not None and fetch_every_days <= 1:
        return "live"
    if last_bytes > BIG_BYTES:
        return "big"
    return "everything"


def group_of(d: dict, source_id: str, fetch_every_days: int | None, last_bytes: int, release: set[str]) -> str:
    return (d.get("moved") or {}).get(source_id) or default_group(source_id, fetch_every_days, last_bytes, release)


def _at(day: date, hhmm: str, tz) -> datetime:
    h, m = int(hhmm[:2]), int(hhmm[3:])
    return datetime(day.year, day.month, day.day, h, m, tzinfo=tz)


def next_run(setting: dict, last: str | None, now: datetime, schedule: dict | None = None) -> datetime | None:
    """When a group is next due (local time of the PC), from its timetable and its last run. None: never by itself."""
    every = setting.get("every")
    tz = now.tzinfo
    if every == "schedule":
        sch = schedule or {}
        if not sch.get("on", True):
            return None
        every = "daily" if sch.get("often", "daily") == "daily" else "weekly"
        setting = {**setting, "every": every, "at": sch.get("time", "03:00"), "day": sch.get("day", "sun")}
    if every in ("off", "zones", "release"):
        return None if every == "off" else now  # zones and releases decide for themselves each time
    lt = datetime.fromisoformat(last).astimezone(tz) if last else None
    if every in ("hourly", "3hours", "6hours"):
        gap = {"hourly": 1, "3hours": 3, "6hours": 6}[every]
        return now if not lt else lt + timedelta(hours=gap) - timedelta(minutes=10)
    if every == "5days":
        return now if not lt else lt + timedelta(days=5)
    at = setting.get("at") or "03:00"
    if every == "daily":
        slot = _at(now.date(), at, tz)
        if slot > now:
            slot -= timedelta(days=1)
    elif every == "weekly":
        want = DAYS.index(setting.get("day", "sun")) if setting.get("day") in DAYS else 6
        d = now.date() - timedelta(days=(now.weekday() - want) % 7)
        slot = _at(d, at, tz)
        if slot > now:
            slot -= timedelta(days=7)
    elif every == "monthly":
        slot = _at(now.date().replace(day=1), at, tz)
        if slot > now:
            prev = (now.date().replace(day=1) - timedelta(days=1)).replace(day=1)
            slot = _at(prev, at, tz)
    else:
        return None
    # The latest slot that has passed: due if the last run was before it.
    if lt is None or lt < slot:
        return slot
    if every == "daily":
        return slot + timedelta(days=1)
    if every == "weekly":
        return slot + timedelta(days=7)
    nxt = (slot.date().replace(day=28) + timedelta(days=4)).replace(day=1)
    return _at(nxt, at, tz)


def due_groups(d: dict, now: datetime, schedule: dict | None = None) -> list[str]:
    out = []
    for g in GROUPS:
        st = group_setting(d, g)
        if st["every"] in ("zones", "release"):
            if st["every"] == "release" or g == "zones":
                out.append(g)
            continue
        nxt = next_run(st, (d.get("runs") or {}).get(g, {}).get("at"), now, schedule)
        if nxt is not None and nxt <= now:
            out.append(g)
    return out


def note_run(d: dict, g: str, now: datetime, result: str) -> None:
    d.setdefault("runs", {})[g] = {"at": now.isoformat(timespec="seconds"), "result": result[:300]}


def local_now() -> datetime:
    return datetime.now(timezone.utc).astimezone()
