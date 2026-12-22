"""Timetables worked out from flights seen, for airports whose timetables are not published where we can
read them (China first; Settings > Transport: "Worked-out timetables").

Nothing here is a published schedule. A flight number seen leaving an airport at about the same time on
most days it could have been seen is taken to be a regular service: its usual local time, the weekdays it
flies, the airport at the other end, its airline, its usual plane and so roughly its seats. Each service
says how sure that is (how many days it was seen, how much its time wanders, and how often it was seen of
the days it should have been).

Knowledge grows slowly, day by day:

- every day the routes-flown collector (flightlists.py) saves OpenSky's list of every flight, plus the
  long flights of the busy-hours airports; the flights touching an airport in the countries learned
  (default China) are copied into <home>/live/flights/timetables/days/YYYY-MM-DD.json.gz with each plane's
  type, so they stay even after the routes-flown days are tidied away;
- a few OpenSky asks a day (Settings: "… asks a day", default 100) go to the learned countries' other
  airports, a week of arrivals and departures at a time, the airports with fewest days asked first, back
  over the last four weeks, so in a month or two every listed airport has been asked for a few weeks.
  They are kept in timetables/extra/YYYY-MM-DD.json.gz and only asked while OpenSky's flights allowance
  has plenty left (the routes-flown collector always comes first);
- after each round the timetables of every learned airport are worked out again (timetables.json), and
  a line is added to the growth log, so the card can say how much is known and since when.

Other airports (New Zealand, Australia, anywhere with flights in the saved days) are worked out on asking,
from the last four weeks of saved days, which is a useful check against airports whose timetables are known.

Limits: OpenSky's receivers are few in parts of China, so many flights are only partly seen or not at all;
a time is when the plane was first seen in the air (take-off) or last seen (landing), usually within a few
minutes of the real time, later where receivers are few. Fares, passengers, cancellations announced ahead
and cargo weights cannot be worked out this way.
"""

from __future__ import annotations

import gzip
import json
import logging
import math
import re
import statistics
import threading
import time
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from worldmodel_contract import local

from worldmodel_api import quiet
from worldmodel_api import flightlists

log = logging.getLogger(__name__)

WINDOW_DAYS = 56          # timetables are worked out over the last eight weeks of flights seen
ASK_BACK_DAYS = 28        # the extra asks go back this far
BLOCK = 7                 # days asked for one airport before moving on to the next
RESERVE = 500             # extra asks wait when OpenSky's flights allowance is below LOW_CREDITS + this
ROUND_EVERY = 3 * 3600
ON_TIME = 90              # minutes: a sighting further than this from the usual time is not the same service
COUNTRIES_DEFAULT = "CHN"
ASKS_DEFAULT = 100
OTHERS_DAYS = 28          # airports not learned: worked out from this many saved days

# Typical seats of common airliners (a usual two-class layout; airlines differ, so this is rough).
SEATS: dict[str, int] = {
    "A318": 110, "A319": 140, "A320": 170, "A20N": 180, "A321": 200, "A21N": 210, "A310": 220,
    "A332": 260, "A333": 300, "A338": 260, "A339": 300, "A343": 270, "A346": 320, "A359": 320, "A35K": 360,
    "A388": 500, "BCS1": 115, "BCS3": 140, "B712": 115, "B733": 140, "B734": 160, "B735": 120, "B736": 120,
    "B737": 130, "B738": 170, "B739": 180, "B37M": 150, "B38M": 175, "B39M": 180, "B3XM": 200, "B752": 200,
    "B753": 240, "B762": 210, "B763": 250, "B764": 250, "B772": 320, "B77L": 320, "B773": 370, "B77W": 360,
    "B744": 400, "B748": 410, "B788": 245, "B789": 290, "B78X": 320, "E170": 72, "E175": 78, "E75L": 78,
    "E190": 100, "E195": 120, "E290": 100, "E295": 130, "E135": 37, "E145": 50, "CRJ2": 50, "CRJ7": 70,
    "CRJ9": 85, "CRJX": 100, "AT43": 48, "AT45": 48, "AT72": 70, "AT75": 70, "AT76": 70, "DH8A": 37,
    "DH8B": 37, "DH8C": 50, "DH8D": 76, "SF34": 34, "SB20": 50, "F100": 100, "F70": 80, "C919": 160,
    "AJ27": 90, "MA60": 56, "SU95": 98, "J328": 32, "D328": 32, "B190": 19, "JS32": 19, "JS41": 29,
}
# Freight airlines (no seats to count), by ICAO designator; any airline named "... Cargo" too.
CARGO = {"CSS", "CYZ", "CAO", "CKK", "YZR", "CSG", "JYH", "CHB", "FDX", "UPS", "GTI", "CLX", "CKS", "BOX", "DHK",
         "BCS", "ABW", "GEC", "AHK", "NCA", "ABX", "ATN", "AJT", "MSX", "TAY", "CMB"}

