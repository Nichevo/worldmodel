"""Looking after the data folder: backups of the files only you can replace, and the
Windows scheduled task that runs refresh.bat on its own.

Backups hold <home>/manual (the files you saved by hand), <home>/user (settings,
predictions, highlights, layouts) and the names of the keys in .env (not their values,
unless the backup_keys setting is on), zipped into one file in the backup folder (by
default worldmodel-backups beside the worldmodel folder). Backup zips are not encrypted,
so keys stay out of them unless asked for.
Downloads, vintages and warehouse builds are left out: a refresh makes them again.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from worldmodel_contract import local

PREFIX = "worldmodel-backup-"
TASK = "worldmodel refresh"
DAYS = {"mon": "MON", "tue": "TUE", "wed": "WED", "thu": "THU", "fri": "FRI", "sat": "SAT", "sun": "SUN"}


def repo_dir() -> Path:
    """The worldmodel folder (where the .bat files and .env are)."""
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "refresh.bat").exists() or (p / ".env").exists():
            return p
    return Path.cwd()


def env_file() -> Path:
    for d in (Path.cwd(), *Path.cwd().parents):
        if (d / ".env").is_file():
            return d / ".env"
    return repo_dir() / ".env"


def key_names(text: str) -> str:
    """The .env with every value taken out: which keys were set, to type in again after a restore."""
    out = ["# The keys this copy had (values left out of backups; Settings > Keys takes them again)."]
    for line in text.splitlines():
        m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)", line)
        if m:
            out.append(f"{m.group(1)}=" if m.group(2).strip() else f"# {m.group(1)} was blank")
    return "\n".join(out) + "\n"


def backup_dir(settings: dict | None = None, root: Path | None = None) -> Path:
    s = settings or local.load_settings(root)
    if s.get("backup_folder"):
        return Path(str(s["backup_folder"])).expanduser()
    home = (root or local.home()).resolve()
    return home.parent.parent / "worldmodel-backups"


def backups(settings: dict | None = None, root: Path | None = None) -> list[dict]:
    d = backup_dir(settings, root)
    if not d.is_dir():
        return []
    out = [{"name": f.name, "bytes": f.stat().st_size, "kind": "changes" if f.stem.endswith(CHANGES) else "full",
            "at": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="minutes")}
           for f in d.glob(f"{PREFIX}*.zip")]
    return sorted(out, key=lambda r: _order(r["name"]), reverse=True)


def _order(name: str) -> tuple[str, bool]:
    """Backups by time; a change backup after the full one of the same minute."""
    stem = name.removesuffix(".zip")
    return stem.removesuffix(CHANGES), stem.endswith(CHANGES)


CHANGES = "-changes"   # a backup holding only the files that changed since the one before it
LISTING = "_files.json"  # in each backup: every file the folders held then, with its size and time


def _walk(root: Path, user: Path, big: int, skipped: list[str]) -> dict[str, tuple[Path, list[int]]]:
    """Every file to back up: name in the zip -> (path, [size, modified time])."""
    out: dict[str, tuple[Path, list[int]]] = {}
    for base, name in ((root / "manual", "manual"), (user, "user")):
        if not base.is_dir():
            continue
        for dirpath, _, files in os.walk(base):
            for f in files:
                p = Path(dirpath) / f
                try:
                    st = p.stat()
                except OSError:
                    continue
                if big and st.st_size > big:
                    skipped.append(f"{p.relative_to(base.parent)} ({st.st_size / 1024 ** 2:.0f} MB)")
                    continue
                out[f"{name}/{p.relative_to(base).as_posix()}"] = (p, [st.st_size, int(st.st_mtime)])
    return out


def _listing(zip_path: Path) -> dict | None:
    try:
        with zipfile.ZipFile(zip_path) as z:
            return json.loads(z.read(LISTING))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None


def _chains(d: Path) -> list[list[Path]]:
    """The backups oldest first, each full one with the change backups that follow it."""
    chains: list[list[Path]] = []
    for f in sorted(d.glob(f"{PREFIX}*.zip"), key=lambda f: _order(f.name)):
        if f.stem.endswith(CHANGES) and chains:
            chains[-1].append(f)
        else:
            chains.append([f])
    return chains


def backup(root: Path | None = None, settings: dict | None = None, to: Path | None = None, say=print,
           changes: bool = False) -> Path:
    """Zip the manual folder, the user folder and .env (key names only, unless the backup_keys
    setting is on) into one file. changes: only the files new or changed since the last backup,
    unless the last full backup is older than backup_full_days (then a full one). Keeps the newest
    `backup_keep` full backups, each with its change backups, and removes older ones (only files
    named worldmodel-backup-*.zip)."""
    root = root or local.home()
    s = settings or local.load_settings(root)
    d = Path(to).expanduser() if to else backup_dir(s, root)
    d.mkdir(parents=True, exist_ok=True)
    big = int(float(s.get("backup_big_mb", 200)) * 1024 ** 2)
    user = Path(os.environ["WORLDMODEL_USER_DIR"]) if os.environ.get("WORLDMODEL_USER_DIR") else root / "user"
    skipped: list[str] = []
    files = _walk(root, user, big, skipped)
    before = None
    chains = _chains(d)
    if changes and chains:
        full = chains[-1][0]
        age = datetime.now() - datetime.fromtimestamp(full.stat().st_mtime)
        if age.days < int(s.get("backup_full_days", 7)) and _listing(full) is not None:
            before = _listing(chains[-1][-1])
    # Named by the minute; when backups were made earlier this minute, by the second (then finer), so this one
    # always sorts after every backup already there and a new full one never picks up older change backups.
    now, tail = datetime.now(), CHANGES if before is not None else ""
    last = max((_order(f.name) for f in d.glob(f"{PREFIX}*.zip")), default=None)
    for fmt in ("%Y-%m-%d-%H%M", "%Y-%m-%d-%H%M%S", "%Y-%m-%d-%H%M%S%f"):
        target = d / f"{PREFIX}{now.strftime(fmt)}{tail}.zip"
        if not target.exists() and (last is None or _order(target.name) > last):
            break
    n = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for arc, (p, sig) in files.items():
            if before is not None and before.get(arc) == sig:
                continue
            try:
                z.write(p, arc)
            except OSError:
                continue
            n += 1
        z.writestr(LISTING, json.dumps({k: v[1] for k, v in files.items()}))
        env = env_file()
        if env.is_file():
            if s.get("backup_keys"):
                z.write(env, ".env")
            else:
                z.writestr(".env.names", key_names(env.read_text(encoding="utf-8", errors="replace")))
            n += 1
    what = f"{n} changed files" if before is not None else f"{n} files"
    say(f"Backed up {what} to {target} ({target.stat().st_size / 1024 ** 2:.1f} MB).")
    if skipped:
        say(f"Left out {len(skipped)} files over {big // 1024 ** 2} MB (the site can give them again): "
            + ", ".join(skipped[:5]) + (" ..." if len(skipped) > 5 else ""))
    keep = int(s.get("backup_keep", 10))
    old = [f for chain in _chains(d)[:-keep] for f in chain] if keep else []
    for f in old:
        try:
            f.unlink()
            say(f"Removed an old backup: {f.name}")
        except OSError:
            pass
    return target


def restore(name: str, to: Path, settings: dict | None = None, root: Path | None = None) -> int:
    """Put the files as they were at backup `name` into the folder `to` (never over the live folders):
    its full backup, then each change backup up to it, then files gone by then taken out. Returns files written."""
    d = backup_dir(settings, root)
    for chain in _chains(d):
        names = [f.name for f in chain]
        if name in names:
            upto = chain[:names.index(name) + 1]
            break
    else:
        raise FileNotFoundError(f"no backup named {name} in {d}")
    to.mkdir(parents=True, exist_ok=True)
    for f in upto:
        with zipfile.ZipFile(f) as z:
            for info in z.infolist():
                if info.filename == LISTING or info.is_dir():
                    continue
                dest = (to / info.filename).resolve()
                if not dest.is_relative_to(to.resolve()):
                    continue  # a name that would leave the folder
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(info))
    final = _listing(upto[-1])
    if final is not None:
        for p in to.rglob("*"):
            rel = p.relative_to(to).as_posix()
            if p.is_file() and rel.split("/")[0] in ("manual", "user") and rel not in final:
                p.unlink()
    return sum(1 for p in to.rglob("*") if p.is_file())


def backed_up_today(settings: dict | None = None, root: Path | None = None) -> bool:
    today = datetime.now().strftime("%Y-%m-%d")
    return any(b["name"].startswith(f"{PREFIX}{today}") for b in backups(settings, root))


# ----------------------------------------------------------------------------- the scheduled refresh
def task_xml(bat: Path, how_often: str = "daily", day: str = "sun", at: str = "03:00", wake: bool = False,
             start_day: str | None = None, hourly: bool = False, hidden: bool = True) -> str:
    """The Windows task: runs `refresh.bat --nightly` while you are signed in; a run missed while the PC
    was off or asleep starts when it is next on (StartWhenAvailable); wake: Windows wakes a sleeping PC for it.
    hourly (timetables on): it wakes every hour and runs `refresh.bat --due --nightly`, which fetches only the
    timetables whose time has come; hidden: through conhost --headless, so no window opens each hour."""
    from xml.sax.saxutils import escape

    start = f"{start_day or datetime.now().strftime('%Y-%m-%d')}T{at}:00"
    command, args = str(bat), "--nightly"
    if hourly:
        start = f"{start_day or datetime.now().strftime('%Y-%m-%d')}T00:05:00"
        when = ("<Repetition><Interval>PT1H</Interval><Duration>P1D</Duration><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>"
                "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>")
        args = "--due --nightly"
        if hidden:
            command, args = "conhost.exe", f'--headless "{bat}" --due --nightly'
    elif how_often == "daily":
        when = "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>"
    else:
        names = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday",
                 "sat": "Saturday", "sun": "Sunday"}
        when = (f"<ScheduleByWeek><WeeksInterval>1</WeeksInterval><DaysOfWeek><{names.get(day, 'Sunday')} />"
                "</DaysOfWeek></ScheduleByWeek>")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Fetches the world model's data and builds it again (Settings &gt; Looking after the data).</Description></RegistrationInfo>
  <Triggers><CalendarTrigger><StartBoundary>{start}</StartBoundary><Enabled>true</Enabled>{when}</CalendarTrigger></Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <WakeToRun>{"true" if wake else "false"}</WakeToRun>
    <ExecutionTimeLimit>PT6H</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(command)}</Command><Arguments>{escape(args)}</Arguments>
    <WorkingDirectory>{escape(str(bat.parent))}</WorkingDirectory></Exec></Actions>
</Task>
"""


