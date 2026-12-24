"""Plain names for what ports' own arrival lists write: places in capitals ("SHANGHAI PT", "NINGBO, ZJ", "China,
People's Republic Of - Unknown"), Singapore's codes for the side a ship came in from, and a dozen ways to say
"containers". Used where a list is shown; what the port wrote is kept as it was."""

from __future__ import annotations

import re
from functools import lru_cache

# Singapore's list gives the side a ship came in from, not its last port. MPA publishes no open list of these codes:
# the first five are plain, the rest are our reading of them (the ports next door).
SINGAPORE = {"SEA": None, "SEAE": "the east", "SEAW": "the west", "SEAN": "the north", "SEAS": "the south", "SEABA": "Batam",
             "SEABI": "Bintan", "SEAKM": "Karimun", "SEAPG": "Pasir Gudang", "SEATP": "Tanjung Pelepas"}
NOT_TOLD = {"", "-", "sea", "at sea", "unknown", "not known", "nil", "none", "tba", "tbc", "tbn", "to be advised", "to be confirmed", "to be notified"}
WRITTEN = {"china, people's republic of": "China", "korea, south": "South Korea", "korea, republic of": "South Korea", "korea, north": "North Korea",
           "chinese taipei": "Taiwan", "panama, ciudad de": "Panama City", "singapore container terminal": "Singapore", "nukualofa": "Nuku'alofa",
           "hambantota, sri lank": "Hambantota", "australia offshore": "offshore Australia"}
SMALL = {"of", "de", "do", "da", "del", "and", "the"}
KEEP = {"NZ", "UK", "USA", "UAE"}

CARGO = [(re.compile(p, re.I), name) for p, name in (
    (r"^lng powered", "Other"), (r"^bulk", "Bulk"), (r"contain", "Containers"), (r"vehicle|car carrier|ro-?ro", "Cars and trucks"),
    (r"natural gas|petroleum gas|\blng\b|\blpg\b", "Gas"), (r"chemical", "Chemicals"), (r"crude|petroleum|\bfuel|\boil\b|bitumen|asphalt|tanker", "Oil and fuel"),
    (r"woodchip|cement|\bore\b", "Bulk"), (r"general|heavy l|open hatch", "General cargo"), (r"passenger|cruise", "Passengers"))]


def _cased(text: str) -> str:
    """Capitals to an ordinary name: HO CHI MINH CITY -> Ho Chi Minh City, CAGAYAN DE ORO -> Cagayan de Oro."""
    words = [w if w in KEEP else w.lower() if i and w.lower() in SMALL else re.sub(r"(^|[/(-])(\w)", lambda m: m[1] + m[2].upper(), w.lower())
             for i, w in enumerate(text.split(" "))]
    return " ".join(words)


@lru_cache(maxsize=20_000)
def place(text: str | None) -> str | None:
    """A port or place as a list wrote it, as an ordinary name; None where the list says it isn't known."""
    t = re.sub(r"\s+", " ", str(text or "")).strip(" *")
    if t in SINGAPORE:
        return SINGAPORE[t]
    t = re.sub(r"\s*\((?:tbc|tba)\)$|\s*-\s*unknown$", "", t, flags=re.I)
    if other := re.match(r"other,\s*(.+)$", t, re.I):  # Hong Kong's "OTHER, CHINA (COAST)": a small port there
        t = re.sub(r"\(.+\)$", lambda m: m[0].lower(), _cased(other[1]))
    else:
        t = re.sub(r"\s*\([^)]*\)$", "", t)             # Port Klang (Pelabuhan Klang)
        t = re.sub(r",\s*[A-Z]{2}$", "", t)             # NINGBO, ZJ: the province's code
        t = re.sub(r"\s+(?:\w+ )?International Apt$|\s+Pt\.?$", "", t, flags=re.I)  # an airport or port code picked for the city
    if t.lower() in NOT_TOLD:
        return None
    return (WRITTEN.get(t.lower()) or (_cased(t) if t.isupper() else t)).replace(" - ", ", ")


# The World Port Index's names where they aren't the ones in use today.
INDEX = {"Kao-Hsiung": "Kaohsiung", "Tai-Chung Kang": "Taichung", "Chi-Lung": "Keelung", "Tan-Shui": "Tamsui", "Al Iskandariyh (Alexandria)": "Alexandria",
         "Mumbai (Bombay)": "Mumbai", "Chennai (Madras)": "Chennai", "Kochi (Cochin)": "Kochi", "Keppel - (East Singapore)": "Keppel (East Singapore)",
         "Jawaharlal Nehru Port (Nhava Shiva)": "Nhava Sheva (Jawaharlal Nehru)", "Tangier-Mediterranean": "Tanger Med"}


def harbour(name: str | None, country: str | None = None) -> str | None:
    """A World Port Index name as people write it: Tokyo Ko (ko is Japanese for harbour) -> Tokyo."""
    if name and country == "Japan" and name.endswith(" Ko"):
        return name[:-3]
    return INDEX.get(name or "", name)


@lru_cache(maxsize=4_000)
def cargo(text: str | None) -> str | None:
    """What a ship carries as one of a few words (Containers, Bulk, Oil and fuel...); a port's own plain word (Logs,
    Salt) stays."""
    t = str(text or "").strip()
    if not t or t == "-":
        return None
    return next((name for rx, name in CARGO if rx.search(t)), t)
