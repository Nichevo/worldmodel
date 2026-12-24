"""The Connections page: one web of everything the app knows that joins its figures, pages and models.

Nothing here is stored by the pipeline. The web is put together when first asked for after each new
build, from joins that already live elsewhere:

    figure - data area      the domain on each indicator
    figure - source         indicator_sources
    figure - figure         the relationship scan's pairs (moves with, one comes first) and the
                            forecast model's driver graph (driver_graph.yaml)
    figure - event kind     the scan's event effects (how a figure changed in the years after)
    topic, sector,          topics.yaml, sectors.yaml (each stage's trade and production figures and
    invention, episode      its prices), inventions.yaml (spread and related), episodes.yaml (charts)
    page, story, model      connections.yaml (the menu's pages, the stories, the forecast models)
    map layer - source      the layers table
    forecasts               connections.yaml models, plus the projections sources publish (rows with
                            status P) and the crowd questions matched to a figure
    news                    the News tab's kept items (news.py) whose headline names the thing

Every node has an id "<kind>:<id>", for example indicator:tfr, sector:copper, page:/outlook.
"""

from __future__ import annotations

import re
import threading
from collections import Counter, defaultdict
from typing import Callable

from worldmodel_contract import catalogue, crowd
from worldmodel_contract import sectors as sector_defs

Q = Callable[..., list[dict]]

KINDS = {
    "indicator": "Figure", "area": "Data area", "source": "Source", "topic": "Topic", "sector": "Sector",
    "invention": "Invention", "future": "Coming invention", "episode": "Episode", "page": "Page", "story": "Story",
    "model": "Forecast model", "layer": "Map layer", "event": "Kind of event",
}
MIN_COUNTRIES = 30  # the scan's own rule: a link seen in fewer countries is left out unless asked for

_lock = threading.Lock()
_cache: dict = {"build": None, "web": None}


def _safe(q: Q, sql: str, params: list | None = None) -> list[dict]:
    try:
        return q(sql, params or [])
    except Exception:  # noqa: BLE001 - a warehouse without the table answers empty
        return []


def _plain(i: str) -> str | None:
    """A figure id from a catalogue list: long-run series ("long:...") are not figures."""
    return None if not i or str(i).startswith("long:") else str(i)


def href(node: str, indicator: str | None = None) -> str:
    kind, _, ident = node.partition(":")
    if kind == "indicator":
        return f"/indicator/{ident}"
    if kind == "area":
        return f"/connections?id=area:{ident}"
    if kind == "source":
        return f"/guide/{ident}"
    if kind == "topic":
        return f"/topic/{ident}"
    if kind == "sector":
        return f"/sectors/{ident}"
    if kind == "invention":
        return f"/inventions?id={ident}"
    if kind == "future":
        return f"/inventions?tab=next&id={ident}"
    if kind == "episode":
        return f"/episodes/{ident}"
    if kind == "page":
        return ident
    if kind == "story":
        return f"/stories/{ident}"
    if kind == "layer":
        return f"/layers/{ident}"
    if kind == "event":
        return f"/relationships?tab=events&kind={ident}"
    if kind == "model":
        m = next((m for m in catalogue.connections()["models"] if m["id"] == ident), None)
        h = (m or {}).get("href", "/forecasts")
        return h.replace("{indicator}", indicator or "gdp_growth") if indicator or "{indicator}" not in h else h.split("?")[0]
    return "/"


# ----------------------------------------------------------------------------- the web, put together once per build
class Web:
    def __init__(self) -> None:
        self.names: dict[str, str] = {}        # node -> name
        self.detail: dict[str, str] = {}       # node -> a short line under the name
        self.words: dict[str, str] = {}        # node -> lower-case text to search
        self.edges: dict[str, dict[str, str]] = defaultdict(dict)  # node -> {other node: why}
        self.ind: dict[str, dict] = {}         # indicator id -> name, domain, unit, freq, default_on
        self.projections: dict[str, list[str]] = {}  # indicator -> sources publishing future years
        self.crowd: dict[str, list[dict]] = defaultdict(list)  # indicator -> open crowd questions
        self.prices: set[str] = set()
        self.yearly: set[str] = set()

    def node(self, node: str, name: str, detail: str = "", words: str = "") -> None:
        self.names.setdefault(node, name)
        if detail:
            self.detail.setdefault(node, detail)
        self.words[node] = f"{self.words.get(node, '')} {name} {words}".lower()

    def join(self, a: str, b: str, why: str) -> None:
        if a == b or a not in self.names or b not in self.names:
            return
        self.edges[a].setdefault(b, why)
        self.edges[b].setdefault(a, why)


