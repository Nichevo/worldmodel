"""The front door: one address (localhost:8000) in front of several API processes.

Python runs one thread's Python code at a time, so in one process a page's fifty calls take turns, and a slow one
holds up the rest. Here `worldmodel-api` starts:

- the keeper: the whole API as it always was, with every change, the live collectors, jobs and background work;
- a few readers: the same code with no background work (WORLDMODEL_BACKGROUND=0), which answer only the calls
  listed in reader_routes.yaml;
- the front door, this program, which listens on the usual address and passes each call to one of them, streaming
  the answer back as it comes. It does no work of its own, so it adds about a millisecond.

A reader that stops, cannot start or says a call is the keeper's (421) costs nothing but time: its calls go to the
keeper, and it is started again. All of them live in the one API window and end with it.

Settings > How the web app runs > Speed: "Extra processes for reading" (api_readers; Off is one process, as
before) and "Same page, same reader" (api_same_page).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import zlib
from collections import deque
from functools import lru_cache
from importlib import resources
from urllib.parse import parse_qs, urlsplit

import httpx

from worldmodel_api import procs
from worldmodel_contract import local

log = logging.getLogger(__name__)

API = "/api/v1"
ROUTES = "reader_routes.yaml"
PROCESSES = f"{API}/speed/processes"  # answered here: only the front door knows every process
INSIDE = f"{API}/speed/inside"
ASK_FOR = b"x-worldmodel-process"  # a call may name the process it wants (the warm-up)
SPILL = 4  # a page keeps to its reader until that one has this many more calls on hand than the quietest
SAMPLE_S = 5.0
MINUTE = 60.0
SLOWEST_START = 30.0  # seconds between tries at starting a process that keeps stopping
STOP_S = 15.0  # how long a process has to finish off before it is ended
# Headers about one connection, not the message: never passed on (RFC 9110, 7.6.1).
HOP = {b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization", b"proxy-connection", b"te", b"trailer",
       b"transfer-encoding", b"upgrade"}


# ------------------------------------------------------------------ which calls the readers answer
def reader_routes() -> list[str]:
    """The routes in reader_routes.yaml, as FastAPI spells them, without /api/v1."""
    import yaml

    groups = yaml.safe_load(resources.files("worldmodel_api").joinpath(ROUTES).read_text(encoding="utf-8"))
    return [r for routes in groups.values() for r in routes]


def _pattern(route: str) -> str:
    out = []
    for part in re.split(r"(\{[^}]+\})", route):
        out.append((r".+" if part.endswith(":path}") else r"[^/]+") if part.startswith("{") else re.escape(part))
    return "".join(out)


@lru_cache(maxsize=1)
def _readable() -> re.Pattern:
    return re.compile(re.escape(API) + "(?:" + "|".join(_pattern(r) for r in reader_routes()) + ")")


def for_readers(method: str, path: str) -> bool:
    return method == "GET" and _readable().fullmatch(path) is not None


# ------------------------------------------------------------------ one process behind the door
class Child:
    """A keeper or a reader: its program, whether it answers, and what it has been doing."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.proc: subprocess.Popen | None = None
        self.port = 0
        self.up = False
        self.since = 0.0  # when it last came up (monotonic)
        self.starts = 0
        self.now = 0  # calls being worked on
        self.calls = 0
        self.recent: deque[float] = deque()  # when each call of the last minute came
        self.samples: deque[tuple[float, float]] = deque(maxlen=int(MINUTE / SAMPLE_S) + 1)  # (time, CPU seconds so far)
        self.last: dict = {}  # what it last said about itself

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        self.port = _free_port()
        self.starts += 1
        self.samples.clear()
        env = {**os.environ, "WORLDMODEL_PROCESS": self.name, "WORLDMODEL_API_PORT": str(self.port),
               "WORLDMODEL_FRONT_PID": str(os.getpid()), "WORLDMODEL_FRONT_URL": _own_url()}
        if self.name != procs.KEEPER:
            env["WORLDMODEL_BACKGROUND"] = "0"
        # A group of its own, so Ctrl+C in the window reaches the front door alone, which then stops the others in order.
        extra = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
        self.proc = subprocess.Popen([sys.executable, "-P", "-m", "worldmodel_api.front", "--serve"], env=env,
                                     stdin=subprocess.DEVNULL, **extra)

    def ended(self) -> bool:
        return self.proc is None or self.proc.poll() is not None

    def ask_to_stop(self) -> None:
        if not self.ended():
            with contextlib.suppress(OSError):
                self.proc.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGTERM)

    def came(self) -> None:
        self.now += 1
        self.calls += 1
        self.recent.append(time.monotonic())
        self._forget()

    def _forget(self) -> None:
        cut = time.monotonic() - MINUTE
        while self.recent and self.recent[0] < cut:
            self.recent.popleft()

    def busy(self) -> float | None:
        """The share of one CPU core it used over the last minute (more than 1: several at once)."""
        if len(self.samples) < 2:
            return None
        (t0, c0), (t1, c1) = self.samples[0], self.samples[-1]
        return max(0.0, (c1 - c0) / (t1 - t0)) if t1 > t0 else None

    def row(self) -> dict:
        self._forget()
        b = self.busy()
        return {"process": self.name, "up": self.up, "pid": self.proc.pid if self.proc else None, "port": self.port,
                "up_s": round(time.monotonic() - self.since) if self.up else 0, "restarts": max(0, self.starts - 1),
                "now": self.now, "calls_minute": len(self.recent), "calls": self.calls,
                "busy": round(b, 3) if b is not None else None, "memory": self.last.get("memory") if self.up else None}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class House:
    """Every process behind the door: started, watched, started again when one stops, and stopped together."""

    def __init__(self, readers: int, say=print) -> None:
        self.keeper = Child(procs.KEEPER)
        self.readers = [Child(f"reader-{i + 1}") for i in range(readers)]
        self.say = say
        self.stopping = False
        self.tasks: list[asyncio.Task] = []
        self.client: httpx.AsyncClient | None = None
        self.parked: set[str] = set()  # readers stopped while another program has the GPU paused (gpu.py, slim.py)

    @property
    def all(self) -> list[Child]:
        return [self.keeper, *self.readers]

    async def open(self) -> bool:
        """Starts the keeper and waits until it answers; False when it stopped before it could."""
        self.client = httpx.AsyncClient(timeout=4, trust_env=False)
        self.keeper.start()
        if not await self._answers(self.keeper):
            return False
        self.tasks = [asyncio.create_task(self._look_after(c)) for c in self.all]
        self.tasks.append(asyncio.create_task(self._sample()))
        self.tasks.append(asyncio.create_task(self._watch_pause()))
        return True

    def readers_now(self) -> int:
        """How many readers should run now: fewer (api_readers_paused) while a GPU pause holds and the setting
        "Use less memory while paused" is on."""
        try:
            from worldmodel_api import gpu, slim

            if gpu.paused() and slim.wanted():
                return max(0, min(len(self.readers), int(local.load_settings().get("api_readers_paused", 1))))
        except Exception:  # noqa: BLE001 - all of them, as usual
            pass
        return len(self.readers)

    async def _watch_pause(self) -> None:
        while not self.stopping:
            n = await asyncio.to_thread(self.readers_now)
            want = {c.name for c in self.readers[n:]}
            if want != self.parked:
                if want - self.parked:
                    self.say(f"The GPU is paused by another program: {len(want)} reader{'s' if len(want) != 1 else ''} "
                             "stopped to use less memory; their calls go to the others meanwhile.")
                elif self.parked:
                    self.say("The GPU pause is over: starting the readers again.")
                self.parked = want
            await asyncio.sleep(2.0)

    async def _answers(self, c: Child) -> bool:
        """Waits until a process just started answers; False when it ends first."""
        while not self.stopping and not c.ended():
            try:
                await self.client.get(f"{c.url}/health")  # any answer will do: it says so itself when there is no data yet
            except httpx.HTTPError:
                await asyncio.sleep(0.25)
                continue
            c.up, c.since = True, time.monotonic()
            return True
        return False

    async def _look_after(self, c: Child) -> None:
        wait = 1.0
        while not self.stopping:
            if c.name in self.parked:
                if c.up:
                    c.up = False  # no new calls; those on hand finish first (30 s at most)
                    end = time.monotonic() + 30
                    while c.now > 0 and time.monotonic() < end and not self.stopping:
                        await asyncio.sleep(0.25)
                    c.ask_to_stop()
                wait = 1.0
                await asyncio.sleep(1.0)
                continue
            if c.up:
                if not c.ended():
                    await asyncio.sleep(0.5)
                    continue
                c.up = False
                if time.monotonic() - c.since > MINUTE:
                    wait = 1.0
                gone = "its calls go to the main process meanwhile" if c in self.readers else "pages wait until it is back"
                self.say(f"{_title(c)} stopped (code {c.proc.returncode}); starting it again, {gone}.")
            if c.starts:
                await asyncio.sleep(wait)
                wait = min(SLOWEST_START, wait * 2)
            if self.stopping:
                return
            try:
                c.start()
            except OSError as exc:
                self.say(f"{_title(c)} could not start: {exc}")
                c.starts += 1
                continue
            if await self._answers(c):
                self.say(f"{_title(c)} is ready.")

    async def _sample(self) -> None:
        """Asks each process now and then how it is. It also keeps an idle reader on the newest build: one left on an
        old build would hold that file open, and Windows then refuses to delete it."""
        async def ask(c: Child) -> None:
            try:
                r = await self.client.get(f"{c.url}{API}/speed/process")
                c.last = r.json()
                c.samples.append((time.monotonic(), float(c.last["cpu_s"])))
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                pass  # busy or going: the look after it says so

        while not self.stopping:
            await asyncio.gather(*(ask(c) for c in self.all if c.up))
            await asyncio.sleep(SAMPLE_S)

    async def close(self) -> None:
        self.stopping = True
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        for c in self.all:
            c.up = False
            c.ask_to_stop()
        end = time.monotonic() + STOP_S
        while time.monotonic() < end and not all(c.ended() for c in self.all):
            await asyncio.sleep(0.1)
        for c in self.all:
            if not c.ended():
                c.proc.kill()
        if self.client:
            await self.client.aclose()