_lock = threading.Lock()
_tz_cache: dict[str, str] = {}
_other_cache: dict[tuple, tuple[float, dict]] = {}


def root() -> Path:
    p = flightlists.root() / "timetables"
    (p / "days").mkdir(parents=True, exist_ok=True)
    (p / "extra").mkdir(parents=True, exist_ok=True)
    return p


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _read_gz(path: Path, default):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, EOFError):
        return default


def _write_gz(path: Path, data) -> None:
    tmp = local.spare(path)
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    local.swap(tmp, path)


def countries(s: dict | None) -> set[str]:
    raw = (s or {}).get("inferred_countries", COUNTRIES_DEFAULT)
    return {c.strip().upper() for c in str(raw or "").split(",") if re.fullmatch(r"[A-Za-z]{3}", c.strip())}


def learned_airports(q, s: dict | None) -> list[dict]:
    """The airports learned: every airport in the learned countries (the airports map layer: large and
    medium airports with scheduled flights), large ones first."""
    want = countries(s)
    got = [a for a in flightlists._airports(q).values() if (a.get("country") or "").upper() in want]
    return sorted(got, key=lambda a: (a.get("size") != "large", a["icao"]))


def tz_for(q, icao: str, ap: dict | None = None) -> ZoneInfo:
    """An airport's time zone: the busy-hours list's, else the time zone outlines, else its country's, else
    a whole hour from its longitude."""
    from worldmodel_api import airbusy

    name = _tz_cache.get(icao)
    if not name:
        name = _read(airbusy.root() / "zones.json", {}).get(icao)
        ap = ap or flightlists._airports(q).get(icao) or {}
        if not name and ap.get("lon") is not None:
            try:
                name = airbusy._zone_of(q, ap["lon"], ap["lat"])
            except Exception:  # noqa: BLE001 - outlines not loaded
                name = None
        if not name:
            try:
                from worldmodel_contract import catalogue

                name = (catalogue.congestion().get("country_time_zones") or {}).get(ap.get("country"))
            except Exception:  # noqa: BLE001
                name = None
        if not name and ap.get("lon") is not None:
            name = airbusy._lon_zone(ap["lon"])
        name = name or "UTC"
        _tz_cache[icao] = name
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


# ----------------------------------------------------------------------------- working out a timetable
def _circular(minutes: list[int]) -> tuple[int, float, list[float]]:
    """The usual minute of the day of a set of times (safe across midnight), how far they wander (median
    minutes from it) and each one's signed distance from it."""
    ang = [2 * math.pi * m / 1440 for m in minutes]
    c = math.atan2(sum(math.sin(a) for a in ang), sum(math.cos(a) for a in ang)) * 1440 / (2 * math.pi)
    rel = [((m - c + 720) % 1440) - 720 for m in minutes]
    med = statistics.median(rel)
    spread = statistics.median([abs(r - med) for r in rel])
    return int(round(c + med)) % 1440, spread, [r - med for r in rel]


def confidence(seen: int, spread: float, regularity: float) -> str:
    """high: seen on 6+ days, time within a quarter of an hour, seen on most days it should have been."""
    if seen >= 6 and spread <= 15 and regularity >= 0.6:
        return "high"
    if seen >= 3 and spread <= 40 and regularity >= 0.35:
        return "medium"
    return "low"


