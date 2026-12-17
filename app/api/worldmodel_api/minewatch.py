"""Mine activity: is a mine growing, steady or shrinking, from its bare ground year by year.

The mines are the outlines on the map (layer mines, from the mining polygons, pictures of about
2019). For the biggest mines in the world (MOST), every mine in New Zealand (up to MOST_NZ) and the
mines inside places you watch (setting sat_places), the ground inside each outline's box (widened by
PAD on every side, so new pits next to the old ones count) is read from Esri's 10 m land cover
for every year since 2017, the same yearly kinds Satellite > New buildings and bare ground uses
(landwatch.year_stack, kept on disk). Bare ground there each year, in hectares, is the mine's line.

A mine is growing when its bare ground in the last two years is up on the first two by at least
GROW_SHARE and GROW_HA, and shrinking (worked out, closed or being planted over) when it is down
by as much. The yearly maps flicker, so a change has to hold in both of the last two years. Bare
ground says nothing of what is mined or how much comes out, and a mine digging deeper in the same
pit shows no change; it is a sign to look at, checked in the Then and now pictures.

A few mines are read every RUN_EVERY seconds while the app runs (each needs about a dozen map
squares for each of nine years), so the first round takes a few days; each mine is read again
after AGAIN_DAYS, when a new yearly map may be out. Kept in the user folder spotting/mine_activity.json.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from worldmodel_api import quiet
from worldmodel_contract import local

log = logging.getLogger(__name__)

Rows = Callable[..., list[dict]]

MOST = 200            # the biggest mines in the world watched
MOST_NZ = 60          # and New Zealand's
MOST_PLACE = 20       # and in each place you watch
PAD = 0.25            # the box widened by this share of its size on each side
MAX_SQUARES = 16      # map squares read for one mine (a bigger mine is read at a coarser zoom)
GROW_SHARE = 0.15     # growing or shrinking: at least this share up or down
GROW_HA = 10          # and at least this many hectares
PER_RUN = 2
RUN_EVERY = 1800
AGAIN_DAYS = 120
ATTRIBUTION = ("Mines: Maus et al. 2022, global-scale mining polygons v2 (CC BY-SA 4.0); bare ground: "
               "Esri, Impact Observatory and Microsoft 10 m land cover, yearly since 2017")


def _file() -> Path:
    d = local.user_dir() / "spotting"
    d.mkdir(parents=True, exist_ok=True)
    return d / "mine_activity.json"


def kept() -> dict:
    """{"mines": {item id: {"read": ISO day, "years": {year: bare ha}, "zoom": z, "squares": n}}}"""
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("mines", {})
    return d


def _save(d: dict) -> None:
    p = _file()  # whole or not at all: a reader meeting a half-written file took it as empty, and the next save kept that
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


# ----------------------------------------------------------------------------- which mines
def _box(props: str | None, lon: float, lat: float) -> list[float]:
    try:
        b = json.loads(props or "{}").get("box")
        if isinstance(b, list) and len(b) == 4:
            return [float(v) for v in b]
    except (ValueError, TypeError):
        pass
    return [lon - 0.005, lat - 0.005, lon + 0.005, lat + 0.005]


def mines(q: Rows, places: dict | None = None) -> list[dict]:
    """The mines watched: id, name, country, km2, lon, lat, box, why (biggest / New Zealand / a place)."""
    try:
        if not q("SELECT 1 FROM information_schema.tables WHERE table_name = 'layer_items'", []):
            return []
    except Exception:  # noqa: BLE001 - no warehouse yet
        return []
    sql = """SELECT item_id, any_value(name) AS name, any_value(entity_id) AS entity_id, any_value(size) AS km2,
                    any_value(lat) AS lat, any_value(lon) AS lon, any_value(props) AS props
             FROM layer_items WHERE layer_id = 'mines' {where} GROUP BY item_id ORDER BY km2 DESC NULLS LAST LIMIT ?"""
    picked: dict[str, dict] = {}

    def add(got: list[dict], why: str) -> None:
        for r in got:
            if r["lat"] is None or r["lon"] is None or r["item_id"] in picked:
                continue
            lon, lat = float(r["lon"]), float(r["lat"])
            picked[r["item_id"]] = {"id": r["item_id"], "name": r["name"], "country": r["entity_id"] or None, "km2": r["km2"] or 0,
                                    "lon": lon, "lat": lat, "box": _box(r["props"], lon, lat), "why": why}

    add(q(sql.format(where=""), [MOST]), "one of the biggest")
    add(q(sql.format(where="AND entity_id = 'NZL'"), [MOST_NZ]), "in New Zealand")
    for name, b in (places or {}).items():
        try:
            w, s, e, n = (float(v) for v in b)
        except (TypeError, ValueError):
            continue
        add(q(sql.format(where="AND lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?"), [w, e, s, n, MOST_PLACE]), f"in {name}")
    return list(picked.values())


# ----------------------------------------------------------------------------- reading one mine
def squares(box: list[float]) -> tuple[int, list[tuple[int, int]]]:
    """The zoom and map squares to read for a mine's widened box: zoom 13 (as New buildings and
    bare ground uses), coarser while it would take more than MAX_SQUARES."""
    from worldmodel_api import landwatch, tiles

    w, s, e, n = box
    pw, ph = (e - w) * PAD, (n - s) * PAD
    wide = (max(-180.0, w - pw), max(-85.0, s - ph), min(180.0, e + pw), min(85.0, n + ph))
    z = landwatch.ZOOM
    while z > 10 and tiles.count(wide, z, z) > MAX_SQUARES:
        z -= 1
    return z, list(tiles.tiles_in(wide, z))


def bare_by_year(box: list[float], fetch=None) -> dict:
    """{"years": {year: bare ha inside the widened box}, "zoom": z, "squares": n} or {"error": ...}."""
    import numpy as np

    from worldmodel_api import landwatch, spotting
    from worldmodel_contract.spotting import KINDS

    bare = KINDS.index("bare")
    years = landwatch._years()
    z, sq = squares(box)
    w, s, e, n = box
    pw, ph = (e - w) * PAD, (n - s) * PAD
    total = np.zeros(len(years))
    read = 0
    for x, y in sq:
        st = landwatch.year_stack(z, x, y, fetch)
        if st is None:
            continue
        size = st.shape[-1]
        lons, lats = spotting._pixel_lonlat(z, x, y, size)
        inside = (lons >= w - pw) & (lons <= e + pw) & (lats >= s - ph) & (lats <= n + ph)
        if not inside.any():
            continue
        ha = spotting._ha(z, size, lats)
        for i in range(min(len(years), st.shape[0])):
            total[i] += float((ha * ((st[i] == bare) & inside)).sum())
        read += 1
    if not read:
        return {"error": "no land cover pictures could be had", "zoom": z, "squares": len(sq)}
    return {"years": {str(yr): round(float(v), 1) for yr, v in zip(years, total)}, "zoom": z, "squares": read}


# ----------------------------------------------------------------------------- growing or shrinking
def trend(years: dict) -> dict:
    """state growing / shrinking / steady / unknown, with the first and last two years' mean ha."""
    ys = sorted((int(k), float(v)) for k, v in (years or {}).items())
    if len(ys) < 4:
        return {"state": "unknown", "first": None, "last": None, "change": None, "share": None}
    first = (ys[0][1] + ys[1][1]) / 2
    last = (ys[-1][1] + ys[-2][1]) / 2
    change = last - first
    share = change / first if first > 0 else (math.inf if change > 0 else 0.0)
    both = min(ys[-1][1], ys[-2][1]) - first if change > 0 else max(ys[-1][1], ys[-2][1]) - first  # held in both last years
    if abs(change) >= GROW_HA and abs(share) >= GROW_SHARE and (both > 0) == (change > 0) and abs(both) >= GROW_HA / 2:
        state = "growing" if change > 0 else "shrinking"
    else:
        state = "steady"
    return {"state": state, "first": round(first, 1), "last": round(last, 1), "change": round(change, 1),
            "share": None if share in (math.inf,) else round(share, 3), "from": ys[0][0], "to": ys[-1][0]}


