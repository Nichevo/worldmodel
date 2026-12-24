"""Slow answers that only change with a new build, kept on disk.

Stress now's Past view, the pressures panel, Trouble ahead's past, each map layer's details, the Long history
answers, the Sectors, Climate and Cities tables and more take seconds to minutes to work out on the full data, yet
stay the same until the next build. They used to live only in memory, so every restart (update.bat, start.bat) and
every refresh started them again from nothing. Here each is saved under var/prebuilt/<build>/ the first time it is
made (the warm-up after each build makes them in the background, warmup.py) and read back in milliseconds.

Two layers: kept() for shared pieces (the pressures panel, Trouble ahead's panels, Stress now's past, Long
history answers) and Middleware for whole page answers (PAGES). While a new build's page copy is being made, the
page gets the build before's copy at once with the header X-Past-Copy, and the web app shows a clear note that it
is the past copy (Settings > Looking after the data > "Show the last copy while a new one is made", prebuilt_stale).
"Keep slow answers on disk" (prebuilt_keep) switches all of it off. The newest 2 builds' copies are kept.
"""

from __future__ import annotations

import hashlib
import logging
import os
import pickle
import re
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from worldmodel_contract import local

log = logging.getLogger(__name__)

VERSION = 1  # raise when what is saved changes shape
KEEP_BUILDS = 2
MISSING = object()

_mem: dict[str, tuple[str, Any]] = {}  # name -> (build, value): the newest copy of each answer
_mem_lock = threading.Lock()
_locks: dict[str, threading.Lock] = {}
_code: str | None = None


def _settings() -> dict:
    try:
        return local.load_settings()
    except Exception:  # noqa: BLE001
        return {}


def on() -> bool:
    if os.environ.get("WORLDMODEL_PREBUILT") == "0":  # the test suite: answers from swapped warehouses must not stick
        return False
    return _settings().get("prebuilt_keep", True) is not False


def stale_ok() -> bool:
    return _settings().get("prebuilt_stale", True) is not False


def code_stamp() -> str:
    """A hash of the app's own code and the contract, so a code update never reads back an answer made by older code."""
    global _code
    if _code is None:
        import worldmodel_api
        import worldmodel_contract

        h = hashlib.sha1(str(VERSION).encode())
        for pkg in (worldmodel_api, worldmodel_contract):
            root = Path(pkg.__file__).parent
            for p in sorted(root.rglob("*")):
                if p.suffix in (".py", ".yaml", ".yml", ".json") and p.is_file() and "__pycache__" not in p.parts:
                    try:
                        h.update(p.relative_to(root).as_posix().encode())
                        h.update(p.read_bytes())
                    except OSError:
                        pass
        _code = h.hexdigest()[:16]
    return _code


def build_now() -> str:
    """The live build's id inside the API ("" elsewhere: tests, the build, the helper program, where nothing is kept)."""
    try:
        from worldmodel_api.core import _build_id

        return _build_id()
    except Exception:  # noqa: BLE001
        return ""


def folder() -> Path:
    return local.home() / "prebuilt"


def _safe(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_.=-]+", "_", s).strip("_")
    if len(s) > 120:
        s = s[:100] + "_" + hashlib.sha1(s.encode()).hexdigest()[:12]
    return s or "x"


def _path(build: str, name: str) -> Path:
    return folder() / _safe(build) / f"{_safe(name)}.pickle"


def load(build: str, name: str) -> Any:
    """The saved answer for this build and name, or MISSING (none yet, or made by other code)."""
    if not build or not on():
        return MISSING
    try:
        with _path(build, name).open("rb") as fh:
            d = pickle.load(fh)  # the app's own file, written by save() below
    except FileNotFoundError:
        return MISSING
    except Exception as exc:  # noqa: BLE001 - a broken file is made again
        log.info("prebuilt %s unreadable: %s", name, exc)
        return MISSING
    if not isinstance(d, dict) or d.get("version") != VERSION or d.get("code") != code_stamp() or d.get("name") != name:
        return MISSING
    return d.get("value", MISSING)


