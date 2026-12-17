"""Castles, forts, palaces, pā and historic places (geo_features layers historic_places, from
Wikidata, and historic_outlines, from OpenStreetMap): the map's points and outlines for a map
window, one place's card, and its dated photos from Wikimedia Commons.

* Points: the Wikidata places in the window that show at this zoom (the best known first),
  each with when it was built (Wikidata, else the year OpenStreetMap gives), when it became a
  ruin or was demolished, and its kind; places only OpenStreetMap knows (outlines with a name
  and no Wikidata match) come too once zoomed in.
* Outlines: building and site outlines from about a town's zoom, with the same dates.
* A card: everything stored about a place, the Wikidata and OpenStreetMap years side by side,
  and whether it can be visited, worked out from the map's tags (never guessed).
* Photos: the files in the place's Commons category with the date each was taken, read from
  Commons' API when a card is opened (Settings: historic_photos) and kept for PHOTO_DAYS.
  An outline the map does not have yet is read from the OpenStreetMap API the same way.

Each function takes `q`, the API's rows(sql, params) helper."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import quote

import httpx

from worldmodel_contract import local

from worldmodel_api.transport import _has, _spans

log = logging.getLogger(__name__)

Q = Callable[[str, list], list[dict]]
PLACES, OUTLINES = "historic_places", "historic_outlines"
# (zoom below, the largest rank shown)
PLACE_ZOOM = [(3, 1), (5, 2), (99, 3)]
OUTLINE_ZOOM = 11  # outlines from here in
OSM_ONLY_ZOOM = 9  # places only OpenStreetMap knows, as points, from here in
LIMIT = 5000
NOT_LOADED = ("none loaded yet: a refresh fetches castles, forts, palaces and the NZ Heritage List from Wikidata "
              "(Settings > Long history)")
COMMONS = "https://commons.wikimedia.org/w/api.php"
OSM_API = "https://api.openstreetmap.org/api/0.6"
USER_AGENT = "worldmodel/0.1 (personal local tool; https://github.com/Nichevo/worldmodel) httpx"
PHOTO_DAYS = 30
THUMB = 480
KIND_WORD = {"castle": "Castle", "fort": "Fort or fortress", "pa": "Pā (fortified village)", "palace": "Palace",
             "house": "Manor or country house", "church": "Cathedral or church", "temple": "Temple, pagoda or shrine",
             "tomb": "Tomb or burial ground", "carving": "Cave temple or stone carving", "site": "Ancient site or ruined city",
             "modern": "Modern historic site", "building": "Historic place"}
LIST_NAME = {"cn_national": "China: Major Historical and Cultural Site Protected at the National Level",
             "cn_provincial": "China: protected at the provincial level"}
_client: httpx.Client | None = None


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    return _client


def _window(west: float, south: float, east: float, north: float, t: str = "") -> tuple[str, list]:
    spans = _spans(west, east)
    return (" OR ".join(f"({t}east >= ? AND {t}west <= ?)" for _ in spans),
            [v for sp in spans for v in sp] + [south, north])


# OpenStreetMap's year (start_date) for each Wikidata place it tags, for places Wikidata gives no date.
OSM_BY_WD = f"""(SELECT json_extract_string(props, '$.wd') AS wd, min(TRY_CAST(json_extract(props, '$.start') AS INTEGER)) AS start
                FROM geo_features WHERE layer_id = '{OUTLINES}' AND json_extract_string(props, '$.wd') IS NOT NULL GROUP BY 1)"""


def _map_props(p: dict, start: int | None = None) -> dict:
    """What the map needs: kind, dates and state."""
    built = p.get("built")
    out = {"kind": p.get("kind", "building"), "state": p.get("state", "standing"), "links": p.get("links", 0)}
    if built is None and start is not None:
        built, out["built_from"] = start, "osm"
    elif built is not None and str(p.get("built_how") or "").startswith("start of the era"):
        out["built_from"] = "era"  # China's list: the era's first year, an estimate
    for k, v in (("built", built), ("gone_y", p.get("gone_y")), ("ruin_y", p.get("ruin_y"))):
        if v is not None:
            out[k] = v
    return out


def places(q: Q, west: float, south: float, east: float, north: float, zoom: float = 2, min_links: int = 3) -> dict:
    """Historic places in a map window as GeoJSON points, the best known first, and within a rank those
    with a known building year first (so a past year's map, which shows only those, is not cut short by LIMIT)."""
    if not _has(q, "geo_features") or not q("SELECT 1 FROM geo_features WHERE layer_id = ? LIMIT 1", [PLACES]):
        return {"type": "FeatureCollection", "features": [], "loaded": False, "note": NOT_LOADED}
    max_rank = next(r for z, r in PLACE_ZOOM if zoom < z)
    where, params = _window(west, south, east, north, "g.")
    got = q(f"""SELECT g.feature_id, g.name, g.rank, g.props, g.geojson, o.start FROM geo_features g
                LEFT JOIN {OSM_BY_WD} o ON o.wd = g.feature_id
                WHERE g.layer_id = ? AND ({where}) AND g.north >= ? AND g.south <= ? AND coalesce(g.rank, 1) <= ?
                  AND (coalesce(TRY_CAST(json_extract(g.props, '$.links') AS INTEGER), 0) >= ?
                       OR json_extract_string(g.props, '$.nz') IS NOT NULL
                       OR json_extract_string(g.props, '$.list') IS NOT NULL)
                ORDER BY g.rank, (json_extract(g.props, '$.built') IS NULL AND o.start IS NULL),
                         TRY_CAST(json_extract(g.props, '$.links') AS INTEGER) DESC NULLS LAST LIMIT {LIMIT}""",
            [PLACES, *params, max_rank, min_links])
    feats = []
    for r in got:
        p = json.loads(r["props"] or "{}")
        feats.append({"type": "Feature", "geometry": json.loads(r["geojson"]),
                      "properties": {"id": r["feature_id"], "name": r["name"], "rank": r["rank"], "layer": PLACES,
                                     **_map_props(p, r["start"])}})
    if zoom >= OSM_ONLY_ZOOM:  # what only OpenStreetMap knows: named castles, forts and pā with no Wikidata place
        where, params = _window(west, south, east, north)
        osm = q(f"""SELECT feature_id, name, props, west, south, east, north FROM geo_features
                    WHERE layer_id = ? AND ({where}) AND north >= ? AND south <= ?
                      AND name <> 'Historic place' AND rank < 9 LIMIT 2000""", [OUTLINES, *params])
        wds = sorted({w for r in osm if (w := json.loads(r["props"] or "{}").get("wd"))})
        known = {f["properties"]["id"] for f in feats}
        if wds:  # the Wikidata places these outlines belong to, shown at another zoom or filtered out
            known |= {r["feature_id"] for r in q(f"SELECT feature_id FROM geo_features WHERE layer_id = ? AND feature_id IN "
                                                   f"({', '.join('?' * len(wds))})", [PLACES, *wds])}
        for r in osm:
            p = json.loads(r["props"] or "{}")
            if p.get("wd") in known:
                continue
            feats.append({"type": "Feature",
                          "geometry": {"type": "Point", "coordinates": [(r["west"] + r["east"]) / 2, (r["south"] + r["north"]) / 2]},
                          "properties": {"id": r["feature_id"], "name": r["name"], "rank": 3, "layer": PLACES, "osm_only": True,
                                         "kind": p.get("kind", "building"), "state": "ruin" if p.get("ruin") else "standing",
                                         "links": 0, **({"built": p["start"], "built_from": "osm"} if p.get("start") else {}),
                                         **({"ruin_y": 9998} if p.get("ruin") else {})}})
    return {"type": "FeatureCollection", "features": feats}


def outlines(q: Q, west: float, south: float, east: float, north: float, zoom: float = 12) -> dict:
    """Outlines of historic places in a map window (from OUTLINE_ZOOM in), with the dates of the
    Wikidata place each belongs to where it has one."""
    if zoom < OUTLINE_ZOOM or not _has(q, "geo_features"):
        return {"type": "FeatureCollection", "features": []}
    where, params = _window(west, south, east, north, "o.")
    got = q(f"""SELECT o.feature_id, o.name, o.rank, o.props, o.geojson, p.props AS place FROM geo_features o
                LEFT JOIN geo_features p ON p.layer_id = '{PLACES}' AND p.feature_id = json_extract_string(o.props, '$.wd')
                WHERE o.layer_id = ? AND ({where}) AND o.north >= ? AND o.south <= ? AND o.rank < 9 LIMIT {LIMIT}""",
            [OUTLINES, *params])
    feats = []
    for r in got:
        p = json.loads(r["props"] or "{}")
        place = json.loads(r["place"]) if r["place"] else None
        if place:
            mp = _map_props(place, p.get("start"))
        else:
            mp = {"kind": p.get("kind", "building"), "state": "ruin" if p.get("ruin") else "standing", "links": 0,
                  **({"built": p["start"]} if p.get("start") else {}), **({"ruin_y": 9998} if p.get("ruin") else {})}
        feats.append({"type": "Feature", "geometry": json.loads(r["geojson"]),
                      "properties": {"id": p.get("wd") or r["feature_id"], "outline": r["feature_id"], "name": r["name"],
                                     "rank": r["rank"], "layer": OUTLINES, **mp}})
    return {"type": "FeatureCollection", "features": feats}


# ----------------------------------------------------------------------------- one place
def visit(tags: dict, state: str | None = None) -> dict:
    """Whether a place can be visited, from OpenStreetMap's tags: a label, a tone (ok, partly,
    no, unknown) and the details. Nothing is guessed: no tags, "Not known"."""
    t = {k: v for k, v in (tags or {}).items() if v}
    access = str(t.get("access") or "").lower()
    fee = str(t.get("fee") or "").lower()
    hours = t.get("hours")
    paid = bool(t.get("charge")) or fee in ("yes", "donation")
    if access in ("private", "no"):
        label, tone = "Private, see from outside", "no"
    elif state == "gone":
        label, tone = "Gone: nothing to visit", "no"
    elif hours or paid or t.get("tourism") in ("attraction", "museum", "viewpoint") or access in ("yes", "permissive"):
        if access in ("yes", "permissive") and fee == "no" and not hours:
            label, tone = "Free to walk round", "ok"
        elif hours == "off" or hours == "closed":
            label, tone = "Closed to visitors", "no"
        else:
            label, tone = "Open to visit", "ok"
    elif access == "customers" or t.get("grounds_only"):
        label, tone = "Grounds only", "partly"
    else:
        label, tone = "Not known", "unknown"
    details = []
    if hours and hours not in ("off", "closed"):
        details.append(("Opening hours", hours))
    if t.get("charge"):
        details.append(("Entry", f"{t['charge']} (as the map has it)"))
    elif fee == "no":
        details.append(("Entry", "Free"))
    elif fee == "yes":
        details.append(("Entry", "A fee is charged"))
    if access:
        details.append(("Access", {"yes": "Open to the public", "permissive": "Allowed by the owner", "private": "Private",
                                   "no": "No public access", "customers": "Visitors and customers"}.get(access, access)))
    return {"label": label, "tone": tone, "details": details}


def place(q: Q, ident: str) -> dict | None:
    """One historic place's card: a Wikidata id (Q…) or an OpenStreetMap outline (w…, r…, n…)."""
    if not _has(q, "geo_features"):
        return None
    p, name, at, osm, countries, source = None, None, None, None, [], None
    if re.fullmatch(r"Q\d+", ident):
        got = q("SELECT name, props, geojson, countries, vintage FROM geo_features WHERE layer_id = ? AND feature_id = ?", [PLACES, ident])
        if got:
            p, name = json.loads(got[0]["props"] or "{}"), got[0]["name"]
            at = json.loads(got[0]["geojson"])["coordinates"]
            countries = [c for c in (got[0]["countries"] or "").split(",") if c]
            source = got[0]["vintage"]
        tagged = q("""SELECT feature_id, name, props, geojson, west, south, east, north FROM geo_features
                      WHERE layer_id = ? AND (json_extract_string(props, '$.wd') = ? OR feature_id = ?)
                      ORDER BY rank LIMIT 1""", [OUTLINES, ident, (p or {}).get("osm") or "-"])
        osm = tagged[0] if tagged else None
    else:
        got = q("SELECT feature_id, name, props, geojson, west, south, east, north FROM geo_features WHERE layer_id = ? AND feature_id = ?",
                [OUTLINES, ident])
        osm = got[0] if got else None
    if p is None and osm is None:
        return None
    o = json.loads(osm["props"] or "{}") if osm else {}
    name = name or (osm["name"] if osm else ident)
    if at is None and osm:
        at = [(osm["west"] + osm["east"]) / 2, (osm["south"] + osm["north"]) / 2]
    p = p or {}
    built = []
    if p.get("built") is not None:
        era = p.get("era") if p.get("built_how", "").startswith("start of the era") else None
        built.append({"year": p["built"], "source": "China's national list, estimated" if era else "Wikidata",
                      "how": p.get("built_how"), **({"text": f"{p.get('era_en') or ''} ({era})".strip()} if era else {})})
    if o.get("start") is not None:
        built.append({"year": o["start"], "source": "OpenStreetMap", "how": "start date", "text": o.get("start_text")})
    state = p.get("state") or ("ruin" if o.get("ruin") else "standing")
    nz = p.get("nz") or o.get("nz")
    wiki = p.get("wiki")
    links = [l for l in (
        {"label": "Wikipedia", "href": wiki} if wiki else None,
        {"label": "Heritage NZ list entry", "href": f"https://www.heritage.org.nz/list-details/{nz}/"} if nz else None,
        {"label": "Wikivoyage", "href": p["voyage"]} if p.get("voyage") else None,
        {"label": "Official website", "href": p.get("site") or o.get("site")} if p.get("site") or o.get("site") else None,
        {"label": "Photos on Commons", "href": f"https://commons.wikimedia.org/wiki/Category:{quote(p['cat'].replace(' ', '_'))}"}
        if p.get("cat") else None,
        {"label": "Wikidata", "href": f"https://www.wikidata.org/wiki/{ident}"} if ident.startswith("Q") else None,
        {"label": "OpenStreetMap", "href": f"https://www.openstreetmap.org/{o['osm']}"} if o.get("osm") else None,
        {"label": "Directions", "href": f"https://www.openstreetmap.org/directions?route=%3B{at[1]:.5f}%2C{at[0]:.5f}"} if at else None,
    ) if l]
    return {
        "id": ident, "name": name, "kind": p.get("kind") or o.get("kind") or "building",
        "kind_word": KIND_WORD.get(p.get("kind") or o.get("kind") or "building"), "cls": p.get("cls"),
        "built": built, "state": state, "gone_y": p.get("gone_y"),
        "ruin_y": p.get("ruin_y") if p.get("ruin_y") != 9998 else None,
        "desig": p.get("desig") or ([o["heritage"]] if o.get("heritage") else None) or ([LIST_NAME[p["list"]]] if p.get("list") in LIST_NAME else None),
        "nz": nz, "links_count": p.get("links"), "zh": p.get("zh"), "list_code": p.get("code"), "list_kind": p.get("list_kind"),
        "era": p.get("era"), "era_en": p.get("era_en"),
        "img": p.get("img"), "cat": p.get("cat"), "wiki": wiki, "lng": at[0] if at else None, "lat": at[1] if at else None,
        "countries": countries, "visit": visit(o, state),
        "osm": o.get("osm") or ({"w": "way/", "r": "relation/"}[p["osm"][0]] + p["osm"][1:] if p.get("osm") else None),
        "osm_changed": None, "outline": osm["feature_id"] if osm and osm["feature_id"][0] in "wr" else None,
        "has_outline": bool(osm and json.loads(osm["geojson"]).get("type") != "Point"),
        "links": links, "source": source,
    }


# ----------------------------------------------------------------------------- photos
def _cache() -> Path:
    return local.home() / "media" / "heritage"


def _cached(name: str, days: int = PHOTO_DAYS):
    f = _cache() / name
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if datetime.fromisoformat(d["at"]) > datetime.now(timezone.utc) - timedelta(days=days):
            return d
    except (OSError, ValueError, KeyError):
        pass
    return None


def _keep(name: str, d: dict) -> dict:
    d["at"] = datetime.now(timezone.utc).isoformat()
    f = _cache() / name
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)
    return d


MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def taken(text: str | None) -> tuple[int | None, str | None]:
    """The year a photo was taken from Commons' free-text date: '2014-12-02 16:34:39',
    'Taken on 2 December 2014', '04.09.2007', '2001-04', 'circa 1880', '1880s' (1880)."""
    if not text:
        return None, None
    s = re.sub(r"<[^>]+>", " ", str(text))
    m = re.search(r"(?<!\d)(1[6-9]\d\d|20\d\d)(?!\d)", s)
    if not m:
        return None, None
    y = int(m.group(1))
    d = re.search(r"\b(\d{4})-(\d\d)-(\d\d)\b", s)
    if d:
        return y, f"{d.group(1)}-{d.group(2)}-{d.group(3)}"
    d = re.search(r"\b(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})\b", s)
    if d and d.group(2).lower() in MONTHS:
        return y, f"{d.group(3)}-{MONTHS[d.group(2).lower()]:02d}-{int(d.group(1)):02d}"
    d = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", s)
    if d:
        return y, f"{d.group(3)}-{int(d.group(2)):02d}-{int(d.group(1)):02d}"
    d = re.search(r"\b(\d{4})-(\d\d)\b", s)
    if d:
        return y, f"{d.group(1)}-{d.group(2)}"
    return y, str(y)


