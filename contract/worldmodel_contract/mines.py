"""Big mines by metal: which lists feed the "Big mines" map layer, how the build merges them,
the metals they are sorted into, and the hand-typed lists (mines.yaml: mines the open lists
miss, New Zealand's working mines and lithium; mine_lead_times.yaml: how long new mines take).

Each list's connector stores its own map layer (mines_<list>); the build merges them into one
layer 'big_mines', keeping one dot where two lists have the same mine: a dot within MATCH_KM of
one already kept with a similar name, or within SAME_KM whatever its name. The earlier list in
SOURCES names and places the mine; output comes from the list with the newest year; owners,
opening year and status from the first list that gives them."""

from __future__ import annotations

from worldmodel_contract import catalogue

SOURCE_ID = "big_mines"   # the merged layer's own id (and its Settings switch is big_mines_fetch)
LAYER_ID = "big_mines"

# Order matters: the first list that has a mine names and places it.
SOURCES: dict[str, dict] = {
    "typed": {"short": "Typed in", "source_id": None, "layer": None},
    "production": {"short": "Open mine production database", "source_id": "mine_production", "layer": "mines_production"},
    "gem_iron": {"short": "GEM iron ore mines", "source_id": "gem_iron_mines", "layer": "mines_gem_iron"},
    "gem_coal": {"short": "GEM coal mines", "source_id": "gem_coal_mines", "layer": "mines_gem_coal"},
    "wikidata": {"short": "Wikidata", "source_id": "wikidata_mines", "layer": "mines_wikidata"},
}
MATCH_KM = 8.0       # a dot this close with a similar name is the same mine (mines are big)
SAME_KM = 1.5        # ... and this close, whatever the names
NAME_SIMILAR = 0.5   # share of name words in common

