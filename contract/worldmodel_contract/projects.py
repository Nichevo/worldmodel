"""Projects being built: the kinds of project, the size rule each must pass to be watched, the
stages a project moves through as the satellite sees it, and how a watched project's life goes
(being built, in review, then kept as history).

The data side merges every list that says what is under construction into one map layer
(LAYER_ID, worldmodel_data/projects.py); the app picks from that layer a few at a time and checks
each picked project from satellite pictures every month (worldmodel_api/projectwatch.py).
"""

from __future__ import annotations

import math
import re
import unicodedata

LAYER_ID = "projects_building"
SITES = "construction_sites"  # geo_features layer: OpenStreetMap's roads, rail lines, sites and towers being built

NZ = "NZL"
KEY = ("AUS", "GBR", "USA")  # the key countries get a lower bar than the rest of the world

# Each kind: label, unit of its size, the size rule (world, key countries, New Zealand; None = any
# size, or no size known), the side of the box watched (km) when only a point is known, and colour.
KINDS: dict[str, dict] = {
    "power": {"label": "Power stations", "one": "Power station", "unit": "MW", "rule": (500, 200, 20), "km": 2.0, "colour": "#e8590c"},
    "mine": {"label": "Mines", "one": "Mine", "unit": "Mt a year", "rule": (5, 2, None), "km": 5.0, "colour": "#8d6e63"},
    "oil_gas": {"label": "Oil and gas fields", "one": "Oil or gas field", "unit": "million boe", "rule": (100, 50, None), "km": 4.0, "colour": "#495057"},
    "steel": {"label": "Steel works", "one": "Steel works", "unit": "Mt a year", "rule": (1.0, 0.5, None), "km": 3.0, "colour": "#5c7cfa"},
    "cement": {"label": "Cement works", "one": "Cement works", "unit": "Mt a year", "rule": (1.0, 0.5, None), "km": 1.5, "colour": "#adb5bd"},
    "chemicals": {"label": "Chemical plants", "one": "Chemical plant", "unit": "kt a year", "rule": (500, 200, None), "km": 2.0, "colour": "#9c36b5"},
    "lng": {"label": "LNG and refineries", "one": "LNG terminal or refinery", "unit": "Mt a year", "rule": (None, None, None), "km": 2.5, "colour": "#0b7285"},
    "factory": {"label": "Chip, battery and car factories", "one": "Factory", "unit": "", "rule": (None, None, None), "km": 1.5, "colour": "#d6336c"},
    "datacentre": {"label": "Data centres", "one": "Data centre", "unit": "MW", "rule": (100, 50, None), "km": 1.0, "colour": "#1971c2"},
    "dam": {"label": "Dams", "one": "Dam", "unit": "MW", "rule": (None, None, None), "km": 3.0, "colour": "#1c7ed6"},
    "port": {"label": "Ports", "one": "Port", "unit": "", "rule": (None, None, None), "km": 3.0, "colour": "#1098ad"},
    "airport": {"label": "Airports", "one": "Airport", "unit": "", "rule": (None, None, None), "km": 5.0, "colour": "#748ffc"},
    "rail": {"label": "Big rail lines", "one": "Rail line", "unit": "km", "rule": (20, 10, 1), "km": 1.5, "colour": "#862e9c"},
    "road": {"label": "Motorways and expressways", "one": "Motorway", "unit": "km", "rule": (10, 5, 1), "km": 1.5, "colour": "#f08c00"},
    "bridge": {"label": "Big bridges", "one": "Bridge", "unit": "m long", "rule": (500, 300, 100), "km": 1.5, "colour": "#e67700"},
    "tunnel": {"label": "Tunnels", "one": "Tunnel", "unit": "km", "rule": (2, 1, 0.3), "km": 1.5, "colour": "#5f3dc4"},
    "suburb": {"label": "New suburbs", "one": "New suburb", "unit": "ha", "rule": (100, 50, 30), "km": 2.0, "colour": "#2b8a3e"},
    "tower": {"label": "Tall towers", "one": "Tower", "unit": "m tall", "rule": (200, 100, 100), "km": 0.6, "colour": "#343a40"},
    "stadium": {"label": "Stadiums", "one": "Stadium", "unit": "seats", "rule": (30000, 20000, None), "km": 0.8, "colour": "#40c057"},
    "hospital": {"label": "Big hospitals", "one": "Hospital", "unit": "beds", "rule": (None, None, None), "km": 0.8, "colour": "#fa5252"},
    "site": {"label": "Other big building sites", "one": "Building site", "unit": "ha", "rule": (100, 50, 30), "km": 2.0, "colour": "#868e96"},
}
# Kinds whose shape is a line (watched as a chain of boxes along it).
LINES = ("road", "rail", "tunnel", "bridge")