def _title(c: Child) -> str:
    return "The main process" if c.name == procs.KEEPER else c.name.replace("-", " ").capitalize()


# ------------------------------------------------------------------ the door itself
class _Again(Exception):
    """No answer had begun: the call can go to the keeper instead."""


class Door:
    """The ASGI app on the usual address: picks a process for each call and passes the answer back as it comes."""

    def __init__(self, house: House) -> None:
        self.house = house
        self.wire = httpx.AsyncHTTPTransport(limits=httpx.Limits(max_connections=None, max_keepalive_connections=200,
                                                                 keepalive_expiry=60))  # shorter than the processes' own 90 s
        self._set = (0.0, True)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self._lifespan(receive, send)
        elif scope["type"] == "http":
            await self._http(scope, receive, send)
        elif scope["type"] == "websocket":  # the API has none
            await receive()
            await send({"type": "websocket.close", "code": 1000})

    async def _lifespan(self, receive, send):
        while True:
            msg = await receive()
            if msg["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif msg["type"] == "lifespan.shutdown":
                await self.house.close()
                await self.wire.aclose()
                await send({"type": "lifespan.shutdown.complete"})
                return

    # ---------------------------------------------------------------- which process
    def same_page(self) -> bool:
        at, on = self._set
        if time.monotonic() - at > 5:
            on = local.load_settings().get("api_same_page", True) is not False
            self._set = (time.monotonic(), on)
        return on

    def pick(self, scope, headers: dict[bytes, bytes]) -> Child:
        """The keeper, unless the call is on the readers' list and a reader is up. A page keeps to one reader, which
        then has its pieces in memory, unless that one is clearly busier than another."""
        method, path = scope["method"], scope["path"]
        up = [r for r in self.house.readers if r.up]
        listed = for_readers(method, path)
        if not up or not (listed or (method == "POST" and path == INSIDE)):
            return self.house.keeper
        want = headers.get(ASK_FOR, b"").decode("latin-1")
        if not listed:  # Look inside says in its address which process to look in
            want = parse_qs((scope.get("query_string") or b"").decode("latin-1")).get("process", [""])[0]
        named = next((r for r in up if r.name == want), None)
        if named or not listed or want == procs.KEEPER:
            return named or self.house.keeper
        quietest = min(up, key=lambda r: (r.now, len(r.recent)))
        page = urlsplit(headers.get(b"referer", b"").decode("latin-1")).path
        if not page or not self.same_page():
            return quietest
        key = f"{(scope.get('client') or ('',))[0]} {page} "
        usual = max(up, key=lambda r: zlib.crc32((key + r.name).encode()))
        return usual if usual.now - quietest.now < SPILL else quietest

    # ---------------------------------------------------------------- one call
    async def _http(self, scope, receive, send):
        headers = dict(scope["headers"])
        if scope["path"] == PROCESSES and scope["method"] == "GET":
            return await _json(send, 200, self.processes())
        child = self.pick(scope, headers)
        body_done = asyncio.Event()
        state = {"begun": False}

        async def body():
            more = True
            while more:
                msg = await receive()
                if msg["type"] == "http.disconnect":
                    raise ConnectionResetError
                more = msg.get("more_body", False)
                if msg.get("body"):
                    yield msg["body"]
            body_done.set()

        async def gone():  # whoever asked has left: a stream would otherwise be read for ever
            await body_done.wait()
            while (await receive())["type"] != "http.disconnect":
                pass

        async def work():
            has_body = b"content-length" in headers or b"transfer-encoding" in headers
            if not has_body:
                async for _ in body():
                    pass
            try:
                await self._pass(child, scope, body() if has_body else None, send, state)
            except _Again:
                await self._pass(self.house.keeper, scope, None, send, state)

        jobs = [asyncio.create_task(work()), asyncio.create_task(gone())]
        try:
            await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            if jobs[0].done():
                jobs[0].result()
        except (httpx.HTTPError, ConnectionResetError, _Again) as exc:
            if state["begun"]:  # half an answer: cut the connection so it is not taken for a whole one
                raise ConnectionResetError(f"{child.name} stopped in the middle of an answer") from exc
            await _json(send, 503, {"detail": "The app's main process is starting again. The page asks again by itself.",
                                    "working": True}, (b"retry-after", b"3"))
        finally:
            for j in jobs:
                j.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)

    async def _pass(self, child: Child, scope, body, send, state) -> None:
        spare = child is not self.house.keeper and scope["method"] == "GET"  # the keeper can still answer it
        if not child.up:
            raise _Again
        query = scope.get("query_string") or b""
        path = scope.get("raw_path") or scope["path"].encode()
        url = httpx.URL(child.url, raw_path=path + (b"?" + query if query else b""))
        request = httpx.Request(scope["method"], url, headers=_onwards(scope), content=body,
                                extensions={"timeout": {"connect": 5, "read": None, "write": None, "pool": None}})
        child.came()
        response = None
        try:
            try:
                response = await self.wire.handle_async_request(request)
            except httpx.HTTPError as exc:
                raise (_Again if spare else type(exc)(str(exc))) from exc
            if spare and response.status_code == 421:
                raise _Again
            state["begun"] = True
            await send({"type": "http.response.start", "status": response.status_code,
                        "headers": [(k.lower(), v) for k, v in response.headers.raw if k.lower() not in HOP]})
            async for chunk in response.stream:
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b"", "more_body": False})
        finally:
            child.now -= 1
            if response is not None:
                await response.stream.aclose()

    def processes(self) -> dict:
        return {"readers": len(self.house.readers), "same_page": self.same_page(), "door": {"pid": os.getpid(), "memory": procs.memory()},
                "processes": [c.row() for c in self.house.all]}


