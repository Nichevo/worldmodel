"""Castles, forts, palaces, pā and other historic places for the history maps and the Map's
"Castles and historic places" layer (Settings > Long history).

historic_places
    Wikidata: castles and castle ruins, forts, fortresses, citadels, hillforts and pā,
    palaces, manor houses, châteaux, country houses and cathedrals with articles in
    MIN_LINKS or more Wikipedias, and every place on the New Zealand Heritage List (P3728),
    shell middens, pits and graves left out. Each with when it was built (inception, else a
    "construction" event, else its opening), when it was destroyed or demolished, its state
    (standing, ruin or gone), its main photo and Commons category, website, heritage listing,
    its OpenStreetMap way or relation and its Wikipedia and Wikivoyage pages. One query per
    group of kinds, a few seconds apart, monthly. Stored as the geo_features layer
    historic_places (points).
    China (heritage_cn.py): every place of the national list of protected historic sites and of
    the provincial lists that Wikidata maps, whatever its Wikipedias, with kinds of their own
    (temples and pagodas, tombs, ancient sites, cave temples and carvings, modern historic sites)
    and, where Wikidata gives no year, the start of the era the national list files it under, read
    from the Chinese Wikipedia pages of the list's eight batches.
osm_historic_sites
    OpenStreetMap: the outlines of castles, forts, palaces, manors, citadels, fortified
    archaeological sites (pā, hillforts) and New Zealand Heritage List places, with what the
    map says about visiting (opening hours, fee, access, tourism, website) and the year begun
    (start_date). Read through Overpass the same way as the power plant grounds (10° squares,
    New Zealand first, resumable, stopping at the first refusal). Stored as the geo_features
    layer historic_outlines; places mapped only as a point keep their tags as a point.
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote

import duckdb
import httpx

from worldmodel_data.connectors import heritage_cn as cn
from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.history import _point, wd_year
from worldmodel_data.connectors.power import OSMPowerSites, element_polygons
from worldmodel_data.connectors.transport import stage_geo
from worldmodel_data.connectors.wikidata import ENDPOINT, _qid, _val

log = logging.getLogger(__name__)

MIN_LINKS = 3  # Wikipedias with an article, outside New Zealand
# Wikidata class -> kind on the map
CLASS_KIND = {
    "Q23413": "castle", "Q17715832": "castle", "Q92026": "castle", "Q263274": "castle",
    "Q1785071": "fort", "Q57831": "fort", "Q12797": "fort", "Q88291": "fort", "Q90754": "fort", "Q744099": "fort",
    "Q57821": "fort", "Q1234236": "pa",
    "Q16560": "palace", "Q53536964": "palace",
    "Q879050": "house", "Q751876": "house", "Q16884952": "house", "Q4919932": "house", "Q1802963": "house",
    "Q2977": "church", "Q16970": "church",
}
KIND_ORDER = ("castle", "fort", "pa", "palace", "house", "church", "temple", "tomb", "carving", "site", "modern", "building")
# The groups asked for, one query each (castles alone take about 20 seconds)
GROUPS = {
    "castles": ("Q23413", "Q17715832", "Q92026", "Q263274"),
    "forts": ("Q1785071", "Q57831", "Q12797", "Q88291", "Q90754", "Q744099", "Q1234236"),
    "palaces": ("Q16560", "Q53536964", "Q879050", "Q751876", "Q16884952", "Q4919932"),
    "cathedrals": ("Q2977",),
}
FIELDS = """
  OPTIONAL { ?e wdt:P571 ?inc }
  OPTIONAL { ?e wdt:P1619 ?opened }
  OPTIONAL { ?e p:P793 ?ev . ?ev ps:P793 wd:Q385378 . ?ev pq:P580|pq:P585 ?built }
  OPTIONAL { ?e wdt:P576 ?gone }
  OPTIONAL { ?e wdt:P5816 ?cons }
  OPTIONAL { ?e wdt:P18 ?img }
  OPTIONAL { ?e wdt:P373 ?cat }
  OPTIONAL { ?e wdt:P856 ?site }
  OPTIONAL { ?e wdt:P10689 ?osmw }
  OPTIONAL { ?e wdt:P402 ?osmr }
  OPTIONAL { ?e wdt:P3728 ?nz }
  OPTIONAL { ?e wdt:P1435 ?desig }
  OPTIONAL { ?e wdt:P17 ?c . ?c wdt:P298 ?iso3 }
  OPTIONAL { ?article schema:about ?e ; schema:isPartOf <https://en.wikipedia.org/> }
  OPTIONAL { ?voyage schema:about ?e ; schema:isPartOf <https://en.wikivoyage.org/> }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}"""
SELECT = ("SELECT ?e ?eLabel ?class ?classLabel ?inc ?opened ?built ?gone ?cons ?img ?cat ?site ?osmw ?osmr ?nz "
          "?desigLabel ?coord ?iso3 ?links ?article ?voyage WHERE {")
GROUP_QUERY = SELECT + """
  VALUES ?class { %s }
  ?e wdt:P31 ?class ; wikibase:sitelinks ?links . FILTER(?links >= %d)
  ?e wdt:P625 ?coord .""" + FIELDS
NZ_QUERY = SELECT + """
  ?e wdt:P3728 ?nzn ; wikibase:sitelinks ?links ; wdt:P625 ?coord .
  OPTIONAL { ?e wdt:P31 ?class }""" + FIELDS
# Wikidata's states of conservation (P5816)
DEMOLISHED = {"Q56556915", "Q106959824"}  # demolished or destroyed; unlocated, probably destroyed
RUINOUS = {"Q56557159", "Q111050392", "Q63065035", "Q117769382"}  # ruinous; foundations only; abandoned; dilapidated
RUIN_CLASSES = {"Q17715832", "Q109607"}
UNKNOWN_SINCE = 9998  # a ruin today whose date of ruin is not known: grey today, as built in the past
# New Zealand list places left off the map: what is underground or a grave rather than a building
NZ_SKIP = re.compile(r"midden|\bpit\b|pits\b|wāhi tapu|wahi tapu|cemetery|grave|burial|urupā|oven|quarry|terrace", re.I)


def heritage_queries() -> list[tuple[str, str]]:
    out = [(f"places_{g}", GROUP_QUERY % (" ".join(f"wd:{c}" for c in cls), MIN_LINKS)) for g, cls in GROUPS.items()]
    out.append(("places_nz_list", NZ_QUERY))
    out += cn.queries(FIELDS)
    return out


def class_queries(group: str) -> list[tuple[str, str]]:
    """One query per class of a group, for when the whole group runs past the query service's
    60-second limit (palaces with manor houses and châteaux do); China's national list one batch
    at a time."""
    if group == "cn_national":
        return cn.batch_queries(FIELDS)
    return [(f"places_{group}__{c}", GROUP_QUERY % (f"wd:{c}", MIN_LINKS)) for c in GROUPS.get(group, ())]


def _whole(path: Path) -> bool:
    """Whether a saved answer is a whole query result: when the query service runs out of time it
    still answers 200, with the rows so far and then an error text, so the JSON never closes."""
    try:
        json.loads(path.read_text(encoding="utf-8"))["results"]["bindings"]
        return True
    except (OSError, json.JSONDecodeError, KeyError, TypeError, UnicodeDecodeError):
        return False


def _kind(classes: dict[str, str]) -> str | None:
    """The kind on the map from an item's classes ({qid: label}); None to leave it out."""
    kinds = {CLASS_KIND[q] for q in classes if q in CLASS_KIND}
    for label in classes.values():
        low = (label or "").lower()
        if "castle" in low:
            kinds.add("castle")
        elif re.search(r"\bfort|redoubt|stockade|blockhouse|fortification|battery", low):
            kinds.add("fort")
        elif low in ("pā", "pa"):
            kinds.add("pa")
        elif re.search(r"church|cathedral|chapel|mission", low):
            kinds.add("church")
        elif re.search(r"\bhouse|homestead|cottage|villa|mansion", low):
            kinds.add("house")
    for k in KIND_ORDER:
        if k in kinds:
            return k
    if classes and all(NZ_SKIP.search(v or "") for v in classes.values()):
        return None
    return "building"


def _file(url: str | None) -> str | None:
    """A Commons file name from a Special:FilePath address."""
    if not url or "/Special:FilePath/" not in url:
        return None
    return unquote(url.rsplit("/Special:FilePath/", 1)[1])


def place_rows(bindings: list[dict], nz_list: bool = False, cn_list: str | None = None,
               cn_eras: dict[str, str] | None = None) -> list[tuple]:
    """geo_features rows (layer historic_places) from one query's answer: one per item, the
    first of each field where Wikidata has several, every class it is filed under. cn_list
    ("national" or "provincial") for China's lists: their own kinds, and the era from cn_eras
    (list number -> era text) as the year built where Wikidata has none."""
    items: dict[str, dict] = {}
    for b in bindings:
        q = _qid(_val(b, "e"))
        name = _val(b, "eLabel")
        if not q or not name or name == q:
            continue
        it = items.setdefault(q, {"classes": {}, "cons": set(), "desig": []})
        cls = _qid(_val(b, "class"))
        if cls:
            it["classes"][cls] = _val(b, "classLabel") or ""
        if _val(b, "cons"):
            it["cons"].add(_qid(_val(b, "cons")))
        d = _val(b, "desigLabel")
        if d and d not in it["desig"]:
            it["desig"].append(d)
        for k in ("eLabel", "zh", "code", "inc", "opened", "built", "gone", "img", "cat", "site", "osmw", "osmr", "nz", "coord",
                  "iso3", "links", "article", "voyage"):
            v = _val(b, k)
            if v and k not in it:
                it[k] = v
            elif v and k in ("inc", "built", "opened") and (wd_year(v)[0] or 0) < (wd_year(it[k])[0] or 0):
                it[k] = v  # several dates: the earliest
    rows = []
    for q, it in items.items():
        lat, lon = _point(it.get("coord"))
        if lat is None:
            continue
        kind = _kind(it["classes"])
        code = it.get("code") if cn_list and cn.CODE.match(it.get("code") or "") else None
        if cn_list:
            kind = cn.kind(code, it.get("zh"), it["classes"], kind or "building")
        if kind is None:
            continue
        built, how = None, None
        for k, word in (("inc", "inception"), ("built", "construction"), ("opened", "opened")):
            y = wd_year(it.get(k))[0]
            if y is not None:
                built, how = y, word
                break
        era_text = (cn_eras or {}).get(code or "") if cn_list else None
        era_y, era_en = cn.era_year(era_text)
        if built is None and era_y is not None:
            built, how = era_y, "start of the era it is listed under"
        gone = wd_year(it.get("gone"))[0]
        ruin = bool(it["cons"] & RUINOUS or set(it["classes"]) & RUIN_CLASSES) or (bool(cn_list) and cn.is_ruin(code, it.get("zh")))
        state = "gone" if it["cons"] & DEMOLISHED else "ruin" if ruin else "gone" if gone is not None else "standing"
        if gone is not None and built is not None and gone < built:
            gone = None
        links = int(it.get("links") or 0)
        nz = it.get("nz")
        props = {
            "kind": kind, "cls": next((v for v in it["classes"].values() if v), None), "built": built, "built_how": how,
            "state": state, "gone_y": gone if state == "gone" else None,
            "ruin_y": (gone if gone is not None else UNKNOWN_SINCE) if state == "ruin" else None,
            "img": _file(it.get("img")), "cat": it.get("cat"), "site": it.get("site"),
            "osm": f"w{it['osmw']}" if it.get("osmw") else f"r{it['osmr']}" if it.get("osmr") else None,
            "nz": nz, "desig": it["desig"][:2] or None, "links": links, "wiki": it.get("article"), "voyage": it.get("voyage"),
            "list": f"cn_{cn_list}" if cn_list else None, "code": code,
            "zh": it["zh"] if cn_list and it.get("zh") and it["zh"] != it["eLabel"] else None,
            "era": era_text, "era_en": era_en if era_text else None,
            "list_kind": cn.LIST_WORD.get(code.split("-")[2]) if code else None,
        }
        rank = (1 if links >= 20 else 2 if links >= 8 or nz_list or nz or (cn_list == "national" and links >= 2) else 3)
        rows.append(("historic_places", q, it["eLabel"], rank, {k: v for k, v in props.items() if v is not None},
                     [it.get("iso3")], {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]}))
    return rows


def _bindings(path: Path) -> list[dict] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))["results"]["bindings"]
    except (json.JSONDecodeError, KeyError, UnicodeDecodeError):
        log.warning("historic_places: %s is not a whole query result (the query service may have run out of time); "
                    "skipped", path.name)
        return None


