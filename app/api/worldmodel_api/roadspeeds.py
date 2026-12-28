"""How fast New Zealand's main roads are moving now, and how that changes through the day.

NZTA's Journey Planner map reads one open file (no key) with the speed now on about 500 stretches of motorway and
state highway, made new every four minutes or so. While the app runs it is read every road_speeds_every_min minutes
(15 to start with; about 1.2 MB a read) and each stretch's speed is kept, so its usual speed at each hour of a
weekday or weekend day builds up. While someone looks at a city view it is read again once it is over four minutes old.

It is speed, not a count of vehicles: a quiet road and a steady one both show full speed. "Full speed" is the figure
NZTA itself compares with (its SpeedLimit field: often the limit, sometimes a slower usual free speed).

Kept under <data folder>/congestion/speeds: roads.json (each stretch's name, line, length and full speed, and the
order its figures are kept in; long stretches made of shorter ones are marked and left out), speeds-<YYYY-MM>.jsonl (one line per reading: when, and km/h in that order; about 5 MB
a month) and status.json (what was read, and what it took).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import numpy as np
from worldmodel_contract import local

log = logging.getLogger(__name__)

UA = {"User-Agent": "worldmodel (personal research tool)"}
URL = "https://www.journeys.nzta.govt.nz/assets/map-data-cache/keyJourneys.json"
LINK = "https://www.journeys.nzta.govt.nz/regions/auckland/traffic-dashboard"
TZ = ZoneInfo("Pacific/Auckland")
SOURCE = "NZTA Journey Planner, live road speeds"
FRESH = 4 * 60             # while a city view is open, read again once the last read is this old
NOW_FOR = 40 * 60          # a reading older than this is no longer "now"
REFUSED_WAIT = 6 * 3600    # after a refusal (401, 403, 429), leave NZTA alone this long
DAYS_READ = 62             # days of kept readings the hourly figures are worked out from
PER = 600.0                # minutes to drive 10 km = PER / km/h: what the hourly means are taken over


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
        self.lock = threading.Lock()
        self._forget()

    def _forget(self) -> None:
        self.where: str | None = None
        self.seen: dict[str, int] = {}                          # file -> bytes of it already added up
        self.days: dict[str, tuple[np.ndarray, np.ndarray]] = {}  # day -> (sum, count) of minutes per 10 km, [hour, stretch]
        self.last: dict | None = None

    # ------------------------------------------------------------------------- reading NZTA
    def start(self, settings_fn) -> None:
        if self.thread and self.thread.is_alive():
            return

        def run() -> None:
            time.sleep(45)
            while True:
                s = settings_fn() or {}
                every = max(5.0, float(s.get("road_speeds_every_min") or 15)) * 60
                if s.get("road_speeds", True):
                    self.fresh(every - 30)
                time.sleep(60)

        self.thread = threading.Thread(target=run, daemon=True, name="road-speeds")
        self.thread.start()

    def due(self, older: float) -> bool:
        st = _read("status.json", {})
        now = time.time()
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
        st["at"] = time.time()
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
                st["wait_until"] = time.time() + REFUSED_WAIT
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
        first = datetime.now(TZ) - timedelta(days=DAYS_READ)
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
            del self.days[d]

    def _add(self, when: datetime, v: np.ndarray) -> None:
        day = when.date().isoformat()
        total, n = self.days.get(day) or (np.zeros((24, len(v))), np.zeros((24, len(v)), dtype=np.int32))
        if total.shape[1] < len(v):
            grow = ((0, 0), (0, len(v) - total.shape[1]))
            total, n = np.pad(total, grow), np.pad(n, grow)
        ok = ~np.isnan(v)
        total[when.hour, : len(v)][ok] += v[ok]
        n[when.hour, : len(v)][ok] += 1
        self.days[day] = (total, n)

    def sites(self, near=None) -> list[dict]:
        """Each stretch with its speed now and its minutes per 10 km by hour of each kept day; near(line) picks them."""
        kept = _read("roads.json", {})
        twice = set(kept.get("covered") or [])
        with self.lock:
            self._catch_up()
            last = self.last if self.last and time.time() - self.last["t"] < NOW_FOR else {"t": None, "s": []}
            out = []
            for i, rid in enumerate(kept.get("ids") or []):
                r = kept["roads"].get(rid)
                if not r or not r["line"] or rid in twice or (near and not near(r["line"])):
                    continue
                days = {}
                for d in sorted(self.days):
                    total, n = self.days[d]
                    if i < n.shape[1] and n[:, i].any():
                        days[d] = [float(total[h, i] / n[h, i]) if n[h, i] else None for h in range(24)]
                part = max(r["line"], key=len)
                mid = part[len(part) // 2]
                out.append({"id": f"spd:{rid}", "name": r["name"], "about": f"{r['km']:g} km", "kind": "speed", "hourly": True,
                            "lat": mid[1], "lon": mid[0], "unit": "km/h", "days": days, "source": SOURCE, "km": r["km"], "full": r["full"],
                            "now": last["s"][i] if i < len(last["s"]) else None, "now_at": last["t"], "line": r["line"]})
            return out

    def status(self) -> dict:
        st = _read("status.json", {})
        disk = sum(p.stat().st_size for p in folder().glob("*") if p.is_file())
        return {k: st.get(k) for k in ("at", "since", "readings", "bytes_down", "error")} | {"disk_bytes": disk}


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