def _onwards(scope) -> list[tuple[bytes, bytes]]:
    """The call's headers as passed on. Whoever is really at the other end is added to X-Forwarded-For, after what
    the web app (or the caller) put there: to the processes every call comes from this PC, and public.is_local
    goes by this list to tell another computer on the network from this one."""
    out, passed = [], []
    for k, v in scope["headers"]:
        if k == b"x-forwarded-for":
            passed.append(v)
        elif k not in HOP:
            out.append((k, v))
    passed.append((scope.get("client") or ("unknown",))[0].encode("latin-1"))
    out.append((b"x-forwarded-for", b", ".join(passed)))
    return out


async def _json(send, status: int, body: dict, *headers: tuple[bytes, bytes]) -> None:
    data = json.dumps(body).encode()
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json"), (b"content-length", str(len(data)).encode()), *headers]})
    await send({"type": "http.response.body", "body": data, "more_body": False})


# ------------------------------------------------------------------ starting it all
def address() -> tuple[str, int]:
    return os.environ.get("WORLDMODEL_API_HOST", "127.0.0.1"), int(os.environ.get("WORLDMODEL_API_PORT", "8000"))


def _own_url() -> str:
    host, port = address()
    return f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}"


def ask_processes() -> list[dict]:
    """From inside the keeper: the processes behind the door, as the door sees them ([] when there is no door)."""
    url = os.environ.get("WORLDMODEL_FRONT_URL")
    if not url:
        return []
    try:
        return httpx.get(url + PROCESSES, timeout=10, trust_env=False).json()["processes"]
    except (httpx.HTTPError, ValueError, KeyError):
        return []