class WikidataHeritage(Connector):
    source_id = "historic_places"
    switch = "historic_places_fetch"
    fetch_every_days = 28
    fetch_version = 3  # 2: a group that runs out of time is asked class by class (palaces were missing); 3: China's lists

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def _ask(self, name: str, q: str, raw_dir: Path) -> bool:
        path = raw_dir / f"{name}.json"
        try:
            self.get(f"{ENDPOINT}?format=json&query={quote(q)}", path, cached=False)
        except (ConnectorError, httpx.HTTPError) as exc:
            log.warning("historic_places: %s query failed (%s)", name, exc)
            path.unlink(missing_ok=True)
            return False
        finally:
            time.sleep(3)
        if not _whole(path):
            log.warning("historic_places: %s ran out of time at the query service", name)
            path.unlink(missing_ok=True)
            return False
        return True

    def _eras(self, raw_dir: Path) -> None:
        """The Chinese Wikipedia pages of the national list's batches (for each place's era); a
        page that fails keeps last month's copy, and its places keep no year."""
        for stem, url in cn.era_pages():
            path = raw_dir / f"{stem}.txt"
            try:
                self.get(url, path)
            except (ConnectorError, httpx.HTTPError) as exc:
                log.warning("historic_places: China list page %s failed (%s); eras from the last copy", stem, exc)
            finally:
                time.sleep(1)

    def download(self, raw_dir: Path, release: str) -> str:
        got = 0
        for old in raw_dir.glob("places_*__*.json"):  # one-class answers from an earlier month
            old.unlink(missing_ok=True)
        for name, q in heritage_queries():
            if self._ask(name, q, raw_dir):
                got += 1
                continue
            # the whole group was too much: one class at a time
            for part, pq in class_queries(name.removeprefix("places_")):
                got += self._ask(part, pq, raw_dir)
        if not got:
            raise ConnectorError("historic_places: every query failed; the query service may be busy, try again later")
        self._eras(raw_dir)
        return ENDPOINT

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows: dict[str, tuple] = {}
        cn_eras = cn.eras(raw_dir)
        for path in sorted(raw_dir.glob("places_*.json")):
            if (bindings := _bindings(path)) is not None:
                cn_list = path.stem.removeprefix("places_cn_").split("__")[0] if path.stem.startswith("places_cn_") else None
                for r in place_rows(bindings, nz_list=path.stem == "places_nz_list", cn_list=cn_list, cn_eras=cn_eras):
                    old = rows.get(r[1])
                    # Found twice (a castle on the NZ list, a palace on China's): the better kind, the
                    # lower rank, and what either answer knows (the list's number and era too)
                    if old is None:
                        rows[r[1]] = r
                        continue
                    best, other = (r, old) if KIND_ORDER.index(r[4]["kind"]) < KIND_ORDER.index(old[4]["kind"]) else (old, r)
                    props = {**other[4], **best[4]}
                    if best[4].get("built") is None and other[4].get("built") is not None:
                        props["built"], props["built_how"] = other[4]["built"], other[4].get("built_how")
                    rows[r[1]] = (*best[:3], min(r[3], old[3]), props, *best[5:])
        if not rows:
            raise ConnectorError(f"historic_places: nothing read from {raw_dir}")
        log.info("historic_places: %s places (%s)", len(rows),
                 ", ".join(f"{k} {sum(r[4]['kind'] == k for r in rows.values())}" for k in KIND_ORDER))
        self.history_queries = {"geo_features": stage_geo(con, list(rows.values()))}
        return EMPTY_OBSERVATIONS


