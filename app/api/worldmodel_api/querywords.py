"""The query builder's word reader: plain words to a query (worldmodel_contract.openquery).

Rules first, from a word list made from the warehouse itself: indicator names and synonyms,
country and group names and codes, map layer nouns and their kinds (fuels, harbour sizes...),
numbers with units ("40k", "5 million", "500 MW", "10%") and comparison words ("above",
"at least", "between"). Whatever is left over is listed, and, if Settings allow it and Ollama
is running, the local model is asked to pick from the same list (it can only pick real fields;
its picks are marked so the page can show them)."""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field

import httpx

from worldmodel_contract import layer_details as layers

from worldmodel_contract.schema import EVENT_KINDS
from worldmodel_api import ai, userdata

_cache: dict[str, "Words"] = {}
_lock = threading.Lock()

# Words for the map layers beyond their own names (one and many).
LAYER_WORDS: dict[str, list[str]] = {
    "power_plants": ["power plant", "power plants", "power station", "power stations", "generating plant", "generating plants",
                     "generators", "power stations", "plants"],
    "hospitals": ["hospital", "hospitals"],
    "military_bases": ["military base", "military bases", "bases", "army bases", "air bases", "naval bases"],
    "ports": ["port", "ports", "seaports", "sea ports", "harbours", "harbors"],
    "airports": ["airport", "airports", "airfields"],
    "universities": ["university", "universities", "unis"],
    "companies": ["company", "companies", "big companies", "head offices", "firms"],
    "lng_terminals": ["lng terminal", "lng terminals", "lng"],
    "refineries": ["oil refinery", "oil refineries", "refinery", "refineries"],
    "heritage_sites": ["world heritage sites", "heritage sites", "unesco sites"],
    "visited_sites": ["most visited places", "tourist attractions", "attractions", "visited places"],
    "volcanoes": ["volcano", "volcanoes"],
    "earthquakes": ["earthquake", "earthquakes", "quakes"],
    "tide_gauges": ["tide gauge", "tide gauges"],
    "antarctic_stations": ["antarctic stations", "research stations"],
    "cable_landings": ["cable landing points", "landing points", "cable landings"],
    "chokepoints": ["chokepoints", "choke points", "shipping chokepoints"],
    "cables": ["undersea cables", "submarine cables", "cables"],
    "gas_pipelines": ["gas pipelines", "gas pipeline"],
    "oil_pipelines": ["oil pipelines", "oil pipeline", "pipelines"],
    "transit_stations": ["metro stations", "train stations", "rail stations", "stations"],
    "major_cities": ["cities of a million", "million cities", "big cities"],
    "conflict_events": ["fighting events", "conflict events", "battles", "attacks"],
}
SUBJECT_WORDS = {"countries": "countries", "country": "countries", "nations": "countries", "economies": "countries",
                 "cities": "cities", "city": "cities", "towns": "cities",
                 "states": "regions:state", "us states": "regions:state", "counties": "regions:county",
                 "us counties": "regions:county", "regions": "regions", "provinces": "regions"}
# Kinds of dated event: a list of them ("elections in NZ since 1990"), or in a years list a year
# when one was going on ("years when NZ had a recession").
EVENT_NOUNS = {"elections": "election", "election": "election", "general elections": "election",
               "leaders": "leader", "rulers": "leader", "prime ministers": "leader", "presidents": "leader",
               "heads of state": "leader", "heads of government": "leader", "leader": "leader",
               "wars": "conflict", "war": "conflict", "armed conflicts": "conflict", "conflicts": "conflict",
               "coups": "coup", "coup": "coup", "coups d'etat": "coup",
               "recessions": "recession", "recession": "recession", "booms": "boom", "boom": "boom",
               "disasters": "disaster", "disaster": "disaster", "natural disasters": "disaster",
               "epidemics": "epidemic", "epidemic": "epidemic", "pandemics": "epidemic", "pandemic": "epidemic",
               "banking crises": "crisis", "debt crises": "crisis", "financial crises": "crisis", "crises": "crisis",
               "crisis": "crisis", "banking crisis": "crisis", "debt crisis": "crisis", "financial crisis": "crisis",
               "inflation spikes": "inflation", "debt surges": "debt", "sanctions": "sanction", "treaties": "treaty",
               "summits": "summit", "imf programmes": "imf", "imf programs": "imf", "independence": "independence",
               "olympics": "sport", "world cups": "sport", "sporting events": "sport", "outbreaks": "animal_disease"}
YEARS_RE = re.compile(r"\b(?:which|what) years?\b|\byears? (?:when|where|that|in which)\b|\bin which years?\b"
                      r"|\bwhen (?:did|was|were|has|have|had)\b")
YEAR_TOKEN = re.compile(r"^(1[0-9]\d\d|20\d\d|21\d\d)$")
DECADE_TOKEN = re.compile(r"^(1[0-9]\d0|20\d0)s$")
DEATH_WORDS = ("deaths", "dead", "killed", "fatalities", "lives")
ALIASES = {"nz": "NZL", "new zealand": "NZL", "aotearoa": "NZL", "uk": "GBR", "britain": "GBR", "great britain": "GBR",
           "england": "GBR", "us": "USA", "usa": "USA", "america": "USA", "united states": "USA", "the us": "USA",
           "oz": "AUS", "aussie": "AUS", "eu": "eu", "europe": "europe"}
BIGGER = ["went above", "rose above", "passed", "pass", "exceeded", "topped", "more than", "greater than", "bigger than", "larger than", "higher than", "above", "over", "exceeding",
          "exceeds", "better than", "richer than", "older than", "taller than", "deeper than", ">"]