def confidence(t: dict) -> tuple[str, str]:
    share = t.get("share")
    if t["state"] not in ("growing", "shrinking"):
        return "low", ""
    if share is None or abs(share) >= 0.5 and abs(t["change"]) >= 50:
        return "medium", "a large change that held in both of the last two yearly maps"
    return "low", "the yearly maps flicker at the edges of pits and heaps, so check the pictures"


# ----------------------------------------------------------------------------- the table and finds
def table(q: Rows, places: dict | None = None, country: str | None = None) -> list[dict]:
    """Each watched mine with its bare ground by year and state; growing and shrinking first."""
    d = kept()["mines"]
    out = []
    for m in mines(q, places):
        if country and m["country"] != country:
            continue
        k = d.get(m["id"]) or {}
        t = trend(k.get("years") or {})
        out.append({**m, "years": k.get("years") or {}, "read": k.get("read"), "error": k.get("error"), **t})
    order = {"growing": 0, "shrinking": 1, "steady": 2, "unknown": 3}
    out.sort(key=lambda r: (order.get(r["state"], 9), -abs(r.get("change") or 0), -(r["km2"] or 0)))
    return out


def finds(q: Rows, places: dict | None = None) -> list[dict]:
    out = []
    for r in table(q, places):
        if r["state"] not in ("growing", "shrinking"):
            continue
        conf, about = confidence(r)
        pct = f"{round(r['share'] * 100):+d}%" if r.get("share") is not None else "new"
        title = (f"{r['name']}: bare ground {'up' if r['state'] == 'growing' else 'down'} {abs(r['change']):,.0f} ha "
                 f"({pct}) since {r['from']}")
        why = (f"bare ground in and around the mine's outline went from about {r['first']:,.0f} ha ({r['from']}-{r['from'] + 1}) "
               f"to {r['last']:,.0f} ha ({r['to'] - 1}-{r['to']}); "
               + ("new pits, heaps or tailings" if r["state"] == "growing" else "worked out, closed or planted over")
               + (f"; {about}" if about else ""))
        out.append({"id": f"mine:{r['id']}:{r['state']}", "watch": "mine", "group": "Mines", "mark_kind": "mine",
                    "mark_id": f"{r['id']}:{r['state']}:{r['to']}", "title": title, "confidence": conf, "why": why,
                    "check": None, "check_words": None, "lon": r["lon"], "lat": r["lat"], "size": abs(r["change"]),
                    "country": r["country"], "sector": None,
                    "open": f"/spotting?tab=thennow&lon={r['lon']:.5f}&lat={r['lat']:.5f}&z=14", "open_label": "Then and now pictures",
                    "when": str(r["to"]), "when_kind": "yearly map"})
    return out


