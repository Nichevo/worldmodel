"""Big oil and gas fields, and steel and cement plants: which lists feed the "Big oil and gas
fields" map layer, how the build merges them, the kinds a field is sorted into, the units its
output is kept in, and the fields typed in by hand (oil_gas_fields.yaml: the giants and every
New Zealand field, each tied to the crude grade it feeds).

Each list's connector stores its own map layer (fields_<list>); the build merges them into one
layer 'big_fields', one dot where two lists have the same field: a dot within MATCH_KM of one
already kept with a similar name, or within SAME_KM whatever its name. The earlier list in
SOURCES names and places the field; output comes from the list with the newest year (official
yearly figures win a tie); operator, owners, years and status from the first list that gives
them.

Output is kept as thousand barrels of oil equivalent a day (kboe/d), split into oil (oil,
condensate and NGL, thousand barrels a day) and gas (million cubic metres a day), so fields of
every list can be sized and compared on one scale."""

from __future__ import annotations

from worldmodel_contract import catalogue

LAYER_ID = "big_fields"
OUTLINES = "field_outlines"      # geo_features layer: official field outlines (Norway, UK)
MINE_OUTLINES = "mine_outlines"  # geo_features layer: the mining polygons' shapes
SITES = "industry_sites"         # geo_features layer: steel and cement works grounds, oil platforms (OpenStreetMap)

# Order matters: the first list that has a field names and places it.
SOURCES: dict[str, dict] = {
    "typed": {"short": "Typed in", "source_id": None, "layer": None},
    "sodir": {"short": "Sodir (Norway)", "source_id": "sodir_fields", "layer": "fields_sodir"},
    "nsta": {"short": "NSTA (UK)", "source_id": "nsta_fields", "layer": "fields_nsta"},
    "nz": {"short": "MBIE reserves (NZ)", "source_id": "nz_petroleum_reserves", "layer": "fields_nz"},
    "gem": {"short": "GEM extraction tracker", "source_id": "gem_oil_gas_fields", "layer": "fields_gem"},
    "wikidata": {"short": "Wikidata", "source_id": "wikidata_fields", "layer": "fields_wikidata"},
}
OFFICIAL = {"sodir", "nsta", "nz"}  # official yearly figures: their output wins a tie on the year
MATCH_KM = 25.0      # a dot this close with a similar name is the same field (fields are big, positions rough)
SAME_KM = 3.0        # ... and this close, whatever the names
NAME_SIMILAR = 0.5   # share of name words in common

# What comes out of a field: key -> name, map colour.
KINDS: dict[str, dict] = {
    "oil": {"name": "Mainly oil", "colour": "#5c3d1e"},
    "gas": {"name": "Mainly gas", "colour": "#2f7fc1"},
    "both": {"name": "Oil and gas", "colour": "#7a4fa3"},
}
STATUSES = ("producing", "being built", "found", "shut")
SETTINGS = ("onshore", "offshore", "deep water")  # deep water: more than 500 m of sea

# Unit conversions to the layer's units.
BBL_PER_M3 = 6.2898          # barrels in a standard cubic metre of oil
BOE_PER_KSM3_GAS = 6.29      # barrels of oil equivalent in a thousand cubic metres of gas (1,000 m3 ~ 1 m3 of oil)
GJ_PER_BOE = 6.12            # energy in a barrel of oil equivalent
TWH_PER_BCM = 10.0           # electricity-free energy in a billion cubic metres of gas, roughly (for shares of a country's gas)

# The sector pages the Fields cards go on, and which kinds each shows.
SECTOR_KINDS = {"oil": ("oil", "both"), "gas": ("gas", "both")}

# Steel and cement plants (GEM trackers, saved by hand): the layer each list makes and its units.
PLANTS: dict[str, dict] = {
    "steel": {"source_id": "gem_steel_plants", "layer": "steel_plants", "sector": "steel", "name": "Steel plants",
              "unit": "thousand tonnes of crude steel a year", "colour": "#5a6b7b"},
    "cement": {"source_id": "gem_cement_plants", "layer": "cement_plants", "sector": "cement", "name": "Cement plants",
               "unit": "million tonnes of cement a year", "colour": "#9c8f7a"},
}
# Steel making routes (from a plant's equipment words): key -> name, map colour.
STEEL_ROUTES: dict[str, dict] = {
    "bf": {"name": "Blast furnace (iron ore and coal)", "colour": "#495057", "words": ("bf", "bof", "blast furnace", "basic oxygen")},
    "dri": {"name": "Direct reduction (gas or hydrogen)", "colour": "#2b8a3e", "words": ("dri", "direct reduc", "hbi")},
    "eaf": {"name": "Electric arc (mostly scrap)", "colour": "#1c7ed6", "words": ("eaf", "electric arc", "induction")},
    "other": {"name": "Other or not given", "colour": "#868e96", "words": ()},
}


