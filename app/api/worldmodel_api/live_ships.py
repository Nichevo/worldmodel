"""Ships now: aisstream.io's websocket and Open Waters AIS, merged by MMSI (see live.py for the whole
picture). Split out of live.py; live.py still offers every name here, so callers use live.SHIPS."""

from __future__ import annotations

import asyncio
import collections
import csv
import json
import math
import os
import threading
import time

from worldmodel_contract import local
from worldmodel_contract.geo import km

from worldmodel_api.live_common import TIDY_EVERY, _settings, _store, _typed_from, along, boxes, inside, log

# ----------------------------------------------------------------------------- ships (aisstream.io)
AISSTREAM = "wss://stream.aisstream.io/v0/stream"
# aisstream.io closed its free websocket on 31 December 2026 (its home page says so; stream.aisstream.io no longer has an
# address, so each try failed with "getaddrinfo failed"). The app no longer connects; ships come from Open Waters AIS.
# WORLDMODEL_AISSTREAM=1 connects again, should it (or a copy of it at the same address) come back.
AISSTREAM_CLOSED = "31 December 2026"
REPEAT_LOG_EVERY = 6 * 3600  # the same failure, again and again, is written to the console once in this long
SHIP_KEEP = 20 * 60    # seconds a ship's last position is shown
SHIP_IDLE = 5 * 60     # the socket closes after this long without a request
MAX_SHIPS = 4000
COVER_EVERY = 300.0    # seconds between checks of how many ships are heard near each chokepoint
QUIET_FIRST_WAIT = 0.5  # seconds a map answer waits for the first working-out
QUIET_EVERY = 300.0    # seconds between workings-out of where the quiet (faded) ships are (each takes seconds of CPU)
TABLE_KEEP = 30.0      # seconds the ships table's rows (every ship known, with its ports) are kept
RETRY_AFTER = 30.0     # seconds before trying aisstream again after the listener stopped with an error
RETRY_MOST = 10 * 60   # ... doubling after each failure in a row, up to this
WORLD_RETRY = 15 * 60  # a whole-world snapshot cut short is tried again this much later
QUICK_RETRY = 3.0      # seconds before opening again a connection that was working (had brought reports for a while)
GOOD_FOR = 60.0        # ... "a while": a connection that lasted this long with reports was working
MAX_QUEUE = 20_000     # reports held while this side catches up (see _listen)
INBOX_MOST = 100_000   # reports read but not yet taken in (see _digest); past this the oldest are let go
STALE = 300            # seconds without a report before the connection is opened again
STALE_BUSY = 90        # ... or this many, on a connection that had been bringing a report a second or more
OPEN_TIMEOUT = 60      # aisstream can take 20 s or more to answer a new connection
WORLD_LISTEN = 10 * 60  # how long each whole-world snapshot listens
WORLD_FIRST_AFTER = 30 * 60  # the first whole-world snapshot this long after the app starts
DETAILS_EVERY = 300.0   # seconds between saves of the ships' details file
HISTORY_EVERY = 60.0    # seconds between ships whose history is filled in from Open Waters
HISTORY_DAYS = 30       # ... going back this many days unless openwaters_history_days says (at most the days kept)
REFILL_DAYS = 7         # ... each ship again after this many days
REFILL_NZ_DAYS = 3      # ... or this many for ships around New Zealand (gaps there are filled sooner)
# New Zealand waters (its EEZ and a margin, the Kermadecs and the Chathams too), whose ships of any
# kind are filled in first when Settings > openwaters_history_nz is on.
NZ_WATERS = [(160.0, -54.0, 180.0, -27.0), (-180.0, -54.0, -172.0, -27.0)]
SHIP_MESSAGES = ["PositionReport", "StandardClassBPositionReport", "ExtendedClassBPositionReport", "ShipStaticData", "StaticDataReport"]
# Where Ships are collected in the background (Settings > Transport). aisstream boxes are
# [[lat, lon], [lat, lon]]; these are (west, south, east, north) like boxes().
SHIP_AREAS = {
    "pacific": ("New Zealand, Australia and the South Pacific", [(110.0, -50.0, 180.0, 5.0), (-180.0, -50.0, -140.0, 5.0)]),
    "world": ("the whole world", [(-180.0, -90.0, 180.0, 90.0)]),
}


