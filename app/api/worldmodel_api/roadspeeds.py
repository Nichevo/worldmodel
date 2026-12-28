"""How fast New Zealand's main roads are moving now, and how that changes through the day.

NZTA's Journey Planner map reads one open file (no key) with the speed now on about 500 stretches of motorway and
state highway, made new every four minutes or so (about 1.2 MB a read). It is not read all the time:

- One usual week is learned for each kind of week (contract nzdays.py: term time, school holidays, the Christmas
  break): every road_speeds_every_min minutes (15 to start with) from 06:00 to 21:59, until each hour of each day
  of the week has its readings. Hours missed because the app was closed are learned the next week.
- After that only road_speeds_checks random hours a day (4 to start with) are read, each set against that kind of
  week's usual speeds. When an area looks odd (far more of its roads than normal well off their usual speed) it is
  read again half an hour later; odd twice makes it an odd day, so reading stops until tomorrow and the day is left
  out of the usual speeds. An ordinary day's checks are added to them.
- When half of the last ten checked days of a kind were odd, traffic has changed: that week is learned again.
- Public holidays, and the days when only some schools are back, are never read or used.

While someone looks at a city view it is read again once it is over four minutes old, whatever the day.

It is speed, not a count of vehicles: a quiet road and a steady one both show full speed. "Full speed" is the figure
NZTA itself compares with (its SpeedLimit field: often the limit, sometimes a slower usual free speed).

Kept under <data folder>/congestion/speeds: roads.json (each stretch's name, line, length and full speed, and the
order its figures are kept in; long stretches made of shorter ones are marked and left out), speeds-<YYYY-MM>.jsonl
(one line per reading: when, and km/h in that order; about 1.7 kB each), plan.json (the checks made, the odd days
found, and which weeks are being learned again) and status.json (what was read, and what it took).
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

UA = {"User-Agent": "worldmodel (personal research tool)"}
URL = "https://www.journeys.nzta.govt.nz/assets/map-data-cache/keyJourneys.json"
LINK = "https://www.journeys.nzta.govt.nz/regions/auckland/traffic-dashboard"
TZ = ZoneInfo("Pacific/Auckland")
SOURCE = "NZTA Journey Planner, live road speeds"
FRESH = 4 * 60             # while a city view is open, read again once the last read is this old
NOW_FOR = 40 * 60          # a reading older than this is no longer "now"
REFUSED_WAIT = 6 * 3600    # after a refusal (401, 403, 429), leave NZTA alone this long
FIRST, LAST = 6, 21        # the hours the city view shows (06:00 to 21:59), so the ones learned and checked
DAYS_READ = 400            # days of kept readings the usual weeks are worked out from (a year holds every kind)
OFF = 0.25                 # a stretch is well off its usual speed when driving it takes this much more or less time
ODD_SHARE = 0.2            # an area looks odd when this share of its stretches is well off, and ...
ODD_TIMES = 2.0            # ... when that is this many times the share between ordinary days at that hour
AGAIN = 30 * 60            # an odd-looking check is followed by another this much later
CHECK_FOR = 20 * 60        # a check the app missed (it was closed) is dropped after this long
CHANGED = (5, 10)          # this many odd days in the last so many checked: learn that kind of week again
AREAS = {"Auckland": (-36.85, 174.76), "Hamilton": (-37.79, 175.28), "Tauranga": (-37.69, 176.17), "Rotorua": (-38.14, 176.25),
         "Napier": (-39.5, 176.9), "New Plymouth": (-39.06, 174.08), "Palmerston North": (-40.35, 175.6), "Wellington": (-41.2, 174.85),
         "Queenstown": (-45.03, 168.7)}
AREA_LEAST = 20            # an area with fewer stretches than this is not judged
WEEK_DAYS = [f"2024-01-{d:02d}" for d in range(1, 8)]  # the dates (a Monday to a Sunday) a usual week is given under
PER = 600.0                # minutes to drive 10 km = PER / km/h: what the hourly means are taken over


def clock() -> float:
    return time.time()


def _now() -> datetime:
    return datetime.fromtimestamp(clock(), TZ)


def folder() -> Path:
    p = local.home() / "congestion" / "speeds"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _read(name: str, default):
    try:
        return json.loads((folder() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(name: str, data) -> None:
    path = folder() / name
    tmp = local.spare(path)
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    local.swap(tmp, path)


# ----------------------------------------------------------------------------- NZTA's file
def parse(doc: dict) -> tuple[float | None, dict[str, dict]]:
    """(when NZTA worked the speeds out, each stretch once) from the Journey Planner's key journeys file. A stretch
    is listed under every journey that uses it, as a list or as an object with numbered keys."""
    out: dict[str, dict] = {}
    newest = ""
    for f in doc.get("features") or []:
        links = (f.get("properties") or {}).get("JourneyLinks") or []
        for link in (links.values() if isinstance(links, dict) else links):
            p = link.get("properties") or {}
            lines = (link.get("geometry") or {}).get("coordinates") or []
            lid, now, full = p.get("LinkId"), p.get("CurrentSpeed"), p.get("SpeedLimit")
            if lid is None or str(lid) in out or not lines or not isinstance(full, (int, float)) or full <= 0:
                continue
            newest = max(newest, str(p.get("LastEstimateAt") or ""))
            out[str(lid)] = {
                "name": " ".join(str(p.get("Title") or lid).split()), "full": round(full), "km": round(float(p.get("TotalLength") or 0), 2),
                "now": round(now) if isinstance(now, (int, float)) and now > 0 else None,
                "line": [[[round(float(x), 5), round(float(y), 5)] for x, y, *_ in part] for part in lines if len(part) > 1],
            }
    try:
        at = datetime.strptime(newest, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ).timestamp()
    except ValueError:
        at = None
    return at, out


def covered(roads: dict[str, dict], near_km: float = 0.15, share: float = 0.9) -> set[str]:
    """The stretches that shorter ones going the same way already cover (NZTA lists SH1 Bombay to Khyber Pass and
    the nine pieces of it), which would be drawn and counted twice."""
    scale = np.array([111.32 * np.cos(np.radians(40)), 110.95])  # New Zealand's middle: near enough over 150 m
    cut = {}
    for i, r in roads.items():
        parts = [np.array(part, dtype=float) * scale for part in r["line"]]
        if parts:
            cut[i] = np.concatenate([p[:-1] for p in parts]), np.concatenate([p[1:] for p in parts])
    box = {i: (np.minimum(a, b).min(0) - near_km, np.maximum(a, b).max(0) + near_km) for i, (a, b) in cut.items()}
    out = set()
    for i, (a, b) in cut.items():
        steps = np.maximum(1, (np.hypot(*(b - a).T) / 0.3).astype(int))  # a point about every 300 m along it
        at = np.concatenate([(np.arange(n) + 0.5) / n for n in steps])[:, None]
        way = np.repeat(b - a, steps, axis=0)
        pts = np.repeat(a, steps, axis=0) + at * way
        way /= np.hypot(*way.T)[:, None] + 1e-9
        hit = np.zeros(len(pts), dtype=bool)
        for j, (c, d) in cut.items():
            if roads[j]["km"] >= 0.7 * roads[i]["km"]:
                continue
            idx = np.flatnonzero(((pts > box[j][0]) & (pts < box[j][1])).all(1) & ~hit)
            if not len(idx):
                continue
            seg = d - c
            size = (seg**2).sum(1) + 1e-12
            off = pts[idx][:, None] - c[None]
            u = np.clip((off * seg).sum(2) / size, 0, 1)
            near = np.sqrt(((off - u[..., None] * seg) ** 2).sum(2)) < near_km
            hit[idx] = (near & (way[idx] @ (seg / np.sqrt(size)[:, None]).T > 0.5)).any(1)
        if hit.mean() >= share:
            out.add(i)
    return out


class Speeds:
    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.reading = threading.Lock()
        self.lock = threading.RLock()
        self._forget()

    def _forget(self) -> None:
        self.where: str | None = None
        self.seen: dict[str, int] = {}                          # file -> bytes of it already added up
        self.days: dict[str, tuple[np.ndarray, np.ndarray]] = {}  # day -> (sum, count) of minutes per 10 km, [hour, stretch]
        self.reads: dict[str, np.ndarray] = {}                  # day -> readings in each hour
        self.last: dict | None = None
        self.weeks: dict[str, np.ndarray] = {}                  # kind of week -> its usual [weekday, hour, stretch]

    # ------------------------------------------------------------------------- when to read NZTA
    def start(self, settings_fn) -> None:
        if self.thread and self.thread.is_alive():
            return

        def run() -> None:
            time.sleep(45)
            while True:
                s = settings_fn() or {}
                if s.get("road_speeds", True):
                    try:
                        self.step(s)
                    except Exception:  # noqa: BLE001 - the next minute tries again
                        log.exception("road speeds")
                time.sleep(60)

        self.thread = threading.Thread(target=run, daemon=True, name="road-speeds")
        self.thread.start()

    def step(self, s: dict, now: float | None = None, client: httpx.Client | None = None) -> str | None:
        """Read NZTA's file if this is a time to learn from or to check; which of the two it was."""
        now = now or clock()
        why = self.why(s, now)
        if why == "learn":
            self.fresh(_every(s) - 30, client)
        elif why == "check":
            self.check(client, now)
        return why

    def why(self, s: dict, now: float) -> str | None:
        """What a reading now would be for: "learn" (this hour of this kind of week has too few), "check" (one of
        today's random checks, or a second look after an odd one), or None."""
        when = datetime.fromtimestamp(now, TZ)
        day = when.date()
        if not FIRST <= when.hour <= LAST or nzdays.odd(day):
            return None
        with self.lock:
            self._catch_up()
            if not self._learned(nzdays.week(day), _need(s))[day.weekday(), when.hour]:
                return "learn"
        plan = _read("plan.json", {})
        if day.isoformat() in (plan.get("odd") or {}):
            return None
        done = (plan.get("checks") or {}).get(day.isoformat()) or []
        if done and done[-1]["odd"]:
            return "check" if now >= done[-1]["at"] + AGAIN else None
        return "check" if any(t <= now < t + CHECK_FOR and not any(c["at"] >= t for c in done) for t in check_times(s, day)) else None

    def _kept_days(self, kind: str) -> tuple[list[str], list[str]]:
        """The kept days that count towards this kind of week: (those since it was last found to have changed, those
        from before that)."""
        plan = _read("plan.json", {})
        since = (plan.get("again") or {}).get(kind) or ""
        odd = plan.get("odd") or {}
        ok = [d for d in sorted(self.days) if d not in odd and self.reads[d][FIRST:LAST + 1].any()
              and nzdays.week(date.fromisoformat(d)) == kind and not nzdays.odd(date.fromisoformat(d))]
        return [d for d in ok if d >= since], [d for d in ok if d < since]

    def _learned(self, kind: str, need: int) -> np.ndarray:
        """[weekday, hour]: whether this kind of week has its readings for that hour."""
        n = np.zeros((7, 24), dtype=int)
        for d in self._kept_days(kind)[0]:
            n[date.fromisoformat(d).weekday()] += self.reads[d]
        return n >= need

    def _week(self, kind: str) -> np.ndarray:
        """A kind of week's usual minutes per 10 km, [weekday, hour, stretch]: the mean over its days of each day's
        mean in that hour. Days from before traffic changed fill only the hours not learned again yet."""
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

    # ------------------------------------------------------------------------- the random checks
    def check(self, client: httpx.Client | None = None, now: float | None = None) -> dict | None:
        """Read the file and set it against the usual speeds as they were before it; the check, kept in plan.json."""
        with self.lock:
            self._catch_up()
            usual = {k: self._week(k) for k in nzdays.WEEKS}
            before = self.last["t"] if self.last else 0
        self.fresh(FRESH, client)
        with self.lock:
            self._catch_up()
            row = self.last
        if not row or row["t"] <= before:
            return None
        when = datetime.fromtimestamp(row["t"], TZ)
        day = when.date()
        got = self.judge(row["s"], usual[nzdays.week(day)], day.weekday(), when.hour)
        if got is None:
            return None
        got = {"at": round(now or clock()), "t": row["t"], **got}
        plan = _read("plan.json", {})
        checks = plan.setdefault("checks", {})
        today = checks.setdefault(day.isoformat(), [])
        today.append(got)
        if sum(c["odd"] for c in today) >= 2:
            plan.setdefault("odd", {})[day.isoformat()] = got
            self._changed(plan, day)
        first = (day - timedelta(days=DAYS_READ)).isoformat()
        for part in ("checks", "odd"):
            plan[part] = {d: v for d, v in (plan.get(part) or {}).items() if d >= first}
        _write("plan.json", plan)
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

    def judge(self, speeds: list, week: np.ndarray, weekday: int, hour: int) -> dict | None:
        """How a reading compares with the usual speeds: the area with most stretches well off theirs, that share and
        how much longer (or less long) driving its stretches took (both per cent), and whether that is odd."""
        v = np.full(week.shape[2], np.nan)
        got = np.array([PER / x if x else np.nan for x in speeds[: len(v)]], dtype=float)
        v[: len(got)] = got
        group = week[slice(0, 5) if weekday < 5 else slice(5, 7), hour]
        usual = np.where(np.isnan(week[weekday, hour]), _mean(group), week[weekday, hour])
        kept = _read("roads.json", {})
        km = np.array([kept["roads"][i]["km"] for i in kept.get("ids") or []] + [0.0] * len(v))[: len(v)]
        best = None
        for area, idx in _areas(kept).items():
            idx = idx[idx < len(v)]
            idx = idx[~np.isnan(v[idx]) & ~np.isnan(usual[idx])]
            if len(idx) < AREA_LEAST:
                continue
            share = float((np.abs(v[idx] / usual[idx] - 1) >= OFF).mean())
            limit = max(ODD_SHARE, ODD_TIMES * _between(group[:, idx]))
            if best is None or share / limit > best[0]:
                w = km[idx]
                best = share / limit, {"area": area, "share": round(100 * share), "odd": share >= limit,
                                       "pct": round(100 * (float((v[idx] * w).sum() / (usual[idx] * w).sum()) - 1)) if w.sum() else 0}
        return best[1] if best else None

    def due(self, older: float) -> bool:
        st = _read("status.json", {})
        now = clock()
        return now - float(st.get("at") or 0) >= older and now >= float(st.get("wait_until") or 0)

    def fresh(self, older: float = FRESH, client: httpx.Client | None = None) -> None:
        """Read NZTA's file when the last read is at least this many seconds old."""
        if not self.due(older) or not self.reading.acquire(blocking=False):
            return
        try:
            self.read(client)
        except Exception as exc:  # noqa: BLE001 - kept in status.json and shown in the city view
            log.info("road speeds: %s", exc)
        finally:
            self.reading.release()

    def fresh_soon(self) -> None:
        if self.due(FRESH):
            threading.Thread(target=self.fresh, daemon=True, name="road-speeds-now").start()

    def read(self, client: httpx.Client | None = None) -> bool:
        """Read the file once and keep its speeds; False when NZTA has nothing newer."""
        st = _read("status.json", {})
        st["at"] = clock()
        own = client is None
        client = client or httpx.Client(timeout=40, headers=UA, follow_redirects=True)
        try:
            head = {"If-Modified-Since": st["modified"]} if st.get("modified") else {}
            r = client.get(URL, headers=head)
            st["bytes_down"] = int(st.get("bytes_down") or 0) + r.num_bytes_downloaded
            if r.status_code == 304:
                st.pop("error", None)
                return False
            if r.status_code in (401, 403, 429):
                st["wait_until"] = clock() + REFUSED_WAIT
            r.raise_for_status()
            at, got = parse(r.json())
            if not got or at is None:
                raise ValueError("NZTA's file held no road speeds (its layout may have changed)")
            st["modified"] = r.headers.get("last-modified")
            new = self._keep(at, got)
            if new:
                st["readings"] = int(st.get("readings") or 0) + 1
                st.setdefault("since", at)
            st.pop("error", None)
            st.pop("wait_until", None)
            return new
        except (httpx.HTTPError, ValueError) as exc:
            st["error"] = f"{exc.__class__.__name__}: {str(exc)[:200]}"
            raise
        finally:
            _write("status.json", st)
            if own:
                client.close()

    def _keep(self, at: float, got: dict[str, dict]) -> bool:
        kept = _read("roads.json", {})
        ids: list[str] = list(kept.get("ids") or [])
        ids += [i for i in got if i not in set(ids)]  # new stretches go last, so older lines still fit
        roads = dict(kept.get("roads") or {})
        roads.update({i: {k: v for k, v in g.items() if k != "now"} for i, g in got.items()})
        if ids != kept.get("ids") or roads != kept.get("roads"):
            same = {i: r["line"] for i, r in roads.items()} == {i: r["line"] for i, r in (kept.get("roads") or {}).items()}
            _write("roads.json", {"ids": ids, "roads": roads, "covered": kept.get("covered") if same else sorted(covered(roads))})
        path = folder() / f"speeds-{datetime.fromtimestamp(at, TZ):%Y-%m}.jsonl"
        last = _last_line(path)
        if last and float(last.get("t") or 0) >= at:
            return False
        line = json.dumps({"t": round(at), "s": [(got.get(i) or {}).get("now") for i in ids]}, separators=(",", ":"))
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
        return True

    # ------------------------------------------------------------------------- the kept readings
    def _catch_up(self) -> None:
        """Add up the lines written since last time (all of the last two months' the first time)."""
        here = str(folder())
        if self.where != here:
            self._forget()
            self.where = here
        first = _now() - timedelta(days=DAYS_READ)
        for path in sorted(folder().glob("speeds-*.jsonl")):
            if path.stem[7:] < f"{first:%Y-%m}":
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
                    v = np.array([x if x else np.nan for x in row["s"]], dtype=np.float64)
                    when = datetime.fromtimestamp(float(row["t"]), TZ)
                except (ValueError, KeyError, TypeError):
                    continue
                if self.last is None or row["t"] > self.last["t"]:
                    self.last = row
                if when < first:
                    continue
                self._add(when, PER / v)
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
        self.reads.setdefault(day, np.zeros(24, dtype=int))[when.hour] += 1

    def sites(self, near=None, kind: str | None = None) -> list[dict]:
        """Each stretch with its speed now and its usual week: minutes per 10 km by hour for each day of the week, under
        the dates in WEEK_DAYS. near(line) picks the stretches; without a kind, it is the one that shows()."""
        kept = _read("roads.json", {})
        twice = set(kept.get("covered") or [])
        with self.lock:
            self._catch_up()
            kind = kind or self.shows()
            week = self._week(kind)
            new, old = self._kept_days(kind)
            last = self.last if self.last and clock() - self.last["t"] < NOW_FOR else {"t": None, "s": []}
            out = []
            for i, rid in enumerate(kept.get("ids") or []):
                r = kept["roads"].get(rid)
                if not r or not r["line"] or rid in twice or (near and not near(r["line"])):
                    continue
                days = {}
                if i < week.shape[2]:
                    has = ~np.isnan(week[:, :, i])
                    days = {WEEK_DAYS[w]: [float(x) if ok else None for x, ok in zip(week[w, :, i], has[w])] for w in range(7) if has[w].any()}
                part = max(r["line"], key=len)
                mid = part[len(part) // 2]
                out.append({"id": f"spd:{rid}", "name": r["name"], "about": f"{r['km']:g} km", "kind": "speed", "hourly": True,
                            "lat": mid[1], "lon": mid[0], "unit": "km/h", "days": days, "days_kept": len(new or old), "week": kind, "source": SOURCE,
                            "km": r["km"], "full": r["full"], "now": last["s"][i] if i < len(last["s"]) else None, "now_at": last["t"], "line": r["line"]})
            return out

    def shows(self, today: date | None = None) -> str:
        """The kind of week to show first: today's, or while nothing is kept for it the one with most days."""
        with self.lock:
            self._catch_up()
            days = {k: sum(map(len, self._kept_days(k))) for k in nzdays.WEEKS}
        now = nzdays.week(today or _now().date())
        return now if days[now] or not any(days.values()) else max(days, key=lambda k: days[k])

    def slower(self, kind: str, sites: list[dict]) -> dict[str, list[float | None]]:
        """How much longer driving every one of these stretches takes than at full speed in each shown hour of this kind
        of week, per cent, on weekdays and at the weekend."""
        ids = {i: n for n, i in enumerate(_read("roads.json", {}).get("ids") or [])}
        with self.lock:
            self._catch_up()
            week = self._week(kind)
        idx, km, full = (np.array([(ids[s["id"][4:]], s["km"], s["full"]) for s in sites] or np.zeros((0, 3)), dtype=float).T)
        ok = idx < week.shape[2]
        idx, km, full = idx[ok].astype(int), km[ok], full[ok]
        out = {}
        for part, days in (("weekday", slice(0, 5)), ("weekend", slice(5, 7))):
            v = _mean(week[days][:, FIRST:LAST + 1][:, :, idx])
            has = ~np.isnan(v)
            took, free = np.where(has, v * km, 0).sum(1), (has * km * PER / full).sum(1)
            out[part] = [round(100 * (t / f - 1), 1) if f else None for t, f in zip(took.tolist(), free.tolist())]
        return out

    def progress(self, s: dict) -> list[dict]:
        """Each kind of week: how many of its hours are learned, on how many days, and whether it is this week's."""
        today = _now().date()
        again = _read("plan.json", {}).get("again") or {}
        out = []
        with self.lock:
            self._catch_up()
            for k, name in nzdays.WEEKS.items():
                new, old = self._kept_days(k)
                can = sorted(nzdays.weekdays(k, today))
                got = self._learned(k, _need(s))[can, FIRST:LAST + 1]
                out.append({"id": k, "name": name, "done": int(got.sum()), "of": got.size, "days": len(new or old), "now": nzdays.week(today) == k,
                            "again": again.get(k), "next": None if nzdays.week(today) == k else nzdays.starts(k, today).isoformat()})
        return out

    def today(self, s: dict) -> dict:
        """What the app is doing about today: learning, checking, or leaving it alone, and why."""
        when = _now()
        day = when.date()
        plan = _read("plan.json", {})
        checks = (plan.get("checks") or {}).get(day.isoformat()) or []
        odd = (plan.get("odd") or {}).get(day.isoformat())
        with self.lock:
            self._catch_up()
            learned = self._learned(nzdays.week(day), _need(s))[day.weekday(), FIRST:LAST + 1]
        reason = nzdays.odd(day)
        state = "holiday" if reason else "odd" if odd else "checking" if learned.all() else "learning"
        return {"week": nzdays.week(day), "state": state, "reason": reason, "checks": checks, "a_day": int(s.get("road_speeds_checks", 4))}

    def status(self) -> dict:
        st = _read("status.json", {})
        disk = sum(p.stat().st_size for p in folder().glob("*") if p.is_file())
        return {k: st.get(k) for k in ("at", "since", "readings", "bytes_down", "error")} | {"disk_bytes": disk}


def _every(s: dict) -> float:
    return max(5.0, float(s.get("road_speeds_every_min") or 15)) * 60


def _need(s: dict) -> int:
    """Readings an hour needs before it counts as learned: three of the four that every 15 minutes gives."""
    return max(1, round(0.75 * 3600 / _every(s)))


def check_times(s: dict, day: date) -> list[float]:
    """The day's random check times: the same all day, however often the app restarts. They fall around the half
    hour, as the usual speed they are set against is the whole hour's."""
    pick = random.Random(day.isoformat())
    n = min(LAST - FIRST + 1, max(0, int(s.get("road_speeds_checks", 4))))
    return [datetime(day.year, day.month, day.day, h, pick.randint(15, 35), tzinfo=TZ).timestamp() for h in sorted(pick.sample(range(FIRST, LAST + 1), n))]


def _areas(kept: dict) -> dict[str, np.ndarray]:
    """Which stretches (by their place in ids) are round each of AREAS: the nearest, within 80 km."""
    names, at = list(AREAS), np.array(list(AREAS.values()))
    out: dict[str, list[int]] = {}
    twice = set(kept.get("covered") or [])
    for i, rid in enumerate(kept.get("ids") or []):
        line = kept["roads"][rid]["line"]
        if rid in twice or not line:
            continue
        lon, lat = line[0][len(line[0]) // 2]
        km = np.hypot((at[:, 0] - lat) * 110.95, (at[:, 1] - lon) * 111.32 * np.cos(np.radians(lat)))
        if km.min() <= 80:
            out.setdefault(names[int(km.argmin())], []).append(i)
    return {k: np.array(v) for k, v in out.items()}


def _mean(v: np.ndarray) -> np.ndarray:
    """The mean over the first axis of what is there (not a number where nothing is)."""
    has = ~np.isnan(v)
    n = has.sum(0)
    return np.divide(np.where(has, v, 0).sum(0), n, out=np.full(v.shape[1:], np.nan), where=n > 0)


def _between(group: np.ndarray) -> float:
    """How large a share of stretches is well off on an ordinary day: each day of the group [day, stretch] set against
    the mean of its other days."""
    got = []
    for d in range(len(group)):
        others = _mean(np.delete(group, d, axis=0))
        ok = ~np.isnan(others) & ~np.isnan(group[d])
        if ok.any():
            got.append(float((np.abs(group[d][ok] / others[ok] - 1) >= OFF).mean()))
    return sum(got) / len(got) if got else 0.0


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


SPEEDS = Speeds()
