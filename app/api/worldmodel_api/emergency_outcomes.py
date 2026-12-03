"""What became of each plane emergency, and the counts for the Emergencies tab's strip.

Outcomes are worked out in three ways, each marked with where it came from:
- estimated: from this plane's positions saved here (planestore.py) after the emergency, compared
  with the route its callsign usually flies (adsbdb) and the airport it took off from;
- record: OpenSky's own record of the flight (departure and arrival airports it estimates each
  night; needs an OpenSky API client in Settings > Keys);
- report: an Aviation Herald headline about the same airline, plane type and day (read from its
  front page every six hours; one page, nothing else is fetched).

Only emergencies a second source backs up (or that were heard more than once) get the slower
look-ups (route, OpenSky record), so the many one-off false readings cost no one anything.
"""

from __future__ import annotations

import html
import json
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from worldmodel_api import emergencies as em

log = logging.getLogger(__name__)

LOW_M = 2500        # last heard below this, near an airport: landed there
MAYBE_LOW_M = 4500  # ... below this and a little further: probably landed there
NEAR_KM = 30
MAYBE_KM = 60
GONE = 45 * 60      # no position for this long: the flight has ended (or left the area saved)
BEFORE, AFTER = 12 * 3600, 12 * 3600
FLIGHT_GAP = 3 * 3600
LANDED_GAP = 20 * 60
FINAL_AFTER = 24 * 3600  # an emergency this old has all the positions it will get: its outcome is kept
AVHERALD = "https://avherald.com/"
AVHERALD_SEARCH = "https://avherald.com/h?search_term={}&opt=0&dosearch=1"
OPENSKY_FLIGHTS = "https://opensky-network.org/api/flights/aircraft"
RECORD_AFTER = 26 * 3600  # OpenSky builds its flight records overnight
FOLLOW_STATES = ("confirmed", "repeated")

# Accident investigators of the country an emergency happened over: their list of investigations.
INVESTIGATORS = {
    "NZL": ("TAIC", "https://www.taic.org.nz/inquiries"),
    "AUS": ("ATSB", "https://www.atsb.gov.au/aviation-investigations"),
    "USA": ("NTSB", "https://data.ntsb.gov/carol-main-public/basic-search"),
    "GBR": ("AAIB", "https://www.gov.uk/aaib-reports"),
    "CAN": ("TSB", "https://www.tsb.gc.ca/eng/rapports-reports/aviation/index.html"),
    "FRA": ("BEA", "https://bea.aero/en/investigation-reports/"),
    "IRL": ("AAIU", "https://www.aaiu.ie/reports"),
}


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a = math.sin(math.radians(lat2 - lat1) / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(a)))


class Airports:
    """Airports in one-degree cells, for the nearest one to a point."""

    def __init__(self, index: dict) -> None:
        self.cells: dict[tuple[int, int], list[dict]] = {}
        seen = set()
        self.by_code = index
        for a in index.values():
            if id(a) in seen or a.get("lat") is None or a.get("lon") is None:
                continue
            seen.add(id(a))
            self.cells.setdefault((math.floor(a["lat"]), math.floor(a["lon"])), []).append(a)

    def nearest(self, lon: float, lat: float, within_km: float) -> tuple[dict | None, float]:
        best, best_d = None, within_km
        cy, cx = math.floor(lat), math.floor(lon)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for a in self.cells.get((cy + dy, (cx + dx + 180) % 360 - 180), []):
                    d = km(lat, lon, a["lat"], a["lon"])
                    if d < best_d:
                        best, best_d = a, d
        return best, best_d

    def code(self, c: str | None) -> dict | None:
        return self.by_code.get(re.sub(r"[^A-Z0-9]", "", str(c or "").upper())) if c else None


def flight_around(points: list[tuple], at: float) -> list[tuple]:
    """The saved positions of the flight the emergency happened on: (ts, lon, lat, alt) oldest first."""
    flights: list[list[tuple]] = []
    for p in points:
        if flights:
            prev = flights[-1][-1]
            gap = p[0] - prev[0]
            low = p[3] is not None and p[3] < LOW_M and prev[3] is not None and prev[3] < LOW_M
            if gap <= FLIGHT_GAP and not (gap > LANDED_GAP and low):
                flights[-1].append(p)
                continue
        flights.append([p])
    for f in flights:
        if f[0][0] - 600 <= at <= f[-1][0] + 600:
            return f
    after = [f for f in flights if 0 <= f[0][0] - at <= 1800]
    return after[0] if after else []


