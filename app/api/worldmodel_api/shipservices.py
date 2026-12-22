"""Liner services learned from the port calls we see, and the gaps between sightings filled in.

Free AIS hears a cargo ship near the coast and loses it at sea and in badly covered ports, so a
ship's port calls come with holes. Container lines run fixed loops (a "service" or "rotation":
the same ports in the same order, a ship every week or so), so once a ship has been seen going
round its loop a couple of times the holes can be guessed:

- Learning (every few hours, slowly): every cargo ship's port calls (schedules.py, live and
  filled in from Open Waters) are copied into a long call log here, kept for years
  (services_keep_days) instead of the 60 calls and schedules_keep_days the schedule keeps. Each
  ship's loop is read from its calls: from each port, the next port it usually goes to (given the
  port before, so a loop that passes a hub twice still reads right), followed until it comes back
  round. A loop counts once every leg of it has been sailed at least twice. Ships on the same loop
  (the same legs, mostly) make one service. A service keeps its id from one learning to the next
  and is kept, marked not seen lately, when no ship sails it any more.
- What a service adds up to: the ports in order, the typical stay in each and the days at sea
  between them (medians of the calls seen), the round trip, how often a ship comes (round trip
  over the ships on it, and the gaps between calls at its busiest port) and a strict grade:
  Strong, Fair or Weak, from rounds seen, ships, how regular the round trips are and how much of
  the ships' sailing the loop explains. Strong also needs two ships or more and four rounds;
  under three rounds is always Weak.
- Filling gaps (all marked estimated, with a chance): a call we probably missed, where a ship on a
  service was seen at one port and next at a port two to four stops further round, in about the
  time the loop takes; the next few calls of a ship on a service; and on the map, the way by sea
  across a gap in a ship's saved track, through the missed port when there was one.

Everything is kept in <home>/live/ships/services.json.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import Counter
from pathlib import Path

from worldmodel_contract import local
from worldmodel_api.schedules import _median, line_of, port_id, sea_nm

log = logging.getLogger(__name__)

DAY = 86400.0
LEARN_EVERY = 6 * 3600.0      # learn again after this (slowly: a few new calls a day per ship)
LEARN_FIRST = 10 * 60.0       # the first learning this long after the app starts
SAME_PORT_GAP = 3 * DAY       # two calls at the same port this close are one (anchorage, then berth)
SHORT_STOP = 2 * 3600.0       # a stop shorter than this is not a call (pilot, waiting off the port)
LOG_MOST = 400                # calls kept per ship in the long log
MAX_LOOP = 16                 # ports in a loop at most
MIN_LEGS_SEEN = 2             # every leg of a loop sailed at least this often
NEXT_SHARE = 0.6              # the usual next port: at least this share of the times
SAME_SERVICE = 0.5            # ships whose loops share this much of their legs are on one service
SEA_KN = 14.0                 # a container ship's usual speed, where no leg time was seen
GRADES = ((0.75, "Strong"), (0.5, "Fair"), (0.0, "Weak"))


def grade(score: float) -> str:
    return next(g for cut, g in GRADES if score >= cut)


# ----------------------------------------------------------------------------- reading a loop
def visits(calls: list[list]) -> list[list]:
    """A ship's calls [pid, arrived, left] cleaned: oldest first, short stops dropped (unless still
    there), two calls at the same port close together joined."""
    out: list[list] = []
    for pid, arr, left in sorted(calls, key=lambda c: c[1]):
        if left is not None and left - arr < SHORT_STOP:
            continue
        if out and out[-1][0] == pid and (out[-1][2] is None or arr - out[-1][2] < SAME_PORT_GAP):
            out[-1][2] = left if left is None or out[-1][2] is None else max(left, out[-1][2])
            continue
        out.append([pid, arr, left])
    return out


def find_loop(seq: list[str]) -> dict | None:
    """The loop a ship sails, from its ports in order: {ports, rounds, fit}, or None while there is
    no loop yet. From each port the usual next one is followed (given the port before it where that
    was seen often enough, else the port alone) until the path comes back round."""
    if len(seq) < 5:
        return None
    two: dict[tuple, Counter] = {}
    one: dict[str, Counter] = {}
    for a, b, c in zip(seq, seq[1:], seq[2:]):
        two.setdefault((a, b), Counter())[c] += 1
    for a, b in zip(seq, seq[1:]):
        one.setdefault(a, Counter())[b] += 1

    def usual(cnt: Counter | None) -> str | None:
        if not cnt:
            return None
        total = sum(cnt.values())
        best, n = cnt.most_common(1)[0]
        return best if total >= 2 and n / total >= NEXT_SHARE else None

    def next_of(prev: str | None, cur: str) -> str | None:
        return usual(two.get((prev, cur))) or usual(one.get(cur))

    counts = Counter(seq)
    for start, _ in counts.most_common(3):
        before = Counter(a for a, b in zip(seq, seq[1:]) if b == start)
        if not before:
            continue
        first_prev = before.most_common(1)[0][0]
        prev, cur, ports = first_prev, start, [start]
        for _ in range(MAX_LOOP):
            nxt = next_of(prev, cur)
            if nxt is None:
                break
            if nxt == start and cur == first_prev:
                legs = list(zip(ports, ports[1:] + ports[:1]))
                pairs = Counter(zip(seq, seq[1:]))
                rounds = min(pairs[leg] for leg in legs)
                if rounds < MIN_LEGS_SEEN or len(set(ports)) < 2:
                    break
                fit = sum(pairs[leg] for leg in set(legs)) / max(1, len(seq) - 1)
                return {"ports": ports, "rounds": rounds, "fit": round(min(1.0, fit), 2)}
            ports.append(nxt)
            prev, cur = cur, nxt
    return None


def fit_with_skips(ports: list[str], seq: list[str]) -> tuple[float, int]:
    """How well a ship's ports in order fit a loop when calls may be missing: the share of its moves
    that go one to three stops on round the loop, and how many go exactly one stop."""
    moves = list(zip(seq, seq[1:]))
    if not moves:
        return 0.0, 0
    ok = exact = 0
    n = len(ports)
    for a, b in moves:
        if a not in ports:
            continue
        i = ports.index(a)
        k = next((k for k in range(1, 4) if ports[(i + k) % n] == b), None)
        if k:
            ok += 1
            exact += k == 1
    return ok / len(moves), exact


def legs_of(ports: list[str]) -> set[tuple[str, str]]:
    return set(zip(ports, ports[1:] + ports[:1]))


def overlap(a: list[str], b: list[str]) -> float:
    la, lb = legs_of(a), legs_of(b)
    return len(la & lb) / max(1, len(la | lb))


def canonical(ports: list[str]) -> list[str]:
    """A loop written from its first port in alphabetical order, so the same loop reads the same."""
    i = min(range(len(ports)), key=lambda k: (ports[k], ports[(k + 1) % len(ports)]))
    return ports[i:] + ports[:i]


def _sid(ports: list[str]) -> str:
    return "S" + hashlib.sha1("-".join(canonical(ports)).encode()).hexdigest()[:8].upper()


def often_words(days: float | None) -> str | None:
    if not days:
        return None
    if 5.5 <= days <= 8.5:
        return "weekly"
    if 12.5 <= days <= 15.5:
        return "every two weeks"
    if 26 <= days <= 32:
        return "monthly"
    return f"about every {round(days)} days" if days >= 2 else "more than once a week"


# ----------------------------------------------------------------------------- the book
class ServiceBook:
    def __init__(self, folder: Path) -> None:
        self.file = folder / "services.json"
        self.lock = threading.Lock()
        self.log: dict[int, list[list]] = {}     # mmsi -> [[pid, arrived, left], ...] oldest first
        self.ports: dict[str, dict] = {}         # pid -> {name, country, locode, lon, lat}
        self.ships: dict[int, dict] = {}         # mmsi -> {name, imo, line, service, loop, rounds, fit}
        self.services: dict[str, dict] = {}      # id -> the service (see _summary)
        self.learned_at = 0.0
        self.started = time.time()
        self.thread: threading.Thread | None = None
        self._load()

    def _load(self) -> None:
        try:
            got = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.log = {int(k): v for k, v in (got.get("log") or {}).items()}
        self.ports = got.get("ports") or {}
        self.ships = {int(k): v for k, v in (got.get("ships") or {}).items()}
        self.services = got.get("services") or {}
        self.learned_at = got.get("learned_at") or 0.0

    def save(self) -> None:
        with self.lock:
            data = json.dumps({"log": {str(k): v for k, v in self.log.items()}, "ports": self.ports,
                               "ships": {str(k): v for k, v in self.ships.items()}, "services": self.services,
                               "learned_at": self.learned_at}, separators=(",", ":"))
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.spare(self.file)
        tmp.write_text(data, encoding="utf-8")
        local.swap(tmp, self.file)

    # ------------------------------------------------------------------ taking calls in
    def take_calls(self, calls: dict[int, list[dict]], port_xy=None) -> int:
        """Copy the schedule's port calls into the long log (new ones, and ones that have since ended).
        port_xy(port) -> {lon, lat} or None places a port on the map. Returns calls added."""
        added = 0
        with self.lock:
            for mmsi, cs in calls.items():
                got = self.log.setdefault(int(mmsi), [])
                for c in cs:
                    pid = port_id(c.get("port") or {})
                    if not pid:
                        continue
                    if pid not in self.ports:
                        p = c["port"]
                        xy = port_xy(p) if port_xy else None
                        self.ports[pid] = {"name": p.get("name"), "country": p.get("country"), "locode": p.get("locode"),
                                           **({"lon": xy["lon"], "lat": xy["lat"]} if xy and xy.get("lon") is not None else {})}
                    same = next((x for x in reversed(got[-40:]) if x[0] == pid and abs(x[1] - c["arrived"]) < 3600), None)
                    if same:
                        if c.get("left") and same[2] != c["left"]:
                            same[2] = c["left"]
                        continue
                    got.append([pid, int(c["arrived"]), int(c["left"]) if c.get("left") else None])
                    added += 1
                got.sort(key=lambda x: x[1])
                del got[:-LOG_MOST]
        return added

    def forget_old(self, keep_days: int, now: float | None = None) -> None:
        cut = (now or time.time()) - keep_days * DAY
        with self.lock:
            self.log = {m: [c for c in v if (c[2] or c[1]) >= cut] for m, v in self.log.items()}
            self.log = {m: v for m, v in self.log.items() if v}
            self.services = {k: s for k, s in self.services.items() if (s.get("last_seen") or 0) >= cut}

    # ------------------------------------------------------------------ learning
    def learn(self, details: dict[int, dict] | None = None, carriers: dict | None = None, now: float | None = None) -> dict:
        """Read each ship's loop from its calls, group ships on the same loop into services and add
        each service up. details: mmsi -> {name, imo}; carriers: imo -> the line's schedule (its
        service name). Returns counts for the status line."""
        now = now or time.time()
        details, carriers = details or {}, carriers or {}
        with self.lock:
            log_copy = {m: [list(c) for c in v] for m, v in self.log.items()}
        loops: dict[int, dict] = {}
        for m, cs in log_copy.items():
            v = visits(cs)
            lp = find_loop([x[0] for x in v[-80:]])
            if lp:
                loops[m] = {**lp, "visits": v}
        # ships on the same loop: one service, matched to the services already known so ids stay
        old = {k: s for k, s in self.services.items()}
        groups: list[dict] = []
        for m, lp in sorted(loops.items(), key=lambda kv: -kv[1]["rounds"]):
            best = max(groups, key=lambda g: overlap(g["ports"], lp["ports"]), default=None)
            if best and overlap(best["ports"], lp["ports"]) >= SAME_SERVICE:
                best["ships"].append(m)
            else:
                groups.append({"ports": lp["ports"], "ships": [m]})
        # ships with too many calls unheard to read a loop of their own, whose calls fit a loop with
        # skips (the next call one to three stops on): on that service
        for m, cs in log_copy.items():
            if m in loops:
                continue
            v = visits(cs)[-80:]
            if len(v) < 4:
                continue
            best = None
            for g in groups:
                f, exact = fit_with_skips(g["ports"], [x[0] for x in v])
                if f >= 0.8 and exact >= 2 and (best is None or f > best[0]):
                    best = (f, exact, g)
            if best:
                best[2]["ships"].append(m)
                loops[m] = {"ports": best[2]["ports"], "rounds": max(1, (len(v) - 1) // len(best[2]["ports"])), "fit": round(best[0], 2),
                            "visits": v, "skips": True}
        services: dict[str, dict] = {}
        ships: dict[int, dict] = {}
        for g in groups:
            match = max(old.values(), key=lambda s: overlap(s["ports"], g["ports"]), default=None)
            sid = match["id"] if match and overlap(match["ports"], g["ports"]) >= SAME_SERVICE and match["id"] not in services else _sid(g["ports"])
            s = self._summary(sid, g, loops, details, carriers, now, (old.get(sid) or {}).get("first_seen"))
            services[sid] = s
            for m in g["ships"]:
                d = details.get(m) or {}
                ln = line_of(d.get("name"))
                ships[m] = {"name": d.get("name"), "imo": d.get("imo"), "line": ln[0] if ln else None, "service": sid,
                            "loop": loops[m]["ports"], "rounds": loops[m]["rounds"], "fit": loops[m]["fit"],
                            "skips": bool(loops[m].get("skips"))}
        # services no ship sails now: kept as they were, marked not seen lately
        for sid, s in old.items():
            if sid not in services:
                services[sid] = {**s, "active": False, "ships_now": 0}
        with self.lock:
            self.services, self.ships, self.learned_at = services, ships, now
        return {"ships": len(log_copy), "loops": len(loops), "services": sum(1 for s in services.values() if s.get("active"))}

    def _summary(self, sid: str, g: dict, loops: dict, details: dict, carriers: dict, now: float, first_seen) -> dict:
        ports = canonical(g["ports"])
        legs = list(zip(ports, ports[1:] + ports[:1]))
        stays: dict[str, list[float]] = {p: [] for p in ports}
        sail: dict[tuple, list[float]] = {leg: [] for leg in legs}
        rounds_d: list[float] = []
        arrivals_main: list[float] = []
        main = Counter()
        seen_first, seen_last, rounds_seen, fits = None, 0.0, 0, []
        for m in g["ships"]:
            lp = loops[m]
            v = lp["visits"]
            rounds_seen += lp["rounds"]
            fits.append(lp["fit"])
            for x in v:
                if x[0] in stays:
                    main[x[0]] += 1
                    if x[2]:
                        stays[x[0]].append((x[2] - x[1]) / 3600)
                seen_first = x[1] if seen_first is None else min(seen_first, x[1])
                seen_last = max(seen_last, x[2] or x[1])
            for a, b in zip(v, v[1:]):
                if (a[0], b[0]) in sail and a[2]:
                    sail[(a[0], b[0])].append((b[1] - a[2]) / DAY)
        hub = main.most_common(1)[0][0] if main else ports[0]
        for m in g["ships"]:
            at = [x[1] for x in loops[m]["visits"] if x[0] == hub]
            arrivals_main += at
            rounds_d += [(b - a) / DAY for a, b in zip(at, at[1:]) if (b - a) > 2 * DAY]
        stay_h = {p: _median(xs) for p, xs in stays.items()}
        leg_d = {f"{a}>{b}": _median(xs) for (a, b), xs in sail.items()}
        for (a, b) in legs:  # a leg never timed: by sea at a usual speed
            if leg_d[f"{a}>{b}"] is None:
                pa, pb = self.ports.get(a, {}), self.ports.get(b, {})
                if pa.get("lon") is not None and pb.get("lon") is not None:
                    leg_d[f"{a}>{b}"] = round(sea_nm(pa["lon"], pa["lat"], pb["lon"], pb["lat"]) / SEA_KN / 24, 1)
        summed = sum(x for x in leg_d.values() if x) + sum(x for x in stay_h.values() if x) / 24
        round_days = _median(rounds_d) or (round(summed, 1) if summed else None)
        active_ships = [m for m in g["ships"] if loops[m]["visits"] and now - (loops[m]["visits"][-1][2] or loops[m]["visits"][-1][1]) < 2 * (round_days or 60) * DAY]
        arrivals_main.sort()
        gaps = [(b - a) / DAY for a, b in zip(arrivals_main, arrivals_main[1:]) if b - a > 0.5 * DAY]
        every = round(round_days / len(active_ships), 1) if round_days and active_ships else _median(gaps)
        spread = 0.0
        if len(rounds_d) >= 2 and round_days:
            q = sorted(rounds_d)
            spread = (q[int(0.75 * (len(q) - 1))] - q[int(0.25 * (len(q) - 1))]) / round_days
        score = 0.4 * min(rounds_seen / 4, 1) + 0.2 * min(len(g["ships"]) / 3, 1) + 0.25 * max(0.0, 1 - min(spread * 2, 1)) \
            + 0.15 * (sum(fits) / len(fits) if fits else 0)
        g_word = grade(score)
        if g_word == "Strong" and (len(g["ships"]) < 2 or rounds_seen < 4):
            g_word = "Fair"  # strict: Strong needs more than one ship and four rounds
        if rounds_seen < 3:
            g_word = "Weak"
        lines = Counter(ln[0] for m in g["ships"] if (ln := line_of((details.get(m) or {}).get("name"))))
        named = Counter(c.get("service") for m in g["ships"] if (imo := (details.get(m) or {}).get("imo"))
                        and (c := carriers.get(str(imo))) and c.get("service"))
        names = [self.ports.get(p, {}).get("name") or p for p in ports]
        return {
            "id": sid, "ports": ports, "port_names": names,
            "name": named.most_common(1)[0][0] if named else None,
            "lines": [ln for ln, _ in lines.most_common(3)],
            "hub": hub, "stay_h": stay_h, "leg_days": leg_d, "round_days": round_days, "every_days": every,
            "often": often_words(every), "ships": sorted(g["ships"]), "ships_now": len(active_ships),
            "rounds": rounds_seen, "spread": round(spread, 2), "score": round(score, 2), "grade": g_word,
            "first_seen": min(x for x in (first_seen, seen_first) if x) if (first_seen or seen_first) else None,
            "last_seen": seen_last, "active": bool(active_ships), "calls": sum(main.values()),
        }

    # ------------------------------------------------------------------ background
    def start(self, settings_fn, calls_fn, details_fn, carriers_fn, port_xy) -> None:
        """Learn every LEARN_EVERY (the first time LEARN_FIRST after the app starts) while on."""
        if self.thread and self.thread.is_alive():
            return

        def run():
            time.sleep(LEARN_FIRST)
            while True:
                s = settings_fn() or {}
                try:
                    if s.get("ship_services", True) and s.get("ship_schedules", True):
                        self.take_calls(calls_fn(), port_xy)
                        self.forget_old(int(s.get("services_keep_days") or 1095))
                        got = self.learn(details_fn(), carriers_fn())
                        self.save()
                        log.info("ship services: %s", got)
                except Exception as exc:  # noqa: BLE001 - tried again next time
                    log.warning("ship services: %s", exc)
                time.sleep(LEARN_EVERY)

        self.thread = threading.Thread(target=run, daemon=True, name="ship-services")
        self.thread.start()

    # ------------------------------------------------------------------ one ship
    def service_of(self, mmsi: int) -> dict | None:
        sh = self.ships.get(mmsi)
        return self.services.get(sh["service"]) if sh else None

    def _leg(self, s: dict, a: str, b: str) -> float:
        d = s["leg_days"].get(f"{a}>{b}")
        if d:
            return d
        pa, pb = self.ports.get(a, {}), self.ports.get(b, {})
        if pa.get("lon") is not None and pb.get("lon") is not None:
            return sea_nm(pa["lon"], pa["lat"], pb["lon"], pb["lat"]) / SEA_KN / 24
        return 3.0

    def _stay(self, s: dict, p: str) -> float:
        return (s["stay_h"].get(p) or 24.0) / 24

    def missed_calls(self, mmsi: int, since: float = 0.0) -> list[dict]:
        """Calls a ship on a service probably made where we didn't hear it: seen at one port and next
        at a port two to four stops further round, in 0.6 to 1.6 times what the loop takes."""
        s = self.service_of(mmsi)
        if not s:
            return []
        ports, out = s["ports"], []
        v = visits(self.log.get(mmsi, []))
        for a, b in zip(v, v[1:]):
            if not a[2] or b[1] < since or a[0] not in ports or b[0] not in ports:
                continue
            i = ports.index(a[0])
            steps = next((k for k in range(2, 5) if ports[(i + k) % len(ports)] == b[0]), None)
            if steps is None:
                continue
            between = [ports[(i + k) % len(ports)] for k in range(1, steps)]
            path = [a[0], *between, b[0]]
            expect = sum(self._leg(s, x, y) for x, y in zip(path, path[1:])) + sum(self._stay(s, p) for p in between)
            took = (b[1] - a[2]) / DAY
            ratio = took / expect if expect else 0
            if not 0.6 <= ratio <= 1.6:
                continue
            t = a[2]
            for k, p in enumerate(between):
                t += self._leg(s, path[k], p) * ratio * DAY
                stay = self._stay(s, p) * ratio * DAY
                chance = s["score"] * max(0.0, 1 - abs(1 - ratio)) * 0.9 ** (len(between) - 1)
                out.append({"port": p, "name": self.ports.get(p, {}).get("name") or p, "country": self.ports.get(p, {}).get("country"),
                            "arrived": int(t), "left": int(t + stay), "chance": round(min(chance, 0.9), 2), "estimated": True,
                            "between": [a[0], b[0]], "gap": [a[2], b[1]]})
                t += stay
        return out

    def next_calls(self, mmsi: int, now: float | None = None, steps: int = 4) -> dict:
        """The next few calls of a ship on a service, from its last call: {calls, note}. Times are the
        loop's typical days at sea and stays; the chance falls with each step."""
        now = now or time.time()
        s = self.service_of(mmsi)
        if not s:
            return {"calls": [], "note": None}
        v = visits(self.log.get(mmsi, []))
        if not v or v[-1][0] not in s["ports"]:
            return {"calls": [], "note": "Its last call was off its usual loop, so the next ones aren't guessed."}
        last = v[-1]
        left = last[2] or max(now, last[1] + self._stay(s, last[0]) * DAY)
        if now - left > (s.get("round_days") or 30) * DAY:
            return {"calls": [], "note": "Not seen at a port for longer than a round trip, so it may have changed service."}
        ports, i = s["ports"], s["ports"].index(last[0])
        out, t, prev, chance, k = [], left, last[0], s["score"], 0
        # calls whose time has passed since it was last heard are kept as probably made (not heard),
        # then the next `steps` still to come
        while sum(1 for c in out if not c["passed"]) < steps and k < len(ports) + steps:
            k += 1
            p = ports[(i + k) % len(ports)]
            t += self._leg(s, prev, p) * DAY
            chance *= 0.85
            stay = self._stay(s, p) * DAY
            out.append({"port": p, "name": self.ports.get(p, {}).get("name") or p, "country": self.ports.get(p, {}).get("country"),
                        "arrive": int(t), "leave": int(t + stay), "chance": round(min(chance, 0.9), 2), "estimated": True,
                        "passed": t + stay < now, "there_now": t <= now <= t + stay})
            t += stay
            prev = p
        return {"calls": out, "note": None, "from": {"port": last[0], "name": self.ports.get(last[0], {}).get("name"),
                                                     "arrived": last[1], "left": last[2]}}

    def ship(self, mmsi: int, now: float | None = None) -> dict:
        """What the services know of one ship: its service, its loop, calls probably missed, next calls."""
        s = self.service_of(mmsi)
        sh = self.ships.get(mmsi) or {}
        v = visits(self.log.get(mmsi, []))
        return {"service": self.public(s) if s else None, "rounds": sh.get("rounds"), "fit": sh.get("fit"),
                "calls_logged": len(v), "since": v[0][1] if v else None,
                "missed": self.missed_calls(mmsi)[-10:], "next": self.next_calls(mmsi, now),
                "learned_at": self.learned_at or None}

    def public(self, s: dict) -> dict:
        """A service for the app: its ports with names, places, stays and days to the next one."""
        ports = []
        for k, p in enumerate(s["ports"]):
            nxt = s["ports"][(k + 1) % len(s["ports"])]
            info = self.ports.get(p, {})
            ports.append({"id": p, "name": info.get("name") or p, "country": info.get("country"), "locode": info.get("locode"),
                          "lon": info.get("lon"), "lat": info.get("lat"), "stay_h": s["stay_h"].get(p),
                          "to_next_days": s["leg_days"].get(f"{p}>{nxt}")})
        ship_rows = []
        for m in s["ships"]:
            sh = self.ships.get(m) or {}
            v = visits(self.log.get(m, []))
            last = v[-1] if v else None
            ship_rows.append({"id": m, "name": sh.get("name"), "line": sh.get("line"), "rounds": sh.get("rounds"),
                              "on_now": sh.get("service") == s["id"],
                              "last_port": (self.ports.get(last[0], {}).get("name") or last[0]) if last else None,
                              "last_at": (last[2] or last[1]) if last else None})
        return {**{k: v for k, v in s.items() if k not in ("ports", "stay_h", "leg_days", "ships")}, "ports": ports, "ships": ship_rows}

    # ------------------------------------------------------------------ all of them
    def table(self, q: str = "", grade_min: str = "", include_old: bool = False) -> dict:
        order = {"Strong": 2, "Fair": 1, "Weak": 0}
        want = order.get(grade_min, 0)
        rows = []
        for s in self.services.values():
            if not include_old and not s.get("active"):
                continue
            if order.get(s["grade"], 0) < want:
                continue
            hay = " ".join([s.get("name") or "", *(s.get("lines") or []), *s["port_names"], *s["ports"]]).lower()
            if q and q.lower() not in hay:
                continue
            rows.append(self.public(s))
        rows.sort(key=lambda r: (not r.get("active"), -r["score"], -r["ships_now"]))
        old = sum(1 for s in self.services.values() if not s.get("active"))
        return {"services": rows, "learned_at": self.learned_at or None, "ships_logged": len(self.log),
                "calls_logged": sum(len(v) for v in self.log.values()),
                "since": min((v[0][1] for v in self.log.values() if v), default=None), "not_seen_lately": old}

    def at_port(self, pid: str, now: float | None = None) -> dict:
        """The services that call at a port, with the next call each of their ships is likely to make
        there, and the calls there we probably missed."""
        now = now or time.time()
        rows, coming, missed = [], [], []
        for s in self.services.values():
            if pid not in s["ports"]:
                continue
            rows.append({"id": s["id"], "name": s.get("name"), "lines": s.get("lines"), "port_names": s["port_names"],
                         "often": s.get("often"), "every_days": s.get("every_days"), "round_days": s.get("round_days"),
                         "stay_h": s["stay_h"].get(pid), "ships_now": s.get("ships_now"), "grade": s["grade"], "score": s["score"],
                         "active": s.get("active")})
            if not s.get("active"):
                continue
            for m in s["ships"]:
                if (self.ships.get(m) or {}).get("service") != s["id"]:
                    continue
                nx = self.next_calls(m, now, steps=len(s["ports"]))
                hit = next((c for c in nx["calls"] if c["port"] == pid and not c["passed"]), None)
                if hit and hit["arrive"] <= now + 21 * DAY:
                    coming.append({**hit, "id": m, "ship": (self.ships.get(m) or {}).get("name"), "service": s["id"],
                                   "service_name": s.get("name")})
                missed += [{**c, "id": m, "ship": (self.ships.get(m) or {}).get("name"), "service": s["id"]}
                           for c in self.missed_calls(m, since=now - 90 * DAY) if c["port"] == pid]
        rows.sort(key=lambda r: (not r["active"], -r["score"]))
        coming.sort(key=lambda r: r["arrive"])
        missed.sort(key=lambda r: -r["arrived"])
        return {"services": rows, "coming": coming[:40], "missed": missed[:40]}