def _put_together(q: Q) -> Web:
    w = Web()
    for r in _safe(q, "SELECT indicator_id, name, domain, unit, frequency, default_on, synonyms FROM indicators"):
        i = r["indicator_id"]
        w.ind[i] = r
        dom = r["domain"] or "other"
        w.node(f"area:{dom}", dom.capitalize(), words=dom)
        w.node(f"indicator:{i}", r["name"] or i, r["unit"] or "", f"{i} {r['synonyms'] or ''}")
        w.join(f"indicator:{i}", f"area:{dom}", "area")
        if r["frequency"] == "A":
            w.yearly.add(i)
    for r in _safe(q, "SELECT source_id, name FROM sources"):
        w.node(f"source:{r['source_id']}", r["name"] or r["source_id"], words=r["source_id"])
    for r in _safe(q, "SELECT indicator_id, source_id FROM indicator_sources"):
        w.join(f"indicator:{r['indicator_id']}", f"source:{r['source_id']}", "source")
    for r in _safe(q, "SELECT DISTINCT indicator_id, source_id FROM series WHERE status = 'P'"):
        w.projections.setdefault(r["indicator_id"], []).append(r["source_id"])
    for r in _safe(q, f"""SELECT indicator_id, title, url, site, chance, closes FROM crowd_questions
                          WHERE indicator_id IS NOT NULL AND indicator_id <> '' AND (status IS NULL OR status = 'open')
                            AND (closes IS NULL OR closes >= current_date)
                            AND (chance IS NULL OR chance BETWEEN {crowd.SURE} AND {1 - crowd.SURE})
                          ORDER BY volume DESC NULLS LAST"""):
        if len(w.crowd[r["indicator_id"]]) < 5:
            w.crowd[r["indicator_id"]].append({"title": r["title"], "url": r["url"], "site": r["site"],
                                               "chance": r["chance"], "closes": str(r["closes"])[:10] if r["closes"] else None})
    for r in _safe(q, "SELECT layer_id, name, source_id, feature_count FROM layers"):
        w.node(f"layer:{r['layer_id']}", r["name"], f"{r['feature_count'] or 0:,} on the map")
        w.join(f"layer:{r['layer_id']}", f"source:{r['source_id']}", "source")

    for t in catalogue.topics():
        w.node(f"topic:{t['id']}", t["name"], "Topic page", t.get("intro", ""))
        for i in t.get("indicators", []):
            w.join(f"topic:{t['id']}", f"indicator:{i}", "topic")
    groups = sector_defs.groups()
    for s in sector_defs.sectors():
        w.node(f"sector:{s['id']}", s["name"], groups.get(s.get("group"), ""), f"{s['id']} {s.get('feeds', '')}")
        for st in s.get("stages", []):
            for pre in ("sx", "sm", "sxq", "smq"):
                w.join(f"sector:{s['id']}", f"indicator:{pre}_{st['id']}", "sector")
            p = sector_defs.production_indicator(st)
            if p:
                w.join(f"sector:{s['id']}", f"indicator:{p}", "sector")
        for pid in sector_defs.price_ids(s):
            w.prices.add(pid)
            w.join(f"sector:{s['id']}", f"indicator:{pid}", "price")
    for pid in w.ind:
        if pid.startswith(("price_", "pindex_", "ffpi_", "anz_")):
            w.prices.add(pid)

    raw = catalogue._yaml("inventions.yaml") or {}
    for i in raw.get("inventions", []):
        y = int(i["year"])
        w.node(f"invention:{i['id']}", i["name"], f"about {-y} BC" if y < 0 else str(y), i.get("what", ""))
        for x in [*(i.get("spread") or []), *(i.get("related") or [])]:
            if _plain(x):
                w.join(f"invention:{i['id']}", f"indicator:{x}", "invention")
    for f in raw.get("future", []):
        rng = f.get("range") or [None, None, None]
        w.node(f"future:{f['id']}", f["name"], f"about {rng[1]}" + (", maybe never" if f.get("maybe_never") else ""), f.get("what", ""))
        for x in f.get("measures") or []:
            if _plain(x):
                w.join(f"future:{f['id']}", f"indicator:{x}", "invention")
    for e in catalogue.episodes().get("episodes", []):
        w.node(f"episode:{e['id']}", e["title"], f"{e.get('start', '')} to {e.get('end', '')}", e.get("summary", ""))
        for x in e.get("charts") or []:
            if _plain(x):
                w.join(f"episode:{e['id']}", f"indicator:{x}", "episode")

    cx = catalogue.connections()
    for p in cx["pages"]:
        w.node(f"page:{p['href']}", p["name"], "Page")
        for a in p.get("areas", []):
            w.node(f"area:{a}", a.capitalize(), words=a)
            w.join(f"page:{p['href']}", f"area:{a}", "page")
        for i in p.get("indicators", []):
            w.join(f"page:{p['href']}", f"indicator:{i}", "page")
    for s in cx["stories"]:
        w.node(f"story:{s['id']}", s["name"], "Story")
        for i in s.get("indicators", []):
            w.join(f"story:{s['id']}", f"indicator:{i}", "story")
    learn = catalogue.learn()
    if any(g.get("indicator") in w.ind for g in learn.get("guess", [])):
        for g in learn.get("guess", []):
            w.join("page:/learn", f"indicator:{g.get('indicator')}", "page")
    for m in cx["models"]:
        w.node(f"model:{m['id']}", m["name"], "Forecast model", m.get("what", ""))
        for i in [*m.get("inputs", []), *m.get("outputs", [])]:
            w.join(f"model:{m['id']}", f"indicator:{i}", "model")
        for a in m.get("areas", []):
            w.join(f"model:{m['id']}", f"area:{a}", "model")
        for la in m.get("layers", []):
            w.join(f"model:{m['id']}", f"layer:{la}", "model")
    for link in (catalogue.driver_graph() or {}).get("links", []):
        w.join(f"indicator:{link['from']}", f"indicator:{link['to']}", "driver")
    return w