SMALLER = ["fell below", "dropped below", "went below", "fell under", "less than", "fewer than", "smaller than", "lower than", "below", "under", "beneath", "worse than",
           "poorer than", "younger than", "newer than", "<"]
AT_LEAST = ["at least", "no less than", "minimum of", "min", ">=", "or more"]
AT_MOST = ["at most", "no more than", "up to", "maximum of", "max", "<=", "or less", "or fewer"]
STOP = {"the", "a", "an", "of", "and", "with", "that", "which", "who", "are", "is", "have", "has", "having", "all", "any",
        "show", "me", "list", "find", "what", "where", "whose", "there", "their", "its", "in", "on", "for", "to", "by", "than",
        "from", "per", "each", "every", "them", "those", "these", "please", "give", "get", "be", "do", "does", "it", "as",
        "or", "at", "people", "within", "did", "was", "were", "had", "ever", "when", "km", "near", "around", "not", "but", "also", "both", "between", "?",
        "sorted", "sort", "ordered", "order", "ranked", "rank"}
SORT_WORDS = {"biggest", "largest", "highest", "most", "richest", "top", "smallest", "lowest", "least", "poorest"}
SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "mil": 1e6, "million": 1e6, "millions": 1e6, "b": 1e9, "bn": 1e9,
         "billion": 1e9, "billions": 1e9, "t": 1e12, "tn": 1e12, "trillion": 1e12}
NUM = re.compile(r"^\$?(nz\$|us\$)?(\d+(?:[.,]\d+)*)(k|m|mn|bn|b|tn|t)?(%|mw|gw|km|\$)?$", re.I)


@dataclass
class Words:
    """The word list for one warehouse build."""
    entities: dict[str, tuple[str, str]] = field(default_factory=dict)      # phrase -> (id, type)
    names: dict[str, str] = field(default_factory=dict)                     # id -> short name
    codes: dict[str, str] = field(default_factory=dict)                     # "NZL" (written in capitals) -> id
    indicators: dict[str, list[str]] = field(default_factory=dict)          # phrase -> [indicator ids], best first
    ind_meta: dict[str, dict] = field(default_factory=dict)
    layer_phrases: dict[str, str] = field(default_factory=dict)             # phrase -> layer id
    categories: dict[str, dict[str, str]] = field(default_factory=dict)     # layer -> lower -> as stored
    cities: dict[str, tuple[float, float, str]] = field(default_factory=dict)  # lower name -> (lon, lat, name)
    max_phrase: int = 1


def words(q, build: str) -> Words:
    with _lock:
        if build in _cache:
            return _cache[build]
    w = Words()
    for r in q("SELECT entity_id, name, short_name, type, iso3, iso2, synonyms FROM entities"):
        w.names[r["entity_id"]] = r["short_name"]
        for p in [r["name"], r["short_name"], *(str(r["synonyms"] or "").split("|"))]:
            p = (p or "").strip().lower()
            if (len(p) >= 3 or (len(p) == 2 and any(ch.isdigit() for ch in p))) and p not in w.entities:
                w.entities[p] = (r["entity_id"], r["type"])
        if r["iso3"] and r["type"] == "country":
            w.codes[r["iso3"]] = r["entity_id"]
    for k, v in ALIASES.items():
        if v in w.names:
            w.entities[k] = (v, "country" if len(v) == 3 and v.isupper() else "group")
    ranked = q("""SELECT i.indicator_id, i.name, i.synonyms, i.unit, i.decimals, i.default_on,
                         (SELECT count(*) FROM indicator_sources s WHERE s.indicator_id = i.indicator_id) AS n
                  FROM indicators i ORDER BY i.default_on DESC, i.indicator_id""")
    for r in ranked:
        w.ind_meta[r["indicator_id"]] = {"name": r["name"], "unit": r["unit"] or "", "default_on": r["default_on"]}
        phrases = [r["name"], *(str(r["synonyms"] or "").split("|"))]
        short = re.sub(r"\s*\(.*?\)\s*", " ", r["name"]).split(",")[0].strip()
        phrases.append(short)
        for p in phrases:
            p = (p or "").strip().lower()
            if len(p) >= 2:
                w.indicators.setdefault(p, [])
                if r["indicator_id"] not in w.indicators[p]:
                    w.indicators[p].append(r["indicator_id"])
    for d in layers.LAYERS:
        if d.kind not in ("stored", "lines", "events"):
            continue
        for p in {d.one, d.many, *LAYER_WORDS.get(d.id, [])}:
            w.layer_phrases.setdefault(p.lower(), d.id)
    try:
        for r in q("SELECT layer_id, category, count(*) AS n FROM layer_items WHERE category IS NOT NULL GROUP BY 1, 2 ORDER BY n DESC"):
            w.categories.setdefault(r["layer_id"], {}).setdefault(str(r["category"]).lower(), str(r["category"]))
    except Exception:  # noqa: BLE001 - an older warehouse without layer_items
        pass
    try:
        for r in q("SELECT name, ascii_name, lon, lat, population FROM cities ORDER BY population DESC NULLS LAST"):
            for p in (r["name"], r["ascii_name"]):
                if p:
                    w.cities.setdefault(p.lower(), (r["lon"], r["lat"], r["name"]))
    except Exception:  # noqa: BLE001 - no cities table
        pass
    w.max_phrase = max(len(p.split()) for p in [*w.entities, *w.indicators, *w.layer_phrases, "x"])
    with _lock:
        if len(_cache) > 4:
            _cache.clear()
        _cache[build] = w
    return w