def services(rows: list[list], code: str, tz: ZoneInfo, direction: str = "out", aps: dict | None = None,
             type_of=None) -> dict:
    """The regular services leaving (direction "out") or landing at ("in") one airport, from flights seen.
    rows: [hex, callsign, from, to, first seen, last seen, (type)]. A day counts as covered when any flight
    was seen leaving or landing there that local day; a service's weekdays are those it was seen on at
    least 0.4 times as often as on its best weekday since it was first seen (and on 1 in 5 of them)."""
    from worldmodel_api.airlines import airline

    aps = aps or {}
    out_dir = direction == "out"
    covered: set[date] = set()
    groups: dict[str, list[tuple[datetime, list]]] = defaultdict(list)
    for r in rows:
        if code not in (r[2], r[3]):
            continue
        covered.add(datetime.fromtimestamp(r[4] if r[2] == code else r[5], UTC).astimezone(tz).date())
        if (r[2] if out_dir else r[3]) != code or not r[1] or not airline(r[1]):
            continue
        groups[r[1]].append((datetime.fromtimestamp(r[4] if out_dir else r[5], UTC).astimezone(tz), r))
    if not covered:
        return {"services": [], "covered_days": 0, "first": None, "last": None, "once": 0}
    cov = sorted(covered)
    first_cov, last_cov = cov[0], cov[-1]
    found, once = [], 0
    for cs, seen in groups.items():
        day1: dict[date, tuple[datetime, list]] = {}  # one sighting a local day (the earlier of two)
        for lt, r in sorted(seen, key=lambda x: x[0]):
            day1.setdefault(lt.date(), (lt, r))
        if len(day1) < 2:
            once += 1
            continue
        pts = list(day1.values())
        usual, spread, dev = _circular([lt.hour * 60 + lt.minute for lt, _ in pts])
        keep = [p for p, d in zip(pts, dev) if abs(d) <= ON_TIME]
        if len(keep) < 2:
            once += 1
            continue
        if len(keep) < len(pts):
            usual, spread, _ = _circular([lt.hour * 60 + lt.minute for lt, _ in keep])
        dates = sorted(lt.date() for lt, _ in keep)
        wd_seen = Counter(d.weekday() for d in dates)
        since = dates[0]
        cov_since = [d for d in cov if d >= since]
        wd_cov = Counter(d.weekday() for d in cov_since)
        # a weekday flown: seen on it at least 0.4 times as often as on its best weekday (so a flight seen on only
        # half its days, where receivers are few, still shows every weekday it flies), and on at least 1 in 5
        rate = [wd_seen[w] / wd_cov[w] if wd_cov[w] else 0.0 for w in range(7)]
        days = [wd_seen[w] > 0 and rate[w] >= max(0.2, 0.4 * max(rate)) for w in range(7)]
        irregular = not any(days)
        expected = [d for d in cov_since if irregular or days[d.weekday()]]
        regularity = min(1.0, len(dates) / max(1, len(expected)))
        missed_after = sum(1 for d in expected if d > dates[-1])
        others = Counter(o for _, r in keep if (o := (r[3] if out_dir else r[2])))
        other, other_n = others.most_common(1)[0] if others else (None, 0)
        types = Counter(t for _, r in keep if (t := ((r[6] if len(r) > 6 else None) or (type_of(r[0]) if type_of else None))))
        kind = types.most_common(1)[0][0] if types else None
        al = airline(cs) or {}
        cargo = al.get("code") in CARGO or "cargo" in (al.get("name") or "").lower()
        seats = None if cargo else SEATS.get(kind or "")
        per_week = sum(days) if not irregular else round(7 * len(dates) / max(1, len(cov_since)), 1)
        durs = [(r[5] - r[4]) / 60 for _, r in keep if r[2] and r[3]]
        ap = aps.get(other or "") or {}
        status = None
        if missed_after >= 3:
            status = "not seen lately"
        elif (since - first_cov).days >= 21 and (last_cov - since).days <= 14:
            status = "new"
        conf = confidence(len(dates), spread, regularity)
        if irregular and conf == "high":
            conf = "medium"
        if status == "not seen lately" and conf == "high":
            conf = "medium"
        found.append({
            "callsign": cs, "flight": f"{al['iata']}{re.sub(r'^[A-Z]{3}', '', cs)}" if al.get("iata") else cs,
            "airline": al.get("name"), "airline_code": al.get("code"), "cargo": cargo,
            "other": other, "other_name": flightlists._name(ap, other) if other else None, "other_iata": ap.get("iata"),
            "other_share": round(other_n / len(keep), 2) if other else None,
            "intl": flightlists.is_intl(aps, code, other) if other and aps else None,
            "time": f"{usual // 60:02d}:{usual % 60:02d}", "minutes": usual, "spread_min": round(spread),
            "days": days, "irregular": irregular, "per_week": per_week, "seen": len(dates), "expected": len(expected),
            "regularity": round(regularity, 2), "first": dates[0].isoformat(), "last": dates[-1].isoformat(),
            "status": status, "type": kind, "seats": seats, "seats_week": round(seats * per_week) if seats else None,
            "duration_min": round(statistics.median(durs)) if durs else None, "confidence": conf,
        })
    rank = {"high": 0, "medium": 1, "low": 2}
    found.sort(key=lambda x: (x["minutes"], rank[x["confidence"]]))
    return {"services": found, "covered_days": len(cov), "first": first_cov.isoformat(), "last": last_cov.isoformat(), "once": once}


