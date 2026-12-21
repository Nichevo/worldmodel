"""What a Satellite page card shows you to judge it by, and the one question it asks.

Each kind of find gets its own evidence:

* land changes (built, gone, bare, mines, against consents): the yearly cloudless picture before
  the change beside the one after it (EOX Sentinel-2 cloudless, then the newest clear Sentinel-2);
* fields, farming regions, zones and projects: the clearest Sentinel-2 picture of the last month
  beside the clearest of the same weeks a year before;
* disasters and events: the clearest Sentinel-2 picture before the alert beside the one after;
* ships gone silent: the ship's saved track round the silence, where it was last heard and where it
  was heard again, over a plain satellite picture;
* the rest (heat at plants, night lights, crop health, radar spots, slicks): no picture here, the
  card's own link opens one.

Pictures come from /watch/pic.jpg (one JPEG put together from tiles, kept a while in memory), so a card
costs a few small pictures and is only worked out when the card is opened on screen.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from datetime import UTC, date, datetime, timedelta

from worldmodel_contract.thennow import EOX_YEARS

log = logging.getLogger(__name__)

SIZE = 320
KEEP_S = 6 * 3600
LAND = {"built", "gone", "bare", "mine", "official"}
GREEN = {"field", "region", "zone", "project"}
SHIPS = {"dark", "meet"}

# (question, answers) per watch; answers are (value, label) with value yes / no / unsure.
YES_NO = [("yes", "Yes"), ("no", "No"), ("unsure", "Can't tell")]
QUESTIONS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "built": ("Are there new houses, roads or sheds in the right picture that are not in the left?",
              [("yes", "Yes, new building"), ("no", "No, looks the same"), ("unsure", "Can't tell (cloud or blur)")]),
    "official": ("Are there new houses, roads or sheds in the right picture that are not in the left?",
                 [("yes", "Yes, new building"), ("no", "No, looks the same"), ("unsure", "Can't tell (cloud or blur)")]),
    "gone": ("Has built-up land in the left picture turned to fields, bush or bare ground in the right?",
             [("yes", "Yes, it has gone"), ("no", "No, still built on"), ("unsure", "Can't tell")]),
    "bare": ("Is there new bare ground (a pit, quarry, cleared or building site) in the right picture?",
             [("yes", "Yes, new bare ground"), ("no", "No, looks the same"), ("unsure", "Can't tell")]),
    "mine": ("Has the mine's bare ground grown or shrunk between the two pictures?",
             [("yes", "Yes, it changed"), ("no", "No, looks the same"), ("unsure", "Can't tell")]),
    "field": ("Do the fields look different (browner or greener) from the same weeks last year?",
              [("yes", "Yes, they do"), ("no", "No, about the same"), ("unsure", "Can't tell (cloud)")]),
    "region": ("Do the fields look different (browner or greener) from the same weeks last year?",
               [("yes", "Yes, they do"), ("no", "No, about the same"), ("unsure", "Can't tell (cloud)")]),
    "zone": ("Does the right picture show a change from a year before: new building, clearing, digging or water?",
             [("yes", "Yes, a real change"), ("no", "No, looks the same"), ("unsure", "Can't tell")]),
    "project": ("Does the right picture show more built than a year before?",
                [("yes", "Yes, it has grown"), ("no", "No, looks the same"), ("unsure", "Can't tell")]),
    "yard": ("Open the yard with the link above: does the radar picture show a hull at that spot now that was not there before (or the other way)?",
             [("yes", "Yes, it does"), ("no", "No, looks the same"), ("unsure", "Can't tell")]),
    "event": ("Does the after picture show damage, flooding, burn scars or slips that the before picture does not?",
              [("yes", "Yes, I can see it"), ("no", "No, looks the same"), ("unsure", "Can't tell (cloud)")]),
    "dark": ("You can't check this by looking: the map shows where it went quiet and where it was heard again.",
             [("yes", "Interesting, keep showing these"), ("no", "Don't show ships like this")]),
    "meet": ("You can't check this by looking: the map shows where the two ships lay side by side.",
             [("yes", "Interesting, keep showing these"), ("no", "Don't show meetings like this")]),
    "crop": ("There is no picture for a whole country's crops: does this match the weather you have seen or read about there lately (dry, hot)?",
             [("yes", "Yes, it matches"), ("no", "No, it doesn't"), ("unsure", "Don't know")]),
    "heat": ("Open the plant with the link above: does the news or the plant's own notices say it shut, slowed or started?",
             [("yes", "Yes, it did"), ("no", "No, running as usual"), ("unsure", "Don't know")]),
    "lights": ("Open the night pictures with the link above: is the place really brighter or darker than a year before?",
               [("yes", "Yes, it is"), ("no", "No, about the same"), ("unsure", "Can't tell (cloud)")]),
}
DEFAULT_Q = ("Open the pictures with the link above: is this a real change?", YES_NO)


def question(watch: str) -> dict:
    q, a = QUESTIONS.get(watch, DEFAULT_Q)
    return {"text": q, "answers": [{"value": v, "label": label} for v, label in a]}


# ----------------------------------------------------------------------------- picture sources
def _best_s2(lon: float, lat: float, end: date, days: int = 30, post=None) -> dict | None:
    from worldmodel_api import thennow

    got = thennow.latest_s2(lon, lat, days=days, most=12, post=post, today=end)
    return min(got, key=lambda p: (p["cloud"] // 10, -int(p["day"].replace("-", "")))) if got else None


def _s2(p: dict | None, label: str) -> dict | None:
    return {"src": f"s2:{p['id']}", "label": f"{label}: {p['day']}", "day": p["day"]} if p else None


def _eox(year: int) -> dict | None:
    years = sorted(int(y) for y in EOX_YEARS)
    ok = [y for y in years if y <= year]
    if not ok:
        return None
    y = ok[-1]
    return {"src": f"eox:{y}", "label": f"Cloudless picture of {y}", "day": f"{y}"}


def _zoom(watch: str, size: float | None) -> int:
    if watch == "region":
        return 13
    if watch in ("field", "built", "gone", "bare", "official"):
        return 15 if (size or 0) < 30 else 14
    if watch == "event":
        return 12
    return 14


def pictures(f: dict, today: date | None = None, post=None) -> dict:
    """{kind: "pair", before, after, zoom, notes} for a find that has pictures, else {kind: "none"}."""
    today = today or datetime.now(UTC).date()
    w, lon, lat = f["watch"], f.get("lon"), f.get("lat")
    if lon is None or lat is None:
        return {"kind": "none"}
    notes: list[str] = []
    before = after = None
    if w in LAND:
        try:
            year = int(str(f.get("when") or today.year)[:4])
        except ValueError:
            year = today.year
        before = _eox(year - 1)
        after = _eox(year) if year <= max(int(y) for y in EOX_YEARS) else None
        if after is None or (before and after["src"] == before["src"]):
            try:
                after = _s2(_best_s2(lon, lat, today, 90, post), "Newest clear picture")
            except Exception as exc:  # noqa: BLE001 - said on the card
                notes.append(f"The newest picture could not be found ({type(exc).__name__}).")
    elif w in GREEN:
        try:
            after = _s2(_best_s2(lon, lat, today, 30, post), "Last month")
            before = _s2(_best_s2(lon, lat, today - timedelta(days=365), 30, post), "Same weeks a year before")
        except Exception as exc:  # noqa: BLE001
            notes.append(f"Sentinel-2 pictures could not be found ({type(exc).__name__}).")
    elif w == "event":
        try:
            day = date.fromisoformat(str(f.get("when") or today)[:10])
            before = _s2(_best_s2(lon, lat, day - timedelta(days=1), 45, post), "Before")
            if day < today:
                after = _s2(_best_s2(lon, lat, min(today, day + timedelta(days=30)), min(30, (today - day).days + 1), post), "After")
        except Exception as exc:  # noqa: BLE001
            notes.append(f"Sentinel-2 pictures could not be found ({type(exc).__name__}).")
    else:
        return {"kind": "none"}
    if not before or not after:
        notes.append("No clear picture on one side yet; the link above opens every picture there is.")
    return {"kind": "pair", "before": before, "after": after, "zoom": _zoom(w, f.get("size")), "notes": notes}


def track(f: dict, store=None) -> dict:
    """A silent ship's saved track: 12 hours before it went quiet to 6 hours after it was heard again."""
    sh = f.get("ship") or {}
    mmsi = sh.get("mmsi")
    try:
        t0 = datetime.fromisoformat(str(f.get("when"))).replace(tzinfo=UTC).timestamp()
    except ValueError:
        return {"kind": "none"}
    pts: list[list[float]] = []
    if mmsi is not None:
        try:
            if store is None:
                from worldmodel_api import live

                store = live._store()
            t1 = t0 + (sh.get("hours") or 0) * 3600 + 6 * 3600
            pts = [[round(p[1], 4), round(p[2], 4)] for p in store.track(mmsi, t0 - 12 * 3600, min(time.time(), t1))]
        except Exception as exc:  # noqa: BLE001 - the dots alone still say it
            log.info("evidence: track %s: %s", mmsi, exc)
    last = [f["lon"], f["lat"]]
    again = [sh["again_lon"], sh["again_lat"]] if sh.get("again_lon") is not None else None
    xs = [p[0] for p in pts] + [last[0]] + ([again[0]] if again else [])
    ys = [p[1] for p in pts] + [last[1]] + ([again[1]] if again else [])
    span = max(max(xs) - min(xs), (max(ys) - min(ys)) / max(0.2, math.cos(math.radians(last[1]))), 0.05)
    zoom = max(4, min(12, int(math.log2(360 / span * SIZE / 256 / 1.4))))
    centre = [(max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2]
    return {"kind": "track", "track": pts, "last": last, "again": again, "centre": centre, "zoom": zoom,
            "bg": {"src": "sat", "label": "Background: cloudless picture of 2020"}}


def group_map(f: dict) -> dict:
    """A group of silent ships: each one's last heard point over one picture of the area."""
    ms = f.get("members") or []
    xs = [m["lon"] for m in ms]
    ys = [m["lat"] for m in ms]
    span = max(max(xs) - min(xs), (max(ys) - min(ys)) / max(0.2, math.cos(math.radians(ys[0]))), 0.05)
    zoom = max(4, min(12, int(math.log2(360 / span * SIZE / 256 / 1.4))))
    return {"kind": "points", "points": [{"lon": m["lon"], "lat": m["lat"], "n": i + 1} for i, m in enumerate(ms)],
            "centre": [(max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2], "zoom": zoom,
            "bg": {"src": "sat", "label": "Background: cloudless picture of 2020"}}


_KEPT: dict[str, tuple[float, dict]] = {}
_LOCK = threading.Lock()


def for_find(f: dict, today: date | None = None, post=None, store=None) -> dict:
    """The evidence and the question for one find (kept six hours)."""
    key = f["id"]
    with _LOCK:
        hit = _KEPT.get(key)
        if hit and time.time() - hit[0] < KEEP_S:
            return hit[1]
    if f.get("members"):
        ev = group_map(f)
    elif f["watch"] in SHIPS and f.get("ship"):
        ev = track(f, store)
    elif f["watch"] in SHIPS:
        ev = {"kind": "none"}
    else:
        ev = pictures(f, today, post)
    out = {"id": key, "evidence": ev, "question": question(f["watch"])}
    with _LOCK:
        if len(_KEPT) > 500:
            _KEPT.clear()
        _KEPT[key] = (time.time(), out)
    return out


# ----------------------------------------------------------------------------- one picture
_PICS: dict[tuple, tuple[float, bytes]] = {}


def picture(lon: float, lat: float, zoom: int, src: str, size: int = SIZE) -> bytes | None:
    """One size x size JPEG of a picture source (eox:YEAR, s2:ITEM, sat) centred on a point."""
    from worldmodel_api import spotting, thennow

    key = (round(lon, 4), round(lat, 4), zoom, src, size)
    with _LOCK:
        hit = _PICS.get(key)
        if hit and time.time() - hit[0] < KEEP_S:
            return hit[1]
    set_id, t, _label, _note = thennow.resolve(src, lon, lat, [])
    got = spotting.picture(lon, lat, zoom, size, set_id=set_id, t=t)
    if not got:
        return None
    with _LOCK:
        if len(_PICS) > 200:
            _PICS.clear()
        _PICS[key] = (time.time(), got[0])
    return got[0]