def _strip(v) -> str | None:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(v))).strip() or None if v else None


def photo_list(pages: dict) -> list[dict]:
    """Commons' imageinfo answers as photos, oldest taken first; undated last."""
    out = []
    for pg in pages.values():
        info = (pg.get("imageinfo") or [{}])[0]
        if not info.get("thumburl") or not re.search(r"\.(jpe?g|png|webp|tiff?)$", pg.get("title", ""), re.I):
            continue
        meta = info.get("extmetadata") or {}
        val = lambda k: (meta.get(k) or {}).get("value")  # noqa: E731
        year, day = taken(val("DateTimeOriginal"))
        out.append({"file": pg["title"].removeprefix("File:"), "thumb": info["thumburl"], "page": info.get("descriptionurl"),
                    "year": year, "date": day, "by": (_strip(val("Artist")) or "")[:80] or None,
                    "licence": val("LicenseShortName"), "uploaded": (info.get("timestamp") or "")[:10] or None})
    out.sort(key=lambda p: (p["year"] is None, p["date"] or "", p["file"]))
    return out


def _ask_commons(params: dict) -> dict:
    r = client().get(COMMONS, params={"action": "query", "format": "json", "prop": "imageinfo",
                                      "iiprop": "url|extmetadata|timestamp", "iiurlwidth": THUMB,
                                      "iiextmetadatafilter": "DateTimeOriginal|Artist|LicenseShortName", **params})
    r.raise_for_status()
    return (r.json().get("query") or {}).get("pages") or {}


