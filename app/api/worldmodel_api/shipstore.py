"""Ships' positions saved as they arrive from aisstream.io, so the map can show ships at once and
where they were at any time since collecting began.

Files live in <home>/live/ships: today's positions in YYYY-MM-DD.csv (appended as they come),
earlier days turned into YYYY-MM-DD.parquet (about a fifth of the size). Each ship is written at
most once every 10 minutes while moving and once an hour while still, which is enough for a
track on the map and keeps a month of the South Pacific to tens of megabytes. Days older than
the kept number of days are deleted.

Positions filled in afterwards from Open Waters' history (fill) go to YYYY-MM-DD.fill.csv beside
the day's own file, and are folded into that day's Parquet when the day is tidied.
"""

from __future__ import annotations

import csv
import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from worldmodel_contract import local

log = logging.getLogger(__name__)

MOVING_EVERY = 10 * 60   # seconds between saved positions of a moving ship
STILL_EVERY = 60 * 60    # ... and of one at anchor or alongside
STILL_KNOTS = 0.5
LOOK_BACK = STILL_EVERY + 5 * 60  # how far before a time to look for a ship's last position
FLUSH_EVERY = 2.0        # seconds: positions wait in memory at most this long before going to disk
COLUMNS = "ts BIGINT, mmsi BIGINT, lat DOUBLE, lon DOUBLE, sog DOUBLE, heading DOUBLE, name VARCHAR, kind INTEGER"


def _day_of(f: Path) -> str:
    """The day a file holds (YYYY-MM-DD.csv, YYYY-MM-DD.parquet, YYYY-MM-DD.fill.csv)."""
    return f.name[:10]


