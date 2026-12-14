"""Planes and ships now, for the part of the map in view, asked for only while the map's
live layers are on.

- Planes: OpenSky Network's state vectors for a box (anonymous, or with an API client in
  OPENSKY_CLIENT_ID / OPENSKY_CLIENT_SECRET for more requests a day). One request a minute
  at most with a client, every three minutes without; after a 429 nothing more is asked
  until OpenSky's wait is over, and the last planes stay on show.
  A view costing OpenSky's credits as much as the whole world (4) asks for the world once,
  which also covers the map's next moves; credits left today are counted (and read from
  OpenSky's X-Rate-Limit-Remaining) so the background world snapshot steps aside when they
  run low and the map you are looking at comes first.
- Ships: aisstream.io's websocket (AISSTREAM_API_KEY), listened to in a background thread
  for the box last asked for. Positions are kept for 20 minutes; the socket closes when no
  one has asked for five minutes. When the listener stops (bad key, blocked connection) the
  reason stays on show and it tries again after 30 seconds.
- Ships also from Open Waters AIS (openwaters.py, no key): asked every few minutes for the areas
  aisstream hears badly and for a small map view, merged with aisstream's ships by MMSI (the
  newer report wins). Its history fills in a ship's past track, saved positions and port calls.
"""

from __future__ import annotations

import json
import os
import threading
import time

import httpx

from worldmodel_api.airlines import airline
from worldmodel_api.live_common import (  # noqa: F401 - offered here too: callers use live.<name>
    SETTINGS_TTL, TIDY_EVERY, _SETTINGS_CACHE, _lon, _settings, _store, _typed_from, along, boxes, forget_settings, inside, log,
)


OPENSKY = "https://opensky-network.org/api/states/all"
OPENSKY_TOKEN = "https://auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token"
ROUTES_PER_ROUND = 100  # routes asked of adsbdb per part (one request each, 0.3 s apart; the table refreshes after each)
ROUTES_PER_RUN = 2000   # ... and per background run, about 12 minutes
PLANE_EVERY = 60.0     # seconds between OpenSky requests with an API client (and adsb.lol's)
PLANE_WORLD_EVERY = 5 * 60.0        # background whole-world requests with an OpenSky API client
PLANE_WORLD_EVERY_ANON = 60 * 60.0  # ... and without one (24 a day, about a quarter of the anonymous credits)
OPENSKY_DAY = 400          # OpenSky credits a day without an account (reset at midnight UTC) ...
OPENSKY_DAY_CLIENT = 4000  # ... and with an API client
TABLE_KEEP = 45.0  # seconds the planes table (and its counts) is kept before being worked out again
SAVED_FILL = 40 * 60.0  # a view outside the last OpenSky box shows saved positions up to this old
PLANE_EVERY_ANON = 180.0  # without one: anonymous users get about 400 credits a day, 1-4 a request


def credits(bx: list[tuple[float, float, float, float]]) -> int:
    """What OpenSky charges for asking these boxes: 1 up to 25 square degrees, 2 to 100, 3 to 400, 4 above (or the world)."""
    total = 0
    for w, s, e, n in bx:
        area = (e - w) * (n - s)
        total += 1 if area <= 25 else 2 if area <= 100 else 3 if area <= 400 else 4
    return total


def to_utc_midnight(now: float | None = None) -> float:
    """Seconds until OpenSky's credits start again (midnight UTC)."""
    now = time.time() if now is None else now
    return 86400 - (now % 86400)


# ----------------------------------------------------------------------------- planes (OpenSky)
PLANE_CATEGORY = {  # OpenSky's ADS-B emitter categories
    2: "Light (under 7 t)", 3: "Small (7 to 34 t)", 4: "Large (34 to 136 t)", 5: "Large, high wake (B757)",
    6: "Heavy (over 136 t)", 7: "High performance", 8: "Helicopter", 9: "Glider", 10: "Balloon or airship",
    11: "Parachutist", 12: "Ultralight", 14: "Drone", 15: "Spacecraft",
}


