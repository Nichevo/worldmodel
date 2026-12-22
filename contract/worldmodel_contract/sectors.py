"""Sectors: one industry across the globe, followed stage by stage (sectors.yaml).

Shared by the pipeline (which sums trade by stage and reads production) and the app
(which draws the pages). Indicator ids for a stage `s`:

    sx_<s>     exports, US$ (entity = exporter; breakdown "partner=<importer>" per route)
    sxq_<s>    exports, tonnes (the same shape)
    sm_<s>     imports, US$ (entity = importer; totals only)
    smq_<s>    imports, tonnes
    sp_<s>     production, in the stage's unit (FAOSTAT, World Mining Data, USGS)
    sr_<s>     reserves (USGS), for mined stages
    tgx_<cc>   exports of HS chapter cc, US$ (By country view); tgm_<cc> imports
    price_<p>  World Bank Pink Sheet price p (entity "world", monthly)
"""

from __future__ import annotations

import copy
from functools import lru_cache

from worldmodel_contract import catalogue

TRADE_UNIT = "US dollars"
PARTNER = "partner="


@lru_cache
def _data() -> dict:
    return catalogue._yaml("sectors.yaml")


def sectors() -> list[dict]:
    return _data()["sectors"]


def sector(sector_id: str) -> dict | None:
    return next((s for s in sectors() if s["id"] == sector_id), None)


def groups() -> dict[str, str]:
    return _data()["groups"]


def chapters() -> dict[str, str]:
    return {str(k).zfill(2): v for k, v in _data()["chapters"].items()}


def prices() -> dict[str, str]:
    """Pink Sheet price id -> the column heading it is read from."""
    return _data()["sector_prices"]


def price_indexes() -> dict[str, list[str]]:
    """Pink Sheet group index id -> the headings or codes its column may carry."""
    return _data().get("price_indexes", {})


def price_board() -> list[dict]:
    """The Sectors overview's price board, group by group."""
    return _data().get("price_board", [])


def local_prices() -> list[dict]:
    """The same thing priced in different places: id, name, places {Pink Sheet id: place}, also [ids]."""
    return _data().get("local_prices", [])


def local_group(pid: str) -> dict | None:
    """The local price group a price indicator (price_<p>) belongs to or opens, if any."""
    p = pid.removeprefix("price_")
    return next((g for g in local_prices() if p in g["places"] or p in g.get("also", [])), None)


def price_ids(s: dict) -> list[str]:
    """A sector's price indicators: its Pink Sheet prices, then any other series it names."""
    return [f"price_{p}" for p in s.get("prices", [])] + list(s.get("price_series", []))


# Ways of making it (sector_routes.yaml): the rows of facts every route may give, in order.
FACTS = {
    "start": "Starts from", "chemicals": "Chemicals", "time": "How long it takes",
    "recovered": "How much is recovered", "gives": "Also gives", "leaves": "Leaves behind",
    "cost": "Cost to build", "where": "Where",
}
STEP_PARTS = ("in", "energy", "time", "out", "watch")


@lru_cache
def _routes() -> dict[str, list[dict]]:
    """Route sets by sector: a file key is the sector id, or "<sector>/<name>" for a second set
    on another step (copper/mining), in file order."""
    out: dict[str, list[dict]] = {}
    for key, r in (catalogue._yaml("sector_routes.yaml") or {}).items():
        out.setdefault(str(key).split("/")[0], []).append({**r, "key": str(key)})
    return out


def _future_names() -> dict[str, str]:
    return {f["id"]: f["name"] for f in catalogue.inventions()["future"]}


def routes(sector_id: str) -> list[dict]:
    """The sets of ways a sector's steps are made (one per step at most), with what each needs.
    A method still being researched may name expected inventions (inventions.yaml future ids),
    given here with their names so the card can link to them."""
    names = _future_names()
    out = []
    for r in _routes().get(sector_id, []):
        research = [{**x, "inventions": [{"id": i, "name": names[i]} for i in x.get("inventions", []) if i in names]}
                    for x in r.get("research", [])]
        out.append({**r, "fact_names": FACTS, **({"research": research} if "research" in r else {})})
    return out


