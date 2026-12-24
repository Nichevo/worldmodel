"""Disasters from several sources as one list: what to call each one, which are accidents, and which
entries are the same event.

Shared by the data side (what connectors/emdat.py calls each disaster) and the app (the Events page,
a country's largest disasters, the pressures and what happened around a forecast).

    EM-DAT    the fullest figures (deaths, people affected, damage), but most of its entries have no
              name: "Ground movement", "Flood (General)", "Air".
    Wikidata  names people know ("1931 Hawke's Bay earthquake") with patchy figures, some of them wrong.
    GDACS     alerts as they happen, before the other two list the event.

So one event keeps EM-DAT's figures and Wikidata's name, and an alert goes once either lists it.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

# EM-DAT's disaster subtypes (lower case) in plain words.
WORDS = {
    "ground movement": "Earthquake", "tsunami": "Earthquake and tsunami",
    "ash fall": "Volcanic eruption", "lava flow": "Volcanic eruption", "pyroclastic flow": "Volcanic eruption",
    "volcanic activity (general)": "Volcanic eruption", "lahar": "Volcanic mudflow",
    "flood (general)": "Flood", "riverine flood": "River flood",
    "storm (general)": "Storm", "extra-tropical storm": "Storm", "blizzard/winter storm": "Winter storm",
    "lightning/thunderstorms": "Thunderstorms", "sand/dust storm": "Dust storm", "derecho": "Windstorm",
    "land fire (brush, bush, pasture)": "Bush and grass fire", "wildfire (general)": "Wildfire",
    "landslide (wet)": "Landslide", "landslide (dry)": "Landslide", "avalanche (wet)": "Avalanche", "avalanche (dry)": "Avalanche",
    "rockfall (wet)": "Rockfall", "rockfall (dry)": "Rockfall",
    "sudden subsidence (wet)": "Ground collapse", "sudden subsidence (dry)": "Ground collapse",
    "severe winter conditions": "Severe winter",
    "infestation (general)": "Pest outbreak", "locust infestation": "Locust plague", "grasshopper infestation": "Grasshopper plague",
    "worms infestation": "Worm outbreak",
    "bacterial disease": "Bacterial disease outbreak", "viral disease": "Viral disease outbreak",
    "parasitic disease": "Parasitic disease outbreak", "infectious disease (general)": "Disease outbreak",
    "air": "Air accident", "rail": "Rail accident", "road": "Road accident", "water": "Shipping accident", "collision": "Collision",
    "explosion (industrial)": "Industrial explosion", "fire (industrial)": "Industrial fire", "collapse (industrial)": "Industrial collapse",
    "industrial accident (general)": "Industrial accident", "explosion (miscellaneous)": "Explosion", "fire (miscellaneous)": "Fire",
    "collapse (miscellaneous)": "Collapse", "miscellaneous accident (general)": "Accident", "radiation": "Radiation leak",
}

# The subtypes EM-DAT calls technological: people's doing, not nature's.
ACCIDENTS = frozenset({
    "air", "rail", "road", "water", "collision", "explosion (industrial)", "fire (industrial)", "collapse (industrial)",
    "industrial accident (general)", "chemical spill", "gas leak", "oil spill", "poisoning", "radiation",
    "explosion (miscellaneous)", "fire (miscellaneous)", "collapse (miscellaneous)", "miscellaneous accident (general)"})

STORMS = ("tropical cyclone", "storm (general)", "extra-tropical storm", "blizzard/winter storm", "severe weather")
STORM_WORDS = re.compile(r"\b(cyclone|hurricane|typhoon|storm|depression|tornado|blizzard|tempest)", re.I)
AREA_WORDS = re.compile(r"\s+(areas?|districts?|provinces?|regions?|states?|county|counties|city|cities|municipalit(?:y|ies)|boroughs?)$", re.I)
PLACE_LONGEST = 45


def words(subtype: str | None, dtype: str | None = None) -> str:
    """A disaster subtype in plain words: "Earthquake" for "Ground movement"."""
    s = (subtype or dtype or "Disaster").strip()
    return WORDS.get(s.lower()) or s[:1].upper() + s[1:]


def place(location: str | None) -> str | None:
    """The first place of an EM-DAT location, which can list twenty: "Christchurch" from
    "Christchurch city (Canterbury province)"."""
    text = (location or "").strip()
    parts = [p.strip(" .") for p in re.split(r"[,;()]", text)]
    parts = [p for p in parts if p and "not available" not in p.lower() and not p.isdigit()]
    if not parts:
        return None
    first = re.sub(r"\bIsl$", "Island", parts[0])
    while AREA_WORDS.search(first):
        first = AREA_WORDS.sub("", first)
    return first if 1 < len(first) <= PLACE_LONGEST else None


def title(name: str | None, subtype: str | None, dtype: str | None = None, location: str | None = None) -> str:
    """What to call an EM-DAT disaster: its own name where it has one ("Tropical cyclone Giselle",
    "Volcanic eruption: Ruapehu"), or else what it was and where ("Flood, Invercargill")."""
    what, sub = words(subtype, dtype), (subtype or dtype or "").strip().lower()
    own = re.sub(r"\s+", " ", (name or "").strip())
    if own.lower() in ("", sub, (dtype or "").strip().lower()) or own.lower().rstrip("s") in what.lower():  # "Locusts" is no name
        where = place(location)
        if not where:
            return what
        return f"{what} {where[0].lower()}{where[1:]}" if where.lower().startswith("near ") else f"{what}, {where}"
    own = re.sub(r"(?<!\w)'([^']+)'(?!\w)", r"\1", own)
    if sub in STORMS or sub == "tornado":
        own = own.replace('"', "")
        return own[:1].upper() + own[1:] if STORM_WORDS.search(own) else f"{what} {own}"
    if own.lower().startswith(what.lower()) or "disease" in sub:
        return own[:1].upper() + own[1:]
    return f"{what}: {own}"


# ----------------------------------------------------------------------------- the same event twice
FAMILY = (  # a word in the kind of disaster -> what it is, across the sources' own terms
    ("quake", ("quake", "ground movement", "tsunami")), ("volcano", ("volcan", "ash fall", "lava", "lahar", "pyroclastic")),
    ("flood", ("flood",)), ("slide", ("slide", "avalanche", "rockfall", "subsidence")),
    ("wildfire", ("wildfire", "forest fire", "land fire")), ("heat", ("heat",)), ("cold", ("cold", "winter conditions")),
    ("storm", ("storm", "cyclone", "tornado", "hail", "weather", "derecho", "surge", "hurricane", "typhoon")),
    ("drought", ("drought",)), ("disease", ("disease", "epidemic", "pandemic")))
TRAVEL = {"air": "air", "rail": "rail", "water": "sea", "sea": "sea"}

DAYS = 3               # sources date the same event up to this far apart
NAMED_DAYS = 30        # a storm by the same name, dated from its birth in one and its landfall in the other
CLOSE = 1.1            # two tolls this close are the same count, taken at different times: the higher is the later
FAR = 10               # tolls this many times apart need a shared name to be the same event
PLAIN = frozenset("""earthquake earthquakes flood floods flooding storm storms cyclone typhoon hurricane tropical severe eruption volcano volcanic
    mount wildfire wildfires fire fires landslide landslides avalanche drought heat wave cold winter tornado tornadoes outbreak river flash
    province provinces district districts city region regions state states areas area county island islands north south east west northern
    southern eastern western central near accident disaster flight weather and tsunami magnitude""".split())


def family(kind: str | None, subkind: str | None) -> str | None:
    s = (subkind or "").lower()
    if s in TRAVEL:
        return TRAVEL[s]
    if s in ACCIDENTS:
        return None
    return next((f for f, ws in FAMILY if any(w in s for w in ws)), None) or ("disease" if kind == "epidemic" else None)


def _tokens(*texts: str | None) -> set[str]:
    text = unicodedata.normalize("NFKD", " ".join(t for t in texts if t)).encode("ascii", "ignore").decode().lower()
    return {w for w in re.findall(r"[a-z]{4,}", text) if w not in PLAIN}


def _day(v) -> date | None:
    if v is None or isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _apart(a: dict, b: dict) -> int | None:
    """Days between two entries that may be the same event; None when they cannot be."""
    da, db = _day(a["start_date"]), _day(b["start_date"])
    if da is None or db is None:
        return None
    days = abs((da - db).days)
    if days <= DAYS:
        return days
    end = _day(b.get("end_date"))
    if end and db <= da <= end and (end - db).days <= 60:  # b's dates cover the day a gives
        return days
    named = _tokens(a.get("title")) & _tokens(b.get("title"))
    return days if days <= NAMED_DAYS and named else None


def _same(a: dict, b: dict) -> int | None:
    """As _apart, but tolls far apart need a name or place in common."""
    days = _apart(a, b)
    x, y = a.get("deaths"), b.get("deaths")
    if days is not None and x and y and max(x, y) > FAR * min(x, y) and max(x, y) >= 50 \
            and not _tokens(a.get("title"), a.get("place")) & _tokens(b.get("title"), b.get("place")):
        return None
    return days


def unnamed(text: str | None) -> bool:
    """A Wikidata title with no name in it: none, or the item's number."""
    return not text or bool(re.fullmatch(r"Q\d+", text))