def save(build: str, name: str, value: Any) -> None:
    if not build or not on():
        return
    p = _path(build, name)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.spare(p)
        with tmp.open("wb") as fh:
            pickle.dump({"version": VERSION, "code": code_stamp(), "name": name, "at": time.time(), "value": value}, fh,
                        protocol=pickle.HIGHEST_PROTOCOL)
        local.swap(tmp, p)
    except Exception as exc:  # noqa: BLE001 - not kept: worked out again next time
        log.info("prebuilt %s not saved: %s", name, exc)
        try:
            tmp.unlink(missing_ok=True)  # type: ignore[possibly-undefined]
        except Exception:  # noqa: BLE001
            pass
        return
    prune(build)


def _older(build: str, name: str) -> tuple[str, Any] | None:
    """The newest copy of `name` from another build on disk."""
    if not on():
        return None
    try:
        dirs = sorted((d for d in folder().iterdir() if d.is_dir() and d.name != _safe(build)),
                      key=lambda d: d.stat().st_mtime, reverse=True)
    except OSError:
        return None
    for d in dirs:
        v = load(d.name, name)
        if v is not MISSING:
            return d.name, v
    return None


def _lock(name: str) -> threading.Lock:
    with _mem_lock:
        if len(_locks) > 512:
            for k in [k for k, v in _locks.items() if not v.locked()]:
                del _locks[k]
        return _locks.setdefault(name, threading.Lock())


def kept(name: str, build: str, make: Callable[[], Any]) -> Any:
    """`make()`'s answer for this build: from memory, else from disk, else worked out once (and saved).
    For the pieces many pages share (the pressures panel, Trouble ahead's panels, Stress now's past, the
    Long history answers); whole page answers are kept by Middleware below."""
    if not build or not on():
        return make()
    with _mem_lock:
        hit = _mem.get(name)
    if hit and hit[0] == build:
        return hit[1]
    with _lock(name):
        with _mem_lock:
            hit = _mem.get(name)
        if hit and hit[0] == build:
            return hit[1]
        v = load(build, name)
        if v is MISSING:
            t = time.monotonic()
            v = make()
            took = time.monotonic() - t
            if took > 1:
                log.info("prebuilt %s made in %.1f s", name, took)
            save(build, name, v)
        with _mem_lock:
            if len(_mem) > 400:
                _mem.clear()
            _mem[name] = (build, v)
        return v


# ============================================================================= whole page answers
# GET calls whose answer depends only on the build, the settings and the month (never on live feeds, your own
# notes or the forecasts log). Each is kept per build and query; a call with ?x=1 and one without are two copies.
PAGES = [
    r"/stress/past(/[A-Z0-9_-]+)?", r"/outlook/trouble/past", r"/pressures/(meta|map|check)",
    r"/sectors/(overview|prices|mines|mine-lead-times|leaders|by-country|glossary)", r"/sectors/(?P<sector>[a-z0-9_]+)",
    r"/transport/pressure/(causes|map)",
    r"/cities/(largest|scores)", r"/land/cities", r"/crops/(levels|top|where/[^/]+|place/[^/]+)", r"/food/(leaders|podium)",
    r"/climate(/(enso|headlines|sea-ice|storms|policy))?", r"/economy/(currencies|markets)", r"/crises", r"/tourism",
    r"/energy/electricity-mix", r"/disease/(now|forecast-map)", r"/scorecard", r"/datasets", r"/alike/move",
    r"/track-record(/compare)?", r"/religion(/scan|/links(/(meta|grid|splits))?)?",
    r"/long(/(sizes|power/[^/]+|power/[^/]+/expansion|world|weapons|weapons/levels|weapons/forts|ruled|series|regions|events"
    r"|rulers|voyages|thenandnow|factors|cycle|arcs|stages|country/[^/]+))?",
    r"/layer-details(/country/[^/]+)?", r"/layer-details/(?P<layer>[a-z0-9_]+)(/(coverage|gaps|items))?",
]
_PAGES = re.compile(r"^/api/v1(" + "|".join(f"(?:{p})" for p in PAGES) + r")$")
DAILY = re.compile(r"^/api/v1/(economy/(currencies|markets)|disease/(now|forecast-map))$")  # these count days since the last figure
SKIP_SETTINGS = ("speed_", "api_readers", "api_same_page", "prebuilt_", "warm_after_build", "schedule_", "map_remember", "selfcheck_")