# The metals mines are sorted into: key -> name, map colour, the sector page and stage its
# card goes on, the unit its output is counted in, and the words that pick it out of a list's
# commodity names (lower case, matched as whole words). The order is the map key's order.
METALS: dict[str, dict] = {
    "copper": {"name": "Copper", "colour": "#b5622d", "sector": "copper", "stage": "copper_ore", "unit": "t copper",
               "words": ("copper", "cu")},
    "gold": {"name": "Gold", "colour": "#d4a106", "sector": "gold", "stage": "gold", "unit": "t gold", "words": ("gold", "au")},
    "iron": {"name": "Iron ore", "colour": "#8b3a2b", "sector": "steel", "stage": "iron_ore", "unit": "t iron ore",
             "words": ("iron", "iron ore", "fe", "ironsand", "ironsands", "magnetite", "hematite")},
    "coal": {"name": "Coal", "colour": "#343a40", "sector": "coal", "stage": "coal", "unit": "t coal",
             "words": ("coal", "lignite", "anthracite", "bituminous coal", "sub-bituminous coal", "coking coal", "thermal coal")},
    "lithium": {"name": "Lithium", "colour": "#7b8fa1", "sector": "lithium", "stage": "lithium_raw", "unit": "t lithium carbonate equivalent",
                "words": ("lithium", "li", "spodumene", "li2o")},
    "nickel": {"name": "Nickel", "colour": "#5c6f68", "sector": "nickel", "stage": "nickel_ore", "unit": "t nickel", "words": ("nickel", "ni")},
    "zinc": {"name": "Zinc", "colour": "#5f8aa0", "sector": "zinc", "stage": "zinc_ore", "unit": "t zinc", "words": ("zinc", "zn")},
    "silver": {"name": "Silver", "colour": "#a8b3bc", "sector": "silver", "stage": "silver", "unit": "t silver", "words": ("silver", "ag")},
    "lead": {"name": "Lead", "colour": "#6c6f86", "sector": "lead", "stage": "lead_ore", "unit": "t lead", "words": ("lead", "pb")},
    "pgm": {"name": "Platinum metals", "colour": "#9c7fb8", "sector": "platinum_metals", "stage": "pgm_ore", "unit": "t platinum metals",
            "words": ("pgm", "platinum", "palladium", "platinum group metals", "rhodium")},
    "cobalt": {"name": "Cobalt", "colour": "#2f5fb3", "sector": "cobalt", "stage": "cobalt_ore", "unit": "t cobalt", "words": ("cobalt", "co")},
    "molybdenum": {"name": "Molybdenum", "colour": "#4d7a5a", "sector": "molybdenum", "stage": "molybdenum_ore", "unit": "t molybdenum",
                   "words": ("molybdenum", "mo")},
    "uranium": {"name": "Uranium", "colour": "#8fb339", "sector": "uranium", "stage": "uranium", "unit": "t uranium oxide (U3O8)",
                "words": ("uranium", "u3o8")},
    "bauxite": {"name": "Bauxite", "colour": "#c2703d", "sector": "aluminium", "stage": "bauxite", "unit": "t bauxite",
                "words": ("bauxite", "aluminium", "aluminum", "alumina")},
    "tin": {"name": "Tin", "colour": "#8a9a5b", "sector": "tin", "stage": "tin_ore", "unit": "t tin", "words": ("tin", "sn")},
    "manganese": {"name": "Manganese", "colour": "#a14d6e", "sector": "manganese", "stage": "manganese_ore", "unit": "t manganese",
                  "words": ("manganese", "mn")},
    "diamonds": {"name": "Diamonds", "colour": "#4fb3bf", "sector": "gems", "stage": "diamonds", "unit": "t diamonds",
                 "words": ("diamond", "diamonds")},
    "rare_earths": {"name": "Rare earths", "colour": "#c06c84", "sector": "rare_earths", "stage": "rare_earths", "unit": "t rare earth oxides",
                    "words": ("rare earth", "rare earths", "rare-earth element", "rare earth element", "ree")},
    "phosphate": {"name": "Phosphate", "colour": "#6a994e", "sector": "fertilizer_p", "stage": "phosphate_rock", "unit": "t phosphate rock",
                  "words": ("phosphate", "phosphate rock", "phosphorite")},
    "potash": {"name": "Potash", "colour": "#bc4749", "sector": "fertilizer_k", "stage": "potash", "unit": "t potash",
               "words": ("potash", "potassium", "sylvite")},
    "other": {"name": "Other", "colour": "#868e96", "sector": None, "stage": None, "unit": "t", "words": ()},
}

# The open mine production database's commodity codes (commodities.csv) -> metal key. Iron and
# coal are read from minerals.csv and coal.csv instead.
PRODUCTION_CODES = {
    "Me.Cu": "copper", "Me.Au": "gold", "Me.Ag": "silver", "Me.Zn": "zinc", "Me.Pb": "lead", "Me.Ni": "nickel",
    "Me.Mo": "molybdenum", "Me.Co": "cobalt", "Me.pgm": "pgm", "Me.U3O8": "uranium", "Me.Mn": "manganese",
    "Me.Sn": "tin", "Nm.dia": "diamonds", "Me.Li2O": "lithium", "Me.Al2O3": "bauxite",
}
# Its primary_commodity names -> metal key ("Other mine" and "Other (poly)-metallic" are read from
# the commodities list instead).
PRODUCTION_PRIMARY = {"Coal": "coal", "Gold": "gold", "Iron": "iron", "Copper": "copper", "Zinc": "zinc", "Aluminium": "bauxite",
                      "Nickel": "nickel", "Silver": "silver"}

STATUSES = ("operating", "closed", "care and maintenance", "being built", "project")


def metal_of(text: str | None) -> str | None:
    """The metal key for a commodity name ("Copper", "Sub-bituminous coal", "PGM"), or None."""
    if not text:
        return None
    t = " ".join(str(text).lower().replace("/", " ").replace(",", " ").split())
    words = set(t.split())
    for key, m in METALS.items():
        for w in m["words"]:
            if (" " in w and w in t) or w in words:
                return key
    return None