def research_for_invention(fid: str) -> list[dict]:
    """The sector methods still being researched that lead towards one expected invention."""
    by_id = {s["id"]: s for s in sectors()}
    out = []
    for sid, sets in _routes().items():
        s = by_id.get(sid)
        if not s:
            continue
        stages = {st["id"]: st["name"] for st in s["stages"]}
        for r in sets:
            for x in r.get("research", []):
                if fid in x.get("inventions", []):
                    out.append({"sector": sid, "sector_name": s["name"], "stage": r.get("at"),
                                "stage_name": stages.get(r.get("at"), ""), "title": r.get("title", ""),
                                "name": x["name"], "ready": x["ready"], "line": x["line"]})
    return out


HARD = ("low", "med", "high")
NEED = ("must", "opt", "no")
READY = ("lab", "pilot", "demo", "early")  # how far a method still being researched has got


def _validate_set(sid: str, s: dict, r: dict) -> list[str]:
    problems = []
    name = r["key"]
    if r.get("at") not in {st["id"] for st in s["stages"]}:
        problems.append(f"sector routes: {name} stage {r.get('at')} unknown")
    needs = r.get("needs") or {}
    ids = set()
    steps: dict[str, int] = {}
    for rt in r.get("list", []):
        ids.add(rt["id"])
        steps[rt["id"]] = len(rt.get("steps", []))
        if rt.get("end", "result") not in ("result", "then"):
            problems.append(f"sector routes: {name}.{rt['id']} end must be result or then")
        for k, v in (rt.get("needs") or {}).items():
            if k not in needs:
                problems.append(f"sector routes: {name}.{rt['id']} need {k} not in the set's needs")
            if set(v) - {"rate", "say", "num", "tone"} or not 0 <= int(v.get("rate", -1)) <= 5:
                problems.append(f"sector routes: {name}.{rt['id']} need {k} must have rate 0 to 5, say, num (and tone)")
        for k in rt.get("facts") or {}:
            if k not in FACTS:
                problems.append(f"sector routes: {name}.{rt['id']} fact {k} unknown")
        if not 1 <= int(rt.get("colour", 1)) <= 4:
            problems.append(f"sector routes: {name}.{rt['id']} colour must be 1 to 4")
        for st in rt.get("steps", []):
            extra = set(st) - {"name", "note", "what", "col", "span", *STEP_PARTS}
            if extra:
                problems.append(f"sector routes: {name}.{rt['id']} step {st.get('name')} has unknown parts {sorted(extra)}")
    for ln in r.get("links", []):
        for end in (ln["from"], ln["to"]):
            rid, _, n = str(end).partition(".")
            if rid not in ids or not n.isdigit() or not 1 <= int(n) <= steps[rid]:
                problems.append(f"sector routes: {name} link end {end} unknown")
    m = r.get("machines")
    if m:
        sizes = m.get("sizes") or []
        for row in m.get("rows", []):
            if row.get("hard") and row["hard"][0] not in HARD:
                problems.append(f"sector routes: {name} machine {row['name']} hard must start with one of {HARD}")
            need = row.get("need") or []
            if need and (len(need) != len(sizes) or any(n[0] not in NEED for n in need)):
                problems.append(f"sector routes: {name} machine {row['name']} needs one [{'|'.join(NEED)}, text] per size")
    # flow-style YAML splits an unquoted "a, b" into a stray key: catch it in the small mappings
    shapes = [("result", [r.get("result")], {"name", "note"}), ("then", [r.get("then")], {"name", "note"}),
              ("why", r.get("why", []), {"title", "text"}),
              ("lists", [i for li in r.get("lists", []) for i in li.get("items", [])], {"lead", "text"}),
              ("before", (r.get("before") or {}).get("tiles", []), {"big", "text"}),
              ("countries", (r.get("countries") or {}).get("rows", []), {"c", "split", "size", "note"}),
              ("country parts", (r.get("countries") or {}).get("parts", []), {"name", "colour", "data"})]
    for part, items, keys in shapes:
        for it in items:
            if it and set(it) - keys:
                problems.append(f"sector routes: {name} {part} has unknown parts {sorted(set(it) - keys)} (quote text with commas)")
    for x in r.get("research", []):
        if x.get("ready") not in READY or not x.get("name") or not x.get("line"):
            problems.append(f"sector routes: {name} research {x.get('name')} needs name, line and ready ({'|'.join(READY)})")
        extra = set(x) - {"name", "aka", "ready", "line", "promise", "catch", "who", "when", "inventions"}
        for i in x.get("inventions", []):
            if i not in _future_names():
                problems.append(f"sector routes: {name} research {x.get('name')} links to unknown invention {i}")
        if extra:
            problems.append(f"sector routes: {name} research {x.get('name')} has unknown parts {sorted(extra)}")
    c = r.get("countries")
    if c:
        n = len(c.get("parts", []))
        ents = catalogue.entities()
        for row in c.get("rows", []):
            if row["c"] not in ents:
                problems.append(f"sector routes: {name} country {row['c']} unknown")
            if len(row["split"]) != n or abs(sum(row["split"]) - 100) > 1:
                problems.append(f"sector routes: {name} country {row['c']} split must have {n} parts adding to 100")
        if sum(1 for p in c.get("parts", []) if not p.get("data")) > 1 and any(p.get("data") for p in c.get("parts", [])):
            problems.append(f"sector routes: {name} countries: at most one part may go without data (it is the rest)")
        size = c.get("size")
        if size is not None and (not isinstance(size, dict) or not size.get("unit") or set(size) - {"data", "unit", "per"}):
            problems.append(f"sector routes: {name} countries size needs unit (and may have data, per)")
        if c.get("world") and (len(c["world"]) != n or abs(sum(c["world"]) - 100) > 1):
            problems.append(f"sector routes: {name} world split must have {n} parts adding to 100")
    return problems