def plane_group(cat) -> str:
    """How the map draws a plane, from its ADS-B category."""
    if cat in (4, 5, 6):
        return "airliner"
    if cat in (2, 3, 12):
        return "light"
    if cat == 8:
        return "helicopter"
    if cat in (9, 10, 11):
        return "glider"
    if cat == 7:
        return "fast"
    if cat == 14:
        return "drone"
    return "unknown"


class Planes:
    def __init__(self, store=None, settings=None) -> None:
        self._store = store
        self._settings_fn = settings
        self._aircraft = None
        self.tidied = 0.0
        self.keeper: threading.Thread | None = None
        self.world_at = 0.0
        self.world_note: str | None = None
        self.route_thread: threading.Thread | None = None
        self.route_failed: dict[str, float] = {}
        self.route_note: str | None = None
        self.route_pause = 0.0
        self.lock = threading.Lock()
        self._fetching = False
        self.last_at = 0.0
        self.last_box: list | None = None
        self.last: dict | None = None
        self.token: tuple[str, float] | None = None
        self.blocked_until = 0.0
        self.blocked_why = ""
        self.last_error: str | None = None  # why the last background request failed
        # OpenSky credits left today: from its X-Rate-Limit-Remaining header when it sends one,
        # else counted here since midnight UTC.
        self.remaining: int | None = None
        self.spent = 0
        self.spent_day = int(time.time() // 86400)
        self._tables: dict = {}
        self._tables_lock = threading.Lock()
        self._table_build = threading.Lock()
        self._stale: dict[float, tuple] = {}  # hours -> the last table built (given while a new one builds)

    @property
    def store(self):
        if self._store is None:
            from worldmodel_contract import local

            from worldmodel_api.planestore import PlaneStore

            self._store = PlaneStore(local.home() / "live" / "planes")
        return self._store

    def settings(self) -> dict:
        return (self._settings_fn or _settings)() or {}

    @property
    def aircraft(self):
        if self._aircraft is None:
            from worldmodel_api.aircraftdb import AircraftDb

            self._aircraft = AircraftDb(self.store.folder)
        return self._aircraft

    def describe(self, p: dict) -> dict:
        """Add what the aircraft database knows (type, model, registration, flag, military) and a better
        map group when the plane sent no ADS-B category: by its type, else airliner when its callsign is
        an airline's."""
        info = self.aircraft.find(p.get("id")) if self.settings().get("planes_types", True) else {}
        al = airline(p.get("callsign"))
        p.update(type=info.get("type"), model=info.get("model"), reg=info.get("reg"), flag=info.get("flag"),
                 military=bool(info.get("military")), airline=al["name"] if al else None, airline_code=al["code"] if al else None)
        if (p.get("group") or "unknown") == "unknown":
            p["group"] = info.get("group") or ("airliner" if al else "unknown")
        return p

    def collecting(self) -> bool:
        return bool(self.settings().get("planes_collect", True))

    def world_every(self) -> float:
        """Seconds between background whole-world requests (0: off). A world request costs OpenSky
        4 credits: anonymous users get about 400 a day, an API client about 4,000."""
        s = self.settings()
        if not (s.get("live_planes", True) and s.get("planes_collect", True) and s.get("planes_world", True)):
            return 0.0
        client = os.environ.get("OPENSKY_CLIENT_ID") and os.environ.get("OPENSKY_CLIENT_SECRET")
        return PLANE_WORLD_EVERY if client else PLANE_WORLD_EVERY_ANON

    def start(self) -> None:
        """At app start: ask OpenSky for the whole world every so often and save it (Settings > Transport)."""
        if self.keeper and self.keeper.is_alive():
            return
        self.keeper = threading.Thread(target=self._keep, daemon=True, name="planes-world")
        self.keeper.start()

    def _keep(self) -> None:
        time.sleep(60)  # let the app start first
        while True:
            try:
                if self.settings().get("planes_types", True):
                    if self.aircraft.due():
                        self.aircraft.download()
                    elif not len(self.aircraft.keys):
                        self.aircraft.load()
            except Exception as exc:  # noqa: BLE001 - planes still show, by ADS-B category only
                log.warning("aircraft database: %s", exc)
            try:
                every = self.world_every()
                # The background world snapshot spends credits only while more than half of the share
                # of the day still to come is left, so it never uses up what the map needs while you look.
                need = self.day_credits() * 0.5 * to_utc_midnight() / 86400
                if every and time.time() - self.world_at >= every and self.left() - 4 >= need:
                    self.world_at = time.time()
                    got = self.get(-180, -90, 180, 90)
                    self.world_note = (f"Whole world at {time.strftime('%H:%M')}: {len(got.get('features') or []):,} planes."
                                       + (f" {got['error']}" if got.get("error") else ""))
            except Exception as exc:  # noqa: BLE001 - keep going
                log.warning("planes world: %s", exc)
            time.sleep(30)

    def _save(self, feats: list) -> None:
        """Keep every OpenSky answer's planes (Settings > Transport), and tidy the files hourly."""
        if not self.collecting():
            return
        try:
            self.store.add_many(feats)
            if time.time() - self.tidied >= TIDY_EVERY:
                self.tidied = time.time()
                keep = int(self.settings().get("planes_keep_days") or 30)
                threading.Thread(target=self.store.tidy, args=(keep,), daemon=True, name="planes-tidy").start()
        except Exception as exc:  # noqa: BLE001 - the map still gets its planes
            log.warning("plane store: %s", exc)

    def saved_at(self, when: float, west: float, south: float, east: float, north: float) -> dict:
        """Planes where they were at a saved time (the map's time slider)."""
        bx = boxes(west, south, east, north)
        try:
            found = self.store.at(when, bx)
        except Exception as exc:  # noqa: BLE001 - shown on the map
            return {"type": "FeatureCollection", "features": [], "count": 0, "error": f"Could not read saved planes ({exc.__class__.__name__})."}
        feats = []
        for v in found:
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(v["lon"], 4), round(v["lat"], 4)]},
                          "properties": self.describe({k: x for k, x in v.items() if k not in ("lat", "lon")})})
        when_txt = time.strftime("%d %b %Y %H:%M", time.localtime(when))
        return {"type": "FeatureCollection", "features": feats, "count": len(feats), "source": "OpenSky Network (saved)", "at": int(when),
                "note": f"Planes as saved at {when_txt}" + ("" if feats else ": none saved for this area and time")}

    def status(self) -> dict:
        from worldmodel_api.journeys import ROUTE_ERRORS

        try:
            out = self.store.status()
        except Exception as exc:  # noqa: BLE001
            out = {"days": 0, "bytes": 0, "first": None, "last": None, "error": str(exc)}
        return {**out, "collecting": self.collecting(), "keep_days": int(self.settings().get("planes_keep_days") or 30),
                "world_every_minutes": round(self.world_every() / 60), "world_note": self.world_note, "route_note": self.route_note,
                "route_errors": list(ROUTE_ERRORS)}

    def _kept(self, bx: list, error: str) -> dict:
        """The planes last read (if any), with why they are not new."""
        if not self.last:
            return {"type": "FeatureCollection", "features": [], "count": 0, "error": error}
        mins = max(1, round((time.time() - self.last_at) / 60))
        return {**self._with_saved(self._filter(self.last, bx), bx, outside_only=False), "error": f"{error} Showing planes from {mins} min ago."}

    def _with_saved(self, found: dict, bx: list, note: str | None = None, outside_only: bool = True) -> dict:
        """Planes of the last answer, plus the saved positions (from the whole-world requests and other
        views, up to SAVED_FILL old) of planes in the view that answer did not cover, so a view
        outside the last box still shows planes until its own request."""
        if not self.collecting():
            return {**found, **({"note": note} if note else {})}
        try:
            saved = self.store.at(time.time(), bx, back=SAVED_FILL)
        except Exception as exc:  # noqa: BLE001 - the last answer is still shown
            log.warning("plane store: %s", exc)
            saved = []
        have = {f["properties"].get("id") for f in found["features"]}
        extra = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(v["lon"], 4), round(v["lat"], 4)]},
                  "properties": self.describe({**{k: x for k, x in v.items() if k not in ("lat", "lon")}, "saved": True})}
                 for v in saved if v["id"] not in have and not (outside_only and self.last_box and inside(v["lon"], v["lat"], self.last_box))]
        if not extra:
            return {**found, **({"note": note} if note else {})}
        feats = found["features"] + extra
        mins = max(1, round(max(0.0, time.time() - min(f["properties"].get("seen") or time.time() for f in extra)) / 60))
        words = f"{len(extra):,} of these planes are where they were last saved (up to {mins} min ago)."
        return {**found, "features": feats, "count": len(feats), "note": f"{note} {words}" if note else words}

    def _auth(self, client: httpx.Client) -> dict:
        cid, secret = os.environ.get("OPENSKY_CLIENT_ID"), os.environ.get("OPENSKY_CLIENT_SECRET")
        if not cid or not secret:
            return {}
        if not self.token or self.token[1] < time.time() + 60:
            r = client.post(OPENSKY_TOKEN, data={"grant_type": "client_credentials", "client_id": cid, "client_secret": secret})
            r.raise_for_status()
            body = r.json()
            self.token = (body["access_token"], time.time() + float(body.get("expires_in", 1800)))
        return {"Authorization": f"Bearer {self.token[0]}"}

    def day_credits(self) -> int:
        return OPENSKY_DAY_CLIENT if os.environ.get("OPENSKY_CLIENT_ID") and os.environ.get("OPENSKY_CLIENT_SECRET") else OPENSKY_DAY

    def left(self) -> int:
        """Credits left today (OpenSky's own count when it gave one today, else ours)."""
        day = int(time.time() // 86400)
        if day != self.spent_day:
            self.spent_day, self.spent, self.remaining = day, 0, None
        mine = max(0, self.day_credits() - self.spent)
        return mine if self.remaining is None else min(self.remaining, mine)

    def get(self, west: float, south: float, east: float, north: float, wait: bool = True) -> dict:
        """Planes in the view. With wait=False (the map) a new OpenSky request runs in the background
        and this answers at once with the planes already known (the last answer and the saved
        positions, marked saved), with updating and retry_in so the map asks again shortly."""
        view = boxes(west, south, east, north)
        # A big view costs OpenSky's credits as much as the whole world: ask for the world, which
        # also covers the next moves of the map (the answer is still cut to the view).
        bx = [(-180.0, -90.0, 180.0, 90.0)] if credits(view) >= 4 else view
        every = PLANE_EVERY if os.environ.get("OPENSKY_CLIENT_ID") and os.environ.get("OPENSKY_CLIENT_SECRET") else PLANE_EVERY_ANON
        # The lock covers only the checks and the swap of the new answer: OpenSky can take up to
        # 20 s, and other views asking meanwhile get what is already here instead of waiting.
        with self.lock:
            fresh = time.time() - self.last_at < every
            if self.last and fresh and self.last_box and all(
                    any(w0 <= w and e <= e0 and s0 <= s and n <= n0 for w0, s0, e0, n0 in self.last_box) for w, s, e, n in view):
                return self._filter(self.last, view)
            if fresh and self.last:  # asked again too soon for a new box: what we have, marked as such
                return self._with_saved(self._filter(self.last, view), view,
                                        f"Planes refresh every {max(1, round(every / 60))} min; moved views fill in at the next.")
            if time.time() < self.blocked_until:  # OpenSky said wait: don't spend more requests
                return self._kept(view, self.blocked_why)
            busy = self._fetching
            self._fetching = True
        if busy:  # another view is asking OpenSky right now
            if not wait:
                return self._known(view)
            return self._kept(view, "Planes are being fetched; they show at the next reload.")
        if not wait:
            threading.Thread(target=self._fetch, args=(bx,), daemon=True, name="opensky").start()
            return self._known(view)
        return self._fetch(bx, view)

    def _fetch(self, bx: list, view: list | None = None) -> dict:
        """Ask OpenSky for the boxes, keep and save the answer, and give the planes in `view`."""
        try:
            states, error = self._ask(bx)
            if error and not states:
                self.last_error = error
                return self._kept(view or bx, error)
            feats = self._features(states)
            with self.lock:
                self.last = {"type": "FeatureCollection", "features": feats, "at": int(time.time())}
                self.last_at, self.last_box = time.time(), bx
                self.last_error = None
            self._save(feats)
            return self._filter(self.last, view or bx)
        except Exception as exc:  # noqa: BLE001 - in the background: kept for the next answer
            self.last_error = f"Planes could not be read ({exc.__class__.__name__})."
            if view is None:
                log.warning("planes: %s", exc)
                return {}
            raise
        finally:
            with self.lock:
                self._fetching = False

    def _known(self, view: list) -> dict:
        """While OpenSky is being asked: the planes already known in the view (the last answer, else
        the saved positions), at once, marked updating so the map asks again in a few seconds."""
        base = self._filter(self.last, view) if self.last else {"type": "FeatureCollection", "features": [], "count": 0}
        out = self._with_saved(base, view, outside_only=False)
        word = "Asking OpenSky for planes now"
        n = len(out.get("features") or [])
        why = f" (last try: {self.last_error})" if self.last_error else ""
        return {**out, "count": n, "updating": True, "retry_in": 4,
                "note": f"{word}{why}; showing {n:,} last known." if n else f"{word} (it can take up to 20 s){why}…"}

    def _ask(self, bx: list) -> tuple[list, str | None]:
        """OpenSky's states for the boxes (one request each), and why it stopped, if it did."""
        states, error = [], None
        try:
            with httpx.Client(timeout=20) as client:
                head = self._auth(client)
                for w, s, e, n in bx:
                    whole = (w, s, e, n) == (-180.0, -90.0, 180.0, 90.0)
                    params = {"extended": 1} if whole else {"lamin": s, "lomin": w, "lamax": n, "lomax": e, "extended": 1}
                    r = client.get(OPENSKY, params=params, headers=head)
                    self.left()  # starts a new day's count at midnight UTC
                    self.spent += credits([(w, s, e, n)])
                    told = (getattr(r, "headers", None) or {}).get("X-Rate-Limit-Remaining")
                    if told is not None and str(told).isdigit():
                        self.remaining = int(told)
                    if r.status_code == 429:
                        wait = r.headers.get("X-Rate-Limit-Retry-After-Seconds")
                        wait_s = float(wait) if wait and wait.replace(".", "", 1).isdigit() else 3600.0
                        self.blocked_until = time.time() + min(wait_s, 24 * 3600)
                        hours = max(1, round(wait_s / 3600))
                        error = (f"OpenSky's daily limit is used up; planes come back in about {hours} hour{'s' if hours != 1 else ''}"
                                 " (a free OpenSky API client in Settings > Keys gives more).")
                        self.blocked_why = error
                        break
                    if r.status_code in (401, 403) and head:
                        self.token = None
                        error = "OpenSky refused the API client: check OPENSKY_CLIENT_ID and OPENSKY_CLIENT_SECRET in Settings > Keys."
                        break
                    r.raise_for_status()
                    states += r.json().get("states") or []
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            error = f"OpenSky did not answer ({exc.__class__.__name__})."
        return states, error

    def _features(self, states: list) -> list:
        feats, seen = [], set()
        for st in states:
            if st[5] is None or st[6] is None or st[8] or st[0] in seen:  # no position, on the ground, or twice
                continue
            seen.add(st[0])
            cat = st[17] if len(st) > 17 and isinstance(st[17], int) else None
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(st[5], 4), round(st[6], 4)]},
                          "properties": {"id": st[0], "callsign": (st[1] or "").strip() or None, "country": st[2],
                                         "altitude_m": round(st[7]) if st[7] is not None else None,
                                         "speed_kmh": round(st[9] * 3.6) if st[9] is not None else None,
                                         "heading": round(st[10]) if st[10] is not None else 0,
                                         "climb_ms": round(st[11], 1) if len(st) > 11 and st[11] is not None else None,
                                         "squawk": st[14] if len(st) > 14 else None,
                                         "seen": st[4] if len(st) > 4 else None,
                                         "category": cat, "group": plane_group(cat)}})
            self.describe(feats[-1]["properties"])
        _note_emergencies(feats, "OpenSky")
        return feats

    def flights(self, icao: str | None, callsign: str | None, days: float = 30) -> dict:
        """The flights saved for one aircraft, or for every aircraft that flew a callsign, with each
        one's route when it was looked up (kept 3 days)."""
        from worldmodel_api.journeys import ROUTE_HISTORY, _key

        found = self.store.flights(time.time() - days * 86400, time.time() + 60, icao=icao, callsign=callsign)
        for f in found[:300]:
            hit = self.store.lookup("route", _key(f["callsign"]), ROUTE_HISTORY) if f["callsign"] and airline(f["callsign"]) else None
            ports = ((hit[0] or {}).get("airports") or []) if hit else []
            f["from"], f["to"] = (_place(ports[0]), _place(ports[-1])) if len(ports) >= 2 else (None, None)
            f["airline"] = (airline(f["callsign"]) or {}).get("name")
        return {"flights": found[:300], "days": days, "icao": icao, "callsign": callsign,
                "note": "Cut from the positions saved here (every 4 minutes while in the air and in a fetched area): a new flight starts "
                        "when the callsign changes, after 3 hours unheard, or when the plane was low before and after 20 minutes or more unheard. Planes out of the map's "
                        "view are only seen at the whole-world requests, so short flights there can be missed or joined."}

    def table(self, hours: float = 1) -> dict:
        """Every plane from the last OpenSky answer, and (when saving) every plane saved in the last
        `hours`, each at its latest position, for the planes table. Kept TABLE_KEEP seconds (the
        table, its counts and the Plane counts filters all ask, and reading a day of positions is slow)."""
        key = (hours, (self.last or {}).get("at"))
        with self._tables_lock:
            hit = self._tables.get(key)
        if hit and time.monotonic() - hit[0] < TABLE_KEEP:
            return hit[1]
        if not self._table_build.acquire(blocking=False):
            # Being built by another ask: the last table for these hours meanwhile, when there is one,
            # instead of holding a request thread (each map move asks; they used to queue here).
            with self._tables_lock:
                older = max((v for k, v in self._tables.items() if k[0] == hours), key=lambda v: v[0], default=None)
                if older is None:
                    older = self._stale.get(hours)
            if older is not None:
                return older[1]
            self._table_build.acquire()
        try:  # one build at a time: the table, its counts and filters ask together
            with self._tables_lock:
                hit = self._tables.get(key)
            if hit and time.monotonic() - hit[0] < TABLE_KEEP:
                return hit[1]
            out = self._table(hours)
        finally:
            self._table_build.release()
        with self._tables_lock:
            self._tables = {k: v for k, v in self._tables.items() if time.monotonic() - v[0] < TABLE_KEEP}
            self._tables[key] = (time.monotonic(), out)
            self._stale[hours] = self._tables[key]
        return out

    def _table(self, hours: float) -> dict:
        feats = {f["properties"]["id"]: f for f in (self.last or {}).get("features") or []}
        if self.collecting() and hours > 0:
            try:
                for v in self.store.at(time.time(), [(-180, -90, 180, 90)], back=hours * 3600):
                    if v["id"] not in feats:
                        feats[v["id"]] = {"geometry": {"coordinates": [v["lon"], v["lat"]]},
                                          "properties": {k: x for k, x in v.items() if k not in ("lat", "lon")}}
            except Exception as exc:  # noqa: BLE001 - the last answer still shows
                log.warning("plane store: table: %s", exc)
        self._fill_routes(list(feats.values()))
        rows = []
        for f in feats.values():
            p = dict(f["properties"])
            p["lon"], p["lat"] = f["geometry"]["coordinates"]
            p["category_name"] = PLANE_CATEGORY.get(p.get("category")) if p.get("category") is not None else None
            if "airline_code" not in p:
                self.describe(p)
            al = airline(p.get("callsign"))
            p["airline"], p["airline_code"], p["airline_country"] = (al["name"], al["code"], al["country"]) if al else (None, None, None)
            p["from"] = p["to"] = None
            if al:
                from worldmodel_api.journeys import ROUTE_HISTORY, _key

                hit = self.store.lookup("route", _key(p["callsign"]), ROUTE_HISTORY)
                ports = ((hit[0] or {}).get("airports") or []) if hit else []
                if len(ports) >= 2:
                    p["from"], p["to"] = _place(ports[0]), _place(ports[-1])
                    p["route_plausible"] = hit[0].get("plausible", True)
            rows.append(p)
        return {"planes": rows, "at": (self.last or {}).get("at"), "source": "OpenSky Network", "route_note": self.route_note,
                "note": "The planes in the map's area from the last request (the map asks every one to three minutes while Planes now is on)"
                        + (f", and every plane saved in the last {hours:g} hour{'s' if hours != 1 else ''}." if self.collecting() and hours > 0 else ".")}

    @staticmethod
    def _filter(found: dict, bx: list) -> dict:
        feats = [f for f in found["features"] if inside(*f["geometry"]["coordinates"], bx)]
        return {**found, "features": feats, "count": len(feats), "source": "OpenSky Network"}

    def _fill_routes(self, feats: list) -> None:
        """Ask adsbdb, in the background and a few at a time, the routes of airline flights in the
        table not yet known; each answer is kept (3 days), so a callsign is asked only once."""
        if (self.route_thread and self.route_thread.is_alive()) or time.time() < self.route_pause:
            return
        from worldmodel_api.journeys import ROUTE_HISTORY, ROUTE_KEEP, ROUTE_MISS, _key

        def known(cs):
            hit = self.store.lookup("route", cs, ROUTE_KEEP)
            return hit is not None and (hit[0] is not None or time.time() - hit[1] < ROUTE_MISS)

        want = []
        for f in feats:
            p = f["properties"]
            cs = _key(p.get("callsign") or "")
            if cs and airline(cs) and not known(cs) and time.time() - self.route_failed.get(cs, 0) > 3600:
                lon, lat = f["geometry"]["coordinates"]
                want.append((cs, lat, lon))
        if not want:
            return

        def run(todo):
            from worldmodel_api import journeys

            asked = found = 0
            for k in range(0, len(todo), ROUTES_PER_ROUND):  # a part at a time, each shown in the table as it comes
                batch = todo[k:k + ROUTES_PER_ROUND]
                try:
                    got = journeys.routes(batch)
                except Exception as exc:  # noqa: BLE001 - tried again later
                    log.warning("adsbdb routes: %s", exc)
                    self.route_note = f"Routes: adsbdb did not answer at {time.strftime('%H:%M')} ({exc.__class__.__name__}: {str(exc)[:160]}); trying again in 10 minutes."
                    self.route_pause = time.time() + 600
                    return
                self.store.keep_many("route", {cs: got[cs] for cs, _, _ in batch if cs in got}, ROUTE_HISTORY)
                with self._tables_lock:  # the tables kept show the new routes at their next ask
                    self._tables = {}
                asked += len(got)
                found += sum(1 for cs, _, _ in batch if got.get(cs))
                left = len(todo) - k - len(got)
                self.route_note = (f"Routes: asked adsbdb for {asked:,} flights by {time.strftime('%H:%M')}, {found:,} found"
                                   + (f"; {left:,} still to ask." if left > 0 else "."))
                for cs, _, _ in batch:
                    if cs in got and got[cs] is None:
                        self.route_failed[cs] = time.time()
                if len(got) < len(batch):  # adsbdb asked us to slow down: the rest next time
                    return

        self.route_thread = threading.Thread(target=run, args=(want[:ROUTES_PER_RUN],), daemon=True, name="plane-routes")
        self.route_thread.start()


