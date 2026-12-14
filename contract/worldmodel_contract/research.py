"""Research notes: studies and the claims they back, by place key (catalogues/research.yaml).

A place key says where a note stands in the app, as dotted parts: forecast.<family>.<input>,
pressure.<id>, condition.<id>, page.<route>.<part>, indicator.<id>, story.<id>, layer.<id>,
term.<glossary id>. A claim is stored once under its main key and may list more keys in `also`.
`notes(keys)` gives, for each key asked, its claim with the studies written out in full.
"""

from __future__ import annotations

import re
import threading
from functools import lru_cache
from pathlib import Path

import yaml

FILE = Path(__file__).parent / "catalogues" / "research.yaml"
KINDS = ("paper", "working paper", "meta-analysis", "book", "report", "dataset", "expert assessment")
SAYS = ("supports", "mixed", "against")
KEY = re.compile(r"^[a-z_]+(\.[A-Za-z0-9_\-/]+)+$")


_read_lock = threading.Lock()


def _data() -> dict:
    """The catalogue, read once: several first asks at once wait for one read instead of each parsing it."""
    with _read_lock:
        return _read()


@lru_cache(maxsize=1)
def _read() -> dict:
    return yaml.safe_load(FILE.read_text(encoding="utf-8")) or {}


def studies() -> dict[str, dict]:
    return {k: {"id": k, **v} for k, v in (_data().get("studies") or {}).items()}


def claims() -> dict[str, dict]:
    return {k: {"key": k, **v} for k, v in (_data().get("claims") or {}).items()}


@lru_cache(maxsize=1)
def _index() -> dict[str, str]:
    """Every place key -> the key its claim is stored under."""
    out: dict[str, str] = {}
    for k, c in claims().items():
        out.setdefault(k, k)
        for a in c.get("also") or []:
            out.setdefault(a, k)
    return out


def keys() -> list[str]:
    return sorted(_index())


def _study_line(ref: dict, s: dict) -> dict:
    return {**{k: s.get(k) for k in ("id", "who", "year", "title", "where", "kind", "url", "doi", "free", "finding",
                                      "numbers", "covers", "caveat", "updated")},
            "says": ref.get("says", "supports"), "note": ref.get("note")}


def note(key: str) -> dict | None:
    """The claim standing at a place key, studies written out, newest first; None when there is none."""
    main = _index().get(key)
    if not main:
        return None
    c = claims()[main]
    st = studies()
    lines = [_study_line(r, st[r["id"]]) for r in c.get("studies") or [] if r.get("id") in st]
    lines.sort(key=lambda s: -(s.get("year") or 0))
    return {"key": key, "main": main, "claim": c.get("claim", ""), "facts": c.get("facts") or [], "studies": lines,
            "ours": c.get("ours")}


def notes(asked: list[str]) -> dict[str, dict]:
    return {k: n for k in asked if (n := note(k))}


def validate() -> list[str]:
    errs: list[str] = []
    st = studies()
    for sid, s in st.items():
        for need in ("who", "year", "title", "where", "kind", "url", "finding", "updated"):
            if not s.get(need):
                errs.append(f"research: study {sid} has no {need}")
        if s.get("kind") and s["kind"] not in KINDS:
            errs.append(f"research: study {sid} kind {s['kind']!r} is not one of {', '.join(KINDS)}")
        if s.get("url") and not str(s["url"]).startswith("https://"):
            errs.append(f"research: study {sid} url must start with https://")
    seen: dict[str, str] = {}
    for k, c in claims().items():
        if not KEY.match(k):
            errs.append(f"research: claim key {k!r} is not a dotted place key")
        if not c.get("claim"):
            errs.append(f"research: claim {k} has no claim")
        if not c.get("studies"):
            errs.append(f"research: claim {k} lists no studies")
        for r in c.get("studies") or []:
            if r.get("id") not in st:
                errs.append(f"research: claim {k} names an unknown study {r.get('id')!r}")
            if r.get("says", "supports") not in SAYS:
                errs.append(f"research: claim {k} says {r.get('says')!r} for {r.get('id')}")
        for a in [k, *(c.get("also") or [])]:
            if a in seen and seen[a] != k:
                errs.append(f"research: place key {a} stands under both {seen[a]} and {k}")
            seen[a] = k
            if a != k and not KEY.match(a):
                errs.append(f"research: also key {a!r} in {k} is not a dotted place key")
    return errs