# ----------------------------------------------------------------------------- tokens
def _tokens(text: str) -> list[str]:
    t = text.replace("’", "'").replace("—", " ").replace("–", "-")
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)
    t = re.sub(r"([,;?!()])", r" \1 ", t)
    t = re.sub(r"(\d)\s*(mw|gw|km)\b", r"\1 \2", t, flags=re.I)
    return [x for x in t.split() if x]


def _number(toks: list[str], i: int) -> tuple[float, str, int] | None:
    """A number at toks[i]: (value, unit, tokens used). "40k", "$1.2 trillion", "5 million", "10%", "500 MW"."""
    m = NUM.match(toks[i])
    if not m:
        return None
    try:
        v = float(m.group(2).replace(",", ""))
    except ValueError:
        return None
    used = 1
    unit = (m.group(4) or "").lower()
    if m.group(1) or toks[i].startswith("$") or unit == "$":
        unit = "$"
    if m.group(3):
        v *= SCALE[m.group(3).lower()]
    nxt = toks[i + 1].lower() if i + 1 < len(toks) else ""
    if nxt in SCALE and not m.group(3):
        v *= SCALE[nxt]
        used += 1
        nxt = toks[i + used].lower() if i + used < len(toks) else ""
    if nxt in ("%", "percent", "per cent", "pct"):
        unit, used = "%", used + 1
    elif nxt in ("mw", "megawatts"):
        unit, used = "mw", used + 1
    elif nxt in ("gw", "gigawatts"):
        v, unit, used = v * 1000, "mw", used + 1
    elif nxt in ("km", "kilometres", "kilometers"):
        unit, used = "km", used + 1
    elif nxt in ("dollars", "usd", "us$"):
        unit, used = "$", used + 1
    elif nxt in ("people", "persons", "inhabitants", "residents"):
        unit, used = "people", used + 1
    if unit == "gw":
        v, unit = v * 1000, "mw"
    return v, unit, used


OP_WORDS = {">": "above", ">=": "at least", "<": "below", "<=": "at most", "=": "is", "!=": "is not", "between": "between",
            "top": "top", "bottom": "bottom", "top_pct": "top", "bottom_pct": "bottom"}


def fmt(v: float) -> str:
    """40000 -> 40,000; 5e6 -> 5 million; 1.2e12 -> 1.2 trillion."""
    a = abs(v)
    for size, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if a >= size:
            return f"{v / size:,.3g} {word}"
    return f"{v:,.6g}"


@dataclass
class Read:
    """One recognised piece of the text, for the page's "read as" line."""
    text: str
    kind: str
    as_: str


def _match(toks: list[str], i: int, table: dict, max_len: int) -> tuple[str, int] | None:
    for n in range(min(max_len, len(toks) - i), 0, -1):
        p = " ".join(toks[i:i + n]).lower().strip(" ,")
        if p in table:
            return p, n
    return None


def _phrase(toks: list[str], i: int, options: list[str]) -> int:
    for o in sorted(options, key=lambda x: -len(x.split())):
        n = len(o.split())
        if " ".join(toks[i:i + n]).lower() == o:
            return n
    return 0


def _pick_indicator(ids: list[str], text: str, w: Words) -> tuple[str, list[str]]:
    """The best of several indicators a phrase could mean ("GDP" -> GDP per person if the text says
    "per person"), and the others."""
    low = text.lower()
    per = any(p in low for p in ("per person", "per capita", "per head", "a head", "each person"))
    ppp = "ppp" in low or "purchasing power" in low

    def score(i):
        n = w.ind_meta.get(i, {}).get("name", "").lower()
        s = 0
        if per == ("per person" in n or "per capita" in n):
            s += 4
        if ppp == ("ppp" in n or "purchasing power" in n):
            s += 2
        if w.ind_meta.get(i, {}).get("default_on"):
            s += 3
        if not i.startswith(("wdi_", "fb_")):
            s += 1
        if n and re.search(rf"\b{re.escape(n)}\b", low):  # the text names it exactly ("inflation")
            s += 5
        return -s + len(n) / 1000
    best = sorted(ids, key=score)
    return best[0], best[1:4]


