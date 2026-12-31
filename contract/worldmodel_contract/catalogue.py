"""Load and check the catalogues shipped in worldmodel_contract/catalogues/."""

from __future__ import annotations

import copy
import csv
import re
from datetime import date
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

CATALOGUE_DIR = Path(str(resources.files("worldmodel_contract") / "catalogues"))

ENTITY_TYPES = ("country", "historical_country", "world", "continent", "subregion", "intermediate_region",
                "bloc", "alliance", "group", "income_group", "custom", "zone", "organisation", "armed_group",
                "subnational")
# Zones (the Arctic, space, the high seas) are places beyond any one country, and organisations
# (the UN, Comecon) and armed groups (Al-Qaeda) are not countries either: none is a group of members.
BEYOND_TYPES = ("zone", "organisation", "armed_group")
# Areas inside a country (New Zealand's regions, US states and counties), listed in subdivisions.csv with their parent.
SUB_TYPES = ("subnational",)
GROUP_TYPES = tuple(t for t in ENTITY_TYPES if t not in ("country", "historical_country") + BEYOND_TYPES + SUB_TYPES)


class Aggregation(BaseModel):
    method: Literal["sum", "weighted_mean", "ratio", "none"]
    weight: str | None = None
    numerator: str | None = None
    denominator: str | None = None
    multiplier: float = 1.0

    @model_validator(mode="after")
    def _check(self) -> "Aggregation":
        if self.method == "weighted_mean" and not self.weight:
            raise ValueError("weighted_mean needs a weight")
        if self.method == "ratio" and not (self.numerator and self.denominator):
            raise ValueError("ratio needs a numerator and a denominator")
        return self


class IndicatorSource(BaseModel):
    source_id: str
    series: str
    scale: float = 1.0
    notes: str = ""