def _place(a: dict) -> dict:
    return {"name": a.get("name"), "iata": a.get("iata"), "icao": a.get("icao"), "city": a.get("city"), "country": a.get("country")}


# ----------------------------------------------------------------------------- military planes (adsb.lol)
ADSB_LOL_MIL = "https://api.adsb.lol/v2/mil"


class MilitaryPlanes:
    """Every plane adsb.lol's receivers flag as military, worldwide, asked for at most once a minute
    and filtered to the window. ODbL; volunteers' receivers, so coverage is thin over the sea."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.last_at = 0.0
        self.last: dict | None = None
        self.error: str | None = None
        self.fetching: threading.Thread | None = None

    def get(self, west: float, south: float, east: float, north: float, wait: bool = True) -> dict:
        """Military planes in the window. With wait=False (the map) a new request to adsb.lol runs in
        the background and this answers at once with the last planes, marked updating."""
        bx = boxes(west, south, east, north)
        with self.lock:
            due = not self.last or time.time() - self.last_at >= PLANE_EVERY
            running = self.fetching is not None and self.fetching.is_alive()
            if due and not running and not wait:
                self.fetching = threading.Thread(target=self._fetch, daemon=True, name="adsb-lol-mil")
                self.fetching.start()
                running = True
        if due and wait:
            self._fetch()
        with self.lock:
            if not self.last:
                if running and not wait:
                    return {"type": "FeatureCollection", "features": [], "count": 0, "updating": True, "retry_in": 4,
                            "note": "Asking adsb.lol for military planes now…"}
                return {"type": "FeatureCollection", "features": [], "count": 0, "error": self.error or "adsb.lol did not answer."}
            feats = [f for f in self.last["features"] if inside(*f["geometry"]["coordinates"], bx)]
            out = {**self.last, "features": feats, "count": len(feats), "source": "adsb.lol (military)"}
            if running and not wait and due:
                out.update(updating=True, retry_in=4)
            return out

    def _fetch(self) -> None:
        try:
            with httpx.Client(timeout=20, headers={"User-Agent": "worldmodel (personal research tool)"}) as client:
                r = client.get(ADSB_LOL_MIL)
                r.raise_for_status()
                ac = r.json().get("ac") or []
        except (httpx.HTTPError, ValueError) as exc:
            with self.lock:
                self.error = f"adsb.lol did not answer ({exc.__class__.__name__})."
            return
        feats = []
        for a in ac:
            lat, lon = a.get("lat"), a.get("lon")
            if lat is None or lon is None or a.get("alt_baro") == "ground":
                continue
            alt = a.get("alt_baro")
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 4), round(lat, 4)]},
                          "properties": {"id": a.get("hex"), "callsign": (a.get("flight") or "").strip() or None,
                                         "registration": a.get("r"), "aircraft": a.get("t"), "description": a.get("desc"),
                                         "military": True,
                                         "altitude_m": round(alt * 0.3048) if isinstance(alt, (int, float)) else None,
                                         "speed_kmh": round(a["gs"] * 1.852) if isinstance(a.get("gs"), (int, float)) else None,
                                         "heading": round(a.get("track") or 0),
                                         "squawk": a.get("squawk"), "emergency": a.get("emergency")}})
        _note_emergencies(feats, "adsb.lol")
        with self.lock:
            self.last = {"type": "FeatureCollection", "features": feats, "at": int(time.time())}
            self.last_at, self.error = time.time(), None


def _note_emergencies(feats: list, source: str) -> None:
    """Ring planes squawking 7700, 7600 or 7500 and write each one once to the emergencies log
    (Settings > Transport: plane_emergencies)."""
    from worldmodel_api import emergencies

    if not _settings().get("plane_emergencies", True):
        for f in feats:
            f["properties"].pop("emergency", None)
        return
    hit = [f for f in feats if emergencies.tag(f["properties"])]
    if hit or emergencies.LOG.active:
        try:  # all planes go in: one heard again without its code marks that emergency cleared
            emergencies.LOG.note(feats, source)
        except Exception:  # noqa: BLE001 - the log must never stop the planes
            pass


# Ships live in live_ships.py; every name is offered here as before (live.SHIPS, live.thin_ships ...).
from worldmodel_api.live_ships import *  # noqa: E402,F401,F403
from worldmodel_api.live_ships import (  # noqa: E402,F401 - names starting with _ that callers use
    _static, _cargo, _ship_feature, _wait_words, _ship_error,
)

PLANES = Planes()
MIL_PLANES = MilitaryPlanes()
SHIPS = Ships()
