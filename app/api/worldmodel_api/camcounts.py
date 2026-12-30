"""Counting vehicles with every camera of a New Zealand city: a usual week learned for each kind of week, then only a
few random checks a day (usualweeks.py). It runs in the cities where Start was pressed in the city view, while the
app runs, until Stop.

A reading is one round: each working NZTA camera within the city view's reach has its picture read once, one after
another, and its vehicles counted the "close" way (camtrial.py says how well that does: about 6 in 10 of those a
person can make out in daylight, most of the near ones). While a week is learned there is a round every
cam_counts_every_min minutes (30 to start with), then cam_counts_checks rounds a day at random hours (4 to start
with). Only while the sun is up, as headlights can't be counted: hours that are partly dark need one round, dark ones
none.

One picture says little (a queue at the lights, a gap), so what is shown is each hour's mean. A check adds up all the
cameras: a day looks odd when that total is a quarter or more off the usual one, or for a city with few vehicles in
view, three times what chance alone would do.

A picture spoiled by rain or mist on the glass is left out, like one that could not be read, so a wet hour isn't
taken for a quiet one (camclear.py; setting cam_counts_skip_unclear). Which ones are is worked out from the detail
kept of every picture, so a wet day is judged again once there is a clear one to compare it with.

The cameras are compared only with themselves. One that NZTA turns to look elsewhere will seem busier or quieter.

Kept under <data folder>/cities/camcounts/<city>: state.json (the city, and whether it is on), cameras.json (the
cameras, in the order their counts are kept in), counts-<YYYY-MM>.jsonl (a line per round), detail-<YYYY-MM>.jsonl
(the detail in each round's pictures: base64 of 40 bytes per camera), plan.json, status.json (what it has used) and
pictures/<camera>/<YYYY-MM-DD-HH>.jpg (one small picture per camera per hour with a round).
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import numpy as np
from worldmodel_contract import local, nzdays
from worldmodel_contract import suburbs as S

from worldmodel_api import camclear, camtrial
from worldmodel_api.usualweeks import DAYS_READ, FIRST, LAST, TZ, WEEK_DAYS, UsualWeeks, mean_of, read_json, write_json

log = logging.getLogger(__name__)

WAY = "close"
REACH = 1.25               # cameras this many times the city's radius away still count, as in the city view
LIST_DAYS = 7              # NZTA's camera list is read again this often
REFUSED_WAIT = 6 * 3600    # after a refusal (401, 403, 429), leave NZTA alone this long
LEAST = 0.5                # a round that read fewer of its cameras than this is not kept
ODD = 0.25                 # a check looks odd when its total is this far off the usual one, and ...
CHANCE = 3.0               # ... this many times the spread that chance gives (the square root of the total)
SECONDS = 1.5              # counting one picture, until there is a measured figure
SOURCE = "NZTA cameras, counted here"


def clock() -> float:
    return time.time()


def root() -> Path:
    p = local.home() / "cities" / "camcounts"
    p.mkdir(parents=True, exist_ok=True)
    return p


class Refused(Exception):
    """NZTA said no: it is left alone for a while."""


class Counts(UsualWeeks):
    """One city's cameras."""

    file, setting, every_min = "counts", "cam_counts", 30

    def __init__(self, city_id: str) -> None:
        super().__init__()
        self.city_id = city_id

    def _forget(self) -> None:
        super()._forget()
        self.rounds: dict[str, list[tuple[datetime, np.ndarray]]] = {}  # day -> its rounds as they were counted
        self.detail: dict[int, np.ndarray] = {}                # when a round was -> its pictures' detail, [camera, part]
        self.unclear: dict[str, np.ndarray] = {}               # day -> which pictures are left out, [round, camera]
        self.new: set[str] = set()                             # days with rounds not worked into the usual weeks yet
        self.skip: bool | None = None

    def folder(self) -> Path:
        p = root() / camtrial._safe(self.city_id)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def clock(self) -> float:
        return clock()

    def _get(self, name: str) -> dict:
        return read_json(self.folder() / name, {})

    def _put(self, name: str, data: dict) -> None:
        write_json(self.folder() / name, data)

    def on(self) -> bool:
        return bool(self._get("state.json").get("on"))

    # ------------------------------------------------------------------------- when
    def wanted(self, s: dict, day: date) -> np.ndarray:
        """As the road speeds, but only in daylight."""
        out = super().wanted(s, day)
        st = self._get("state.json")
        if not st:
            return out
        for h in range(FIRST, LAST + 1):
            up = [camtrial.sun_up(datetime(day.year, day.month, day.day, h, m, tzinfo=TZ).timestamp(), st["lat"], st["lon"]) for m in (0, 30, 59)]
            out[h] = 0 if not up[1] else 1 if not all(up) else out[h]
        return out

    def light(self, now: float) -> bool:
        st = self._get("state.json")
        return bool(st) and camtrial.sun_up(now, st["lat"], st["lon"])

    def why(self, s: dict, now: float) -> str | None:
        return super().why(s, now) if self.on() and self.light(now) else None

    # ------------------------------------------------------------------------- starting and stopping
    def start(self, city: dict, cams: list[dict]) -> None:
        km = S.radius_km(city.get("population")) * REACH
        self._put("state.json", {"city_id": str(city["city_id"]), "city": city.get("name"), "lat": float(city["lat"]), "lon": float(city["lon"]),
                                 "km": km, "on": True, "started": self._get("state.json").get("started") or clock()})
        self.take_list(cams)

    def stop(self) -> None:
        st = self._get("state.json")
        if st:
            self._put("state.json", dict(st, on=False))

    def take_list(self, cams: list[dict]) -> None:
        """Keep the working cameras in reach. New ones go last, so older lines still fit; one that is gone keeps its
        place and its counts."""
        st, kept = self._get("state.json"), self._get("cameras.json")
        got = {c["id"]: c for c in camtrial.pick_cameras(cams, st["lat"], st["lon"], st["km"], len(cams))}
        if not got:
            raise RuntimeError(f"No NZTA cameras with pictures within {st['km']:.0f} km of {st['city']}.")
        ids = list(kept.get("ids") or [])
        ids += [i for i in sorted(got) if i not in set(ids)]
        self._put("cameras.json", {"at": clock(), "ids": ids, "cameras": {**(kept.get("cameras") or {}), **got}, "working": sorted(got)})

    # ------------------------------------------------------------------------- a round
    def read(self, client: httpx.Client | None = None) -> bool:
        used = self._status()
        used["at"] = t0 = clock()
        own = client is None
        client = client or httpx.Client(timeout=30, headers=camtrial.UA, follow_redirects=True)
        try:
            if clock() - float(self._get("cameras.json").get("at") or 0) > LIST_DAYS * 86400:
                self._list_again(client)
            kept = self._get("cameras.json")
            working = [kept["cameras"][i] for i in kept["working"]]
            camtrial.COUNTER.load(client, used, WAY)
            got: dict[str, int] = {}
            detail: dict[str, np.ndarray] = {}
            missed: dict[str, str] = {}
            for n, cam in enumerate(working):
                if not self.on():
                    return False
                if n % 10 == 0:
                    self._put("status.json", dict(used, round={"done": n, "of": len(working)}))
                try:
                    got[cam["id"]], detail[cam["id"]] = self._one(client, cam, used)
                except (httpx.HTTPError, OSError) as exc:
                    used["failed"] = used.get("failed", 0) + 1
                    missed[cam["id"]] = "down" if isinstance(exc, camtrial.Down) else "failed"
                    log.info("camera counts %s: %s", cam["id"], exc)
            if len(got) < LEAST * len(working):
                raise ValueError(f"only {len(got)} of {len(working)} pictures could be read")
            used["missed"] = missed
            used.pop("error", None)
            used.pop("wait_until", None)
            self._put_detail(t0, [detail.get(i) for i in kept["ids"]])  # first, so that no round is seen without it
            if not self.add_line(t0, [got.get(i) for i in kept["ids"]]):
                return False
            used["readings"] = used.get("readings", 0) + 1
            used.setdefault("since", t0)
            return True
        except (httpx.HTTPError, ValueError, RuntimeError, Refused) as exc:
            used["error"] = str(exc)[:240] or exc.__class__.__name__
            if isinstance(exc, Refused):
                used["wait_until"] = clock() + REFUSED_WAIT
            raise
        finally:
            used.pop("round", None)
            self._put("status.json", used)
            camtrial.COUNTER.sessions.clear()  # a loaded model takes a few hundred MB of memory
            if own:
                client.close()

    def _one(self, client: httpx.Client, cam: dict, used: dict) -> tuple[int, np.ndarray]:
        r = client.get(cam["image"], timeout=20)
        if r.status_code in (401, 403, 429):
            raise Refused(f"NZTA refused the pictures ({r.status_code}); trying again in {REFUSED_WAIT // 3600} hours")
        r.raise_for_status()
        used["bytes_down"] = used.get("bytes_down", 0) + len(r.content)
        img = camtrial.opened(r.content)
        kinds, secs = camtrial.COUNTER.count(img, WAY)
        used["pictures"] = used.get("pictures", 0) + 1
        used["count_seconds"] = round(used.get("count_seconds", 0.0) + secs, 3)
        used["picture_bytes"] = used.get("picture_bytes", 0) + camtrial.keep_picture(self.folder(), cam["id"], copy := camtrial.small_copy(img), clock(), TZ)
        return sum(kinds.values()), camclear.detail(copy)

    def _list_again(self, client: httpx.Client) -> None:
        from worldmodel_api.cameras import CAMERAS

        cams, _err = CAMERAS._source("nzta", client)
        if cams:
            self.take_list(cams)

    # ------------------------------------------------------------------------- pictures spoiled by rain or mist
    def _put_detail(self, at: float, detail: list[np.ndarray | None]) -> np.ndarray:
        rows = np.stack([np.zeros(camclear.PARTS, dtype=np.uint8) if x is None else x for x in detail])
        with open(self.folder() / f"detail-{datetime.fromtimestamp(at, TZ):%Y-%m}.jsonl", "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"t": round(at), "d": base64.b64encode(rows.tobytes()).decode()}) + "\n")
        return rows

    def _read_detail(self) -> None:
        """The detail of the rounds that don't have theirs yet. Rounds from before it was kept take it from the
        picture kept of that hour."""
        want = {round(when.timestamp()): when for d in self.new for when, _ in self.rounds[d]}
        want = {t: w for t, w in want.items() if t not in self.detail}
        for month in sorted({f"{w:%Y-%m}" for w in want.values()}):
            try:
                lines = (self.folder() / f"detail-{month}.jsonl").read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    row = json.loads(line)
                    if row["t"] in want:
                        self.detail[row["t"]] = np.frombuffer(base64.b64decode(row["d"]), dtype=np.uint8).reshape(-1, camclear.PARTS)
                except (ValueError, KeyError, TypeError):
                    continue
        ids = self._get("cameras.json").get("ids") or []
        for t, w in want.items():
            if t in self.detail:
                continue
            rows: list[np.ndarray | None] = []
            for i in ids:
                try:
                    rows.append(camclear.detail((self.folder() / "pictures" / camtrial._safe(i) / f"{w:%Y-%m-%d-%H}.jpg").read_bytes()))
                except OSError:
                    rows.append(None)
            if rows:
                self.detail[t] = self._put_detail(t, rows)

    def _add(self, when: datetime, v: np.ndarray) -> None:
        day = when.date().isoformat()
        self.rounds.setdefault(day, []).append((when, v))
        self.new.add(day)

    def _catch_up(self) -> None:
        """As the road speeds, with the spoiled pictures left out. New rounds can change which ones those are up to
        two weeks back, so those days are added up again."""
        super()._catch_up()
        skip = bool(local.load_settings().get("cam_counts_skip_unclear", True))
        if skip != self.skip:
            self.skip = skip
            self.new = set(self.rounds)
        if not self.new:
            return
        first = (datetime.fromtimestamp(self.clock(), TZ).date() - timedelta(days=DAYS_READ)).isoformat()
        for kept in (self.rounds, self.unclear):
            for d in [d for d in kept if d < first]:
                del kept[d]
        self.new &= set(self.rounds)
        self._read_detail()
        near = self._near(self.new)
        wide = max((len(v) for rounds in self.rounds.values() for _, v in rounds), default=0)
        days = {}
        for d in self._near(near):
            rounds = self.rounds[d]
            days[d] = np.zeros((len(rounds), wide, camclear.PARTS), dtype=np.uint8)
            for i, (when, _) in enumerate(rounds):
                got = self.detail.get(round(when.timestamp()), days[d][i])[:wide]
                days[d][i, : len(got)] = got
        self.unclear.update(camclear.spoiled(days, near) if skip else {d: np.zeros(days[d].shape[:2], dtype=bool) for d in near})
        for d in near:
            self.days.pop(d, None)
            self.reads.pop(d, None)
            for (when, v), bad in zip(self.rounds[d], self.unclear[d]):
                left = np.where(bad[: len(v)], np.nan, v)
                super()._add(when, left)
                if (~np.isnan(left)).sum() < LEAST * (~np.isnan(v)).sum():
                    self.reads[d][when.hour] -= 0.5  # mostly unclear: this hour is tried again in another week, once
        self.weeks = {}
        self.new = set()

    def _near(self, days: set[str]) -> set[str]:
        """The kept days that these are compared with, themselves included."""
        return {(date.fromisoformat(d) + timedelta(days=n)).isoformat() for d in days for n in range(-camclear.NEAR, camclear.NEAR + 1)} & set(self.rounds)

    def figures(self, row: dict) -> list:
        bad = self._last_unclear()
        return [None if i < len(bad) and bad[i] else x for i, x in enumerate(row["s"])]

    def _last_unclear(self) -> np.ndarray:
        """Which cameras' pictures were left out of the latest round."""
        return self.unclear[max(self.unclear)][-1] if self.unclear else np.zeros(0, dtype=bool)

    # ------------------------------------------------------------------------- what it says
    def judge(self, figures: list, week: np.ndarray, weekday: int, hour: int) -> dict | None:
        v = np.full(week.shape[2], np.nan)
        got = self.values(figures)[: len(v)]
        v[: len(got)] = got
        group = week[slice(0, 5) if weekday < 5 else slice(5, 7), hour]
        usual = np.where(np.isnan(week[weekday, hour]), mean_of(group), week[weekday, hour])
        ok = ~np.isnan(v) & ~np.isnan(usual)
        total, normal = float(v[ok].sum()), float(usual[ok].sum())
        if normal <= 0:
            return None
        off = total / normal - 1
        return {"pct": round(100 * off), "cameras": int(ok.sum()), "odd": abs(off) >= max(ODD, CHANCE / normal**0.5)}

    def sites(self, kind: str | None = None) -> list[dict]:
        """Each camera with its usual week: vehicles in view by hour for each day of the week, under the dates in
        WEEK_DAYS. Without a kind, the one that shows(). Its average (base) is over every kind of week kept, so that
        a holiday hour can be set beside the same hour in term time."""
        kept = self._get("cameras.json")
        city, missed = self._get("state.json").get("city_id"), self._status().get("missed") or {}
        with self.lock:
            self._catch_up()
            kind = kind or self.shows()
            week = self._week(kind)
            new, old = self._kept_days(kind)
            unclear = self._last_unclear()
            left, read = np.zeros(week.shape[2], dtype=int), sum(len(x) for x in self.unclear.values())
            for x in self.unclear.values():
                left[: x.shape[1]] += x.sum(0)
            # By hour first, so a kind of week with only some hours kept doesn't pull the average to those hours.
            base = mean_of(mean_of(np.stack([mean_of(self._week(k)[:5, FIRST:LAST + 1]) for k in nzdays.WEEKS])))
        out = []
        for i, cid in enumerate(kept.get("ids") or []):
            c = kept["cameras"][cid]
            has = ~np.isnan(week[:, :, i]) if i < week.shape[2] else np.zeros((7, 24), dtype=bool)
            days = {WEEK_DAYS[w]: [round(float(x), 2) if ok else None for x, ok in zip(week[w, :, i], has[w])] for w in range(7) if has[w].any()}
            out.append({"id": f"cam:{cid}", "name": c.get("name"), "about": c.get("about"), "kind": "camera", "hourly": True, "lat": c["lat"], "lon": c["lon"],
                        "unit": "vehicles in view", "days": days, "days_kept": len(new or old), "week": kind,
                        "base": float(base[i]) if i < len(base) and base[i] > 0 else None, "source": SOURCE, "image": c.get("image"),
                        "city_id": city, "missed": missed.get(cid) or ("unclear" if i < len(unclear) and unclear[i] else None),
                        "unclear_pct": round(100 * int(left[i]) / read) if i < len(left) and read else None})
        return out

    def day(self, kind: str) -> dict[str, list[float | None]]:
        """The city's day in this kind of week: vehicles in view of an average camera in each shown hour, on weekdays
        and at the weekend."""
        with self.lock:
            self._catch_up()
            week = self._week(kind)
        out = {}
        for part, days in (("weekday", slice(0, 5)), ("weekend", slice(5, 7))):
            v = mean_of(mean_of(week[days][:, FIRST:LAST + 1]).T)
            out[part] = [None if np.isnan(x) else round(float(x), 1) for x in v]
        return out

    def state(self, s: dict) -> dict:
        st, used = self._get("state.json"), self._status()
        if not st:
            return {"state": "none"}
        cams = len(self._get("cameras.json").get("working") or [])
        with self.lock:
            self._catch_up()
            unclear, last = int(sum(x.sum() for x in self.unclear.values())), int(self._last_unclear().sum())
        disk = used.get("picture_bytes", 0) + sum(p.stat().st_size for p in self.folder().glob("*.json*"))
        return {"state": "on" if st.get("on") else "off", "started": st.get("started"), "cameras": cams, "dark": not self.light(clock()),
                "round": used.get("round") if clock() - (used.get("at") or 0) < 900 else None, "today": self.today(s), "weeks": (weeks := self.progress(s)),
                "curves": {w["id"]: self.day(w["id"]) for w in weeks if w["days"]}, "cost": cost(cams, s, used),
                "used": {k: used.get(k) for k in ("at", "since", "readings", "pictures", "failed", "bytes_down", "count_seconds", "error")} | {"disk_bytes": disk, "unclear": unclear, "unclear_last": last}}


def cost(cams: int, s: dict, used: dict | None = None) -> dict:
    """What a full day takes: rounds, pictures and minutes of counting, while learning and after."""
    used = used or {}
    each = used["count_seconds"] / used["pictures"] if used.get("pictures") else SECONDS
    every = Counts("").every(s)
    # A day has about 14 hours light enough to count; an hour is left alone once it has its readings.
    learn = 14 * max(1, round(0.75 * 3600 / every))
    check = int(s.get("cam_counts_checks", 4))
    return {"every_min": round(every / 60), "learn": {"rounds": learn, "pictures": learn * cams, "minutes": round(learn * cams * each / 60)},
            "check": {"rounds": check, "pictures": check * cams, "minutes": round(check * cams * each / 60)}}


CITIES: dict[str, Counts] = {}
_lock = threading.Lock()


def of(city_id: str) -> Counts:
    with _lock:
        return CITIES.setdefault(f"{root()}|{city_id}", Counts(city_id))


def cities() -> list[Counts]:
    """The cities with cameras kept, whether they are on or not."""
    return [of(str(st["city_id"])) for p in sorted(root().glob("*/state.json")) if (st := read_json(p, {}))]


def any_on() -> bool:
    return any(c.on() for c in cities())


def sites(kind: str | None = None) -> list[dict]:
    seen: dict[str, dict] = {}
    for c in cities():
        for x in c.sites(kind):
            seen.setdefault(x["id"], x)
    return list(seen.values())


def counted(ids: set[str]) -> dict[str, dict[str, list[bool]]]:
    """For each kind of week, which shown hours have counts from any city that counts one of these cameras, on weekdays
    and at the weekend."""
    got = [c for c in cities() if ids & {f"cam:{x}" for x in c._get("cameras.json").get("ids") or []}]
    out = {}
    for k in nzdays.WEEKS if got else ():
        days = [c.day(k) for c in got]
        out[k] = {part: [any(v is not None for v in h) for h in zip(*(d[part] for d in days))] for part in ("weekday", "weekend")}
    return out


def picture(cam_id: str, hour: str) -> Path | None:
    """The kept picture of a camera nearest to a local hour, else the latest."""
    return next((p for c in cities() if (p := camtrial.picture(cam_id, hour, c.folder()))), None)


class Runner:
    """Looks once a minute at whether a city is due a round."""

    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.now = threading.Event()

    def start(self, settings_fn) -> None:
        if self.thread and self.thread.is_alive():
            return

        def run() -> None:
            self.now.wait(60)
            while True:
                self.now.clear()
                s = settings_fn() or {}
                for c in cities() if s.get("cam_counts", True) else []:
                    try:
                        c.step(s)
                    except Exception:  # noqa: BLE001 - the next minute tries again
                        log.exception("camera counts")
                self.now.wait(60)

        self.thread = threading.Thread(target=run, daemon=True, name="camera-counts")
        self.thread.start()


RUNNER = Runner()