# The stages the satellite and the lists can show, in order. Stage moves only forward.
STAGES: list[tuple[str, str, str]] = [
    ("listed", "Listed", "A list says it is being built; nothing seen from space yet"),
    ("ground", "Ground broken", "Bare ground has appeared on the site"),
    ("spreading", "Spreading", "The worked ground is still growing"),
    ("structures", "Structures up", "Land has turned to built-up (roofs, concrete, tarmac)"),
    ("settling", "Settling", "The ground stopped changing"),
    ("working", "Lights on / working", "A list says it is running, or it has settled for months"),
]
STAGE_IDS = [s[0] for s in STAGES]

# A watched project's life.
LIVES = {"building": "Building", "review": "In review", "history": "Finished (history)"}
ENDS = {"finished": "Finished", "stalled": "Stalled", "cancelled": "Cancelled", "stopped": "Stopped by you",
        "unseen": "At sea: nothing to see from above", "same": "Part of another project here"}

# Defaults, all changeable in Settings > Satellite > Projects being built.
DEFAULTS = {
    "projects_on": True,           # the watch runs while the app runs
    "projects_per_month": 40,      # new projects added a month after the slow start (0 stops adding)
    "projects_paused": False,      # adding paused (the ones watched keep being checked)
    "projects_kinds": {},          # kind -> False to leave a kind out (all in by default)
    "projects_rules": {},          # kind -> world size rule (the key countries' and NZ's scale with it)
    "projects_first": "NZL,AUS,GBR,USA",  # countries taken first, in this order; then the rest by size
    "projects_every": "monthly",   # monthly or weekly checks
    "projects_review_checks": 6,   # checks after it looks finished, before it becomes history
    "projects_warn_gb": 10,        # warn when the kept checks pass this many GB
    "projects_fetch": True,        # a refresh reads the lists (EIA, REPD, Wikidata, GEM files...)
    "projects_osm_fetch": True,    # a refresh reads roads, rail, sites and towers being built from OpenStreetMap
}
EVERY_DAYS = {"monthly": 30, "weekly": 7}
# The slow start: this many on the first day, then RAMP_WEEKLY x RAMP_WEEKS spread a little a day over
# the next five weeks, then the monthly rate. The hand-typed big plants come in outside it.
RAMP_FIRST = 10
RAMP_WEEKLY = 20
RAMP_WEEKS = 4
STALL_MONTHS = 18        # no change for this long while building: stalled
SETTLED_CHECKS = 6       # settled this many monthly checks in a row: it looks finished
END_SEARCH_MONTHS = 24   # after finishing, sharper end pictures are looked for this long
FINISHED_YEARS = 2       # a list's 'operating since' this many years counts as just finished


def rule(kind: str, country: str | None, rules: dict | None = None) -> float | None:
    """The size a project of this kind in this country must reach (None: any size)."""
    k = KINDS.get(kind)
    if not k:
        return None
    world, key, nz = k["rule"]
    own = (rules or {}).get(kind)
    if isinstance(own, (int, float)) and own >= 0:  # your own world rule; the others keep their ratio to it
        if world:
            scale = own / world
            key = key * scale if key else key
            nz = nz * scale if nz else nz
        world = own
    if country == NZ:
        return nz
    if country in KEY:
        return key
    return world


def passes(kind: str, size: float | None, country: str | None, rules: dict | None = None) -> bool:
    """Whether a project is big enough to watch. Unknown size passes only where any size does,
    or where the list itself only holds big ones (factories, LNG, ports...)."""
    need = rule(kind, country, rules)
    if need is None or need == 0:
        return True
    if size is None:
        return False
    return size >= need