def parse(text: str, q, build: str, use_ai: bool | None = None) -> dict:
    """Plain words to {spec, read, unused, alternatives, ai}."""
    w = words(q, build)
    toks = _tokens(text)
    low_text = " ".join(toks).lower()
    spec: dict = {"list": "countries", "in": [], "not_in": [], "where": [], "group": [], "totals": [], "worked": [],
                  "show": [], "money": {"currency": "USD", "prices": "each"}}
    read: list[Read] = []
    unused: list[str] = []
    alternatives: dict[str, list[dict]] = {}
    used = [False] * len(toks)

    def take(i, n, kind, as_):
        for j in range(i, i + n):
            used[j] = True
        read.append(Read(" ".join(toks[i:i + n]), kind, as_))

    # questions over time: "which years did NZ inflation pass 5%", "when did NZ have a recession"
    years_q = False
    for m in YEARS_RE.finditer(low_text):
        a, b = _tok_span(toks, m.start(), m.end())
        if not years_q:
            take(a, b - a, "list", "years")
        else:
            for j in range(a, b):
                used[j] = True
        years_q = True
    if years_q:
        spec["list"] = "years"
    events_q = not years_q and any(_match(toks, j, EVENT_NOUNS, 3) for j in range(len(toks)))
    event_kinds: list[str] = []
    span: dict = {}

    # first pass: the thing listed, places, areas, money and the grouping words
    layer_id = None
    pending_not = False
    i = 0
    while i < len(toks):
        t = toks[i].lower()
        if used[i]:
            i += 1
            continue
        # years and events: "since 1990", "from 1990 to 2020", "in the 1990s", "before 2000", "in 2008"
        if years_q or events_q:
            got = _span(toks, i)
            if got:
                lo, hi, n = got
                if lo is not None:
                    span["from"] = lo
                if hi is not None:
                    span["to"] = hi
                take(i, n, "years", f"{lo} to {hi}" if lo and hi and lo != hi else f"in {lo}" if lo and hi == lo else
                     f"since {lo}" if lo else f"up to {hi}")
                i += n
                continue
        # kinds of event
        evm = _match(toks, i, EVENT_NOUNS, 3)
        if evm and (years_q or events_q):
            kind = EVENT_NOUNS[evm[0]]
            a = i
            while a and not used[a - 1] and toks[a - 1].lower() in ("a", "an", "had", "have", "has", "during", "with", "held", "any"):
                a -= 1
            if years_q:
                spec["where"].append({"field": {"f": f"event:{kind}"}, "op": ">", "value": 0, **({"not": True} if pending_not else {})})
                take(a, i + evm[1] - a, "filter", ("no " if pending_not else "") + EVENT_KINDS[kind].lower() + " going on")
                pending_not = False
            else:
                spec["list"] = "events"
                if kind not in event_kinds:
                    event_kinds.append(kind)
                take(a, i + evm[1] - a, "list", EVENT_KINDS[kind].lower())
            i += evm[1]
            continue
        # "more than 1,000 deaths"
        if events_q:
            cmp = _comparison(toks, i)
            num = _number(toks, i + cmp[1]) if cmp and i + cmp[1] < len(toks) else None
            if cmp and num:
                j = i + cmp[1] + num[2]
                if j < len(toks) and toks[j].lower().strip(",") in DEATH_WORDS:
                    spec["where"].append({"field": {"f": "prop:deaths"}, "op": cmp[0], "value": num[0]})
                    take(i, j + 1 - i, "filter", f"deaths {OP_WORDS.get(cmp[0], cmp[0])} {fmt(num[0])}")
                    i = j + 1
                    continue
        # "within 150 km of Auckland" / "within 30 km of a volcano"
        if t in ("within", "near", "around") and i + 1 < len(toks):
            j = i + 1
            num = _number(toks, j) if j < len(toks) else None
            km = None
            if num and num[1] in ("km", ""):
                km, j = num[0], j + num[2]
                if j < len(toks) and toks[j].lower() in ("km", "kilometres", "kilometers"):
                    j += 1
            if j < len(toks) and toks[j].lower() in ("of", "from"):
                j += 1
            while j < len(toks) and toks[j].lower() in ("a", "an", "the", "any"):
                j += 1
            # a kind of item ("active volcano")?
            lay = None
            cat = []
            k = j
            for span in range(3, 0, -1):
                if k + span > len(toks):
                    continue
                pm = _match(toks, k + span - 1, w.layer_phrases, 3) if span > 1 else None
                if pm:
                    words_before = " ".join(toks[k:k + span - 1]).lower()
                    lay_try = w.layer_phrases[pm[0]]
                    if words_before in w.categories.get(lay_try, {}):
                        cat, lay = [w.categories[lay_try][words_before]], lay_try
                        end = k + span - 1 + pm[1]
                        break
            if lay is None:
                pm = _match(toks, k, w.layer_phrases, 3)
                if pm:
                    lay, end = w.layer_phrases[pm[0]], k + pm[1]
            if lay is not None and (layer_id is not None or any(_match(toks, x, w.layer_phrases, 3) for x in range(0, i))):
                spec["near"] = {"layer": lay, "category": cat, "km": km or 10}
                take(i, end - i, "near", f"near {layers.BY_ID[lay].many}" + (f" ({cat[0]})" if cat else "") + f", {km or 10:g} km")
                i = end
                continue
            cm = _match(toks, k, w.cities, 4)
            if cm and km:
                lon, lat, name = w.cities[cm[0]]
                spec["area"] = {"kind": "circle", "lon": lon, "lat": lat, "km": km, "label": name}
                take(i, k + cm[1] - i, "area", f"circle {km:g} km around {name}")
                i = k + cm[1]
                continue
        if t in ("not", "outside", "except", "excluding", "apart") and i + 1 < len(toks):
            pending_not = True
            used[i] = True
            if i + 1 < len(toks) and toks[i + 1].lower() in ("in", "from"):
                used[i + 1] = True
                i += 1
            i += 1
            continue
        n = _phrase(toks, i, ["in nz dollars", "in nz$", "nzd", "nz dollars", "new zealand dollars", "in new zealand dollars"])
        if n:
            spec["money"]["currency"] = "NZD"
            take(i, n, "money", "NZ dollars")
            i += n
            continue
        n = _phrase(toks, i, ["today's money", "todays money", "today's prices", "todays prices", "in today's money",
                              "in today's prices", "inflation adjusted", "real terms", "constant prices"])
        if n:
            spec["money"]["prices"] = "today"
            take(i, n, "money", "today's prices")
            i += n
            continue
        n = _phrase(toks, i, ["former countries", "including former countries", "past countries", "historical countries"])
        if n:
            spec["former"] = True
            take(i, n, "former", "former countries too")
            i += n
            continue
        n = _phrase(toks, i, ["by country", "per country", "for each country", "each country", "by countries"])
        if n:
            spec["group"].append("country")
            take(i, n, "group", "grouped by country")
            i += n
            if i + 1 < len(toks) and toks[i].lower() in ("and", "then") and toks[i + 1].lower() in ("fuel", "kind", "type", "category", "industry", "status"):
                spec["group"].append("category")
                take(i, 2, "group", f"then by {toks[i + 1].lower()}")
                i += 2
            continue
        n = _phrase(toks, i, ["by continent", "per continent", "by region", "by income group", "by income"])
        if n:
            g = "continent" if "continent" in " ".join(toks[i:i + n]).lower() else "subregion" if "region" in " ".join(toks[i:i + n]).lower() else "income_group"
            spec["group"].append(g)
            take(i, n, "group", f"grouped by {g.replace('_', ' ')}")
            i += n
            continue
        if t in ("by", "per") and i + 1 < len(toks) and toks[i + 1].lower() in ("fuel", "kind", "type", "category", "industry", "status", "size"):
            spec["group"].append("category")
            take(i, 2, "group", f"grouped by {toks[i + 1].lower()}")
            i += 2
            continue
        n = _phrase(toks, i, ["how many", "number of", "count of", "total", "totals", "sum of", "altogether", "in total", "add up"])
        if n:
            spec["_total"] = True
            take(i, n, "total", "add up")
            i += n
            continue
        n = _phrase(toks, i, ["per million people", "per million", "per 1m people", "per million inhabitants"])
        if n:
            spec["_per_m"] = True
            take(i, n, "worked", "per million people")
            i += n
            continue
        # the thing listed
        sm = _match(toks, i, SUBJECT_WORDS, 2)
        lm = _match(toks, i, w.layer_phrases, 4)
        if lm and (not sm or lm[1] >= sm[1]):
            if layer_id is None:
                layer_id = w.layer_phrases[lm[0]]
                spec["list"] = f"layer:{layer_id}"
                take(i, lm[1], "list", layers.BY_ID[layer_id].many)
                i += lm[1]
                continue
        if sm and layer_id is None and not used[i]:
            subj = SUBJECT_WORDS[sm[0]]
            if subj.startswith("regions") and spec["list"] == "countries":
                spec["list"] = "regions"
                spec["level"] = subj.split(":")[1] if ":" in subj else ""
                if sm[0] in ("us states", "us counties", "states", "counties"):
                    spec["in"].append("USA")
                take(i, sm[1], "list", sm[0])
                i += sm[1]
                continue
            if subj != "regions":
                if spec["list"] == "countries":
                    spec["list"] = subj
                take(i, sm[1], "list", subj)
                i += sm[1]
                continue
        # a country or group
        code = toks[i].strip(",")
        if code.isupper() and code in w.codes:
            (spec["not_in"] if pending_not else spec["in"]).append(w.codes[code])
            take(i, 1, "place", ("not in " if pending_not else "in ") + w.names.get(w.codes[code], code))
            i += 1
            continue
        em = _match(toks, i, w.entities, w.max_phrase)
        if em and not (em[1] == 1 and toks[i].lower() in ("us",) and toks[i] == "us"):
            ent = w.entities[em[0]][0]
            prev = toks[i - 1].lower() if i else ""
            # "better than Australia" / "the OECD average" are comparisons, read later
            if prev == "than" or (spec["list"] == "years" and prev in ("above", "below", "over", "under", "exceeded", "passed")) or (i + em[1] < len(toks) and toks[i + em[1]].lower() in ("average", "median", "avg")):
                i += 1
                continue
            (spec["not_in"] if pending_not else spec["in"]).append(ent)
            take(i, em[1], "place", ("not in " if pending_not else "in ") + w.names.get(ent, ent))
            i += em[1]  # "not in NZ or Australia": the "not" lasts through the list
            continue
        if toks[i].lower() not in ("or", "and", ",", "nor", "the", "have", "has", "had", "a", "an", "any", "see"):
            pending_not = False
        i += 1

    if event_kinds:
        spec["where"].append({"field": {"f": "category"}, "op": "in", "value": [EVENT_KINDS[k] for k in event_kinds]})
    if span and spec["list"] in ("years", "events"):
        spec["span"] = span

    # second pass: kinds of item ("gas or coal"), conditions and indicators
    d = layers.BY_ID.get(layer_id) if layer_id else None
    cats = w.categories.get(layer_id or "", {})
    picked_cats: list[str] = []
    for i, t in enumerate(toks):
        if used[i]:
            continue
        lt = t.lower().strip(",")
        two = " ".join(toks[i:i + 2]).lower()
        if i + 1 < len(toks) and two in cats and not used[i + 1]:
            picked_cats.append(cats[two])
            used[i] = used[i + 1] = True
            read.append(Read(" ".join(toks[i:i + 2]), "category", cats[two]))
        elif lt in cats:
            picked_cats.append(cats[lt])
            used[i] = True
            read.append(Read(t, "category", cats[lt]))
        elif lt.endswith("-fired") and lt[:-6] in cats:
            picked_cats.append(cats[lt[:-6]])
            used[i] = True
            read.append(Read(t, "category", cats[lt[:-6]]))
    if picked_cats:
        spec["where"].append({"field": {"f": "category"}, "op": "in", "value": picked_cats})

    if d is not None and d.size:  # "total MW of power plants": the size's own words
        for i, t in enumerate(toks):
            if not used[i] and t.lower() in (d.size.unit.lower(), d.size.label.lower(), "megawatts", "capacity") and \
                    not (i + 1 < len(toks) and _comparison(toks, i + 1)) and not (i and _number(toks, i - 1)):
                used[i] = True
                spec["_size_word"] = True
    conds = _conditions(toks, used, w, d, spec, read, alternatives, low_text)
    spec["where"] += conds

    # totals and worked-out figures
    spec.pop("_size_word", None)
    if spec.pop("_total", False) or spec["group"]:
        spec["totals"] = ["count"] + (["sum:size"] if d and d.size and d.size.total == "sum" else [])
        if not spec["group"] and spec["list"].startswith("layer:"):
            spec["group"] = ["country"]
    if spec.pop("_per_m", False):
        if spec["list"].startswith("layer:") and d and d.size:
            if "country" not in spec["group"]:
                spec["group"] = ["country", *spec["group"]][:2]
                spec["totals"] = spec["totals"] or ["count", "sum:size"]
            what = "sum:size" if "sum:size" in spec["totals"] else "count"
            spec["worked"].append({"name": f"{d.size.unit if what != 'count' else d.many.capitalize()} per million people",
                                   "a": what, "b": "ind:pop_total", "scale": 1e6})
        elif spec["where"]:
            f = spec["where"][-1].get("field", {}).get("f", "")
            if f.startswith("ind:"):
                spec["worked"].append({"name": f"{w.ind_meta.get(f[4:], {}).get('name', f)} per million people",
                                       "a": f, "b": "ind:pop_total", "scale": 1e6})
    # sorting words
    big = re.search(r"\b(biggest|largest|highest|most|richest|top)\b", low_text)
    small = re.search(r"\b(smallest|lowest|least|poorest)\b", low_text)
    if (big or small) and d and d.size:
        spec["sort"] = {"by": "size", "desc": not small or bool(big and big.start() < small.start())}
    elif (big or small) and not spec.get("sort"):
        # countries, cities or regions: the first figure shown ("lowest countries by life expectancy")
        fig = next((f for f in spec.get("show") or [] if str(f.get("f", "")).startswith(("ind:", "city:"))), None)
        if fig:
            from worldmodel_contract.openquery import key as field_key
            spec["sort"] = {"by": field_key(fig), "desc": not small or bool(big and big.start() < small.start())}

    for i, t in enumerate(toks):
        if not used[i] and t.lower().strip(",.") not in STOP and not re.fullmatch(r"[,.;?!()]", t) \
                and not (spec.get("sort") and t.lower().strip(",.") in SORT_WORDS):
            unused.append(t)
    got_ai = False
    if unused and (use_ai if use_ai is not None else userdata.settings().get("query_ai", True)):
        got_ai = _ask_ai(text, unused, w, spec, read)
        if got_ai:
            unused = [u for u in unused if not any(u.lower() in r.text.lower() for r in read if r.kind.endswith("(AI)"))]
    return {"spec": spec, "read": [{"text": r.text.strip(" ,;"), "kind": r.kind, "as": r.as_} for r in read], "unused": unused,
            "alternatives": alternatives, "ai": got_ai}


