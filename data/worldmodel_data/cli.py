"""worldmodel-data: the command line for the data side.

    worldmodel-data fetch un_wpp            download a source and store a new vintage
    worldmodel-data fetch imf_weo --from DIR   ... or load files you downloaded yourself
    worldmodel-data build                   build, validate and swap in a new warehouse
    worldmodel-data refresh                 fetch every active source, then build
    worldmodel-data upgrade                 rebuild from stored data if the live build is an older format
    worldmodel-data status                  vintages, live build, last report, disk use
    worldmodel-data free-space              delete old raw downloads (keeps 2 per source)
    worldmodel-data validate                check the catalogues and re-run gates on the live build
    worldmodel-data keys                    which API keys are set (values never printed)
    worldmodel-data export NAME             write a named stream to CSV, Parquet or JSON
    worldmodel-data publish PATH            copy the live build somewhere (e.g. the app's sample)
"""

from __future__ import annotations

import concurrent.futures as cf
import functools
import json
import logging
import os
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

import duckdb
import typer

from worldmodel_contract import catalogue, local
from worldmodel_contract.queries import series_sql, stream_query
from worldmodel_data import build as build_mod
from worldmodel_data import gates, manual, memwatch, methods, monitor
from worldmodel_data.config import load_env, paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.base import ConnectorWaiting
from worldmodel_data.vintage_store import VintageStore, now_utc

log = logging.getLogger(__name__)

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Worldmodel data pipeline.")