@lru_cache
def _explain_file() -> dict:
    return catalogue._yaml("sector_explain.yaml") or {}


def _explain() -> dict[str, dict]:
    return {str(k): v for k, v in (_explain_file().get("sectors") or {}).items()}


def glossary() -> list[dict]:
    """Words used across the sector pages, each with a plain meaning (sector_explain.yaml glossary)."""
    return list(_explain_file().get("glossary") or [])


LEVEL = ("low", "med", "high")  # how hard a "what if" would hit


def explain(sector_id: str) -> dict | None:
    """The plain-words explainer for a sector (sector_explain.yaml): a "Start here" summary,
    jargon with its meaning, everyday comparisons, what's in the price, the sectors it needs and
    feeds, "what if" cards, and jobs and emissions. Linked sectors carry their names."""
    e = _explain().get(sector_id)
    if e is None:
        return None
    by = {s["id"]: s["name"] for s in sectors()}
    link = lambda xs: [{**x, "sector_name": by.get(x.get("sector", ""), "")} for x in xs or []]
    # the shared glossary words that this sector's own texts use, after its own terms
    own = {t["term"].lower() for t in e.get("terms", [])}
    text = " ".join(str(v) for v in e.values()).lower() + " " + " ".join(
        f"{r.get('summary', '')} {' '.join(m.get('line', '') for m in r.get('list', []))}" for r in routes(sector_id)).lower()
    shared = [g for g in glossary() if g["term"].lower() not in own and g["term"].lower() in text]
    return {**e, "terms": list(e.get("terms", [])) + shared, "needs": link(e.get("needs")), "into": link(e.get("into")),
            "whatif": [{**w, "links": [{"sector": i, "name": by[i]} for i in w.get("sectors", []) if i in by]} for w in e.get("whatif", [])]}


def explained() -> list[str]:
    return list(_explain())