def _tok_span(toks: list[str], start: int, end: int) -> tuple[int, int]:
    """The tokens a stretch of the joined lower-case text covers."""
    pos, a, b = 0, None, len(toks)
    for k, t in enumerate(toks):
        if a is None and pos + len(t) > start:
            a = k
        if pos >= end:
            b = k
            break
        pos += len(t) + 1
    return (a or 0), b


def _year(t: str) -> int | None:
    t = t.strip(",.")
    return int(t) if YEAR_TOKEN.match(t) else None


def _span(toks: list[str], i: int) -> tuple[int | None, int | None, int] | None:
    """Years asked for, starting at token i: (first, last, tokens used)."""
    t = toks[i].lower()
    nxt = toks[i + 1].lower().strip(",.") if i + 1 < len(toks) else ""
    if "-" in t and all(_year(x) for x in t.split("-", 1)):  # 1990-2020
        a, b = (_year(x) for x in t.split("-", 1))
        return a, b, 1
    if t in ("since", "after", "before", "until", "till", "from", "between", "in", "during") and i + 1 < len(toks):
        j = i + 1
        if toks[j].lower() == "the" and j + 1 < len(toks):
            j += 1
        dm = DECADE_TOKEN.match(toks[j].lower().strip(",."))
        if dm and t in ("in", "during", "since", "from"):
            d = int(dm.group(1))
            return (d, d + 9, j + 1 - i) if t in ("in", "during") else (d, None, j + 1 - i)
        y = _year(toks[j])
        if y is None:
            return None
        if t in ("from", "between") and j + 2 < len(toks) and toks[j + 1].lower() in ("to", "and", "until", "-") and _year(toks[j + 2]):
            return y, _year(toks[j + 2]), j + 3 - i
        return {"since": (y, None), "from": (y, None), "after": (y + 1, None), "before": (None, y - 1), "until": (None, y),
                "till": (None, y), "in": (y, y), "during": (y, y), "between": None}.get(t, (None, None)) + (j + 1 - i,) \
            if t != "between" else None
    return None


