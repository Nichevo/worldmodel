"""Speed: how long the app's API calls, pages and map layers take, kept so the Speed page can show
the slowest, say why each is slow, and look inside one.

Three kinds of timing land in one book, a day at a time:
- "api": every call to the API, timed by `Stopwatch` (an ASGI middleware in main.py) under its route
  (/api/v1/entities/{entity_id}, so NZL and AUS count as one), with the size of the answer, the
  warehouse queries it ran (core.rows tells `note_query`), their time, and how often the same query
  came again in one call: the thing that made Predictions > Coming up take 146 s (286 reads of the
  port table).
- "page" and "layer": sent by the web app (lib/speed.ts) through POST /speed/report: time from
  opening a page (or tab) to the last of its data arriving, and from ticking a map layer to it drawn.

The day's book is kept in memory and written to <home>/reports/speed/<day>.json every few minutes
(and when the API stops). Sweeps (every call, page and layer timed one after another) are kept as
sweep-<time>.json beside them, and "Look inside" runs one call again with a profiler on and keeps
what it found as inside-<time>-<call>.txt.

Settings (How the web app runs > Speed): speed_record, speed_queries, speed_slow_*_s, speed_keep_days.
"""

from __future__ import annotations

import contextvars
import os
from collections import Counter
import cProfile
import json
import logging
import pstats
import random
import re
import statistics
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from worldmodel_api import procs
from worldmodel_contract import local

log = logging.getLogger(__name__)

FLUSH_S = 300  # the day's book is written this often
SAMPLE = 300  # times kept per name per day (a random sample beyond that), for the median and 95th
SQL_KEYS = 200  # different queries told apart in one call
VERY_SLOW_S = 10  # speed.bat marks calls over this VERY SLOW (or twice the slow setting, if higher)
REPEAT_FLAG = 25  # the same query this many times in one call is worth a look (also the GitHub test's limit)
# A call is "crowded" when it ran in the first minutes after the API started (the warm-up, the collectors and the
# first pages all at once) or beside many other calls: the Speed page of 16 Dec 2026 had /todo at a 4-6 s median and
# /long/country at 10 s, yet each took 0.1 s on its own. Such calls are told apart so the page says which is which.
WARM_S = 300
CROWD = 12
_STARTED = time.monotonic()
_inflight = [0]
_inflight_lock = threading.Lock()
SWEEPS_KEPT = 20
INSIDE_KEPT = 30
# Calls that wait on outside sites by design: "why slow" says so rather than blaming the app.
OUTSIDE = re.compile(r"/live/|/watch|grid-now|/cameras|/news|/weather|/dateno|/find|/ai/|flightinfo|/tiles/|/wiki|"
                     r"/attention|/basemap|/spot/|/thennow|/cover-change|/flight")


def folder() -> Path:
    return local.home() / "reports" / "speed"


KEEPER = procs.KEEPER
process = procs.name


def _day_file(day: str, who: str | None = None) -> Path:
    """The keeper's book is <day>.json; any other process keeps its own beside it, <day>.<process>.json, so two
    never write one file."""
    who = who or process()
    return folder() / (f"{day}.json" if who == KEEPER else f"{day}.{who}.json")


def _read_day(p: Path) -> dict[str, dict[str, _Stat]]:
    d = json.loads(p.read_text(encoding="utf-8"))
    return {k: {n: _Stat.from_json(v) for n, v in names.items()} for k, names in d.get("stats", {}).items()}


def _by_process(day: str) -> dict[str, dict[str, dict[str, _Stat]]]:
    """process -> its timings of one day: this process's own from memory for today, the others' as last written."""
    out = {}
    for p in [folder() / f"{day}.json", *sorted(folder().glob(f"{day}.*.json"))]:
        who = p.name[len(day) + 1:-len(".json")] if p.name != f"{day}.json" else KEEPER
        if day == date.today().isoformat() and who == process():
            continue
        try:
            out[who] = _read_day(p)
        except (OSError, ValueError):
            continue
    if day == date.today().isoformat():
        out[process()] = BOOK.today()
    return out


# ------------------------------------------------------------------ settings (read at most every 5 s)
_set: dict = {"at": 0.0, "s": {}}


def settings() -> dict:
    now = time.monotonic()
    if now - _set["at"] > 5:
        try:
            _set["s"] = local.load_settings()
        except Exception:  # noqa: BLE001 - defaults
            _set["s"] = dict(local.SETTINGS)
        _set["at"] = now
    return _set["s"]


def forget_settings() -> None:
    _set["at"] = 0.0


def recording() -> bool:
    return bool(settings().get("speed_record", True))


def slow_s(kind: str) -> float:
    s = settings()
    key = {"api": "speed_slow_api_s", "page": "speed_slow_page_s", "layer": "speed_slow_layer_s"}[kind]
    return float(s.get(key) or local.SETTINGS.get(key) or 5)


# ------------------------------------------------------------------ one call
class Call:
    """What one API call did: its warehouse queries (how many, how long, each different query's
    count), and, when looked inside, the profile of its work and the time spent making JSON."""

    __slots__ = ("count", "queries", "q_ms", "by_sql", "trace", "work_ms", "encode_ms", "profile", "root")

    def __init__(self, count: bool = True, trace: bool = False) -> None:
        self.count = count
        self.trace = trace
        self.queries = 0
        self.q_ms = 0.0
        self.by_sql: dict[str, list] = {}
        self.work_ms: float | None = None
        self.encode_ms: float | None = None
        self.profile: pstats.Stats | None = None
        self.root: tuple | None = None  # the endpoint's (file, line, name) in the profile

    def note(self, sql: str, ms: float) -> None:
        self.queries += 1
        self.q_ms += ms
        key = shape(sql)
        got = self.by_sql.get(key)
        if got is not None:
            got[0] += 1
            got[1] += ms
        elif len(self.by_sql) < SQL_KEYS:
            self.by_sql[key] = [1, ms]

    def most_repeated(self) -> tuple[int, str, float]:
        if not self.by_sql:
            return 0, "", 0.0
        sql, (n, ms) = max(self.by_sql.items(), key=lambda kv: (kv[1][0], kv[1][1]))
        return n, sql, ms