def _validate_explain() -> list[str]:
    problems = []
    for g in glossary():
        if set(g) != {"term", "text"}:
            problems.append(f"sector explain: glossary {g} needs term and text (quote text with commas)")
    ids = {s["id"] for s in sectors()}
    keys = {"what", "why", "who", "nz", "terms", "scale", "price", "needs", "into", "whatif", "jobs", "emissions"}
    for sid, e in _explain().items():
        if sid not in ids:
            problems.append(f"sector explain: {sid} is not a sector")
            continue
        for k in set(e) - keys:
            problems.append(f"sector explain: {sid} has unknown part {k}")
        for k in ("what", "why", "who", "nz"):
            if not isinstance(e.get(k), str) or not e.get(k):
                problems.append(f"sector explain: {sid} needs {k}")
        for t in e.get("terms", []):
            if set(t) != {"term", "text"}:
                problems.append(f"sector explain: {sid} term {t} needs term and text (quote text with commas)")
        for x in (e.get("needs") or []) + (e.get("into") or []):
            if not x.get("name") or set(x) - {"name", "sector", "note"}:
                problems.append(f"sector explain: {sid} link {x} needs name (sector, note optional)")
            if x.get("sector") and x["sector"] not in ids:
                problems.append(f"sector explain: {sid} links to unknown sector {x['sector']}")
        pr = e.get("price")
        if pr:
            if not pr.get("title") or not pr.get("parts") or set(pr) - {"title", "total", "parts", "note", "source"}:
                problems.append(f"sector explain: {sid} price needs title and parts")
            for pt in pr.get("parts", []):
                if not pt.get("name") or not isinstance(pt.get("share"), (int, float)) or set(pt) - {"name", "value", "share"}:
                    problems.append(f"sector explain: {sid} price part {pt} needs name and share")
            tot = sum(pt.get("share", 0) for pt in pr.get("parts", []))
            if pr.get("parts") and not 95 <= tot <= 105:
                problems.append(f"sector explain: {sid} price shares add to {tot}, not 100")
        for w in e.get("whatif", []):
            if not w.get("title") or not w.get("text") or w.get("level") not in LEVEL or set(w) - {"title", "text", "level", "sectors"}:
                problems.append(f"sector explain: {sid} what-if {w.get('title')} needs title, text and level ({'|'.join(LEVEL)})")
            for i in w.get("sectors", []):
                if i not in ids:
                    problems.append(f"sector explain: {sid} what-if links to unknown sector {i}")
    return problems


@lru_cache
def _elements_file() -> dict:
    return catalogue._yaml("sector_elements.yaml") or {}


def elements(sector_id: str) -> dict | None:
    """The elements inside a sector, one row each (sector_elements.yaml), for families of metals
    such as the 17 rare earths: groups, export rules, rows, things true of all, figures we have."""
    e = _elements_file().get(sector_id)
    return copy.deepcopy(e) if e else None


def element_prices() -> dict[str, str]:
    """Price indicator id -> element symbol, for every sector's elements."""
    return {x["price"]: x["sym"] for e in _elements_file().values() for x in e.get("elements", []) if x.get("price")}


ELEMENT_KEYS = {"sym", "z", "name", "group", "group_note", "what", "uses", "from", "rule", "watch", "magnet", "more", "price"}


def _validate_elements() -> list[str]:
    problems = []
    ids = {s["id"] for s in sectors()}
    for sid, e in _elements_file().items():
        if sid not in ids:
            problems.append(f"sector elements: {sid} is not a sector")
        groups_ = {g["key"] for g in e.get("groups", [])}
        rules = {r["key"] for r in e.get("rules", [])}
        if not e.get("title") or not e.get("elements"):
            problems.append(f"sector elements: {sid} needs title and elements")
        seen = set()
        for x in e.get("elements", []):
            name = x.get("name", "?")
            for k in set(x) - ELEMENT_KEYS:
                problems.append(f"sector elements: {sid} {name} has unknown part {k}")
            for k in ("sym", "z", "name", "group", "what", "uses", "from", "rule", "watch"):
                if x.get(k) in (None, ""):
                    problems.append(f"sector elements: {sid} {name} needs {k}")
            if x.get("group") not in groups_:
                problems.append(f"sector elements: {sid} {name} group {x.get('group')} unknown")
            if x.get("rule") not in rules:
                problems.append(f"sector elements: {sid} {name} rule {x.get('rule')} unknown")
            if x.get("sym") in seen:
                problems.append(f"sector elements: {sid} {x.get('sym')} listed twice")
            seen.add(x.get("sym"))
            if x.get("price") and not str(x["price"]).startswith("ree_price_"):
                problems.append(f"sector elements: {sid} {name} price {x['price']} must be a ree_price_ indicator")
        for k in ("common", "figures"):
            for c in e.get(k, []):
                if set(c) != {"title", "text"}:
                    problems.append(f"sector elements: {sid} {k} {c} needs title and text")
    return problems