def web(q: Q, build: str) -> Web:
    with _lock:
        if _cache["build"] != build or _cache["web"] is None:
            _cache.update(build=build, web=_put_together(q))
        return _cache["web"]


def forget() -> None:
    with _lock:
        _cache.update(build=None, web=None)


# ----------------------------------------------------------------------------- one thing in the middle
def _item(w: Web, node: str, **extra) -> dict:
    kind = node.split(":", 1)[0]
    return {"id": node, "kind": kind, "name": w.names.get(node, node.split(":", 1)[1]), "detail": w.detail.get(node, ""),
            "href": href(node), **extra}


def forecasts_for(w: Web, node: str) -> list[dict]:
    """Every forecast that attaches to a node: models that read or forecast it, published projections,
    the statistical forecast, crowd questions; for an area, sector or layer, the models on it and its figures."""
    kind, _, ident = node.partition(":")
    models = {m["id"]: m for m in catalogue.connections()["models"]}
    out: list[dict] = []

    def add(mid: str, role: str, note: str = "", items: list | None = None, indicator: str | None = None) -> None:
        m = models.get(mid)
        if not m:
            return
        out.append({"id": f"model:{mid}", "name": m["name"], "what": m.get("what", ""), "role": role, "note": note,
                    "scored": bool(m.get("scored")), "href": href(f"model:{mid}", indicator), "items": items or []})

    if kind == "indicator":
        i = ident
        for mid, m in models.items():
            if i in m.get("outputs", []):
                add(mid, "forecasts it", indicator=i)
            elif i in m.get("inputs", []):
                add(mid, "reads it", indicator=i)
        src = w.projections.get(i, [])
        if src:
            add("projections", "published", ", ".join(w.names.get(f"source:{s}", s) for s in src), indicator=i)
        if i in w.yearly:
            add("stat", "any year ahead", indicator=i)
        if i in w.prices:
            add("price", "forecasts it", indicator=i)
        if w.crowd.get(i):
            add("crowd", "questions", f"{len(w.crowd[i])} open", w.crowd[i], indicator=i)
        linked = [o for o, why in w.edges.get(node, {}).items() if why == "driver"]
        if linked:
            out.append({"id": "model:driver", "name": "Linked in the forecast model", "role": "driver graph",
                        "what": "The forecast model's own list of which figure drives which (driver_graph.yaml).",
                        "note": ", ".join(w.names.get(o, o) for o in linked), "scored": False,
                        "href": "/relationships", "items": []})
    elif kind in ("area", "layer"):
        for mid, m in models.items():
            if ident in m.get(("areas" if kind == "area" else "layers"), []):
                add(mid, "covers it")
        if kind == "area":
            figs = [i for i, r in w.ind.items() if (r["domain"] or "other") == ident]
            n_proj = sum(1 for i in figs if i in w.projections)
            n_stat = sum(1 for i in figs if i in w.yearly)
            if n_proj:
                add("projections", "published", f"{n_proj:,} figures with future years")
            if n_stat:
                add("stat", "any year ahead", f"{n_stat:,} yearly figures")
            for mid, m in models.items():
                hits = [i for i in [*m.get("inputs", []), *m.get("outputs", [])] if i in figs]
                if hits and not any(o["id"] == f"model:{mid}" for o in out):
                    add(mid, "reads its figures", ", ".join(w.names.get(f"indicator:{h}", h) for h in hits[:3]))
    elif kind == "sector":
        pids = [o.split(":", 1)[1] for o, why in w.edges.get(node, {}).items() if why == "price"]
        if pids:
            add("price", "forecasts its prices", ", ".join(w.names.get(f"indicator:{p}", p) for p in pids))
        figs = [o.split(":", 1)[1] for o in w.edges.get(node, {}) if o.startswith("indicator:")]
        n = sum(1 for i in figs if i in w.yearly)
        if n:
            add("stat", "any year ahead", f"{n} yearly figures")
    elif kind == "model":
        m = models.get(ident)
        if m:
            add(ident, "this model")
    return out