def _place(a: dict | None) -> str | None:
    if not a:
        return None
    code = a.get("iata") or a.get("icao")
    name = a.get("city") or a.get("name")
    return f"{name} ({code})" if code and name else name or code


def _same(a: dict | None, b: dict | None) -> bool:
    if not a or not b:
        return False
    for k in ("icao", "iata"):
        if a.get(k) and b.get(k) and str(a[k]).upper() == str(b[k]).upper():
            return True
    return a.get("lat") is not None and b.get("lat") is not None and km(a["lat"], a["lon"], b["lat"], b["lon"]) < 5


def from_positions(e: dict, pts: list[tuple], airports: Airports, now: float) -> dict:
    """The outcome worked out from the saved positions alone (no route)."""
    fl = flight_around(pts, e["at"])
    if not fl:
        return {"kind": "unknown", "label": "No positions saved after it", "basis": "estimated",
                "how": "No positions of this plane were saved here around the time (planes are saved while collecting is on)."}
    first, last = fl[0], fl[-1]
    took_off, _ = airports.nearest(first[1], first[2], NEAR_KM) if first[3] is not None and first[3] < LOW_M else (None, 0)
    if now - last[0] < GONE:
        return {"kind": "flying", "label": "Still flying", "basis": "estimated", "took_off": took_off,
                "how": f"Last saved position {round((now - last[0]) / 60)} min ago, {round(last[3] or 0):,} m up."}
    alt = last[3]
    near, d = (None, 0.0)
    if alt is not None and alt < MAYBE_LOW_M:
        near, d = airports.nearest(last[1], last[2], NEAR_KM if alt >= LOW_M else MAYBE_KM)
    out = {"basis": "estimated", "took_off": took_off, "last": {"at": last[0], "lon": last[1], "lat": last[2], "alt_m": alt},
           "after_min": max(0, round((last[0] - e["at"]) / 60))}
    if near:
        sure = alt < LOW_M and d < NEAR_KM
        far = max((km(first[2], first[1], p[2], p[1]) for p in fl), default=0) if took_off else 0
        out.update(airport=near, sure=sure,
                   how=f"Last saved position {round(alt):,} m up, {d:.0f} km from {_place(near)}.")
        if took_off and _same(near, took_off) and far > 30:
            out.update(kind="returned", label=f"Returned to {_place(near)}")
        else:
            out.update(kind="landed", label=f"{'Landed' if sure else 'Probably landed'} at {_place(near)}")
        return out
    if alt is not None and alt < LOW_M:
        out.update(kind="landed_unlisted", label="Came down away from listed airports",
                   how=f"Last saved position {round(alt):,} m up, with no airport with scheduled flights within {NEAR_KM} km.")
        return out
    out.update(kind="lost", label="Lost from view in the air",
               how=f"Last saved position {round(alt or 0):,} m up, {out['after_min']} min after the code: none later were saved (it may have flown out of what was collected).")
    return out


def with_route(out: dict, route: dict | None) -> dict:
    """Compare where it came down with the route its callsign flies: planned destination, return or diversion."""
    stops = (route or {}).get("airports") or []
    if len(stops) < 2:
        return out
    frm, to = stops[0], stops[-1]
    out["planned"] = {"from": _place(frm), "to": _place(to)}
    a = out.get("airport")
    if out.get("kind") in ("landed", "returned") and a:
        def say(word: str) -> str:
            return word if out.get("sure", True) else f"Probably {word.lower()}"
        if _same(a, to) or any(_same(a, s) for s in stops[1:-1]):
            out.update(kind="planned", label=f"{say('Landed')} at its planned destination, {_place(a)}")
        elif _same(a, frm):
            out.update(kind="returned", label=f"{say('Returned')} to {_place(a)}, where it set off")
        else:
            out.update(kind="diverted", label=f"{say('Diverted')} to {_place(a)} (planned {_place(to)})")
    return out


