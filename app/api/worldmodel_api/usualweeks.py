"""Learning what is usual for each kind of week, then only checking: what the live road speeds (roadspeeds.py) and the
camera counts (camcounts.py) share, so neither is read all the time.

- One usual week is learned for each kind of week (contract nzdays.py: term time, school holidays, the Christmas
  break): a reading every few minutes from 06:00 to 21:59, until each hour of each day of the week has its readings.
  Hours missed because the app was closed are learned the next week.
- After that only a few random hours a day are read, each set against that kind of week's usual figures. When one
  looks odd it is read again half an hour later; odd twice makes it an odd day, so reading stops until tomorrow and
  the day is left out of the usual figures. An ordinary day's checks are added to them.
- When half of the last ten checked days of a kind were odd, something has changed: that week is learned again.
- Public holidays, and the days when only some schools are back, are never read or used.

A reading is one line in <file>-<YYYY-MM>.jsonl: {"t": when, "s": [a figure or null for each place, in a kept order]}.
plan.json holds the checks made, the odd days found, and which weeks are being learned again; status.json what was
read, and what it took.
"""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import numpy as np
from worldmodel_contract import local, nzdays

log = logging.getLogger(__name__)

TZ = ZoneInfo("Pacific/Auckland")
FIRST, LAST = 6, 21        # the hours the city view shows (06:00 to 21:59), so the ones learned and checked
DAYS_READ = 400            # days of kept readings the usual weeks are worked out from (a year holds every kind)
AGAIN = 30 * 60            # an odd-looking check is followed by another this much later
CHECK_FOR = 20 * 60        # a check the app missed (it was closed) is dropped after this long
CHANGED = (5, 10)          # this many odd days in the last so many checked: learn that kind of week again
WEEK_DAYS = [f"2024-01-{d:02d}" for d in range(1, 8)]  # the dates (a Monday to a Sunday) a usual week is given under


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data) -> None:
    tmp = local.spare(path)
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    local.swap(tmp, path)