class Indicator(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str
    description: str
    synonyms: list[str] = []
    domain: str
    unit: str
    decimals: int = 1
    frequency: Literal["A", "Q", "M", "W", "D"] = "A"  # W: weekly, stored as daily rows on the week's date
    breakdowns: list[str] = []
    aggregation: Aggregation
    bounds: tuple[float, float]
    sources: list[IndicatorSource]
    default_on: bool = True  # shown in the map page's menus until switched off on the Indicators page
    # standard (an agreed definition), established (a widely used index) or exploratory (new, pilot, rough);
    # None takes the source's (see quality.py)
    definition: Literal["standard", "established", "exploratory"] | None = None


class ManualFile(BaseModel):
    """A file saved by hand into var/manual/<source>: always (by_hand), or when the site refuses a refresh."""
    by_hand: bool
    get: str  # where to download it
    what: str  # which file, and how
    optional: bool = False  # nice to have: never listed as something to do until a file is in its folder
    files: list[str] = []  # name patterns (pt_*.csv) that tell the inbox a downloaded file is this source's


class Scraper(BaseModel):
    """A source read from web pages rather than files or an API (listed on Data status)."""
    run: str  # how it runs: on refresh, from a button, or a .bat tool
    reads: str  # which pages and how many, and how far apart
    setting: str = ""  # the Settings switch or limit that governs it, if any


class Source(BaseModel):
    id: str
    name: str
    short_name: str
    publisher: str
    url: str
    licence: str
    licence_url: str
    commercial_use: bool
    cadence: str
    attribution: str
    status: Literal["active", "planned"]
    default_rank: int
    manual: ManualFile | None = None
    scraper: Scraper | None = None
    # How far the source is trusted, 1 to 5 (5: national statistics offices and the UN, World Bank, IMF,
    # OECD; 4: long-running research sets; 3: NGO and think-tank indices; 2: crowd-sourced or scraped).
    # None: figures this app works out itself.
    standing: int | None = Field(default=None, ge=1, le=5)
    definition: Literal["standard", "established", "exploratory"] = "standard"  # the default for its indicators
    docs_url: str = ""  # the official documentation of its API or download (the Source guide links it)


class Entity(BaseModel):
    entity_id: str
    name: str
    short_name: str
    type: str
    iso3: str = ""
    iso2: str = ""
    m49: str = ""
    valid_from: date | None = None
    valid_to: date | None = None
    synonyms: str = ""
    description: str = ""

    @property
    def is_group(self) -> bool:
        return self.type in GROUP_TYPES


def _csv(name: str) -> list[dict[str, str]]:
    with (CATALOGUE_DIR / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


# libyaml's C loader reads the catalogues about eight times faster than the pure-Python one.
YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _yaml(name: str):
    with (CATALOGUE_DIR / name).open(encoding="utf-8") as f:
        return yaml.load(f, Loader=YAML_LOADER)  # noqa: S506 - a safe loader


def ended_figures() -> list[dict]:
    """Figures known to have ended, with why (source_changes.py)."""
    return _yaml_kept("ended_figures.yaml") or []


@lru_cache
def _yaml_kept(name: str):
    return _yaml(name)


def _yaml_copy(name: str):
    """A catalogue read once and then handed out as a fresh copy, for callers that may change it."""
    return copy.deepcopy(_yaml_kept(name))


def _none_if_blank(row: dict[str, str]) -> dict[str, str | None]:
    return {k: (v if v != "" else None) for k, v in row.items()}


@lru_cache
def indicators() -> dict[str, Indicator]:
    return {d["id"]: Indicator(**d) for d in _yaml("indicators.yaml")}


def source_indicators(path: Path) -> list[Indicator]:
    """Indicators a source lists itself, saved by its connector beside a vintage
    (indicators.json): for example every World Bank WDI series. Each comes from
    that one source and starts switched off unless the file says otherwise."""
    import json

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    return [Indicator(**{"default_on": False, **d}) for d in data]


@lru_cache
def sources() -> dict[str, Source]:
    return {d["id"]: Source(**d) for d in _yaml("sources.yaml")}


@lru_cache
def source_subjects() -> dict[str, str]:
    """What each source and live feed is about (source_subjects.yaml): its id and one subject, in the order the subjects are listed."""
    return {sid: d["name"] for d in _yaml("source_subjects.yaml") for sid in d["sources"]}


@lru_cache
def entities() -> dict[str, Entity]:
    out = {}
    for r in _csv("entities.csv"):
        e = Entity(**{k: v for k, v in r.items() if v != "" or k in ("entity_id", "name", "short_name", "type")})
        out[e.entity_id] = e
    return out


def entity_codes() -> list[dict[str, str | None]]:
    return [_none_if_blank(r) for r in _csv("entity_codes.csv")]


def memberships() -> list[dict[str, str | None]]:
    return [_none_if_blank(r) for r in _csv("memberships.csv")]


@lru_cache
def currencies() -> list[dict[str, str | None]]:
    """Which currency each country (and the euro area, as "eu") uses, with the dates it used it."""
    return [_none_if_blank(r) for r in _csv("currencies.csv")]


@lru_cache
def subdivisions() -> list[dict[str, str | None]]:
    """Areas inside a country (New Zealand's regions): entity_id, parent_id, level, code."""
    return [_none_if_blank(r) for r in _csv("subdivisions.csv")]


def successions() -> list[dict[str, str | None]]:
    return [_none_if_blank(r) for r in _csv("successions.csv")]


def notable_episodes() -> list[dict[str, str | None]]:
    """Curated episodes (capital-spending booms, bubbles), each with the source it was typed from."""
    return [_none_if_blank(r) for r in _csv("notable_episodes.csv")]


def streams() -> list[dict]:
    return _yaml_copy("streams.yaml")


def topics() -> list[dict]:
    """Topic pages: id, name, intro, map (an indicator) and indicators, in reading order."""
    return _yaml_copy("topics.yaml")


def api_keys() -> list[dict]:
    """The API key register: which sources need a key, where to get it, what it unlocks."""
    return _yaml_copy("api_keys.yaml")


@lru_cache
def feed_docs() -> dict[str, dict]:
    """A plain explanation of each live feed (feed_docs.yaml): how the app talks to it, how the key is
    sent, a sample answer in the service's own layout and the fields the app reads from it."""
    return _yaml("feed_docs.yaml") or {}


@lru_cache
def release_calendar() -> list[dict]:
    """Release dates typed in from official schedules (release_calendar.yaml)."""
    return _yaml("release_calendar.yaml") or []


@lru_cache
def market_symbols() -> dict:
    """Market symbols (Yahoo style) matched to the app's figures, for other apps on the PC
    (market_symbols.yaml): symbols, data_countries, data_figures, related, bundle_pairs."""
    data = _yaml("market_symbols.yaml") or {}
    return {"symbols": data.get("symbols") or {}, "data_countries": data.get("data_countries") or {},
            "data_figures": data.get("data_figures") or {}, "related": data.get("related") or [],
            "bundle_pairs": data.get("bundle_pairs") or []}


@lru_cache
def inventions() -> dict:
    """Inventions over time (inventions.yaml): categories with their default related series,
    names of the long-run series used, and each invention with its year (negative for BC),
    category, place, what it is, Wikipedia article and the series on its card."""
    data = _yaml("inventions.yaml") or {}
    cats = list(data.get("categories", []))
    defaults = {c["id"]: list(c.get("related", [])) for c in cats}
    out = []
    for i in data.get("inventions", []):
        i = dict(i)
        i["year"] = int(i["year"])
        i["approx"] = bool(i.get("approx", False))
        i["spread"] = list(i.get("spread") or [])
        i["related"] = list(i.get("related") or []) or defaults.get(i["category"], [])
        out.append(i)
    out.sort(key=lambda i: i["year"])
    # Expected inventions ("Coming next"): a year range [early, middle, late] from named sources.
    future = []
    for f in data.get("future", []):
        f = dict(f)
        f["range"] = [int(y) for y in f["range"]]
        f["maybe_never"] = bool(f.get("maybe_never", False))
        for k in ("sources", "measures", "built_on"):
            f[k] = list(f.get(k) or [])
        future.append(f)
    future.sort(key=lambda f: (f["range"][1], f["range"][0]))
    return {"categories": [{"id": c["id"], "name": c["name"]} for c in cats], "measures": dict(data.get("measures", {})),
            "inventions": out, "future": future}


@lru_cache
def weapons() -> dict:
    """Weapons through time (weapons.yaml): levels, timeline lanes, each region's dates for each
    level, nuclear states, weapons (first known use, place, common use, the Seshat variable that
    records it, spread by region), turning-point battles and the Aotearoa section."""
    data = _yaml("weapons.yaml") or {}
    levels = [{**lv, "id": int(lv["id"])} for lv in data.get("levels", [])]
    lanes = list(data.get("lanes", []))
    lane_ids = {ln["id"] for ln in lanes}
    out = []
    for w in data.get("weapons", []):
        w = dict(w)
        if w["lane"] not in lane_ids:
            raise ValueError(f"weapons.yaml: {w['id']} has unknown lane {w['lane']}")
        w["year"] = int(w["year"])
        w["common"] = int(w["common"]) if w.get("common") is not None else None
        w["approx"] = bool(w.get("approx", False))
        w["level"] = int(w["level"])
        w["spread"] = {k: int(v) for k, v in (w.get("spread") or {}).items()}
        w["seshat"] = w.get("seshat") or None
        out.append(w)
    out.sort(key=lambda w: w["year"])
    known = {w["id"] for w in out}
    battles = []
    for b in data.get("battles", []):
        b = dict(b)
        b["year"] = int(b["year"])
        missing = [x for x in b.get("weapons", []) if x not in known]
        if missing:
            raise ValueError(f"weapons.yaml: battle {b['id']} names unknown weapons {missing}")
        battles.append(b)
    battles.sort(key=lambda b: b["year"])
    region_levels = {r: {int(k): int(v) for k, v in lv.items()} for r, lv in (data.get("region_levels") or {}).items()}
    nuclear = [{**n, "from": int(n["from"]), "to": int(n["to"]) if n.get("to") is not None else None} for n in data.get("nuclear", [])]
    aot = dict(data.get("aotearoa") or {})
    aot["events"] = sorted((dict(e) for e in aot.get("events", [])), key=lambda e: e["year"])
    return {"levels": levels, "lanes": lanes, "region_levels": region_levels, "nuclear": nuclear, "weapons": out,
            "battles": battles, "aotearoa": aot}


FP_FOODS = ("farming", "hunting", "fishing", "gathering", "herding")
FP_KINDS = ("war", "battle", "siege", "revolution", "treaty", "massacre", "removal", "epidemic", "famine", "built", "city")


@lru_cache
def first_peoples() -> dict:
    """First peoples of North America (first_peoples.yaml): {families: {id: {name, color}}, nations:
    [{id, name, from, to, lat, lon, radius_km, family, food, match, wiki, note}], events: [{id, kind,
    title, year, end_year, lat, lon, place, deaths, wiki}], population: {estimates, census, source},
    shares: [{entity, people, year, count, any, total, url, share, share_any}]}."""
    data = _yaml("first_peoples.yaml") or {}
    fams = {k: dict(v) for k, v in (data.get("families") or {}).items()}
    nations = []
    for n in data.get("nations", []):
        n = dict(n)
        if n.get("family") not in fams:
            raise ValueError(f"first_peoples.yaml: nation {n['id']} has unknown family {n.get('family')}")
        if n.get("food") not in FP_FOODS:
            raise ValueError(f"first_peoples.yaml: nation {n['id']} has unknown food {n.get('food')}")
        if int(n["from"]) > int(n["to"]):
            raise ValueError(f"first_peoples.yaml: nation {n['id']} ends before it starts")
        n["match"] = [str(m) for m in n.get("match") or []]
        n["radius_km"] = float(n.get("radius_km") or 100)
        nations.append(n)
    events = []
    for e in data.get("events", []):
        e = dict(e)
        if e["kind"] not in FP_KINDS:
            raise ValueError(f"first_peoples.yaml: event {e['id']} has unknown kind {e['kind']}")
        e["end_year"] = int(e.get("end_year") or e["year"])
        events.append(e)
    ids = [x["id"] for x in nations + events]
    if len(ids) != len(set(ids)):
        raise ValueError("first_peoples.yaml: ids must be unique")
    pop = dict(data.get("population") or {})
    shares = []
    for s in data.get("shares", []):
        s = dict(s)
        s["share"] = round(100 * s["count"] / s["total"], 2)
        if s.get("any"):
            s["share_any"] = round(100 * s["any"] / s["total"], 2)
        shares.append(s)
    return {"families": fams, "nations": sorted(nations, key=lambda n: n["from"]), "events": events,
            "population": {"estimates": list(pop.get("estimates") or []), "census": list(pop.get("census") or []),
                           "source": pop.get("source", "")},
            "shares": shares}


@lru_cache
def port_labour() -> dict:
    """Port strikes and port labour agreements typed in from news (port_labour.yaml): {kinds,
    strikes: [{id, title, country, kind, start, end, approx, ports, ref}], agreements: [{id, name,
    employer, union, country, ports, end (date text or None), status, past: [{ended, strike}], ref,
    search}]}. Dates come back as YYYY-MM-DD text."""
    data = _yaml("port_labour.yaml") or {}
    kinds = dict(data.get("kinds") or {})
    strikes = []
    for s in data.get("strikes", []):
        s = dict(s)
        if s["kind"] not in kinds:
            raise ValueError(f"port_labour.yaml: strike {s['id']} has unknown kind {s['kind']}")
        s["start"], s["end"] = str(s["start"]), str(s.get("end") or s["start"])
        if s["end"] < s["start"]:
            raise ValueError(f"port_labour.yaml: strike {s['id']} ends before it starts")
        s["approx"] = bool(s.get("approx", False))
        s["ports"] = [str(p) for p in s.get("ports") or []]
        strikes.append(s)
    statuses = {"settled", "bargaining", "ballot", "notice", "expired"}
    agreements = []
    for a in data.get("agreements", []):
        a = dict(a)
        if a.get("status", "settled") not in statuses:
            raise ValueError(f"port_labour.yaml: agreement {a['id']} has unknown status {a['status']}")
        a["status"] = a.get("status") or "settled"
        a["end"] = str(a["end"]) if a.get("end") else None
        a["ports"] = [str(p) for p in a.get("ports") or []]
        a["past"] = [{**p, "ended": str(p["ended"]), "strike": bool(p.get("strike"))} for p in a.get("past") or []]
        agreements.append(a)
    ids = [x["id"] for x in strikes + agreements]
    if len(ids) != len(set(ids)):
        raise ValueError("port_labour.yaml: ids must be unique")
    return {"kinds": kinds, "strikes": sorted(strikes, key=lambda s: s["start"]),
            "agreements": sorted(agreements, key=lambda a: a["end"] or "9999")}


@lru_cache
def eras() -> dict:
    """Era names for the map's history mode by region (eras.yaml): {"eras": {region: [{from, to,
    name}]}, "boxes": {region: [[west, south, east, north]]}} for regions picked before history.yaml's."""
    data = _yaml("eras.yaml") or {}
    out = {}
    for region, rows in (data.get("eras") or {}).items():
        eras_ = [{"from": int(a), "to": int(b), "name": str(n)} for a, b, n in rows]
        for x, y in zip(eras_, eras_[1:]):
            if x["to"] != y["from"]:
                raise ValueError(f"eras.yaml: {region} has a gap or overlap at {x['to']}")
        out[region] = eras_
    return {"eras": out, "boxes": {k: [list(map(float, b)) for b in v] for k, v in (data.get("boxes") or {}).items()}}


@lru_cache
def episodes() -> dict:
    """Big episodes typed in from economic histories (episodes.yaml): kinds and, for each
    episode, its dates, countries, summary, timeline, charts and links. Dates come back as
    text (YYYY, YYYY-MM or YYYY-MM-DD)."""
    data = _yaml("episodes.yaml") or {}
    out = []
    for e in data.get("episodes", []):
        e = dict(e)
        e["start"], e["end"] = str(e["start"]), str(e["end"])
        e["timeline"] = [{**t, "date": str(t["date"])} for t in e.get("timeline", [])]
        out.append(e)
    return {"kinds": data.get("kinds", {}), "episodes": out}


@lru_cache
def bank_crises() -> dict:
    """The IMF's list of systemic banking crises (bank_crises.yaml), as spells in order of country and year;
    `to` is None where the list gives no last year."""
    data = dict(_yaml("bank_crises.yaml") or {})
    loose = {(e, int(y)) for e, ys in (data.pop("borderline", None) or {}).items() for y in ys}
    data["spells"] = [{"entity_id": e, "from": int(y[0]), "to": int(y[1]) if len(y) > 1 else None, "borderline": (e, int(y[0])) in loose}
                      for e, ys in data.pop("crises", {}).items() for y in ys]
    return data


@lru_cache
def shocks() -> dict:
    """Big shocks on timelines (shocks.yaml): groups and areas, each with the series it can show,
    the countries offered, how shocks are compared (index or points), the window compared and the
    shocks with a one-line note. Starts come back as text (YYYY-MM)."""
    data = _yaml("shocks.yaml") or {}
    areas = []
    for a in data.get("areas", []):
        a = dict(a)
        a["window"] = [int(x) for x in a.get("window") or (6, 18)]
        a["entities"] = list(a.get("entities") or [])
        a["choices"] = [{"entity": "world", **c} for c in a.get("choices", [])]
        a["shocks"] = [{**x, "start": str(x["start"]), "only": list(x.get("only") or [])} for x in a.get("shocks", [])]
        areas.append(a)
    return {"groups": dict(data.get("groups", {})), "areas": areas}


@lru_cache
def city_scores() -> dict:
    """Scores made from several city figures (city_scores.yaml), such as City stress: for
    each score its parts (a city indicator, its weight, and whether higher is worse), the
    fewest parts a city needs, and published scores to show beside ours."""
    data = _yaml("city_scores.yaml") or {}
    return {s["id"]: s for s in data.get("scores", [])}


@lru_cache
@lru_cache
def stress_now() -> dict:
    """Country stress now (stress_now.yaml): its parts with their scales, caps and weights, the days
    looked at, and how many parts must jump in one week for the 'jumping together' flag."""
    data = _yaml("stress_now.yaml") or {}
    return {"window_days": int(data.get("window_days", 30)), "together": int(data.get("together", 3)), "parts": data.get("parts") or [],
            "groups": data.get("groups") or [], "past_from": int(data.get("past_from", 2018)),
            "building_up": data.get("building_up") or {"high_pressures": 3, "max_deaths3": 25}}


@lru_cache
def whatif() -> dict:
    """'What if it's cut' (whatif.yaml): for each chokepoint, the routes through it as two weighted sides."""
    data = _yaml("whatif.yaml") or {}
    return data.get("chokepoints") or {}


@lru_cache
def beginnings() -> dict:
    """Religions, writing systems and languages typed in with a year and a place, and which
    borders a ruler's state counts for (beginnings.yaml)."""
    data = _yaml("beginnings.yaml") or {}
    return {"beginnings": data.get("beginnings") or [], "ruler_states": data.get("ruler_states") or {}}


def history() -> dict:
    """The Long history page's set-up: powers, China's dynasties, regions, series, factors,
    hand-dated periods, the cycle's stages and voyages (history.yaml)."""
    return _yaml("history.yaml")


@lru_cache
def nature() -> dict:
    """Pollution and nature set-up (nature.yaml): the pest watch list, hand-checked events
    (animal disease, pest incursions, smoke across borders), climate pledges, species
    comebacks and restoration projects."""
    return _yaml("nature.yaml")


@lru_cache
def transport() -> dict:
    """Transport and networks set-up (transport.yaml): which countries sit on each shipping
    chokepoint, hand-checked events (cable cuts, pipeline damage, canal closures), the
    waterway regions read from OpenStreetMap and the big rivers."""
    return _yaml("transport.yaml")


@lru_cache
def blocs() -> dict:
    """The map's Alliances and blocs layer (blocs.yaml): the groups offered first, their colours, the
    times a member was suspended without leaving, and (Antarctic Treaty) the members drawn stronger.
    Who belonged when is in memberships.csv."""
    return _yaml("blocs.yaml")


@lru_cache
def congestion() -> dict:
    """Congestion set-up (congestion.yaml): the world's busiest airports for the busy-hours
    list, published airport limits (caps, curfews, slot levels) with their sources, the live
    train feeds and each network's time zone."""
    return _yaml("congestion.yaml")


@lru_cache
def groups() -> dict:
    """What each group of countries is (groups.yaml): its kind, whether an attack on one binds the
    others, how it decides, who leads it. Members are in memberships.csv."""
    data = _yaml("groups.yaml") or {}
    return {"kinds": dict(data.get("kinds") or {}), "groups": dict(data.get("groups") or {}),
            "checked_until": data.get("checked_until")}


def group_roles() -> list[dict[str, str | None]]:
    """Observers, partners, candidates, associates and the suspended of each group (group_roles.csv)."""
    return [_none_if_blank(r) for r in _csv("group_roles.csv")]


def history_powers() -> dict[str, dict]:
    """Every power and dynasty by id, the dynasties-only ones too (group china)."""
    h = history()
    out = {p["id"]: dict(p) for p in h["powers"]}
    for d in h["china_dynasties"]:
        if d["id"] in out:
            out[d["id"]]["group"] = "china"
        else:
            out[d["id"]] = {"era": "dynasty", "group": "china", "entity": "CHN", "colour": None, **d}
    return out


def driver_graph() -> dict:
    return _yaml("driver_graph.yaml")


@lru_cache
def connections() -> dict:
    """The Connections page's own joins (connections.yaml): the forecast models and what each
    reads and forecasts, the menu's pages with the data areas each shows, and the stories with
    the figures each draws."""
    data = _yaml("connections.yaml") or {}
    return {"models": list(data.get("models", [])), "pages": list(data.get("pages", [])),
            "stories": list(data.get("stories", []))}


def validate() -> list[str]:
    """Cross-check the catalogues. Returns a list of problems; empty means fine."""
    problems: list[str] = []
    try:
        inds, srcs, ents = indicators(), sources(), entities()
    except Exception as exc:  # pydantic or YAML error
        return [f"catalogue failed to load: {exc}"]

    if len(ents) != len(_csv("entities.csv")):
        problems.append("duplicate entity_id in entities.csv")
    for e in ents.values():
        if e.type not in ENTITY_TYPES:
            problems.append(f"entity {e.entity_id}: unknown type {e.type}")

    for i in inds.values():
        if i.bounds[0] > i.bounds[1]:
            problems.append(f"indicator {i.id}: bounds reversed")
        for s in i.sources:
            if s.source_id not in srcs:
                problems.append(f"indicator {i.id}: unknown source {s.source_id}")
        a = i.aggregation
        for ref in (a.weight, a.numerator, a.denominator):
            if ref and ref not in inds:
                problems.append(f"indicator {i.id}: aggregation refers to unknown indicator {ref}")

    seen = set()
    for c in entity_codes():
        if c["entity_id"] not in ents:
            problems.append(f"entity_codes: unknown entity {c['entity_id']}")
        key = (c["scheme"], c["code"], c["valid_from"])
        if key in seen:
            problems.append(f"entity_codes: duplicate {key}")
        seen.add(key)

    for m in memberships():
        g, mem = ents.get(m["group_id"]), ents.get(m["member_id"])
        if g is None or not g.is_group:
            problems.append(f"memberships: {m['group_id']} is not a group entity")
        if mem is None:
            problems.append(f"memberships: unknown member {m['member_id']}")
        if m["valid_from"] and m["valid_to"] and m["valid_from"] > m["valid_to"]:
            problems.append(f"memberships: {m['group_id']}/{m['member_id']} ends before it starts")

    for r in group_roles():
        if r["group_id"] not in ents or not ents[r["group_id"]].is_group:
            problems.append(f"group_roles: {r['group_id']} is not a group entity")
        if r["entity_id"] not in ents:
            problems.append(f"group_roles: unknown entity {r['entity_id']}")
    gfacts = groups()
    for gid, g in gfacts["groups"].items():
        if gid not in ents:
            problems.append(f"groups.yaml: unknown group {gid}")
        if g.get("kind") not in gfacts["kinds"]:
            problems.append(f"groups.yaml: {gid} has unknown kind {g.get('kind')}")

    for s in successions():
        for k in ("predecessor_id", "successor_id"):
            if s[k] not in ents:
                problems.append(f"successions: unknown entity {s[k]}")

    keys = set()
    for n in notable_episodes():
        if n["entity_id"] not in ents:
            problems.append(f"notable_episodes: unknown entity {n['entity_id']}")
        if n["event_key"] in keys:
            problems.append(f"notable_episodes: duplicate {n['event_key']}")
        keys.add(n["event_key"])
        if n["precision"] not in ("day", "month", "year"):
            problems.append(f"notable_episodes: {n['event_key']} precision must be day, month or year")
        if n["end_date"] and n["end_date"] < n["start_date"]:
            problems.append(f"notable_episodes: {n['event_key']} ends before it starts")

    for st in streams():
        if st["indicator"] not in inds:
            problems.append(f"stream {st['name']}: unknown indicator {st['indicator']}")
        for eid in st.get("entities", []):
            if eid not in ents:
                problems.append(f"stream {st['name']}: unknown entity {eid}")
        if st.get("members_of") and st["members_of"] not in ents:
            problems.append(f"stream {st['name']}: unknown group {st['members_of']}")

    graph = driver_graph()
    node_ids = {n["id"] for n in graph["nodes"]}
    for n in node_ids:
        if not n.startswith("assumption:") and n not in inds:
            problems.append(f"driver graph: node {n} is not an indicator")
    for link in graph["links"]:
        for k in ("from", "to"):
            if link[k] not in node_ids:
                problems.append(f"driver graph: link refers to unknown node {link[k]}")
    for b in blocs().get("blocs") or []:
        g = ents.get(b.get("id"))
        if g is None or not g.is_group:
            problems.append(f"blocs.yaml: {b.get('id')} is not a group entity")
        for sus in b.get("suspended") or []:
            if sus.get("member") not in ents:
                problems.append(f"blocs.yaml: {b.get('id')} suspends unknown member {sus.get('member')}")
        for mem in (b.get("stronger") or {}):
            if mem not in ents:
                problems.append(f"blocs.yaml: {b.get('id')} has unknown stronger member {mem}")
    from worldmodel_contract import sectors  # sectors.yaml refers back to entities

    problems += sectors.validate()
    from worldmodel_contract import pressures, research

    problems += research.validate() + pressures.validate()
    return problems


# ----------------------------------------------------------------------------- country names
# Spellings event sources use that the entity names and synonyms do not cover.
# A name that meant different states at different times maps by date in country_by_name.
NAME_ALIASES = {
    "usa": "USA", "us": "USA", "united states of america": "USA", "uk": "GBR", "great britain": "GBR",
    "england": "GBR", "south korea": "KOR", "korea south": "KOR", "republic of korea": "KOR", "korea": "KOR",
    "north korea": "PRK", "korea north": "PRK", "democratic people s republic of korea": "PRK",
    "burma": "MMR", "myanmar burma": "MMR", "ivory coast": "CIV", "cote d ivoire": "CIV",
    "congo kinshasa": "COD", "democratic republic of congo": "COD", "dr congo": "COD", "drc": "COD", "zaire": "COD",
    "congo d r": "COD", "d r congo": "COD", "lao p d r": "LAO",
    "congo brazzaville": "COG", "republic of congo": "COG", "congo": "COG", "east timor": "TLS", "timor leste": "TLS",
    "cape verde": "CPV", "swaziland": "SWZ", "eswatini": "SWZ", "macedonia": "MKD", "north macedonia": "MKD",
    "fyr macedonia": "MKD", "czech republic": "CZE", "czechia": "CZE", "the gambia": "GMB", "gambia": "GMB",
    "laos": "LAO", "vietnam": "VNM", "viet nam": "VNM", "russia": "RUS", "iran": "IRN", "syria": "SYR",
    "bolivia": "BOL", "venezuela": "VEN", "tanzania": "TZA", "moldova": "MDA", "turkey": "TUR", "turkiye": "TUR",
    "brunei": "BRN", "taiwan": "TWN", "palestine": "PSE", "west bank and gaza": "PSE", "gaza": "PSE",
    "vatican": "VAT", "holy see": "VAT", "micronesia": "FSM", "saint lucia": "LCA",
    "saint kitts and nevis": "KNA", "saint vincent and the grenadines": "VCT", "bosnia": "BIH",
    "bosnia herzegovina": "BIH", "bosnia and herzegovina": "BIH", "kyrgyzstan": "KGZ", "slovakia": "SVK",
    "hong kong": "HKG", "macau": "MAC", "macao": "MAC", "reunion": "REU", "curacao": "CUW",
    "west germany": "DEU", "federal republic of germany": "DEU", "germany west": "DEU",
    "east germany": "DDR", "germany east": "DDR", "german democratic republic": "DDR",
    "ussr": "SUN", "soviet union": "SUN", "north yemen": "YAR", "yemen arab republic": "YAR",
    "south yemen": "YMD", "yemen people s republic": "YMD", "czechoslovakia": "CSK",
    "serbia and montenegro": "SCG", "netherlands antilles": "ANT", "kosovo": "XKX",
    "kyrgyz republic": "KGZ", "slovak republic": "SVK", "micronesia fed sts": "FSM", "egypt arab republic": "EGY",
    "yemen republic": "YEM", "iran islamic republic": "IRN", "venezuela rb": "VEN", "lao pdr": "LAO",
    "naoero": "NRU", "libyan arab jamahiriya": "LBY", "united arab republic": "EGY",
    "kingdom of bahrain": "BHR", "kingdom of saudi arabia": "SAU", "republic of moldova": "MDA", "united republic of tanzania": "TZA",
}
# name -> [(until, entity)]: the first whose `until` is on or after the date wins.
NAMES_BY_DATE = {
    "yugoslavia": [(date(1992, 4, 26), "YUG"), (date(2006, 6, 3), "SCG"), (date(9999, 12, 31), "SRB")],
    "serbia": [(date(2006, 6, 3), "SCG"), (date(9999, 12, 31), "SRB")],
    "russia": [(date(1991, 12, 25), "SUN"), (date(9999, 12, 31), "RUS")],
    "yemen": [(date(1990, 5, 21), "YAR"), (date(9999, 12, 31), "YEM")],
    "germany": [(date(9999, 12, 31), "DEU")],
}


def name_key(name: str, keep_brackets: bool = False) -> str:
    """A spelling-insensitive form of a country name: lower case, no accents, punctuation or 'the'."""
    import re
    import unicodedata

    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"['`]", "", s)
    s = re.sub(r",\s*the$", "", s.strip())
    s = (s if keep_brackets else re.sub(r"\(.*?\)", " ", s)).replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\b(the|of|and)\b", " ", s)
    s = re.sub(r"\b(rep|repub)\b", "republic", s)
    s = re.sub(r"\bdem\b", "democratic", s)
    s = re.sub(r"\b(st|ste)\b", "saint", s)
    return re.sub(r"\s+", " ", s).strip()


@lru_cache
def _names() -> dict[str, str]:
    out: dict[str, str] = {}
    seen: dict[str, set[str]] = {}
    for e in entities().values():
        if e.type not in ("country", "historical_country"):
            continue
        for n in (e.name, e.short_name, *e.synonyms.split("|")):
            if n:
                out.setdefault(name_key(n, keep_brackets=True), e.entity_id)
                seen.setdefault(name_key(n), set()).add(e.entity_id)
        # "Moldova, Republic of" -> "republic moldova" (the UN's "Republic of Moldova")
        if "," in e.name:
            head, tail = e.name.split(",", 1)
            out.setdefault(name_key(f"{tail} {head}"), e.entity_id)
    for k, ids in seen.items():  # "Virgin Islands" alone is either; keep only names that are not
        if len(ids) == 1:
            out.setdefault(k, next(iter(ids)))
    out.update({name_key(k): v for k, v in NAME_ALIASES.items()})
    return out


def country_by_name(name: str, on: date | None = None) -> str | None:
    """The entity id for a country name as an event source spells it, on a date
    (for names that meant different states at different times), or None."""
    keys = [name_key(name or "", keep_brackets=True), name_key(name or "")]
    if "," in (name or ""):  # "Korea, South", "Congo, Dem. Rep."
        head, tail = name.split(",", 1)
        keys.append(name_key(f"{tail} {head}"))
    for key in filter(None, keys):
        if on and key in NAMES_BY_DATE:
            return next(e for until, e in NAMES_BY_DATE[key] if on <= until)
        if key in _names():
            return _names()[key]
    return None


@lru_cache
def learn() -> dict:
    """The Learn page's quiz topics (indicators questions are made from) and guided tours (learn.yaml)."""
    return _yaml("learn.yaml") or {"quiz": [], "tours": []}


@lru_cache
def economy_now() -> dict:
    """The Economy now card's figures in groups, the World grid's country sets, the Markets tab's
    rows, the Currencies page's choices and the price indexes made for one country (economy_now.yaml)."""
    data = _yaml("economy_now.yaml") or {}
    return {"groups": data.get("groups") or [], "sets": data.get("sets") or [], "markets": data.get("markets") or [],
            "currencies": data.get("currencies") or {}, "own_index": data.get("own_index") or {}}


@lru_cache
def scorecard() -> dict:
    """The Scorecard page's measures in groups, its ready-made country sets and default countries (scorecard.yaml)."""
    return _yaml("scorecard.yaml") or {"groups": [], "sets": [], "default_countries": []}


def _states(items: list[str]) -> list[dict]:
    """"Name|from-to|from-to" -> {name, years: [[from, to], ...]} (no years: the whole war)."""
    out = []
    for it in items or []:
        name, *spans = str(it).split("|")
        out.append({"name": name.strip(), "years": [[int(x) for x in re.fullmatch(r"(-?\d+)-(-?\d+)", s.strip()).groups()] for s in spans]})
    return out


@lru_cache
def campaigns() -> list[dict]:
    """Past wars told step by step on the Map's history mode (campaigns.yaml), oldest first."""
    out = []
    for w in (_yaml("campaigns.yaml") or {}).get("wars", []):
        w = dict(w)
        if w["from"] > w["to"] or not w.get("steps"):
            raise ValueError(f"campaigns.yaml: {w['id']} has no steps, or ends before it starts")
        for s in ("a", "b"):
            w[s] = {**w[s], "states": _states(w[s].get("states"))}
        steps = []
        for st in w["steps"]:
            where = f"campaigns.yaml: {w['id']}, {st['title']}"
            if not w["from"] <= st["year"] <= w["to"]:
                raise ValueError(f"{where}: {st['year']} is outside the war")
            moves = []
            for side, *line in st.get("moves") or []:
                if side not in ("a", "b") or len(line) < 2:
                    raise ValueError(f"{where}: a move needs a side (a or b) and two places or more")
                moves.append({"side": side, "line": line})
            battles = []
            for name, lon, lat, won in st.get("battles") or []:
                if won not in ("a", "b", "-"):
                    raise ValueError(f"{where}: {name} was won by a, b or -")
                battles.append({"name": name, "lon": lon, "lat": lat, "won": None if won == "-" else won})
            steps.append({**st, "moves": moves, "battles": battles, "front": st.get("front")})
        out.append({**w, "steps": steps, "towns": w.get("towns") or [], "split": w.get("split"), "ground": w.get("ground"), "north": w.get("north")})
    if len({w["id"] for w in out}) != len(out):
        raise ValueError("campaigns.yaml: ids must be unique")
    return sorted(out, key=lambda w: w["from"])


@lru_cache
def trade_routes() -> list[dict]:
    """Old trade routes (trade_routes.yaml), in the order they came into use."""
    out = []
    for r in (_yaml("trade_routes.yaml") or {}).get("routes", []):
        if r["kind"] not in ("land", "river", "sea"):
            raise ValueError(f"trade_routes.yaml: {r['id']} has unknown kind {r['kind']}")
        if r["from"] >= r["to"] or not r.get("paths"):
            raise ValueError(f"trade_routes.yaml: {r['id']} has no path, or ends before it starts")
        out.append({**r, "layer": r.get("layer"), "stops": r.get("stops") or [], "links": [{"label": a, "url": b} for a, b in r.get("links") or []]})
    return sorted(out, key=lambda r: r["from"])


@lru_cache
def peoples() -> dict:
    """Which names in the historical-basemaps maps are peoples and cultures, what to call them, which
    years are read and which states count as newcomers (peoples.yaml)."""
    p = dict(_yaml("peoples.yaml") or {})
    p["names"] = frozenset(p.get("names") or [])
    p["rename"] = dict(p.get("rename") or {})
    p["newcomers"] = tuple(p.get("newcomers") or [])
    p["years"] = sorted(int(y) for y in p.get("years") or [])
    return p
