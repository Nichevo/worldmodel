"""The query builder: plain words to a query, running it, the CSV, saved queries, areas, history (openquery.py)."""

from __future__ import annotations

from fastapi import Body, HTTPException
from fastapi.responses import Response

from worldmodel_contract import layer_details as layers
from worldmodel_contract import openquery as spec_mod

from worldmodel_api import core, hazards, openquery, querywords, userdata
from worldmodel_api.core import api, rows
from worldmodel_api.routes.maps import _layer_key, _live_layer


def _run(spec: dict, everything: bool = False) -> dict:
    try:
        return openquery.run(rows, spec, _layer_key(), _live_layer, hazards.country_of, everything=everything)
    except openquery.SpecError as exc:
        raise HTTPException(422, str(exc)) from None


@api.get("/query/options")
def query_options():
    """What the Query page offers: the things it can list (map layers with their size, kinds and other
    columns), ways to group, your saved areas and groups, and whether the local AI may help."""
    items = []
    cats: dict[str, list] = {}
    if core._has_table("layer_items"):
        for r in rows("SELECT layer_id, category, count(*) AS n FROM layer_items WHERE category IS NOT NULL "
                      "GROUP BY 1, 2 ORDER BY 1, n DESC"):
            cats.setdefault(r["layer_id"], []).append(r["category"])
        have = {r["layer_id"]: r["n"] for r in rows("SELECT layer_id, count(DISTINCT item_id) AS n FROM layer_items GROUP BY 1")}
    else:
        have = {}
    lines = {r["layer_id"]: r["n"] for r in rows("SELECT layer_id, count(*) AS n FROM geo_features GROUP BY 1")} \
        if core._has_table("geo_features") else {}
    for d in layers.LAYERS:
        if d.kind not in ("stored", "lines"):
            continue
        n = have.get(d.id) if d.kind == "stored" else lines.get(d.id)
        items.append({"id": d.id, "one": d.one, "many": d.many, "count": n or 0, "domain": d.domain,
                      "size": {"label": d.size.label, "unit": d.size.unit, "decimals": d.size.decimals} if d.size else None,
                      "category": d.category[1] if d.category else None, "categories": (cats.get(d.id) or [])[:40],
                      "fields": [{"key": k, "label": lab} for k, lab in d.fields], "kind": d.kind, "note": d.note,
                      "as_of": d.as_of})
    from worldmodel_contract.cities import CITY_INDICATORS
    from worldmodel_contract.schema import EVENT_KINDS
    kinds = [r["kind"] for r in rows("SELECT kind, count(*) AS n FROM events GROUP BY 1 ORDER BY n DESC")] \
        if core._has_table("events") else []
    events = {"kinds": [{"id": k, "label": EVENT_KINDS[k]} for k in kinds if k in EVENT_KINDS],
              "fields": [{"key": k, "label": lab} for k, lab in openquery.EVENTS_LAYER.fields]}
    return {"layers": items, "has_cities": core._has_cities(), "has_regions": core._has_table("subdivisions"), "events": events,
            "city_figures": [{"id": k, "name": v[0], "unit": v[1]} for k, v in CITY_INDICATORS.items()],
            "areas": openquery.areas(), "groups": openquery.your_groups(), "max_rows": spec_mod.MAX_ROWS,
            "ai": bool(userdata.settings().get("query_ai", True)) and bool(userdata.settings().get("ai_enabled", True))}


@api.post("/query/parse")
def query_parse(body: dict = Body(...)):
    """Plain words to a query: {spec, read (what each part was read as), unused (words not placed),
    alternatives (other figures a word could mean), ai (whether the local AI placed any)}."""
    text = str(body.get("text") or "")[:500]
    if not text.strip():
        raise HTTPException(422, "type a question first")
    got = querywords.parse(text, rows, _layer_key(), body.get("ai"))
    try:
        got["spec"] = spec_mod.clean(got["spec"])
    except spec_mod.SpecError as exc:
        raise HTTPException(422, str(exc)) from None
    return got


@api.post("/query/run")
def query_run(body: dict = Body(...)):
    """Run a query: columns, the first rows (up to 5,000), how many there are, what was left out for
    having no figure, notes (old data) and sources. Also kept in the run history."""
    got = _run(body.get("spec") or {})
    if body.get("remember", True):
        openquery.remember(str(body.get("text") or ""), got["spec"], got["total"], got["title"])
    return got