def _news_words(w: Web, node: str) -> list[str]:
    kind, _, ident = node.partition(":")
    name = re.sub(r"\s*\(.*?\)", "", w.names.get(node, ident)).strip()
    words = [name] if 3 <= len(name) <= 40 else []
    if kind == "indicator":
        r = w.ind.get(ident) or {}
        words += [s.strip() for s in re.split(r"[|,]", r.get("synonyms") or "") if len(s.strip()) >= 4]
        from worldmodel_contract.crowd import INDICATOR_WORDS
        words += [pat for pat, ind in INDICATOR_WORDS if ind == ident]
    return words


def news_for(w: Web, node: str, items: list[dict], limit: int = 6) -> list[dict]:
    """Kept news items whose headline (or a feed's summary) names the thing."""
    words = _news_words(w, node)
    if not words:
        return []
    parts = [x if "\\b" in x or "|" in x else re.escape(x) for x in words]  # crowd.py's patterns are regexes already
    pat = re.compile(r"\b(?:" + "|".join(parts) + ")", re.I)
    got = [i for i in items if pat.search(f"{i.get('headline', '')} {i.get('detail', '') if i.get('source') == 'feeds' else ''}")]
    got.sort(key=lambda i: (i.get("date") or "", i.get("time") or ""), reverse=True)
    return [{"date": i.get("date"), "headline": i.get("headline"), "url": i.get("url"), "outlet": i.get("outlet"),
             "tone": i.get("tone"), "entities": i.get("entities", [])[:4]} for i in got[:limit]]