def warm_readers(path: str) -> None:
    """After a build the keeper asks for the slowest answers itself (warmup.py); those the readers give are asked of
    each reader too, since what it works out is kept in its own memory."""
    if not os.environ.get("WORLDMODEL_FRONT_URL") or not for_readers("GET", path.partition("?")[0]):
        return
    for p in ask_processes():
        if p["up"] and p["process"] != procs.KEEPER:
            with contextlib.suppress(httpx.HTTPError):
                httpx.get(os.environ["WORLDMODEL_FRONT_URL"] + path, timeout=120, trust_env=False,
                          headers={ASK_FOR.decode(): p["process"], "x-speed-sweep": "1", "x-prebuild": "1"})


def readers_wanted() -> int:
    """How many readers to start: the setting api_readers, or WORLDMODEL_READERS (tests, trying numbers)."""
    want = os.environ.get("WORLDMODEL_READERS") or local.load_settings().get("api_readers", 3)
    try:
        return max(0, min(16, int(want)))
    except (TypeError, ValueError):
        return 0


def _listen(host: str, port: int) -> socket.socket:
    """The usual address, taken at once (so a second copy says so straight away) but not answering yet: start.bat
    waits for an answer before it opens the web app."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    s = socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP)  # named, or asyncio leaves small writes waiting 40 ms
    if sys.platform != "win32":  # on Windows this would let two programs share the port
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind((host, port))
    except OSError:
        s.close()
        raise
    s.set_inheritable(False)
    return s


async def _run(readers: int) -> int:
    import uvicorn

    host, port = address()
    try:
        sock = _listen(host, port)
    except OSError as exc:
        print(f"The API could not take its address {host}:{port}: {exc}", file=sys.stderr)
        return 1
    house = House(readers, say=lambda text: print(text, flush=True))
    try:
        if not await house.open():
            print("The API's main process stopped before it could answer (see above).", file=sys.stderr)
            return house.keeper.proc.returncode or 1
        print(f"The API is ready on http://{host}:{port}. {readers} reader{'s' if readers != 1 else ''} starting beside it. "
              "Close this window or press Ctrl+C to stop them all.", flush=True)
        # The web app's proxy keeps connections open between requests; a server that closes them first makes the odd
        # request fail with a reset, so they stay open longer than its own. proxy_headers off: the door must see who
        # is really at the other end (_onwards).
        config = uvicorn.Config(Door(house), host=host, port=port, proxy_headers=False, server_header=False, date_header=False,
                                access_log=False, log_level="warning", lifespan="on", timeout_keep_alive=75, timeout_graceful_shutdown=3)
        await uvicorn.Server(config).serve(sockets=[sock])
        return 0
    finally:
        sock.close()
        if not house.stopping:
            await house.close()


class _Quiet(logging.Filter):
    """Leaves the front door's own questions out of the window's list of calls."""

    def filter(self, record: logging.LogRecord) -> bool:
        path = record.args[2] if isinstance(record.args, tuple) and len(record.args) > 2 else ""
        return path not in ("/health", f"{API}/speed/process")


def _log_config(name: str) -> dict:
    """uvicorn's own log settings: its start-up lines left out (they name an address of no use to anyone) and, for a
    reader, its name on each line."""
    import copy

    from uvicorn.config import LOGGING_CONFIG

    c = copy.deepcopy(LOGGING_CONFIG)
    c["loggers"]["uvicorn.error"] = {"level": "WARNING"}
    c["filters"] = {"quiet": {"()": _Quiet}}
    c["handlers"]["access"]["filters"] = ["quiet"]
    if name != procs.KEEPER:
        for f in c["formatters"].values():
            f["fmt"] = f["fmt"].replace("%(levelprefix)s", f"%(levelprefix)s {name}", 1)
    return c


def serve() -> None:
    """One process behind the door (--serve): the whole API on an inside address, ending when the door does."""
    import uvicorn

    server = uvicorn.Server(uvicorn.Config("worldmodel_api.main:app", host="127.0.0.1", port=address()[1], log_config=_log_config(procs.name()),
                                           timeout_keep_alive=90, timeout_graceful_shutdown=5))
    alive = procs.parent_alive(int(os.environ["WORLDMODEL_FRONT_PID"]))

    def watch() -> None:
        while alive(5):
            pass
        server.should_exit = True
        time.sleep(STOP_S)
        os._exit(1)

    threading.Thread(target=watch, daemon=True, name="front-door-watch").start()
    server.run()


def run() -> None:
    """`worldmodel-api`: the front door and its processes, or the one process when the readers are off."""
    n = 0 if os.environ.get("WORLDMODEL_PROCESS") else readers_wanted()
    if not n:
        import uvicorn

        host, port = address()
        uvicorn.run("worldmodel_api.main:app", host=host, port=port, timeout_keep_alive=75)
        return
    try:
        code = asyncio.run(_run(n))
    except KeyboardInterrupt:
        code = 0
    sys.exit(code)


if __name__ == "__main__":
    serve() if "--serve" in sys.argv else run()