def _comparison(toks: list[str], i: int) -> tuple[str, int] | None:
    for words_, op in ((AT_LEAST, ">="), (AT_MOST, "<="), (BIGGER, ">"), (SMALLER, "<")):
        n = _phrase(toks, i, words_)
        if n:
            return op, n
    if toks[i].lower() in ("between", "from") and i + 1 < len(toks) and _number(toks, i + 1):
        return "between", 1
    if toks[i].lower() in ("top", "bottom") and i + 1 < len(toks) and _number(toks, i + 1):
        return toks[i].lower(), 1
    if toks[i].lower() in ("exactly", "equal", "="):
        return "=", 1 + (i + 1 < len(toks) and toks[i + 1].lower() == "to")
    return None


def _conditions(toks: list[str], used: list[bool], w: Words, d, spec: dict, read: list[Read],
                alternatives: dict, low_text: str) -> list[dict]:
    """Comparisons with what they compare: "GDP per person above 40k", "over 5 million people",
    "above 500 MW", "above the OECD average", "better than Australia", "top 10%"."""
    out: list[dict] = []
    n = len(toks)
    # indicator phrases where they stand
    inds: list[tuple[int, int, str]] = []
    i = 0
    while i < n:
        if used[i]:
            i += 1
            continue
        m = _match(toks, i, w.indicators, min(8, max(len(p.split()) for p in w.indicators) if w.indicators else 1))
        if m and m[0] not in STOP and not (m[1] == 1 and toks[i].lower() in ("people", "population") and False):
            ids = w.indicators[m[0]]
            best, others = _pick_indicator(ids, low_text, w)
            extra = 0
            for k in range(i + m[1], min(n, i + m[1] + 3)):  # "per person" after the name
                if toks[k].lower() in ("per", "person", "capita", "head", "ppp"):
                    extra += 1
                else:
                    break
            inds.append((i, m[1] + extra, best))
            for k in range(i, i + m[1] + extra):
                used[k] = True
            read.append(Read(" ".join(toks[i:i + m[1] + extra]), "figure", w.ind_meta[best]["name"]))
            if others:
                alternatives[best] = [{"id": o, "name": w.ind_meta[o]["name"]} for o in others]
            i += m[1] + extra
            continue
        i += 1
    taken_inds: set[int] = set()

    def nearest_ind(pos: int, end: int) -> str | None:
        before = [x for x in inds if x[0] + x[1] <= pos and x[0] not in taken_inds]
        after = [x for x in inds if x[0] >= end and x[0] not in taken_inds]
        if before and pos - (before[-1][0] + before[-1][1]) <= 2:
            taken_inds.add(before[-1][0])
            return before[-1][2]
        if after and after[0][0] - end <= 2:
            taken_inds.add(after[0][0])
            return after[0][2]
        if before:
            taken_inds.add(before[-1][0])
            return before[-1][2]
        if after:
            taken_inds.add(after[0][0])
            return after[0][2]
        return None

    i = 0
    while i < n:
        if used[i]:
            i += 1
            continue
        cmp = _comparison(toks, i)
        if not cmp:
            # "5 million people" with no comparison word: at least
            num = _number(toks, i)
            if num and num[1] == "people" and not used[i]:
                out.append({"field": {"f": "ind:pop_total"}, "op": ">=", "value": num[0]})
                for k in range(i, i + num[2]):
                    used[k] = True
                read.append(Read(" ".join(toks[i:i + num[2]]), "filter", f"Population at least {fmt(num[0])}"))
                i += num[2]
                continue
            i += 1
            continue
        op, used_n = cmp
        j = i + used_n
        while j < n and toks[j].lower() in ("the", "a", "an", "of", "$"):
            j += 1
        start = i
        # compared with a group's average or a country
        em = _match(toks, j, w.entities, w.max_phrase) if j < n else None
        if em and not _number(toks, j):
            ent = w.entities[em[0]][0]
            k = j + em[1]
            stat = None
            if k < n and toks[k].lower() in ("average", "avg", "mean", "median"):
                stat = "median" if toks[k].lower() == "median" else "avg"
                k += 1
            field_ind = nearest_ind(start, k)
            if field_ind:
                vs = {stat: ent} if stat else {"entity": ent}
                out.append({"field": {"f": f"ind:{field_ind}"}, "op": op if op in (">", "<", ">=", "<=") else ">", "vs": vs})
                for x in range(i, k):
                    used[x] = True
                read.append(Read(" ".join(toks[i:k]), "filter",
                                 f"{w.ind_meta[field_ind]['name']} {OP_WORDS.get(op, op)} {'the ' + w.names.get(ent, ent) + ' ' + ('average' if stat == 'avg' else stat) if stat else w.names.get(ent, ent)}"))
                i = k
                continue
        if j < n and toks[j].lower() in ("average", "world average"):
            field_ind = nearest_ind(start, j + 1)
            if field_ind:
                out.append({"field": {"f": f"ind:{field_ind}"}, "op": op if op != "between" else ">", "vs": {"avg": "WLD"}})
                for x in range(i, j + 1):
                    used[x] = True
                read.append(Read(" ".join(toks[i:j + 1]), "filter", f"{w.ind_meta[field_ind]['name']} {OP_WORDS.get(op, op)} the world average"))
                i = j + 1
                continue
        num = _number(toks, j) if j < n else None
        if not num:
            i += 1
            continue
        value, unit, k = num[0], num[1], j + num[2]
        value2 = None
        if op == "between" and k < n and toks[k].lower() in ("and", "to", "-"):
            num2 = _number(toks, k + 1) if k + 1 < n else None
            if num2:
                value2, k = num2[0], k + 1 + num2[2]
                unit = unit or num2[1]
        if op in ("top", "bottom") and unit == "%":
            op = op + "_pct"
        # what the number is about
        field = None
        if unit == "mw" and d and d.size and d.size.unit.lower() == "mw":
            field = {"f": "size"}
        elif unit == "people":
            field = {"f": "ind:pop_total"}
        elif k < n and toks[k].lower() in ("people", "persons", "inhabitants", "population"):
            field, k = {"f": "ind:pop_total"}, k + 1
        elif d and d.size and k < n and toks[k].lower() in (d.size.unit.lower(), d.size.label.lower(), d.size.prop):
            field, k = {"f": "size"}, k + 1
        else:
            prev = " ".join(toks[max(0, i - 3):i]).lower()
            if d and d.size and (d.size.label.lower() in prev or d.size.unit.lower() in prev):
                field = {"f": "size"}
            elif d and "built" in prev or (d and toks[i - 1].lower() in ("built", "opened", "listed") if i else False):
                field = {"f": "prop:year"}
            else:
                ind = nearest_ind(start, k)
                if ind:
                    field = {"f": f"ind:{ind}"}
                elif d and d.size:
                    field = {"f": "size"}
        if field is None:
            i += 1
            continue
        if field["f"] == "prop:year" and op == ">" and "older" in " ".join(toks[i:i + 2]).lower():
            op = "<"
        if field["f"] == "prop:year" and op == "<" and "newer" in " ".join(toks[i:i + 2]).lower():
            op = ">"
        c = {"field": field, "op": op, "value": value}
        if value2 is not None:
            c["value2"] = value2
        if unit == "%" and op in ("top_pct", "bottom_pct"):
            pass
        out.append(c)
        for x in range(i, k):
            used[x] = True
        what = "Capacity" if field["f"] == "size" and d and d.size else field["f"]
        if field["f"].startswith("ind:"):
            what = w.ind_meta.get(field["f"][4:], {}).get("name", field["f"])
        elif field["f"] == "size" and d and d.size:
            what = d.size.label
        elif field["f"] == "prop:year":
            what = "Built"
        shown = f"{fmt(value)}%" if op.endswith("_pct") else fmt(value)
        read.append(Read(" ".join(toks[i:k]), "filter", f"{what} {OP_WORDS.get(op, op)} {shown}" + (f" and {fmt(value2)}" if value2 is not None else "")))
        i = k
    # "rose"/"fell" ... "over 10 years"
    m = re.search(r"\b(rose|grew|increased|went up|fell|dropped|shrank|declined|went down)\b.*?\bover (?:the last )?(\d{1,2}) years\b", low_text)
    if m and inds:
        ind = inds[0][2]
        out.append({"field": {"f": f"ind:{ind}", "year": f"chg:{m.group(2)}"},
                    "op": ">" if m.group(1) in ("rose", "grew", "increased", "went up") else "<", "value": 0})
        read.append(Read(m.group(0), "filter", f"{w.ind_meta[ind]['name']} {'rose' if out[-1]['op'] == '>' else 'fell'} over {m.group(2)} years"))
    # an indicator named with no comparison: show it as a column
    for pos, ln, ind in inds:
        if pos not in taken_inds and not any(c.get("field", {}).get("f") == f"ind:{ind}" for c in out):
            spec["show"].append({"f": f"ind:{ind}"})
    # "in 2010": that year for every figure
    ym = re.search(r"\b(?:in|for|as of) ((?:19|20)\d\d)\b", low_text)
    if ym and spec["list"] not in ("years", "events"):
        for c in out:
            if c["field"]["f"].startswith("ind:") and "year" not in c["field"]:
                c["field"]["year"] = f"y:{ym.group(1)}"
        for f in spec["show"]:
            if f["f"].startswith("ind:"):
                f["year"] = f"y:{ym.group(1)}"
        for k, t in enumerate(toks):
            if t == ym.group(1):
                used[k] = True
                if k and toks[k - 1].lower() in ("in", "for", "of"):
                    used[k - 1] = True
        read.append(Read(ym.group(0), "year", f"figures for {ym.group(1)}"))
    return out