def summary(got: dict) -> dict:
    """Counts for a worked-out timetable; seats a day from the medium and high services only."""
    sv = [x for x in got["services"] if x["confidence"] != "low"]
    seats = sum(x["seats_week"] or 0 for x in sv) / 7
    return {"services": len(got["services"]), "high": sum(1 for x in got["services"] if x["confidence"] == "high"),
            "medium": sum(1 for x in got["services"] if x["confidence"] == "medium"),
            "seats_per_day": round(seats) if seats else None, "covered_days": got["covered_days"],
            "first": got["first"], "last": got["last"]}


# ----------------------------------------------------------------------------- the store of flights seen
def day_path(d: str) -> Path:
    return root() / "days" / f"{d}.json.gz"


def extra_path(d: str) -> Path:
    return root() / "extra" / f"{d}.json.gz"


def learned_days(last: int = WINDOW_DAYS) -> list[str]:
    return sorted(p.name[:10] for p in (root() / "days").glob("????-??-??.json.gz"))[-last:]


def rows_for(code: str | None = None, days: list[str] | None = None) -> list[list]:
    out = []
    for d in days if days is not None else learned_days():
        out.extend(r for r in _read_gz(day_path(d), []) if code is None or code in (r[2], r[3]))
    return out


def fold_day(d: str, learned: set[str], type_of=None) -> int:
    """The flights of one day touching a learned airport (the routes-flown day plus the extra asks),
    each once, with the plane's type, into timetables/days."""
    rows = [r for r in (flightlists.load_day(d) or []) if r[2] in learned or r[3] in learned]
    extra = [r for r in _read_gz(extra_path(d), {}).get("rows") or [] if r[2] in learned or r[3] in learned]
    seen: dict[str, list[int]] = defaultdict(list)
    out = []
    for r in rows + extra:
        if any(abs(r[4] - f) <= flightlists.SAME_FLIGHT for f in seen[r[0]]):
            continue
        seen[r[0]].append(r[4])
        t = None
        if type_of:
            try:
                t = type_of(r[0])
            except Exception:  # noqa: BLE001
                t = None
        out.append(list(r[:6]) + [t])
    _write_gz(day_path(d), out)
    return len(out)


def _stamp(d: str) -> str:
    def m(p: Path) -> str:
        try:
            st = p.stat()
            return f"{st.st_mtime_ns}.{st.st_size}"
        except OSError:
            return "-"
    return f"{m(flightlists.routes_path(d))}:{m(extra_path(d))}"


