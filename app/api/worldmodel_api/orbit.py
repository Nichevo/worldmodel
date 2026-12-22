"""The Space page's Earth orbit tab: how close orbit is to a debris chain reaction (Kessler syndrome).

    catalogue   CelesTrak's satellite catalogue (source celestrak_satcat, already downloaded every
                four weeks into <data folder>/raw/celestrak_satcat/<month>/<time>/satcat.csv). From it:
                every object still in orbit by height (50 km steps), objects in orbit at each year's
                end, the biggest breakups (debris grouped by the launch it came from), and objects
                added vs objects that fell back each year. Worked out again when a newer file lands.
    approaches  CelesTrak SOCRATES Plus: every close approach (within 5 km) between a working
                satellite and any other object in the next 7 days, worked out by CelesTrak three
                times a day. The whole list (about 20 MB, sort-minRange.csv) is read at most once
                a day (Settings > Maps > "Close approaches in orbit"); only a summary and the closest
                and riskiest 40 are kept, in <data folder>/space/approaches.json, plus one line a day
                in approaches_days.jsonl so the tab can say whether this week is busier than usual.
    typed in    contract space_orbit.yaml: what broke up and why, ESA's yearly health index and
                the danger zone heights.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import statistics
import threading
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

from worldmodel_contract import catalogue, local

log = logging.getLogger(__name__)

SOURCE = "celestrak_satcat"
SOCRATES = "https://celestrak.org/SOCRATES/sort-minRange.csv"
UA = {"User-Agent": "worldmodel (personal research tool)"}
STEP = 50          # km per height band
TOP_KM = 2000      # the shelf chart stops here (low Earth orbit)
KEEP_TOP = 40      # approaches kept for each table
EVERY_HOURS = 20   # read SOCRATES at most this often
DAYS_KEPT = 400
WORKING = {"+", "P", "B", "S", "X"}   # CelesTrak operational status codes counted as working
FORMATION_KMS = 0.1  # pairs passing slower than this are flying together (docked or in formation), not near misses


def _kind(typ: str) -> str:
    t = typ.strip().upper()
    return "payload" if t.startswith("PAY") else "rocket_body" if t.startswith("R/B") else "debris" if t.startswith("DEB") else "unknown"


def _day(s: str) -> date | None:
    try:
        return date.fromisoformat(s.strip()[:10])
    except ValueError:
        return None


def _num(s: str) -> float | None:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def typed() -> dict:
    return catalogue._yaml("space_orbit.yaml")


# ----------------------------------------------------------------------------- the catalogue
def satcat_file(home: Path | None = None) -> Path | None:
    """The newest satcat.csv the refresh saved (or one dropped in var/manual/celestrak_satcat)."""
    home = home or local.home()
    found = [p for p in (home / "raw" / SOURCE).glob("*/*/satcat*.csv") if p.parent.parent.name != "_incoming"]
    found += list((home / "manual" / SOURCE).glob("satcat*.csv"))
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def catalogue_numbers(text: str, today: date, info: dict | None = None) -> dict:
    """Everything the tab draws from the catalogue. Objects orbiting something other than Earth
    (ORBIT_CENTER not EA) are left out."""
    info = info or {}
    reader = csv.DictReader(io.StringIO(text))
    zone = info.get("zone") or {"low": 650, "high": 1000}
    listed = {b["launch"]: b for b in info.get("breakups") or []}
    counts: Counter = Counter()
    bands: dict[int, Counter] = defaultdict(Counter)
    higher: Counter = Counter()
    spans: list[tuple[str, int, int | None]] = []
    added: Counter = Counter()
    fell: Counter = Counter()
    pieces: Counter = Counter()
    up: Counter = Counter()
    names: dict[str, str] = {}
    first_year = today.year
    for r in reader:
        if (r.get("ORBIT_CENTER") or "EA").strip().upper() not in ("EA", ""):
            continue
        start = _day(r.get("LAUNCH_DATE") or "")
        if not start:
            continue
        decay = _day(r.get("DECAY_DATE") or "")
        kind = _kind(r.get("OBJECT_TYPE") or "")
        launch = (r.get("OBJECT_ID") or "").strip()[:8]
        first_year = min(first_year, start.year)
        spans.append((kind, start.year, decay.year if decay else None))
        added[start.year] += 1
        if decay:
            fell[decay.year] += 1
        if kind == "debris":
            pieces[launch] += 1
            if not decay:
                up[launch] += 1
        elif launch and (launch not in names or kind == "payload" and r.get("OBJECT_ID", "").strip().endswith("A")):
            names[launch] = (r.get("OBJECT_NAME") or "").strip()
        if decay:
            continue
        status = (r.get("OPS_STATUS_CODE") or "").strip().upper()
        part = ("working" if status in WORKING else "dead") if kind == "payload" else kind
        counts[part] += 1
        apo, peri = _num(r.get("APOGEE") or ""), _num(r.get("PERIGEE") or "")
        if apo is None or peri is None:
            continue
        mean = (apo + peri) / 2
        if mean < TOP_KM:
            bands[int(max(mean, 0) // STEP) * STEP][part] += 1
        else:
            higher["geo" if 35000 <= mean <= 36600 else "middle" if mean < 35000 else "beyond"] += 1
    cols = ("working", "dead", "rocket_body", "debris")
    shelf = [[lo, *(bands[lo][c] for c in cols)] for lo in sorted(bands) if sum(bands[lo].values()) and lo >= 150]
    unknown_in = {lo: bands[lo]["unknown"] for lo in bands}
    for row in shelf:  # the few objects of unknown type count with the dead satellites
        row[2] += unknown_in.get(row[0], 0)
    in_zone = [r for r in shelf if zone["low"] <= r[0] < zone["high"]]
    z_working = sum(r[1] for r in in_zone)
    z_junk = sum(r[2] + r[3] + r[4] for r in in_zone)
    history = []
    for y in range(max(first_year, 1957), today.year + 1):
        c = Counter(k for k, s, d in spans if s <= y and (d is None or d > y))
        history.append([y, c["payload"], c["rocket_body"], c["debris"]])
    breakups = []
    for launch, n in pieces.most_common(25):
        b = listed.get(launch) or {}
        breakups.append({"launch": launch, "what": b.get("what") or names.get(launch) or launch, "year": b.get("year"),
                         "cause": b.get("cause") or None, "kind": b.get("kind") or None, "pieces": n, "still_up": up[launch]})
    first_ins = today.year - 14
    return {
        "today": today.isoformat(),
        "in_orbit": {"satellites": counts["working"] + counts["dead"], "working": counts["working"], "dead": counts["dead"] + counts["unknown"],
                     "rocket_bodies": counts["rocket_body"], "debris": counts["debris"],
                     "total": sum(counts.values())},
        "higher": dict(higher),
        "step_km": STEP,
        "shelf": shelf,
        "zone": {"low": zone["low"], "high": zone["high"], "working": z_working, "junk": z_junk,
                 "ratio": round(z_junk / z_working, 1) if z_working else None},
        "history": history,
        "breakups": breakups,
        "ins_outs": [[y, added[y], fell[y]] for y in range(first_ins, today.year + 1)],
    }


# ----------------------------------------------------------------------------- close approaches
def approach_rows(lines: Iterable[str]) -> dict:
    """SOCRATES' CSV (NORAD_CAT_ID_1, OBJECT_NAME_1, DSE_1, NORAD_CAT_ID_2, OBJECT_NAME_2, DSE_2, TCA,
    TCA_RANGE km, TCA_RELATIVE_SPEED km/s, MAX_PROB, DILUTION) into a summary and the top rows.
    MAX_PROB is the worst case (the chance if the positions were as unsure as makes it highest)."""
    reader = csv.DictReader(lines)
    total = formation = km1 = m100 = with_debris = 0
    first = last = None
    by_prob: list[list] = []
    by_range: list[list] = []
    starlink = 0
    for r in reader:
        rng, speed, prob = _num(r.get("TCA_RANGE")), _num(r.get("TCA_RELATIVE_SPEED")), _num(r.get("MAX_PROB"))
        tca = (r.get("TCA") or "").strip()
        if rng is None or not tca:
            continue
        if speed is not None and speed < FORMATION_KMS:
            formation += 1
            continue
        total += 1
        first = tca if first is None or tca < first else first
        last = tca if last is None or tca > last else last
        km1 += rng < 1
        m100 += rng < 0.1
        n1, n2 = (r.get("OBJECT_NAME_1") or "").strip(), (r.get("OBJECT_NAME_2") or "").strip()
        with_debris += (" DEB" in n2 or " R/B" in n2 or " DEB" in n1 or " R/B" in n1)
        starlink += n1.startswith("STARLINK") or n2.startswith("STARLINK")
        row = [tca, r.get("NORAD_CAT_ID_1"), n1, r.get("NORAD_CAT_ID_2"), n2, rng, speed, prob]
        if len(by_range) < KEEP_TOP:  # the file is sorted by miss distance already
            by_range.append(row)
        if prob is not None:
            by_prob.append(row)
            if len(by_prob) > 4 * KEEP_TOP:
                by_prob.sort(key=lambda x: -x[7])
                del by_prob[KEEP_TOP:]
    by_prob.sort(key=lambda x: -x[7])
    return {"total": total, "within_1km": km1, "within_100m": m100, "with_debris": with_debris, "with_starlink": starlink,
            "formation": formation, "first": first, "last": last, "by_prob": by_prob[:KEEP_TOP], "by_range": by_range}


class Approaches:
    def __init__(self, folder: Path | None = None, fetch_lines: Callable[[str], Iterable[str]] | None = None) -> None:
        self.folder = folder
        self.fetch_lines = fetch_lines or self._lines
        self.lock = threading.Lock()
        self.job: dict = {"state": "idle"}

    def _dir(self) -> Path:
        return self.folder or local.home() / "space"

    @staticmethod
    def _lines(url: str) -> Iterable[str]:
        import httpx

        with httpx.Client(timeout=120, headers=UA, follow_redirects=True) as client, client.stream("GET", url) as r:
            r.raise_for_status()
            yield from r.iter_lines()

    def saved(self) -> dict | None:
        try:
            return json.loads((self._dir() / "approaches.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def days(self) -> list[dict]:
        out = []
        try:
            for line in (self._dir() / "approaches_days.jsonl").read_text(encoding="utf-8").splitlines():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
        except OSError:
            pass
        return out

    def due(self) -> bool:
        have = self.saved()
        try:
            return datetime.now(UTC) - datetime.fromisoformat(have["fetched"]) > timedelta(hours=EVERY_HOURS)
        except (TypeError, KeyError, ValueError):
            return True

    def run(self) -> None:
        try:
            got = approach_rows(self.fetch_lines(SOCRATES))
            if not got["total"]:
                raise ValueError("the list was empty; its columns may have changed")
            now = datetime.now(UTC)
            got["fetched"] = now.isoformat(timespec="seconds")
            d = self._dir()
            d.mkdir(parents=True, exist_ok=True)
            tmp = local.spare(d / "approaches.json")
            tmp.write_text(json.dumps(got, separators=(",", ":")), encoding="utf-8")
            local.swap(tmp, d / "approaches.json")
            keep = [x for x in self.days() if x.get("day") != now.date().isoformat()][-(DAYS_KEPT - 1):]
            keep.append({"day": now.date().isoformat(), "total": got["total"], "within_1km": got["within_1km"],
                         "within_100m": got["within_100m"], "with_debris": got["with_debris"]})
            (d / "approaches_days.jsonl").write_text("".join(json.dumps(x) + "\n" for x in keep), encoding="utf-8")
            with self.lock:
                self.job = {"state": "done"}
        except Exception as exc:  # noqa: BLE001 - shown on the tab, the old copy stays
            log.warning("SOCRATES close approaches not read: %s", exc)
            with self.lock:
                self.job = {"state": "failed", "error": f"CelesTrak's close approach list could not be read ({exc.__class__.__name__}: {exc})"[:300]}

    def start(self) -> dict:
        with self.lock:
            if self.job.get("state") == "running":
                return dict(self.job)
            self.job = {"state": "running"}
        threading.Thread(target=self.run, daemon=True, name="socrates").start()
        return {"state": "running"}

    def summary(self, on: bool) -> dict:
        have = self.saved()
        with self.lock:
            job = dict(self.job)
        if on and self.due() and job.get("state") != "running":
            job = self.start()
        days = self.days()
        past = [x["total"] for x in days[:-1] if x.get("total")]
        usual = round(statistics.median(past)) if len(past) >= 14 else None
        return {"on": on, "job": job, "have": have, "days": days[-90:], "usual": usual, "days_saved": len(days)}


APPROACHES = Approaches()


# ----------------------------------------------------------------------------- the tab
_cache: dict = {}
_cache_lock = threading.Lock()


def catalogue_cached(today: date | None = None) -> dict | None:
    f = satcat_file()
    if not f:
        return None
    key = (str(f), f.stat().st_mtime)
    with _cache_lock:
        if _cache.get("key") == key:
            return _cache["data"]
    data = catalogue_numbers(f.read_text(encoding="utf-8", errors="replace"), today or date.today(), typed())
    data["file_date"] = datetime.fromtimestamp(f.stat().st_mtime, UTC).date().isoformat()
    with _cache_lock:
        _cache.update(key=key, data=data)
    return data


def signals(cat: dict | None, app: dict, info: dict, today: date) -> list[dict]:
    """The four plain signals at the top: what each says, how bad (bad/warn/ok/none) and why."""
    out = []
    if cat and cat["zone"]["ratio"] is not None:
        z = cat["zone"]
        out.append({"id": "zone", "label": f"Danger zone {z['low']:,} to {z['high']:,} km", "value": f"{round(z['ratio']) if z['ratio'] >= 10 else z['ratio']:g} to 1",
                    "level": "bad" if z["ratio"] >= 5 else "warn" if z["ratio"] >= 1 else "ok",
                    "say": f"junk to working satellites ({z['junk']:,} vs {z['working']:,})"})
    else:
        out.append({"id": "zone", "label": "Danger zone", "value": "no catalogue yet", "level": "none",
                    "say": "appears after the next refresh reads CelesTrak's satellite catalogue"})
    recent = [b for b in (cat or {}).get("breakups", []) if b.get("year") and b["year"] >= today.year - 3]
    if recent:
        b = max(recent, key=lambda b: b["still_up"])
        out.append({"id": "breakup", "label": "Biggest breakup in the last 3 years", "value": f"{b['still_up']:,} pieces",
                    "level": "bad" if b["still_up"] >= 1000 else "warn" if b["still_up"] >= 100 else "ok",
                    "say": f"still up from the {b['what']}, which broke up in {b['year']}"})
    else:
        out.append({"id": "breakup", "label": "Big breakups in the last 3 years", "value": "none listed", "level": "ok" if cat else "none",
                    "say": "of the launches with the most debris pieces"})
    have = app.get("have")
    if have:
        usual = app.get("usual")
        level = "none" if not usual else "bad" if have["total"] > usual * 1.25 else "warn" if have["total"] > usual * 1.05 else "ok"
        say = (f"within 5 km in the next 7 days; usual is {usual:,}" if usual
               else f"within 5 km in the next 7 days; {have['within_1km']:,} within 1 km. The usual level shows after two weeks of saving")
        out.append({"id": "approaches", "label": "Close approaches this week", "value": f"{have['total']:,}", "level": level, "say": say})
    else:
        out.append({"id": "approaches", "label": "Close approaches this week", "value": "not read" if app.get("on") else "switched off",
                    "level": "none", "say": "from CelesTrak SOCRATES, read once a day" if app.get("on") else "Settings > Maps > Close approaches in orbit"})
    esa = sorted(info.get("esa_index") or [], key=lambda x: x["year"])
    if esa:
        last = esa[-1]
        before = f", up from {'about ' if esa[-2].get('about') else ''}{esa[-2]['value']:g}" if len(esa) > 1 else ""
        out.append({"id": "esa", "label": f"ESA health index ({last['year']} report)",
                    "value": f"{'about ' if last.get('about') else ''}{last['value']:g}",
                    "level": "bad" if last["value"] >= 2 else "warn" if last["value"] > 1 else "ok", "say": f"vs 1 for sustainable{before}"})
    return out


def tab() -> dict:
    s = local.load_settings()
    on = bool(s.get("orbit_approaches", True))
    info = typed()
    today = date.today()
    cat = catalogue_cached(today)
    app = APPROACHES.summary(on)
    return {"catalogue": cat, "approaches": app, "esa_index": info.get("esa_index") or [],
            "signals": signals(cat, app, info, today)}