GROUPS = [  # how one thing's neighbours are grouped on its card, in this order
    ("indicator", "Figures"), ("source", "Comes from"), ("area", "Data area"), ("topic", "Topics"), ("sector", "Sectors"),
    ("page", "In the app"), ("story", "Stories"), ("episode", "Episodes"), ("invention", "Inventions"),
    ("future", "Coming inventions"), ("layer", "Map layers"), ("model", "Forecast models"),
]


def thing(w: Web, node: str, pairs: list[dict], effects: list[dict], news: list[dict], all_links: bool = False) -> dict | None:
    if node not in w.names:
        return None
    kind, _, ident = node.partition(":")
    near = w.edges.get(node, {})
    groups = []
    for k, label in GROUPS:
        found = [o for o in near if o.startswith(f"{k}:")]
        if kind == "area" and k == "indicator":  # an area holds hundreds: the ones shown by default, then the rest
            found.sort(key=lambda o: (not (w.ind.get(o.split(':', 1)[1]) or {}).get("default_on"), w.names.get(o, o)))
        else:
            found.sort(key=lambda o: w.names.get(o, o))
        if found:
            groups.append({"kind": k, "label": label, "total": len(found),
                           "items": [_item(w, o, why=near[o]) for o in found[:40]]})
    # figures that move with it (the scan), strongest first
    moves = []
    for r in pairs:
        if r.get("near_same") or r.get("built_from"):
            continue
        if not all_links and (r.get("n_countries") or 0) < MIN_COUNTRIES:
            continue
        flipped = r["y"] == ident
        other = r["x"] if flipped else r["y"]
        first = r.get("first")
        lead = None
        if first == "both":
            lead = "both ways"
        elif first in ("x", "y"):
            lead = "this first" if (first == "y") == flipped else "it first"
        moves.append({**_item(w, f"indicator:{other}"), "r": r.get("r"), "lead": lead, "lag": r.get("best_lag"),
                      "countries": r.get("n_countries"), "labels": r.get("labels", []),
                      "pair_href": f"/relationships?x={r['x']}&y={r['y']}"})
    moves.sort(key=lambda m: -abs(m["r"] or 0))
    if kind == "area":  # an area's own links: to the other areas
        moves = []
    eff = [{"kind": e["kind"], "name": e["kind"].replace("_", " ").capitalize(), "effect": e.get("effect_3"), "unit": e.get("unit"),
            "n": e.get("n_events"), "href": f"/relationships?tab=events&kind={e['kind']}"} for e in effects]
    eff.sort(key=lambda e: -abs(e["effect"] or 0))
    counts = {"links": len(moves), "effects": len(eff), "forecasts": 0, "news": len(news),
              "places": sum(g["total"] for g in groups if g["kind"] in ("page", "story", "topic", "episode"))}
    fc = forecasts_for(w, node)
    counts["forecasts"] = len(fc)
    out = {"id": node, "kind": kind, "kind_name": KINDS.get(kind, kind), "name": w.names[node], "detail": w.detail.get(node, ""),
           "href": href(node), "groups": groups, "moves": moves[:30], "moves_total": len(moves), "effects": eff,
           "forecasts": fc, "news": news, "counts": counts}
    if kind == "indicator":
        r = w.ind.get(ident) or {}
        out["area"] = r.get("domain") or "other"
        out["unit"] = r.get("unit")
    return out


