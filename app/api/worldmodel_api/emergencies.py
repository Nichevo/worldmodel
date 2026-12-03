"""Planes squawking an emergency code: 7700 (general emergency), 7600 (radio failure), 7500
(unlawful interference). The code comes with each plane OpenSky and adsb.lol send; the map rings
those planes in red and each one heard is written once to var/live/emergencies.jsonl, so the
Ships and planes page can list the last days' emergencies, including ones nobody was looking at.

Most 7700s end in an ordinary landing (a sick passenger, a warning light); a 7500 is very often a
mistyped code that the crew corrects within a minute. OpenSky's squawk field is also often wrong
for a single answer, so each one heard from OpenSky gets a second opinion (Checker below): the
same plane asked of adsb.lol straight away, and adsb.lol's own lists of planes squawking each code.

The log is append-only. Besides one line per emergency, later lines add to it by (id, code, at):
  {"kind": "more",  ...  "last", "hits"}         heard with the code again
  {"kind": "end",   ...  "cleared", "last", "hits"}  heard again without the code
  {"kind": "check", ...  "by", "when", "squawk", "agrees", "heard"}  the second opinion
"""

from __future__ import annotations

import collections
import json
import logging
import threading
import time
from pathlib import Path
from collections.abc import Callable

from worldmodel_contract import local

log = logging.getLogger(__name__)

CODES = {"7700": "General emergency", "7600": "Radio failure", "7500": "Unlawful interference (hijack)"}
SAME = 3 * 3600   # the same plane and code within this many seconds is one emergency
MORE_EVERY = 600  # a "heard again" line at most this often per emergency
ADSB_SQK = "https://api.adsb.lol/v2/sqk/{}"
ADSB_HEX = "https://api.adsb.lol/v2/hex/{}"
UA = {"User-Agent": "worldmodel (personal research tool)", "Accept": "application/json"}


def tag(props: dict) -> bool:
    """Mark a plane's properties with its emergency (from its squawk, or adsb.lol's own field)."""
    sq = str(props.get("squawk") or "").strip()
    if sq in CODES:
        props["emergency"] = CODES[sq]
        return True
    em = str(props.get("emergency") or "").strip().lower()
    if em and em != "none":
        props["emergency"] = em.replace("_", " ").capitalize()
        return True
    props.pop("emergency", None)
    return False


def _key(e: dict) -> tuple[str, str, int]:
    return str(e.get("id")), str(e.get("code")), int(e.get("at") or 0)