def photos(q: Q, ident: str, live: bool | None = None) -> dict:
    """A place's photos: the main one (Wikidata) and those in its Commons category, by the date
    taken, with then (the oldest) and now (the newest). Read from Commons when the card is first
    opened and kept PHOTO_DAYS; with historic_photos off, only what is kept."""
    live = local.load_settings().get("historic_photos", True) if live is None else live
    card = place(q, ident)
    if not card:
        return {"photos": [], "note": "No such place."}
    key = hashlib.sha1(f"{ident}|{card.get('cat')}|{card.get('img')}".encode()).hexdigest()[:16] + ".json"
    kept = _cached(key)
    if kept is None and not live:
        old = _cached(key, days=10_000)
        return {"photos": (old or {}).get("photos", []), "main": (old or {}).get("main"), "then": (old or {}).get("then"),
                "now": (old or {}).get("now"),
                "note": "Photos from Commons are switched off in Settings > Long history; these were kept from before." if old
                else "Photos from Commons are switched off in Settings > Long history."}
    if kept is not None:
        return {k: v for k, v in kept.items() if k != "at"}
    pages: dict = {}
    try:
        if card.get("cat"):
            pages.update(_ask_commons({"generator": "categorymembers", "gcmtitle": f"Category:{card['cat']}",
                                       "gcmtype": "file", "gcmlimit": 60}))
        if card.get("img") and not any(p.get("title") == f"File:{card['img']}" for p in pages.values()):
            pages.update(_ask_commons({"titles": f"File:{card['img']}"}))
    except (httpx.HTTPError, ValueError) as exc:
        log.info("historic photos for %s: Commons did not answer (%s)", ident, exc)
        return {"photos": [], "note": f"Wikimedia Commons did not answer ({type(exc).__name__}); try again later."}
    got = photo_list(pages)
    main = next((p for p in got if p["file"] == card.get("img")), got[0] if got else None)
    dated = [p for p in got if p["year"]]
    out = {"photos": got[:40], "main": main, "then": dated[0] if len(dated) > 1 else None,
           "now": dated[-1] if dated else None, "count": len(got),
           "note": None if got else "No photos on Wikimedia Commons for this place."}
    return {k: v for k, v in _keep(key, out).items() if k != "at"}