# ----------------------------------------------------------------------------- the learner
class Learner:
    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.busy = False
        self.q = None
        self.progress: dict | None = None

    def _state(self) -> dict:
        return _read(root() / "state.json", {})

    def _save(self, **kw) -> None:
        st = self._state()
        st.update(kw)
        tmp = local.spare(root() / "state")
        tmp.write_text(json.dumps(st, separators=(",", ":")), encoding="utf-8")
        local.swap(tmp, root() / "state.json")

    def status(self, s: dict | None = None) -> dict:
        st = self._state()
        tables = _read(root() / "timetables.json", {})
        return {"busy": self.busy, "now": self.progress, "round_ended": st.get("round_ended"), "error": st.get("error"),
                "asks_today": (st.get("budget") or {}).get("used", 0), "days": len(learned_days(100_000)),
                "airports": sum(1 for v in tables.values() if v.get("services")),
                "services": sum(v.get("services", 0) for v in tables.values()),
                "high": sum(v.get("high", 0) for v in tables.values()), "growth": (st.get("growth") or [])[-120:],
                "countries": sorted(countries(s if s is not None else local.load_settings())),
                "asked_airports": len(self.asked_by_airport())}

    def start(self, settings_fn, q=None) -> None:
        self.q = q or self.q
        if self.thread and self.thread.is_alive():
            return

        def run():
            time.sleep(240)
            while True:
                quiet.wait_turn(settings_fn, "worked-out timetables", "night")  # waits for a quiet moment in quiet hours (quiet.py)
                s = settings_fn() or {}
                try:
                    if s.get("inferred_schedules", True) and s.get("routes_flown", True):
                        self.round(s)
                except Exception as exc:  # noqa: BLE001 - tried again next round
                    log.warning("worked-out timetables: %s", exc)
                    self._save(error=str(exc)[:300])
                time.sleep(ROUND_EVERY)

        self.thread = threading.Thread(target=run, daemon=True, name="timetables")
        self.thread.start()

    # --- the extra asks
    def asked_by_airport(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = defaultdict(set)
        for p in (root() / "extra").glob("????-??-??.json.gz"):
            for k in _read_gz(p, {}).get("asked") or []:
                out[k.split(":")[0]].add(p.name[:10])
        return out

    @staticmethod
    def keys(code: str, skip_departures: set[str]) -> list[str]:
        return ([] if code in skip_departures else [f"{code}:departure"]) + [f"{code}:arrival"]

    def plan(self, airports: list[dict], now: float, skip_departures: set[str]) -> list[tuple[str, str]]:
        """(day, ask) pairs in the order they would be asked: the airport with fewest days asked first
        (large ones before medium on a tie), a block of its newest days not yet asked, then the next."""
        today = datetime.fromtimestamp(now, UTC).date()
        days = []
        for back in range(1, ASK_BACK_DAYS + 2):
            d = today - timedelta(days=back)
            if now - datetime(d.year, d.month, d.day, tzinfo=UTC).timestamp() >= flightlists.READY_AFTER:
                days.append(d.isoformat())
        days = days[:ASK_BACK_DAYS]
        asked = {d: set(_read_gz(extra_path(d), {}).get("asked") or []) for d in days}
        done = {a["icao"]: {d for d in days if all(k in asked[d] for k in self.keys(a["icao"], skip_departures))} for a in airports}
        order = sorted(airports, key=lambda a: (len(done[a["icao"]]), a.get("size") != "large", a["icao"]))
        out = []
        for a in order:
            for d in [d for d in days if d not in done[a["icao"]]][:BLOCK]:
                out.extend((d, k) for k in self.keys(a["icao"], skip_departures) if k not in asked[d])
        return out

    def ask_more(self, client: httpx.Client, s: dict, now: float) -> str | None:
        """Today's share of extra asks (departures and arrivals of learned airports, a whole UTC day each)."""
        per_day = int(s.get("inferred_asks_day", ASKS_DEFAULT) or 0)
        if per_day <= 0:
            return None
        today = datetime.fromtimestamp(now, UTC).date().isoformat()
        budget = self._state().get("budget") or {}
        used = budget.get("used", 0) if budget.get("day") == today else 0
        if used >= per_day:
            return None
        col = flightlists.COLLECTOR
        if col.busy:
            return "Extra asks wait: the routes-flown collector is busy; asked again next round."
        if col.remaining is not None and col.remaining < flightlists.LOW_CREDITS + RESERVE:
            return f"Extra asks wait: OpenSky's flights allowance is down to {col.remaining} for today."
        airports = learned_airports(self.q, s)
        if not airports:
            return "No airports to learn: the airports map layer is not loaded, or no country is set."
        skip: set[str] = set()
        if s.get("routes_long_flights", True):
            try:
                from worldmodel_api import airbusy

                skip = {a["icao"] for a in airbusy.airports(self.q, s)}  # their departures come with the long flights
            except Exception:  # noqa: BLE001
                skip = set()
        todo = self.plan(airports, now, skip)[: per_day - used]
        states: dict[str, dict] = {}
        err = None
        try:
            for i, (d, key) in enumerate(todo):
                self.progress = {"asked": i, "of": len(todo), "ask": key, "day": d}
                st = states.setdefault(d, _read_gz(extra_path(d), {"asked": [], "rows": []}))
                code, kind = key.split(":")
                y, m, dd = (int(x) for x in d.split("-"))
                start = int(datetime(y, m, dd, tzinfo=UTC).timestamp())
                r = client.get(flightlists.OPENSKY_AIRPORT.format(kind=kind), headers=col._headers(client),
                               params={"airport": code, "begin": start, "end": start + flightlists.DAY - 1})
                left = r.headers.get("X-Rate-Limit-Remaining") if hasattr(r, "headers") else None
                if left is not None and str(left).isdigit():
                    col.remaining = int(left)
                if r.status_code in (401, 403, 429):
                    err = f"OpenSky refused the extra asks ({r.status_code}); asked again next round."
                    break
                if r.status_code != 404:  # 404: no flights
                    r.raise_for_status()
                    st["rows"].extend(flightlists.compact(r.json() or []))
                st["asked"].append(key)
                used += 1
                if i % 10 == 9:
                    _write_gz(extra_path(d), st)
                    self._save(budget={"day": today, "used": used})
                if col.remaining is not None and col.remaining < flightlists.LOW_CREDITS + RESERVE:
                    err = f"Extra asks stopped: OpenSky's flights allowance is down to {col.remaining} for today."
                    break
                time.sleep(flightlists.ASK_GAP)
        except (httpx.HTTPError, ValueError) as exc:
            err = f"OpenSky did not answer an extra ask ({str(exc)[:120]}); asked again next round."
        finally:
            self.progress = None
            for d, st in states.items():
                _write_gz(extra_path(d), st)
            self._save(budget={"day": today, "used": used})
        return err

    # --- folding and working out
    def fold(self, s: dict) -> int:
        """Copies each new or changed day's flights at learned airports into the store."""
        learned = {a["icao"] for a in learned_airports(self.q, s)}
        if not learned:
            return 0
        st = self._state()
        folded = st.get("folded") or {}
        if sorted(countries(s)) != st.get("folded_for"):
            folded = {}
        type_of = flightlists._type_of()
        n = 0
        have = set(flightlists.days_saved()) | {p.name[:10] for p in (root() / "extra").glob("????-??-??.json.gz")}
        for d in sorted(have):
            stamp = _stamp(d)
            if folded.get(d) == stamp and day_path(d).exists():
                continue
            if not flightlists.has_day(d) and day_path(d).exists() and not extra_path(d).exists():
                continue  # the routes-flown day was tidied away: what was copied stays
            fold_day(d, learned, type_of)
            folded[d] = stamp
            n += 1
        self._save(folded=folded, folded_for=sorted(countries(s)))
        return n

    def work_out(self, s: dict, now: float) -> dict:
        """Every learned airport's timetable worked out again; a line added to the growth log."""
        aps = flightlists._airports(self.q)
        days = learned_days()
        learned = {a["icao"] for a in learned_airports(self.q, s)}
        by_code: dict[str, list[list]] = defaultdict(list)
        for r in rows_for(None, days):
            for c in {r[2], r[3]} & learned:
                by_code[c].append(r)
        tables = {}
        for code, rows in by_code.items():
            tz = tz_for(self.q, code, aps.get(code))
            sm = summary(services(rows, code, tz, "out", aps))
            sm["arrivals"] = summary(services(rows, code, tz, "in", aps))["services"]
            tables[code] = sm
        tmp = local.spare(root() / "timetables")
        tmp.write_text(json.dumps(tables, separators=(",", ":")), encoding="utf-8")
        local.swap(tmp, root() / "timetables.json")
        today = datetime.fromtimestamp(now, UTC).date().isoformat()
        growth = [g for g in self._state().get("growth") or [] if g.get("day") != today]
        growth.append({"day": today, "airports": sum(1 for v in tables.values() if v["services"]),
                       "services": sum(v["services"] for v in tables.values()), "high": sum(v["high"] for v in tables.values()),
                       "days": len(days)})
        self._save(growth=growth[-800:])
        return tables

    def tidy(self, keep_days: int, now: float) -> None:
        cut = (datetime.fromtimestamp(now, UTC).date() - timedelta(days=keep_days)).isoformat()
        for folder in ("days", "extra"):
            for p in (root() / folder).glob("????-??-??*"):
                if p.name[:10] < cut:
                    p.unlink(missing_ok=True)

    def round(self, s: dict, client: httpx.Client | None = None, now: float | None = None) -> dict:
        now = now or time.time()
        self.busy = True
        own = client is None
        client = client or httpx.Client(timeout=90, headers=flightlists.UA, follow_redirects=True)
        try:
            err = self.ask_more(client, s, now)
            from worldmodel_api import core, offload

            if self.q is core.rows:  # the long Python part, in the helper program beside the API (offload.py)
                offload.run(fold_and_work_out, s, now)
            else:
                self.fold(s)
                self.work_out(s, now)
            self.tidy(int(s.get("routes_keep_days") or flightlists.KEEP_DEFAULT), now)
            self._save(round_ended=time.time(), error=err)
        finally:
            self.busy = False
            if own:
                client.close()
        return self.status(s)


LEARNER = Learner()


def fold_and_work_out(s: dict, now: float) -> None:
    """In the helper program: a round's folding and working out, on that program's own warehouse connection."""
    from worldmodel_api import core

    LEARNER.q = LEARNER.q or core.rows
    LEARNER.fold(s)
    LEARNER.work_out(s, now)


# ----------------------------------------------------------------------------- reading
def timetable(q, code: str, direction: str = "out", weeks: int = 8, s: dict | None = None) -> dict:
    """One airport's worked-out timetable (leaving or landing), with how sure each service is: from the
    store for learned airports, else from the last four weeks of saved days."""
    s = s if s is not None else local.load_settings()
    code = flightlists.resolve(q, code) or code.upper()
    aps = flightlists._airports(q)
    ap = aps.get(code) or {}
    learned = (ap.get("country") or "").upper() in countries(s)
    type_of = None
    if learned:
        days = learned_days(weeks * 7)
        rows = rows_for(code, days)
    else:
        days = flightlists.period(min(weeks * 7, OTHERS_DAYS))
        key = (code, tuple(days))
        with _lock:
            hit = _other_cache.get(key)
        if hit and time.time() - hit[0] < 1800:
            rows = hit[1]["rows"]
        else:
            rows = [r for d in days for r in (flightlists.load_day(d) or []) if code in (r[2], r[3])]
            with _lock:
                _other_cache[key] = (time.time(), {"rows": rows})
                while len(_other_cache) > 8:
                    _other_cache.pop(next(iter(_other_cache)))
        type_of = flightlists._type_of()
    tz = tz_for(q, code, ap)
    got = services(rows, code, tz, "in" if direction == "in" else "out", aps, type_of)
    growth = LEARNER._state().get("growth") or []
    return {"icao": code, "name": flightlists._name(ap, code), "country": ap.get("country"), "tz": tz.key,
            "direction": "in" if direction == "in" else "out", "learned": learned, "days": len(days),
            "asked_days": len(LEARNER.asked_by_airport().get(code, set())) if learned else 0,
            **got, "summary": summary(got), "learning_since": growth[0]["day"] if growth else None,
            "note": None if got["services"] else (
                "No flights seen here yet." if not rows else "Flights seen, but no flight number seen twice at about the same time yet.")}


def card_summary(code: str) -> dict | None:
    """The short line on an airport card: from the last round's timetables (learned airports only)."""
    got = _read(root() / "timetables.json", {}).get(code)
    return got if got and got.get("services") else None