def bigness(kind: str, size: float | None, country: str | None, rules: dict | None = None) -> float:
    """How far over its rule a project is (for picking the biggest first); 1 when there is no rule."""
    need = rule(kind, country, rules)
    if not need or size is None:
        return 1.0
    return size / need


def box_km(kind: str, size: float | None = None, sub: str | None = None) -> float:
    """The side of the box watched round a project known only as a point."""
    base = KINDS.get(kind, {}).get("km", 2.0)
    if kind == "power" and size:
        s = (sub or "").lower()
        if "solar" in s:  # about 2 ha a megawatt
            return round(min(10.0, max(1.0, 1.4 * math.sqrt(size * 0.02))), 2)
        if "wind" in s:
            return round(min(12.0, max(2.0, math.sqrt(size * 0.3))), 2)
        if "hydro" in s or "pumped" in s:
            return 4.0
        return 2.0
    if kind in ("suburb", "site") and size:
        return round(min(8.0, max(0.8, 1.3 * math.sqrt(size / 100))), 2)
    return base


# ----------------------------------------------------------------------------- one piece of work, listed in parts
# OpenStreetMap lists a motorway's stretches, bridges, tunnels and the ground around it one by one.
PARTS_OF = ("road", "rail", "tunnel", "bridge", "suburb", "site")  # which one stands for the rest, first ones first
PARTS_KM = 40.0
_PLAIN = {"the", "of", "and", "to", "at", "a", "new", "project", "construction", "state", "highway", "motorway", "expressway", "freeway", "road", "link",
          "bridge", "bridges", "viaduct", "tunnel", "tunnels", "railway", "rail", "line", "site", "building", "being", "built", "suburb",
          "subdivision", "development", "on", "over", "under", "stage"}
NAMELESS = ("building site", "new suburb being built")


def name_words(name: str) -> set[str]:
    """The words that tell a project from others: no macrons, no general words. A stage's number stays."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower().replace("'", "")
    return {w for w in re.findall(r"[a-z0-9]+", s) if w not in _PLAIN}


def nameless(name: str) -> bool:
    return str(name or "").strip().lower().startswith(NAMELESS)


def same_work(a: dict, b: dict) -> bool:
    """Whether two entries (kind, name, lon, lat) are parts of one road, rail line or development."""
    if a.get("kind") not in PARTS_OF or b.get("kind") not in PARTS_OF:
        return False
    wa, wb = name_words(a.get("name") or ""), name_words(b.get("name") or "")
    if not (wa <= wb or wb <= wa) or all(w.isdigit() for w in wa & wb):  # "State Highway 1" says too little
        return False
    k = math.cos(math.radians((a["lat"] + b["lat"]) / 2))
    return math.hypot((a["lon"] - b["lon"]) * 111.32 * k, (a["lat"] - b["lat"]) * 110.574) <= PARTS_KM


# ----------------------------------------------------------------------------- typed-in plants
TYPED = "Typed in"  # the short name of the hand-typed list on a project's card


def typed_factories() -> list[dict]:
    """The big chip, battery and car plants typed in by hand (catalogues/big_factories.yaml), as
    GeoJSON point features of kind 'factory', status 'building', marked first (picked before the
    rest of the queue) and approx (the place is the middle of the site, to a couple of km)."""
    from worldmodel_contract import catalogue

    out = []
    for r in (catalogue._yaml("big_factories.yaml") or {}).get("factories", []) or []:
        try:
            lon, lat = float(r["lon"]), float(r["lat"])
        except (KeyError, TypeError, ValueError):
            continue
        props = {"id": f"typed:{r['id']}", "name": r["name"], "kind": "factory", "status": "building", "country": r.get("c"),
                 "sub": r.get("sub"), "owner": r.get("owner"), "begun": r.get("begun"), "expected": r.get("expected"),
                 "what": r.get("what"), "url": r.get("url"), "approx": True, "first": True, "box_km": r.get("km")}
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": {k: v for k, v in props.items() if v not in (None, "")}})
    return out


# ----------------------------------------------------------------------------- status words
def status_of(text) -> str | None:
    """A list's status words as building, finished, cancelled or None (planned, unknown)."""
    t = str(text or "").strip().lower()
    if not t:
        return None
    if any(w in t for w in ("cancel", "shelved", "withdrawn", "refused", "abandon")):
        return "cancelled"
    if any(w in t for w in ("pre-construction", "pre construction", "preconstruction", "decommission", "retired", "mothball", "closed",
                                 "awaiting", "planning", "application", "permitted", "announced", "proposed")):
        return None
    if any(w in t for w in ("construction", "being built", "under development", "development", "(u)", "(v)", "(ts)", "commission")):
        return "building"
    if any(w in t for w in ("operat", "producing", "in use", "running", "completed", "complete", "open")):
        return "finished"
    return None