def osm_outline(q: Q, ident: str, live: bool | None = None) -> dict | None:
    """A place's outline straight from the OpenStreetMap API, for a place whose outline the
    refresh has not read yet (one request, kept PHOTO_DAYS); None when there is none."""
    live = local.load_settings().get("historic_sites_fetch", True) if live is None else live
    card = place(q, ident)
    if not card or card.get("has_outline") or not card.get("osm"):
        return None
    kind, _, num = card["osm"].partition("/")
    if kind not in ("way", "relation") or not num.isdigit():
        return None
    name = f"osm_{kind}_{num}.json"
    kept = _cached(name)
    if kept is not None:
        return kept.get("geometry")
    if not live:
        return None
    try:
        r = client().get(f"{OSM_API}/{kind}/{num}/full.json")
        r.raise_for_status()
        geom = osm_full_geometry(r.json(), kind, int(num))
    except (httpx.HTTPError, ValueError) as exc:
        log.info("outline for %s: OpenStreetMap did not answer (%s)", ident, exc)
        return None
    _keep(name, {"geometry": geom})
    return geom


def osm_full_geometry(body: dict, kind: str, num: int) -> dict | None:
    """A way's or a multipolygon relation's shape from an OpenStreetMap API '/full' answer."""
    els = body.get("elements") or []
    nodes = {e["id"]: [round(e["lon"], 6), round(e["lat"], 6)] for e in els if e.get("type") == "node" and "lon" in e}
    ways = {e["id"]: e for e in els if e.get("type") == "way"}

    def ring(w):
        pts = [nodes[n] for n in w.get("nodes", []) if n in nodes]
        return pts if len(pts) >= 4 and pts[0] == pts[-1] else None

    if kind == "way":
        r = ring(ways.get(num) or {})
        return {"type": "Polygon", "coordinates": [r]} if r else None
    rel = next((e for e in els if e.get("type") == "relation" and e.get("id") == num), None)
    if not rel:
        return None
    outers = [ring(ways[m["ref"]]) for m in rel.get("members", []) if m.get("type") == "way" and m.get("role") in ("outer", "")
              and m.get("ref") in ways]
    outers = [o for o in outers if o]
    if not outers:
        return None
    return {"type": "Polygon", "coordinates": [outers[0]]} if len(outers) == 1 else \
        {"type": "MultiPolygon", "coordinates": [[o] for o in outers]}