class Ships:
    """aisstream.io ships. With "Collect ships" on (the default) one connection stays open while the
    app runs, for the area chosen in Settings, and every ship's position is saved (shipstore.py),
    so the map shows ships at once and where they were at any saved time. With it off the
    connection is only open while the map asks, for the area in view, and nothing is saved."""

    def __init__(self, store=None, settings=_settings) -> None:
        self.lock = threading.Lock()
        self.ships: dict[int, dict] = {}
        self.box: list | None = None
        self.asked = 0.0
        self.thread: threading.Thread | None = None
        self.keeper: threading.Thread | None = None
        self.error: str | None = None
        self.failed_at = 0.0
        self.fails = 0               # failures in a row since aisstream last sent anything
        self._told: tuple | None = None  # the last failure written to the console (_tell_failed)
        self.conn_at = 0.0           # when the current connection opened, and reports on it so far
        self.conn_got = 0
        self.conn_got_now = 0        # reports on the connection open now (or that just closed)
        self.drops = 0               # working connections aisstream dropped and that were opened again at once
        self.sweep_got = 0           # reports and new ships in the current whole-world snapshot
        self.sweep_new = 0
        self.sweep_at = 0.0
        self.messages = 0          # messages read since the listener last started
        self.connected = False
        self.resubscribe = threading.Event()
        self._store = store
        self._settings_fn = settings
        self._settings: tuple[float, dict] = (0.0, {})
        self.tidied = 0.0
        self.details_saved = time.time()
        self.world_at = 0.0          # when the last whole-world snapshot started (0: not yet planned)
        self.world_until = 0.0       # while before this, the one connection listens to the whole world
        self.ports_fn = None         # () -> the port index (journeys.ports), set by the API at start
        self._port_grid: tuple[float, dict] | None = None
        self.world_note: str | None = None
        self._schedules = None
        self._services = None
        # Reports read off the connection wait here for the _digest thread. Reading and taking in are
        # apart so slow moments here (saving, a big map or table answer) never stop the reading: when
        # they did, aisstream's pong waited behind unread reports ("1011 keepalive ping timeout") or
        # aisstream gave up on the slow reader and closed without a word, every few minutes.
        self.inbox: collections.deque = collections.deque()
        self.inbox_lost = 0          # reports let go because the inbox was full
        self.digester: threading.Thread | None = None
        # Open Waters AIS (openwaters.py): its own thread, a second source beside aisstream.
        self._ow = None
        self.ow_thread: threading.Thread | None = None
        self.ow_view: list | None = None     # the last small map view asked for, waiting to be read
        self.ow_view_at: dict[tuple, float] = {}
        self.ow_areas_at = 0.0
        self.ow_history_at = 0.0
        self.ow_got = 0                      # ships taken from Open Waters since the app started
        self.ow_note: str | None = None
        self._filled: dict | None = None     # mmsi -> when its history was last filled in
        self._quiet: tuple | None = None     # (when, days, [(mmsi, last seen, feature)]): quiet ships, whole world
        self._quiet_busy = False
        self.chokepoints_fn = None   # () -> chokepoints with ships a day (journeys.chokepoints), set by the API at start
        self._cover: tuple[float, list] | None = None
        # The ships table's rows for every ship known (table): built at most once a TABLE_KEEP, one
        # build at a time, outside self.lock. Built under the lock for every ask, with 130,000 ships
        # kept and the map's table asking at each move, it held the lock for minutes: the map's ships,
        # the aisstream reports and Open Waters all waited behind it, and the request threads ran out.
        self._rows: tuple | None = None      # (monotonic when built, ports key, rows, {mmsi: schedule state})
        self._rows_build = threading.Lock()

    @property
    def ow(self):
        if self._ow is None:
            from worldmodel_api.openwaters import OpenWaters

            self._ow = OpenWaters()
        return self._ow

    def ow_on(self) -> bool:
        s = self.settings()
        return bool(s.get("live_ships", True)) and bool(s.get("openwaters_ships", True))

    @property
    def schedules(self):
        """Cargo ships' ETA history, port calls and bookings (schedules.py)."""
        if self._schedules is None:
            from worldmodel_api.schedules import Schedules

            self._schedules = Schedules(self.store.folder)
        return self._schedules

    @property
    def services(self):
        """Liner services learned from cargo ships' port calls, and gaps filled in (shipservices.py)."""
        if self._services is None:
            from worldmodel_api.shipservices import ServiceBook

            self._services = ServiceBook(self.store.folder)
        return self._services

    def port_xy(self, port: dict) -> dict | None:
        """Where a port is (the World Port Index), by its UN/LOCODE or name."""
        if self.ports_fn is None:
            return None
        try:
            index = self.ports_fn()
        except Exception:  # noqa: BLE001 - no ports loaded yet
            return None
        from worldmodel_api.schedules import _key

        return (index.get("code") or {}).get(_key(port.get("locode"))) or (index.get("name") or {}).get(_key(port.get("name")))

    def start_services(self) -> None:
        sch = self.schedules

        def calls():
            with sch.lock:
                return {m: [dict(c) for c in v] for m, v in sch.calls.items()}

        def details():
            return {m: {"name": d.get("name"), "imo": d.get("imo")} for m, d in list(self.store.details.items())
                    if 70 <= (d.get("kind") or 0) <= 79 or m in sch.calls}

        self.services.start(self.settings, lambda: calls() if self.schedules_on() else {}, details, lambda: dict(sch.carrier), self.port_xy)

    def schedules_on(self) -> bool:
        return self.collecting() and bool(self.settings().get("ship_schedules", True))

    def settings(self) -> dict:
        """Settings, read again at most every 10 seconds (take() asks for each message)."""
        if time.time() - self._settings[0] > 10:
            self._settings = (time.time(), self._settings_fn() or {})
        return self._settings[1]

    @property
    def store(self):
        if self._store is None:
            self._store = _store()
        return self._store

    # ------------------------------------------------------------------ what to listen to
    @staticmethod
    def key() -> str:
        """The aisstream.io key, or "" while aisstream.io is closed (aisstream_closed)."""
        if aisstream_closed():
            return ""
        return (os.environ.get("AISSTREAM_API_KEY") or "").strip()

    def collecting(self) -> bool:
        s = self.settings()
        return (bool(self.key()) or self.ow_on()) and bool(s.get("live_ships", True)) and bool(s.get("ships_collect", True))

    def area(self) -> tuple[str, list]:
        return SHIP_AREAS.get(str(self.settings().get("ships_area") or "pacific"), SHIP_AREAS["pacific"])

    def wanted_boxes(self) -> list:
        if self.collecting():
            # aisstream.io drops a key's connections when a second one opens, so the whole-world
            # snapshot uses the same connection: it widens to the world for ten minutes, then back.
            return SHIP_AREAS["world"][1] if time.time() < self.world_until else self.area()[1]
        with self.lock:
            return list(self.box or [])

    def wanted(self) -> bool:
        return bool(self.key()) and (self.collecting() or time.time() - self.asked < SHIP_IDLE)

    def world_every(self) -> float:
        """Seconds between whole-world snapshots (0: none). Only with the Pacific area collected."""
        if not self.collecting() or str(self.settings().get("ships_area") or "pacific") == "world":
            return 0.0
        return max(0.0, float(self.settings().get("ships_world_every_hours") or 0)) * 3600

    # ------------------------------------------------------------------ running
    def start(self) -> None:
        """At app start: fill the map from what was saved lately, and keep the collector going."""
        if self.keeper and self.keeper.is_alive():
            return
        try:
            for v in self.store.recent(SHIP_KEEP):
                if v.get("lat") is not None:
                    self.ships[v["id"]] = {k: x for k, x in v.items() if x is not None}
        except Exception as exc:  # noqa: BLE001 - an empty map until ships report
            log.warning("ship store: could not read recent ships: %s", exc)
        if aisstream_closed() and (os.environ.get("AISSTREAM_API_KEY") or "").strip():
            log.info("aisstream.io closed on %s: not connecting to it; ships come from Open Waters AIS. "
                     "AISSTREAM_API_KEY can be taken out of .env.", AISSTREAM_CLOSED)
        self.keeper = threading.Thread(target=self._keep, daemon=True, name="aisstream-keeper")
        self.keeper.start()
        self.schedules.start(self.settings, self.followed_cargo)
        self.start_services()
        self.ensure_ow()

    def followed_cargo(self, days: float = 2) -> list[dict]:
        """Cargo ships with an IMO number heard in the last `days`, newest first (whose lines' schedules are asked)."""
        from worldmodel_api.schedules import is_cargo

        cut = time.time() - days * 86400
        got = [{"id": m, "imo": d.get("imo"), "name": d.get("name"), "seen": d.get("last_seen") or 0}
               for m, d in list(self.store.details.items()) if is_cargo(d.get("kind")) and d.get("imo") and (d.get("last_seen") or 0) >= cut]
        return sorted(got, key=lambda r: -r["seen"])

    def _keep(self) -> None:
        while True:
            try:
                if self.collecting():
                    self.ensure()
                self.ensure_ow()
                every = self.world_every()
                if every and not self.world_at:  # the first snapshot half an hour after the app starts
                    self.world_at = time.time() - max(0.0, every - WORLD_FIRST_AFTER)
                if every and time.time() - self.world_at >= every and self.connected:
                    self.world_at, self.world_until = time.time(), time.time() + WORLD_LISTEN
                    self.sweep_at, self.sweep_got, self.sweep_new = time.time(), 0, 0
                    self.resubscribe.set()
                self.store.flush()  # positions waiting in memory, when reports are few
                if time.time() - self.details_saved >= DETAILS_EVERY:
                    self.details_saved = time.time()
                    self.store.save_details(int(self.settings().get("ships_keep_days") or 30))
                    if self._schedules is not None:
                        self._schedules.save(int(self.settings().get("schedules_keep_days") or 90))
                if time.time() - self.tidied >= TIDY_EVERY:
                    self.tidied = time.time()
                    self.store.tidy(int(self.settings().get("ships_keep_days") or 30))
            except Exception as exc:  # noqa: BLE001 - keep going
                log.warning("ship collector: %s", exc)
            time.sleep(RETRY_AFTER)

    def retry_wait(self) -> float:
        """Seconds to wait after the last failure: 30 s, doubling for each failure in a row, at most 10 minutes."""
        return min(RETRY_MOST, RETRY_AFTER * 2 ** max(0, self.fails - 1))

    def ensure(self) -> None:
        """(Re)start the listener, but keep the reason it last stopped on show and wait a little before
        trying again, so a bad key or a blocked connection is seen rather than retried on every request."""
        key = self.key()
        if not key:
            return
        with self.lock:
            if (not self.thread or not self.thread.is_alive()) and time.time() - self.failed_at >= self.retry_wait():
                self.thread = threading.Thread(target=self._run, args=(key,), daemon=True, name="aisstream")
                self.thread.start()

    # ------------------------------------------------------------------ the map
    def get(self, west: float, south: float, east: float, north: float, at: float | None = None,
            zoom: float | None = None, banned: set | None = None) -> dict:
        """Ships in the window. With `zoom` (and ships_thin on), zoomed out, only one ship per small
        square of map is sent (a sanctioned one first, then one heard lately, then the longest); every
        ship comes back on zooming in. `banned`: MMSIs/IMOs on a sanctions list, marked sanctioned."""
        bx = boxes(west, south, east, north)
        if at is not None:
            return self._lean(self.saved_at(at, bx), zoom, banned)
        ow = self.ow_on()
        if not self.key() and not ow:
            if aisstream_closed():
                return {"type": "FeatureCollection", "features": [], "count": 0,
                        "error": f"aisstream.io closed on {AISSTREAM_CLOSED}, so Ships now needs Open Waters AIS "
                                 "switched on in Settings > Transport."}
            return {"type": "FeatureCollection", "features": [], "count": 0,
                    "error": "Ships now needs a free aisstream.io key (AISSTREAM_API_KEY in Settings > Keys), "
                             "or Open Waters switched on in Settings > Transport."}
        if ow:
            self.ask_ow_view(bx)
        collecting = self.collecting()
        with self.lock:
            self.asked = time.time()
            if not collecting and bx != self.box:
                self.box = bx
                self.resubscribe.set()
        self.ensure()
        with self.lock:
            now = time.time()
            for k in [k for k, v in self.ships.items() if now - v["seen"] > SHIP_KEEP]:
                del self.ships[k]
            feats = [_ship_feature(v, self.store.details) for v in self.ships.values() if "lat" in v and inside(v["lon"], v["lat"], bx)]
            live_ids = set(self.ships)
        quiet = self.quiet_ships(bx, live_ids, now)
        feats += quiet
        with self.lock:
            # Still connecting, or the first reports only now arriving: the map shows what is known
            # (ships saved before, and the browser's own last copy) and asks again sooner.
            updating = bool(self.key()) and (not self.connected or self.messages < 50)
            if aisstream_closed():
                note = f"aisstream.io closed on {AISSTREAM_CLOSED}; ships come from Open Waters AIS."
            elif not self.key():
                note = "No aisstream.io key (add AISSTREAM_API_KEY in Settings > Keys for more ships)."
            elif self.connected and self.messages:
                note = f"{self.messages:,} reports read since connecting."
            elif self.connected:
                note = "Connected to aisstream.io, waiting for the first reports (a few minutes for a new area)."
            else:
                note = "Connecting to aisstream.io (it can take up to a minute)…"
            from_ow = sum(1 for f in feats if f["properties"].get("via") == "openwaters")
        if collecting:
            label, area = self.area()
            note = f"Collecting ships for {label}. {note}"
            if not any(w <= e2 and w2 <= e and s <= n2 and s2 <= n for w, s, e, n in bx for w2, s2, e2, n2 in area):
                note = f"Ships are collected for {label} only; change the area in Settings > Transport. {note}"
        if quiet:
            note = f"{note} Also {len(quiet):,} ships not heard lately, drawn faded (Settings > Transport)."
        thin = [c for c in self.coverage(now) if c["thin"] and inside(c["lon"], c["lat"], bx)]
        if thin:
            note = f"{note} {coverage_words(thin)}"
        source = "aisstream.io"
        if ow:
            source = "aisstream.io + Open Waters AIS" if self.key() else "Open Waters AIS"
            note = f"{note} {from_ow:,} ships here from {self.ow.credit()}." if from_ow else note
            if self.ow_note:
                note = f"{note} {self.ow_note}"
        out = {"type": "FeatureCollection", "features": feats, "count": len(feats), "source": source, "note": note,
               "collecting": collecting, "quiet": len(quiet)}
        if thin:
            out["coverage"] = thin
        if ow and self.ow.error:
            out["warning"] = self.ow.error
        if updating and not self.error:
            out.update(updating=True, retry_in=10)
        if self.error:
            out["error"] = self.error
        return self._lean(out, zoom, banned)

    def _lean(self, out: dict, zoom: float | None, banned: set | None) -> dict:
        """Marks sanctioned ships, thins them out when zoomed out (setting ships_thin), keeps the
        MAX_SHIPS cap, and leaves out what the map doesn't draw (IMO, type code, time heard: the
        ship's card and the Ships table still have them)."""
        feats = out.get("features") or []
        for f in feats:
            p = f["properties"]
            if banned and (str(p.get("id")) in banned or (p.get("imo") and str(p["imo"]) in banned)):
                p["sanctioned"] = True
        total = len(feats)
        if zoom is not None and self.settings().get("ships_thin", True):
            feats = thin_ships(feats, zoom)
        feats = even_cap(feats, MAX_SHIPS)
        for f in feats:
            p = f["properties"]
            for k in ("imo", "kind", "seen", "via"):
                p.pop(k, None)
            if isinstance(p.get("speed_kn"), float):
                p["speed_kn"] = round(p["speed_kn"], 1)
            if isinstance(p.get("heading"), float):
                p["heading"] = round(p["heading"])
            if isinstance(p.get("length_m"), float):
                p["length_m"] = round(p["length_m"])
            lon, lat = f["geometry"]["coordinates"]
            f["geometry"]["coordinates"] = [round(lon, 3), round(lat, 3)]  # about 100 m
        out["features"], out["count"] = feats, len(feats)
        if len(feats) < total:
            out["thinned"] = total - len(feats)
        return out

    def saved_at(self, when: float, bx: list) -> dict:
        """Ships where they were at a saved time (the map's ships time slider)."""
        try:
            every = self.world_every()
            found = self.store.at(when, bx, self.area()[1] if every else None, every + WORLD_LISTEN if every else 0)
        except Exception as exc:  # noqa: BLE001 - shown on the map
            return {"type": "FeatureCollection", "features": [], "count": 0, "error": f"Could not read saved ships ({exc.__class__.__name__})."}
        feats = even_cap([_ship_feature(v, self.store.details) for v in found], MAX_SHIPS)
        when_txt = time.strftime("%d %b %Y %H:%M", time.localtime(when))
        return {"type": "FeatureCollection", "features": feats, "count": len(feats), "source": "aisstream.io (saved)",
                "note": f"Ships as saved at {when_txt}" + ("" if feats else ": none saved for this area and time"), "at": int(when)}

    def track(self, mmsi: int, hours: float = 24, end: float | None = None, past: bool = False) -> dict:
        """A ship's path over the hours before `end`: as saved here, or with `past` from Open Waters'
        history (up to a year; saved here too, filling the gaps). With nothing saved, Open Waters is
        asked anyway when it is switched on."""
        end = end or time.time()
        pts = [] if past else self.store.track(mmsi, end - hours * 3600, end)
        source, error = "saved", None
        if (past or len(pts) < 2) and self.ow_on():
            try:
                got = self.past(mmsi, end - hours * 3600, end)
                if len(got) >= 2 or past:
                    pts, source = [(p[0], p[1], p[2], p[3]) for p in got], "openwaters"
            except Exception as exc:  # noqa: BLE001 - said on the card, the saved path kept
                error = str(exc)
                if past:
                    pts = self.store.track(mmsi, end - hours * 3600, end)
        live = self.ships.get(mmsi)
        if live and "lat" in live and (not pts or live["seen"] > pts[-1][0]) and live["seen"] <= end:
            pts.append((int(live["seen"]), live["lon"], live["lat"], live.get("speed_kn")))
        # Split where the ship crosses the date line, so the map doesn't draw a line round the world.
        lines, cur = [], []
        for p in pts:
            if cur and abs(p[1] - cur[-1][0]) > 180:
                lines.append(cur)
                cur = []
            cur.append([round(p[1], 4), round(p[2], 4)])
        if cur:
            lines.append(cur)
        lines = [ln for ln in lines if len(ln) >= 2]
        geom = None if not lines else {"type": "LineString", "coordinates": lines[0]} if len(lines) == 1 else {"type": "MultiLineString", "coordinates": lines}
        name = (live or {}).get("name") or self.store.names.get(mmsi)
        feats = [{"type": "Feature", "geometry": geom, "properties": {"id": mmsi, "name": name}}] if geom else []
        out = {"type": "FeatureCollection", "features": feats, "points": len(pts), "hours": hours,
               "from": pts[0][0] if pts else None, "to": pts[-1][0] if pts else None, "source": source}
        if source == "openwaters":
            out["credit"] = self.ow.credit()
        if error:
            out["error"] = error
        return out

    def coverage(self, now: float) -> list[dict]:
        """How well ships are heard at each shipping chokepoint: IMF PortWatch's ships a day through it
        (counted from satellite AIS, which this app has no free source for) against the ships this app
        heard within about a degree (100 km) of it over the last day. Under half: `thin`, most ships
        there are missing from the map because no free receiver hears them, not because none sail.
        Worked out at most every COVER_EVERY."""
        if self.chokepoints_fn is None:
            return []
        if self._cover and 0 <= now - self._cover[0] < COVER_EVERY:
            return self._cover[1]
        try:
            points = self.chokepoints_fn() or []
        except Exception:  # noqa: BLE001 - no chokepoints loaded yet
            points = []
        cells: collections.Counter = collections.Counter()
        with self.lock:
            for d in self.store.details.values():
                lat, lon = d.get("lat"), d.get("lon")
                if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and (d.get("last_seen") or 0) >= now - 86400:
                    cells[(math.floor(lat), math.floor(lon))] += 1
            for v in self.ships.values():  # heard lately but not yet in the saved details (not collecting)
                if "lat" in v and v.get("id") not in self.store.details and now - v.get("seen", 0) <= 86400:
                    cells[(math.floor(v["lat"]), math.floor(v["lon"]))] += 1
        out = []
        for c in points:
            la, lo = math.floor(c["lat"]), math.floor(c["lon"])
            heard = sum(cells[(la + i, lo + j)] for i in (-1, 0, 1) for j in (-1, 0, 1))
            out.append({**c, "heard_day": heard, "thin": heard < 0.5 * c["daily"]})
        self._cover = (now, out)
        return out

    def quiet_ships(self, bx: list, live_ids: set, now: float) -> list[dict]:
        """Ships not heard for a while (up to ships_quiet_days, 0: none), drawn faded: moved on along
        the way by sea to the port they named, at their last speed, when that port and way are known;
        else at the last spot heard. Properties quiet (hours since heard) and estimated.

        Where every quiet ship is is worked out for the whole world at most once a QUIET_EVERY (in
        the background after the first time), and each map answer only picks those in its window:
        working it out on every answer took seconds with tens of thousands of saved ships, and a map
        moved several times in a row stacked those answers up behind each other."""
        days = float(self.settings().get("ships_quiet_days", 3) or 0)
        if days <= 0:
            return []
        with self.lock:
            got = self._quiet
            fresh = got is not None and got[1] == days and now - got[0] < QUIET_EVERY and now >= got[0]
            start = not fresh and not self._quiet_busy and got is not None and got[1] == days
            if start:
                self._quiet_busy = True
        if got is None or got[1] != days:
            # The first working-out (tens of thousands of saved ships) runs behind too: the map answer used to
            # wait 3-6 s for it. The faded ships show at the next ask (the map asks again while "updating").
            with self.lock:
                first = not self._quiet_busy
                if first:
                    self._quiet_busy = True
            if first:
                t = threading.Thread(target=self._quiet_work, args=(days, now), daemon=True, name="quiet-ships")
                t.start()
                t.join(QUIET_FIRST_WAIT)  # a few saved ships are ready at once; tens of thousands come at the next ask
            with self.lock:
                got = self._quiet
            if got is None or got[1] != days:
                return []
        if start:
            threading.Thread(target=self._quiet_work, args=(days, now), daemon=True, name="quiet-ships").start()
        out = []
        for mmsi, last_seen, f in got[2]:
            lon, lat = f["geometry"]["coordinates"]
            if mmsi in live_ids or not now - days * 86400 <= last_seen <= now - SHIP_KEEP or not inside(lon, lat, bx):
                continue
            g = {"type": "Feature", "geometry": f["geometry"], "properties": dict(f["properties"])}
            g["properties"]["quiet"] = round((now - last_seen) / 3600, 1)
            out.append(g)
        return out

    def _quiet_work(self, days: float, now: float) -> tuple:
        """Every quiet ship's spot now (see quiet_ships), kept as (when, days, [(mmsi, last seen, feature)])."""
        try:
            index = {}
            if self.ports_fn is not None:
                try:
                    index = self.ports_fn()
                except Exception:  # noqa: BLE001 - no ports loaded yet: last spots only
                    index = {}
            from worldmodel_api.journeys import going_to
            from worldmodel_api.seapath import sea_path_soon

            cut = now - days * 86400
            with self.lock:
                olds = [(m, dict(d)) for m, d in self.store.details.items()
                        if isinstance(d.get("lat"), (int, float)) and isinstance(d.get("lon"), (int, float)) and cut <= (d.get("last_seen") or 0) <= now - SHIP_KEEP / 2]
            feats = []
            for mmsi, d in olds:
                lon, lat, est, there = d["lon"], d["lat"], False, False
                sog, hours = d.get("speed_kn"), (now - d["last_seen"]) / 3600
                port = None
                if index and d.get("destination") and isinstance(sog, (int, float)) and sog >= 2:
                    port = going_to(d, index, None, now)["port"]
                if port and port.get("lon") is not None:
                    sea = sea_path_soon(lon, lat, port["lon"], port["lat"])
                    if sea and len(sea["coords"]) >= 2:
                        lon, lat, there = along(sea["coords"], sog * hours)
                        est = True
                f = _ship_feature({"id": mmsi, "lat": round(lat, 4), "lon": round(lon, 4), "name": d.get("name"), "imo": d.get("imo"),
                                   "kind": d.get("kind"), "seen": d["last_seen"], "length_m": d.get("length_m"),
                                   "speed_kn": sog, "heading": d.get("heading")})
                f["properties"].update(estimated=est, at_port=there)
                feats.append((mmsi, d["last_seen"], f))
            got = (now, days, feats)
            with self.lock:
                self._quiet = got
            return got
        finally:
            with self.lock:
                self._quiet_busy = False

    def port_near(self, lon: float, lat: float, within_km: float = 15) -> dict | None:
        """The World Port Index port nearest a stopped ship, if one is within_km (ports_fn is set by
        the API at start; ports are kept in 1-degree cells so this is quick)."""
        if self.ports_fn is None:
            return None
        if self._port_grid is None or time.time() - self._port_grid[0] > 3600:
            grid: dict[tuple[int, int], list[dict]] = {}
            try:
                index = self.ports_fn()
            except Exception as exc:  # noqa: BLE001 - no ports loaded yet
                log.info("ports for ships: %s", exc)
                index = {}
            seen = set()
            for pt in list((index.get("code") or {}).values()) + list((index.get("name") or {}).values()):
                if id(pt) in seen or pt.get("lat") is None:
                    continue
                seen.add(id(pt))
                grid.setdefault((math.floor(pt["lat"]), math.floor(pt["lon"])), []).append(pt)
            self._port_grid = (time.time(), grid)
        grid = self._port_grid[1]
        best, best_d = None, within_km
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for pt in grid.get((math.floor(lat) + dy, (math.floor(lon) + dx + 180) % 360 - 180), []):
                    d = km(lat, lon, pt["lat"], pt["lon"])
                    if d < best_d:
                        best, best_d = pt, d
        return {k: best.get(k) for k in ("name", "country", "locode")} if best else None

    def _row(self, mmsi: int, d: dict, ships: dict | None = None) -> dict:
        from worldmodel_api.shipflags import flag

        live = (self.ships if ships is None else ships).get(mmsi) or {}
        f = flag(mmsi)
        kind = d.get("kind") or live.get("kind")
        last = max(d.get("last_seen") or 0, live.get("seen") or 0) or None
        return {"id": mmsi, "name": d.get("name") or live.get("name"), "imo": d.get("imo") or live.get("imo"),
                "callsign": d.get("callsign"), "flag": f[1] if f else None, "flag_code": f[0] if f else None,
                "kind": kind, "type": ship_type_name(kind), "group": ship_group(kind),
                "length_m": d.get("length_m"), "width_m": d.get("width_m"), "draught_m": d.get("draught_m"),
                "destination": d.get("destination"), "eta": d.get("eta"),
                "status": NAV_STATUS.get(d.get("status")) if isinstance(d.get("status"), int) else None,
                "speed_kn": live.get("speed_kn", d.get("speed_kn")), "heading": live.get("heading", d.get("heading")),
                "lat": live.get("lat", d.get("lat")), "lon": live.get("lon", d.get("lon")),
                "first_seen": d.get("first_seen"), "last_seen": last,
                "last_port": d.get("last_port"), "last_port_at": d.get("last_port_at"),
                "from_typed": _typed_from(d.get("destination")),
                "heard_via": "Open Waters AIS" if live.get("via") == "openwaters" else "aisstream.io" if live else None}

    def _all_rows(self, ports: dict | None) -> tuple[list[dict], dict]:
        """A row for every ship known, with the ports its destination and last call name, and the
        schedule states worked out so far for them (filled in by table as asked). Kept TABLE_KEEP
        seconds; while one is being built, other asks get the last one (when there is one)."""
        pkey = id(ports) if ports is not None else None
        got = self._rows
        if got and got[1] == pkey and time.monotonic() - got[0] < TABLE_KEEP:
            return got[2], got[3]
        if got and got[1] == pkey and not self._rows_build.acquire(blocking=False):
            return got[2], got[3]  # being built by another ask: the last rows meanwhile
        if not (got and got[1] == pkey):
            self._rows_build.acquire()
        try:
            got = self._rows
            if got and got[1] == pkey and time.monotonic() - got[0] < TABLE_KEEP:
                return got[2], got[3]
            with self.lock:  # only a copy of what is known is taken under the lock
                details = dict(self.store.details)
                ships = dict(self.ships)
            rows = [self._row(m, details.get(m, {}), ships) for m in details.keys() | ships.keys()]
            if ports is not None:
                from worldmodel_api.journeys import going_to, match_port

                for r in rows:
                    pt = going_to(r, ports)["port"]  # not the port it has just left
                    r["to_port"] = {k: pt.get(k) for k in ("name", "country", "locode")} if pt else None
                    pf = match_port(r.get("from_typed"), ports) if r.get("from_typed") and not r.get("last_port") else None
                    r["from_port"] = {k: pf.get(k) for k in ("name", "country", "locode")} if pf else None
            self._rows = (time.monotonic(), pkey, rows, {})
            return rows, self._rows[3]
        finally:
            self._rows_build.release()

    def table(self, q: str = "", group: str = "", flag_code: str = "", sort: str = "last_seen", limit: int = 200,
              offset: int = 0, hours: float = 0, to: str = "", ports: dict | None = None, came: str = "",
              schedule_fn=None, ontime: str = "", from_country: str = "", to_country: str = "", box: str = "") -> dict:
        """Every ship seen (saved details while collecting, else those in memory), filtered and sorted.
        With a port index each row gets the port its destination names; `to` keeps ships whose
        destination, port or port country contains it."""
        rows, scheduled = self._all_rows(ports)
        if box:  # only ships inside the map view ("west,south,east,north")
            from worldmodel_api.livestats import in_box, parse_box

            b = parse_box(box)
            rows = [r for r in rows if in_box(r.get("lon"), r.get("lat"), b)]
        # the countries ships came from and are going to, for the filters' lists (counted before those filters)
        def came_country(r):
            return (r.get("last_port") or {}).get("country") or (r.get("from_port") or {}).get("country")

        def to_country_of(r):
            return (r.get("to_port") or {}).get("country")

        from_counts: dict[str, int] = {}
        to_counts: dict[str, int] = {}
        for r in rows:
            if came_country(r):
                from_counts[came_country(r)] = from_counts.get(came_country(r), 0) + 1
            if to_country_of(r):
                to_counts[to_country_of(r)] = to_counts.get(to_country_of(r), 0) + 1
        if from_country:
            rows = [r for r in rows if (came_country(r) or "").lower() == from_country.lower()]
        if to_country:
            rows = [r for r in rows if (to_country_of(r) or "").lower() == to_country.lower()]
        if came:
            cl = came.lower()
            rows = [r for r in rows if cl in " ".join(str(x or "") for x in (
                r.get("from_typed"), *((r.get("last_port") or {}).values()), *((r.get("from_port") or {}).values()))).lower()]
        if to:
            tl = to.lower()
            rows = [r for r in rows if tl in " ".join(str(x or "") for x in (
                r.get("destination"), *((r.get("to_port") or {}).values()))).lower()]
        if hours:
            cut = time.time() - hours * 3600
            rows = [r for r in rows if (r["last_seen"] or 0) >= cut]
        if q:
            ql = q.lower()
            rows = [r for r in rows if any(ql in str(r.get(k) or "").lower() for k in ("name", "id", "imo", "callsign", "destination", "flag"))]
        if group:
            rows = [r for r in rows if r["group"] == group]
        if flag_code:
            rows = [r for r in rows if r["flag_code"] == flag_code.upper()]
        def with_schedule(some: list[dict]) -> list[dict]:
            """Cargo ships' on-time state (schedules.py), kept with the rows. Slow (a schedule look-up per
            ship), so only for the rows shown, unless the on-time filter needs every row's."""
            if schedule_fn is None:
                return some
            for r in some:
                if r["group"] == "cargo" and r["id"] not in scheduled:
                    st = schedule_fn(r["id"]) or {}
                    scheduled[r["id"]] = {"on_time": st.get("state"), "late_h": st.get("late_h"), "eta_moved_h": st.get("moved_h"),
                                          "estimate_at": (st.get("estimate") or {}).get("at")}
            return [{**r, **scheduled[r["id"]]} if r["id"] in scheduled else r for r in some]

        if ontime:
            rows = [r for r in with_schedule(rows)
                    if r.get("on_time") == ontime or (ontime == "any" and r.get("on_time") not in (None, "none"))]
        groups: dict[str, int] = {}
        for r in rows:
            groups[r["group"]] = groups.get(r["group"], 0) + 1
        desc = sort.startswith("-") or sort in ("last_seen", "length_m", "speed_kn", "first_seen")
        key = sort.lstrip("-")
        if key not in ("last_seen", "first_seen", "name", "length_m", "speed_kn", "flag", "type", "destination"):
            key = "last_seen"
        num = key in ("last_seen", "first_seen", "length_m", "speed_kn")
        rows = sorted(rows, key=lambda r: (r.get(key) is None, (-(r.get(key) or 0)) if num and desc else str(r.get(key) or "").lower() if not num else (r.get(key) or 0)))
        page = rows[offset:offset + limit] if ontime else with_schedule(rows[offset:offset + limit])
        return {"rows": [dict(r) for r in page], "total": len(rows), "groups": groups, "collecting": self.collecting(),
                "countries": {"from": sorted(from_counts.items(), key=lambda kv: (-kv[1], kv[0])),
                              "to": sorted(to_counts.items(), key=lambda kv: (-kv[1], kv[0]))}}

    def detail(self, mmsi: int) -> dict | None:
        with self.lock:
            d = self.store.details.get(mmsi)
            if d is None and mmsi not in self.ships:
                return None
            row = self._row(mmsi, d or {})
        row["links"] = [
            {"label": "MarineTraffic", "href": f"https://www.marinetraffic.com/en/ais/details/ships/mmsi:{mmsi}"},
            {"label": "VesselFinder", "href": f"https://www.vesselfinder.com/vessels/details/{mmsi}"},
        ]
        if row.get("imo"):
            row["links"].append({"label": "Equasis (IMO)", "href": "https://www.equasis.org/"})
        return row

    def status(self) -> dict:
        label, _ = self.area()
        st = self.store.status()
        return {**st, "collecting": self.collecting(), "area": label, "connected": self.connected, "error": self.error,
                "keep_days": int(self.settings().get("ships_keep_days") or 30), "in_memory": len(self.ships),
                "world_every_hours": self.world_every() / 3600, "world_note": self.world_note,
                "waiting": len(self.inbox), "let_go": self.inbox_lost, "drops": self.drops,
                "openwaters": {"on": self.ow_on(), "ships": self.ow_got, "requests": self.ow.asked if self._ow else 0,
                               "error": self.ow.error if self._ow else None, "note": self.ow_note,
                               "filled": len(self.filled()), "history_on": self.ow_history_on()}}

    # ------------------------------------------------------------------ whole-world snapshots
    # ------------------------------------------------------------------ the connection
    def _run(self, key: str) -> None:
        # aisstream drops a working connection every few minutes (closed with no close frame). When the
        # connection had been working, open it again at once (QUICK_RETRY) in this same thread rather than
        # waiting for the keeper's next round (30-60 s with no ships each time). A reconnect that fails,
        # or a connection that never brought reports, goes the slow way below (wait, doubling).
        while True:
            opened, self.conn_got_now = time.time(), 0
            try:
                asyncio.run(self._listen(key))
            except Exception as exc:  # noqa: BLE001 - shown on the map, not raised
                if (self.conn_got_now and time.time() - opened >= GOOD_FOR and self.wanted()
                        and not (self.error or "").startswith("aisstream.io refused")):
                    why = _ship_error(exc, QUICK_RETRY, got=self.conn_got_now)
                    if self.conn_at:
                        self.log_sweep("connection", self.conn_at, "dropped", self.conn_got, None, why.split(";")[0])
                        self.conn_at = 0.0
                    self.drops += 1
                    self.connected = False
                    log.info("aisstream dropped after %d reports; opening again (%s)", self.conn_got_now, exc)
                    time.sleep(QUICK_RETRY)
                    continue
                self._failed(exc)
            else:
                self.connected = False
            return

    def _failed(self, exc: Exception) -> None:
        """The listener stopped and could not just open again: say why and wait (retry_wait) before the next try."""
        self.fails += 1
        refused = self.error if (self.error or "").startswith("aisstream.io refused") else None
        why = refused or _ship_error(exc, self.retry_wait(), got=self.conn_got_now)
        was_world = time.time() < self.world_until
        if was_world:  # the snapshot failed: back to the area, try again in 15 minutes
            self.world_until = 0.0
            every = self.world_every()
            if every:
                self.world_at = time.time() - max(0.0, every - WORLD_RETRY)
            self.world_note = f"Whole-world snapshot cut short ({why.split(';')[0]}); trying again in {WORLD_RETRY // 60} minutes."
        if was_world:
            self.log_sweep("sweep", self.sweep_at, "cut short", self.sweep_got, self.sweep_new, why.split(";")[0])
        if self.conn_at:
            self.log_sweep("connection", self.conn_at, "dropped", self.conn_got, None, why.split(";")[0])
            self.conn_at = 0.0
        with self.lock:
            self.error, self.failed_at, self.connected = why, time.time(), False
        self._tell_failed(why)

    def _tell_failed(self, why: str) -> None:
        """The console line for a failure: written when the reason is new, then the same reason only once in
        REPEAT_LOG_EVERY (with how many tries failed meanwhile), so a site that is away for hours is not a line every
        10 minutes. The map and Data status still show every failure as it happens."""
        same = why.split(";")[0]
        last = getattr(self, "_told", None)  # (reason, when written, tries not written since)
        now = time.time()
        if last and last[0] == same and now - last[1] < REPEAT_LOG_EVERY:
            self._told = (same, last[1], last[2] + 1)
            log.debug("aisstream stopped: %s", why)
            return
        more = f" ({last[2]} more tries failed the same way since the last line)" if last and last[0] == same and last[2] else ""
        self._told = (same, now, 0)
        log.warning("aisstream stopped: %s%s", why, more)

    async def _listen(self, key: str) -> None:
        try:
            import websockets
        except ImportError as exc:
            raise RuntimeError("the websockets package is missing; run update.bat") from exc

        self.messages = 0
        while self.wanted():
            bx = self.wanted_boxes()
            if not bx:
                return
            self.resubscribe.clear()
            world, got = bx == SHIP_AREAS["world"][1] and self.area()[1] != bx, 0
            # The whole world sends hundreds of reports a second: a short queue (the default 16) stops the
            # reading whenever this loop falls behind, so a long queue rides out the bursts. No keepalive
            # pings of our own: aisstream answers them late or not at all while it is busy sending, so
            # they ended a working connection every five minutes or so ("1011 keepalive ping timeout",
            # 2026-12). A connection is judged by its reports instead: silent for STALE seconds (STALE_BUSY
            # if it had been busy), it is opened again.
            async with websockets.connect(AISSTREAM, open_timeout=OPEN_TIMEOUT, ping_interval=None,
                                          max_size=2**22, max_queue=MAX_QUEUE) as ws:
                await ws.send(json.dumps({"APIKey": key,
                                          "BoundingBoxes": [[[s, w], [n, e]] for w, s, e, n in bx],
                                          "FilterMessageTypes": SHIP_MESSAGES}))
                self.connected = True
                if not self.conn_at:
                    self.conn_at, self.conn_got = time.time(), 0
                checked = heard = began = time.time()
                while not self.resubscribe.is_set():
                    if time.time() - checked > 30:  # settings changed (area, collecting on or off)?
                        checked = time.time()
                        if not self.wanted() or self.wanted_boxes() != bx:
                            break
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=5)
                    except asyncio.TimeoutError:
                        now = time.time()
                        busy = got >= 1000 and got / max(1.0, heard - began) >= 1.0
                        quiet = STALE_BUSY if busy else STALE
                        if now - heard > quiet:
                            raise ConnectionError(f"no reports for {_wait_words(quiet)}") from None
                        continue
                    heard = time.time()
                    got += 1
                    self.conn_got_now += 1
                    self.conn_got += 1
                    if world:
                        self.sweep_got += 1
                    self.hand_in(raw)
            if world:
                self.world_until = 0.0
                self.world_note = (f"Last whole-world snapshot {time.strftime('%H:%M', time.localtime(self.world_at))}: "
                                   f"{got:,} reports, {self.sweep_new:,} ships not seen before.")
                self.log_sweep("sweep", self.sweep_at or self.world_at, "finished", got, self.sweep_new, "")

    def hand_in(self, raw) -> None:
        """A report read off the connection, for the _digest thread (started on first use)."""
        if len(raw) < 400 and '"error"' in str(raw):  # aisstream refusing (a bad key): said at once, before it closes
            self.take(json.loads(raw))
            return
        if len(self.inbox) >= INBOX_MOST:
            self.inbox.popleft()
            self.inbox_lost += 1
        self.inbox.append(raw)
        if self.digester is None or not self.digester.is_alive():
            self.digester = threading.Thread(target=self._digest, daemon=True, name="aisstream-digest")
            self.digester.start()

    def _digest(self) -> None:
        """Take in the reports waiting in the inbox, one by one, apart from the reading."""
        while True:
            try:
                raw = self.inbox.popleft()
            except IndexError:
                time.sleep(0.05)
                continue
            try:
                msg = json.loads(raw)
                if not msg.get("error"):
                    if self.fails and getattr(self, "_told", None):
                        log.info("aisstream is bringing ships again.")
                        self._told = None
                    self.fails = 0
                self.take(msg)
            except Exception as exc:  # noqa: BLE001 - one bad report must not stop the rest
                log.warning("aisstream report: %s", exc)

    # ------------------------------------------------------------------ sweep and drop log
    SWEEP_COLUMNS = ("start", "end", "what", "outcome", "minutes", "reports", "new_ships", "why")

    def log_sweep(self, what: str, start: float, outcome: str, reports: int, new: int | None, why: str) -> None:
        """One line in <home>/live/ships/sweeps.csv for each whole-world snapshot and each dropped
        connection, so how often aisstream cuts off, and how much each sweep brings, can be seen."""
        end = time.time()
        try:
            f = self.store.folder / "sweeps.csv"
            f.parent.mkdir(parents=True, exist_ok=True)
            new_file = not f.exists()
            with f.open("a", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                if new_file:
                    w.writerow(self.SWEEP_COLUMNS)
                w.writerow([int(start), int(end), what, outcome, round((end - start) / 60, 1), reports, "" if new is None else new, why])
        except OSError as exc:
            log.warning("ship sweep log: %s", exc)

    def sweeps(self, days: float = 7) -> dict:
        """The sweep and drop log for the last `days`, newest first, with totals."""
        rows = []
        try:
            with (self.store.folder / "sweeps.csv").open(encoding="utf-8", newline="") as fh:
                for r in csv.DictReader(fh):
                    try:
                        if time.time() - int(r["start"]) <= days * 86400:
                            rows.append({"start": int(r["start"]), "end": int(r["end"]), "what": r["what"], "outcome": r["outcome"],
                                         "minutes": float(r["minutes"] or 0), "reports": int(r["reports"] or 0),
                                         "new_ships": int(r["new_ships"]) if r.get("new_ships") else None, "why": r.get("why") or None})
                    except (KeyError, ValueError):
                        continue
        except OSError:
            pass
        rows.reverse()
        sw = [r for r in rows if r["what"] == "sweep"]
        return {"rows": rows[:200], "days": days, "totals": {
            "sweeps": len(sw), "finished": sum(r["outcome"] == "finished" for r in sw), "cut_short": sum(r["outcome"] != "finished" for r in sw),
            "reports": sum(r["reports"] for r in sw), "new_ships": sum(r["new_ships"] or 0 for r in sw),
            "drops": sum(r["what"] == "connection" for r in rows)}}

    def take(self, msg: dict, count: bool = True) -> None:
        """One aisstream message into the ships kept (and saved, while collecting). The whole-world
        snapshot passes count=False so its reports don't clear the main connection's error."""
        if msg.get("error"):
            self.error = f"aisstream.io refused: {msg['error']}" + (" (check AISSTREAM_API_KEY in Settings > Keys)"
                                                                    if "key" in str(msg["error"]).lower() else "")
            return
        meta = msg.get("MetaData") or {}
        mmsi = meta.get("MMSI")
        if not mmsi:
            return
        body = (msg.get("Message") or {}).get(msg.get("MessageType") or "") or {}
        with self.lock:
            if count:
                self.messages += 1
                self.error = None
            if mmsi not in self.ships and time.time() < self.world_until:
                self.sweep_new += 1
            s = self.ships.setdefault(mmsi, {"id": mmsi, "seen": int(time.time())})
            name = (meta.get("ShipName") or body.get("Name") or "").strip()
            if name:
                s["name"] = name
            kind_msg = msg.get("MessageType")
            if kind_msg in ("ShipStaticData", "StaticDataReport"):
                static = _static(kind_msg, body)
                if static.get("imo"):
                    s["imo"] = static["imo"]
                if static.get("kind"):
                    s["kind"] = static["kind"]
                    self.store.kinds[mmsi] = static["kind"]
                if static.get("name"):
                    s["name"] = static["name"]
                if static.get("length_m"):
                    s["length_m"] = static["length_m"]
                saving = True
            else:
                saving = False
        if saving:
            if self.collecting():
                self.store.note(mmsi, **static)
                if self.schedules_on() and _cargo(static.get("kind") or s.get("kind")) and ("eta" in static or "destination" in static):
                    self.schedules.note_eta(mmsi, static.get("destination"), static.get("eta"))
            return
        with self.lock:
            lat, lon = meta.get("latitude"), meta.get("longitude")
            if lat is None or lon is None:
                return
            s.update(lat=round(lat, 4), lon=round(lon, 4), seen=int(time.time()), via="aisstream",
                     speed_kn=body.get("Sog"), heading=body.get("TrueHeading") if body.get("TrueHeading") not in (None, 511) else body.get("Cog"))
            ship = dict(s)
        self._save_position(mmsi, ship, body.get("NavigationalStatus") if isinstance(body.get("NavigationalStatus"), int) else None)

    def _save_position(self, mmsi: int, ship: dict, status: int | None, when: float | None = None) -> None:
        """A ship's new position saved (while collecting), with the port it stopped in and its cargo schedule."""
        if not self.collecting():
            return
        now = when or time.time()
        try:
            saved = self.store.add(mmsi, ship["lat"], ship["lon"], ship.get("speed_kn"), ship.get("heading"), ship.get("name"),
                                   now=now, kind=ship.get("kind"))
            sog = ship.get("speed_kn")
            cargo = self.schedules_on() and _cargo(ship.get("kind"))
            if saved and isinstance(sog, (int, float)) and sog < 0.5:  # stopped: in which port?
                port = self.port_near(ship["lon"], ship["lat"])
                if port:
                    self.store.note(mmsi, now=now, last_port=port, last_port_at=int(now))
                    if cargo:
                        self.schedules.note_stop(mmsi, port, now=now)
            elif cargo and isinstance(sog, (int, float)) and sog >= 3:
                self.schedules.note_move(mmsi, now=now)
            self.store.note(mmsi, now=now, name=ship.get("name"), lat=ship["lat"], lon=ship["lon"], speed_kn=ship.get("speed_kn"),
                            heading=ship.get("heading"), status=status)
        except OSError as exc:
            log.warning("ship store: could not save: %s", exc)

    # ------------------------------------------------------------------ Open Waters AIS
    def ensure_ow(self) -> None:
        """Start the Open Waters thread when it is switched on (and not already running)."""
        if not self.ow_on():
            return
        with self.lock:
            if not self.ow_thread or not self.ow_thread.is_alive():
                self.ow_thread = threading.Thread(target=self._ow_loop, daemon=True, name="openwaters")
                self.ow_thread.start()

    def ask_ow_view(self, bx: list) -> None:
        """The map's view, read from Open Waters in the background when small enough (VIEW_MOST pieces)."""
        from worldmodel_api import openwaters

        if len(openwaters.pieces(bx)) > openwaters.VIEW_MOST:
            return
        key = tuple(tuple(round(v, 1) for v in b) for b in bx)
        if time.time() - self.ow_view_at.get(key, 0) < openwaters.VIEW_KEEP:
            return
        self.ow_view = bx  # one name set: no lock needed (waiting for self.lock here held up the map's answers)
        self.ensure_ow()

    def ow_every(self) -> float:
        return max(1.0, float(self.settings().get("openwaters_every_minutes") or 5)) * 60

    def ow_history_on(self) -> bool:
        return self.ow_on() and self.collecting() and bool(self.settings().get("openwaters_history", True))

    def _ow_loop(self) -> None:
        from worldmodel_api import openwaters

        while self.ow_on():
            try:
                with self.lock:
                    view, self.ow_view = self.ow_view, None
                if view and not self.ow.resting():
                    self.ow_view_at[tuple(tuple(round(v, 1) for v in b) for b in view)] = time.time()
                    for box in openwaters.pieces(view):
                        self.take_ow(self.ow.vessels(box))
                if (str(self.settings().get("openwaters_areas") or "gaps") == "gaps" and not self.ow.resting()
                        and time.time() - self.ow_areas_at >= self.ow_every()):
                    self.ow_areas_at = time.time()
                    n = 0
                    for box in openwaters.pieces(list(openwaters.GAP_AREAS.values())):
                        n += self.take_ow(self.ow.vessels(box))
                    self.ow_note = None
                    log.info("Open Waters: %s ships in the gap areas", n)
                if self.ow_history_on() and not self.ow.resting() and time.time() - self.ow_history_at >= HISTORY_EVERY:
                    self.ow_history_at = time.time()
                    self.fill_one()
            except Exception as exc:  # noqa: BLE001 - said on the map, tried again later
                self.ow_note = f"Open Waters: {exc}."
                log.warning("Open Waters: %s", exc)
            time.sleep(2)

    def take_ow(self, vessels: list[dict]) -> int:
        """Ships from Open Waters merged with those heard by aisstream (by MMSI; the newer report wins,
        what a ship said about itself fills in what is missing). Returns how many had a position."""
        n = 0
        for v in vessels:
            mmsi = v["id"]
            static = {k: v[k] for k in ("name", "imo", "kind", "callsign", "destination", "eta", "draught_m", "length_m", "width_m") if v.get(k)}
            with self.lock:
                s = self.ships.get(mmsi)
                newer = ("lat" in v and time.time() - v["seen"] <= SHIP_KEEP
                         and (s is None or "lat" not in s or v["seen"] > s.get("seen", 0)))
                if s is None and newer:
                    s = self.ships.setdefault(mmsi, {"id": mmsi})
                if s is not None:
                    for k in ("name", "imo", "kind", "length_m"):
                        if static.get(k) and not s.get(k):
                            s[k] = static[k]
                if newer:
                    s.update(lat=v["lat"], lon=v["lon"], seen=v["seen"], speed_kn=v.get("speed_kn"), heading=v.get("heading"), via="openwaters")
                    ship = dict(s)
                    n += 1
                    self.ow_got += 1
            if static.get("kind"):
                self.store.kinds[mmsi] = static["kind"]
            if self.collecting() and static:
                d = self.store.details.get(mmsi) or {}
                missing = {k: x for k, x in static.items() if k not in d or k in ("destination", "eta", "draught_m")}
                if missing:
                    self.store.note(mmsi, now=max(v["seen"], d.get("last_seen") or 0), **missing)
                if self.schedules_on() and _cargo(static.get("kind") or d.get("kind")) and ("eta" in static or "destination" in static):
                    self.schedules.note_eta(mmsi, static.get("destination"), static.get("eta"))
            if newer:
                self._save_position(mmsi, ship, v.get("status"), when=v["seen"])
        return n

    def past(self, mmsi: int, start: float, end: float) -> list[tuple]:
        """A ship's positions from Open Waters' history, oldest first; saved here where nothing is (and
        its port calls from before kept, for cargo ships), while collecting."""
        pts = self.ow.track(mmsi, start, end)
        if pts and self.collecting():
            try:
                self.store.fill(mmsi, pts)
                self.fill_calls(mmsi, pts)
            except OSError as exc:
                log.warning("ship store: could not save filled-in positions: %s", exc)
        return pts

    def fill_calls(self, mmsi: int, pts: list[tuple]) -> int:
        """Port calls found in a past track, kept where they come before the calls already known
        (the live collector's calls are left as they are). Returns how many were added."""
        from worldmodel_api import openwaters
        from worldmodel_api.schedules import CALL_GAP

        calls = openwaters.calls_from_track(pts, self.port_near, CALL_GAP)
        if not calls:
            return 0
        d = self.store.details.get(mmsi)
        if d is not None and not d.get("last_port"):
            with self.store.lock:
                d["last_port"], d["last_port_at"] = calls[-1]["port"], calls[-1]["last"]
                self.store.details_dirty = True
        if not (self.schedules_on() and _cargo((d or {}).get("kind") or self.store.kinds.get(mmsi))):
            return 0
        sch = self.schedules
        with sch.lock:
            known = sch.calls.get(mmsi) or []
            first = min((c["arrived"] for c in known), default=float("inf"))
            new = [c for c in calls if (c.get("left") or c["last"]) < first - 600]
            if not new:
                return 0
            sch.calls[mmsi] = sorted(new + known, key=lambda c: c["arrived"])[-60:]
            sch.dirty = True
        return len(new)

    def filled(self) -> dict:
        """mmsi -> when its history was last filled in from Open Waters (kept in filled.json)."""
        if self._filled is None:
            try:
                self._filled = {int(k): v for k, v in json.loads((self.store.folder / "filled.json").read_text(encoding="utf-8")).items()}
            except (OSError, ValueError):
                self._filled = {}
        return self._filled

    def _save_filled(self) -> None:
        f = self.store.folder / "filled.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        cut = time.time() - 60 * 86400
        data = {str(k): v for k, v in self.filled().items() if v >= cut}
        local.save_json(f, data)

    def near_nz(self, mmsi: int) -> bool:
        """Whether a ship was last placed in New Zealand waters (NZ_WATERS)."""
        v = self.ships.get(mmsi)
        return bool(v) and v.get("lon") is not None and v.get("lat") is not None and inside(v["lon"], v["lat"], NZ_WATERS)

    def fill_one(self) -> int | None:
        """Fill in one ship's history (positions and port calls) from Open Waters: cargo ships and
        tankers heard in the last two days whose history was not filled in the last week, newest
        first, at most openwaters_history_per_day ships a day. With openwaters_history_nz on, ships
        of any kind last placed in New Zealand waters go first, again after REFILL_NZ_DAYS.
        Returns positions saved, None if none due."""
        per_day = int(self.settings().get("openwaters_history_per_day", 200) or 0)
        done = self.filled()
        if sum(1 for t in done.values() if time.time() - t < 86400) >= per_day:
            return None
        now, cut = time.time(), time.time() - 2 * 86400
        nz_first = bool(self.settings().get("openwaters_history_nz", True))
        due = []
        for m, d in list(self.store.details.items()):
            seen = d.get("last_seen") or 0
            if seen < cut:
                continue
            nz = nz_first and self.near_nz(m)
            cargo = isinstance(d.get("kind"), int) and 70 <= d["kind"] <= 89
            if (nz or cargo) and now - done.get(m, 0) >= (REFILL_NZ_DAYS if nz else REFILL_DAYS) * 86400:
                due.append((nz, seen, m))
        if not due:
            return None
        _, _, mmsi = max(due)
        days = min(int(self.settings().get("openwaters_history_days") or HISTORY_DAYS), int(self.settings().get("ships_keep_days") or 30))
        done[mmsi] = int(time.time())
        pts = self.past(mmsi, time.time() - days * 86400, time.time())
        self._save_filled()
        return len(pts)

    def fill_status(self) -> dict:
        done = self.filled()
        return {"on": self.ow_history_on(), "ships_total": len(done), "today": sum(1 for t in done.values() if time.time() - t < 86400),
                "per_day": int(self.settings().get("openwaters_history_per_day", 200) or 0)}


NAV_STATUS = {0: "Under way (engine)", 1: "At anchor", 2: "Not under command", 3: "Restricted manoeuvrability",
              4: "Constrained by draught", 5: "Moored", 6: "Aground", 7: "Fishing", 8: "Under way (sailing)"}


SHIP_TYPE = {30: "Fishing", 31: "Towing", 32: "Towing (long)", 33: "Dredging", 34: "Diving", 35: "Military", 36: "Sailing",
             37: "Pleasure craft", 50: "Pilot", 51: "Search and rescue", 52: "Tug", 53: "Port tender", 54: "Anti-pollution",
             55: "Law enforcement", 58: "Medical", 59: "Special craft"}


def ship_type_name(code) -> str | None:
    if not isinstance(code, int) or code <= 0:
        return None
    if code in SHIP_TYPE:
        return SHIP_TYPE[code]
    for lo, name in ((20, "Wing in ground"), (40, "High-speed craft"), (60, "Passenger"), (70, "Cargo"), (80, "Tanker"), (90, "Other")):
        if lo <= code <= lo + 9:
            return name
    return "Other"


def _static(kind: str, body: dict) -> dict:
    """The details in a ShipStaticData (class A) or StaticDataReport (class B) message."""
    out: dict = {}
    if kind == "StaticDataReport":
        a, b = body.get("ReportA") or {}, body.get("ReportB") or {}
        if a.get("Valid") and (a.get("Name") or "").strip():
            out["name"] = a["Name"].strip()
        if b.get("Valid"):
            body = {"Type": b.get("ShipType"), "CallSign": b.get("CallSign"), "Dimension": b.get("Dimension")}
        else:
            return out
    else:
        if (body.get("Name") or "").strip():
            out["name"] = body["Name"].strip()
        if body.get("ImoNumber"):
            out["imo"] = body["ImoNumber"]
        if (body.get("Destination") or "").strip():
            out["destination"] = body["Destination"].strip()
        eta = body.get("Eta") or {}
        if eta.get("Month") and eta.get("Day"):
            out["eta"] = f"{eta['Day']:02d}/{eta['Month']:02d} {eta.get('Hour', 0):02d}:{eta.get('Minute', 0):02d} UTC"
        if body.get("MaximumStaticDraught"):
            out["draught_m"] = body["MaximumStaticDraught"]
    if (body.get("CallSign") or "").strip():
        out["callsign"] = body["CallSign"].strip()
    if isinstance(body.get("Type"), int) and body["Type"] > 0:
        out["kind"] = body["Type"]
    dim = body.get("Dimension") or {}
    if isinstance(dim, dict) and any(dim.get(k) for k in "ABCD"):
        out["length_m"] = (dim.get("A") or 0) + (dim.get("B") or 0) or None
        out["width_m"] = (dim.get("C") or 0) + (dim.get("D") or 0) or None
    return out


def _cargo(kind) -> bool:
    return isinstance(kind, int) and 70 <= kind <= 79


def ship_group(code) -> str:
    """The kind of ship from its AIS type code, as the map colours it."""
    c = code if isinstance(code, int) else None
    if c is None or c <= 0:
        return "unknown"
    if 70 <= c <= 79:
        return "cargo"
    if 80 <= c <= 89:
        return "tanker"
    if 60 <= c <= 69:
        return "passenger"
    if c == 30:
        return "fishing"
    if c in (31, 32, 50, 52, 53):
        return "tug"
    if c in (36, 37):
        return "leisure"
    if 40 <= c <= 49:
        return "fast"
    if c in (35, 51, 55, 58):
        return "official"  # military, search and rescue, law enforcement, medical
    return "other"


THIN_PX = 16  # zoomed out, one ship per square this many pixels across
THIN_BELOW = 7  # ... below this zoom; from it on every ship is sent


def thin_ships(feats: list[dict], zoom: float) -> list[dict]:
    """One ship per small square of map when zoomed out: a sanctioned one first, then one heard
    lately (not faded), then the longest. Order kept otherwise."""
    if zoom >= THIN_BELOW:
        return feats
    cell = 360 * THIN_PX / (512 * 2 ** max(zoom, 0))
    def rank(p: dict) -> tuple:
        return (bool(p.get("sanctioned")), "quiet" not in p, p.get("length_m") or 0)
    best: dict[tuple, dict] = {}
    for f in feats:
        lon, lat = f["geometry"]["coordinates"]
        k = (int((lon + 180) // cell), int((lat + 90) // cell))
        if k not in best or rank(f["properties"]) > rank(best[k]["properties"]):
            best[k] = f
    return list(best.values())


def coverage_words(thin: list[dict]) -> str:
    """The map's words for chokepoints where far fewer ships are heard than sail through."""
    parts = []
    for c in thin[:3]:
        when = f" in the 30 days to {c['as_of'][:10]}" if c.get("as_of") else ""
        parts.append(f"{c['name']}: about {round(c['daily']):,} ships a day pass{when} (IMF PortWatch), "
                     f"but only {c['heard_day']:,} were heard near it in the last day")
    return ("Few ships heard here. " + "; ".join(parts) + ". Free AIS receivers (aisstream.io, Open Waters) barely "
            "reach these waters, so most ships there are missing from the map, not missing from the sea. "
            "The Radar ship spots layer shows ships seen from space (some days old).")


def even_cap(feats: list[dict], most: int, cell: float = 5.0) -> list[dict]:
    """At most `most` ships, taken in turn from each square of `cell` degrees, so that when there are
    too many a quiet sea (one ship in the Red Sea) keeps its ships and a busy one (thousands off
    China) gives up some. Before, the first `most` were kept, and ships from the areas read last
    (Open Waters' gap areas, the faded ones) were the ones left out."""
    if len(feats) <= most:
        return feats
    groups: dict[tuple, list[dict]] = {}
    for f in feats:
        lon, lat = f["geometry"]["coordinates"]
        groups.setdefault((int((lon + 180) // cell), int((lat + 90) // cell)), []).append(f)
    out: list[dict] = []
    lists = list(groups.values())
    i = 0
    while len(out) < most:
        lists = [g for g in lists if len(g) > i]
        if not lists:
            break
        for g in lists[: most - len(out)]:
            out.append(g[i])
        i += 1
    return out


def _ship_feature(v: dict, details: dict | None = None) -> dict:
    props = {k: v[k] for k in ("id", "name", "imo", "speed_kn", "heading", "seen", "kind", "length_m", "via") if v.get(k) is not None}
    if "length_m" not in props and details is not None:  # its length from what it said before (saved details)
        length = (details.get(v.get("id")) or {}).get("length_m")
        if isinstance(length, (int, float)) and length > 0:
            props["length_m"] = length
    props["group"] = ship_group(v.get("kind"))
    if not isinstance(props.get("heading"), (int, float)) or not 0 <= props["heading"] < 360:
        props["heading"] = 0
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [v["lon"], v["lat"]]}, "properties": props}


def _wait_words(seconds: float) -> str:
    return f"{int(seconds)} s" if seconds < 90 else f"{round(seconds / 60)} minutes"


def _ship_error(exc: Exception, wait: float = RETRY_AFTER, got: int = 0) -> str:
    """Why the aisstream listener stopped, in words. `got`: reports the connection brought first (a
    connection that worked and then closed was not refused for a bad key)."""
    name = exc.__class__.__name__
    text = str(exc)
    if "ConnectionClosed" in name and "keepalive" in text:
        return f"aisstream.io connection timed out ({text}); trying again in {_wait_words(wait)}."
    if "ConnectionClosed" in name and got:
        return f"aisstream.io dropped the connection after {got:,} reports ({text or name}); trying again in {_wait_words(wait)}."
    if "ConnectionClosed" in name:
        return f"aisstream.io closed the connection ({text or name}); trying again in {_wait_words(wait)}. A wrong or expired key is the usual cause."
    if "InvalidStatus" in name or "InvalidHandshake" in name or "Proxy" in name:
        return f"aisstream.io would not connect ({text or name}); trying again in {_wait_words(wait)}."
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, OSError)):
        return f"Could not reach aisstream.io ({name}: {text}); trying again in {_wait_words(wait)}."
    return f"aisstream.io: {text or name}; trying again in {_wait_words(wait)}."


def aisstream_closed() -> bool:
    """aisstream.io closed on AISSTREAM_CLOSED; WORLDMODEL_AISSTREAM=1 tries it again anyway."""
    return os.environ.get("WORLDMODEL_AISSTREAM", "").strip() != "1"
