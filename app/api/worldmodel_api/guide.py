"""The Source guide: for each source, what it is, how it is fetched and what we keep from it.

Put together from what is already recorded: the contract's source list (licence, cadence,
docs link) and API register (keys, limits), the data side's record of how each source is
fetched (fetch_methods.json), the addresses its downloads used (addresses.json), and the
warehouse itself (the tables a source fills, their columns with meanings and units from
worldmodel_contract.columns, and example rows). Nothing here is typed in per source.
"""

from __future__ import annotations

import json
import re

from worldmodel_contract import catalogue, columns, local
from worldmodel_contract.schema import TABLES

# Tables that describe the sources rather than hold their data, and views of other tables.
SKIP = {"indicator_sources", "sources", "vintages", "series", "series_filled", "aggregates", "estimates"}
EXAMPLES = 5


def _json(path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _state() -> dict:
    from worldmodel_contract import fetch_methods as fm
    return (fm.read_state().get("sources") or {})


def _addresses() -> dict:
    return (_json(local.home() / "warehouse" / "addresses.json").get("sources") or {})


def _facts(sid: str) -> dict:
    """What the data side read from the connector's code (warehouse/guide.json), if written."""
    return ((_json(local.home() / "warehouse" / "guide.json").get("sources") or {}).get(sid) or {})


def _profile(sid: str) -> dict:
    """The data side's profile of the files the source's latest vintage downloaded, if made."""
    if not re.fullmatch(r"[a-z0-9_]{1,64}", sid):
        return {}
    return _json(local.home() / "warehouse" / "guide" / f"{sid}.json")


def _keys() -> dict[str, dict]:
    return {k["source"]: k for k in catalogue.api_keys()}


def source_tables(cur) -> list[str]:
    have = {r[0] for r in cur.execute("SELECT table_name FROM information_schema.columns WHERE column_name = 'source_id'").fetchall()}
    return [t for t in TABLES if t in have and t not in SKIP]


_COUNTS: dict[str, dict[str, dict[str, int]]] = {}


def counts(core) -> dict[str, dict[str, int]]:
    """Rows per source per table, worked out once per build."""
    build = str(core.warehouse.current().path)
    if build not in _COUNTS:
        cur = core.warehouse.cursor()
        out: dict[str, dict[str, int]] = {}
        for t in source_tables(cur):
            for sid, n in cur.execute(f'SELECT source_id, count(*) FROM "{t}" GROUP BY 1').fetchall():
                out.setdefault(sid, {})[t] = n
        _COUNTS.clear()
        _COUNTS[build] = out
    return _COUNTS[build]


def how(sid: str, state: dict, keys: dict) -> str:
    """download, api, key, pages, file or computed."""
    e = state.get(sid) or {}
    if sid in ("worldmodel", "map_layers", "notable") or sid.endswith("_curated"):
        return "computed"
    if "site" not in (e.get("can") or ["site"]):
        return "file"
    k = e.get("kind")
    if k == "pages":
        return "pages"
    if k == "api" or (keys.get(sid) or {}).get("needs_key"):
        return "key"
    return "download"


HOW_LABELS = {"download": "Download or open API", "key": "API with a key", "pages": "Reads web pages",
              "file": "Your file", "computed": "Made by the app", "live": "Live feed"}


OTHER = "Everything else"  # a source with no subject yet (source_subjects.yaml)


def listing(core) -> dict:
    meta, about = catalogue.sources(), catalogue.source_subjects()
    state, keys, n = _state(), _keys(), counts(core)
    latest = {r[0]: r[1] for r in core.warehouse.cursor().execute(
        "SELECT source_id, retrieved_at FROM vintages WHERE is_latest").fetchall()}
    out = []
    for sid, s in meta.items():
        if s.status != "active":
            continue
        rows = n.get(sid, {})
        out.append({"source_id": sid, "name": s.name, "short_name": s.short_name, "publisher": s.publisher, "subject": about.get(sid, OTHER),
                    "how": how(sid, state, keys), "tables": sorted(rows, key=lambda t: -rows[t]), "rows": sum(rows.values()),
                    "fetched": str(latest[sid]) if sid in latest else None, "cadence": s.cadence, "licence": s.licence,
                    "needs_key": bool((keys.get(sid) or {}).get("needs_key"))})
    out += [{"source_id": k["source"], "name": k["name"], "short_name": k["name"], "publisher": "", "subject": about.get(k["source"], OTHER), "how": "live",
             "tables": [], "rows": 0, "fetched": None, "cadence": LIVE_CADENCE, "licence": k.get("licence") or "",
             "needs_key": bool(k.get("needs_key"))} for k in live_feeds().values()]
    out.sort(key=lambda r: r["name"].lower())
    return {"labels": HOW_LABELS, "subjects": list(dict.fromkeys([*about.values(), OTHER])), "sources": out}


LIVE_CADENCE = "Live: read while you use the page it feeds"


def live_feeds() -> dict[str, dict]:
    """Services the app asks while you use it (ships and planes now, cameras, schedules, weather, the
    AI's web search): not in the source list, since a refresh never downloads them. Those with a key are
    in the API register; free ones with no key only in feed_docs.yaml."""
    meta = catalogue.sources()
    out = {k["source"]: k for k in catalogue.api_keys() if k["source"] not in meta and k.get("status") == "active"}
    # Free services with no key are written up only in feed_docs.yaml, with their own name and site.
    for sid, e in catalogue.feed_docs().items():
        if sid not in out and sid not in meta and e.get("name"):
            out[sid] = {"source": sid, "name": e["name"], "env": [], "needs_key": False, "signup": None,
                        "site": e.get("site"), "unlocks": e.get("unlocks"), "limits": e.get("limits"),
                        "licence": e.get("licence"), "status": "active"}
    return out


def _live_detail(k: dict) -> dict:
    sid = k["source"]
    return {
        "source": {"id": sid, "name": k["name"], "short_name": k["name"], "publisher": "", "url": k.get("site") or k.get("signup") or "",
                   "licence": k.get("licence") or "", "licence_url": "", "cadence": LIVE_CADENCE, "attribution": "", "standing": None,
                   "docs_url": k.get("docs_url") or ""},
        "how": "live", "how_label": HOW_LABELS["live"], "manual_folder": None, "unlocks": k.get("unlocks"),
        "fetch": {"can": [], "method": None, "last_error": None},
        "api": {"name": k["name"], "env": k.get("env") or [], "needs_key": bool(k.get("needs_key")), "signup": k.get("signup"),
                "how_to_get": k.get("how"), "limits": k.get("limits")},
        "addresses": [], "code": {}, "profile": {}, "vintages": [], "tables": [], "rows": 0,
        "explain": catalogue.feed_docs().get(sid) or None,
    }


def _columns(cur, table: str, sid: str) -> list[dict]:
    cols = list(TABLES[table].columns)
    counted = ", ".join('count("' + c + '")' for c in cols)
    filled = cur.execute(f'SELECT {counted} FROM "{table}" WHERE source_id = ?', [sid]).fetchone()
    out = []
    for c, k in zip(cols, filled):
        meaning, unit = columns.note(table, c)
        out.append({"name": c, "type": TABLES[table].columns[c], "meaning": meaning, "unit": unit, "filled": int(k)})
    return out


def _examples(cur, table: str, sid: str, cols: list[str]) -> list[dict]:
    shown = [c for c in cols if c not in ("geojson", "grid", "source_id", "vintage")]
    if not shown:
        return []
    sel = ", ".join(f'"{c}"' for c in shown)
    rel = cur.execute(f'SELECT * FROM (SELECT {sel} FROM "{table}" WHERE source_id = ? LIMIT 5000) '
                      f'ORDER BY random() LIMIT {EXAMPLES}', [sid])
    out = []
    for r in rel.fetchall():
        row = {}
        for c, v in zip(shown, r):
            s = v if isinstance(v, (int, float, bool)) or v is None else str(v)
            row[c] = s[:120] + "…" if isinstance(s, str) and len(s) > 120 else s
        out.append(row)
    return out


def detail(core, sid: str) -> dict | None:
    meta = catalogue.sources().get(sid)
    if meta is None:
        live = live_feeds().get(sid)
        return _live_detail(live) if live else None
    state, keys = _state(), _keys()
    cur = core.warehouse.cursor()
    n = counts(core).get(sid, {})
    tables = []
    for t in sorted(n, key=lambda t: -n[t]):
        cols = _columns(cur, t, sid)
        used = [c["name"] for c in cols if c["filled"]]
        entry = {"table": t, "description": TABLES[t].description, "rows": n[t], "columns": cols,
                 "examples": _examples(cur, t, sid, used)}
        if t == "observations":
            entry["indicators"] = [dict(zip(("indicator_id", "name", "unit", "series", "agg_method", "first_year", "last_year",
                                             "places", "rows"), r)) for r in cur.execute("""
                SELECT o.indicator_id, i.name, i.unit, any_value(s.series), i.agg_method,
                    min(year(o.period_start)), max(year(o.period_start)), count(DISTINCT o.entity_id), count(*)
                FROM observations o JOIN vintages v USING (source_id, vintage)
                LEFT JOIN indicators i USING (indicator_id)
                LEFT JOIN indicator_sources s ON s.indicator_id = o.indicator_id AND s.source_id = o.source_id
                WHERE o.source_id = ? AND v.is_latest GROUP BY o.indicator_id, i.name, i.unit, i.agg_method
                ORDER BY i.name LIMIT 2000""", [sid]).fetchall()]
        tables.append(entry)
    vint = cur.execute("SELECT vintage, release, retrieved_at, origin, row_count FROM vintages WHERE source_id = ? "
                       "ORDER BY retrieved_at DESC LIMIT 12", [sid]).fetchall()
    key = keys.get(sid) or {}
    e = state.get(sid) or {}
    return {
        "source": {k: getattr(meta, k) for k in ("id", "name", "short_name", "publisher", "url", "licence", "licence_url",
                                                  "cadence", "attribution", "standing", "docs_url")},
        "how": how(sid, state, keys), "how_label": HOW_LABELS[how(sid, state, keys)],
        "unlocks": key.get("unlocks"),
        "manual_folder": f"var\\manual\\{sid}" if meta.manual or "file" in (e.get("can") or []) else None,
        "fetch": {"can": e.get("can") or [], "method": e.get("auto"), "last_error": e.get("last_error")},
        "api": {"name": key.get("name"), "env": key.get("env") or [], "needs_key": bool(key.get("needs_key")),
                "signup": key.get("signup"), "how_to_get": key.get("how"), "limits": key.get("limits")},
        "addresses": (_addresses().get(sid) or {}).get("urls") or [],
        "code": _facts(sid),
        "profile": _profile(sid),
        "vintages": [dict(zip(("vintage", "release", "retrieved_at", "origin", "rows"), map(lambda x: x if isinstance(x, (int, float)) or x is None else str(x), r)))
                     for r in vint],
        "tables": tables,
        "rows": sum(n.values()),
        "explain": catalogue.feed_docs().get(sid) or None,
    }


def markdown(core, only: str | None = None) -> str:
    """The guide as one Markdown document (every source, or one)."""
    ids = [only] if only else [r["source_id"] for r in listing(core)["sources"]]
    out = ["# Source guide", ""]
    for sid in ids:
        d = detail(core, sid)
        if not d:
            continue
        s = d["source"]
        out += [f"## {s['name']} (`{sid}`)", "", f"{s['publisher']}. {d['how_label']}. Updates: {s['cadence']}. "
                f"Licence: {s['licence']}.", ""]
        if s["url"]:
            out.append(f"- Site: {s['url']}")
        if s["docs_url"]:
            out.append(f"- Official docs: {s['docs_url']}")
        if d["api"]["env"]:
            out.append(f"- Key in .env: {', '.join(d['api']['env'])}")
        if d["api"]["limits"]:
            out.append(f"- Limits: {d['api']['limits']}")
        for u in d["addresses"]:
            out.append(f"- Address: {u}")
        out.append("")
        e = d.get("explain") or {}
        if e:
            out += ["### How it works", "", e["explain"], ""]
            out += [f"- {k}: {e[k]}" for k in ("ask", "sign_in") if e.get(k)]
            out.append("")
            for m in e.get("messages") or []:
                out += [f"#### {m['name']}", "", m.get("about") or "", ""]
                if m.get("sample"):
                    out += ["```json", m["sample"].rstrip(), "```", ""]
                if m.get("fields"):
                    out += ["| Field | What it holds | Unit | Example |", "|---|---|---|---|"]
                    out += [f"| {n} | {w} | {u} | {x} |" for n, w, u, x in m["fields"]]
                    out.append("")
        for t in d["tables"]:
            out += [f"### {t['table']} ({t['rows']:,} rows)", "", "| Column | Type | Meaning | Unit |", "|---|---|---|---|"]
            out += [f"| {c['name']} | {c['type']} | {c['meaning']} | {c['unit']} |" for c in t["columns"] if c["filled"]]
            out.append("")
            for i in (t.get("indicators") or [])[:200]:
                out.append(f"- {i['name']} (`{i['indicator_id']}`, {i['unit']}): {i['first_year']}-{i['last_year']}, {i['places']} places")
            out.append("")
    return "\n".join(out)
