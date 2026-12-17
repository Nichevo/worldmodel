"""Are the plants running? Steady heat seen from space at refineries, LNG terminals and big coal,
gas and oil power plants.

Once a day while the app runs, NASA FIRMS's global list of the last 24 hours' hot spots (VIIRS on
NOAA-20, keyless, the file the Wildfires now layer reads) is matched against the plants already on
the map (layer_items: refineries, lng_terminals, power_plants burning coal, gas or oil of 300 MW or
more) and the bigger gas flares the World Bank's tracker lists (gas_flares, FLARE_MIN_BCM or more
in their latest year). A plant with a hot spot within SITE_KM that day counts as hot. Each day's hot plants are
kept (user folder spotting/plant_heat.json), so after some weeks each plant has a usual share of
hot days.

Finds (for the Satellite page and Worth a look):
* gone quiet: usually hot (on at least USUAL_HOT of the days kept before the last QUIET_DAYS) and
  no heat at all in the last QUIET_DAYS days: possibly shut, in maintenance, or cloud;
* newly hot: never hot before (at least NEW_AFTER days kept) and hot on NEW_HOT of the last
  QUIET_DAYS days: possibly a plant starting up, or a fire.

A gas flare is hot almost every clear night, so a big flare gone quiet is a strong sign that the
field or plant behind it stopped (or that the gas is now used). Cloud hides heat and gas flares show more than boilers, so a plant that never shows heat says
nothing; only a change against the plant's own usual counts. Steel mills and smelters are not on
the map yet, so they are not watched.
"""

from __future__ import annotations

import csv
import io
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

SITE_KM = 1.5          # a hot spot this close to a plant counts as the plant's heat
MIN_MW = 300           # power plants this big or bigger are watched
FLARE_MIN_BCM = 0.01   # gas flares burning this much a year (billion m³) or more are watched
FUELS = {"coal": "coal", "gas": "gas", "oil": "oil", "petcoke": "oil"}
QUIET_DAYS = 10        # the recent days looked at
USUAL_HOT = 0.4        # usually hot: hot on this share of the earlier days kept
NEW_AFTER = 30         # days kept before "never hot before" means anything
NEW_HOT = 3            # hot on this many of the recent days
KEEP_DAYS = 400
ATTRIBUTION = "Hot spots: NASA FIRMS (VIIRS NOAA-20); plants: the app's refineries, LNG terminals and power plants layers"


def _file() -> Path:
    d = local.user_dir() / "spotting"
    d.mkdir(parents=True, exist_ok=True)
    return d / "plant_heat.json"


def kept() -> dict:
    """{"days": {day: {site id: [hot spots, fire power MW]}}, "read": [days read]}"""
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("days", {})
    d.setdefault("read", [])
    return d


def _save(d: dict) -> None:
    p = _file()  # whole or not at all: a reader meeting a half-written file took it as empty, and the next save kept that
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


# ----------------------------------------------------------------------------- the plants
def sites(q: Rows) -> list[dict]:
    """The plants watched: id (layer:item), name, kind, sector, size, lat, lon, country."""
    try:
        if not q("SELECT 1 FROM information_schema.tables WHERE table_name = 'layer_items'", []):
            return []
    except Exception:  # noqa: BLE001 - no warehouse yet
        return []
    got = q("""SELECT layer_id, item_id, any_value(name) AS name, any_value(category) AS category, any_value(size) AS size,
                      any_value(entity_id) AS entity_id, any_value(lat) AS lat, any_value(lon) AS lon
               FROM layer_items WHERE layer_id IN ('refineries', 'lng_terminals')
                  OR (layer_id = 'power_plants' AND lower(category) IN (SELECT unnest(?)) AND size >= ?)
                  OR (layer_id = 'gas_flares' AND size >= ?)
               GROUP BY layer_id, item_id""", [list(FUELS), MIN_MW, FLARE_MIN_BCM])
    out = []
    for r in got:
        if r["lat"] is None or r["lon"] is None:
            continue
        kind = {"refineries": "refinery", "lng_terminals": "LNG terminal", "gas_flares": "gas flare"}.get(
            r["layer_id"], f"{(r['category'] or '').lower()} power plant")
        sector = {"refineries": "oil", "lng_terminals": "gas"}.get(r["layer_id"]) or FUELS.get(str(r["category"] or "").lower())
        if r["layer_id"] == "gas_flares":  # upstream flares burn gas that comes up with oil; LNG and gas plant flares are gas
            sector = "gas" if any(w in str(r["category"] or "").lower() for w in ("lng", "gas")) else "oil"
        out.append({"id": f"{r['layer_id']}:{r['item_id']}", "name": r["name"], "kind": kind, "sector": sector, "size": r["size"],
                    "lat": float(r["lat"]), "lon": float(r["lon"]), "country": r["entity_id"] or None})
    return out