AI_PROMPT = """You help turn a question about world data into a query. The question is:
"{text}"
These words were not understood: {words}
Here are the figures that could be meant, as id: name:
{candidates}
Answer with JSON only: an object mapping each word you can place to one id from the list, or null when none fits.
Example: {{"wealth": "gdp_per_capita_usd", "blue": null}}"""


def _ask_ai(text: str, unused: list[str], w: Words, spec: dict, read: list[Read]) -> bool:
    """Ask the local model which figures the left-over words mean; True if it placed any. It can only
    choose from the candidate ids, and a figure it picks becomes a column (the page shows it marked)."""
    s = userdata.settings()
    if not s.get("ai_enabled", True):
        return False
    try:
        model = ai.default_model(s, ai.models(s))
    except Exception:  # noqa: BLE001 - Ollama not running
        return False
    if not model:
        return False
    cands: dict[str, str] = {}
    for u in unused:
        lu = u.lower()
        for p, ids in w.indicators.items():
            if lu[:5] in p:
                for i in ids[:2]:
                    cands.setdefault(i, w.ind_meta[i]["name"])
            if len(cands) > 60:
                break
    if not cands:
        return False
    prompt = AI_PROMPT.format(text=text[:500], words=", ".join(unused[:10]),
                              candidates="\n".join(f"{k}: {v}" for k, v in list(cands.items())[:60]))
    try:
        with httpx.Client(timeout=25) as c:
            r = c.post(f"{ai.ollama_url(s)}/api/chat", json={"model": model, "stream": False, "format": "json",
                                                              "messages": [{"role": "user", "content": prompt}],
                                                              "options": {"temperature": 0, "num_predict": 200}})
            r.raise_for_status()
            content = ai.strip_thinking((r.json().get("message") or {}).get("content") or "")
        got = json.loads(content)
    except (httpx.HTTPError, ValueError, json.JSONDecodeError):
        return False
    placed = False
    if isinstance(got, dict):
        for word, ind in got.items():
            if isinstance(ind, str) and ind in cands and not any(f.get("f") == f"ind:{ind}" for f in spec["show"]):
                spec["show"].append({"f": f"ind:{ind}"})
                read.append(Read(str(word), "figure (AI)", cands[ind]))
                placed = True
    return placed