# EIA-860M status codes of planned generators.
EIA_BUILDING = ("(U)", "(V)", "(TS)")

# What Wikidata calls a thing, as one of KINDS (first match wins); None leaves it out (stations...).
WIKIDATA_WORDS: list[tuple[str, str | None]] = [
    ("station located", None), ("railway station", None), ("metro station", None), ("underground station", None), ("tram stop", None),
    ("bus station", None), ("bus stop", None), ("railway stop", None), ("elevated station", None), ("interchange station", None),
    ("terminus", None), ("depot", None), ("platform", None), ("stop", None), ("proposed", None),
    ("power station", "power"), ("power plant", "power"), ("wind farm", "power"), ("solar", "power"), ("photovoltaic", "power"),
    ("energy storage", "power"), ("nuclear", "power"), ("geothermal", "power"),
    ("dam", "dam"), ("reservoir", "dam"),
    ("stadium", "stadium"), ("arena", "stadium"),
    ("skyscraper", "tower"), ("tower", "tower"), ("high-rise", "tower"), ("office building", "tower"), ("apartment building", "tower"),
    ("hotel", "tower"), ("building", "tower"),
    ("bridge", "bridge"), ("viaduct", "bridge"),
    ("tunnel", "tunnel"),
    ("airport", "airport"), ("aerodrome", "airport"),
    ("container terminal", "port"), ("port", "port"), ("harbour", "port"), ("harbor", "port"),
    ("data center", "datacentre"), ("data centre", "datacentre"),
    ("semiconductor", "factory"), ("gigafactory", "factory"), ("factory", "factory"), ("assembly plant", "factory"), ("fab", "factory"),
    ("refinery", "lng"), ("lng", "lng"),
    ("steel", "steel"), ("cement", "cement"), ("chemical", "chemicals"),
    ("mine", "mine"),
    ("hospital", "hospital"),
    ("motorway", "road"), ("expressway", "road"), ("highway", "road"), ("freeway", "road"), ("road", "road"),
    ("high-speed rail", "rail"), ("railway line", "rail"), ("rail line", "rail"), ("railway", "rail"),
]


def wikidata_kind(class_label: str | None) -> str | None:
    t = str(class_label or "").lower()
    for w, k in WIKIDATA_WORDS:
        if re.search(rf"\b{re.escape(w)}", t):
            return k
    return None


def gem_power_sub(kind_text: str | None) -> str:
    """GEM's power types in a word for the card (solar, wind, hydro, nuclear, coal, gas, ...)."""
    t = str(kind_text or "").lower()
    for w in ("solar", "wind", "hydro", "nuclear", "coal", "geothermal", "bio"):
        if w in t:
            return "bioenergy" if w == "bio" else w
    if "oil" in t or "gas" in t:
        return "gas or oil"
    return t[:30] or "power"


def validate() -> list[str]:
    errs = []
    for k, v in KINDS.items():
        if len(v["rule"]) != 3:
            errs.append(f"{k}: rule needs (world, key, NZ)")
        if not re.match(r"^#[0-9a-f]{6}$", v["colour"]):
            errs.append(f"{k}: colour")
    for _, k in WIKIDATA_WORDS:
        if k is not None and k not in KINDS:
            errs.append(f"wikidata word maps to unknown kind {k}")
    return errs