# ----------------------------------------------------------------------------- the whole web: areas
def areas(w: Web, pairs: list[dict], all_links: bool = False) -> dict:
    count = Counter((r["domain"] or "other") for r in w.ind.values())
    shown = Counter((r["domain"] or "other") for r in w.ind.values() if r.get("default_on"))
    links: Counter = Counter()
    for r in pairs:
        if r.get("near_same") or r.get("built_from"):
            continue
        if not all_links and (r.get("n_countries") or 0) < MIN_COUNTRIES:
            continue
        a, b = r.get("x_domain") or "other", r.get("y_domain") or "other"
        if a != b:
            links[tuple(sorted((a, b)))] += 1
    pages = defaultdict(list)
    for p in catalogue.connections()["pages"]:
        for a in p.get("areas", []):
            pages[a].append({"name": p["name"], "href": p["href"]})
    models = defaultdict(list)
    for m in catalogue.connections()["models"]:
        on = set(m.get("areas", []))
        on |= {(w.ind[i]["domain"] or "other") for i in [*m.get("inputs", []), *m.get("outputs", [])] if i in w.ind}
        for a in sorted(on):
            models[a].append({"name": m["name"], "href": href(f"model:{m['id']}")})
    rows = []
    for a, n in count.items():
        if a == "other" and not links:
            continue
        ex = [w.names[f"indicator:{i}"] for i, r in w.ind.items() if (r["domain"] or "other") == a and r.get("default_on")][:4]
        rows.append({"id": a, "name": a.capitalize(), "figures": n, "shown": shown.get(a, 0), "examples": ex,
                     "pages": pages.get(a, []), "models": models.get(a, []),
                     "projections": sum(1 for i, r in w.ind.items() if (r["domain"] or "other") == a and i in w.projections)})
    rows.sort(key=lambda r: -r["figures"])
    return {"areas": rows, "links": [{"a": a, "b": b, "n": n} for (a, b), n in links.most_common()]}


def depth(w: Web, q: Q) -> list[dict]:
    """The headline counts: how much the app holds."""
    def one(sql: str) -> int:
        got = _safe(q, sql)
        return int(list(got[0].values())[0] or 0) if got else 0
    kinds = Counter(n.split(":", 1)[0] for n in w.names)
    ents = {r["type"]: r["n"] for r in _safe(q, "SELECT type, count(*) AS n FROM entities GROUP BY 1")}
    return [
        {"n": len(w.ind), "what": "figures", "more": f"{sum(1 for r in w.ind.values() if r.get('default_on')):,} shown by default"},
        {"n": kinds["source"], "what": "sources"},
        {"n": one("SELECT count(*) FROM observations"), "what": "numbers stored"},
        {"n": sum(ents.values()), "what": "places", "more": f"{ents.get('country', 0):,} countries, {ents.get('subnational', 0):,} regions inside them"},
        {"n": one("SELECT count(*) FROM events"), "what": "dated events", "more": f"{one('SELECT count(DISTINCT kind) FROM events')} kinds"},
        {"n": one("SELECT coalesce(sum(feature_count), 0) FROM layers"), "what": "map items", "more": f"{kinds['layer']} stored layers"},
        {"n": one("SELECT count(*) FROM cities"), "what": "cities"},
        {"n": kinds["sector"], "what": "sectors"},
        {"n": kinds["invention"] + kinds["future"], "what": "inventions", "more": f"{kinds['future']} still to come"},
        {"n": kinds["model"], "what": "forecast models", "more": f"plus projections for {len(w.projections):,} figures"},
        {"n": kinds["page"] + kinds["story"], "what": "pages and stories"},
    ]


# ----------------------------------------------------------------------------- search
def search(w: Web, text: str, per_kind: int = 8) -> dict:
    words = [x for x in text.lower().split() if x]
    if not words:
        return {"q": text, "total": 0, "groups": []}
    hits: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for node, hay in w.words.items():
        if all(x in hay for x in words):
            name = w.names[node].lower()
            score = 0 if name == text.lower() else 1 if name.startswith(words[0]) else 2 if all(x in name for x in words) else 3
            hits[node.split(":", 1)[0]].append((score, node))
    order = [k for k, _ in GROUPS] + ["event"]
    groups = []
    for k in sorted(hits, key=lambda k: (min(s for s, _ in hits[k]), order.index(k) if k in order else 99)):
        found = sorted(hits[k], key=lambda t: (t[0], w.names[t[1]]))
        groups.append({"kind": k, "label": KINDS.get(k, k), "total": len(found),
                       "items": [_item(w, n, links=len(w.edges.get(n, {}))) for _, n in found[:per_kind]]})
    return {"q": text, "total": sum(g["total"] for g in groups), "groups": groups}