# ----------------------------------------------------------------------------- one day's hot spots
def hot_sites(text: str, plants: list[dict], km: float = SITE_KM) -> dict[str, list[float]]:
    """FIRMS CSV rows matched to plants: {site id: [hot spots, total fire power MW]}. Every
    confidence counts (a steady industrial heat source is often marked nominal or low)."""
    cell = 0.05
    grid: dict[tuple[int, int], list[dict]] = {}
    for p in plants:
        grid.setdefault((math.floor(p["lat"] / cell), math.floor(p["lon"] / cell)), []).append(p)
    out: dict[str, list[float]] = {}
    for r in csv.DictReader(io.StringIO(text)):
        try:
            lat, lon = float(r["latitude"]), float(r["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        gy, gx = math.floor(lat / cell), math.floor(lon / cell)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for p in grid.get((gy + dy, gx + dx), ()):
                    d = math.hypot((p["lat"] - lat) * 111.32, (p["lon"] - lon) * 111.32 * math.cos(math.radians(lat)))
                    if d <= km:
                        o = out.setdefault(p["id"], [0, 0.0])
                        o[0] += 1
                        try:
                            o[1] = round(o[1] + float(r.get("frp") or 0), 1)
                        except ValueError:
                            pass
    return out


def record(day: str, hot: dict[str, list[float]], now: date | None = None) -> dict:
    d = kept()
    d["days"][day] = hot
    if day not in d["read"]:
        d["read"].append(day)
    cut = ((now or date.fromisoformat(day)) - timedelta(days=KEEP_DAYS)).isoformat()
    d["days"] = {k: v for k, v in d["days"].items() if k >= cut}
    d["read"] = sorted(x for x in d["read"] if x >= cut)
    _save(d)
    return d


def read_today(q: Rows, get: Callable[[str], str] | None = None, today: date | None = None) -> dict:
    """Reads the last 24 hours' hot spots once a day and keeps the plants that were hot."""
    from worldmodel_api import hazards

    day = (today or datetime.now(UTC).date()).isoformat()
    d = kept()
    if day in d["read"]:
        return {"day": day, "read": False, "hot": len(d["days"].get(day) or {})}
    plants = sites(q)
    if not plants:
        return {"day": day, "read": False, "hot": 0, "note": "no plants on the map yet (a refresh loads them)"}
    text = get(hazards.FIRMS["24h"]) if get else hazards._get(hazards.FIRMS["24h"], timeout=180)
    hot = hot_sites(text, plants)
    record(day, hot)
    return {"day": day, "read": True, "hot": len(hot), "plants": len(plants)}


# ----------------------------------------------------------------------------- how each plant is doing
def status(d: dict, sid: str, today: date) -> dict:
    """state: running (hot lately), quiet (usually hot, none lately), new (never before, hot lately),
    cold (no heat seen, which says nothing) or unknown (too few days kept)."""
    read = sorted(d.get("read") or [])
    recent_from = (today - timedelta(days=QUIET_DAYS)).isoformat()
    recent = [x for x in read if x >= recent_from]
    before = [x for x in read if x < recent_from]
    hot = lambda days: sum(1 for x in days if sid in (d["days"].get(x) or {}))  # noqa: E731
    h_recent, h_before = hot(recent), hot(before)
    usual = h_before / len(before) if before else None
    last_hot = max((x for x in read if sid in (d["days"].get(x) or {})), default=None)
    out = {"days_kept": len(read), "hot_recent": h_recent, "recent_days": len(recent), "usual": None if usual is None else round(usual, 2),
           "last_hot": last_hot}
    if len(recent) < QUIET_DAYS // 2:
        state = "unknown"
    elif h_recent:
        state = "new" if (len(before) >= NEW_AFTER and h_before == 0 and h_recent >= NEW_HOT) else "running"
    elif usual is not None and len(before) >= 20 and usual >= USUAL_HOT:
        state = "quiet"
    elif len(before) < 20:
        state = "unknown"
    else:
        state = "cold"
    out["state"] = state
    return out


def finds(q: Rows, today: date | None = None) -> list[dict]:
    """Plants gone quiet or newly hot, as finds for the Satellite page and Worth a look."""
    today = today or datetime.now(UTC).date()
    d = kept()
    if not d["read"]:
        return []
    out = []
    for p in sites(q):
        st = status(d, p["id"], today)
        if st["state"] not in ("quiet", "new"):
            continue
        if st["state"] == "quiet":
            conf = "medium" if (st["usual"] or 0) >= 0.6 else "low"
            title = f"{p['name']}: no heat seen for {st['recent_days']} days"
            why = (f"the {p['kind']} usually shows heat from space on {round((st['usual'] or 0) * 100)}% of days, but none since "
                   f"{st['last_hot'] or 'the record began'}; possibly shut or in maintenance, or hidden by cloud")
        else:
            conf = "low"
            title = f"{p['name']}: heat seen where there was none"
            why = (f"no heat in {st['days_kept'] - st['recent_days']} days kept, then on {st['hot_recent']} of the last "
                   f"{st['recent_days']} days; possibly starting up, a flare, or a fire")
        out.append({"id": f"heat:{p['id']}:{st['state']}", "watch": "heat", "group": "Plants", "mark_kind": "heat", "mark_id": f"{p['id']}:{st['state']}",
                    "title": title, "confidence": conf, "why": why, "check": None, "check_words": None,
                    "lon": p["lon"], "lat": p["lat"], "size": p["size"] or 0, "country": p["country"], "sector": p["sector"],
                    "open": f"/?at={p['lon']},{p['lat']},12&show=fires_week", "open_label": "Hot spots on the map",
                    "when": st["last_hot"] or (d["read"][-1] if d["read"] else None), "when_kind": "heat"})
    return out


def table(q: Rows, sector: str | None = None, today: date | None = None, most: int = 30) -> list[dict]:
    """Each watched plant (of one commodity) with its state, biggest first."""
    today = today or datetime.now(UTC).date()
    d = kept()
    rows = []
    for p in sites(q):
        if sector and p["sector"] != sector:
            continue
        rows.append({**p, **status(d, p["id"], today)})
    order = {"quiet": 0, "new": 1, "running": 2, "cold": 3, "unknown": 4}
    rows.sort(key=lambda r: (order.get(r["state"], 9), -(r["size"] or 0)))
    return rows[:most]


# ----------------------------------------------------------------------------- once a day
_BUSY = threading.Lock()


def start(settings: Callable[[], dict], q: Rows, first_wait: float = 900, every: float = 3 * 3600) -> None:
    """Reads the day's hot spots once a day (checked every few hours) while the app runs."""
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "plant heat", "idle")  # waits for a quiet moment (quiet.py)
            if settings().get("watch_plant_heat", True) and _BUSY.acquire(blocking=False):
                try:
                    read_today(q)
                except Exception as exc:  # noqa: BLE001 - tried again later
                    log.warning("plantheat: %s", exc)
                finally:
                    _BUSY.release()
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="plantheat").start()