def status_of(text: str | None) -> str | None:
    """A list's status words as one of STATUSES."""
    if not text:
        return None
    t = str(text).lower()
    if any(w in t for w in ("care and maintenance", "mothball", "suspend", "idle")):
        return "care and maintenance"
    if any(w in t for w in ("closed", "inactive", "retired", "stopped", "shut", "abandon", "depleted")):
        return "closed"
    if any(w in t for w in ("construction", "development", "being built")):
        return "being built"
    if any(w in t for w in ("project", "explor", "proposed", "permitting", "feasibility", "announced", "pre-")):
        return "project"
    if any(w in t for w in ("operat", "active", "producing", "running")):
        return "operating"
    return None


def source_of_layer(layer: str) -> str | None:
    return next((k for k, s in SOURCES.items() if s["layer"] == layer), None)


def typed() -> list[dict]:
    """Mines typed in by hand (mines.yaml)."""
    return list((catalogue._yaml_copy("mines.yaml") or {}).get("mines", []))


def lead_times() -> dict:
    """How long new mines take (mine_lead_times.yaml)."""
    return catalogue._yaml_copy("mine_lead_times.yaml") or {}


def metal_for_sector(sector_id: str) -> list[str]:
    return [k for k, m in METALS.items() if m["sector"] == sector_id]


def validate() -> list[str]:
    """Problems in the typed mines and lead times (run by the tests)."""
    problems = []
    codes = {c["code"] for c in catalogue.entity_codes() if c["scheme"] == "iso3"}
    seen = set()
    for m in typed():
        n = m.get("name", "?")
        if (n, m.get("c")) in seen:
            problems.append(f"mines.yaml: {n} twice")
        seen.add((n, m.get("c")))
        if m.get("c") not in codes:
            problems.append(f"mines.yaml: {n} country {m.get('c')} unknown")
        if m.get("metal") not in METALS:
            problems.append(f"mines.yaml: {n} metal {m.get('metal')} unknown")
        for x in m.get("also", []) or []:
            if x not in METALS:
                problems.append(f"mines.yaml: {n} also-metal {x} unknown")
        if not (-90 <= float(m.get("lat", 99)) <= 90 and -180 <= float(m.get("lon", 999)) <= 180):
            problems.append(f"mines.yaml: {n} lat/lon out of range")
        if m.get("status") and m["status"] not in STATUSES:
            problems.append(f"mines.yaml: {n} status {m['status']} unknown")
        if m.get("output") is not None and not m.get("year"):
            problems.append(f"mines.yaml: {n} output needs its year")
        if m.get("status") == "closed" and not m.get("closed"):
            problems.append(f"mines.yaml: {n} closed needs the year")
    lt = lead_times()
    for row in lt.get("by_metal", []):
        if row.get("metal") not in METALS:
            problems.append(f"mine_lead_times.yaml: metal {row.get('metal')} unknown")
        parts = row.get("parts")
        if parts and abs(sum(parts) - row["years"]) > 0.15:
            problems.append(f"mine_lead_times.yaml: {row.get('metal')} parts add to {sum(parts):.1f}, not {row['years']}")
        if row.get("source") not in (lt.get("sources") or {}):
            problems.append(f"mine_lead_times.yaml: {row.get('metal')} source {row.get('source')} not listed")
    for k in ("by_country", "by_period", "waiting"):
        for row in lt.get(k, []):
            if row.get("source") not in (lt.get("sources") or {}):
                problems.append(f"mine_lead_times.yaml: {k} row {row.get('name') or row.get('c') or row.get('period')} source not listed")
            if k in ("by_country", "waiting") and row.get("c") not in codes:
                problems.append(f"mine_lead_times.yaml: {k} country {row.get('c')} unknown")
    return problems