# ----------------------------------------------------------------------------- reading a few at a time
def due(q: Rows, places: dict | None = None, today: date | None = None) -> list[dict]:
    """The watched mines not read yet, then those read longest ago (older than AGAIN_DAYS)."""
    today = today or datetime.now(UTC).date()
    d = kept()["mines"]
    old = (today - timedelta(days=AGAIN_DAYS)).isoformat()
    todo = [m for m in mines(q, places) if not (d.get(m["id"]) or {}).get("read") or d[m["id"]]["read"] < old]
    todo.sort(key=lambda m: ((d.get(m["id"]) or {}).get("read") or "", m["country"] != "NZL", -(m["km2"] or 0)))
    return todo


def read_some(q: Rows, places: dict | None = None, most: int = PER_RUN, fetch=None, today: date | None = None) -> int:
    today = today or datetime.now(UTC).date()
    n = 0
    for m in due(q, places, today)[:most]:
        got = bare_by_year(m["box"], fetch)
        d = kept()
        d["mines"][m["id"]] = {"read": today.isoformat(), **got}
        _save(d)
        n += 1
    return n


_BUSY = threading.Lock()


def start(settings: Callable[[], dict], q: Rows, first_wait: float = 1200, every: float = RUN_EVERY) -> None:
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "mine activity", "idle")  # waits for a quiet moment (quiet.py)
            s = settings()
            if s.get("watch_mines", True) and _BUSY.acquire(blocking=False):
                try:
                    read_some(q, s.get("sat_places") or {})
                except Exception as exc:  # noqa: BLE001 - tried again later
                    log.warning("minewatch: %s", exc)
                finally:
                    _BUSY.release()
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="minewatch").start()


def progress(q: Rows, places: dict | None = None) -> dict:
    d = kept()["mines"]
    ms = mines(q, places)
    done = sum(1 for m in ms if (d.get(m["id"]) or {}).get("read"))
    return {"watched": len(ms), "read": done, "left_days": round((len(ms) - done) / PER_RUN * RUN_EVERY / 86400, 1)}