def from_record(rec: dict | None, airports: Airports) -> dict | None:
    """OpenSky's record of the flight: {"from": ICAO, "to": ICAO, "first", "last"} -> an outcome."""
    if not rec or not rec.get("to"):
        return None
    a = airports.code(rec["to"]) or {"icao": rec["to"], "name": rec["to"]}
    f = airports.code(rec.get("from")) if rec.get("from") else None
    out = {"basis": "record", "airport": a, "how": f"OpenSky's record of the flight: from {_place(f) or rec.get('from') or '?'} to {_place(a)}."}
    if f and _same(a, f):
        out.update(kind="returned", label=f"Returned to {_place(a)}")
    else:
        out.update(kind="landed", label=f"Landed at {_place(a)}")
    return out


# ----------------------------------------------------------------------------- Aviation Herald
_HEAD = re.compile(r'title="(?P<kind>Incident|Accident|Crash|Report|News)".{0,400}?<a href="/h\?article=(?P<id>[0-9a-f]+)[^"]*">\s*'
                   r'<span class="headline_avherald">(?P<title>[^<]+)</span>', re.DOTALL)
_TITLE = re.compile(r"^(?P<who>.+?) (?P<type>[A-Z][A-Z0-9]{1,4})(?: (?:at|near|over|enroute|en route|on approach to|before)\b(?P<place>.*?))? "
                    r"on (?P<mon>[A-Z][a-z]{2}) (?P<day>\d{1,2})(?:st|nd|rd|th) (?P<year>\d{4}), (?P<what>.+)$")
MONTHS = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}


def parse_avherald(page: str) -> list[dict]:
    """The headlines of Aviation Herald's front page: airline, type, place, day and what happened."""
    out = []
    for m in _HEAD.finditer(page):
        title = html.unescape(m.group("title")).strip()
        t = _TITLE.match(title)
        if not t or t.group("mon") not in MONTHS:
            continue
        out.append({"id": m.group("id"), "kind": m.group("kind"), "title": title, "url": f"https://avherald.com/h?article={m.group('id')}",
                    "who": t.group("who").strip(), "type": t.group("type"), "place": (t.group("place") or "").strip() or None,
                    "day": f"{t.group('year')}-{MONTHS[t.group('mon')]:02d}-{int(t.group('day')):02d}", "what": t.group("what").strip()})
    return out


def _words(s: str | None) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(s or "").lower())


def match_report(e: dict, heads: list[dict], airline_code: str | None, type_code: str | None) -> dict | None:
    """The Aviation Herald headline most likely about this emergency: same airline, same day (a day
    either side) and the same plane type when both say it."""
    if not e.get("airline") and not airline_code:
        return None
    day = datetime.fromtimestamp(e["at"], timezone.utc).date()
    name = _words(e.get("airline"))
    best = None
    for h in heads:
        try:
            hd = datetime.strptime(h["day"], "%Y-%m-%d").date()
        except (KeyError, ValueError):
            continue
        if abs((hd - day).days) > 1:
            continue
        who = _words(h.get("who"))
        same_airline = bool(who) and ((airline_code and h.get("who", "").upper() == airline_code.upper())
                                      or (name and who[0] == name[0]))
        if not same_airline:
            continue
        if type_code and h.get("type") and h["type"].upper() != type_code.upper():
            continue
        sure = "likely" if type_code and h.get("type") else "possible"
        score = (2 if sure == "likely" else 1) - abs((hd - day).days) * 0.5
        if not best or score > best[0]:
            best = (score, {**{k: h[k] for k in ("title", "url", "kind")}, "source": "Aviation Herald", "match": sure,
                            "how": "Same airline, plane type and day" if sure == "likely" else "Same airline and day (plane type not known here)"})
    return best[1] if best else None


