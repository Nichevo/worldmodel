"""What lets the app run as more than one process: saves that don't collide, word of a save reaching every
process, and a start with no background work."""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

from worldmodel_api import core, main
from worldmodel_api.warehouse import SAMPLE
from worldmodel_contract import local


def test_two_writers_of_one_file_each_have_their_own_copy(tmp_path):
    p, bad = tmp_path / "x.json", []

    def write(who: int):
        try:
            for i in range(60):
                local.save_json(p, {"who": who, "all": [i] * 500})
        except Exception as exc:  # noqa: BLE001 - what the test looks for
            bad.append(exc)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not bad and len(json.loads(p.read_text())["all"]) == 500
    assert [f.name for f in tmp_path.iterdir()] == ["x.json"]


def test_a_swap_waits_for_a_reader_on_windows(tmp_path, monkeypatch):
    tmp, p, tries, real = local.spare(tmp_path / "a.json"), tmp_path / "a.json", [], os.replace
    tmp.write_text("1")

    def replace(a, b):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError("in use")
        real(a, b)

    monkeypatch.setattr(local.os, "replace", replace)
    local.swap(tmp, p)
    assert p.read_text() == "1" and len(tries) == 3


def test_leftover_copies_go_after_a_day(tmp_path):
    old, new = tmp_path / "a.json.1.2.tmp", tmp_path / "b.json.1.2.tmp"
    old.write_text("")
    new.write_text("")
    os.utime(old, (time.time() - 2 * 86400,) * 2)
    assert local.clear_spares(tmp_path) == 1 and new.exists() and not old.exists()


def test_a_save_in_one_process_clears_what_another_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path))
    cleared = []
    monkeypatch.setattr(core, "AFTER_WRITE", [lambda: cleared.append(1)])
    here, there = core._Changes(), core._Changes()
    monkeypatch.setattr(core._Changes, "LOOK_S", 0)
    here.look()
    there.look()
    assert not cleared
    there.saved()
    assert len(cleared) == 1  # its own
    there.look()
    assert len(cleared) == 1
    here.look()
    assert len(cleared) == 2  # word from the other
    here.look()
    assert len(cleared) == 2


def test_a_process_without_background_work_answers_and_starts_nothing(tmp_path):
    """A real second process, as the readers will be."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    (tmp_path / "user").mkdir()
    code = ("import threading, uvicorn\n"
            "from worldmodel_api import main\n"
            "@main.app.get('/threads')\n"
            "def threads(): return sorted(t.name for t in threading.enumerate())\n"
            f"uvicorn.run(main.app, port={port}, log_level='error')\n")
    env = {**os.environ, "WORLDMODEL_HOME": str(tmp_path), "WORLDMODEL_WAREHOUSE": str(SAMPLE), "WORLDMODEL_BACKGROUND": "0",
           "WORLDMODEL_PROCESS": "reader-1"}
    env.pop("WORLDMODEL_USER_DIR", None)
    proc = subprocess.Popen([sys.executable, "-c", code], env=env)
    try:
        def ask(path):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=30) as r:
                return json.loads(r.read()), r.headers.get("server-timing", "")

        for _ in range(120):
            try:
                ask("/health")
                break
            except OSError:
                time.sleep(0.5)
        got, timing = ask("/api/v1/entities/NZL/profile")
        assert got and 'desc="reader-1"' in timing
        names = [n for n in ask("/threads")[0] if n != "MainThread" and not n.startswith(("AnyIO", "asyncio"))]
        assert not names, f"background threads running: {names}"
    finally:
        proc.terminate()
        proc.wait(20)


def test_background_work_is_on_unless_switched_off(monkeypatch):
    monkeypatch.delenv("WORLDMODEL_BACKGROUND", raising=False)
    assert main.background_on()
    monkeypatch.setenv("WORLDMODEL_BACKGROUND", "0")
    assert not main.background_on()
