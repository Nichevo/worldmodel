"""My boards and my notes, both kept in the user folder (boards.json, notes.json, pictures in boards/).

Boards: named pages of cards that stay live. A card is one of
  chart    an indicator for up to eight countries, drawn afresh from the warehouse (indicator, entities)
  figure   one figure's latest value and change (indicator, entity)
  country  a country's headline tiles (entity)
  page     any page of the app, with a picture of how it looked when pinned (href, picture)
Each card has a size (s, m, l) and the board keeps them in order.

Notes: a few lines of your own on
  point    one figure of one country in one period (indicator, entity, period)
  date     a day, on every chart of a country (entity, date) or of every country (no entity)
  country  a country (entity), shown on its page
  place    a spot on the map (lat, lon)
"""

from __future__ import annotations

import base64
import re
import secrets
from pathlib import Path

from worldmodel_api import userdata

CARD_KINDS = ("chart", "figure", "country", "page")
SIZES = ("s", "m", "l")
NOTE_KINDS = ("point", "date", "country", "place")
MAX_BOARDS = 50
MAX_CARDS = 60
MAX_NOTES = 5000
MAX_PICTURE = 8 * 1024 * 1024


def _id() -> str:
    return secrets.token_hex(6)


def _str(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


def _href(v) -> str:
    h = str(v or "").strip()[:500]
    if not h.startswith("/") or h.startswith("//") or "\n" in h:
        raise ValueError("a page link starts with / (a page of this app)")
    return h


# ============================================================================= boards
def _boards() -> list[dict]:
    return userdata._read_json("boards.json", {}).get("boards", [])


def _save(boards: list[dict]) -> None:
    userdata._write_json("boards.json", {"boards": boards[:MAX_BOARDS]})


def picture_dir() -> Path:
    return userdata._path("boards")


def picture_path(card_id: str) -> Path | None:
    if not re.fullmatch(r"[0-9a-f]{12}", card_id):
        return None
    p = picture_dir() / f"{card_id}.png"
    return p if p.exists() else None


def all_boards() -> list[dict]:
    return _boards()


def add_board(name: str) -> dict:
    name = _str(name, 60)
    if not name:
        raise ValueError("Give the board a name")
    with userdata._lock:
        bs = _boards()
        if len(bs) >= MAX_BOARDS:
            raise ValueError(f"At most {MAX_BOARDS} boards")
        b = {"id": _id(), "name": name, "cards": [], "created_at": userdata.now()}
        _save([*bs, b])
    return b


def change_board(board_id: str, patch: dict) -> dict:
    with userdata._lock:
        bs = _boards()
        b = next((x for x in bs if x["id"] == board_id), None)
        if b is None:
            raise KeyError(board_id)
        if "name" in patch:
            b["name"] = _str(patch["name"], 60) or b["name"]
        if "order" in patch:  # card ids in the new order; unknown ids are ignored, missing ones keep their place at the end
            by = {c["id"]: c for c in b["cards"]}
            order = [by[i] for i in patch["order"] if i in by]
            b["cards"] = order + [c for c in b["cards"] if c["id"] not in {x["id"] for x in order}]
        _save(bs)
    return b


def delete_board(board_id: str) -> bool:
    with userdata._lock:
        bs = _boards()
        gone = next((b for b in bs if b["id"] == board_id), None)
        if gone is None:
            return False
        _save([b for b in bs if b["id"] != board_id])
    for c in gone["cards"]:
        p = picture_path(c["id"])
        if p:
            p.unlink(missing_ok=True)
    return True


def _picture(card_id: str, data_url: str) -> None:
    m = re.fullmatch(r"data:image/png;base64,([A-Za-z0-9+/=\s]+)", str(data_url))
    if not m:
        raise ValueError("the picture must be a PNG data URL")
    raw = base64.b64decode(m.group(1))
    if len(raw) > MAX_PICTURE or not raw.startswith(b"\x89PNG"):
        raise ValueError("the picture must be a PNG under 8 MB")
    picture_dir().mkdir(parents=True, exist_ok=True)
    (picture_dir() / f"{card_id}.png").write_bytes(raw)


def add_card(board_id: str, d: dict) -> dict:
    kind = d.get("kind")
    if kind not in CARD_KINDS:
        raise ValueError(f"kind is one of {', '.join(CARD_KINDS)}")
    c: dict = {"id": _id(), "kind": kind, "title": _str(d.get("title"), 160), "size": d.get("size") if d.get("size") in SIZES else "m"}
    if kind == "chart":
        ents = [_str(e, 40) for e in (d.get("entities") or []) if _str(e, 40)][:8]
        if not d.get("indicator") or not ents:
            raise ValueError("A chart card needs an indicator and at least one country")
        c.update(indicator=_str(d["indicator"], 80), entities=ents)
    elif kind == "figure":
        if not d.get("indicator") or not d.get("entity"):
            raise ValueError("A figure card needs an indicator and a country")
        c.update(indicator=_str(d["indicator"], 80), entity=_str(d["entity"], 40), size="s")
    elif kind == "country":
        if not d.get("entity"):
            raise ValueError("Pick a country")
        c["entity"] = _str(d["entity"], 40)
    else:
        c["href"] = _href(d.get("href"))
    with userdata._lock:
        bs = _boards()
        b = next((x for x in bs if x["id"] == board_id), None)
        if b is None:
            raise KeyError(board_id)
        if len(b["cards"]) >= MAX_CARDS:
            raise ValueError(f"At most {MAX_CARDS} cards on a board")
        if kind == "page" and d.get("picture"):
            _picture(c["id"], d["picture"])
            c["picture"] = True
        b["cards"].append(c)
        _save(bs)
    return c


def change_card(board_id: str, card_id: str, patch: dict) -> dict:
    with userdata._lock:
        bs = _boards()
        b = next((x for x in bs if x["id"] == board_id), None)
        c = next((x for x in (b or {}).get("cards", []) if x["id"] == card_id), None)
        if c is None:
            raise KeyError(card_id)
        if patch.get("size") in SIZES:
            c["size"] = patch["size"]
        if "title" in patch:
            c["title"] = _str(patch["title"], 160)
        _save(bs)
    return c


def delete_card(board_id: str, card_id: str) -> bool:
    with userdata._lock:
        bs = _boards()
        b = next((x for x in bs if x["id"] == board_id), None)
        if b is None or not any(c["id"] == card_id for c in b["cards"]):
            return False
        b["cards"] = [c for c in b["cards"] if c["id"] != card_id]
        _save(bs)
    p = picture_path(card_id)
    if p:
        p.unlink(missing_ok=True)
    return True


# ============================================================================= notes
def notes(kind: str | None = None, entity: str | None = None, indicator: str | None = None, q: str | None = None) -> list[dict]:
    """Your notes, newest first; filtered by kind, country (its own and its dates', plus dates for every country),
    indicator, or words."""
    words = [w for w in (q or "").lower().split() if w]
    out = []
    for n in reversed(userdata._read_json("notes.json", [])):
        if kind and n["kind"] != kind:
            continue
        if entity and n.get("entity") not in (entity, None):
            continue
        if indicator and n["kind"] == "point" and n.get("indicator") != indicator:
            continue
        if words and not all(w in (n.get("text") or "").lower() for w in words):
            continue
        out.append(n)
    return out


def add_note(d: dict) -> dict:
    kind = d.get("kind")
    if kind not in NOTE_KINDS:
        raise ValueError(f"kind is one of {', '.join(NOTE_KINDS)}")
    text = str(d.get("text") or "").strip()[:2000]
    if not text:
        raise ValueError("Write the note")
    n: dict = {"id": _id(), "kind": kind, "text": text, "created_at": userdata.now()}
    if kind == "point":
        if not (d.get("indicator") and d.get("entity") and d.get("period")):
            raise ValueError("A note on a figure needs the indicator, country and period")
        n.update(indicator=_str(d["indicator"], 80), entity=_str(d["entity"], 40), period=_str(d["period"], 12),
                 everywhere=bool(d.get("everywhere")))
    elif kind == "date":
        day = _str(d.get("date"), 10)
        if not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", day):
            raise ValueError("A date is YYYY, YYYY-MM or YYYY-MM-DD")
        n.update(date=day, entity=_str(d.get("entity"), 40) or None)
    elif kind == "country":
        if not d.get("entity"):
            raise ValueError("Pick a country")
        n["entity"] = _str(d["entity"], 40)
    else:
        lat, lon = float(d.get("lat")), float(d.get("lon"))
        if not (-90 <= lat <= 90 and -540 <= lon <= 540):
            raise ValueError("lat -90 to 90, lon -180 to 180")
        n.update(lat=round(lat, 5), lon=round(((lon + 180) % 360) - 180, 5), title=_str(d.get("title"), 80) or None)
    with userdata._lock:
        all_ = userdata._read_json("notes.json", [])
        userdata._write_json("notes.json", [*all_, n][-MAX_NOTES:])
    return n


def change_note(note_id: str, text: str) -> dict:
    with userdata._lock:
        all_ = userdata._read_json("notes.json", [])
        n = next((x for x in all_ if x["id"] == note_id), None)
        if n is None:
            raise KeyError(note_id)
        t = str(text or "").strip()[:2000]
        if not t:
            raise ValueError("Write the note")
        n["text"] = t
        n["changed_at"] = userdata.now()
        userdata._write_json("notes.json", all_)
    return n


def delete_note(note_id: str) -> bool:
    with userdata._lock:
        all_ = userdata._read_json("notes.json", [])
        keep = [n for n in all_ if n["id"] != note_id]
        userdata._write_json("notes.json", keep)
    return len(keep) < len(all_)


def notes_geojson(west: float, south: float, east: float, north: float) -> dict:
    """Place notes in a box, for the map's "Your notes" layer."""
    feats = []
    for n in notes("place"):
        lon = n["lon"]
        inside_lon = (west <= lon <= east) or (west <= lon + 360 <= east) or (west <= lon - 360 <= east) or east - west >= 360
        if south <= n["lat"] <= north and inside_lon:
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, n["lat"]]},
                          "properties": {"id": n["id"], "name": n.get("title") or n["text"][:60], "text": n["text"],
                                         "when": n["created_at"][:10]}})
    return {"type": "FeatureCollection", "features": feats}
