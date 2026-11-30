"""Planes squawking an emergency code: 7700 (general emergency), 7600 (radio failure), 7500
(unlawful interference). The code comes with each plane OpenSky and adsb.lol send; the map rings
those planes in red and each one heard is written once to var/live/emergencies.jsonl, so the
Ships and planes page can list the last days' emergencies, including ones nobody was looking at.

Most 7700s end in an ordinary landing (a sick passenger, a warning light); a 7500 is very often a
mistyped code that the crew corrects within a minute.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from worldmodel_contract import local

CODES = {"7700": "General emergency", "7600": "Radio failure", "7500": "Unlawful interference (hijack)"}
SAME = 3 * 3600   # the same plane and code within this many seconds is one emergency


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


class Log:
    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder
        self.lock = threading.Lock()
        self.seen: dict[tuple[str, str], float] = {}
        self.loaded = False

    def _file(self) -> Path:
        return (self.folder or local.home() / "live") / "emergencies.jsonl"

    def _load(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        for e in self.recent(1):
            self.seen[(e["id"], e["code"])] = e["at"]

    def note(self, feats: list[dict], source: str, now: float | None = None) -> int:
        """Write the planes in an emergency that were not already written; returns how many."""
        now = now or time.time()
        new = []
        with self.lock:
            self._load()
            for f in feats:
                p = f.get("properties") or {}
                if not p.get("emergency") or not p.get("id"):
                    continue
                key = (str(p["id"]), str(p.get("squawk") or p["emergency"]))
                if now - self.seen.get(key, 0) < SAME:
                    self.seen[key] = now
                    continue
                self.seen[key] = now
                lon, lat = f["geometry"]["coordinates"][:2]
                new.append({"at": round(now), "id": key[0], "code": key[1], "what": p["emergency"], "callsign": p.get("callsign"),
                            "airline": p.get("airline"), "model": p.get("model") or p.get("aircraft"), "reg": p.get("reg") or p.get("registration"),
                            "country": p.get("country"), "altitude_m": p.get("altitude_m"), "lon": lon, "lat": lat, "source": source})
            if not new:
                return 0
            try:
                f = self._file()
                f.parent.mkdir(parents=True, exist_ok=True)
                with f.open("a", encoding="utf-8") as out:
                    for e in new:
                        out.write(json.dumps(e, ensure_ascii=False) + "\n")
            except OSError:
                return 0
        return len(new)

    def recent(self, days: float = 7) -> list[dict]:
        since = time.time() - days * 86400
        try:
            lines = self._file().read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for ln in lines:
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            if e.get("at", 0) >= since:
                out.append(e)
        out.sort(key=lambda e: e["at"], reverse=True)
        return out


LOG = Log()