_now: contextvars.ContextVar[Call | None] = contextvars.ContextVar("speed_call", default=None)


def current() -> Call | None:
    """The call being timed on this thread, when queries are counted (None otherwise)."""
    c = _now.get()
    return c if c is not None and c.count else None


def note_query(sql: str, ms: float) -> None:
    c = current()
    if c is not None:
        c.note(sql, ms)


def shape(sql: str) -> str:
    """A query with its spacing evened out, so the same query asked twice counts as one."""
    return re.sub(r"\s+", " ", sql).strip()[:400]


def tracing() -> Call | None:
    c = _now.get()
    return c if c is not None and c.trace else None


# ------------------------------------------------------------------ the book
class _Stat:
    __slots__ = ("n", "total", "max", "sample", "queries", "q_ms", "rep", "rep_sql", "bytes", "slow", "errors", "extra")

    def __init__(self) -> None:
        self.n = 0
        self.total = 0.0
        self.max = 0.0
        self.sample: list[float] = []
        self.queries = 0
        self.q_ms = 0.0
        self.rep = 0
        self.rep_sql = ""
        self.bytes = 0
        self.slow = 0
        self.errors = 0
        self.extra: dict = {}

    def add(self, ms: float, *, queries: int = 0, q_ms: float = 0.0, rep: int = 0, rep_sql: str = "", size: int = 0,
            slow: bool = False, error: bool = False, extra: dict | None = None) -> None:
        self.n += 1
        self.total += ms
        if ms > self.max:
            self.max = ms
        if len(self.sample) < SAMPLE:
            self.sample.append(round(ms, 1))
        else:
            i = random.randrange(self.n)
            if i < SAMPLE:
                self.sample[i] = round(ms, 1)
        self.queries += queries
        self.q_ms += q_ms
        if rep > self.rep:
            self.rep, self.rep_sql = rep, rep_sql
        self.bytes += size
        self.slow += bool(slow)
        self.errors += bool(error)
        for k, v in (extra or {}).items():
            if k == "slowest_call":  # a page: the slowest call it waited on, the worst seen
                if v and v.get("ms", 0) > (self.extra.get(k) or {}).get("ms", 0):
                    self.extra[k] = v
            elif isinstance(v, (int, float)):
                self.extra[k] = self.extra.get(k, 0) + v
            else:
                self.extra[k] = v

    def to_json(self) -> dict:
        return {"n": self.n, "total": round(self.total, 1), "max": round(self.max, 1), "sample": self.sample,
                "queries": self.queries, "q_ms": round(self.q_ms, 1), "rep": self.rep, "rep_sql": self.rep_sql,
                "bytes": self.bytes, "slow": self.slow, "errors": self.errors, "extra": self.extra}

    @classmethod
    def from_json(cls, d: dict) -> _Stat:
        s = cls()
        for k in ("n", "total", "max", "sample", "queries", "q_ms", "rep", "rep_sql", "bytes", "slow", "errors", "extra"):
            if k in d:
                setattr(s, k, d[k])
        return s


