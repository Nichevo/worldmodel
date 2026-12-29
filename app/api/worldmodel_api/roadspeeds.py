"""How fast New Zealand's main roads are moving now, and how that changes through the day.

NZTA's Journey Planner map reads one open file (no key) with the speed now on about 500 stretches of motorway and
state highway, made new every four minutes or so (about 1.2 MB a read). It is not read all the time: one usual week is
learned for each kind of week (a read every road_speeds_every_min minutes, 15 to start with), then only
road_speeds_checks random hours a day (4 to start with) are read, to find odd days and changes (usualweeks.py). An area
looks odd when far more of its roads than normal are well off their usual speed.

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
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx
import numpy as np
from worldmodel_contract import local

from worldmodel_api.usualweeks import AGAIN, FIRST, LAST, TZ, WEEK_DAYS, UsualWeeks, mean_of, read_json, write_json  # noqa: F401

log = logging.getLogger(__name__)

UA = {"User-Agent": "worldmodel (personal research tool)"}
URL = "https://www.journeys.nzta.govt.nz/assets/map-data-cache/keyJourneys.json"
LINK = "https://www.journeys.nzta.govt.nz/regions/auckland/traffic-dashboard"
SOURCE = "NZTA Journey Planner, live road speeds"
FRESH = 4 * 60             # while a city view is open, read again once the last read is this old
NOW_FOR = 40 * 60          # a reading older than this is no longer "now"
REFUSED_WAIT = 6 * 3600    # after a refusal (401, 403, 429), leave NZTA alone this long
OFF = 0.25                 # a stretch is well off its usual speed when driving it takes this much more or less time
ODD_SHARE = 0.2            # an area looks odd when this share of its stretches is well off, and ...
ODD_TIMES = 2.0            # ... when that is this many times the share between ordinary days at that hour
AREAS = {"Auckland": (-36.85, 174.76), "Hamilton": (-37.79, 175.28), "Tauranga": (-37.69, 176.17), "Rotorua": (-38.14, 176.25),
         "Napier": (-39.5, 176.9), "New Plymouth": (-39.06, 174.08), "Palmerston North": (-40.35, 175.6), "Wellington": (-41.2, 174.85),
         "Queenstown": (-45.03, 168.7)}
AREA_LEAST = 20            # an area with fewer stretches than this is not judged
PER = 600.0                # minutes to drive 10 km = PER / km/h: what the hourly means are taken over


def clock() -> float:
    return time.time()


def folder() -> Path:
    p = local.home() / "congestion" / "speeds"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _read(name: str, default):
    return read_json(folder() / name, default)


def _write(name: str, data) -> None:
    write_json(folder() / name, data)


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


class Speeds(UsualWeeks):
    file, setting = "speeds", "road_speeds"

    def __init__(self) -> None:
        super().__init__()
        self.thread: threading.Thread | None = None

    def folder(self) -> Path:
        return folder()

    def clock(self) -> float:
        return clock()

    def values(self, figures: list) -> np.ndarray:
        """Minutes per 10 km."""
        return PER / np.array([x if x else np.nan for x in figures], dtype=np.float64)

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

    def judge(self, speeds: list, week: np.ndarray, weekday: int, hour: int) -> dict | None:
        """How a reading compares with the usual speeds: the area with most stretches well off theirs, that share and
        how much longer (or less long) driving its stretches took (both per cent), and whether that is odd."""
        v = np.full(week.shape[2], np.nan)
        got = np.array([PER / x if x else np.nan for x in speeds[: len(v)]], dtype=float)
        v[: len(got)] = got
        group = week[slice(0, 5) if weekday < 5 else slice(5, 7), hour]
        usual = np.where(np.isnan(week[weekday, hour]), mean_of(group), week[weekday, hour])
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

    def fresh(self, older: float = FRESH, client: httpx.Client | None = None) -> None:
        super().fresh(older, client)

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
        return self.add_line(at, [(got.get(i) or {}).get("now") for i in ids])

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
            v = mean_of(week[days][:, FIRST:LAST + 1][:, :, idx])
            has = ~np.isnan(v)
            took, free = np.where(has, v * km, 0).sum(1), (has * km * PER / full).sum(1)
            out[part] = [round(100 * (t / f - 1), 1) if f else None for t, f in zip(took.tolist(), free.tolist())]
        return out

    def status(self) -> dict:
        st = _read("status.json", {})
        disk = sum(p.stat().st_size for p in folder().glob("*") if p.is_file())
        return {k: st.get(k) for k in ("at", "since", "readings", "bytes_down", "error")} | {"disk_bytes": disk}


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


def _between(group: np.ndarray) -> float:
    """How large a share of stretches is well off on an ordinary day: each day of the group [day, stretch] set against
    the mean of its other days."""
    got = []
    for d in range(len(group)):
        others = mean_of(np.delete(group, d, axis=0))
        ok = ~np.isnan(others) & ~np.isnan(group[d])
        if ok.any():
            got.append(float((np.abs(group[d][ok] / others[ok] - 1) >= OFF).mean()))
    return sum(got) / len(got) if got else 0.0


SPEEDS = Speeds()