def page_ok(path: str) -> bool:
    m = _PAGES.match(path)
    if not m:
        return False
    sector = m.groupdict().get("sector")
    if sector:  # a sector's own page, not another call under /sectors
        try:
            from worldmodel_contract import sectors as sec

            return sec.sector(sector) is not None
        except Exception:  # noqa: BLE001
            return False
    layer = m.groupdict().get("layer")
    if layer:
        try:
            from worldmodel_contract import layer_details as spec

            d = spec.BY_ID.get(layer)
            return d is not None and d.kind not in ("live", "events")  # live layers move every few minutes
        except Exception:  # noqa: BLE001
            return False
    return True


def _settings_stamp() -> str:
    s = _settings()
    try:
        keys = sorted(k for k in local.SETTINGS if not k.startswith(SKIP_SETTINGS))
    except Exception:  # noqa: BLE001
        keys = sorted(s)
    return hashlib.sha1(repr([(k, s.get(k)) for k in keys]).encode()).hexdigest()[:10]


_defaults: dict[str, dict[str, str]] = {}


def _route_defaults(app, path: str) -> dict[str, str]:
    """The route's query defaults as the URL would spell them, so ?step=10 and no step at all share one copy."""
    if path in _defaults:
        return _defaults[path]
    out: dict[str, str] = {}
    try:
        from worldmodel_api.core import api as router  # the app's own routes (the app's list may be wrapped)

        for r in router.routes:
            rx = getattr(r, "path_regex", None)
            dep = getattr(r, "dependant", None)
            if rx is None or dep is None or "GET" not in (getattr(r, "methods", None) or ()) or not rx.match(path):
                continue
            for f in dep.query_params:
                d = getattr(f, "default", None)
                if d is None or d is ... or type(d).__name__ == "PydanticUndefinedType":
                    continue
                out[f.alias or f.name] = str(d).lower() if isinstance(d, bool) else str(d)
            break
    except Exception:  # noqa: BLE001 - without defaults, each spelling just keeps its own copy
        pass
    if len(_defaults) > 2000:
        _defaults.clear()
    _defaults[path] = out
    return out


def page_name(path: str, query: bytes, app=None) -> str:
    from datetime import date
    from urllib.parse import parse_qsl, urlencode

    pairs = parse_qsl(query.decode("latin-1"), keep_blank_values=False) if query else []
    if pairs and app is not None:
        dflt = _route_defaults(app, path)
        pairs = [(k, v) for k, v in pairs if dflt.get(k) != v]
    q = urlencode(sorted(pairs))
    today = date.today()
    when = today.isoformat() if DAILY.match(path) else today.strftime("%Y-%m")
    return f"page:{path}?{q}|{when}|{_settings_stamp()}"


_filling: dict[str, float] = {}  # page answers being made in the background (name -> since)


def making() -> list[str]:
    with _mem_lock:
        for k in [k for k, t in _filling.items() if time.time() - t > 3600]:
            _filling.pop(k, None)  # never left stuck
        return sorted(_filling)