def _merge(keep: dict, other: dict) -> dict:
    """EM-DAT's entry with Wikidata's name and link, and its figures where EM-DAT has none."""
    out = dict(keep)
    if not unnamed(other.get("title")):
        out["title"] = other["title"]
    out["url"] = keep.get("url") or other.get("url")
    a, b = keep.get("deaths"), other.get("deaths")
    if b is not None and (a is None or a < b <= CLOSE * a):
        out["deaths"] = b
        if keep.get("size_unit") in (None, "deaths"):
            out["size"], out["size_unit"] = b, "deaths"
    if keep.get("damage_usd") is None and other.get("damage_usd") is not None:
        out["damage_usd"] = other["damage_usd"]
    return out


def joined(rows: list[dict]) -> list[dict]:
    """Event rows with each disaster once. Rows need entity_id, source_id, kind, subkind, title,
    start_date, end_date, deaths, damage_usd, place and url; other events pass through. Order is kept."""
    at: dict[tuple, list[int]] = {}
    fam: dict[int, str] = {}
    for i, r in enumerate(rows):
        if r.get("source_id") in ("emdat", "wikidata", "gdacs") and r.get("kind") in ("disaster", "epidemic", "transport"):
            f = family(r["kind"], r.get("subkind"))
            if f:
                fam[i] = f
                at.setdefault((r["entity_id"], f, r["source_id"]), []).append(i)
    out: dict[int, dict] = {i: r for i, r in enumerate(rows)}
    named: dict[int, int] = {}  # EM-DAT row -> days to the Wikidata row that named it
    for i, f in fam.items():
        r = rows[i]
        if r["source_id"] == "wikidata":
            best = min(((d, -(rows[j].get("deaths") or 0), j) for j in at.get((r["entity_id"], f, "emdat"), ())
                        if (d := _same(rows[j], r)) is not None), default=None)
            if best is None:
                continue
            d, _, j = best
            if f in ("air", "rail", "sea") and r["kind"] == "transport":  # the accident by its name, not "Air accident"
                if j in out:
                    out[i] = {**_merge(rows[j], r), **{k: r[k] for k in r if k in ("event_id", "source_id", "kind", "subkind")}}
                    del out[j]
                continue
            if j in out and d < named.get(j, 10**6):
                out[j], named[j] = _merge(rows[j], r), d
            del out[i]
        elif r["source_id"] == "gdacs":
            if any(_apart(rows[j], r) is not None for s in ("emdat", "wikidata") for j in at.get((r["entity_id"], f, s), ())):
                del out[i]
    return [out[i] for i in sorted(out)]