# ----------------------------------------------------------------------------- OpenStreetMap outlines
HISTORIC = "castle|fort|manor|palace|citadel|pa"
SITE_MIN_M2 = 30  # a tower house is small


def outline_query(w: float, s: float, size: float) -> str:
    b = f"({s},{w},{s + size},{w + size})"
    return (f'[out:json][timeout:180][maxsize:268435456];('
            f'nwr["historic"~"^({HISTORIC})$"]{b};'
            f'nwr["historic"="archaeological_site"]["site_type"="fortification"]{b};'
            f'nwr["ref:nz:heritage"]{b};'
            f'way["building"~"^(castle|palace|cathedral)$"]["name"]{b};'
            f');out body geom;')


START = re.compile(r"(-?\d{3,4})")
CENTURY = re.compile(r"^\s*(?:c\.?\s*)?C(\d{1,2})\b", re.I)


def osm_year(v: str | None) -> int | None:
    """start_date as a year: '1871', '1871-05', 'c. 1250', '~1250', '1250..1300' (the first),
    'C13' (the 13th century's start, 1200)."""
    if not v:
        return None
    m = CENTURY.match(v)
    if m:
        return (int(m.group(1)) - 1) * 100
    m = START.search(v)
    return int(m.group(1)) if m else None


def osm_kind(t: dict) -> str:
    h = (t.get("historic") or "").lower()
    if h == "castle":
        ct = (t.get("castle_type") or "").lower()
        return "palace" if ct in ("palace", "schloss") else "house" if ct in ("manor", "stately") else "castle"
    if h in ("fort", "citadel") or t.get("site_type") == "fortification":
        return "pa" if (t.get("fortification_type") or "").lower() == "pa" or h == "pa" else "fort"
    if h == "pa":
        return "pa"
    if h == "palace" or t.get("building") == "palace":
        return "palace"
    if h == "manor":
        return "house"
    if t.get("building") in ("cathedral", "church"):
        return "church"
    if t.get("building") == "castle":
        return "castle"
    return "building"