class UsualWeeks:
    """One set of places with their readings. What it is about says where they are kept (folder), how to read them now
    (read), and how a reading compares with the usual ones (judge)."""

    file = ""        # the readings' files are named this and their month
    setting = ""     # its settings: <setting> (on or off), <setting>_every_min and <setting>_checks
    every_min = 15   # minutes between readings while learning, unless set

    def __init__(self) -> None:
        self.reading = threading.Lock()
        self.lock = threading.RLock()
        self._forget()

    def _forget(self) -> None:
        self.where: str | None = None
        self.seen: dict[str, int] = {}                          # file -> bytes of it already added up
        self.days: dict[str, tuple[np.ndarray, np.ndarray]] = {}  # day -> (sum, count) of the figures, [hour, place]
        self.reads: dict[str, np.ndarray] = {}                  # day -> readings in each hour
        self.last: dict | None = None
        self.weeks: dict[str, np.ndarray] = {}                  # kind of week -> its usual [weekday, hour, place]

    # ------------------------------------------------------------------------- what each kind of reading says
    def folder(self) -> Path:
        raise NotImplementedError

    def read(self, client: httpx.Client | None = None) -> bool:
        """Take a reading and keep it; False when there was nothing new."""
        raise NotImplementedError

    def judge(self, figures: list, week: np.ndarray, weekday: int, hour: int) -> dict | None:
        """How a reading compares with the usual ones, with "odd" in it; None when there is too little to say."""
        raise NotImplementedError

    def values(self, figures: list) -> np.ndarray:
        """A reading as the hourly means are taken over it."""
        return np.array([np.nan if x is None else x for x in figures], dtype=np.float64)

    def figures(self, row: dict) -> list:
        """The latest reading's figures as they are judged."""
        return row["s"]

    def clock(self) -> float:
        return time.time()

    # ------------------------------------------------------------------------- the settings
    def every(self, s: dict) -> float:
        return max(5.0, float(s.get(f"{self.setting}_every_min") or self.every_min)) * 60

    def wanted(self, s: dict, day: date) -> np.ndarray:
        """The readings each hour of a day needs before it counts as learned (three of the four that every 15 minutes
        gives), 0 for the hours not read."""
        out = np.zeros(24, dtype=int)
        out[FIRST:LAST + 1] = max(1, round(0.75 * 3600 / self.every(s)))
        return out

    def check_times(self, s: dict, day: date) -> list[float]:
        """The day's random check times: the same all day, however often the app restarts. They fall around the half
        hour, as the usual figure they are set against is the whole hour's."""
        pick = random.Random(day.isoformat())
        hours = np.flatnonzero(self.wanted(s, day)).tolist()
        n = min(len(hours), max(0, int(s.get(f"{self.setting}_checks", 4))))
        return [datetime(day.year, day.month, day.day, h, pick.randint(15, 35), tzinfo=TZ).timestamp() for h in sorted(pick.sample(hours, n))]

    # ------------------------------------------------------------------------- when to read
    def step(self, s: dict, now: float | None = None, client: httpx.Client | None = None) -> str | None:
        """Take a reading if this is a time to learn from or to check; which of the two it was."""
        now = now or self.clock()
        why = self.why(s, now)
        if why == "learn":
            self.fresh(self.every(s) - 30, client)
        elif why == "check":
            self.check(client, now)
        return why

    def why(self, s: dict, now: float) -> str | None:
        """What a reading now would be for: "learn" (this hour of this kind of week has too few), "check" (one of
        today's random checks, or a second look after an odd one), or None."""
        when = datetime.fromtimestamp(now, TZ)
        day = when.date()
        wanted = self.wanted(s, day)
        if not wanted[when.hour] or nzdays.odd(day):
            return None
        with self.lock:
            self._catch_up()
            if not self._learned(nzdays.week(day), wanted)[day.weekday(), when.hour]:
                return "learn"
            if not self._learned(nzdays.week(day), wanted, but=day)[day.weekday(), when.hour]:
                return None  # learned today: a check would set today against itself
        plan = self._plan()
        if day.isoformat() in (plan.get("odd") or {}):
            return None
        done = (plan.get("checks") or {}).get(day.isoformat()) or []
        if done and done[-1]["odd"]:
            return "check" if now >= done[-1]["at"] + AGAIN else None
        return "check" if any(t <= now < t + CHECK_FOR and not any(c["at"] >= t for c in done) for t in self.check_times(s, day)) else None

    def due(self, older: float) -> bool:
        st = self._status()
        now = self.clock()
        return now - float(st.get("at") or 0) >= older and now >= float(st.get("wait_until") or 0)

    def fresh(self, older: float, client: httpx.Client | None = None) -> None:
        """Take a reading when the last one is at least this many seconds old."""
        if not self.due(older) or not self.reading.acquire(blocking=False):
            return
        try:
            self.read(client)
        except Exception as exc:  # noqa: BLE001 - kept in status.json and shown in the city view
            log.info("%s: %s", self.setting, exc)
        finally:
            self.reading.release()

    # ------------------------------------------------------------------------- the kept readings
    def _plan(self) -> dict:
        return read_json(self.folder() / "plan.json", {})

    def _status(self) -> dict:
        return read_json(self.folder() / "status.json", {})

    def _kept_days(self, kind: str) -> tuple[list[str], list[str]]:
        """The kept days that count towards this kind of week: (those since it was last found to have changed, those
        from before that)."""
        plan = self._plan()
        since = (plan.get("again") or {}).get(kind) or ""
        odd = plan.get("odd") or {}
        ok = [d for d in sorted(self.days) if d not in odd and self.reads[d][FIRST:LAST + 1].any()
              and nzdays.week(date.fromisoformat(d)) == kind and not nzdays.odd(date.fromisoformat(d))]
        return [d for d in ok if d >= since], [d for d in ok if d < since]

    def _learned(self, kind: str, wanted: np.ndarray, but: date | None = None) -> np.ndarray:
        """[weekday, hour]: whether this kind of week has its readings for that hour (from other days than but)."""
        n = np.zeros((7, 24))
        for d in self._kept_days(kind)[0]:
            if but is None or d != but.isoformat():
                n[date.fromisoformat(d).weekday()] += self.reads[d]
        return n >= wanted

    def _week(self, kind: str) -> np.ndarray:
        """A kind of week's usual figures, [weekday, hour, place]: the mean over its days of each day's mean in that
        hour. Days from before a change fill only the hours not learned again yet."""
        if kind in self.weeks:
            return self.weeks[kind]
        wide = max((t.shape[1] for t, _ in self.days.values()), default=0)
        out = np.full((7, 24, wide), np.nan)
        for days in self._kept_days(kind)[::-1]:
            total, n = np.zeros((7, 24, wide)), np.zeros((7, 24, wide))
            for d in days:
                t, c = self.days[d]
                has = c > 0
                w = date.fromisoformat(d).weekday()
                total[w, :, : t.shape[1]] += np.divide(t, c, out=np.zeros(t.shape), where=has)
                n[w, :, : t.shape[1]] += has
            out = np.divide(total, n, out=out, where=n > 0)
        self.weeks[kind] = out
        return out

    def add_line(self, at: float, figures: list) -> bool:
        """Keep a reading; False when one as late is kept already."""
        path = self.folder() / f"{self.file}-{datetime.fromtimestamp(at, TZ):%Y-%m}.jsonl"
        last = _last_line(path)
        if last and float(last.get("t") or 0) >= at:
            return False
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"t": round(at), "s": figures}, separators=(",", ":")) + "\n")
        return True

    def _catch_up(self) -> None:
        """Add up the lines written since last time (all of the last DAYS_READ days' the first time)."""
        here = str(self.folder())
        if self.where != here:
            self._forget()
            self.where = here
        first = datetime.fromtimestamp(self.clock(), TZ) - timedelta(days=DAYS_READ)
        for path in sorted(self.folder().glob(f"{self.file}-*.jsonl")):
            if path.stem[len(self.file) + 1:] < f"{first:%Y-%m}":
                continue
            done = self.seen.get(path.name, 0)
            if path.stat().st_size <= done:
                continue
            with open(path, "rb") as f:
                f.seek(done)
                more = f.read()
            more = more[: more.rfind(b"\n") + 1]  # a line still being written waits for next time
            self.seen[path.name] = done + len(more)
            self.weeks = {}
            for raw in more.splitlines():
                try:
                    row = json.loads(raw)
                    v = self.values(row["s"])
                    when = datetime.fromtimestamp(float(row["t"]), TZ)
                except (ValueError, KeyError, TypeError):
                    continue
                if self.last is None or row["t"] > self.last["t"]:
                    self.last = row
                if when >= first:
                    self._add(when, v)
        for d in [d for d in self.days if d < first.date().isoformat()]:
            del self.days[d], self.reads[d]

    def _add(self, when: datetime, v: np.ndarray) -> None:
        day = when.date().isoformat()
        total, n = self.days.get(day) or (np.zeros((24, len(v)), dtype=np.float32), np.zeros((24, len(v)), dtype=np.int16))
        if total.shape[1] < len(v):
            grow = ((0, 0), (0, len(v) - total.shape[1]))
            total, n = np.pad(total, grow), np.pad(n, grow)
        ok = ~np.isnan(v)
        total[when.hour, : len(v)][ok] += v[ok]
        n[when.hour, : len(v)][ok] += 1
        self.days[day] = (total, n)
        self.reads.setdefault(day, np.zeros(24))[when.hour] += 1

    # ------------------------------------------------------------------------- the random checks
    def check(self, client: httpx.Client | None = None, now: float | None = None) -> dict | None:
        """Take a reading and set it against the usual figures as they were before it; the check, kept in plan.json."""
        with self.lock:
            self._catch_up()
            usual = {k: self._week(k) for k in nzdays.WEEKS}
            before = self.last["t"] if self.last else 0
        self.fresh(4 * 60, client)
        with self.lock:
            self._catch_up()
            row = self.last
        if not row or row["t"] <= before:
            return None
        when = datetime.fromtimestamp(row["t"], TZ)
        day = when.date()
        got = self.judge(self.figures(row), usual[nzdays.week(day)], day.weekday(), when.hour)
        if got is None:
            return None
        got = {"at": round(now or self.clock()), "t": row["t"], **got}
        plan = self._plan()
        checks = plan.setdefault("checks", {})
        today = checks.setdefault(day.isoformat(), [])
        today.append(got)
        if sum(c["odd"] for c in today) >= 2:
            plan.setdefault("odd", {})[day.isoformat()] = got
            self._changed(plan, day)
        first = (day - timedelta(days=DAYS_READ)).isoformat()
        for part in ("checks", "odd"):
            plan[part] = {d: v for d, v in (plan.get(part) or {}).items() if d >= first}
        write_json(self.folder() / "plan.json", plan)
        with self.lock:
            self.weeks = {}
        return got

    @staticmethod
    def _changed(plan: dict, day: date) -> None:
        """Half of this kind of week's latest checked days were odd: from tomorrow it is learned again."""
        kind = nzdays.week(day)
        since = (plan.get("again") or {}).get(kind) or ""
        odd = plan["odd"]
        judged = [d for d, c in sorted(plan["checks"].items()) if d >= since and nzdays.week(date.fromisoformat(d)) == kind and (len(c) > 1 or d in odd)]
        if sum(d in odd for d in judged[-CHANGED[1]:]) >= CHANGED[0]:
            plan.setdefault("again", {})[kind] = (day + timedelta(days=1)).isoformat()

    # ------------------------------------------------------------------------- what the city view shows
    def shows(self, today: date | None = None) -> str:
        """The kind of week to show first: today's, or while nothing is kept for it the one with most days."""
        with self.lock:
            self._catch_up()
            days = {k: sum(map(len, self._kept_days(k))) for k in nzdays.WEEKS}
        now = nzdays.week(today or datetime.fromtimestamp(self.clock(), TZ).date())
        return now if days[now] or not any(days.values()) else max(days, key=lambda k: days[k])

    def progress(self, s: dict) -> list[dict]:
        """Each kind of week: how many of its hours are learned, on how many days, and whether it is this week's."""
        today = datetime.fromtimestamp(self.clock(), TZ).date()
        again = self._plan().get("again") or {}
        out = []
        with self.lock:
            self._catch_up()
            for k, name in nzdays.WEEKS.items():
                new, old = self._kept_days(k)
                can = sorted(nzdays.weekdays(k, today))
                wanted = self.wanted(s, nzdays.starts(k, today))
                got = self._learned(k, wanted)[can][:, wanted > 0]
                out.append({"id": k, "name": name, "done": int(got.sum()), "of": got.size, "days": len(new or old), "now": nzdays.week(today) == k,
                            "again": again.get(k), "next": None if nzdays.week(today) == k else nzdays.starts(k, today).isoformat()})
        return out

    def today(self, s: dict) -> dict:
        """What the app is doing about today: learning, checking, or leaving it alone, and why."""
        day = datetime.fromtimestamp(self.clock(), TZ).date()
        plan = self._plan()
        checks = (plan.get("checks") or {}).get(day.isoformat()) or []
        odd = (plan.get("odd") or {}).get(day.isoformat())
        with self.lock:
            self._catch_up()
            learned = self._learned(nzdays.week(day), self.wanted(s, day), but=day)[day.weekday()]
        reason = nzdays.odd(day)
        state = "holiday" if reason else "odd" if odd else "checking" if learned.all() else "learning"
        return {"week": nzdays.week(day), "state": state, "reason": reason, "checks": checks, "a_day": int(s.get(f"{self.setting}_checks", 4))}


def mean_of(v: np.ndarray) -> np.ndarray:
    """The mean over the first axis of what is there (not a number where nothing is)."""
    has = ~np.isnan(v)
    n = has.sum(0)
    return np.divide(np.where(has, v, 0).sum(0), n, out=np.full(v.shape[1:], np.nan), where=n > 0)


def _last_line(path: Path) -> dict | None:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 64_000))
            lines = f.read().splitlines()
        return json.loads(lines[-1]) if lines else None
    except (OSError, ValueError):
        return None