def _validate_routes() -> list[str]:
    problems = []
    for sid, sets in _routes().items():
        s = sector(sid)
        if s is None:
            problems.append(f"sector routes: {sid} is not a sector")
            continue
        at = [r.get("at") for r in sets]
        if len(at) != len(set(at)):
            problems.append(f"sector routes: {sid} has two sets on one step")
        for r in sets:
            problems += _validate_set(sid, s, r)
    return problems


# Grades and the plants that can use them (sector_grades.yaml), keyed like the route sets.
FITS = ("good", "mid", "bad")


@lru_cache
def _grades() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for key, g in (catalogue._yaml("sector_grades.yaml") or {}).items():
        out.setdefault(str(key).split("/")[0], []).append({**g, "key": str(key)})
    return out


def in_box(g: dict, box: dict) -> bool:
    """Whether a grade lies inside a plant's box (a one-axis set has no y)."""
    x0, x1 = box["x"]
    if not x0 <= g["x"] <= x1:
        return False
    if "y" in box and g.get("y") is not None:
        y0, y1 = box["y"]
        return y0 <= g["y"] <= y1
    return True


def grades(sector_id: str) -> list[dict]:
    """A sector's grade sets: the named grades of its raw material and the kinds of plant that
    can use each (each plant lists the grade ids inside its box)."""
    out = []
    for g in _grades().get(sector_id, []):
        plants = [{**p, "takes": [x["id"] for x in g["grades"] if in_box(x, p["box"])]} for p in g.get("plants", [])]
        out.append({**g, "plants": plants})
    return out


def grade_sectors() -> list[str]:
    return list(_grades())


def _validate_grades() -> list[str]:
    problems = []
    ents = catalogue.entities()
    for sid, sets in _grades().items():
        s = sector(sid)
        if s is None:
            problems.append(f"sector grades: {sid} is not a sector")
            continue
        stages = {st["id"] for st in s["stages"]}
        route_ids = {m["id"] for r in _routes().get(sid, []) for m in r.get("list", [])}
        for g in sets:
            name = g["key"]
            if g.get("at") not in stages:
                problems.append(f"sector grades: {name} stage {g.get('at')} unknown")
            if not g.get("title") or not g.get("summary") or "x" not in g:
                problems.append(f"sector grades: {name} needs title, summary and x")
                continue
            axes = [a for a in ("x", "y") if a in g]
            for a in axes:
                ax = g[a]
                if not ax.get("name") or not isinstance(ax.get("min"), (int, float)) or not isinstance(ax.get("max"), (int, float)) or ax["min"] >= ax["max"]:
                    problems.append(f"sector grades: {name} axis {a} needs name and min < max")
                elif ax.get("log") and ax["min"] <= 0:
                    problems.append(f"sector grades: {name} axis {a} is log, so min must be above 0")
            classes = {c["id"] for c in g.get("classes", [])}
            if not 1 <= len(classes) <= 4 or any(c.get("colour") not in (1, 2, 3, 4) for c in g.get("classes", [])):
                problems.append(f"sector grades: {name} needs 1 to 4 classes with colour 1 to 4")
            ids = set()
            for x in g.get("grades", []):
                gid = x.get("id")
                if gid in ids:
                    problems.append(f"sector grades: {name} grade {gid} twice")
                ids.add(gid)
                if x.get("cls") not in classes:
                    problems.append(f"sector grades: {name} grade {gid} class {x.get('cls')} unknown")
                for a in axes:
                    v = x.get(a)
                    if not isinstance(v, (int, float)) or not g[a]["min"] <= v <= g[a]["max"]:
                        problems.append(f"sector grades: {name} grade {gid} {a} must be a number on the axis")
                for c in x.get("where", []):
                    if c not in ents:
                        problems.append(f"sector grades: {name} grade {gid} country {c} unknown")
                extra = set(x) - {"id", "name", "where", "x", "y", "size", "cls", "note", "year"}
                if extra:
                    problems.append(f"sector grades: {name} grade {gid} has unknown parts {sorted(extra)} (quote text with commas)")
            for p in g.get("plants", []):
                box = p.get("box") or {}
                if any(not (isinstance(box.get(a), list) and len(box[a]) == 2) for a in axes):
                    problems.append(f"sector grades: {name} plant {p.get('id')} box needs [lo, hi] for {', '.join(axes)}")
                if p.get("route") and p["route"] not in route_ids:
                    problems.append(f"sector grades: {name} plant {p.get('id')} route {p['route']} not in {sid}'s route sets")
                extra = set(p) - {"id", "name", "route", "box", "why", "wasteful"}
                if extra:
                    problems.append(f"sector grades: {name} plant {p.get('id')} has unknown parts {sorted(extra)} (quote text with commas)")
            cs = g.get("countries")
            if cs:
                ng, npl = len(cs.get("grade_parts", [])), len(cs.get("plant_parts", []))
                for row in cs.get("rows", []):
                    if row.get("c") not in ents:
                        problems.append(f"sector grades: {name} country {row.get('c')} unknown")
                    if len(row.get("grades", [])) != ng or abs(sum(row.get("grades", [])) - 100) > 1:
                        problems.append(f"sector grades: {name} country {row.get('c')} grades must have {ng} parts adding to 100")
                    if len(row.get("plants", [])) != npl or abs(sum(row.get("plants", [])) - 100) > 1:
                        problems.append(f"sector grades: {name} country {row.get('c')} plants must have {npl} parts adding to 100")
                    if row.get("fit") not in FITS:
                        problems.append(f"sector grades: {name} country {row.get('c')} fit must be one of {FITS}")
            for gid, rows in (g.get("buyers") or {}).items():
                if gid not in ids:
                    problems.append(f"sector grades: {name} buyers for unknown grade {gid}")
                if any(set(r) - {"name", "share"} for r in rows):
                    problems.append(f"sector grades: {name} buyers of {gid} have unknown parts (quote text with commas)")
    return problems