class Reports:
    """Aviation Herald's front-page headlines, kept 180 days in <home>/live/avherald.json."""

    KEEP = 180 * 86400

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder
        self.lock = threading.Lock()
        self.error: str | None = None
        self.read_at: float | None = None

    def _file(self) -> Path:
        from worldmodel_contract import local

        return (self.folder or local.home() / "live") / "avherald.json"

    def heads(self) -> list[dict]:
        try:
            data = json.loads(self._file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        self.read_at = data.get("read_at")
        return list((data.get("heads") or {}).values())

    def add(self, heads: list[dict], now: float | None = None) -> int:
        now = now or time.time()
        with self.lock:
            try:
                data = json.loads(self._file().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            kept = data.get("heads") or {}
            new = 0
            for h in heads:
                if h["id"] not in kept:
                    new += 1
                kept[h["id"]] = {**h, "seen": kept.get(h["id"], {}).get("seen") or round(now)}
            kept = {k: v for k, v in kept.items() if now - (v.get("seen") or now) < self.KEEP}
            f = self._file()
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps({"read_at": round(now), "heads": kept}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(f)
            self.read_at = now
        return new

    def fetch(self) -> int:
        import httpx

        try:
            r = httpx.get(AVHERALD, timeout=30, follow_redirects=True,
                          headers={"User-Agent": "worldmodel (personal research tool)", "Accept": "text/html"})
            r.raise_for_status()
            heads = parse_avherald(r.text)
        except Exception as exc:  # noqa: BLE001 - tried again in six hours
            self.error = f"Aviation Herald did not answer ({exc.__class__.__name__})"
            return 0
        if not heads:
            self.error = "Aviation Herald's front page had no headlines this app could read (its layout may have changed)."
            return 0
        self.error = None
        return self.add(heads)


REPORTS = Reports()


# ----------------------------------------------------------------------------- putting it together
_kept: dict = {"data": None}
_kept_lock = threading.Lock()


def _kept_file() -> Path:
    from worldmodel_contract import local

    return local.home() / "live" / "emergency_outcomes.json"


def _kept_load() -> dict:
    with _kept_lock:
        if _kept["data"] is None:
            try:
                _kept["data"] = json.loads(_kept_file().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _kept["data"] = {}
        return _kept["data"]


def _kept_save(add: dict, now: float) -> None:
    with _kept_lock:
        data = _kept["data"] or {}
        data.update(add)
        for k in [k for k, v in data.items() if now - (v.get("_at") or now) > 400 * 86400]:
            data.pop(k, None)
        try:
            f = _kept_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            tmp.replace(f)
        except OSError as exc:
            log.warning("emergency outcomes: could not save: %s", exc)
        _kept["data"] = data


def rkey(e: dict) -> str:
    return f"{e['id']}|{e['code']}|{e['at']}"


def over(lon: float, lat: float) -> dict:
    try:
        from worldmodel_api.spotting import country_at

        hit = country_at(lon, lat)
    except Exception:  # noqa: BLE001 - no outlines: at sea then
        hit = None
    return {"iso3": hit[0], "name": hit[1]} if hit else {"iso3": None, "name": "Over the sea"}


def links(e: dict, where: dict) -> list[dict]:
    out = []
    q = e.get("reg") or " ".join(x for x in (e.get("airline"), e.get("type")) if x)
    if q:
        out.append({"label": "Aviation Herald", "href": AVHERALD_SEARCH.format(re.sub(r"\s+", "+", q.strip()))})
    inv = INVESTIGATORS.get(where.get("iso3") or "")
    if inv:
        out.append({"label": f"{inv[0]} investigations", "href": inv[1]})
    return out


def build(rows: list[dict], store, airport_index: dict, type_of=None, now: float | None = None) -> list[dict]:
    """Each emergency with its check, where it happened, its outcome and any matched report."""
    from worldmodel_api.airlines import airline

    now = now or time.time()
    airports = Airports(airport_index)
    kept = _kept_load()
    heads = REPORTS.heads()
    todo = [e for e in rows if rkey(e) not in kept]
    tracks: dict = {}
    if todo and store is not None:
        try:
            tracks = store.tracks_many([e["id"] for e in todo], min(e["at"] for e in todo) - BEFORE, max(e["at"] for e in todo) + AFTER)
        except Exception as exc:  # noqa: BLE001 - outcomes then say no positions
            log.warning("emergency outcomes: saved positions not read: %s", exc)
    new_kept = {}
    out = []
    for e in rows:
        k = rkey(e)
        e = dict(e)
        e["check"] = em.check_state(e)
        al = airline(e.get("callsign"))
        e["airline_code"] = al["code"] if al else None
        if not e.get("airline") and al:
            e["airline"] = al["name"]
        if not e.get("type") and type_of:
            try:
                e["type"] = type_of(e["id"])
            except Exception:  # noqa: BLE001 - no type then
                pass
        base = kept.get(k)
        if base is None:
            pos = from_positions(e, tracks.get(e["id"].lower(), []), airports, now)
            base = {"over": over(e["lon"], e["lat"]), "pos": pos, "type": e.get("type"), "_at": round(now)}
            if now - e["at"] > FINAL_AFTER:
                new_kept[k] = base
        e["over"] = base["over"]
        e["type"] = e.get("type") or base.get("type")
        res = dict(base["pos"])
        route = rec = None
        if store is not None and e["check"]["state"] in FOLLOW_STATES:
            if e.get("callsign"):
                hit = store.lookup("route", re.sub(r"[^A-Z0-9]", "", e["callsign"].upper()), 400 * 86400)
                route = hit[0] if hit else None
            hit = store.lookup("emflight", k, 400 * 86400)
            rec = hit[0] if hit else None
        res = with_route(res, route)
        rec_out = from_record(rec, airports)
        if rec_out and res.get("kind") in ("unknown", "lost", "landed_unlisted"):
            rec_out = with_route({**rec_out, "sure": True}, route)
            rec_out["also"] = res.get("label") if res.get("kind") != "unknown" else None
            res = rec_out
        elif rec_out:
            res["record"] = rec_out["how"]
        if e["check"]["state"] == "contradicted" and res.get("kind") not in ("planned", "diverted", "returned"):
            res = {**res, "label": f"{res['label']} (likely not a real emergency)"}
        if e.get("cleared"):
            mins = max(1, round((e["cleared"] - e["at"]) / 60))
            res["cleared"] = f"Code changed back after about {mins} min"
        e["outcome"] = res
        e["report"] = match_report(e, heads, e["airline_code"], e.get("type")) if e["check"]["state"] != "contradicted" else None
        e["links"] = links(e, e["over"])
        out.append(e)
    if new_kept:
        _kept_save(new_kept, now)
    return out


def follow_up(rows_fn, store, auth, settings_fn, most_routes: int = 15, most_records: int = 8) -> dict:
    """Slow look-ups for the emergencies a second source backs up: the callsign's route (adsbdb)
    and OpenSky's flight record (with an API client), each asked once and kept."""
    import os

    import httpx

    from worldmodel_api import journeys

    done = {"routes": 0, "records": 0}
    if store is None:
        return done
    now = time.time()
    rows = [e for e in rows_fn() if em.check_state(e)["state"] in FOLLOW_STATES]
    for e in rows:
        if done["routes"] >= most_routes:
            break
        cs = re.sub(r"[^A-Z0-9]", "", str(e.get("callsign") or "").upper())
        if not cs or not re.match(r"[A-Z]{3}\d", cs) or store.lookup("route", cs, journeys.ROUTE_HISTORY):
            continue
        got, ok = journeys._route(cs, None, None)
        if ok:
            store.keep("route", cs, got, journeys.ROUTE_HISTORY)
        done["routes"] += 1
        time.sleep(journeys.ROUTE_GAP)
    if not (os.environ.get("OPENSKY_CLIENT_ID") and os.environ.get("OPENSKY_CLIENT_SECRET")):
        return done
    try:
        with httpx.Client(timeout=20) as client:
            for e in rows:
                if done["records"] >= most_records:
                    break
                k = rkey(e)
                if now - e["at"] < RECORD_AFTER or now - e["at"] > 28 * 86400 or store.lookup("emflight", k, 400 * 86400):
                    continue
                r = client.get(OPENSKY_FLIGHTS, params={"icao24": e["id"].lower(), "begin": int(e["at"] - 86400), "end": int(e["at"] + 86400)},
                               headers=auth(client))
                done["records"] += 1
                if r.status_code == 404:
                    store.keep("emflight", k, None, 400 * 86400)
                    continue
                if r.status_code in (401, 403, 429):
                    break
                r.raise_for_status()
                store.keep("emflight", k, pick_record(r.json() or [], e["at"]), 400 * 86400)
                time.sleep(2)
    except Exception as exc:  # noqa: BLE001 - asked again next round
        log.info("emergency OpenSky records: %s", exc)
    return done


def pick_record(flights: list[dict], at: float) -> dict | None:
    """Of OpenSky's flights for a plane, the one in the air at the time (else the nearest)."""
    best, best_d = None, 6 * 3600
    for f in flights:
        a, b = f.get("firstSeen") or 0, f.get("lastSeen") or 0
        d = 0 if a - 600 <= at <= b + 600 else min(abs(at - a), abs(at - b))
        if d < best_d:
            best, best_d = f, d
    if not best:
        return None
    return {"from": best.get("estDepartureAirport"), "to": best.get("estArrivalAirport"), "first": best.get("firstSeen"),
            "last": best.get("lastSeen"), "callsign": (best.get("callsign") or "").strip() or None}