def watched(kind: str):
    """Record the memory this command uses, per stage (worldmodel_data.memwatch; Data status > Refreshes).
    A command run by another (refresh builds, inbox loads) is part of the outer one's record."""
    def wrap(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            how = kind
            if kind == "refresh":
                how = ("refresh --due" if kwargs.get("due") and not kwargs.get("only")
                       else "refresh --only" if kwargs.get("only") else "refresh")
            with memwatch.watching(paths().home, how, sys.argv[1:]):
                return fn(*args, **kwargs)
        return run
    return wrap


@app.callback()
def main(
    home: Optional[Path] = typer.Option(None, "--home", envvar="WORLDMODEL_HOME",
                                        help="Data folder (default ./var)."),
    env_file: Optional[Path] = typer.Option(None, "--env-file", help="Path to .env (default: search upwards)."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    load_env(env_file)
    if home:
        os.environ["WORLDMODEL_HOME"] = str(home)
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, format="%(levelname)s %(message)s")
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _say_held(source_id: str, manifest, entry: dict | None = None) -> None:
    """Say so when a download was held back (layout.py): the app goes on with the copy it had."""
    if not manifest.held:
        return
    why = (manifest.held.get("why") or ["its layout changed"])[0]
    if entry is not None:
        entry["held"] = True
        entry["note"] = f"held back: {why}"
    typer.echo(f"{source_id}: HELD BACK, the old data stays in use ({why}). See To do in the app.")


@app.command()
def fetch(
    source: str = typer.Argument(..., help=f"One of: {', '.join(CONNECTORS)}"),
    from_path: Optional[Path] = typer.Option(None, "--from", help="Use local files instead of downloading."),
    release: Optional[str] = typer.Option(None, help="Release label, e.g. 2024 (WPP) or 2025-10 (WEO)."),
):
    """Fetch one source and store it as a new vintage."""
    if source not in CONNECTORS:
        raise typer.BadParameter(f"unknown source {source}; choose from {', '.join(CONNECTORS)}")
    if from_path is None and CONNECTORS[source].manual and manual.files(manual.folder(paths(), source)):
        from_path = manual.folder(paths(), source)
    manifest, is_new = CONNECTORS[source]().ingest(VintageStore(paths()), from_path, release)
    word = "stored new vintage" if is_new else "unchanged, already have vintage"
    counts = [f"{manifest.row_count:,} rows"] + [f"{n:,} {what}" for n, what in
                                                 ((manifest.text_count, "texts"), (manifest.event_count, "events"),
                                                  (manifest.history_count, "history rows")) if n]
    typer.echo(f"{source}: {word} {manifest.vintage} ({', '.join(counts)})")
    _say_held(source, manifest)


@app.command()
@watched("load")
def load(
    source: Optional[str] = typer.Argument(None, help="A source; leave out to load every folder in the manual downloads folder."),
    file: Optional[Path] = typer.Argument(None, help="A file or folder from elsewhere; it is copied into the source's folder."),
    build_after: bool = typer.Option(False, "--build", help="Build afterwards (as the app's Load button does)."),
    only: Optional[str] = typer.Option(None, "--only", help="Comma-separated sources: load just these folders "
                                                             "(the app's Load what arrived)."),
):
    """Load files you downloaded yourself, from the manual downloads folder (<home>/manual/<source>/).
    Does not build; load.bat builds afterwards."""
    p = paths()
    manual.prepare(p, CONNECTORS)
    store = VintageStore(p)
    if source is not None and source not in CONNECTORS:
        raise typer.BadParameter(f"unknown source {source}; choose from {', '.join(CONNECTORS)}")
    if source and file:
        file = file.expanduser()
        if not file.exists():
            raise typer.BadParameter(f"{file} does not exist")
        if file.is_file():
            kept = manual.keep_copy(p, source, file, CONNECTORS[source].keeps_files)
            typer.echo(f"Copied to {kept}")
        record = {"kind": "load", "started_at": now_utc().isoformat(), "status": "ok", "sources": []}
        manifest, is_new = CONNECTORS[source]().ingest(store, file)
        typer.echo(f"{source}: {'stored new vintage' if is_new else 'unchanged, already have'} {manifest.vintage}")
        _say_held(source, manifest)
        record["sources"].append({"source_id": source, "status": "new" if is_new else "unchanged",
                                  "vintage": manifest.vintage, "note": "loaded by hand"})
        _log(p, record)
        return
    if not source and not only:
        _file_inbox(p)
    sources = [source] if source else sorted(d.name for d in manual.root(p).iterdir() if d.is_dir() and d.name in CONNECTORS)
    if only and not source:
        wanted = {x.strip() for x in only.split(",") if x.strip()}
        sources = [s_id for s_id in sources if s_id in wanted]
    loaded, failed = 0, []
    # Logged so that a source the refresh could not download, and you then loaded by hand,
    # no longer shows as an open problem.
    record = {"kind": "load", "started_at": now_utc().isoformat(), "status": "ok", "sources": []}
    for s_id in sources:
        d = manual.folder(p, s_id)
        for line in manual.set_aside(p, s_id) + manual.unbundle(p, s_id):
            typer.echo(line)
        if not manual.files(d):
            if source:
                typer.echo(f"Nothing to load: save the file in {d} first (see the note there on where to get it).", err=True)
                raise typer.Exit(1)
            continue
        try:
            manifest, is_new = CONNECTORS[s_id]().ingest(store, d)
        except Exception as exc:  # one bad file should not stop the other folders
            typer.echo(f"{s_id}: FAILED {exc}", err=True)
            failed.append(s_id)
            continue
        loaded += 1
        typer.echo(f"{s_id}: {'stored new vintage' if is_new else 'unchanged'} {manifest.vintage}")
        _say_held(s_id, manifest)
        record["sources"].append({"source_id": s_id, "status": "new" if is_new else "unchanged",
                                  "vintage": manifest.vintage, "note": "loaded by hand"})
    if record["sources"]:
        _log(p, record)
    if not loaded and not failed:
        typer.echo(f"No files found in {manual.root(p)}. Save each file in its source's folder there.")
    if build_after is True and loaded:
        build(allow_shrink=False, force=False)
    if failed:
        raise typer.Exit(1)


@app.command()
@watched("build")
def build(allow_shrink: bool = typer.Option(False, help="Do not fail when a series loses rows."),
          force: bool = typer.Option(False, "--force", help="Build even when nothing has changed since the live build.")):
    """Build a new warehouse, run the validation gates and swap it in if they pass. Skipped when
    the live warehouse was built from exactly the same data and code (unless --force)."""
    _build_and_log(allow_shrink, {"kind": "build", "started_at": now_utc().isoformat(), "sources": []}, force=force)


def _close_crash(fh, crash: Path) -> None:
    """The build ended normally: stop listening for crashes and remove the empty file."""
    import faulthandler

    faulthandler.disable()
    fh.close()
    try:
        crash.unlink()
    except OSError:
        pass


def _build_and_log(allow_shrink: bool, record: dict, force: bool = True) -> None:
    """Build, then append the refresh log record: checks, rows changed per source, disk use.
    Unless forced, and with "Reuse unchanged build steps" on in Settings, no build is made when
    the live one was built from exactly the same downloads and code: it would be the same."""
    p = paths()
    previous = p.current_build()
    reuse = bool(local.load_settings(p.home).get("build_reuse", True))
    same = None if force or not reuse else build_mod.unchanged_since(p)
    if same:
        typer.echo(f"Nothing new since build {same}: the warehouse is left as it is (no rebuild needed).")
        _log(p, {**record, "status": "ok", "build_id": same, "build_skipped": True,
                 "note": "nothing new since the live build; not rebuilt"})
        memwatch.begin("after: catching up on the live build")
        _catch_up(p, previous)
        return
    # If the build stops without a report (a crash inside a library, or an error no check catches),
    # say where it stopped in a file beside the reports, so it can be read after the window closes.
    p.reports.mkdir(parents=True, exist_ok=True)
    crash = p.reports / f"{now_utc().strftime('%Y%m%dT%H%M%SZ')}-stopped.txt"
    fh = crash.open("w", encoding="utf-8")
    import faulthandler
    import traceback

    faulthandler.enable(fh, all_threads=False)
    try:
        result = build_mod.build(p, allow_shrink=allow_shrink, reuse=reuse)
    except build_mod.BuildFailed as exc:
        _close_crash(fh, crash)
        typer.echo(f"BUILD FAILED: {exc}", err=True)
        for f in exc.failures:  # a short summary; the report has the rest
            typer.echo(f"  FAILED {f['check_id']}: {f['detail']}", err=True)
            shown = [e for e in f["examples"] if e and e != "First rows:"][:6]
            for e in shown:
                typer.echo(f"    {e}", err=True)
        _log(p, {**record, "status": "failed", "error": str(exc).splitlines()[0],
                 "build_id": exc.report.stem if exc.report else None, "failures": exc.failures})
        _echo_problems(p)
        raise typer.Exit(1)
    except KeyboardInterrupt:  # Ctrl+C: nothing went wrong, so leave no empty "-stopped" file behind
        _close_crash(fh, crash)
        raise
    except Exception as exc:  # noqa: BLE001 - say what stopped it, keep the details in the file
        faulthandler.disable()
        fh.write("The build stopped with this error:\n\n" + traceback.format_exc())
        fh.close()
        typer.echo(f"BUILD STOPPED: {type(exc).__name__}: {exc}", err=True)
        typer.echo(f"  The live warehouse is unchanged. Details: {crash}", err=True)
        _log(p, {**record, "status": "failed", "error": f"{type(exc).__name__}: {exc}"[:500], "build_id": None})
        raise typer.Exit(1)
    _close_crash(fh, crash)
    counts = {s: sum(c.status == s for c in result.checks) for s in ("pass", "warn", "fail", "skip")}
    changes = monitor.diff_builds(result.path, previous)
    by_source = {s["source_id"]: s for s in record["sources"]}
    for source_id, ch in changes.items():
        by_source.setdefault(source_id, {"source_id": source_id}).update(ch)
    storage = monitor.storage_lines(p)
    with result.report.open("a", encoding="utf-8") as fh:
        fh.write("\n## Storage\n\n" + "\n".join(f"- {line}" for line in storage) + "\n")
    # Series that shrank but went live anyway: To do and Data status list them as warnings.
    shrank = [{"check_id": c.check_id, "detail": c.detail} for c in result.checks
              if c.kind == "shrinkage" and c.status == "warn" and c.check_id.count(":") >= 2]
    _log(p, {**record, "status": "ok", "build_id": result.build_id, "checks": counts,
             "sources": list(by_source.values()), **({"shrank": shrank} if shrank else {})})
    typer.echo(f"build {result.build_id} is live: {counts['pass']} checks passed, {counts['warn']} warnings, "
               f"{counts['skip']} skipped. Report: {result.report}")
    for c in shrank[:8]:
        typer.echo(f"  went live with fewer rows: {c['check_id'].split(':', 1)[1]}: {c['detail']}")
    for line in storage:
        typer.echo(line)
    memwatch.begin("after: grades")
    _quality_after(p, result.path, result.build_id, record)
    memwatch.begin("after: gone-quiet check")
    _quiet_after(p, result.path, result.build_id)
    memwatch.begin("after: relationship scan")
    _scan_after(p, result.path, result.build_id)
    memwatch.begin("after: Discover finds")
    _discover_after(p, result.path, result.build_id)
    memwatch.begin("after: finishing")


def _quality_after(p, warehouse: Path, build_id: str, record: dict | None = None) -> None:
    """Grade every indicator on the new build, keep the grades, and say what changed since the
    last build. Never fails the refresh: the app works the grades out itself when they are missing."""
    import duckdb

    from worldmodel_contract import quality

    try:
        con = duckdb.connect(str(warehouse), read_only=True)
        try:
            now = quality.compute(con)
        finally:
            con.close()
        quality.save(p.home, build_id, now)
        before = quality.previous(p.home, build_id)
        if not before:
            return
        ch = quality.changes(before[1], now, set(quality.stars()))
        parts = [f"{len(ch[k])} {label}" for k, label in (("lost", "lost a grade"), ("gained", "gained a grade"),
                                                          ("stale", "went out of date"), ("flagged", "newly flagged by the checks"))
                 if ch[k]]
        if parts:
            typer.echo("Indicator quality since the last build: " + ", ".join(parts) + " (Data status > Quality).")
        for c in ch["starred_fell"]:
            typer.echo(f"  A starred indicator fell from {c['from']} to {c['to']}: {c['indicator_id']}")
    except Exception as exc:  # noqa: BLE001 - grades are a nicety; never fail a refresh over them
        typer.echo(f"Indicator grades not worked out ({exc}); the app works them out when asked.")


def _quiet_after(p, warehouse: Path, build_id: str) -> None:
    """Look for figures that stopped being updated though their download works (contract source_changes.py),
    unless switched off. Never fails the refresh."""
    import duckdb

    from worldmodel_contract import source_changes as sc

    settings = local.load_settings(p.home)
    if not settings.get("quiet_check", True):
        return
    try:
        by_hand = {k for k, c in CONNECTORS.items() if c.manual or getattr(c, "frozen", False)}
        off = {x for x in str(settings.get("sources_off") or "").split(",") if x}
        con = duckdb.connect(str(warehouse), read_only=True)
        try:
            items = sc.compute(con, by_hand=by_hand, off=off)
        finally:
            con.close()
        sc.save_quiet(items, build_id, p.home)
        open_now = [i for i in sc.quiet(p.home)["items"] if i["kind"] != "straggler" and not i["ended"]]
        fresh = [i for i in open_now if i["new"]]
        if open_now:
            typer.echo(f"Gone quiet: {len({i['source_id'] for i in open_now})} sources have figures that stopped being updated"
                       + (f", new: {', '.join(sorted({i['source_id'] for i in fresh}))}" if fresh else "")
                       + " (Data status > Every source > Gone quiet).")
    except Exception as exc:  # noqa: BLE001 - a check on the side; never fail a refresh over it
        typer.echo(f"Could not look for figures that went quiet ({exc}).")


def _scan_after(p, warehouse: Path, build_id: str) -> None:
    """The relationship scan on the new build, unless switched off in Settings. A
    failed scan never fails the refresh: the app keeps showing the last scan."""
    from worldmodel_data import relations

    settings = local.load_settings(p.home)
    if not settings.get("relations_scan", True):
        return
    typer.echo("Looking for relationships between figures (switch off in Settings: Relationship scan)...")
    try:
        relations.scan(warehouse, p.home, build_id, settings, log_line=typer.echo)
    except Exception as exc:  # noqa: BLE001
        typer.echo(f"Relationship scan failed: {exc}. The Relationships page keeps the last scan.", err=True)


def _discover_after(p, warehouse: Path, build_id: str) -> None:
    """Look for interesting finds on the new build for the Discover page, unless switched off.
    Never fails the refresh: the page works them out itself when they are missing."""
    import duckdb

    from worldmodel_contract import discover

    settings = local.load_settings(p.home)
    if not settings.get("discover_on", True):
        return
    try:
        con = duckdb.connect(str(warehouse), read_only=True)
        try:
            finds = discover.compute(con, p.home, settings)
        finally:
            con.close()
        discover.save(p.home, build_id, finds)
        typer.echo(f"Discover: {len(finds)} finds on this build (the Discover page).")
    except Exception as exc:  # noqa: BLE001 - finds are a nicety; never fail a refresh over them
        typer.echo(f"Discover finds not worked out ({exc}); the page works them out when opened.")


def _echo_problems(p) -> None:
    """Say which problems are open and how often each has happened (also on the Data status page)."""
    try:
        runs = local.read_refresh_log(p.home)
        latest = (runs[-1].get("started_at") or "") if runs else ""
        # Warnings (a source went live with fewer rows) are said once, by the run that saw them;
        # after that they stay on To do and Data status for a while without being repeated here.
        found = [x for x in local.problems(p.home) if x["open"]
                 and (x.get("kind") != "warning" or x.get("last_seen") == latest)]
    except Exception:  # noqa: BLE001 - a summary must never hide the failure itself
        return
    if not found:
        return
    typer.echo("\nProblems now open (also listed on the app's Data status page):", err=True)
    for x in found:
        again = f"{x['times']} times since {x['first_seen'][:10]}" if x["times"] > 1 else "first time"
        typer.echo(f"  - {x['title']}: {x['summary']} ({again})", err=True)


def _log(p, record: dict) -> None:
    record["finished_at"] = now_utc().isoformat()
    record["disk"] = local.disk_usage(p.home, max_age=120)
    mem = memwatch.summary()  # so far; the run's file (var/reports/memory) has the rest
    if mem:
        record["memory"] = mem
    try:
        monitor.append(p, record)
    except OSError as exc:  # the log is a nice-to-have; never fail a refresh over it
        typer.echo(f"could not write the refresh log: {exc}", err=True)


LARGE_DOWNLOAD = 50 * 1024 ** 2  # skipped once the data folder is at its limit
LANES = 4  # slow sites fetched beside the main list at once (each site still one request at a time)


@app.command()
@watched("refresh")
def refresh(allow_shrink: bool = typer.Option(False),
            only: Optional[str] = typer.Option(None, "--only", help="Comma-separated sources: fetch just these (even if not due), then build."),
            nightly: bool = typer.Option(False, "--nightly", help="As the scheduled task runs it: noted for the Briefing's morning note, then a backup."),
            due: bool = typer.Option(False, "--due", help="As the hourly task runs it: only the timetables whose time has come "
                                                          "(Settings > Looking after the data > Timetables), then zones and fields that are due.")):
    """Fetch every active source, then build. Logs what each source brought in."""
    p = paths()
    store = VintageStore(p)
    picked = [x.strip() for x in only.split(",") if x.strip()] if only else None
    bad = [x for x in picked or [] if x not in CONNECTORS]
    if bad:
        raise typer.BadParameter(f"unknown source {', '.join(bad)}")
    plan = None
    if due and not picked:
        if _refresh_running(p):
            typer.echo("Another refresh is running; the timetables wait for the next hour.")
            return
        plan = _due_plan(p, store)
        typer.echo(plan["words"])
        if not plan["sources"]:
            memwatch.begin("after: zones and fields")
            _due_extras(p, plan)
            return
        picked = plan["sources"]
        nightly = nightly and "everything" in plan["groups"]
    record = {"kind": "refresh", "started_at": now_utc().isoformat(), "sources": []}
    if picked and plan is None:
        record["only"] = picked
    if plan is not None:
        record["timetables"] = plan["groups"]
    if nightly or (plan is not None and "everything" in plan["groups"]):
        record["scheduled"] = True  # the Briefing's note on last night's refresh reads this run
    if plan is None:
        try:
            _source_groups(p, store)
        except Exception:  # noqa: BLE001 - only the Timetables table reads it
            pass
    manual.prepare(p, CONNECTORS)
    _file_inbox(p)
    full = local.storage(p.home, freeable=False)["limits"][0]["level"] == "full"
    if full:
        typer.echo("The data folder is at its size limit: sources with large downloads are skipped this time. "
                   "Free up space on the Data status page or raise the limit in Settings.")
    for name in _restage_stale(store):
        typer.echo(f"{name}: staged again with the fixed loader")
    failed = []
    settings = local.load_settings(p.home)
    ways = methods.Methods(p, CONNECTORS)
    off = set(filter(None, str(settings.get("sources_off") or "").split(",")))
    todo = [(k, c) for k, c in CONNECTORS.items() if not picked or k in picked]
    progress = monitor.Progress(p, [k for k, _ in todo])
    ways_lock = threading.Lock()

    def _fetch(source_id: str, cls, entry: dict, folder: Path) -> None:
        """Fetch one source from its site (or the file saved by hand when the site refuses) and note how it went."""
        conn = cls()
        conn.note = lambda text: progress.note(source_id, text)
        t0 = time.monotonic()
        try:
            manifest, is_new = conn.ingest(store)
        except ConnectorWaiting as exc:  # a busy site, but still getting somewhere: not a Problem
            entry.update(status="waiting", note=str(exc), seconds=round(time.monotonic() - t0, 1), settled=True,
                         download_bytes=conn.downloaded_bytes)
            typer.echo(f"{source_id}: waiting ({exc})")
            return
        except Exception as exc:  # one source failing should not stop the others
            with ways_lock:
                switched = ways.outcome(source_id, False, str(exc))
            if switched:
                entry["method_note"] = switched
                typer.echo(f"{source_id}: {switched} ({ways.entry(source_id).get('why')})")
            if manual.files(folder):  # the site blocked us: use the file saved by hand
                try:
                    manifest, is_new = cls().ingest(store, folder)
                    entry.update(status="new" if is_new else "unchanged", vintage=manifest.vintage,
                                 note=f"download failed ({str(exc)[:200]}); loaded from the manual downloads folder",
                                 seconds=round(time.monotonic() - t0, 1), vintage_rows=manifest.row_count)
                    typer.echo(f"{source_id}: download failed; {'new vintage' if is_new else 'unchanged'} {manifest.vintage} "
                               f"from {folder}")
                    _say_held(source_id, manifest, entry)
                    return
                except Exception as exc2:
                    exc = RuntimeError(f"{exc}; the file in {folder} did not load either: {exc2}")
            hint = (f" Save the file in {folder} and run .\\load.bat {source_id}." if folder.is_dir() else "")
            entry.update(status="error", error=str(exc) + hint, seconds=round(time.monotonic() - t0, 1),
                         download_bytes=conn.downloaded_bytes)
            typer.echo(f"{source_id}: FAILED {exc}{hint}", err=True)
            failed.append(source_id)
            return
        with ways_lock:
            switched = ways.outcome(source_id, True)
        if switched:
            entry["method_note"] = switched
        entry.update(status="new" if is_new else "unchanged", vintage=manifest.vintage,
                     seconds=round(time.monotonic() - t0, 1), download_bytes=conn.downloaded_bytes,
                     vintage_rows=manifest.row_count)
        typer.echo(f"{source_id}: {'new vintage' if is_new else 'unchanged'} {manifest.vintage}")
        _say_held(source_id, manifest, entry)

    def _fetch_guarded(source_id: str, cls, entry: dict, folder: Path) -> None:
        try:
            _fetch(source_id, cls, entry, folder)
        except Exception as exc:  # noqa: BLE001 - a fault outside the source's own fetch: noted, the refresh goes on
            entry.update(status="error", error=f"{type(exc).__name__}: {exc}")
            typer.echo(f"{source_id}: FAILED {exc}", err=True)
            failed.append(source_id)

    # Sites that are slow only because the refresh waits politely between requests, each a site no other
    # source asks, are fetched one after another in a second lane while the rest go on (setting refresh_alongside).
    lane = cf.ThreadPoolExecutor(max_workers=LANES, thread_name_prefix="alongside") \
        if settings.get("refresh_alongside", True) and (not picked or plan is not None) else None
    forced = set(plan["forced"]) if plan is not None else set()
    by_hand = bool(picked) and plan is None  # --only: fetched even if not due
    waiting: list = []
    site_locks: dict[str, threading.Lock] = {}

    def _in_lane(site: str, source_id: str, cls, entry: dict, folder: Path) -> None:
        with site_locks[site]:  # one source at a time per site, with the site's own polite gaps
            progress.lane_start(source_id)
            try:
                _fetch_guarded(source_id, cls, entry, folder)
            finally:
                progress.lane_end(source_id)
    for source_id, cls in todo:
        progress.start(source_id)
        last = store.latest(source_id, held=True)  # held back or not, it was fetched then
        size = sum(f.get("bytes", 0) for f in last.files) if last else 0
        entry = {"source_id": source_id}
        record["sources"].append(entry)
        if source_id in off and not by_hand:
            entry.update(status="skipped", vintage=last.vintage if last else None, note="switched off on Data status", settled=True)
            continue
        if full and size > LARGE_DOWNLOAD:
            entry.update(status="skipped", note=f"limit reached; last download {size / 1024 ** 2:.0f} MB")
            typer.echo(f"{source_id}: skipped (data folder at its limit)")
            continue
        if cls.pack and not settings.get(f"pack_{cls.pack}", True):
            entry.update(status="skipped", vintage=last.vintage if last else None, note="country pack switched off")
            typer.echo(f"{source_id}: skipped (the {cls.pack.upper()} pack is switched off in Settings)")
            continue
        if cls.switch and not settings.get(cls.switch, True):
            entry.update(status="skipped", vintage=last.vintage if last else None, note="switched off in Settings")
            typer.echo(f"{source_id}: skipped (switched off in Settings)")
            continue
        folder = manual.folder(p, source_id)
        for line in manual.set_aside(p, source_id) + manual.unbundle(p, source_id):
            typer.echo(line)
        missing = [v for v in cls.needs_env if not os.environ.get(v, "").strip()]
        if missing and not manual.files(folder):
            entry.update(status="skipped", vintage=last.vintage if last else None, note=f"needs {', '.join(missing)} in .env")
            typer.echo(f"{source_id}: skipped (needs {', '.join(missing)} in .env; see Data status: Keys you can add)")
            continue
        # A source that needs a form filled in (a guestbook): until it is, only files you saved are read.
        blank = [v for v in cls.needs_settings if not settings.get(v)]
        if blank and not _newer_file(last, folder):
            entry.update(status="skipped", vintage=last.vintage if last else None, note="waits for its form in Settings",
                         settled=bool(last))
            typer.echo(f"{source_id}: skipped (fill in its form in Settings to download it)")
            continue
        idle = cls.idle(p.home) if hasattr(cls, "idle") else None
        if idle:
            entry.update(status="skipped", vintage=last.vintage if last else None, note=idle, settled=True)
            typer.echo(f"{source_id}: skipped ({idle})")
            continue
        if getattr(cls, "files_only", False) and not manual.files(folder) and not last:
            entry.update(status="skipped", vintage=None, note="its download is gone; read from a file you save", settled=True)
            typer.echo(f"{source_id}: skipped (its download link is gone; save the file in {folder} to use it)")
            continue
        how, chosen = ways.method(source_id), ways.chosen(source_id)
        hand = None if chosen == "site" else _hand_loaded_wait(source_id, cls, last, folder)
        if blank:
            hand = "load"  # the form is empty but you saved a newer file: read it
        if how in ("verify", "file") and not cls.manual:
            if _newer_file(last, folder):
                hand = "load"
            elif not chosen and ways.retry_due(source_id):
                hand = None  # automatic: time to see whether the site works again
                typer.echo(f"{source_id}: trying the site again ({ways.label(source_id)})")
            else:
                todo = (".\\verify.bat " + source_id) if how == "verify" else f"save the file in {folder}"
                note = f"{ways.label(source_id)}; {'nothing loaded yet: ' + todo if not last else 'to update it: ' + todo}"
                entry.update(status="skipped", vintage=last.vintage if last else None, note=note, settled=bool(last),
                             method=how)
                typer.echo(f"{source_id}: skipped ({note})")
                continue
        if hand == "load":  # a file saved since the last load: read it instead of trying the site
            pass
        elif hand:
            entry.update(status="skipped", vintage=last.vintage, note=hand)
            typer.echo(f"{source_id}: skipped ({hand})")
            continue
        if (cls.manual or hand == "load") and manual.files(folder):
            t0 = time.monotonic()
            try:
                manifest, is_new = cls().ingest(store, folder)
            except Exception as exc:
                entry.update(status="error", error=f"file in {folder}: {exc}", seconds=round(time.monotonic() - t0, 1))
                typer.echo(f"{source_id}: FAILED reading {folder}: {exc}", err=True)
                failed.append(source_id)
                continue
            entry.update(status="new" if is_new else "unchanged", vintage=manifest.vintage, note="from the manual downloads folder",
                         seconds=round(time.monotonic() - t0, 1), vintage_rows=manifest.row_count)
            typer.echo(f"{source_id}: {'new vintage' if is_new else 'unchanged'} {manifest.vintage} (manual downloads folder)")
            _say_held(source_id, manifest, entry)
            continue
        wait = _not_due(cls, last) if not ((by_hand or source_id in forced) and not cls.manual) else None
        if wait:
            entry.update(status="skipped", vintage=last.vintage if last else None, note=wait)
            if last:  # when its stored data was fetched: a failure before that is fixed (see local.problems)
                entry["fetched_at"] = last.retrieved_at
            typer.echo(f"{source_id}: skipped ({wait})")
            continue
        site = getattr(cls, "alongside", False)
        if lane is not None and site:
            site = source_id if site is True else str(site)
            site_locks.setdefault(site, threading.Lock())
            typer.echo(f"{source_id}: fetching alongside the others")
            waiting.append(lane.submit(_in_lane, site, source_id, cls, entry, folder))
            continue
        _fetch(source_id, cls, entry, folder)
    if lane is not None:
        if any(not w.done() for w in waiting):
            progress.start("(slow sites fetched alongside)")
            typer.echo("Waiting for the slow sites fetched alongside the others...")
        while True:  # say every few minutes which slow sites are still going, and how they are getting on
            _done, busy = cf.wait(waiting, timeout=LANE_SAY_EVERY)
            if not busy:
                break
            typer.echo("Still fetching alongside: " + _lane_words(progress.lanes(), len(busy)))
        lane.shutdown(wait=True)
    try:
        ways.save()
    except OSError as exc:
        typer.echo(f"could not save how each source is fetched: {exc}", err=True)
    tally = {k: sum(e.get("status") == k for e in record["sources"]) for k in ("new", "unchanged", "skipped", "waiting", "error")}
    typer.echo(f"Sources: {tally['new']} brought something new, {tally['unchanged']} unchanged, "
               f"{tally['skipped']} not due or left alone, "
               + (f"{tally['waiting']} waiting for a busy site, " if tally["waiting"] else "") + f"{tally['error']} failed.")
    _check_addresses(p, {e["source_id"] for e in record["sources"] if e.get("status") in ("new", "unchanged")})
    if plan is not None and not tally["new"]:
        progress.finish()  # nothing new: the live build stays as it is (an hourly run should not rebuild)
        _log(p, {**record, "status": "ok", "build_skipped": True, "note": "timetables: nothing new, not rebuilt",
                 "finished_at": now_utc().isoformat()})
    else:
        progress.start("(building the warehouse)")
        try:
            _build_and_log(allow_shrink, record, force=False)
        finally:
            progress.finish()
    if plan is not None:
        plan["result"] = f"{tally['new']} new, {tally['unchanged']} unchanged, {tally['error']} failed"
        memwatch.begin("after: zones and fields")
        _due_extras(p, plan)
    if nightly:
        memwatch.begin("after: backup")
        _nightly_backup(p)
    if failed:
        _echo_problems(p)
        typer.echo(f"Some sources failed to fetch and kept their previous data: {', '.join(failed)}", err=True)
        # Code 3: the build itself went through (a failed build stops above with code 1), so the app now
        # shows the new build; only these sources are older than they could be. refresh.bat says so.
        raise typer.Exit(3)


LANE_SAY_EVERY = 300  # seconds between "still fetching alongside" lines while the refresh waits for the slow sites


def _lane_words(lanes: dict[str, dict], busy: int) -> str:
    """"era5_drought (12 min: 3 of 8 Copernicus requests collected)" for each slow site still running."""
    now = now_utc()
    out = []
    for sid, lane in lanes.items():
        try:
            mins = int((now - datetime.fromisoformat(lane["since"])).total_seconds() // 60)
        except (KeyError, ValueError, TypeError):
            mins = None
        bits = [f"{mins} min" if mins is not None else None, lane.get("note")]
        out.append(sid + (f" ({': '.join(b for b in bits if b)})" if any(bits) else ""))
    waiting = busy - len(out)
    if waiting > 0:
        out.append(f"{waiting} more waiting for their site")
    return ", ".join(out) or f"{busy} sources"


def _refresh_running(p) -> bool:
    """Whether another refresh (refresh.bat, the app's Refresh button) is part way through."""
    try:
        d = json.loads((p.home / "warehouse" / "refresh_progress.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if d.get("finished_at") or not d.get("pid") or d.get("pid") == os.getpid():
        return False
    try:
        started = datetime.fromisoformat(d["started_at"])
    except (KeyError, ValueError):
        return False
    if (now_utc() - started).total_seconds() > 8 * 3600:
        return False
    pid = int(d["pid"])
    if sys.platform == "win32":
        import subprocess

        try:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return False
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _due_plan(p, store) -> dict:
    """Which timetables are due now and the sources in them (Settings > Looking after the data > Timetables)."""
    from worldmodel_contract import timetables as tt

    settings = local.load_settings(p.home)
    d = tt.load(p.home)
    now = tt.local_now()
    schedule = {"on": settings.get("schedule_on", True), "often": settings.get("schedule_often", "daily"),
                "day": settings.get("schedule_day", "sun"), "time": settings.get("schedule_time", "03:00")}
    groups = tt.due_groups(d, now, schedule)
    seen = _source_groups(p, store, d)
    release = {k for k, g in seen.items() if g == "releases"}
    rel_due, rel_names = tt.release_sources(now.date(), catalogue.release_calendar(), release)
    sources, forced = [], []
    for k, g in seen.items():
        if g == "releases":
            if k in rel_due:
                sources.append(k)
                forced.append(k)
            elif "everything" in groups:
                sources.append(k)
        elif g in groups:
            sources.append(k)
    ran = [g for g in groups if g in ("live", "everything", "big") or (g == "releases" and rel_due)]
    words = ("Timetables due: " + ", ".join(tt.GROUPS[g]["label"] for g in ran) + f" ({len(sources)} sources)") if ran else \
        "No source timetable is due this hour."
    if rel_names:
        words += "; releases: " + "; ".join(rel_names[:4])
    return {"groups": ran, "extras": [g for g in groups if g in ("zones", "fields")], "sources": sources, "forced": forced,
            "words": words, "now": now.isoformat(timespec="seconds"), "result": "nothing to fetch"}


def _source_groups(p, store, d: dict | None = None) -> dict[str, str]:
    """Each source's timetable (its own, or the one you moved it to), also kept for the Timetables table."""
    from worldmodel_contract import timetables as tt

    d = d if d is not None else tt.load(p.home)
    known = {k for k, c in CONNECTORS.items() if (c.fetch_every_days or 99) > 1}
    release = tt.all_release_sources(known)
    out = {}
    for k, cls in CONNECTORS.items():
        last = store.latest(k)
        size = sum(f.get("bytes", 0) for f in last.files) if last else 0
        out[k] = tt.group_of(d, k, cls.fetch_every_days, size, release)
    try:
        fresh = tt.load(p.home)
        if fresh.get("seen") != out:
            fresh["seen"] = out
            tt.save(fresh, p.home)
    except OSError:
        pass
    return out


def _due_extras(p, plan: dict) -> None:
    """After the sources: zones and fields that are due (when the app's code is installed here), then the runs noted."""
    from worldmodel_contract import timetables as tt

    settings = local.load_settings(p.home)
    notes = {g: plan.get("result", "") for g in plan["groups"]}
    if "zones" in plan["extras"] and settings.get("zones_on", True):
        memwatch.begin("after: watched zones")
        try:
            from worldmodel_api import zonewatch

            n = zonewatch.run_due(settings=settings, say=typer.echo)
            if n:
                notes["zones"] = f"{n} zone{'s' if n != 1 else ''} checked"
        except ImportError:
            pass
        except Exception as exc:  # noqa: BLE001 - zones never stop the refresh
            notes["zones"] = f"failed: {exc}"
            typer.echo(f"zones: FAILED {exc}", err=True)
    if "fields" in plan["extras"] and settings.get("watch_fields", True):
        memwatch.begin("after: farming fields")
        try:
            from worldmodel_api import fieldwatch

            todo = [f for f in fieldwatch.fields() if fieldwatch.due(f, every_days=float(settings.get("watch_fields_days", 5) or 5))]
            for f in todo:
                try:
                    fieldwatch.check_field(f)
                except Exception as exc:  # noqa: BLE001 - the next field goes on
                    typer.echo(f"field {f['name']}: FAILED {exc}", err=True)
            notes["fields"] = f"{len(todo)} field{'s' if len(todo) != 1 else ''} read"
        except ImportError:
            pass
    d = tt.load(p.home)
    now = datetime.fromisoformat(plan["now"])
    for g, words in notes.items():
        tt.note_run(d, g, now, words)
    tt.save(d, p.home)


def _nightly_backup(p) -> None:
    """After the scheduled refresh: a backup of what changed since the last one (a full one when due),
    then the weekly NAS copy when one is set and due."""
    from worldmodel_contract import upkeep

    s = local.load_settings(p.home)
    if s.get("backup_nightly", True):
        try:
            upkeep.backup(p.home, s, say=typer.echo, changes=True)
        except OSError as exc:  # a backup never stops the refresh
            typer.echo(f"Backup failed: {exc}", err=True)
    _nas_backup(p, s)


def _nas_backup(p, s: dict, force: bool = False) -> bool:
    """The weekly copy on the NAS, when one is set and due (force: now). False when it failed."""
    from worldmodel_contract import upkeep

    if not upkeep.nas_root(s):
        if force:
            typer.echo("No NAS folder set: Settings > Storage and upkeep > Backups, or NAS_BACKUP_FOLDER in .env.", err=True)
        return not force
    try:
        out = upkeep.nas_backup(p.home, s, say=typer.echo, force=force)
    except OSError as exc:  # never stops the refresh; the next run tries again
        typer.echo(f"NAS backup failed: {exc}. It is tried again after the next refresh.", err=True)
        return False
    if out is None and force:
        typer.echo("NAS backup not made.")
    return True


def _check_addresses(p, fetched: set[str]) -> None:
    """Once a week (Settings), ask whether the addresses of the sources not fetched today still answer."""
    from worldmodel_data import addresses

    every = local.load_settings(p.home).get("address_check_days", 7)
    if not addresses.due(p.home, every):
        return
    try:
        addresses.check(p.home, skip=fetched, say=typer.echo)
    except Exception as exc:  # noqa: BLE001 - a nicety; never stops a refresh
        typer.echo(f"Download address check did not finish: {exc}", err=True)


@app.command("check-addresses")
def check_addresses():
    """Ask every remembered download address whether it still answers (a refresh does this weekly)."""
    from worldmodel_data import addresses

    addresses.check(paths().home, say=typer.echo)


def _newer_file(last, folder: Path) -> bool:
    """A file in the source's manual folder saved after its stored data was loaded."""
    newest = max((f.stat().st_mtime for f in manual.files(folder)), default=0.0)
    return bool(newest) and (last is None or newest > datetime.fromisoformat(last.retrieved_at).timestamp())


def _hand_loaded_wait(source_id: str, cls, last, folder: Path) -> str | None:
    """For a source the site keeps refusing, whose stored data came from a file you saved:
    "load" when a newer file is in its folder; otherwise why the site is left alone until
    that file is due to be out of date (the source's own schedule, or 30 days); None to try."""
    if cls.manual or source_id not in manual.FALLBACK or last is None or not last.origin.startswith("file:"):
        return None
    if last.fetch_version < cls.fetch_version:
        return None
    loaded = datetime.fromisoformat(last.retrieved_at)
    newest = max((f.stat().st_mtime for f in manual.files(folder)), default=0.0)
    if newest > loaded.timestamp():
        return "load"
    every = cls.fetch_every_days or 30
    age = now_utc() - loaded
    if age.days >= every:
        return None
    nxt = (loaded + timedelta(days=every)).date().isoformat()
    return f"using your file loaded {loaded.date().isoformat()}; the site is tried again from {nxt}"


def _not_due(cls, last) -> str | None:
    """Why a refresh leaves a source alone this time: one loaded only from a file you
    download yourself, a closed archive already stored, or one fetched on a schedule
    (monthly, say) whose time has not come."""
    if cls.manual:
        return (f"loaded by hand: save the file in manual\\{cls.source_id} and run .\\load.bat"
                + (f"; stored as {last.vintage}" if last else "; nothing loaded yet"))
    if last is None or last.fetch_version < cls.fetch_version:
        return None
    if cls.frozen:
        return f"archive that no longer changes; stored as {last.vintage}"
    if cls.fetch_every_days:
        age = now_utc() - datetime.fromisoformat(last.retrieved_at)
        if age.days < cls.fetch_every_days:
            if last.raw_dir and cls.more_due(paths().home / last.raw_dir):
                return None  # read in pieces, and not finished yet
            return f"fetched {age.days} days ago; fetched every {cls.fetch_every_days} days"
    return None


def _keep_schedule() -> None:
    """Make the Windows task match the settings (and the current task layout) after each update."""
    if sys.platform != "win32":
        return
    from worldmodel_contract import upkeep

    s = local.load_settings(paths().home)
    if not s.get("schedule_on") and not upkeep.schedule_state().get("exists"):
        return
    res = upkeep.schedule_from(s)
    if not res["ok"]:
        typer.echo(f"Scheduled refresh: {res['message']}", err=True)


@app.command()
@watched("upgrade")
def upgrade():
    """After a code update: stage again any stored vintage whose loader has since been fixed,
    and if that happened, or the live warehouse was built in an older format than this code
    reads, build it again from the data already downloaded (nothing is fetched)."""
    from worldmodel_contract import SCHEMA_VERSION, is_compatible

    made = manual.prepare(paths(), CONNECTORS)
    if made:
        typer.echo(f"Folders for files you download yourself are in {manual.root(paths())}: {', '.join(made)}")
    try:
        methods.Methods(paths(), CONNECTORS).save()  # the Data status page lists how each source is fetched
    except OSError:
        pass
    _write_web_list(paths())
    try:
        from worldmodel_contract import local as _local

        moved = _local.apply_setting_moves(paths().home)
        if "disk_limit_gb" in moved:
            typer.echo("Storage budget raised from 100 GB to 200 GB (Settings > Storage).")
        if "schedule_on" in moved:
            typer.echo("The refresh now runs by itself every night at 3:00 (Settings > Looking after the data).")
    except OSError:
        pass
    _keep_schedule()
    memwatch.begin("upgrade: staging again with fixed loaders")
    restaged = _restage_stale(VintageStore(paths()))
    if restaged:
        typer.echo(f"Staged again with fixed loaders: {', '.join(restaged)}")
    current = paths().current_build()
    if not current:
        typer.echo("No live warehouse yet; the app uses its sample until the first refresh.")
        return
    con = duckdb.connect(str(current), read_only=True)
    try:
        found = dict(con.execute("SELECT key, value FROM meta").fetchall()).get("schema_version", "0.0.0")
    finally:
        con.close()
    if is_compatible(found, SCHEMA_VERSION) and not restaged:
        typer.echo(f"Warehouse format {found} is current; nothing to rebuild.")
        _catch_up(paths(), current)
        return
    if restaged:
        typer.echo("Rebuilding the warehouse from the data already downloaded...")
    else:
        typer.echo(f"Warehouse format {found} is older than this code's {SCHEMA_VERSION}; "
                   "rebuilding it from the data already downloaded...")
    _build_and_log(False, {"kind": "build", "started_at": now_utc().isoformat(), "sources": []})


def _catch_up(p, current: Path | None) -> None:
    """On a build that is kept (no rebuild): grade it, scan it and look for finds where that has
    not been done yet (a scan cut short by its time limit carries on)."""
    if current is None:
        return
    from worldmodel_contract import discover, quality, source_changes
    from worldmodel_contract import relations as rel

    if quality.load(p.home, current.stem) is None:
        typer.echo("Grading every indicator (A to D; see Data status > Quality)...")
        _quality_after(p, current, current.stem)
    if source_changes.quiet(p.home)["build_id"] != current.stem:
        _quiet_after(p, current, current.stem)
    if rel.latest(p.home, current.stem) is None or not rel.was_checked(p.home, current.stem):
        _scan_after(p, current, current.stem)
    if discover.load_saved(p.home, current.stem, exact=True) is None:
        _discover_after(p, current, current.stem)


def _restage_stale(store: VintageStore) -> list[str]:
    """Stage again, from the raw files, the vintages staged by an older version of their loader."""
    done = []
    for m in store.manifests(held=True):
        cls = CONNECTORS.get(m.source_id)
        if not cls or m.stage_version >= cls.stage_version:
            continue
        try:
            cls().restage(store, m)
            done.append(f"{m.source_id} {m.vintage}")
        except Exception as exc:  # noqa: BLE001 - one source's raw files gone must not stop the others
            typer.echo(f"{m.source_id} {m.vintage}: could not stage again ({exc}); run refresh.bat.")
    return done


@app.command("free-space")
def free_space(keep: int = typer.Option(2, help="Downloads to keep per source."),
               yes: bool = typer.Option(False, "--yes", help="Delete without asking.")):
    """Delete old raw downloads, keeping the newest few per source. Vintages and builds are kept."""
    p = paths()
    found = local.freeable_raw(p.home, keep)
    if not found:
        typer.echo("Nothing to free: every source has at most the downloads it keeps.")
        return
    total = sum(f["bytes"] for f in found)
    for f in found:
        typer.echo(f"  {f['path']}  {f['bytes'] / 1024 ** 2:,.1f} MB")
    if not yes and not typer.confirm(f"Delete these {len(found)} old downloads ({total / 1024 ** 2:,.1f} MB)?"):
        raise typer.Exit(1)
    done = local.free_raw(p.home, keep)
    typer.echo(f"Freed {done['freed_bytes'] / 1024 ** 2:,.1f} MB.")


@app.command()
def status():
    """Show stored vintages and the live build."""
    p = paths()
    typer.echo(f"data folder: {p.home}")
    for m in VintageStore(p).manifests(held=True):
        typer.echo(f"  {m.source_id:10} {m.vintage:20} {m.row_count:>10,} rows  fetched {m.retrieved_at}"
                   + ("  HELD BACK (see To do)" if m.held else ""))
    current = p.current_build()
    typer.echo(f"live build: {current or 'none'}")
    if current:
        report = p.reports / current.name.replace(".duckdb", ".md")
        if report.exists():
            typer.echo(f"report: {report}")
    for line in monitor.storage_lines(p):
        typer.echo(line)


@app.command()
def validate():
    """Check the catalogues, then re-run the Python gates on the live build."""
    problems = catalogue.validate()
    for pr in problems:
        typer.echo(f"catalogue: {pr}", err=True)
    current = paths().current_build()
    failed = bool(problems)
    if current:
        con = duckdb.connect(str(current), read_only=True)
        for c in gates.run(con, previous=None):
            if c.kind != "manual":
                typer.echo(f"{c.status:5} {c.check_id}: {c.detail}")
            failed |= c.status == "fail"
        con.close()
    else:
        typer.echo("no live build; catalogue checks only")
    raise typer.Exit(1 if failed else 0)


@app.command()
def scan(force: bool = typer.Option(False, "--force", help="Scan even when no figure has changed since the last scan.")):
    """Look for relationships between figures in the live warehouse (also run after each refresh)."""
    from worldmodel_data import relations

    p = paths()
    current = p.current_build()
    if current is None:
        raise typer.BadParameter("no live build; run `worldmodel-data refresh` first")
    relations.scan(current, p.home, current.stem, local.load_settings(p.home), log_line=typer.echo, force=force)


def _scrape_prisons(since: int, pause: float | None) -> bool:
    """World Prison Brief's Highest to Lowest page (every country, all seven measures) for the
    latest figures and, the first time, once for each year back to `since`, into
    manual\\world_prison_brief, then that folder is loaded. False when nothing could be fetched."""
    from worldmodel_data.connectors.laws import wpb_url
    from worldmodel_data.scrape import PageReader, ScrapeStopped

    p = paths()
    store = VintageStore(p)
    manual.prepare(p, CONNECTORS)
    folder = manual.folder(p, "world_prison_brief")
    folder.mkdir(parents=True, exist_ok=True)
    conn = CONNECTORS["world_prison_brief"]()
    this_year = date.today().year
    years = [y for y in range(max(1990, since), this_year) if not (folder / f"wpb_{y}.html").exists()]
    todo = [(this_year, wpb_url())] + [(y, wpb_url(y)) for y in reversed(years)]
    stopped = None
    with PageReader(conn, planned=len(todo), gap=pause, echo=typer.echo) as pages:
        typer.echo(f"World Prison Brief: {len(todo)} page(s), at least {pages.base:g} s apart "
                   f"(longer on a long run); stops at the first problem")
        for y, url in todo:
            part = folder / f"wpb_{y}.html.part"
            try:
                pages.read(url, part, expect=r"views-row", what=f"{y}" + (" (latest)" if y == this_year else ""))
            except ScrapeStopped as exc:
                stopped = str(exc)
                break
            part.replace(folder / f"wpb_{y}.html")
    if stopped:
        typer.echo(stopped, err=True)
        if pages.read_count == 0 and not manual.files(folder):
            typer.echo(f"Nothing was fetched. Save the page from your browser (Ctrl+S) into {folder} instead, "
                       "then run .\\load.bat world_prison_brief.", err=True)
            return False
        typer.echo("Loading the pages saved so far; run .\\scrape.bat prisons again later for the rest.", err=True)
    manifest, is_new = conn.ingest(store, folder)
    typer.echo(f"world_prison_brief: {'stored new vintage' if is_new else 'unchanged'} {manifest.vintage} "
               f"({manifest.row_count:,} figures; {pages.read_count} of {len(todo)} page(s) fetched)")
    return pages.read_count > 0


# Sources `scrape` runs (in this order) when none are named, and the short names people may
# type: one list for scrape, verify and the app's Web sources page (worldmodel_data.webpages).
from worldmodel_data.webpages import ALIASES as SCRAPE_ALIASES  # noqa: E402
from worldmodel_data.webpages import SCRAPE_ORDER  # noqa: E402


def _write_web_list(p) -> None:
    """warehouse/web_sources.json for the app's Web sources page; never fails a run."""
    from worldmodel_data import webpages
    try:
        webpages.write_list(p, CONNECTORS)
    except Exception as exc:  # noqa: BLE001
        log.warning("web sources list not written (%s)", exc)


def _scrape_check(wanted: list[str], pause: float | None) -> None:
    """Ask each site for one page (nothing is loaded): does it still answer, and look as before?"""
    from worldmodel_contract import webpages as wp
    from worldmodel_data import webpages
    from worldmodel_data.scrape import PageReader, ScrapeStopped

    p = paths()
    results = wp.read_json(wp.checks_path(p.home))
    bad = 0
    tmp = p.home / "warehouse" / "_check"
    tmp.mkdir(parents=True, exist_ok=True)
    for i, source_id in enumerate(wanted, 1):
        url, expect, what = webpages.check_page(source_id)
        typer.echo(f"[{i}/{len(wanted)}] {source_id}: {what}")
        if not url:
            continue
        dest = tmp / f"{source_id}.html"
        try:
            with PageReader(CONNECTORS[source_id](), planned=1, gap=pause, echo=typer.echo, record=False) as pages:
                text = pages.read(url, dest, expect=expect, what=what)
            results[source_id] = {"at": wp.now(), "ok": True, "url": pages.last_url,
                                  "note": f"answered and looks as before ({max(1, len(text or '') // 1024)} KB)"}
        except ScrapeStopped as exc:
            bad += 1
            results[source_id] = {"at": wp.now(), "ok": False, "url": url, "note": str(exc).split(": ", 1)[-1]}
            typer.echo(f"  PROBLEM: {results[source_id]['note']}", err=True)
        finally:
            dest.unlink(missing_ok=True)
        if i < len(wanted):
            time.sleep(2)  # different sites: a short pause is enough
    wp.write_json(wp.checks_path(p.home), results)
    typer.echo(f"{len(wanted) - bad} of {len(wanted)} sites answered as before." +
               (" See the Web sources page for the others." if bad else ""))
    _write_web_list(p)
    if bad:
        raise typer.Exit(3)


@app.command()
def scrape(names: Optional[list[str]] = typer.Argument(None, help="Sources to read (default: all of them): "
                                                         "prisons, crisiswatch, vetoes, wto, treaties, corrections, elections."),
           since: int = typer.Option(2000, "--since", help="Prisons: first year to fetch (once; later runs fetch only the latest)."),
           pause: Optional[float] = typer.Option(None, "--pause", help="Seconds between pages (default: Settings, scrape gap)."),
           check: bool = typer.Option(False, "--check", help="Ask each site for one page and load nothing: "
                                                             "does each still answer and look as before?"),
           build_after: bool = typer.Option(False, "--build", help="Build afterwards when anything was read "
                                                                   "(as scrape.bat and the app's Read now do).")):
    """Read the sources that come from web pages now, one site after another, whatever their
    refresh schedule. Each is read politely (worldmodel_data.scrape) and stops at its first
    problem; the next site still runs. Run by .\\scrape.bat, which then builds."""
    from worldmodel_data.webpages import suggest

    wanted = [SCRAPE_ALIASES.get(n.lower(), n.lower()) for n in (names or [])] or list(SCRAPE_ORDER)
    unknown = [n for n in wanted if n not in SCRAPE_ORDER]
    if unknown:
        hints = "".join(suggest(n, [*SCRAPE_ALIASES, *SCRAPE_ORDER]) for n in unknown[:1])
        typer.echo(f"Not a scraping source: {', '.join(unknown)}{hints}. Choose from: prisons, crisiswatch, vetoes, wto, "
                   "treaties, corrections, elections.", err=True)
        raise typer.Exit(2)
    if check:
        _scrape_check(wanted, pause)
        return
    p = paths()
    store = VintageStore(p)
    settings = local.load_settings(p.home)
    failed = []
    for i, source_id in enumerate(wanted, 1):
        typer.echo(f"[{i}/{len(wanted)}] {source_id}")
        if source_id == "world_prison_brief":
            if not _scrape_prisons(since, pause):
                failed.append(source_id)
            continue
        cls = CONNECTORS[source_id]
        if cls.pack and not settings.get(f"pack_{cls.pack}", True):
            typer.echo(f"  skipped (the {cls.pack.upper()} pack is switched off in Settings)")
            continue
        if cls.switch and not settings.get(cls.switch, True):
            typer.echo("  skipped (switched off in Settings)")
            continue
        idle = cls.idle(p.home) if hasattr(cls, "idle") else None
        if idle:
            typer.echo(f"  skipped ({idle})")
            continue
        try:
            manifest, is_new = cls().ingest(store)
        except Exception as exc:  # noqa: BLE001 - one site stopping does not stop the next
            typer.echo(f"  STOPPED: {exc}", err=True)
            failed.append(source_id)
            continue
        typer.echo(f"  {'new vintage' if is_new else 'unchanged'} {manifest.vintage} ({manifest.row_count:,} figures)")
    _write_web_list(p)
    if build_after and len(failed) < len(wanted):
        typer.echo("Building the warehouse...")
        build(allow_shrink=False, force=False)
    if failed:
        typer.echo(f"Stopped early or failed: {', '.join(failed)} (the Web sources page lists why)."
                   + (" Built with what was read." if build_after and len(failed) < len(wanted) else ""), err=True)
        raise typer.Exit(3 if len(failed) < len(wanted) else 1)


@app.command()
def verify(names: Optional[list[str]] = typer.Argument(None, help="Sources to open (default: all): rbnz mbie_energy "
                                                                 "un_vetoes wto_disputes crisiswatch oryx gfp nz_corrections "
                                                                 "nz_election_turnout; crisiswatch_pdf "
                                                                 "(the PDF archive since 2003) and gfp_<country> pages beyond "
                                                                 "the key four (gfp_china, say) only when named"),
           wait: int = typer.Option(240, help="Seconds to wait on each page while you complete a check."),
           pdfs: int = typer.Option(40, help="PDFs of an archive opened in one run (it carries on next time)."),
           watch: bool = typer.Option(False, "--watch", help="Open nothing: wait (no timer per page) for the due pages "
                                                             "to be saved from your own browser, in any order "
                                                             "(the app's Pages to save)."),
           hours: float = typer.Option(3.0, help="--watch: stop waiting after this many hours."),
           list_only: bool = typer.Option(False, "--list", help="Only write the list of pages for the app's Web sources page.")):
    """Open the sites that turn programs away in a browser window on your screen, one page at
    a time; you complete any "are you a person?" check yourself. What arrives is saved into
    the manual folders and loaded. verify.bat builds afterwards."""
    from worldmodel_data import verify as v

    from worldmodel_data import savequeue, webpages

    p = paths()
    manual.prepare(p, CONNECTORS)
    if list_only:
        data = webpages.write_list(p, CONNECTORS)
        typer.echo(f"{sum(1 for x in data['verify'] if x['due'])} of {len(data['verify'])} pages due.")
        return
    if watch:
        targets = savequeue.due_targets(p, CONNECTORS, names or None)
        if not targets:
            typer.echo("Nothing is due: every page was saved recently.")
            return
        got = savequeue.Watch(p, targets, typer.echo).run(hours=hours)
        _write_web_list(p)
        raise typer.Exit(0 if got else 1)
    known = {t.key for t in v.targets()}
    every = [n.lower() for n in names or []] == ["all"]
    if names and not every:
        names = [webpages.verify_name(n, known) for n in names]
    bad = [n for n in names or [] if n not in known and not every]
    if bad:
        hints = webpages.suggest(bad[0], known)
        raise typer.BadParameter(f"unknown {', '.join(bad)}{hints}; choose from {', '.join(sorted(known))} or all")
    picked = not names  # no names: the app picks, and leaves alone files saved recently
    if picked:  # the sources set to verify.bat (by you or automatically) and any the site refused last time
        names = _verify_due(p, known)
        if names:
            typer.echo(f"Opening the sources set to verify.bat or refused last time: {', '.join(names)} "
                       "(.\\verify.bat all opens every one).")
    elif every:
        names = None
    try:
        import playwright  # noqa: F401
    except ImportError:
        typer.echo("The browser helper (playwright) is not installed: run .\\update.bat first.", err=True)
        raise typer.Exit(1) from None
    typer.echo("A browser window opens for each site. If a site asks you to prove you are a person, do it in that window;\n"
               "the page is saved once it has loaded. Leave the window alone otherwise. Close this console (Ctrl+C) to stop.")
    keep = {s: CONNECTORS[s].fetch_every_days or 30 for s in known if s in CONNECTORS} if picked else None
    saved = v.run(p, names or None, typer.echo, wait, keep_days=keep, pdf_limit=pdfs)
    _write_web_list(p)
    if not saved:
        if keep is not None and not v.todo_list(p, names or None, keep)[0]:
            typer.echo("Everything is up to date: each file was saved recently. .\\verify.bat all opens them anyway.")
            raise typer.Exit(0)
        typer.echo("Nothing was saved.", err=True)
        raise typer.Exit(1)
    failed = False
    for source in saved:
        try:
            load(source=source, file=None)
        except typer.Exit:
            failed = True
    raise typer.Exit(3 if failed else 0)


def _verify_due(p, known: set[str]) -> list[str]:
    from worldmodel_data import webpages

    return [s for s in webpages.needs_you(p, CONNECTORS) if s in known]


@app.command(hidden=True)
def prisons(since: int = typer.Option(2000, "--since"), pause: Optional[float] = typer.Option(None, "--pause")):
    """Old name of `scrape prisons`."""
    if not _scrape_prisons(since, pause):
        raise typer.Exit(1)


def _file_inbox(p) -> list[str]:
    """File what is waiting in the inbox (and recent downloads, when Settings allows): each goes
    to its source's manual folder. Returns the sources that got a file."""
    from worldmodel_contract import inbox

    try:
        got = inbox.file_all(p.home)
    except OSError as exc:
        typer.echo(f"inbox: could not file the waiting files: {exc}", err=True)
        return []
    for e in got["filed"]:
        typer.echo(f"inbox: {e['name']} -> {e['source_id']} ({e['how']})")
    if got["waiting"]:
        typer.echo(f"inbox: {len(got['waiting'])} file(s) need you to choose their source (To do page): "
                   + ", ".join(w["name"] for w in got["waiting"][:5]))
    return sorted({e["source_id"] for e in got["filed"]})


@app.command("inbox")
@watched("inbox")
def inbox_cmd(build_after: bool = typer.Option(True, "--build/--no-build", help="Build afterwards when something loaded.")):
    """File the files waiting in var\\inbox (and recent downloads whose source is certain) into
    their sources' folders, load them, and build."""
    p = paths()
    manual.prepare(p, CONNECTORS)
    got = _file_inbox(p)
    if not got:
        typer.echo("Nothing new to file.")
        return
    failed = False
    for s_id in got:
        if s_id not in CONNECTORS:
            continue
        try:
            load(source=s_id, file=None)
        except typer.Exit as exc:
            failed = failed or bool(exc.exit_code)
    if build_after:
        build(allow_shrink=False, force=False)
    if failed:
        raise typer.Exit(1)


@app.command()
def get(names: Optional[list[str]] = typer.Argument(None, help="Sources to open (default: every file that is due)."),
        wait: int = typer.Option(20, help="Minutes to watch for the downloads to arrive.")):
    """Open the download page of every file that is due, one browser tab each, then watch the
    inbox and your Downloads folder: each file is filed and loaded as it arrives. You click
    Download (and sign in where a site asks); the app does the rest. Builds at the end."""
    import webbrowser

    from worldmodel_contract import inbox

    p = paths()
    manual.prepare(p, CONNECTORS)
    meta = catalogue.sources()
    due = names or _due_downloads(p)
    due = [s for s in due if s in meta and meta[s].manual]
    if not due:
        typer.echo("Nothing is due: every file you save by hand is up to date.")
        return
    typer.echo(f"Opening {len(due)} download page(s): {', '.join(due)}")
    for s_id in due:
        m = meta[s_id].manual
        typer.echo(f"  {meta[s_id].name}: {m.what[:160]}")
        webbrowser.open_new_tab(m.get)
        time.sleep(1.5)
    typer.echo(f"Save each file anywhere in Downloads or in {inbox.inbox_dir(p.home)}; watching for {wait} minutes "
               "(Ctrl+C to stop sooner).")
    left, loaded = set(due), set()
    until = time.monotonic() + wait * 60
    try:
        while left and time.monotonic() < until:
            time.sleep(10)
            for s_id in _file_inbox(p):
                if s_id in CONNECTORS:
                    try:
                        load(source=s_id, file=None)
                        loaded.add(s_id)
                    except typer.Exit:
                        pass
                left.discard(s_id)
    except KeyboardInterrupt:
        typer.echo("Stopped watching.")
    if left:
        typer.echo(f"Not arrived: {', '.join(sorted(left))}. Save them later; the next refresh files them.")
    if loaded:
        build(allow_shrink=False, force=False)


def _due_downloads(p) -> list[str]:
    """Files to save by hand now: by-hand sources never loaded, or older than their schedule
    (a year when they have none), and fallback sources whose site refused the last refresh."""
    store = VintageStore(p)
    meta = catalogue.sources()
    off = set(filter(None, str(local.load_settings(p.home).get("sources_off") or "").split(",")))
    refused = {x["source_id"] for x in local.problems(p.home) if x.get("kind") == "fetch" and x.get("open")}
    out = []
    for s_id, cls in CONNECTORS.items():
        m = meta.get(s_id)
        if not m or not m.manual or s_id in off or m.manual.optional:
            continue
        last = store.latest(s_id)
        if cls.manual:
            if last is None or (now_utc() - datetime.fromisoformat(last.retrieved_at)).days >= (cls.fetch_every_days or 365):
                out.append(s_id)
        elif s_id in refused:
            out.append(s_id)
    return out


@app.command()
def backup(to: Optional[Path] = typer.Option(None, help="Folder for the backup (default: Settings, or worldmodel-backups beside this folder)."),
           auto: bool = typer.Option(False, "--auto", help="As update.bat runs it: only when switched on in Settings, once a day."),
           nas: bool = typer.Option(False, "--nas", help="Make the NAS copy now (Settings > Backups, or NAS_BACKUP_FOLDER in .env), whether due or not.")):
    """Zip the files only you can replace (var\\manual, var\\user and the key names in .env) into the backup folder."""
    from worldmodel_contract import upkeep

    p = paths()
    s = local.load_settings(p.home)
    if nas:
        if not _nas_backup(p, s, force=True):
            raise typer.Exit(1)
        return
    if auto and (not s.get("backup_on_update", True) or upkeep.backed_up_today(s, p.home)):
        return
    try:
        upkeep.backup(p.home, s, to, say=typer.echo, changes=auto)
    except OSError as exc:
        typer.echo(f"Backup failed: {exc}", err=True)
        raise typer.Exit(1) from None


@app.command()
def restore(name: str = typer.Argument(..., help="The backup's file name, as Settings > Backups lists it."),
            to: Optional[Path] = typer.Option(None, help="Folder to put the files in (default: var\\restored\\<backup name>)."),
            nas: bool = typer.Option(False, "--nas", help="The backup is one of the NAS copies.")):
    """Put the files as they were at a backup into a folder of their own (the live folders are not touched);
    copy back what you need from there. A change backup is rebuilt from its full backup forward."""
    from worldmodel_contract import upkeep

    p = paths()
    dest = to or p.home / "restored" / Path(name).stem
    try:
        s = local.load_settings(p.home)
        n = upkeep.restore(name, dest, s, p.home, folder=upkeep.nas_dir(s) if nas else None)
    except (OSError, ValueError) as exc:
        typer.echo(f"Restore failed: {exc}", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"{n} files as they were at {name} are in {dest}. Copy back what you need (manual and user folders).")


@app.command()
def keys():
    """Show the API key register and which keys are set."""
    register = catalogue.api_keys()
    for entry in register:
        env = entry.get("env") or []
        state = ", ".join(f"{v}={'set' if os.environ.get(v) else 'missing'}" for v in env) or "no key needed"
        typer.echo(f"{entry['source']:16} {entry['status']:28} {state}")


@app.command()
def export(
    name: str = typer.Argument(..., help="Stream name from contract streams.yaml"),
    fmt: str = typer.Option("csv", "--format", help="csv, parquet or json"),
    out: Optional[Path] = typer.Option(None, help="Output file (default: stdout for csv/json)."),
    as_of: Optional[str] = typer.Option(None, help="Values as known on this date (YYYY-MM-DD)."),
):
    """Write a named stream from the live build."""
    stream = next((s for s in catalogue.streams() if s["name"] == name), None)
    if stream is None:
        raise typer.BadParameter(f"no stream {name}; see contract streams.yaml")
    current = paths().current_build()
    if current is None:
        raise typer.BadParameter("no live build; run `worldmodel-data build` first")
    q = stream_query(stream)
    q.as_of = date.fromisoformat(as_of) if as_of else None
    sql, params = series_sql(q)
    con = duckdb.connect(str(current), read_only=True)
    rel = con.execute(sql, params)
    if fmt == "parquet":
        if out is None:
            raise typer.BadParameter("--out is needed for parquet")
        con.execute(f"COPY ({sql}) TO '{out.as_posix()}' (FORMAT parquet)", params)
    elif fmt == "json":
        cols = [d[0] for d in rel.description]
        rows = [dict(zip(cols, r)) for r in rel.fetchall()]
        text = json.dumps({"stream": stream, "rows": rows}, default=str, indent=1)
        (out.write_text(text) if out else sys.stdout.write(text + "\n"))
    else:
        import csv as csvmod
        fh = out.open("w", newline="") if out else sys.stdout
        w = csvmod.writer(fh)
        w.writerow([d[0] for d in rel.description])
        w.writerows(rel.fetchall())
        if out:
            fh.close()
    con.close()


@app.command()
def publish(dest: Path = typer.Argument(..., help="Where to copy the live build.")):
    """Copy the live build to a file, for example app/sample/worldmodel-sample.duckdb."""
    typer.echo(f"copied to {build_mod.publish(paths(), dest)}")


if __name__ == "__main__":
    app()