def refineries() -> list[dict]:
    """Refineries outside the US, hand-checked (refineries.yaml)."""
    return list((catalogue._yaml("refineries.yaml") or {}).get("refineries", []))


REFINERY_KINDS = ("simple", "cracking", "deep")


def _validate_refineries() -> list[str]:
    problems = []
    ents = catalogue.entities()
    for r in refineries():
        n = r.get("name")
        if r.get("c") not in ents:
            problems.append(f"refineries: {n} country {r.get('c')} unknown")
        if r.get("kind") not in REFINERY_KINDS or r.get("status") not in ("running", "idle", "closed"):
            problems.append(f"refineries: {n} kind or status unknown")
        if not (-90 <= r.get("lat", 99) <= 90 and -180 <= r.get("lon", 999) <= 180):
            problems.append(f"refineries: {n} lat/lon out of range")
        if r.get("status") == "closed" and not r.get("closed"):
            problems.append(f"refineries: {n} closed needs the year")
    return problems


MINERAL_GROUPS = ("metals", "battery", "chemicals", "fertilizer", "energy")
LEADER_WORDS = {"mine": "mine output", "smelter": "smelter output", "refinery": "refinery output", "plant": "plant output"}


def mineral_leaders(every: bool = False) -> list[dict]:
    """The minerals "Who leads each mineral" shows: {stage, sector, name, what, critical}.
    The hand-picked list first; with every=True also each other mined or refined stage
    whose production comes from USGS or World Mining Data."""
    out, have = [], set()
    for m in _data().get("mineral_leaders", []):
        got = stage(m["stage"])
        if got:
            s, st = got
            out.append({"stage": st["id"], "sector": s["id"], "name": m.get("name") or st["name"].split(" (")[0],
                        "what": m.get("what", ""), "critical": True})
            have.add(st["id"])
    if every:
        for s, st in stages():
            p = st.get("production") or {}
            if st["id"] in have or s["group"] not in MINERAL_GROUPS or not (p.get("usgs") or p.get("wmd")):
                continue
            words = str(p.get("usgs", "")).partition("|")[2].strip().lower()
            what = next((w for w in LEADER_WORDS if w in words), "")
            out.append({"stage": st["id"], "sector": s["id"], "name": st["name"], "what": what, "critical": False})
    return out