class Log:
    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder
        self.lock = threading.Lock()
        # (id, code) -> the open emergency: {"at", "last", "hits", "written", "written_hits", "source", "by": set()}
        self.active: dict[tuple[str, str], dict] = {}
        self.loaded = False
        self.to_check: collections.deque = collections.deque(maxlen=300)  # (id, code, at, heard at) for adsb.lol

    def _file(self) -> Path:
        return (self.folder or local.home() / "live") / "emergencies.jsonl"

    def _load(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        for e in self.recent(1):
            last = e.get("last") or e["at"]
            if e.get("cleared"):
                continue
            k = (e["id"], e["code"])
            if k not in self.active or self.active[k]["at"] < e["at"]:
                self.active[k] = {"at": e["at"], "last": last, "hits": e.get("hits") or 1, "written": last,
                                  "written_hits": e.get("hits") or 1, "source": e.get("source"), "by": set(e.get("sources") or [])}

    def _write(self, lines: list[dict]) -> None:
        if not lines:
            return
        f = self._file()
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as out:
            for e in lines:
                out.write(json.dumps(e, ensure_ascii=False) + "\n")

    def note(self, feats: list[dict], source: str, now: float | None = None) -> int:
        """Write the planes in an emergency that were not already written; returns how many new.
        Planes not in an emergency may be passed too: one that was in an emergency is marked cleared."""
        now = now or time.time()
        new, more = [], []
        with self.lock:
            self._load()
            open_ids = {k[0] for k in self.active}
            for f in feats:
                p = f.get("properties") or {}
                pid = str(p.get("id") or "")
                if not pid:
                    continue
                if not p.get("emergency"):
                    if pid in open_ids:
                        for k in [k for k in self.active if k[0] == pid]:
                            a = self.active.pop(k)
                            if now - a["last"] < SAME:
                                more.append({"kind": "end", "id": k[0], "code": k[1], "at": a["at"], "cleared": round(now),
                                             "last": round(a["last"]), "hits": a["hits"]})
                        open_ids.discard(pid)
                    continue
                key = (pid, str(p.get("squawk") or p["emergency"]))
                a = self.active.get(key)
                if a and now - a["last"] < SAME:
                    if now - a["last"] >= 30:  # the same answer read twice is not a second hearing
                        a["hits"] += 1
                    a["last"] = now
                    if source not in a["by"] and source != a["source"]:
                        a["by"].add(source)
                        more.append({"kind": "check", "id": key[0], "code": key[1], "at": a["at"], "by": source, "when": round(now),
                                     "squawk": p.get("squawk"), "agrees": True, "heard": True})
                    if a["hits"] > a["written_hits"] and now - a["written"] >= MORE_EVERY:
                        more.append({"kind": "more", "id": key[0], "code": key[1], "at": a["at"], "last": round(now), "hits": a["hits"]})
                        a["written"], a["written_hits"] = now, a["hits"]
                    continue
                lon, lat = f["geometry"]["coordinates"][:2]
                at = round(now)
                self.active[key] = {"at": at, "last": now, "hits": 1, "written": now, "written_hits": 1, "source": source, "by": set()}
                new.append({"at": at, "id": key[0], "code": key[1], "what": p["emergency"], "callsign": p.get("callsign"),
                            "airline": p.get("airline"), "model": p.get("model") or p.get("description") or p.get("aircraft"),
                            "type": p.get("type") or p.get("aircraft"), "reg": p.get("reg") or p.get("registration"),
                            "country": p.get("country"), "altitude_m": p.get("altitude_m"), "lon": lon, "lat": lat, "source": source})
                if source != "adsb.lol":
                    self.to_check.append((key[0], key[1], at, now))
            if len(self.active) > 5000:
                self.active = {k: v for k, v in self.active.items() if now - v["last"] < SAME}
            try:
                self._write(new + more)
            except OSError:
                return 0
        return len(new)

    def add_check(self, pid: str, code: str, at: int, by: str, when: float, squawk: str | None, agrees: bool, heard: bool) -> None:
        with self.lock:
            a = self.active.get((pid, code))
            if a and agrees:
                a["by"].add(by)
            try:
                self._write([{"kind": "check", "id": pid, "code": code, "at": at, "by": by, "when": round(when),
                              "squawk": squawk, "agrees": agrees, "heard": heard}])
            except OSError:
                pass

    def recent(self, days: float = 7, now: float | None = None) -> list[dict]:
        """The emergencies of the last days, newest first, with what later lines added:
        last (heard with the code until), hits, cleared, sources and checks."""
        since = (now or time.time()) - days * 86400
        try:
            lines = self._file().read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        rows: dict[tuple, dict] = {}
        extra: list[dict] = []
        for ln in lines:
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            if e.get("at", 0) < since:
                continue
            if e.get("kind"):
                extra.append(e)
            else:
                rows[_key(e)] = e
        for x in extra:
            e = rows.get(_key(x))
            if e is None:
                continue
            k = x["kind"]
            if k in ("more", "end"):
                e["last"] = max(e.get("last") or 0, x.get("last") or 0) or None
                e["hits"] = max(e.get("hits") or 1, x.get("hits") or 1)
                if k == "end":
                    e["cleared"] = x.get("cleared")
            elif k == "check":
                e.setdefault("checks", []).append({c: x.get(c) for c in ("by", "when", "squawk", "agrees", "heard")})
        out = sorted(rows.values(), key=lambda e: e["at"], reverse=True)
        for e in out:
            e["sources"] = sorted({e.get("source")} | {c["by"] for c in e.get("checks") or [] if c.get("agrees")} - {None})
        return out


def check_state(e: dict) -> dict:
    """Whether a second source backs the emergency up: confirmed, repeated, contradicted or once."""
    checks = e.get("checks") or []
    agree = [c for c in checks if c.get("agrees")]
    if e.get("source") == "adsb.lol" or agree:
        by = sorted({c["by"] for c in agree} | ({"adsb.lol"} if e.get("source") == "adsb.lol" else set()) - {e.get("source")})
        both = f"{e.get('source')} and {', '.join(by)}" if by else e.get("source")
        return {"state": "confirmed", "label": f"Heard by {both}" if by else "Heard by adsb.lol's receivers",
                "note": "The code came from adsb.lol's receivers, which check it against several messages." if not by else None}
    held = (e.get("last") or e["at"]) - e["at"]
    if (e.get("hits") or 1) >= 2 and held >= 120:
        return {"state": "repeated", "label": f"Heard again over {max(1, round(held / 60))} min", "note": None}
    other = next((c for c in checks if c.get("heard") and not c.get("agrees")), None)
    if other:
        lag = max(0, (other.get("when") or e["at"]) - e["at"])
        when = "at the same time" if lag < 90 else f"{round(lag / 60)} min later"
        return {"state": "contradicted", "label": "Likely a false reading",
                "note": f"adsb.lol heard this plane squawking {other.get('squawk') or 'a normal code'} {when}."}
    if any(c.get("heard") is False for c in checks):
        return {"state": "once", "label": "Heard once", "note": "adsb.lol's receivers did not hear this plane to check."}
    return {"state": "once", "label": "Heard once", "note": "Not checked against a second source."}


# ----------------------------------------------------------------------------- second opinion and follow-ups
class Checker:
    """While the app runs: asks adsb.lol for each emergency OpenSky reports (one plane per request,
    a second apart), lists adsb.lol's planes squawking each code every few minutes, and works
    through the slower follow-ups (routes, OpenSky flight records, Aviation Herald headlines)."""

    SQK_EVERY = 3 * 60
    FOLLOW_EVERY = 10 * 60
    REPORTS_EVERY = 6 * 3600
    STALE = 10 * 60  # a check asked later than this after hearing it says nothing about that moment

    def __init__(self, log_: Log) -> None:
        self.log = log_
        self.thread: threading.Thread | None = None
        self.last_sqk = 0.0
        self.last_follow = 0.0
        self.error: str | None = None
        self.follow: Callable[[], None] | None = None
        self.reports: Callable[[], None] | None = None
        self.last_reports = 0.0
        self.wake = threading.Event()

    def start(self, settings_fn: Callable[[], dict]) -> None:
        if self.thread and self.thread.is_alive():
            return

        def run() -> None:
            time.sleep(90)
            while True:
                try:
                    s = settings_fn() or {}
                    if s.get("plane_emergencies", True) and s.get("emergency_checks", True):
                        self.round()
                except Exception as exc:  # noqa: BLE001 - tried again next round
                    log.warning("emergency checks: %s", exc)
                    self.error = str(exc)[:200]
                self.wake.wait(20)
                self.wake.clear()

        self.thread = threading.Thread(target=run, daemon=True, name="emergency-checks")
        self.thread.start()

    def round(self, now: float | None = None) -> None:
        import httpx

        now = now or time.time()
        with httpx.Client(timeout=15, headers=UA) as client:
            self.check_queue(client, now)
            if now - self.last_sqk >= self.SQK_EVERY:
                self.last_sqk = now
                self.poll_codes(client, now)
        if self.follow and now - self.last_follow >= self.FOLLOW_EVERY:
            self.last_follow = now
            self.follow()
        if self.reports and now - self.last_reports >= self.REPORTS_EVERY:
            self.last_reports = now
            self.reports()

    def check_queue(self, client, now: float, most: int = 30) -> int:
        done = 0
        while self.log.to_check and done < most:
            pid, code, at, heard = self.log.to_check.popleft()
            if now - heard > self.STALE:
                continue
            if done:
                time.sleep(1.0)
            try:
                r = client.get(ADSB_HEX.format(pid.lower()))
                r.raise_for_status()
                ac = (r.json().get("ac") or [None])[0]
            except Exception as exc:  # noqa: BLE001 - this one stays unchecked
                self.error = f"adsb.lol did not answer ({exc.__class__.__name__})"
                break
            done += 1
            if not ac:
                self.log.add_check(pid, code, at, "adsb.lol", time.time(), None, False, False)
                continue
            sq = str(ac.get("squawk") or "") or None
            em = str(ac.get("emergency") or "none").lower()
            agrees = sq == code or em not in ("none", "")
            self.log.add_check(pid, code, at, "adsb.lol", time.time(), sq, agrees, True)
        return done

    def poll_codes(self, client, now: float) -> int:
        """adsb.lol's lists of planes squawking each code: new ones are logged, ones OpenSky reported are confirmed."""
        feats = []
        for code in CODES:
            try:
                r = client.get(ADSB_SQK.format(code))
                r.raise_for_status()
                acs = r.json().get("ac") or []
            except Exception as exc:  # noqa: BLE001 - the next poll tries again
                self.error = f"adsb.lol did not answer ({exc.__class__.__name__})"
                return 0
            for a in acs:
                if a.get("lat") is None or a.get("lon") is None or str(a.get("squawk") or "") != code:
                    continue
                alt = a.get("alt_baro")
                p = {"id": a.get("hex"), "callsign": (a.get("flight") or "").strip() or None, "squawk": code,
                     "registration": a.get("r"), "aircraft": a.get("t"), "description": a.get("desc"),
                     "altitude_m": round(alt * 0.3048) if isinstance(alt, (int, float)) else None}
                from worldmodel_api.airlines import airline

                al = airline(p["callsign"])
                p["airline"] = al["name"] if al else None
                tag(p)
                feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(a["lon"], 4), round(a["lat"], 4)]},
                              "properties": p})
            time.sleep(0.5)
        self.error = None
        return self.log.note(feats, "adsb.lol", now) if feats else 0


LOG = Log()
CHECKER = Checker(LOG)