def status_of(text: str | None) -> str | None:
    """A list's status words as one of STATUSES."""
    if not text:
        return None
    t = str(text).lower()
    if any(w in t for w in ("shut", "ceased", "abandon", "decommission", "closed", "cancel", "mothball", "retired", "inactive")):
        return "shut"
    if any(w in t for w in ("construction", "development", "approved for production", "being built", "fid")):
        return "being built"
    if any(w in t for w in ("discover", "found", "proposed", "pre-", "explor", "appraisal", "evaluation", "announced")):
        return "found"
    if any(w in t for w in ("produc", "operat", "active", "running", "in production")):
        return "producing"
    return None


def kind_of(text: str | None) -> str | None:
    """'OIL', 'GAS/CONDENSATE', 'Oil and gas', 'oil field' -> oil, gas or both."""
    if not text:
        return None
    t = str(text).lower()
    oil, gas = "oil" in t or "crude" in t or "petroleum" in t, "gas" in t
    if oil and gas:
        return "both"
    if gas or "condensate" in t:
        return "gas"
    if oil:
        return "oil"
    return None


def kind_from_output(oil_kbd: float | None, gas_mcmd: float | None) -> str | None:
    """oil, gas or both from how much of each a field gives (both: neither is 80% of the energy)."""
    o = oil_kbd or 0.0
    g = (gas_mcmd or 0.0) * BOE_PER_KSM3_GAS  # thousand boe a day
    if o + g <= 0:
        return None
    share = o / (o + g)
    return "oil" if share >= 0.8 else "gas" if share <= 0.2 else "both"


def boe_kbd(oil_kbd: float | None, gas_mcmd: float | None) -> float | None:
    if oil_kbd is None and gas_mcmd is None:
        return None
    return round((oil_kbd or 0.0) + (gas_mcmd or 0.0) * BOE_PER_KSM3_GAS, 2)


def source_of_layer(layer: str) -> str | None:
    return next((k for k, s in SOURCES.items() if s["layer"] == layer), None)


def typed() -> list[dict]:
    """Fields typed in by hand (oil_gas_fields.yaml)."""
    return list((catalogue._yaml_copy("oil_gas_fields.yaml") or {}).get("fields", []))


def typed_by_name(country: str) -> dict[str, dict]:
    """The typed fields of one country by lower-case name and every other name (for lists with no positions)."""
    out = {}
    for f in typed():
        if f.get("c") != country:
            continue
        for n in [f["name"], *(f.get("aka") or [])]:
            out[str(n).lower()] = f
    return out


def validate() -> list[str]:
    """Problems in the typed fields (run by the tests)."""
    problems = []
    codes = {c["code"] for c in catalogue.entity_codes() if c["scheme"] == "iso3"}
    grades = {x.get("id") for x in ((catalogue._yaml_copy("sector_grades.yaml") or {}).get("oil") or {}).get("grades", []) or []}
    seen = set()
    for f in typed():
        n = f.get("name", "?")
        if (n, f.get("c")) in seen:
            problems.append(f"oil_gas_fields.yaml: {n} twice")
        seen.add((n, f.get("c")))
        if f.get("c") not in codes:
            problems.append(f"oil_gas_fields.yaml: {n} country {f.get('c')} unknown")
        if f.get("kind") not in KINDS:
            problems.append(f"oil_gas_fields.yaml: {n} kind {f.get('kind')} unknown")
        if f.get("status", "producing") not in STATUSES:
            problems.append(f"oil_gas_fields.yaml: {n} status {f.get('status')} unknown")
        if f.get("setting") and f["setting"] not in SETTINGS:
            problems.append(f"oil_gas_fields.yaml: {n} setting {f['setting']} unknown")
        if not (-90 <= float(f.get("lat", 99)) <= 90 and -180 <= float(f.get("lon", 999)) <= 180):
            problems.append(f"oil_gas_fields.yaml: {n} lat/lon out of range")
        if (f.get("oil_kbd") is not None or f.get("gas_mcmd") is not None) and not f.get("year"):
            problems.append(f"oil_gas_fields.yaml: {n} output needs its year")
        if f.get("grade") and grades and f["grade"] not in grades:
            problems.append(f"oil_gas_fields.yaml: {n} grade {f['grade']} not in sector_grades.yaml")
        for a, b in (("found", "first"), ("first", "shut")):
            if f.get(a) and f.get(b) and f[b] < f[a]:
                problems.append(f"oil_gas_fields.yaml: {n} {b} before {a}")
    return problems
