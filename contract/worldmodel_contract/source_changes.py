"""Sources that change without failing: figures that go quiet, and downloads whose layout or units moved.

Gone quiet. A download can go on working while part of it stops being updated. After each build
`compute` looks at the newest period of every country in every figure and lists:

    part      a group of countries that all end on the same date, well behind the others
    whole     a whole figure later than its source usually is (learned from its stored downloads)
    key       New Zealand, Australia, the UK or the US alone falling behind the others
    straggler any other single country far behind (listed on Data status, never raised)

What the first run finds is a list to work through (`new` is false); To do only raises what goes quiet
later. A figure whose publisher really stopped is marked as ended in the user folder and not raised again.

    <home>/warehouse/quiet.json           the findings, and since when each has been quiet
    <home>/user/quiet_ended.json          {key: last date}: marked "it really ended"

Changed downloads. The data side (layout.py) compares every new download with the one before it and
writes what it found to <home>/warehouse/source_changes.json. One held back has `held` in its manifest:
the build leaves it out until it is let through (`let_through`) or a newer download is fine.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import date, datetime, timedelta, timezone
from fnmatch import fnmatch
from pathlib import Path

from worldmodel_contract import catalogue, local

KEY = ("NZL", "AUS", "GBR", "USA")
FREQ = {"M": "month", "Q": "quarter", "A": "year"}
MIN_PLACES = 8                                # a group this big ending together, and a figure this widely covered
BEHIND = 3                                    # periods behind the others before a group counts as stopped
SHARE = {"M": 0.10, "Q": 0.10, "A": 0.20}     # ... and at least this share of the figure's places
STEADY = {"M": 24, "Q": 12, "A": 8}           # periods a place must have reported, nearly without gaps
RECENT = {"M": 60, "Q": 20, "A": 12}          # stopped longer ago than this: history (euro countries' own interest rates), not news
STRAGGLER = {"M": 6, "Q": 3}                  # periods behind for one country alone (yearly ones: too many to be news)
KEY_BEHIND = {"M": 4, "Q": 3}
LATE = {"M": 120, "Q": 270, "D": 45}          # days a whole figure may be old until its usual delay is known
NOTE_DAYS = 45                                # how long a changed layout stays on the list

_LOCK = threading.Lock()


# ------------------------------------------------------------------------------------------- files
def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def quiet_path(root: Path | None = None) -> Path:
    return (root or local.home()) / "warehouse" / "quiet.json"


def ended_path(root: Path | None = None) -> Path:
    own = root is not None and not os.environ.get("WORLDMODEL_USER_DIR")
    return (root / "user" if own else local.user_dir()) / "quiet_ended.json"


def changes_path(root: Path | None = None) -> Path:
    return (root or local.home()) / "warehouse" / "source_changes.json"


def member_key(kind: str, source: str, indicator: str, entity: str = "") -> str:
    return "|".join((kind, source, indicator, entity)).rstrip("|")


# ------------------------------------------------------------------------------------------- gone quiet
_LAST = """
    CREATE OR REPLACE TEMP TABLE quiet_last AS
    SELECT source_id, indicator_id, entity_id, freq, max(period_start) AS last, min(period_start) AS first,
        count(DISTINCT period_start) AS n
    FROM series WHERE status = 'E' AND value IS NOT NULL AND NOT is_aggregate AND period_start <= DATE '{today}'
    GROUP BY ALL"""

# How old a figure's newest period had become when a newer one arrived, over its stored downloads.
_USUAL = """
    WITH v AS (
        SELECT o.source_id, o.indicator_id, o.freq, o.vintage, max(o.period_start) AS last
        FROM observations o WHERE o.status = 'E' AND o.value IS NOT NULL AND o.period_start <= ? GROUP BY ALL),
    s AS (
        SELECT v.*, CAST(t.retrieved_at AS DATE) AS got,
            lag(v.last) OVER (PARTITION BY v.source_id, v.indicator_id, v.freq ORDER BY t.retrieved_at) AS before
        FROM v JOIN vintages t USING (source_id, vintage))
    SELECT source_id, indicator_id, freq, max(date_diff('day', before, got)) FROM s
    WHERE before IS NOT NULL AND last > before GROUP BY ALL"""


def _part(con, freq: str) -> list[tuple]:
    unit = FREQ[freq]
    return con.execute(f"""
        WITH l AS (SELECT * FROM quiet_last WHERE freq = '{freq}'),
        cnt AS (SELECT source_id, indicator_id, last, count(*) AS n FROM l GROUP BY ALL),
        fr AS (SELECT source_id, indicator_id, max(last) FILTER (n >= 3) AS front, sum(n) AS places FROM cnt GROUP BY ALL),
        g AS (SELECT source_id, indicator_id, last, count(*) AS n, list(entity_id ORDER BY entity_id) AS ents FROM l
              WHERE n >= {STEADY[freq]} AND n >= 0.8 * (date_diff('{unit}', first, last) + 1) GROUP BY ALL)
        SELECT g.source_id, g.indicator_id, g.last, fr.front, fr.places, g.ents
        FROM g JOIN fr USING (source_id, indicator_id)
        WHERE date_diff('{unit}', g.last, fr.front) BETWEEN {BEHIND} AND {RECENT[freq]} AND g.n >= {MIN_PLACES} AND g.n >= {SHARE[freq]} * fr.places
        ORDER BY 1, 2, 3""").fetchall()


def _alone(con, freq: str) -> list[tuple]:
    """Single countries far behind: (source, indicator, entity, last, front, periods behind)."""
    unit = FREQ[freq]
    least = min(STRAGGLER[freq], KEY_BEHIND[freq])
    return con.execute(f"""
        WITH l AS (SELECT * FROM quiet_last WHERE freq = '{freq}'),
        cnt AS (SELECT source_id, indicator_id, last, count(*) AS n FROM l GROUP BY ALL),
        fr AS (SELECT source_id, indicator_id, max(last) FILTER (n >= 3) AS front FROM cnt GROUP BY ALL)
        SELECT l.source_id, l.indicator_id, l.entity_id, l.last, fr.front, date_diff('{unit}', l.last, fr.front)
        FROM l JOIN fr USING (source_id, indicator_id)
        WHERE l.n >= {STEADY[freq]} AND l.n >= 0.8 * (date_diff('{unit}', l.first, l.last) + 1)
            AND date_diff('{unit}', l.last, fr.front) >= {least}
        ORDER BY 1, 2, 3""").fetchall()


def _period_end(d: date, freq: str) -> date:
    if freq == "D":
        return d
    months = {"M": 1, "Q": 3, "A": 12}[freq]
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, 1)


def compute(con, today: date | None = None, by_hand: set[str] | frozenset[str] = frozenset(),
            off: set[str] | frozenset[str] = frozenset()) -> list[dict]:
    """Every figure that has gone quiet in this warehouse: one line per source, kind, frequency and last
    date. `by_hand` sources (files the person saves, archives) are never late as a whole: To do already
    asks for a newer file. Sources in `off` are left out."""
    today = today or date.today()
    con.execute(_LAST.format(today=today.isoformat()))
    lines: dict[tuple, dict] = {}

    def add(kind: str, source: str, freq: str, last: date, indicator: str, *, entities=(), places=None, front=None, usual=None):
        if source in off:
            return
        # Countries alone share a line per source, whatever their dates: each member carries its own.
        k = (kind, source, freq, last if kind in ("part", "whole") else None)
        it = lines.setdefault(k, {"kind": kind, "source_id": source, "freq": freq, "last": str(last), "front": None, "members": []})
        it["last"] = min(it["last"], str(last))
        if front:
            it["front"] = max(it["front"] or "", str(front))
        it["members"].append({"indicator_id": indicator, "last": str(last), "entities": list(entities),
                              **({"places": int(places)} if places else {}), **({"usual_days": int(usual)} if usual else {})})

    in_part: set[tuple] = set()
    for freq in FREQ:
        for source, ind, last, front, places, ents in _part(con, freq):
            add("part", source, freq, last, ind, entities=ents, places=places, front=front)
            in_part.update((source, ind, freq, e) for e in ents)
    for freq in STRAGGLER:
        for source, ind, ent, last, front, behind in _alone(con, freq):
            if (source, ind, freq, ent) in in_part:
                continue
            if ent in KEY and KEY_BEHIND[freq] <= behind <= RECENT[freq]:
                add("key", source, freq, last, ind, entities=[ent], front=front)
            elif behind >= STRAGGLER[freq]:
                add("straggler", source, freq, last, ind, entities=[ent], front=front)

    usual = {(s, i, f): d for s, i, f, d in con.execute(_USUAL, [today]).fetchall()}
    for source, ind, freq, last, places in con.execute(
            "SELECT source_id, indicator_id, freq, max(last), count(*) FROM quiet_last GROUP BY ALL ORDER BY 1, 2").fetchall():
        if source in by_hand:
            continue
        seen = usual.get((source, ind, freq))
        late = LATE.get(freq)
        if seen:  # a quarter later than it has been before
            late = max(late or 0, int(seen * 1.25) + 15)
        if late and (today - _period_end(last, freq)).days > late:
            add("whole", source, freq, last, ind, places=places, usual=seen)
    con.execute("DROP TABLE IF EXISTS quiet_last")
    order = {"key": 0, "part": 1, "whole": 2, "straggler": 3}
    return sorted(lines.values(), key=lambda r: (order[r["kind"]], r["source_id"], r["last"]))


def _keys(item: dict) -> list[tuple[str, str]]:
    """(key, last date) of each thing in a line that can go quiet, or be marked as ended, by itself."""
    alone = item["kind"] in ("key", "straggler")
    return [(member_key(item["kind"], item["source_id"], m["indicator_id"], m["entities"][0] if alone else ""), m["last"])
            for m in item["members"]]


def save_quiet(items: list[dict], build_id: str, root: Path | None = None, today: date | None = None) -> dict:
    """Keep a build's findings. Everything the first run finds is `new: false`; later, a line is new when
    something in it was not quiet at the build before it was first seen, for as long as it stays quiet."""
    before = _read(quiet_path(root))
    first = "since" not in before
    since: dict[str, dict] = {}
    day = (today or date.today()).isoformat()
    for it in items:
        for k, _last in _keys(it):
            since[k] = (before.get("since") or {}).get(k) or {"at": day, "new": not first}
    data = {"build_id": build_id, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "items": items, "since": since}
    local.save_json(quiet_path(root), data)
    return data


def _split_known(items: list[dict]) -> list[dict]:
    """The lines with the figures known to have ended (ended_figures.yaml) taken out into lines of their own."""
    known = catalogue.ended_figures()

    def entry(source: str, m: dict) -> int | None:
        return next((n for n, k in enumerate(known) if k["source"] == source and (not k.get("to") or m["last"] <= str(k["to"]))
                     and any(fnmatch(m["indicator_id"], p) for p in k["indicators"])), None)

    out = []
    for it in items:
        parts: dict[int | None, list[dict]] = {}
        for m in it["members"]:
            parts.setdefault(entry(it["source_id"], m), []).append(m)
        for n, members in parts.items():
            why = {"why": known[n]["why"], "instead": known[n].get("instead") or []} if n is not None else {}
            out.append({**it, "members": members, "last": min(m["last"] for m in members), **why})
    return out


def quiet(root: Path | None = None) -> dict:
    """The saved findings with what the person marked: {build_id, at, items: [... ended, new, since]}."""
    data = _read(quiet_path(root))
    ended = _read(ended_path(root))
    since = data.get("since") or {}
    out = []
    for it in _split_known(data.get("items") or []):
        if it.get("why"):  # ended for a reason written down in ended_figures.yaml
            out.append({**it, "id": line_id(it) + "|known", "ended": True, "new": False,
                        "since": min((m["at"] for k, _ in _keys(it) if (m := since.get(k)) and m.get("at")), default=None)})
            continue
        keys = _keys(it)
        gone = [ended.get(k) == last for k, last in keys]
        marks = [since.get(k) or {} for k, _ in keys]
        open_marks = [m for m, g in zip(marks, gone) if not g]
        out.append({**it, "id": line_id(it), "ended": all(gone), "new": any(m.get("new") for m in open_marks),
                    "since": min((m["at"] for m in marks if m.get("at")), default=None)})
    return {"build_id": data.get("build_id"), "at": data.get("at"), "items": out}


def line_id(item: dict) -> str:
    alone = item["kind"] in ("key", "straggler")
    return "|".join((item["kind"], item["source_id"], item["freq"], "" if alone else item["last"]))


def set_ended(item_id: str, ended: bool, root: Path | None = None) -> dict:
    """Mark a line as really ended (or not): not raised again unless its figures move and then stop anew."""
    it = next((i for i in quiet(root)["items"] if i["id"] == item_id), None)
    if it is None:
        raise ValueError(f"nothing quiet called {item_id}")
    if it.get("why"):
        raise ValueError("this one is on the app's own list of ended figures")
    with _LOCK:
        marks = _read(ended_path(root))
        for k, last in _keys(it):
            if ended:
                marks[k] = last
            else:
                marks.pop(k, None)
        local.save_json(ended_path(root), marks, indent=1, sort_keys=True)
    return {"id": item_id, "ended": ended}


def notes(root: Path | None = None) -> dict[str, dict[str, list[dict]]]:
    """indicator -> entity ("*" for all) -> [{source, last, others}], one per source: for the line under a chart. Yearly
    figures only as groups; an ended one still says so, since the chart stops either way."""
    out: dict[str, dict[str, list[dict]]] = {}
    for it in quiet(root)["items"]:
        for m in it["members"]:
            for e in m["entities"] or ["*"]:
                out.setdefault(m["indicator_id"], {}).setdefault(e, []).append({
                    "source_id": it["source_id"], "last": m["last"], "freq": it["freq"], "ended": it["ended"], "why": it.get("why"),
                    "others": max(0, len(m["entities"]) - 1)})
    return out


# ------------------------------------------------------------------------------------------- changed downloads
def record_change(source_id: str, entry: dict | None, root: Path | None = None) -> None:
    """Keep (or, with None, forget) what the newest download of a source changed."""
    with _LOCK:
        data = _read(changes_path(root))
        if entry is None:
            if source_id not in data:
                return
            data.pop(source_id)
        else:
            data[source_id] = entry
        local.save_json(changes_path(root), data, indent=1)


def _held_manifest(source_id: str, root: Path | None = None) -> tuple[Path, dict] | None:
    """The newest held-back download of a source, unless a newer good one has made it moot."""
    best: dict[bool, tuple[Path, dict]] = {}
    for p in ((root or local.home()) / "vintages" / source_id).glob("*/manifest.json"):
        d = _read(p)
        held = bool(d.get("held"))
        if d.get("vintage") and (held not in best or (d.get("retrieved_at") or "") > (best[held][1].get("retrieved_at") or "")):
            best[held] = (p, d)
    if True not in best:
        return None
    if False in best and (best[False][1].get("retrieved_at") or "") > (best[True][1].get("retrieved_at") or ""):
        return None
    return best[True]


def changed(root: Path | None = None) -> list[dict]:
    """Downloads whose layout or units changed: the held-back ones, and the others for NOTE_DAYS."""
    recent = (datetime.now(timezone.utc) - timedelta(days=NOTE_DAYS)).isoformat()
    out = []
    for sid, e in sorted(_read(changes_path(root)).items()):
        waiting = _held_manifest(sid, root) if e.get("held") else None
        held = bool(waiting and waiting[1]["vintage"] == e.get("vintage"))
        if e.get("held") and not held:
            continue  # let through, or a newer download is fine
        if held or (not e.get("seen") and (e.get("at") or "") >= recent):
            out.append({**e, "source_id": sid, "held": held})
    return sorted(out, key=lambda e: (not e["held"], e["source_id"]))


def let_through(source_id: str, root: Path | None = None) -> dict:
    """Use a held-back download after all: the next build reads it."""
    found = _held_manifest(source_id, root)
    if not found:
        raise ValueError(f"no download of {source_id} is held back")
    path, data = found
    local.save_json(path, {**data, "held": None}, indent=2)
    record_change(source_id, None, root)
    return {"source_id": source_id, "vintage": data["vintage"]}


def mark_seen(source_id: str, root: Path | None = None) -> dict:
    """Take a changed layout that was not held back off the list."""
    with _LOCK:
        data = _read(changes_path(root))
        if source_id not in data or data[source_id].get("held"):
            raise ValueError(f"no changed layout of {source_id} to put away")
        data[source_id]["seen"] = True
        local.save_json(changes_path(root), data, indent=1)
    return {"source_id": source_id, "seen": True}


def plain_period(iso: str, freq: str) -> str:
    """2025-12-01 as a reader says it: December 2025, Q4 2025, 2025."""
    d = date.fromisoformat(iso[:10])
    if freq == "A":
        return str(d.year)
    if freq == "Q":
        return f"Q{(d.month - 1) // 3 + 1} {d.year}"
    return d.strftime("%d %B %Y").lstrip("0") if freq == "D" else d.strftime("%B %Y")


def looks_like_index(unit: str | None) -> bool:
    """Index numbers and constant prices are rebased now and then: every value moves by one factor, rightly."""
    return bool(re.search(r"\bindex\b|=\s*100|\bconstant\b|\breal\b|\bprices of\b|\b(19|20)\d\d\b", unit or "", re.IGNORECASE))