@api.post("/query/csv")
def query_csv(body: dict = Body(...)):
    """Every row of a query as CSV (no 5,000-row limit)."""
    got = _run(body.get("spec") or {}, everything=True)
    return Response(openquery.csv_text(got), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="query.csv"'})


@api.get("/query/history")
def query_history():
    """The last 50 queries you ran, newest first."""
    return list(reversed(openquery.history()))


@api.get("/queries")
def queries_list():
    """Your saved queries."""
    return openquery.saved()


@api.post("/queries")
def queries_add(body: dict = Body(...)):
    """Keep a query: {name, text, spec, group?: {live: true|false, members?: [...]}} (a group: countries only)."""
    try:
        item = openquery.save(_with_members(body))
    except openquery.SpecError as exc:
        raise HTTPException(422, str(exc)) from None
    return item


@api.put("/queries/{query_id}")
def queries_change(query_id: str, body: dict = Body(...)):
    try:
        return openquery.save(_with_members(body), query_id)
    except openquery.SpecError as exc:
        raise HTTPException(422, str(exc)) from None
    except KeyError:
        raise HTTPException(404, "no such saved query") from None


def _with_members(body: dict) -> dict:
    """A frozen group keeps the countries the query lists now."""
    g = body.get("group")
    if g and not g.get("live", True):
        got = _run(body.get("spec") or {}, everything=True)
        body = {**body, "group": {**g, "members": [r["_entity"] for r in got["rows"] if r.get("_entity")]}}
    return body


@api.delete("/queries/{query_id}")
def queries_delete(query_id: str):
    if not openquery.delete(query_id):
        raise HTTPException(404, "no such saved query")
    return {"deleted": query_id}


@api.post("/queries/{query_id}/look")
def queries_look(query_id: str):
    """Run a saved query and say what changed since you last looked (rows added and taken away)."""
    item = next((x for x in openquery.saved() if x["id"] == query_id), None)
    if item is None:
        raise HTTPException(404, "no such saved query")
    got = _run(item["spec"], everything=True)
    ids = [str(r.get("_id")) for r in got["rows"]]
    names = {str(r.get("_id")): r.get("name") or r.get("_id") for r in got["rows"]}
    before = {str(i) for i in ((item.get("seen") or {}).get("ids") or [])}
    change = openquery.mark_seen(query_id, ids)
    gone = [i for i in before if i not in set(ids)]
    got["rows"] = got["rows"][: got["spec"]["limit"]]
    got["shown"] = len(got["rows"])
    got["change"] = {**(change or {}), "added": [names.get(i, i) for i in (change or {}).get("added", [])],
                     "removed": gone[:50]}
    return got


@api.post("/queries/{query_id}/alert")
def queries_alert(query_id: str, body: dict = Body(...)):
    """Switch a saved query's alert on the Briefing on or off: {on: true|false}. Switching it on takes
    a first look, so the alert tells you about changes from now on."""
    try:
        item = openquery.set_alert(query_id, bool(body.get("on")))
    except KeyError:
        raise HTTPException(404, "no such saved query") from None
    if item["alert"] and not item.get("seen"):
        got = _run(item["spec"], everything=True)
        openquery.mark_seen(query_id, [str(r.get("_id")) for r in got["rows"]])
    return {"id": query_id, "alert": item["alert"]}


def alert_cards() -> list[dict]:
    """Briefing cards for saved queries whose rows changed since you last looked (alerts switched on)."""
    from worldmodel_api import briefing
    out = []
    for a in openquery.alert_changes(lambda sp: _run(sp, everything=True), core._build_id()):
        if a.get("error"):
            title, detail = f"Saved query “{a['name']}” no longer runs", a["error"]
        else:
            bits = [f"{len(a['added'])} new" if a["added"] else "", f"{len(a['removed'])} gone" if a["removed"] else ""]
            title = f"Saved query “{a['name']}”: " + ", ".join(b for b in bits if b)
            detail = ("New: " + ", ".join(a["added"][:12]) + ". " if a["added"] else "") + \
                     (f"Now {a['rows']:,} {a['what']}." if a.get("rows") is not None else "")
        out.append(briefing.card("feed", f"query:{a['id']}", title, detail=detail, source="Your saved queries",
                                 href=f"/query?saved={a['id']}", tone="neutral", group="query"))
    return out


@api.get("/queries/changes")
def queries_changes():
    """For each saved query: how many rows it has now and how many came or went since you last looked."""
    out = []
    for item in openquery.saved()[:60]:
        try:
            got = openquery.run(rows, item["spec"], _layer_key(), _live_layer, hazards.country_of, everything=True)
        except openquery.SpecError as exc:
            out.append({"id": item["id"], "error": str(exc)})
            continue
        ids = {str(r.get("_id")) for r in got["rows"]}
        seen = item.get("seen")
        before = set(seen["ids"]) if seen else None
        out.append({"id": item["id"], "rows": len(ids), "what": got["what"]["many"],
                    "added": len(ids - before) if before is not None else None,
                    "removed": len(before - ids) if before is not None else None})
    return out


@api.get("/query/areas")
def query_areas():
    return openquery.areas()


@api.post("/query/areas")
def query_areas_add(body: dict = Body(...)):
    """Keep an area under a name to use in other queries: {name, area}."""
    try:
        return openquery.save_area(str(body.get("name") or ""), body.get("area") or {})
    except openquery.SpecError as exc:
        raise HTTPException(422, str(exc)) from None


@api.delete("/query/areas/{area_id}")
def query_areas_delete(area_id: str):
    if not openquery.delete_area(area_id):
        raise HTTPException(404, "no such area")
    return {"deleted": area_id}