class Book:
    """One day's timings by kind and name, kept in memory and written every few minutes."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.day: str | None = None
        self.stats: dict[str, dict[str, _Stat]] = {}
        self.written = time.monotonic()
        self.dirty = False
        self.started = datetime.now().isoformat(timespec="seconds")

    def _today(self) -> str:
        return date.today().isoformat()

    def _roll(self) -> None:
        """A new day: write the old one and start the new one from its file (the API may have restarted)."""
        day = self._today()
        if day == self.day:
            return
        if self.day and self.dirty:
            self._write_locked()
        self.day = day
        self.stats = {}
        self.dirty = False
        try:
            self.stats = _read_day(_day_file(day))
        except (OSError, ValueError):
            pass

    def add(self, kind: str, name: str, ms: float, **kw) -> None:
        write = False
        with self.lock:
            self._roll()
            self.stats.setdefault(kind, {}).setdefault(name, _Stat()).add(ms, **kw)
            self.dirty = True
            if time.monotonic() - self.written > FLUSH_S:
                self.written = time.monotonic()
                write = True
        if write:
            threading.Thread(target=self.write, daemon=True, name="speed-write").start()

    def _write_locked(self) -> None:
        f = folder()
        f.mkdir(parents=True, exist_ok=True)
        d = {"day": self.day, "stats": {k: {n: s.to_json() for n, s in names.items()} for k, names in self.stats.items()}}
        tmp = local.spare(_day_file(self.day))
        tmp.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
        local.swap(tmp, _day_file(self.day))
        self.dirty = False

    def write(self) -> None:
        with self.lock:
            if not self.dirty or not self.day:
                return
            try:
                self._write_locked()
            except OSError as exc:
                log.warning("speed timings not written: %s", exc)
        prune()

    def today(self) -> dict[str, dict[str, _Stat]]:
        with self.lock:
            self._roll()
            return {k: {n: _Stat.from_json(s.to_json()) for n, s in names.items()} for k, names in self.stats.items()}

    def clear(self) -> None:
        with self.lock:
            self.day = None
            self.stats = {}
            self.dirty = False


BOOK = Book()


def prune() -> None:
    keep = int(settings().get("speed_keep_days") or 30)
    cut = (date.today() - timedelta(days=keep)).isoformat()
    f = folder()
    if not f.is_dir():
        return
    for p in f.glob("????-??-??*.json"):
        if p.name[:10] < cut:
            p.unlink(missing_ok=True)
    for pattern, kept in (("sweep-*.json", SWEEPS_KEPT), ("inside-*.txt", INSIDE_KEPT)):
        for old in sorted(f.glob(pattern))[:-kept]:
            old.unlink(missing_ok=True)


# ------------------------------------------------------------------ the stopwatch (ASGI middleware)
def _route_of(scope: dict) -> str:
    r = scope.get("route")
    path = getattr(r, "path", None) or scope.get("path", "")
    method = scope.get("method", "GET")
    return path if method == "GET" else f"{method} {path}"


class Stopwatch:
    """Times every call under /api/, counts its warehouse queries, adds a Server-Timing header
    (the browser's network panel shows it) and puts it in the day's book."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/") \
                or scope["path"].startswith(("/api/v1/speed/report", "/api/v1/speed/process")):
            await self.inner(scope, receive, send)
            return
        record = recording()
        headers = dict(scope.get("headers") or [])
        inside = headers.get(b"x-speed-inside") == b"1" and (scope.get("client") or ("",))[0] == "testclient"
        sweep = headers.get(b"x-speed-sweep") == b"1"
        if not record and not inside:
            await self.inner(scope, receive, send)
            return
        call = Call(count=bool(settings().get("speed_queries", True)) or inside, trace=inside)
        token = _now.set(call)
        t0 = time.perf_counter()
        with _inflight_lock:
            others = _inflight[0]
            _inflight[0] += 1
        crowded = others >= CROWD or time.monotonic() - _STARTED < WARM_S
        state = {"status": 500, "size": 0, "stream": False, "first": None, "done": False}

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                state["status"] = msg.get("status", 200)
                state["first"] = (time.perf_counter() - t0) * 1000
                hs = list(msg.get("headers") or [])
                ctype = next((v for k, v in hs if k.lower() == b"content-type"), b"")
                state["stream"] = b"event-stream" in ctype
                n, _, _ = call.most_repeated()
                timing = f'total;dur={state["first"]:.1f}, process;desc="{process()}"'
                if call.count:
                    timing += f', db;dur={call.q_ms:.1f};desc="queries={call.queries} repeat={n}"'
                hs.append((b"server-timing", timing.encode()))
                msg = {**msg, "headers": hs}
            elif msg["type"] == "http.response.body":
                state["size"] += len(msg.get("body") or b"")
                if not msg.get("more_body"):
                    state["done"] = True
            await send(msg)

        try:
            await self.inner(scope, receive, wrapped)
        finally:
            _now.reset(token)
            with _inflight_lock:
                _inflight[0] -= 1
            ms = (time.perf_counter() - t0) * 1000
            if record and not sweep and not inside and not state["stream"]:
                n, sql, _ = call.most_repeated()
                try:
                    BOOK.add("api", _route_of(scope), ms, queries=call.queries, q_ms=call.q_ms, rep=n, rep_sql=sql if n > 1 else "",
                             size=state["size"], slow=ms > slow_s("api") * 1000, error=state["status"] >= 500,
                             extra=crowd_extra(crowded, ms))
                except Exception as exc:  # noqa: BLE001 - timing never breaks a call
                    log.debug("speed: %s", exc)
            if inside:
                keep_inside(call)


def crowd_extra(crowded: bool, ms: float) -> dict:
    """What the book keeps of whether a call ran in a busy moment: a count of crowded calls, and the time of the
    quiet ones (so the page can say how long the call takes on its own)."""
    return {"crowded": 1} if crowded else {"quiet_ms": round(ms, 1), "quiet_n": 1}


def crowded_now() -> bool:
    """Whether work starting now shares the API with the start-up rush or many calls (background work uses it)."""
    return _inflight[0] >= CROWD or time.monotonic() - _STARTED < WARM_S


# ------------------------------------------------------------------ inside JSONRoute's worker thread
def run_endpoint(endpoint, args, kwargs):
    """Runs a plain call; when it is being looked inside, under a profiler, timing its own work."""
    c = tracing()
    if c is None:
        return endpoint(*args, **kwargs)
    prof = cProfile.Profile()
    code = getattr(endpoint, "__code__", None)
    c.root = (code.co_filename, code.co_firstlineno, code.co_name) if code else None
    t = time.perf_counter()
    prof.enable()
    try:
        return endpoint(*args, **kwargs)
    finally:
        prof.disable()
        c.work_ms = (time.perf_counter() - t) * 1000
        c.profile = pstats.Stats(prof)


def timed_encode(fn, content):
    c = tracing()
    if c is None:
        return fn(content)
    t = time.perf_counter()
    try:
        return fn(content)
    finally:
        c.encode_ms = (time.perf_counter() - t) * 1000


# ------------------------------------------------------------------ reports from the web app
def report(body: dict) -> dict:
    """Pages and map layers timed in the browser (lib/speed.ts)."""
    if not recording():
        return {"on": False}
    took = 0
    for p in (body.get("pages") or [])[:200]:
        try:
            ms = float(p["ms"])
            name = str(p["path"])[:200]
        except (KeyError, TypeError, ValueError):
            continue
        if not name.startswith("/") or ms < 0 or ms > 3_600_000:
            continue
        slowest = p.get("slowest") if isinstance(p.get("slowest"), dict) else None
        if slowest:
            slowest = {"url": str(slowest.get("url", ""))[:300], "ms": float(slowest.get("ms") or 0)}
        BOOK.add("page", name, ms, size=int(p.get("bytes") or 0), slow=ms > slow_s("page") * 1000, error=bool(p.get("errors")),
                 extra={"calls": int(p.get("calls") or 0), "slowest_call": slowest})
        took += 1
    for lay in (body.get("layers") or [])[:200]:
        try:
            ms = float(lay["ms"])
            name = str(lay["id"])[:80]
        except (KeyError, TypeError, ValueError):
            continue
        if ms < 0 or ms > 3_600_000:
            continue
        BOOK.add("layer", name, ms, slow=ms > slow_s("layer") * 1000, error=not lay.get("ok", True),
                 extra={"data_ms": float(lay.get("data_ms") or 0), "features": int(lay.get("features") or 0)})
        took += 1
    return {"on": True, "took": took}


