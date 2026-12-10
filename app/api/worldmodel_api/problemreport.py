"""A short text about what is going wrong, to paste into a chat or a message for help.

It gathers the app's version, the live build, the error you were looking at (if any), the last
refresh's failures, the open problems, the end of the job log and the settings changed from their
defaults. Before anything leaves the app, every key and password value in .env, anything that looks
like a key or token, e-mail addresses and the Windows (or Linux/Mac) user name in paths are taken out.
"""

from __future__ import annotations

import getpass
import json
import os
import re
from datetime import datetime
from pathlib import Path

from worldmodel_contract import SCHEMA_VERSION, local

LOG_LINES = 40
HIDDEN = "[hidden]"
_SECRET_NAME = re.compile(r"(key|token|secret|password|passwd|pass|auth|cookie|session|email)", re.I)
_PAIR = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASS|AUTH)[A-Za-z0-9_]*)\s*([=:])\s*(\S+)", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_BEARER = re.compile(r"(?i)\b(bearer|token|apikey|api_key|key)([=: ]+)([A-Za-z0-9._\-]{12,})")
_LONG = re.compile(r"\b(?=[A-Za-z0-9_\-]*[0-9])(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{32,}\b")
_WIN_USER = re.compile(r"(?i)([A-Z]:\\+(?:Users|Documents and Settings)\\+)[^\\/\s\"']+")
_NIX_USER = re.compile(r"(/(?:home|Users)/)[^/\s\"']+")


def _env_values() -> list[str]:
    from worldmodel_contract import upkeep

    try:
        text = upkeep.env_file().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        m = re.match(r"\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*\s*=\s*(.*)", line)
        if m:
            v = m.group(1).strip().strip("'\"")
            if len(v) >= 8:  # a short value ("true", "1") would hide ordinary words
                out.append(v)
    return sorted(out, key=len, reverse=True)


def scrub(text: str, secrets: list[str] | None = None) -> str:
    """Take keys, passwords, e-mail addresses and user names out of a text."""
    for v in secrets if secrets is not None else _env_values():
        text = text.replace(v, HIDDEN)
    text = _PAIR.sub(lambda m: f"{m.group(1)}{m.group(2)}{HIDDEN}", text)
    text = _BEARER.sub(lambda m: f"{m.group(1)}{m.group(2)}{HIDDEN}", text)
    text = _EMAIL.sub("[e-mail]", text)
    text = _LONG.sub(HIDDEN, text)
    text = _WIN_USER.sub(r"\1user", text)
    text = _NIX_USER.sub(r"\1user", text)
    try:
        me = getpass.getuser()
    except Exception:  # noqa: BLE001 - no user name to take out
        me = ""
    if me and len(me) >= 3:
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(me)}(?![A-Za-z0-9])", "user", text)
    return text


def _version() -> str:
    """The code's commit, read from .git without running git."""
    from worldmodel_contract import upkeep

    git = upkeep.repo_dir() / ".git"
    try:
        head = (git / "HEAD").read_text().strip()
        if head.startswith("ref:"):
            ref = head.split(" ", 1)[1]
            branch = ref.rsplit("/", 1)[-1]
            f = git / ref
            sha = f.read_text().strip() if f.exists() else next(
                (ln.split()[0] for ln in (git / "packed-refs").read_text().splitlines() if ln.endswith(ref)), "")
            when = datetime.fromtimestamp(f.stat().st_mtime).strftime("%d %b") if f.exists() else ""
            return f"{branch} {sha[:7]}" + (f" (updated {when})" if when else "")
        return head[:7]
    except (OSError, StopIteration, IndexError):
        return "unknown"


def _tail(path: Path, n: int) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 64_000))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return lines[-n:]


def _changed_settings(s: dict) -> list[str]:
    out = []
    for k, v in sorted(s.items()):
        if k not in local.SETTINGS or local.SETTINGS[k] == v:
            continue
        if _SECRET_NAME.search(k):
            out.append(f"{k}: {HIDDEN}")
            continue
        shown = json.dumps(v, default=str)
        if k == "sources_off" and isinstance(v, str):
            shown = f"{len([x for x in v.split(',') if x])} sources"
        out.append(f"{k}: {shown[:80]}")
    return out


def report(what: str = "", root: Path | None = None) -> str:
    from worldmodel_api import builds

    root = root or local.home()
    lines = [f"worldmodel problem report, {datetime.now().strftime('%d %b %Y %H:%M')}",
             f"App: {_version()}, schema {SCHEMA_VERSION}"]
    try:
        b = builds.listing(root)
        live = next((x for x in b["builds"] if x["status"] == "live"), None)
        newest = b["builds"][0] if b["builds"] else None
        if live:
            took = f", {live['seconds'] / 60:.1f} min" if live.get("seconds") else ""
            lines.append(f"Live build: {live['build_id']} (ok{took})")
        if newest and newest["status"] == "failed":
            lines.append(f"Newest build {newest['build_id']} FAILED: {newest.get('why_not') or 'see its report'}")
    except Exception as exc:  # noqa: BLE001 - the report says what it could not read
        lines.append(f"Builds: could not read ({type(exc).__name__})")
    lines += ["", "What went wrong"]
    if what.strip():
        lines += ["  " + ln for ln in what.strip().splitlines()[:30]]
    runs = [r for r in local.read_refresh_log(root) if r.get("kind") == "refresh"]
    if runs:
        r = runs[-1]
        bad = [e for e in r.get("sources") or [] if e.get("status") == "error"]
        when = (r.get("started_at") or "")[:16].replace("T", " ")
        lines.append(f"  Last refresh {when} UTC: {r.get('status', '?')}, {len(bad)} failed"
                     + (f" ({r.get('error')})" if r.get("error") else ""))
        for e in bad[:12]:
            lines.append(f"  {e['source_id']}: {(e.get('error') or '')[:240]}")
    try:
        probs = [p for p in local.problems(root) if p.get("open")][:10]
    except Exception:  # noqa: BLE001
        probs = []
    if probs:
        lines.append("  Open problems:")
        lines += [f"  - {p.get('source_id') or p.get('check_id') or p.get('kind')}: {(p.get('summary') or p.get('title') or p.get('key') or '')[:200]}"
                  f" ({p.get('times', 1)} times)" for p in probs]
    log = _tail(root / "warehouse" / "job.log", LOG_LINES)
    if log:
        lines += ["", f"Last {len(log)} lines of the job log"] + ["  " + ln[:300] for ln in log]
    s = local.load_settings(root)
    changed = _changed_settings(s)
    if changed:
        lines += ["", "Settings that differ from the defaults"] + ["  " + c for c in changed[:60]]
    from worldmodel_contract import upkeep

    try:
        names = [ln.split("=", 1)[0] for ln in upkeep.key_names(upkeep.env_file().read_text(encoding="utf-8", errors="replace")).splitlines()
                 if ln and not ln.startswith("#") and "=" in ln]
    except OSError:
        names = []
    if names:
        lines += ["", f"Keys set: {', '.join(names)} (values left out)"]
    return scrub("\n".join(lines)) + "\n"