def battery() -> dict:
    d = _data()
    return {"materials": d["battery_materials"], "sectors": d["battery_material_sectors"], "rules": d["battery_rules"]}


def stages() -> list[tuple[dict, dict]]:
    """Every (sector, stage), in file order."""
    return [(s, st) for s in sectors() for st in s["stages"]]


def stage(stage_id: str) -> tuple[dict, dict] | None:
    return next(((s, st) for s, st in stages() if st["id"] == stage_id), None)


def stage_unit(st: dict) -> str:
    return st.get("unit") or "tonnes"


def production_indicator(st: dict) -> str | None:
    p = st.get("production") or {}
    if p.get("indicator"):
        return p["indicator"]
    return f"sp_{st['id']}" if p else None


def hs_stage(hs6: str) -> str | None:
    """The stage a 6-digit HS code belongs to (longest matching prefix), or None."""
    return _hs_index().get(hs6[:6]) or _hs_index().get(hs6[:4]) or _hs_index().get(hs6[:2])


@lru_cache
def _hs_index() -> dict[str, str]:
    out: dict[str, str] = {}
    for _, st in stages():
        for code in st.get("hs", []):
            out.setdefault(str(code), st["id"])
    return out


def hs_prefixes() -> list[tuple[str, str]]:
    """(HS prefix, stage id), longest prefixes first, for matching in SQL."""
    return sorted(_hs_index().items(), key=lambda kv: -len(kv[0]))


def concentration(values: list[float]) -> dict:
    """How concentrated supply is: the top-3 share and the Herfindahl-Hirschman index
    (sum of squared percentage shares: under 1,500 unconcentrated, over 2,500 highly)."""
    vals = sorted((v for v in values if v and v > 0), reverse=True)
    total = sum(vals)
    if not total:
        return {"top3": None, "hhi": None, "n": 0}
    shares = [100 * v / total for v in vals]
    return {"top3": round(sum(shares[:3]), 1), "hhi": round(sum(s * s for s in shares)), "n": len(vals)}


def validate() -> list[str]:
    problems = []
    seen: set[str] = set()
    ents = catalogue.entities()
    for s in sectors():
        if s["group"] not in groups():
            problems.append(f"sectors: {s['id']} group {s['group']} unknown")
        for p in s.get("prices", []):
            if p not in prices():
                problems.append(f"sectors: {s['id']} price {p} unknown")
        for p in s.get("price_series", []):
            if not str(p).startswith(("ffpi_", "anz_", "pindex_", "price_")):
                problems.append(f"sectors: {s['id']} price series {p} unknown")
        ids = {st["id"] for st in s["stages"]}
        for st in s["stages"]:
            if st["id"] in seen:
                problems.append(f"sectors: stage {st['id']} appears twice")
            seen.add(st["id"])
            for code in st.get("hs", []):
                if not str(code).isdigit() or len(str(code)) not in (2, 4, 6):
                    problems.append(f"sectors: {st['id']} HS code {code} must be 2, 4 or 6 digits")
        for c in s.get("companies", []):
            if c["step"] not in ids:
                problems.append(f"sectors: {s['id']} company {c['name']} step {c['step']} unknown")
            if c["country"] not in ents:
                problems.append(f"sectors: {s['id']} company {c['name']} country {c['country']} unknown")
    for g in local_prices():
        for p in [*g.get("places", {}), *g.get("also", [])]:
            if p not in prices():
                problems.append(f"sectors: local prices {g['id']} price {p} unknown")
    for m in _data().get("mineral_leaders", []):
        got = stage(m["stage"])
        if not got or not production_indicator(got[1]):
            problems.append(f"sectors: mineral leaders stage {m['stage']} unknown or has no production")
        if m.get("what") and m["what"] not in LEADER_WORDS:
            problems.append(f"sectors: mineral leaders {m['stage']} what {m['what']} unknown")
    for g in price_board():
        for p in g.get("prices", []):
            if p not in prices():
                problems.append(f"sectors: price board {g['id']} price {p} unknown")
        if g.get("sector_group") and g["sector_group"] not in groups():
            problems.append(f"sectors: price board {g['id']} group {g['sector_group']} unknown")
    return problems
