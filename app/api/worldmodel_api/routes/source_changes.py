"""Sources that change without failing: figures gone quiet and downloads whose layout or units moved
(contract source_changes.py works them out; data/ layout.py compares the downloads)."""

from __future__ import annotations

from fastapi import Body, HTTPException

from worldmodel_contract import catalogue, local, source_changes
from worldmodel_api import guide, userdata
from worldmodel_api.core import api, rows

SHOW_PLACES = 60  # places named per figure; the count is always whole


def _names(table: str, key: str, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    return {r["id"]: r["name"] for r in rows(f"SELECT {key} AS id, name FROM {table} WHERE list_contains(?, {key})", [sorted(ids)])}


def quiet_lines() -> list[dict]:
    """The gone quiet findings in words, for Data status and To do (without sources switched off)."""
    s = userdata.settings()
    if not s.get("quiet_check", True):
        return []
    off = set(filter(None, (s.get("sources_off") or "").split(",")))
    items = [i for i in source_changes.quiet(local.home())["items"] if i["source_id"] not in off]
    sources = {x.id: x.name for x in catalogue.sources().values()}
    figures = _names("indicators", "indicator_id", {m["indicator_id"] for i in items for m in i["members"]})
    instead = _names("indicators", "indicator_id", {x for i in items for x in i.get("instead") or []})
    places = _names("entities", "entity_id", {e for i in items for m in i["members"] for e in m["entities"][:SHOW_PLACES]})
    out = []
    for i in items:
        when = lambda d, f=i["freq"]: source_changes.plain_period(d, f)  # noqa: E731
        members = [{"indicator_id": m["indicator_id"], "name": figures.get(m["indicator_id"], m["indicator_id"]), "last": when(m["last"]),
                    "places": m.get("places"), "stopped": len(m["entities"]), "usual_days": m.get("usual_days"),
                    "entities": [{"id": e, "name": places.get(e, e)} for e in m["entities"][:SHOW_PLACES]]} for m in i["members"]]
        n, last = len(members), when(i["last"])
        what = members[0]["name"] if n == 1 else f"{n} figures"
        if i["kind"] == "part":
            big = max(members, key=lambda m: m["stopped"])
            text = (f"{what} end{'s' if n == 1 else ''} in {last} for {'up to ' if n > 1 else ''}{big['stopped']} of {big['places']} places, "
                    f"such as {', '.join(e['name'] for e in big['entities'][:3])}. The others go on to {when(i['front'])}.")
        elif i["kind"] == "whole":
            text = f"{what} end{'s' if n == 1 else ''} in {last}, later than usual for this source."
        else:
            text = "; ".join(f"{m['name']}: {m['entities'][0]['name']} ends in {m['last']}" for m in members[:4]) \
                + (f"; and {n - 4} more" if n > 4 else "") + f". Other countries go on to {when(i['front'])}."
        out.append({"id": i["id"], "kind": i["kind"], "source_id": i["source_id"], "name": sources.get(i["source_id"], i["source_id"]),
                    "last": last, "text": text, "members": members, "ended": i["ended"], "new": i["new"], "since": i["since"],
                    "why": i.get("why"), "instead": [{"id": x, "name": instead.get(x, x)} for x in i.get("instead") or []]})
    return out


def changed_lines() -> list[dict]:
    names = {x.id: x.name for x in catalogue.sources().values()}
    return [{**c, "name": names.get(c["source_id"], c["source_id"])} for c in source_changes.changed(local.home())]


@api.get("/source-changes")
def source_changes_list():
    """Figures that stopped being updated though their download works, and downloads whose columns or units
    changed (`held`: kept out of the app until let through), with the addresses each source used."""
    used = guide._addresses()
    add = lambda r: {**r, "addresses": (used.get(r["source_id"]) or {}).get("urls") or []}  # noqa: E731
    return {"at": source_changes.quiet(local.home())["at"], "quiet": [add(r) for r in quiet_lines()],
            "changed": [add(r) for r in changed_lines()]}


@api.get("/source-changes/notes")
def source_changes_notes():
    """indicator -> country ("*" for every country) -> where it stops, for the line under a chart."""
    if not userdata.settings().get("quiet_check", True):
        return {}
    return {i: {e: [{**n, "last": source_changes.plain_period(n["last"], n["freq"])} for n in found] for e, found in per.items()}
            for i, per in source_changes.notes(local.home()).items()}


@api.put("/source-changes/ended")
def source_changes_ended(change: dict = Body(...)):
    """{"id", "ended"}: mark a line as really ended (its publisher stopped), so it is not raised again."""
    try:
        return source_changes.set_ended(str(change.get("id") or ""), bool(change.get("ended", True)), local.home())
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@api.post("/source-changes/let-through/{source_id}")
def source_changes_let_through(source_id: str):
    """Use a held-back download after all; the next build (a refresh of that source) reads it."""
    if source_id not in catalogue.sources():
        raise HTTPException(404, f"no source {source_id}")
    try:
        return source_changes.let_through(source_id, local.home())
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@api.post("/source-changes/seen/{source_id}")
def source_changes_seen(source_id: str):
    """Take a changed layout that was not held back off the list."""
    try:
        return source_changes.mark_seen(source_id, local.home())
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