def outline_rows(body: dict) -> list[tuple]:
    """geo_features rows (layer historic_outlines): each site's outline (rank 1 for a hectare and
    more, else 2), or a point (rank 9, never drawn) for a place mapped as one point, with the map's
    visiting details: opening hours, fee or charge, access, tourism and website."""
    rows = []
    for el in body.get("elements") or []:
        t = el.get("tags") or {}
        name = t.get("name:en") or t.get("name")
        wd = t.get("wikidata") if re.fullmatch(r"Q\d+", t.get("wikidata") or "") else None
        if not name and not wd:
            continue
        if el.get("type") == "node":
            if "lon" not in el or not (wd or t.get("ref:nz:heritage")):
                continue
            geom, area = {"type": "Point", "coordinates": [round(el["lon"], 6), round(el["lat"], 6)]}, 0.0
        else:
            geom, area = element_polygons(el, hull_nodes=False)
            if not geom or area < SITE_MIN_M2:
                continue
        props = {
            "kind": osm_kind(t), "wd": wd, "nz": t.get("ref:nz:heritage"), "start": osm_year(t.get("start_date")),
            "start_text": t.get("start_date"),
            "ruin": t.get("ruins") == "yes" or t.get("historic") == "ruins" or None,
            "hours": t.get("opening_hours"), "fee": t.get("fee"), "charge": t.get("charge"), "access": t.get("access"),
            "tourism": t.get("tourism"), "site": t.get("website") or t.get("contact:website") or t.get("url"),
            "heritage": t.get("heritage"), "ha": round(area / 1e4, 2) if area else None, "osm": f"{el['type']}/{el['id']}",
        }
        rank = 9 if area == 0 else 1 if area >= 1e4 else 2
        rows.append(("historic_outlines", f"{el['type'][0]}{el['id']}", name or "Historic place", rank,
                     {k: v for k, v in props.items() if v is not None}, [], geom))
    return rows


class OSMHistoricSites(OSMPowerSites):
    """Castle, fort, palace and heritage outlines from OpenStreetMap, read like the power plant
    grounds: one 10° square at a time through Overpass, New Zealand first, at most 20 minutes a
    refresh, resuming where it stopped; each square again after a year."""

    source_id = "osm_historic_sites"
    switch = "historic_sites_fetch"
    file_prefix = "osm_historic"
    stage_version = 1
    fetch_version = 1

    def query(self, w: float, s: float, size: float) -> str:
        return outline_query(w, s, size)

    def rows(self, body: dict) -> list[tuple]:
        return outline_rows(body)