def schedule(on: bool, how_often: str = "daily", day: str = "sun", at: str = "03:00", wake: bool = False,
             hourly: bool = False, hidden: bool = True) -> dict:
    """Make (or remove) the Windows scheduled task that runs refresh.bat. Returns {ok, message}."""
    if sys.platform != "win32":
        return {"ok": False, "message": "A scheduled refresh can only be set up on Windows; on this computer use cron or similar."}
    bat = repo_dir() / "refresh.bat"
    xml = None
    if on:
        if not bat.exists():
            return {"ok": False, "message": f"refresh.bat not found in {bat.parent}."}
        import tempfile

        fd, name = tempfile.mkstemp(suffix=".xml")
        os.close(fd)
        xml = Path(name)
        xml.write_text(task_xml(bat, how_often, day, at, wake, hourly=hourly, hidden=hidden), encoding="utf-16")
        args = ["schtasks", "/Create", "/F", "/TN", TASK, "/XML", str(xml)]
    else:
        args = ["schtasks", "/Delete", "/F", "/TN", TASK]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "message": f"Windows did not take the task: {exc}"}
    finally:
        if xml:
            xml.unlink(missing_ok=True)
    out = (p.stdout or p.stderr or "").strip()
    if p.returncode != 0 and not (not on and "cannot find" in out.lower()):
        return {"ok": False, "message": f"Windows did not take the task: {out}"}
    when = "every night" if how_often == "daily" else f"every {day.title()}"
    if hourly:
        return {"ok": True, "message": f"The task wakes every hour and fetches only what the timetables say is due; the main refresh "
                                       f"still runs {when} at {at}." + (" Windows wakes the PC for it." if wake else "")} if on else \
            {"ok": True, "message": "The scheduled refresh is off."}
    woke = " Windows wakes the PC for it." if wake else " If the PC is off or asleep then, it runs when the PC is next on."
    return {"ok": True, "message": f"refresh.bat runs {when} at {at} while you are signed in to Windows.{woke}" if on
            else "The scheduled refresh is off."}


def schedule_from(settings: dict) -> dict:
    """The task as the settings have it (update.bat makes it again with the current layout)."""
    return schedule(bool(settings.get("schedule_on")), settings.get("schedule_often", "daily"), settings.get("schedule_day", "sun"),
                    settings.get("schedule_time", "03:00"), bool(settings.get("schedule_wake")),
                    hourly=bool(settings.get("timetables_on", True)), hidden=bool(settings.get("timetables_hidden", True)))


def schedule_state() -> dict:
    """Whether Windows has the task, and when it runs next."""
    if sys.platform != "win32":
        return {"available": False, "exists": False}
    try:
        p = subprocess.run(["schtasks", "/Query", "/TN", TASK, "/FO", "LIST"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return {"available": True, "exists": False}
    if p.returncode != 0:
        return {"available": True, "exists": False}
    info = {}
    for line in p.stdout.splitlines():
        k, _, v = line.partition(":")
        info[k.strip()] = v.strip()
    return {"available": True, "exists": True, "next_run": info.get("Next Run Time"), "status": info.get("Status")}