def wait_idle(timeout: float = 1800) -> None:
    """Waits for the page answers being made in the background (the warm-up waits, so it makes one thing at a time)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not making():
            return
        time.sleep(0.5)


def _iso(t: float) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


class Middleware:
    """Keeps the whole answer of each page in PAGES per build (memory and disk), and answers from it.

    A page with no copy for this build yet but one from the build before is answered with that copy at once, with
    the header X-Past-Copy (when the copy was made, in UTC) so the web app shows a clear note, while the new copy is
    made in the background (unless Settings say to wait). The warm-up after a build asks with x-prebuild: 1, which
    always waits for the new copy."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "GET" or not page_ok(scope.get("path", "")) or not on():
            await self.inner(scope, receive, send)
            return
        try:
            from worldmodel_api.core import _build_id

            build = _build_id()
        except Exception:  # noqa: BLE001 - no warehouse yet: nothing to keep
            await self.inner(scope, receive, send)
            return
        name = page_name(scope["path"], scope.get("query_string") or b"", scope.get("app"))
        got = self._have(build, name)
        if got is not None:
            await _send(send, got, {b"x-prebuilt": b"kept"})
            return
        headers = dict(scope.get("headers") or [])
        if headers.get(b"x-prebuild") != b"1" and stale_ok():
            old = await _to_thread(_older, build, name)
            if old is not None:
                self._fill_later(scope, build, name)
                await _send(send, old[1], {b"x-past-copy": _iso(old[1].get("at", 0)).encode(), b"x-prebuilt": b"past"})
                return
        await self._run(scope, receive, send, build, name)

    def _have(self, build: str, name: str) -> dict | None:
        with _mem_lock:
            hit = _mem.get(name)
        if hit and hit[0] == build:
            return hit[1]
        v = load(build, name)
        if v is MISSING:
            return None
        with _mem_lock:
            _mem[name] = (build, v)
        return v

    async def _run(self, scope, receive, send, build: str, name: str, forward: bool = True) -> None:
        state: dict = {"status": 0, "headers": [], "body": [], "stream": False}

        async def catch(msg):
            if msg["type"] == "http.response.start":
                state["status"] = msg.get("status", 200)
                state["headers"] = list(msg.get("headers") or [])
                ctype = next((v for k, v in state["headers"] if k.lower() == b"content-type"), b"")
                state["stream"] = b"json" not in ctype
            elif msg["type"] == "http.response.body":
                state["body"].append(msg.get("body", b""))
                if not msg.get("more_body"):
                    _done(state, build, name)
            if forward:
                await send(msg)

        await self.inner(scope, receive, catch)

    def _fill_later(self, scope, build: str, name: str) -> None:
        with _mem_lock:
            if name in _filling:
                return
            _filling[name] = time.time()
        import asyncio

        async def empty():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def run():
            try:
                await self._run(dict(scope), empty, None, build, name, forward=False)
            except Exception:  # noqa: BLE001 - the next visit tries again
                log.exception("prebuilt %s failed", name)
            finally:
                with _mem_lock:
                    _filling.pop(name, None)

        # its own thread and event loop: the visit's loop may be gone (an in-process sweep) before it ends
        threading.Thread(target=asyncio.run, args=(run(),), daemon=True, name=f"prebuilt-{name[5:40]}").start()


def _done(state: dict, build: str, name: str) -> None:
    """Keeps a finished answer when it is a plain 200 JSON reply."""
    if state["status"] != 200 or state["stream"]:
        return
    ctype = next((v for k, v in state["headers"] if k.lower() == b"content-type"), b"application/json")
    v = {"at": time.time(), "ctype": ctype, "body": b"".join(state["body"])}
    with _mem_lock:
        if len(_mem) > 400:
            _mem.clear()
        _mem[name] = (build, v)
    key = "save:" + name
    with _mem_lock:
        _filling[key] = time.time()

    def write() -> None:
        try:
            save(build, name, v)
        finally:
            with _mem_lock:
                _filling.pop(key, None)

    threading.Thread(target=write, daemon=True).start()  # off the event loop


async def _send(send, v: dict, extra: dict[bytes, bytes]) -> None:
    body = v["body"]
    hs = [(b"content-type", v.get("ctype") or b"application/json"), (b"content-length", str(len(body)).encode()),
          (b"access-control-expose-headers", b"x-past-copy"), *extra.items()]
    await send({"type": "http.response.start", "status": 200, "headers": hs})
    await send({"type": "http.response.body", "body": body, "more_body": False})


async def _to_thread(fn, *a):
    import asyncio

    return await asyncio.to_thread(fn, *a)


def prune(build: str, keep: int = KEEP_BUILDS) -> None:
    """Keeps the folders of the newest `keep` builds (always this one)."""
    try:
        dirs = [d for d in folder().iterdir() if d.is_dir()]
    except OSError:
        return
    dirs.sort(key=lambda d: (d.name == _safe(build), d.stat().st_mtime), reverse=True)
    for d in dirs[keep:]:
        shutil.rmtree(d, ignore_errors=True)


def forget() -> None:
    with _mem_lock:
        _mem.clear()


def status() -> dict:
    """What is kept: builds, files and size (for the Speed page and tests)."""
    out = []
    try:
        for d in sorted(folder().iterdir()):
            if d.is_dir():
                fs = list(d.glob("*.pickle"))
                out.append({"build": d.name, "files": len(fs), "bytes": sum(f.stat().st_size for f in fs)})
    except OSError:
        pass
    return {"on": on(), "stale": stale_ok(), "builds": out, "making": making()}