def _day(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


class ShipStore:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.lock = threading.Lock()
        self.written: dict[int, float] = {}  # mmsi -> when last saved
        self.names: dict[int, str] = {}
        self.kinds: dict[int, int] = {}  # AIS ship type code (70-79 cargo, 80-89 tanker ...)
        # Positions wait here and go to disk in batches (flush): opening the day's file for every
        # position slowed the aisstream loop enough, with the whole world, to drop the connection.
        self.pending: list[list] = []
        self.flushed_at = 0.0
        self.details: dict[int, dict] = {}  # mmsi -> what the ship says about itself, and where it was last
        self.details_dirty = False
        self._load_details()

    # ------------------------------------------------------------------ writing
    def add(self, mmsi: int, lat: float, lon: float, sog, heading, name: str | None, now: float | None = None,
            kind: int | None = None) -> bool:
        """Save one position if the ship is due one; True when saved."""
        now = now or time.time()
        if name:
            self.names[mmsi] = name
        if kind:
            self.kinds[mmsi] = kind
        moving = isinstance(sog, (int, float)) and sog >= STILL_KNOTS
        last = self.written.get(mmsi)
        if last is not None and now - last < (MOVING_EVERY if moving else STILL_EVERY):
            return False
        with self.lock:
            self.pending.append([int(now), mmsi, lat, lon, "" if sog is None else sog,
                                 "" if heading is None else heading, self.names.get(mmsi, ""), self.kinds.get(mmsi, "")])
            self.written[mmsi] = now
        if time.time() - self.flushed_at >= FLUSH_EVERY:
            self.flush()
        return True

    def flush(self) -> int:
        """Write the positions waiting in memory to their days' files; returns how many."""
        with self.lock:
            rows, self.pending = self.pending, []
            self.flushed_at = time.time()
            if not rows:
                return 0
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                by_day: dict[str, list] = {}
                for r in rows:
                    by_day.setdefault(_day(r[0]), []).append(r)
                for day, part in by_day.items():
                    append_rows(self.folder / f"{day}.csv", part)
            except OSError:
                self.pending = rows + self.pending  # kept for the next try
                raise
        return len(rows)

    def fill(self, mmsi: int, points: list[tuple], name: str | None = None, kind: int | None = None) -> int:
        """Save positions from before (ts, lon, lat, sog, heading, ...), oldest first, where none are
        saved: skipping any within half an hour of a saved one, and at most one each 10 minutes while
        moving or each hour while still (as add does). Returns how many were saved."""
        if not points:
            return 0
        have = [r[0] for r in self.track(mmsi, points[0][0] - 1800, points[-1][0] + 1800)]
        name = name or self.names.get(mmsi, "")
        kind = kind or self.kinds.get(mmsi, "")
        rows, last, j = [], None, 0
        for p in points:
            t, lon, lat, sog, heading = int(p[0]), p[1], p[2], p[3], p[4]
            while j < len(have) and have[j] < t - 1800:
                j += 1
            if j < len(have) and abs(have[j] - t) <= 1800:
                continue
            moving = isinstance(sog, (int, float)) and sog >= STILL_KNOTS
            if last is not None and t - last < (MOVING_EVERY if moving else STILL_EVERY):
                continue
            rows.append([t, mmsi, lat, lon, "" if sog is None else sog, "" if heading is None else heading, name or "", kind or ""])
            last = t
        if not rows:
            return 0
        by_day: dict[str, list] = {}
        for r in rows:
            by_day.setdefault(_day(r[0]), []).append(r)
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            for day, part in by_day.items():
                append_rows(self.folder / f"{day}.fill.csv", part)
        return len(rows)

    def tidy(self, keep_days: int, now: float | None = None) -> None:
        """Turn finished days into Parquet and delete days older than keep_days. Run about hourly."""
        now = now or time.time()
        today = _day(now)
        self.flush()
        if not self.folder.exists():
            return
        import duckdb

        # The slow part (reading a day's CSV into Parquet) runs without the lock, so new positions
        # keep coming in; only the swap of the finished file is done holding it.
        for f in sorted(self.folder.glob("*.csv")):
            if f.stem >= today or ".fill" in f.name:
                continue
            out = f.with_suffix(".parquet")
            tmp = local.spare(out)
            try:
                con = duckdb.connect()
                con.execute(f"COPY (SELECT * FROM read_csv(?, header=false, columns={_cols()}, {CSV_READ}) ORDER BY mmsi, ts) "
                            f"TO '{_q(tmp)}' (FORMAT parquet, COMPRESSION zstd)", [str(f)])
                con.close()
                with self.lock:
                    local.swap(tmp, out)
                    f.unlink()
            except Exception as exc:  # noqa: BLE001 - tried again next hour
                tmp.unlink(missing_ok=True)
                log.warning("ship store: could not compact %s: %s", f.name, exc)
        # Filled-in positions join their day's Parquet once the day itself is done.
        for f in sorted(self.folder.glob("*.fill.csv")):
            day = _day_of(f)
            if day >= today or (self.folder / f"{day}.csv").exists():
                continue
            pq = self.folder / f"{day}.parquet"
            tmp = local.spare(pq)
            try:
                con = duckdb.connect()
                old = f"SELECT * FROM read_parquet('{_q(pq)}') UNION ALL " if pq.exists() else ""
                con.execute(f"COPY ({old}SELECT * FROM read_csv(?, header=false, columns={_cols()}, {CSV_READ}) ORDER BY mmsi, ts) "
                            f"TO '{_q(tmp)}' (FORMAT parquet, COMPRESSION zstd)", [str(f)])
                con.close()
                with self.lock:
                    local.swap(tmp, pq)
                    f.unlink()
            except Exception as exc:  # noqa: BLE001 - tried again next hour
                tmp.unlink(missing_ok=True)
                log.warning("ship store: could not fold in %s: %s", f.name, exc)
        with self.lock:
            cutoff = _day(now - keep_days * 86400)
            for f in list(self.folder.glob("*.parquet")) + list(self.folder.glob("*.csv")):
                if _day_of(f) < cutoff:
                    f.unlink(missing_ok=True)

    # ------------------------------------------------------------------ ship details
    def _load_details(self) -> None:
        try:
            got = json.loads((self.folder / "ships.json").read_text(encoding="utf-8"))
            self.details = {int(k): v for k, v in got.items()}
            for k, v in self.details.items():
                if v.get("name"):
                    self.names[k] = v["name"]
                if v.get("kind"):
                    self.kinds[k] = v["kind"]
        except (OSError, ValueError):
            self.details = {}

    def note(self, mmsi: int, now: float | None = None, **fields) -> None:
        """Merge what a ship reported (name, call sign, type, size, destination, position...)."""
        now = int(now or time.time())
        with self.lock:
            d = self.details.setdefault(mmsi, {"first_seen": now})
            for k, v in fields.items():
                if v not in (None, "", 0) or (v is not None and k in ("speed_kn", "status", "heading", "lat", "lon")):
                    d[k] = v
            d["last_seen"] = now
            self.details_dirty = True

    def save_details(self, keep_days: int, now: float | None = None) -> None:
        """Write the details file (every few minutes), leaving out ships not seen in keep_days."""
        if not self.details_dirty:
            return
        now = now or time.time()
        with self.lock:  # only the copy holds the lock (the ships keep coming in); the writing out does not
            self.details = {k: v for k, v in self.details.items() if now - v.get("last_seen", now) <= keep_days * 86400}
            copy = {str(k): dict(v) for k, v in self.details.items()}
            self.details_dirty = False
        data = json.dumps(copy, separators=(",", ":"))
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = local.spare(self.folder / "ships.json")
        tmp.write_text(data, encoding="utf-8")
        local.swap(tmp, self.folder / "ships.json")

    # ------------------------------------------------------------------ reading
    def _files(self, start: float, end: float) -> list[str]:
        if not self.folder.exists():
            return []
        lo, hi = _day(start), _day(end)
        return [str(f) for f in sorted(self.folder.iterdir()) if f.suffix in (".csv", ".parquet") and lo <= _day_of(f) <= hi]

    def _query(self, start: float, end: float, sql: str, params: list) -> list[tuple]:
        try:
            self.flush()  # what is waiting in memory counts too
        except OSError as exc:
            log.warning("ship store: could not save: %s", exc)
        files = self._files(start, end)
        if not files:
            return []
        import duckdb

        csvs = [f for f in files if f.endswith(".csv")]
        pqs = [f for f in files if f.endswith(".parquet")]
        parts = []
        if csvs:
            parts.append(f"SELECT * FROM read_csv({_list(csvs)}, header=false, columns={_cols()}, {CSV_READ})")
        if pqs:
            parts.append(f"SELECT * FROM read_parquet({_list(pqs)})")
        con = duckdb.connect()
        try:
            return con.execute(f"WITH p AS ({' UNION ALL '.join(parts)}) {sql}", params).fetchall()
        finally:
            con.close()

    def at(self, when: float, boxes: list[tuple[float, float, float, float]], area: list | None = None,
           far_back: float = 0) -> list[dict]:
        """Each ship's last saved position in the hour or so before `when`, inside the boxes. Outside
        `area` (the part collected all the time) it looks `far_back` seconds instead, as the
        whole-world snapshots come only every few hours."""
        where = " OR ".join("(lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?)" for _ in boxes) or "true"
        back = max(LOOK_BACK, far_back) if area else LOOK_BACK
        in_area = " OR ".join("(lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?)" for _ in area or []) or "true"
        params = ([when - back, when] + [v for w, s, e, n in boxes for v in (w, e, s, n)]
                  + [v for w, s, e, n in area or [] for v in (w, e, s, n)] + [when - LOOK_BACK])
        rows = self._query(when - back, when, f"""
            SELECT mmsi, arg_max(lat, ts), arg_max(lon, ts), arg_max(sog, ts), arg_max(heading, ts),
                   arg_max(nullif(name, ''), CASE WHEN coalesce(name, '') = '' THEN 0 ELSE ts END), max(ts),
                   arg_max(kind, CASE WHEN kind IS NULL THEN 0 ELSE ts END)
            FROM p WHERE ts BETWEEN ? AND ? AND ({where}) GROUP BY mmsi
            HAVING NOT (arg_max({_in(in_area)}, ts)) OR max(ts) >= ?""", params)
        return [{"id": r[0], "lat": r[1], "lon": r[2], "speed_kn": r[3], "heading": r[4], "name": r[5], "seen": r[6], "kind": r[7]} for r in rows]

    def track(self, mmsi: int, start: float, end: float) -> list[tuple[int, float, float, float | None]]:
        """One ship's saved positions between two times, oldest first: (ts, lon, lat, sog)."""
        return [(int(r[0]), r[1], r[2], r[3]) for r in self._query(
            start, end, "SELECT ts, lon, lat, sog FROM p WHERE mmsi = ? AND ts BETWEEN ? AND ? ORDER BY ts", [mmsi, start, end])]

    def recent(self, seconds: float, now: float | None = None) -> list[dict]:
        """The last position of every ship saved in the last `seconds` (to fill the map after a restart)."""
        now = now or time.time()
        found = self.at(now, [])
        return [s for s in found if now - s["seen"] <= seconds]

    def status(self) -> dict:
        try:
            self.flush()
        except OSError as exc:
            log.warning("ship store: could not save: %s", exc)
        files = [f for f in sorted(self.folder.glob("*")) if f.suffix in (".csv", ".parquet") and f.name[:4].isdigit()] if self.folder.exists() else []
        out = {"days": len({_day_of(f) for f in files}), "bytes": sum(f.stat().st_size for f in files), "first": None, "last": None}
        if files:
            try:
                got = self._query(0, time.time() + 86400, "SELECT min(ts), max(ts), count(DISTINCT mmsi) FROM p", [])
                if got:
                    out.update(first=got[0][0], last=got[0][1], ships=got[0][2])
            except Exception as exc:  # noqa: BLE001 - the counts are a nicety
                log.warning("ship store: status failed: %s", exc)
        return out


def _in(cond: str) -> str:
    return f"({cond})"


# How the day files are read. The dialect is given, not guessed: guessing fails outright on an
# empty file (a day file made just as the app was closed), which stopped the map filling at start.
# A cut-off last line (the app closed mid-write) is skipped by ignore_errors.
CSV_READ = "ignore_errors=true, auto_detect=false, delim=',', quote='\"', escape='\"'"


def append_rows(path: Path, rows: list) -> None:
    """Add rows to a day file, starting on a new line if the file ends part-way through one (the app
    was closed mid-write), so the next row is not run into the cut-off one."""
    if path.exists() and path.stat().st_size:
        with path.open("rb") as f:
            f.seek(-1, 2)
            torn = f.read(1) not in (b"\n", b"\r")
    else:
        torn = False
    with path.open("a", newline="", encoding="utf-8") as f:
        if torn:
            f.write("\n")
        csv.writer(f).writerows(rows)


def _cols() -> str:
    return "{" + ", ".join(f"'{c.split()[0]}': '{c.split()[1]}'" for c in COLUMNS.split(", ")) + "}"


def _q(p: Path) -> str:
    return str(p).replace("'", "''")


def _list(files: list[str]) -> str:
    return "[" + ", ".join(f"'{f.replace(chr(39), chr(39) * 2)}'" for f in files) + "]"
