"""What can hit a port: which events are looked for in the ships at a port or a strait, how far each
one reaches, and what the kinds are called.

Shared by the data side (port_pressure.py and port_causes.py, which measure what each event did to
the ships) and the app (Transport > Port pressure, a port's card on the map, Port watch).

PortWatch lists the storms, quakes and floods that reached a port and which ports they reached. The
app's own events only say which country they were in, and a landslide in Sichuan does not empty the
quays of Shanghai. So of those:

    named     disasters, accidents, fighting inside a country and blocked shipping count only at a
              port or strait that the event's title or place names
    country   a war between countries, a coup and the first months of Covid-19 count at the
              country's busiest ports too
    neither   internet outages, cut cables and pipelines, road, rail and air accidents, heatwaves and
              other outbreaks are not looked for at all
"""

from __future__ import annotations

import re
import unicodedata

from worldmodel_contract import disasters

# kind -> (one of them, several of them), in the order lists show them
KINDS = {
    "cyclone": ("Storm", "Storms"), "flood": ("Flood", "Floods"), "earthquake": ("Earthquake", "Earthquakes"),
    "tsunami": ("Tsunami", "Tsunamis"), "volcano": ("Volcano", "Volcanoes"), "wildfire": ("Wildfire", "Wildfires"),
    "drought": ("Drought", "Droughts"), "slide": ("Landslide", "Landslides"), "strike": ("Strike or lockout", "Strikes and lockouts"),
    "war": ("War", "Wars and fighting"), "coup": ("Coup", "Coups"), "covid": ("Covid-19", "Covid-19"),
    "blocked": ("Shipping blocked", "Shipping blocked"), "accident": ("Accident", "Accidents"), "other": ("Other", "Other events"),
}
NATURE = frozenset({"cyclone", "flood", "earthquake", "tsunami", "volcano", "wildfire", "drought", "slide"})

_FAMILY = {"storm": "cyclone", "flood": "flood", "quake": "earthquake", "volcano": "volcano", "wildfire": "wildfire", "drought": "drought",
           "slide": "slide"}
_AT_A_PORT = frozenset({"water", "collision", "explosion (industrial)", "explosion (miscellaneous)", "fire (industrial)", "chemical spill",
                        "oil spill"})
_BLOCKED = frozenset({"canal", "shipping", "port", "chokepoint", "bridge"})
_COVID = re.compile(r"covid|sars-cov-2|novel coronavirus", re.I)
_STRIKE = re.compile(r"\b(strikes?|lockouts?|stoppages?|walkouts?)\b", re.I)
_ACCIDENT = re.compile(r"\b(collapses?|collisions?|explosions?|spills?|grounding|fire)\b", re.I)


def name(kind: str | None, many: bool = False) -> str:
    """A kind in words: "Storm", or "Storms" for several."""
    one, more = KINDS.get(kind or "other") or KINDS["other"]
    return more if many else one


def reach(kind: str | None, subkind: str | None, title: str | None) -> tuple[str, str] | None:
    """What kind of hit one of the app's events could be and how far it reaches ("named" or "country",
    see above); None for an event that is not looked for at ports."""
    sub = (subkind or "").lower().replace("_", " ")
    if kind == "disaster":
        if sub in _AT_A_PORT:
            return "accident", "named"
        k = "tsunami" if "tsunami" in sub else _FAMILY.get(disasters.family(kind, sub) or "")
        return (k, "named") if k else None
    if kind == "epidemic":
        return ("covid", "country") if _COVID.search(f"{sub} {title or ''}") else None
    if kind == "conflict":
        return "war", "country" if sub == "interstate" else "named"
    if kind == "coup":
        return "coup", "country"
    if kind == "infrastructure":
        return ("blocked", "named") if sub in _BLOCKED else None
    if kind == "pollution":
        return "accident", "named"
    return None


def portwatch_kind(hazard: str | None, title: str | None) -> str:
    """PortWatch's kind of disruption in ours; its "other" holds strikes and accidents, told by their names."""
    h = (hazard or "").lower()
    if h in KINDS and h != "other":
        return h
    if _STRIKE.search(title or ""):
        return "strike"
    return "accident" if _ACCIDENT.search(title or "") else "other"


def portwatch_title(title: str | None, hazard: str | None = None) -> str:
    """PortWatch's names as people write them: "MOLAVE-20" is Cyclone Molave, "US PORTS STRIKE" the US ports strike."""
    t = re.sub(r"\s+", " ", (title or "").strip())
    if not t:
        return name(portwatch_kind(hazard, t))
    storm = re.fullmatch(r"([A-Za-z][A-Za-z' -]*)-\d{2}", t)
    if storm:
        return f"Cyclone {storm.group(1).title()}"
    if t != t.upper():
        return t
    fell = re.fullmatch(r"COLLAPSE (?:OF )?(?:THE )?(.+)", t)
    if fell:
        return f"{fell.group(1).title()} collapse"
    words = [w if w in {"US", "UK", "EU", "UAE"} else w.lower() for w in t.split(" ")]
    out = " ".join(words)
    return out[:1].upper() + out[1:]


# ------------------------------------------------------------------- which ports a text names
_PLAIN = frozenset("""port ports puerto porto portus saint santa santo sankt north south east west upper lower grand great bandar kuala
    kampong ciudad villa playa praia barra costa coast central point mount river island islands terminal harbour harbor offshore
    anchorage""".split())


def plain(*texts: str | None) -> str:
    """Lower case without accents, words apart by single spaces, with a space at each end: "Göteborg, Sweden" is " goteborg sweden "."""
    s = " , ".join(str(t) for t in texts if t).replace("ø", "o").replace("Ø", "O").replace("ł", "l").replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return f" {' '.join(re.findall(r'[a-z]+', s))} "


def port_words(port: str | None) -> list[str]:
    """What to look for when asking whether a text names this port: each of its names, and the word that
    tells in a longer one ("Gwangyang (Kwangyang)": gwangyang, kwangyang; "Tianjin Xin Gang": tianjin too;
    "Port Klang": klang too)."""
    out: list[str] = []
    for part in re.split(r"[()/,;]|\s-\s|(?<=[a-z])-(?=[A-Z])", str(port or "")):
        whole = plain(part).strip().removeprefix("port of ")
        words = whole.split(" ")
        tells = words[1] if words[0] == "port" and len(words) == 2 else words[0]
        for w in (whole, *([tells] if len(tells) >= 5 else [])):
            if len(w) >= 4 and w not in _PLAIN and w not in out:
                out.append(w)
    return out


def strait_words(strait: str | None) -> list[str]:
    """The same for a strait or canal, which needs its whole name: an earthquake off Taiwan is not in the
    Taiwan Strait ("Taiwan Strait": taiwan strait, strait of taiwan and the plurals)."""
    whole = plain(strait).strip()
    m = re.fullmatch(r"(?:straits? of (?:the )?)?(.+?)(?: straits?)?", whole)
    core = m.group(1) if m else whole
    if core == whole:  # a canal, a cape
        return [whole] if whole else []
    return [f"{core} strait", f"{core} straits", f"strait of {core}", f"straits of {core}", *([core] if core.count(" ") >= 2 else [])]


def names_it(words: list[str], text: str) -> bool:
    """Whether a text (from plain()) names the place these words are for, as whole words."""
    return any(f" {w} " in text for w in words)