# ----------------------------------------------------------------------------- the map
def gap_paths(track_pts: list[tuple], missed: list[dict], ports: dict[str, dict], sea_path=None,
              min_gap_s: float = 6 * 3600, min_nm: float = 30) -> list[dict]:
    """Where a ship's saved track has a gap (no position for min_gap_s and min_nm apart), the likely
    way across it: by sea between the two ends, through a call we probably missed in that gap.
    track_pts: [(ts, lon, lat, ...)] oldest first. Returns [{coords, from, to, via}]."""
    out = []
    for a, b in zip(track_pts, track_pts[1:]):
        if b[0] - a[0] < min_gap_s or sea_nm(a[1], a[2], b[1], b[2]) < min_nm:
            continue
        via = [c for c in missed if a[0] - 3600 <= c["arrived"] <= b[0] + 3600]
        stops = [(a[1], a[2])] + [(ports[c["port"]]["lon"], ports[c["port"]]["lat"]) for c in via
                                  if ports.get(c["port"], {}).get("lon") is not None] + [(b[1], b[2])]
        coords: list[list[float]] = []
        for (x1, y1), (x2, y2) in zip(stops, stops[1:]):
            sp = sea_path(x1, y1, x2, y2) if sea_path else None
            part = sp["coords"] if sp and sp.get("coords") else [[x1, y1], [x2, y2]]
            coords += part if not coords else part[1:]
        out.append({"coords": coords, "from": int(a[0]), "to": int(b[0]),
                    "via": [{"name": c["name"], "arrived": c["arrived"], "chance": c["chance"]} for c in via]})
    return out
