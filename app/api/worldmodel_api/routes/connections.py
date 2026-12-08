"""The Connections page: the whole web of data areas, one thing with everything it touches, and a
search that answers with the web (worldmodel_api.connections)."""

from __future__ import annotations

from fastapi import HTTPException, Query

from worldmodel_api import connections as cx
from worldmodel_api import news, relationships
from worldmodel_api.core import _build_id, api, rows


def _web() -> cx.Web:
    return cx.web(rows, _build_id())


@api.get("/connections")
def connections_areas(all_links: bool = False):
    """The whole web: every data area with how many figures it holds, the pages and forecast models
    on it, and how many pairs of figures the relationship scan found moving together between each two
    areas (links seen in fewer than 30 countries are left out unless `all_links`). Also the headline
    counts of how much the app holds."""
    w = _web()
    found = relationships.pairs(_build_id(), hide_same=True, built="hide", limit=100_000)
    out = cx.areas(w, found["rows"], all_links)
    out["depth"] = cx.depth(w, rows)
    out["scan"] = found["scan"]
    out["min_countries"] = cx.MIN_COUNTRIES
    return out


@api.get("/connections/thing")
def connections_thing(id: str = Query(..., min_length=3, max_length=120, description="kind:id, such as indicator:tfr or sector:copper"),
                      all_links: bool = False, news_items: int = Query(6, ge=0, le=30)):
    """One thing in the middle and everything it touches: where it comes from, figures that move with
    it (and which moves first), how it changed after kinds of event, the forecast models that read or
    forecast it, the pages, stories, topics, sectors, inventions and episodes that use it, and recent
    news that names it."""
    w = _web()
    if id not in w.names:
        raise HTTPException(404, f"nothing called {id}")
    kind, _, ident = id.partition(":")
    bid = _build_id()
    pairs = relationships.pairs(bid, indicator=ident, hide_same=True, built="hide", limit=500)["rows"] if kind == "indicator" else []
    effects = relationships.events(bid, indicator=ident)["rows"] if kind == "indicator" else []
    if kind == "area":  # the area's links to other areas, as moves
        found = relationships.pairs(bid, domain=ident, hide_same=True, built="hide", limit=100_000)["rows"]
        web_areas = cx.areas(w, found, all_links)
        links = [l for l in web_areas["links"] if ident in (l["a"], l["b"])]
    else:
        links = []
    try:
        items = news.items() if news_items else []
    except Exception:  # noqa: BLE001 - no news kept yet
        items = []
    out = cx.thing(w, id, pairs, effects, cx.news_for(w, id, items, news_items), all_links)
    if kind == "area":
        out["area_links"] = [{"id": f"area:{l['b'] if l['a'] == ident else l['a']}",
                              "name": (l["b"] if l["a"] == ident else l["a"]).capitalize(), "n": l["n"],
                              "href": f"/relationships?domain={ident}"} for l in links]
    return out


@api.get("/connections/search")
def connections_search(q: str = Query(..., min_length=1, max_length=80), per_kind: int = Query(8, ge=1, le=50)):
    """Everything whose name or text holds all the words, grouped by kind (figures, sectors, pages,
    inventions, models...), each with how many things it is joined to."""
    return cx.search(_web(), q, per_kind)