# ------------------------------------------------------------------ the summary the Speed page shows
def _days(n: int) -> list[tuple[str, dict]]:
    """(day, stats) for the last n days, every process's added up, with how many calls each answered."""
    today = date.today()
    out = []
    for i in range(n - 1, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        found = _by_process(d)
        if not found:
            continue
        joined: dict[str, dict[str, _Stat]] = {}
        for kind in {k for stats in found.values() for k in stats}:
            for name in {nm for stats in found.values() for nm in stats.get(kind, {})}:
                each = {who: stats[kind][name] for who, stats in found.items() if name in stats.get(kind, {})}
                st = joined.setdefault(kind, {})[name] = _merge(list(each.values()))
                for who, x in each.items():
                    st.extra[f"by:{who}"] = x.n
        out.append((d, joined))
    return out


def _merge(stats: list[_Stat]) -> _Stat:
    m = _Stat()
    for s in stats:
        m.n += s.n
        m.total += s.total
        m.max = max(m.max, s.max)
        m.sample += s.sample
        m.queries += s.queries
        m.q_ms += s.q_ms
        if s.rep > m.rep:
            m.rep, m.rep_sql = s.rep, s.rep_sql
        m.bytes += s.bytes
        m.slow += s.slow
        m.errors += s.errors
        for k, v in s.extra.items():
            if k == "slowest_call":
                if v and v.get("ms", 0) > (m.extra.get(k) or {}).get("ms", 0):
                    m.extra[k] = v
            elif isinstance(v, (int, float)):
                m.extra[k] = m.extra.get(k, 0) + v
    return m


def _pct(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def why(kind: str, name: str, s: _Stat, median: float) -> str:
    """A best guess at why something is slow, from simple rules."""
    if kind == "api":
        n = max(1, s.n)
        q_share = s.q_ms / s.total if s.total else 0
        mb = s.bytes / n / 1e6
        if s.rep >= REPEAT_FLAG:
            short = s.rep_sql[:90] + ("…" if len(s.rep_sql) > 90 else "")
            return f"Runs the same warehouse query {s.rep} times in one call ({short}): read it once and keep it for the call"
        crowd = crowding(s, median)
        if crowd:
            return crowd
        if OUTSIDE.search(name):
            return "Waits on an outside site"
        if mb >= 3:
            return f"Sends {mb:.1f} MB each time: send less, or a page at a time"
        if s.queries / n >= 40:
            return f"Runs {s.queries / n:.0f} warehouse queries a call: join them into fewer"
        if q_share >= 0.6:
            return f"Most of its time is in warehouse queries ({s.queries / n:.0f} a call): Look inside shows which"
        if s.n >= 3 and s.max > 5 * max(median, 1) and s.max > slow_s("api") * 1000:
            return "Slow now and then, quick otherwise: a first call after a new build, or something kept running out"
        if s.queries and q_share < 0.3:
            return "Most of its time is Python work, not queries: Look inside shows which functions"
        return ""
    if kind == "page":
        n = max(1, s.n)
        sc = s.extra.get("slowest_call")
        if sc and sc.get("ms", 0) >= 0.5 * median:
            return f"Waits on {sc['url']} ({sc['ms'] / 1000:.1f} s)"
        calls = s.extra.get("calls", 0) / n
        if calls >= 40:
            return f"Asks for {calls:.0f} API calls"
        if s.bytes / n >= 5e6:
            return f"Loads {s.bytes / n / 1e6:.1f} MB"
        return ""
    if kind == "layer":
        n = max(1, s.n)
        data = s.extra.get("data_ms", 0) / n
        feats = s.extra.get("features", 0) / n
        if data and data >= 0.6 * median:
            return f"Waits on its data ({data / 1000:.1f} s)"
        if feats >= 50_000:
            return f"Draws {feats:,.0f} shapes: thin them while zoomed out"
        if data and median - data > 2000:
            return f"Drawing on the map takes {(median - data) / 1000:.1f} s"
        return ""
    return ""


def crowding(s: _Stat, median: float) -> str:
    """When most of a call's slow times came in busy moments (just after a start, or beside many other calls)
    and it is quick on its own: says so, rather than blaming the call."""
    c = int(s.extra.get("crowded", 0) or 0)
    qn = int(s.extra.get("quiet_n", 0) or 0)
    if not c or c < 0.5 * max(1, s.n) or median < slow_s("api") * 1000:
        return ""
    where = f"{c} of {s.n} ran in the first {WARM_S // 60} minutes after the app started or beside {CROWD}+ other calls"
    if qn:
        alone = s.extra.get("quiet_ms", 0) / qn
        if alone < median / 3:
            return f"Slow mostly when the app is busy ({where}); on its own it takes about {_secs(alone)}"
        return ""
    return f"Timed only when the app was busy ({where}): Look inside times it on its own"


def _secs(ms: float) -> str:
    return f"{ms / 1000:.1f} s" if ms >= 1000 else f"{ms:.0f} ms"


def summary(days: int = 7) -> dict:
    """Every name timed in the last `days` days, by kind, slowest median first, with the change
    against the days before (when kept)."""
    got = _days(days * 2)
    cut = (date.today() - timedelta(days=days - 1)).isoformat()
    now_d = [(d, s) for d, s in got if d >= cut]
    before_d = [(d, s) for d, s in got if d < cut]
    out: dict = {"days": days, "kinds": {}, "processes": [], "from": now_d[0][0] if now_d else date.today().isoformat(),
                 "recording": recording(), "counting": bool(settings().get("speed_queries", True)),
                 "slow_s": {k: slow_s(k) for k in ("api", "page", "layer")}}
    for kind in ("api", "page", "layer"):
        names = {n for _, s in now_d for n in s.get(kind, {})}
        rows = []
        for name in names:
            per_day = [(d, s[kind][name]) for d, s in now_d if name in s.get(kind, {})]
            st = _merge([x for _, x in per_day])
            if not st.n:
                continue
            med = statistics.median(st.sample) if st.sample else st.total / st.n
            before = [s[kind][name] for _, s in before_d if name in s.get(kind, {})]
            med_before = None
            if before:
                b = _merge(before)
                med_before = statistics.median(b.sample) if b.sample else (b.total / b.n if b.n else None)
            rows.append({"name": name, "n": st.n, "median_ms": round(med, 1), "p95_ms": round(_pct(st.sample, 0.95), 1),
                         "max_ms": round(st.max, 1), "slow": st.slow, "errors": st.errors,
                         "queries": round(st.queries / st.n, 1), "q_ms": round(st.q_ms / st.n, 1), "repeat": st.rep,
                         "repeat_sql": st.rep_sql, "mb": round(st.bytes / st.n / 1e6, 3),
                         "calls": round(st.extra.get("calls", 0) / st.n, 1) if kind == "page" else None,
                         "slowest_call": st.extra.get("slowest_call") if kind == "page" else None,
                         "data_ms": round(st.extra.get("data_ms", 0) / st.n, 1) if kind == "layer" else None,
                         "features": round(st.extra.get("features", 0) / st.n) if kind == "layer" else None,
                         "trend": [[d, round(statistics.median(x.sample), 1) if x.sample else 0] for d, x in per_day],
                         "median_before_ms": round(med_before, 1) if med_before else None,
                         "crowded": int(st.extra.get("crowded", 0) or 0) if kind == "api" else None,
                         "alone_ms": (round(st.extra["quiet_ms"] / st.extra["quiet_n"], 1)
                                      if kind == "api" and st.extra.get("quiet_n") else None),
                         "by": {k[3:]: int(v) for k, v in sorted(st.extra.items()) if k.startswith("by:")} if kind == "api" else None,
                         "why": why(kind, name, st, med)})
        rows.sort(key=lambda r: -r["median_ms"])
        out["kinds"][kind] = rows
    out["processes"] = sorted({who for r in out["kinds"]["api"] for who in r["by"]}, key=lambda w: (w != KEEPER, w))
    out["timed"] = {k: sum(r["n"] for r in v) for k, v in out["kinds"].items()}
    out["slower"] = sum(1 for v in out["kinds"].values() for r in v
                        if r["median_before_ms"] and r["median_ms"] > 1.5 * r["median_before_ms"] and r["median_ms"] > 300)
    return out


def process_now() -> dict:
    """What this process is doing, for the Speed page's Processes tab (the front door asks each every few seconds)."""
    with BOOK.lock:
        calls = sum(s.n for s in BOOK.stats.get("api", {}).values()) if BOOK.day == date.today().isoformat() else 0
    return {"process": process(), "pid": os.getpid(), "memory": procs.memory(), "cpu_s": round(time.process_time(), 2),
            "up_s": round(time.monotonic() - _STARTED), "now": _inflight[0], "calls_today": calls}


# ------------------------------------------------------------------ sweeps
SKIP_SWEEP = re.compile(r"stream|events$|export|download|tiles|backup|cover-change|selfcheck|problem-report|/speed|\.md$|\.csv$|"
                        r"/live/|/watch|/find/search")  # find/search: asks Dateno online and needs words to search
LAYER_SWEEP_URL = "http://localhost:3030/speed?tab=sweeps&run=layers"  # speed.bat --layers
_sweep: dict = {"running": False, "id": None, "done": 0, "of": 0, "now": "", "error": None}
_sweep_lock = threading.Lock()


def sweep_paths(app) -> list[str]:
    """Every GET under /api/v1 that needs no inputs, less streams, downloads, live feeds and checks."""
    out = []
    for p, v in app.openapi().get("paths", {}).items():
        g = v.get("get")
        if not g or not p.startswith("/api/v1/") or "{" in p or SKIP_SWEEP.search(p):
            continue
        if any(x.get("required") for x in g.get("parameters") or []):
            continue
        out.append(p)
    return sorted(out)


def _sweep_file(sid: str) -> Path:
    return folder() / f"sweep-{sid}.json"


def _ask(client, path: str) -> dict:
    """One call through the whole app (middleware and all), with what it did inside."""
    t = time.perf_counter()
    try:
        r = client.get(path, headers={"x-speed-sweep": "1"})  # the client's own timeout (speed.bat: 120 s)
        ms = (time.perf_counter() - t) * 1000
        st = r.headers.get("server-timing", "")
        m = re.search(r"queries=(\d+) repeat=(\d+)", st)
        dbm = re.search(r"db;dur=([\d.]+)", st)
        return {"kind": "api", "name": path, "ms": round(ms, 1), "status": r.status_code, "bytes": len(r.content),
                "queries": int(m.group(1)) if m else None, "repeat": int(m.group(2)) if m else None,
                "q_ms": float(dbm.group(1)) if dbm else None}
    except Exception as exc:  # noqa: BLE001 - a call that breaks is part of what a sweep finds
        return {"kind": "api", "name": path, "ms": round((time.perf_counter() - t) * 1000, 1), "status": 0, "error": str(exc)[:200]}


def run_sweep(app, *, sid: str | None = None, base_url: str | None = None, on_row=None, how: str = "") -> dict:
    """Times every no-input API call, one after another. In-process (TestClient, no lifespan) unless
    base_url points at a running API. Saves sweep-<id>.json and returns it."""
    sid = sid or datetime.now().strftime("%Y%m%d-%H%M%S")
    paths = sweep_paths(app)
    if base_url:
        import httpx
        client = httpx.Client(base_url=base_url, timeout=120)
    else:
        from fastapi.testclient import TestClient
        client = TestClient(app, raise_server_exceptions=False)
    rows = []
    _sweep.update(running=True, id=sid, done=0, of=len(paths), now="", error=None)
    try:
        for i, p in enumerate(paths):
            _sweep.update(now=p)
            row = _ask(client, p)
            rows.append(row)
            _sweep["done"] = i + 1
            if on_row:
                on_row(i, len(paths), row)
            if _sweep.get("stop"):
                break
    finally:
        _sweep.update(running=False, now="", stop=False)
    d = {"id": sid, "at": datetime.now().isoformat(timespec="seconds"), "how": how or ("speed.bat" if base_url else "API calls"),
         "rows": rows}
    _save_sweep(d)
    return d


def _save_sweep(d: dict) -> None:
    f = folder()
    f.mkdir(parents=True, exist_ok=True)
    tmp = local.spare(_sweep_file(d["id"]))
    tmp.write_text(json.dumps(d), encoding="utf-8")
    local.swap(tmp, _sweep_file(d["id"]))
    prune()


def start_sweep(app) -> dict:
    with _sweep_lock:
        if _sweep["running"]:
            return status()
        sid = datetime.now().strftime("%Y%m%d-%H%M%S")
        _sweep.update(running=True, id=sid, done=0, of=0, error=None)

    def go() -> None:
        try:
            run_sweep(app, sid=sid, how="Time everything")
        except Exception as exc:  # noqa: BLE001 - shown on the page
            _sweep.update(running=False, error=str(exc)[:300])
            log.warning("speed sweep failed: %s", exc)

    threading.Thread(target=go, daemon=True, name="speed-sweep").start()
    return status()


def stop_sweep() -> dict:
    _sweep["stop"] = True
    return status()


def status() -> dict:
    return {k: _sweep.get(k) for k in ("running", "id", "done", "of", "now", "error")}


def add_to_sweep(sid: str, rows: list[dict], how: str = "") -> dict:
    """Pages and map layers a sweep timed in the browser, added to the sweep they belong to (or a sweep
    of their own, such as Time map layers, named by how)."""
    if not re.fullmatch(r"\d{8}-\d{6}", sid or ""):
        raise ValueError("not a sweep")
    p = _sweep_file(sid)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {"id": sid, "at": datetime.now().isoformat(timespec="seconds"), "how": how[:60] or "pages and layers", "rows": []}
    keep = []
    for r in rows[:2000]:
        if not isinstance(r, dict) or r.get("kind") not in ("page", "layer"):
            continue
        keep.append({"kind": r["kind"], "name": str(r.get("name", ""))[:200], "ms": float(r.get("ms") or 0),
                     "status": int(r.get("status") or 200), "calls": r.get("calls"), "bytes": r.get("bytes"),
                     "slowest": r.get("slowest") if isinstance(r.get("slowest"), dict) else None,
                     "data_ms": r.get("data_ms"), "features": r.get("features"),
                     "error": str(r.get("error") or "")[:200] or None})
    names = {(r["kind"], r["name"]) for r in keep}
    d["rows"] = [r for r in d.get("rows", []) if (r.get("kind"), r.get("name")) not in names] + keep
    _save_sweep(d)
    return {"id": sid, "rows": len(d["rows"])}


def sweeps() -> list[dict]:
    """Every sweep kept, newest first, each with its slowest rows and what got slower since the one before."""
    f = folder()
    got = []
    for p in sorted(f.glob("sweep-*.json")) if f.is_dir() else []:
        try:
            got.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    out = []
    before: dict = {}
    for d in got:
        rows = d.get("rows", [])
        now = {(r.get("kind"), r.get("name")): r for r in rows}
        slower = []
        for k, r in now.items():
            b = before.get(k)
            if b and b.get("ms") and r.get("ms", 0) > 1.5 * b["ms"] and r["ms"] - b["ms"] > 300:
                slower.append({"kind": k[0], "name": k[1], "ms": r["ms"], "before_ms": b["ms"]})
        slower.sort(key=lambda x: -(x["ms"] - x["before_ms"]))
        kinds = {}
        for kind in ("api", "page", "layer"):
            ks = [r for r in rows if r.get("kind") == kind]
            if ks:
                kinds[kind] = {"count": len(ks), "total_s": round(sum(r.get("ms", 0) for r in ks) / 1000, 1),
                               "slow": sum(1 for r in ks if r.get("ms", 0) > slow_s(kind) * 1000),
                               "failed": sum(1 for r in ks if (r.get("status") or 0) >= 500 or r.get("status") == 0)}
        out.append({"id": d.get("id"), "at": d.get("at"), "how": d.get("how"), "kinds": kinds,
                    "slowest": sorted(rows, key=lambda r: -r.get("ms", 0))[:25], "slower": slower[:25]})
        before = {**before, **now}
    return out[::-1]


# ------------------------------------------------------------------ look inside one call
def look_inside(app, path: str) -> dict:
    """Runs one GET again with query tracing and a profiler, and says where its time went."""
    if not path.startswith("/api/"):
        path = "/api/v1" + (path if path.startswith("/") else "/" + path)
    from fastapi.testclient import TestClient

    client = TestClient(app, raise_server_exceptions=False)
    # One at a time (the call looked inside is handed back through _LAST_INSIDE); a second ask while one runs is
    # told so at once instead of holding a worker thread until the first is done.
    if not _inside_lock.acquire(timeout=5):
        return {"path": path, "status": 0, "ms": 0, "bytes": 0, "queries": None,
                "verdict": "Another call is being looked inside; try again when it is done."}
    try:
        _LAST_INSIDE.clear()
        t = time.perf_counter()
        r = client.get(path, headers={"x-speed-inside": "1"})
        ms = (time.perf_counter() - t) * 1000
        call: Call | None = _LAST_INSIDE.pop("call", None)
    finally:
        _inside_lock.release()
    out: dict = {"path": path, "status": r.status_code, "ms": round(ms, 1), "bytes": len(r.content)}
    if call is None:
        out.update(queries=None, verdict="Could not look inside this call.")
        return out
    queries = sorted(({"sql": sql, "n": n, "ms": round(t_ms, 1)} for sql, (n, t_ms) in call.by_sql.items()),
                     key=lambda q: -q["ms"])
    functions = []
    if call.profile is not None:
        st = call.profile
        # Only what the call itself ran: from Python 3.12 the profiler also sees the app's other threads.
        reach = None
        if call.root and call.root in st.stats:
            st.calc_callees()
            reach, todo = {call.root}, [call.root]
            while todo:
                for k in st.all_callees.get(todo.pop(), {}):
                    if k not in reach:
                        reach.add(k)
                        todo.append(k)
        for key, (cc, nc, tt, ct, _callers) in sorted(st.stats.items(), key=lambda kv: -kv[1][3]):
            file, line, fn = key
            if "worldmodel" not in file or (reach is not None and key not in reach):
                continue
            mod = re.sub(r".*worldmodel_(api|contract|data)[\\/]", r"\1.", file).replace("\\", ".").replace("/", ".").removesuffix(".py")
            functions.append({"fn": f"{mod}.{fn}", "line": line, "own_ms": round(tt * 1000, 1), "cum_ms": round(ct * 1000, 1), "calls": nc})
            if len(functions) >= 15:
                break
    parts = [{"what": f"{q['n']} × {q['sql'][:80]}" if q["n"] > 1 else q["sql"][:90], "ms": q["ms"]} for q in queries[:5]]
    rest_q = sum(q["ms"] for q in queries[5:])
    if len(queries) > 5:
        parts.append({"what": f"{sum(q['n'] for q in queries[5:])} other queries", "ms": round(rest_q, 1)})
    work = call.work_ms if call.work_ms is not None else ms
    python_ms = max(0.0, work - call.q_ms)
    parts.append({"what": "Python work outside the queries", "ms": round(python_ms, 1)})
    if call.encode_ms is not None:
        parts.append({"what": "Turning the answer into JSON", "ms": round(call.encode_ms, 1)})
    n, sql, rep_ms = call.most_repeated()
    if n >= REPEAT_FLAG or (n >= 5 and rep_ms > 0.5 * ms):
        verdict = (f"Most of the time: {n} reads of the same query ({rep_ms / 1000:.1f} s). Read it once and keep it for "
                   f"the call, or read everything in one query.")
    elif call.q_ms > 0.6 * ms and queries:
        verdict = f"Most of the time is in warehouse queries ({call.queries}); the slowest is first below."
    elif call.encode_ms and call.encode_ms > 0.4 * ms:
        verdict = f"Most of the time is turning a {len(r.content) / 1e6:.1f} MB answer into JSON: send less."
    elif functions:
        verdict = f"Most of the time is Python work; the functions below take the most (start with {functions[0]['fn']})."
    else:
        verdict = "Nothing stands out."
    if ms < 200:
        verdict += " It was quick this time: answers kept from earlier calls can hide a slow first call."
    out.update(queries=call.queries, q_ms=round(call.q_ms, 1), encode_ms=call.encode_ms and round(call.encode_ms, 1),
               work_ms=call.work_ms and round(call.work_ms, 1), verdict=verdict, parts=parts, top_queries=queries[:15],
               functions=functions)
    out["saved"] = _save_inside(out)
    return out


_LAST_INSIDE: dict = {}
_inside_lock = threading.Lock()


def keep_inside(call: Call) -> None:
    """The middleware hands the looked-inside call back here (the test client runs it on another thread)."""
    if call.trace:
        _LAST_INSIDE["call"] = call


def _save_inside(d: dict) -> str:
    f = folder()
    f.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", d["path"].lower().removeprefix("/api/v1/"))[:60].strip("-") or "call"
    p = f / f"inside-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{slug}.txt"
    lines = [f"{d['path']}  {d['ms'] / 1000:.2f} s  HTTP {d['status']}  {d['bytes'] / 1e6:.2f} MB", "", d["verdict"], "",
             "Where the time went:"]
    lines += [f"  {x['ms'] / 1000:8.2f} s  {x['what']}" for x in d.get("parts", [])]
    lines += ["", f"Warehouse queries: {d.get('queries')} ({(d.get('q_ms') or 0) / 1000:.2f} s)"]
    lines += [f"  {q['n']:5d} ×  {q['ms'] / 1000:8.2f} s  {q['sql']}" for q in d.get("top_queries", [])]
    lines += ["", "Python functions (own time, with what they call, calls):"]
    lines += [f"  {x['own_ms'] / 1000:8.2f} s  {x['cum_ms'] / 1000:8.2f} s  {x['calls']:7d}  {x['fn']} (line {x['line']})"
              for x in d.get("functions", [])]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    prune()
    return str(p)


# ------------------------------------------------------------------ speed.bat: python -m worldmodel_api.speed
def _html_report(d: dict, before: dict | None) -> str:
    import html

    prev = {(r.get("kind"), r.get("name")): r for r in (before or {}).get("rows", [])}
    slow_ms = slow_s("api") * 1000
    rows = sorted(d["rows"], key=lambda r: -r.get("ms", 0))
    body = []
    for r in rows:
        b = prev.get((r.get("kind"), r.get("name")))
        change = ""
        if b and b.get("ms"):
            ratio = r["ms"] / b["ms"] if b["ms"] else 1
            if ratio > 1.5 and r["ms"] - b["ms"] > 300:
                change = f'<span class="bad">{ratio:.1f}× slower</span>'
            elif ratio < 0.67 and b["ms"] - r["ms"] > 300:
                change = f'<span class="good">{1 / ratio:.1f}× quicker</span>'
        status = r.get("status")
        cls = "bad" if (status or 0) >= 500 or status == 0 else ("slow" if r["ms"] > slow_ms else "")
        body.append(f'<tr class="{cls}"><td>{html.escape(r["name"])}</td><td class="n">{r["ms"] / 1000:.2f} s</td>'
                    f'<td class="n">{status}</td><td class="n">{r.get("queries") if r.get("queries") is not None else ""}</td>'
                    f'<td class="n">{r.get("repeat") or ""}</td><td class="n">{(r.get("bytes") or 0) / 1e6:.2f}</td><td>{change}</td></tr>')
    total = sum(r.get("ms", 0) for r in rows) / 1000
    slow = sum(1 for r in rows if r.get("ms", 0) > slow_ms)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Speed sweep {d['id']}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;margin:24px;color:#1c2226}}table{{border-collapse:collapse}}td,th{{padding:4px 10px;border-bottom:1px solid #ddd;text-align:left}}
.n{{text-align:right;font-variant-numeric:tabular-nums}}.bad{{color:#b3261e}}.slow td:nth-child(2){{color:#b7791f;font-weight:600}}.good{{color:#2e7d4f}}</style></head><body>
<h1>Speed sweep {d['at']}</h1><p>{len(rows)} API calls in {total:.0f} s; {slow} over {slow_ms / 1000:g} s. Slowest first. Repeat: the most times one call ran the same warehouse query.
The app's Speed page (Data menu) shows this sweep too, with pages and map layers when they are timed there.</p>
<table><tr><th>Call</th><th class="n">Time</th><th class="n">HTTP</th><th class="n">Queries</th><th class="n">Repeat</th><th class="n">MB</th><th>Against the sweep before</th></tr>
{''.join(body)}</table></body></html>"""


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="speed", description="Time every API call that needs no inputs and write a report.")
    ap.add_argument("--url", default="", help="a running API to time (default: the app on this PC if it runs, else the warehouse in this program)")
    ap.add_argument("--only", default="", help="only calls whose path contains this text")
    ap.add_argument("--no-open", action="store_true", help="do not open the report")
    ap.add_argument("--layers", action="store_true",
                    help="time every map layer on and off instead: opens the Speed page, which does it in the browser")
    a = ap.parse_args(argv)
    if a.layers:
        import webbrowser

        url = LAYER_SWEEP_URL
        print("Opening the Speed page to time every map layer on and off (world, region and a small area).")
        print("Keep that browser window in front until it is done (about 20 to 40 minutes); the results stay on")
        print("the Speed page under Sweeps, compared with the run before.")
        print(url)
        if not a.no_open:
            webbrowser.open(url)
        return 0
    if not a.url:  # the app already running: time that (its answers kept from earlier count, as when you use it)
        import httpx
        try:
            if httpx.get("http://127.0.0.1:8000/health", timeout=3).status_code == 200:
                a.url = "http://127.0.0.1:8000"
        except httpx.HTTPError:
            pass
    from worldmodel_api import main as api_main

    app = api_main.app
    if a.only:
        global sweep_paths
        everything = sweep_paths
        sweep_paths = lambda app_: [p for p in everything(app_) if a.only in p]  # noqa: E731
    before = (sweeps() or [None])[0]
    before_d = None
    if before:
        try:
            before_d = json.loads(_sweep_file(before["id"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            before_d = None

    slow_ms = slow_s("api") * 1000
    very_ms = max(VERY_SLOW_S * 1000, slow_ms * 2)

    def tier(row: dict) -> str:
        if (row.get("status") or 0) >= 500 or row.get("status") == 0:
            return "FAILED"
        if 400 <= (row.get("status") or 0) < 500:
            return "not asked right"  # needs an input the sweep does not give: not a speed result
        return "VERY SLOW" if row["ms"] > very_ms else "slow" if row["ms"] > slow_ms else ""

    def show(i: int, n: int, row: dict) -> None:
        mark = tier(row)
        if mark == "not asked right":
            mark = ""
        print(f"\r{i + 1:4d}/{n}  {row['ms'] / 1000:6.2f} s  {row['name'][:70]:<70}  {mark}".rstrip(), end="\n" if mark else "", flush=True)

    print(f"Timing every API call on {a.url or 'the warehouse'} (one at a time; Ctrl+C stops and keeps what was timed)")
    print(f"Only slow calls are listed: slow over {slow_ms / 1000:g} s (Settings > Speed), VERY SLOW over {very_ms / 1000:g} s. "
          "In the first few minutes after the API starts it is still warming up, so times run high.")
    try:
        d = run_sweep(app, base_url=a.url or None, on_row=show, how="speed.bat")
    except KeyboardInterrupt:
        print("\nStopped.")
        return 1
    print()
    out = folder() / f"sweep-{d['id']}.html"
    out.write_text(_html_report(d, before_d), encoding="utf-8")
    tiers = Counter(tier(r) for r in d["rows"])
    rows = sorted((r for r in d["rows"] if tier(r) != "not asked right"), key=lambda r: -r.get("ms", 0))
    print(f"{len(rows)} calls, {sum(r['ms'] for r in rows) / 1000:.0f} s in all: {tiers.get('', 0)} quick, {tiers.get('slow', 0)} slow, "
          f"{tiers.get('VERY SLOW', 0)} very slow, {tiers.get('FAILED', 0)} failed"
          + (f" ({tiers['not asked right']} needed an input and were left out)" if tiers.get("not asked right") else "") + ". Worst first:")
    for r in rows[:15]:
        rep = f", same query {r['repeat']}x" if (r.get("repeat") or 0) >= REPEAT_FLAG else ""
        print(f"  {r['ms'] / 1000:7.2f} s  {r['name']}{rep}  {tier(r)}".rstrip())
    print(f"Report: {out}")
    if not a.no_open and sys.platform.startswith("win"):
        import os
        os.startfile(out)  # noqa: S606 - the user's own report
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
