"""Ships meeting at sea, ships waiting about, and fishing by sea zone, from Global Fishing Watch.

All three use the free GFW_API_TOKEN the radar ship spots already use (non-commercial use).

* Encounters: two ships side by side, slowly, far from port, for hours; GFW records them between
  fishing boats, carriers, bunker (fuel) ships, support ships and tankers. A meeting can be a catch
  or cargo handed over, fuel, crew or supplies; it hides nothing by itself, but meetings are how
  catch and cargo change hands out of sight of ports.
* Loitering: one ship drifting slowly far from port; near a port it is usually a ship waiting for a
  berth, so counts near ports show queues.
* Fishing: hours of apparent fishing in a country's sea zone (EEZ), by the boats' flags, month by
  month (GFW's 4Wings report, aggregated over the zone).

Answers are kept in the user folder (spotting/gfw-*.json) for KEEP_HOURS so the pages open at once.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from worldmodel_contract import local

from worldmodel_api import quiet
from worldmodel_api import darkships

log = logging.getLogger(__name__)

EVENTS = "https://gateway.api.globalfishingwatch.org/v3/events"
EEZ_LIST = "https://gateway.api.globalfishingwatch.org/v3/datasets/public-eez-areas/context-layers"
DATASETS = {"encounter": "public-global-encounters-events:latest", "loitering": "public-global-loitering-events:latest"}
FISHING = "public-global-fishing-effort:latest"
EEZ_DATASET = "public-eez-areas"
KEEP_HOURS = 12
PAGE = 200
MOST = 1000
ATTRIBUTION = "Global Fishing Watch (AIS); non-commercial use"
Get = Callable[..., object]
Post = Callable[..., object]


def _dir() -> Path:
    d = local.user_dir() / "spotting"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def _kept(name: str, make: Callable[[], dict], hours: float = KEEP_HOURS, now: float | None = None, fetch: bool = True) -> dict:
    """The kept answer if younger than `hours`, else a fresh one. fetch=False never asks GFW: it
    returns whatever was kept (however old), or nothing."""
    p = _dir() / f"gfw-{name}.json"
    now = now or time.time()
    try:
        if not fetch or now - p.stat().st_mtime < hours * 3600:
            return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        if not fetch:
            return {"rows": [], "missing": True}
    got = make()
    if not got.get("error"):
        p.write_text(json.dumps(got), encoding="utf-8")
    return got


def _client_post(url: str, params: dict, body: dict):
    import httpx

    with httpx.Client(timeout=110, headers={**darkships.UA, "Authorization": f"Bearer {darkships.token()}"}) as c:
        return c.post(url, params=params, json=body)


def _client_get(url: str, params: dict | None = None):
    import httpx

    with httpx.Client(timeout=60, headers={**darkships.UA, "Authorization": f"Bearer {darkships.token()}"}) as c:
        return c.get(url, params=params or {})


def _check(r) -> dict:
    status = getattr(r, "status_code", 0)
    if status in (401, 403):
        raise PermissionError("Global Fishing Watch refused the token (check GFW_API_TOKEN under Data status > Keys).")
    if status == 429:
        raise RuntimeError("Global Fishing Watch is busy with another request for this key; try again in a minute.")
    if not 200 <= status < 300:  # the events call answers 201
        raise RuntimeError(f"Global Fishing Watch answered {status}{_said(r)}")
    return r.json()


def _said(r) -> str:
    """What GFW says is wrong with the request, if it says."""
    try:
        m = r.json().get("messages") or r.json().get("message")
        m = "; ".join(str(x.get("detail") or x.get("title") or "") if isinstance(x, dict) else str(x) for x in m) if isinstance(m, list) else str(m or "")
    except Exception:  # noqa: BLE001 - no JSON in the answer
        return ""
    return f": {m[:200]}" if m.strip() else ""


# ----------------------------------------------------------------------------- events
def _vessel(v: dict | None) -> dict:
    v = v or {}
    return {"name": (v.get("name") or "").strip() or None, "flag": v.get("flag") or None, "type": v.get("type") or None,
            "mmsi": str(v.get("ssvid") or "").strip() or None, "id": v.get("id") or None}


def parse_events(body: object) -> list[dict]:
    """GFW's event entries as plain rows: id, kind, start, end, hours, lon, lat, eez ids, the ship
    (and for an encounter the other ship), distance from shore and port."""
    out = []
    for e in (body or {}).get("entries") or [] if isinstance(body, dict) else []:
        pos = e.get("position") or {}
        lat, lon = _num(pos.get("lat")), _num(pos.get("lon"))
        if lat is None or lon is None:
            continue
        start, end = str(e.get("start") or "")[:19], str(e.get("end") or "")[:19]
        try:
            hours = round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 3600, 1)
        except ValueError:
            hours = None
        dist = e.get("distances") or {}
        enc = e.get("encounter") or {}
        row = {"id": str(e.get("id") or f"{e.get('type')}:{lat:.3f}:{lon:.3f}:{start}"), "kind": e.get("type") or "event",
               "start": start, "end": end, "hours": hours, "lat": round(lat, 4), "lon": round(lon, 4),
               "eez": [str(x) for x in ((e.get("regions") or {}).get("eez") or [])],
               "shore_km": _num(dist.get("startDistanceFromShoreKm")), "port_km": _num(dist.get("startDistanceFromPortKm")),
               "vessel": _vessel(e.get("vessel"))}
        if enc:
            row["other"] = _vessel(enc.get("vessel"))
            row["median_km"] = _num(enc.get("medianDistanceKilometers"))
            row["speed_kn"] = _num(enc.get("medianSpeedKnots"))
            row["encounter_type"] = enc.get("type") or None
        out.append(row)
    return out


def events(kind: str, start: str, end: str, box: list[float] | None = None, eez: str | None = None, post: Post | None = None) -> list[dict]:
    """Events of one kind (encounter, loitering) between two dates, in a box or a sea zone, newest last."""
    post = post or _client_post
    body: dict = {"datasets": [DATASETS[kind]], "startDate": start, "endDate": end}
    if eez:
        body["region"] = {"dataset": EEZ_DATASET, "id": eez}
    elif box:
        w, s, e, n = box
        body["geometry"] = {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}
    out: list[dict] = []
    offset = 0
    while offset < MOST:
        got = _check(post(EVENTS, {"offset": offset, "limit": PAGE}, body))
        rows = parse_events(got)
        out += rows
        nxt = got.get("nextOffset") if isinstance(got, dict) else None
        if not rows or nxt in (None, offset) or len(rows) < PAGE:
            break
        offset = int(nxt)
    return sorted(out, key=lambda r: r["start"])


def events_kept(kind: str, days: int = 30, box: list[float] | None = None, eez: str | None = None, post: Post | None = None,
                today: date | None = None, fetch: bool = True) -> dict:
    """events() for the last `days` days (GFW is a few days behind), kept for KEEP_HOURS."""
    if not darkships.token():
        return {"rows": [], "error": "Ships meeting at sea need the free Global Fishing Watch key: add GFW_API_TOKEN under Data status > Keys you can add."}
    today = today or datetime.now(UTC).date()
    start, end = (today - timedelta(days=days)).isoformat(), (today + timedelta(days=1)).isoformat()
    key = hashlib.sha1(json.dumps([kind, days, [round(x, 3) for x in box] if box else None, eez]).encode()).hexdigest()[:16]

    def make() -> dict:
        try:
            return {"rows": events(kind, start, end, box=box, eez=eez, post=post), "from": start, "to": end, "attribution": ATTRIBUTION}
        except Exception as exc:  # noqa: BLE001 - the page says why
            return {"rows": [], "error": str(exc)}
    return _kept(f"{kind}-{key}", make, fetch=fetch)


# ----------------------------------------------------------------------------- sea zones
def parse_eez_list(body: object) -> list[dict]:
    rows = body if isinstance(body, list) else (body or {}).get("entries") or [] if isinstance(body, dict) else []
    out = []
    for r in rows:
        if not isinstance(r, dict) or r.get("id") is None:
            continue
        out.append({"id": str(r["id"]), "name": r.get("label") or r.get("name") or str(r["id"]), "iso3": (r.get("iso3") or "").upper() or None})
    return sorted(out, key=lambda r: r["name"])


def eez_list(get: Get | None = None) -> dict:
    """Every sea zone GFW knows (Marine Regions ids), kept for 30 days."""
    if not darkships.token():
        return {"rows": [], "error": "Sea zones need the free Global Fishing Watch key (GFW_API_TOKEN)."}

    def make() -> dict:
        try:
            return {"rows": parse_eez_list(_check((get or _client_get)(EEZ_LIST)))}
        except Exception as exc:  # noqa: BLE001
            return {"rows": [], "error": str(exc)}
    return _kept("eez-list", make, hours=30 * 24)


def zones_of(iso3: str, get: Get | None = None) -> list[dict]:
    return [r for r in eez_list(get).get("rows") or [] if r["iso3"] == iso3.upper()]


def parse_fishing(body: object) -> list[dict]:
    """4Wings report rows (spatially aggregated, grouped by flag, monthly): month, flag, hours."""
    rows: list[dict] = []
    for entry in (body or {}).get("entries") or [] if isinstance(body, dict) else []:
        for _name, items in (entry or {}).items():
            rows.extend(items or [])
    out = []
    for r in rows:
        h = _num(r.get("hours") if r.get("hours") is not None else r.get("value"))
        if h is None:
            continue
        out.append({"month": str(r.get("date") or "")[:7], "flag": (r.get("flag") or "").upper() or "unknown", "hours": h})
    return out


def _spans(months: int, today: date) -> list[tuple[str, str]]:
    """The last `months` calendar months, this one included, as reports of at most 12: GFW refuses
    (422) a report over more than a year."""
    firsts = [date(today.year + (today.month - 1 - k) // 12, (today.month - 1 - k) % 12 + 1, 1) for k in range(months)][::-1]
    out = []
    for i in range(0, months, 12):
        part = firsts[i:i + 12]
        nxt = firsts[i + 12] - timedelta(days=1) if i + 12 < months else today
        out.append((part[0].isoformat(), nxt.isoformat()))
    return out


def fishing(eez: str, start: str, end: str, post: Post | None = None) -> list[dict]:
    post = post or _client_post
    params = {"spatial-resolution": "LOW", "temporal-resolution": "MONTHLY", "group-by": "FLAG", "spatial-aggregation": "true",
              "datasets[0]": FISHING, "date-range": f"{start},{end}", "format": "JSON"}
    return parse_fishing(_check(post(darkships.GFW_REPORT, params, {"region": {"dataset": EEZ_DATASET, "id": eez}})))


def fishing_summary(rows: list[dict], owner: str | None) -> dict:
    """Hours by flag (biggest first) and by month, with the share fished by the zone owner's own boats."""
    by_flag: dict[str, float] = {}
    by_month: dict[str, float] = {}
    for r in rows:
        by_flag[r["flag"]] = by_flag.get(r["flag"], 0) + r["hours"]
        by_month[r["month"]] = by_month.get(r["month"], 0) + r["hours"]
    total = sum(by_flag.values())
    own = by_flag.get(owner or "", 0)
    return {"total_hours": round(total), "own_share": round(own / total * 100, 1) if total and owner else None,
            "flags": [{"flag": f, "hours": round(h), "share": round(h / total * 100, 1) if total else None}
                      for f, h in sorted(by_flag.items(), key=lambda kv: -kv[1])],
            "by_month": [{"month": m, "hours": round(h)} for m, h in sorted(by_month.items())]}


def fishing_in(iso3: str, months: int = 12, get: Get | None = None, post: Post | None = None, today: date | None = None) -> dict:
    """Fishing in a country's sea zones over the last `months` months, by the boats' flags."""
    if not darkships.token():
        return {"zones": [], "error": "Fishing by sea zone needs the free Global Fishing Watch key: add GFW_API_TOKEN under Data status > Keys you can add."}
    today = today or datetime.now(UTC).date()
    spans = _spans(months, today)
    zones = zones_of(iso3, get)
    if not zones:
        return {"zones": [], "error": f"Global Fishing Watch lists no sea zone for {iso3.upper()}."}

    def make() -> dict:
        try:
            rows = []
            for z in zones[:6]:
                for start, end in spans:  # one at a time: a key may run one report at once
                    rows += fishing(z["id"], start, end, post=post)
            return {"zones": zones, "from": spans[0][0], "to": spans[-1][1], **fishing_summary(rows, iso3.upper()), "attribution": ATTRIBUTION}
        except Exception as exc:  # noqa: BLE001
            return {"zones": zones, "error": str(exc)}
    return _kept(f"fishing-{iso3.upper()}-{months}-{today:%Y-%m}", make, hours=7 * 24)


# ----------------------------------------------------------------------------- finds
def meeting_find(r: dict) -> dict:
    a, b = r.get("vessel") or {}, r.get("other") or {}
    names = " and ".join(f"{v.get('name') or 'a ship'}" + (f" ({v['flag']})" if v.get("flag") else "") for v in (a, b))
    tanker = any((v.get("type") or "").lower() in ("tanker", "carrier", "bunker") for v in (a, b))
    far = r.get("shore_km")
    conf = "medium" if (far or 0) >= 50 and (r.get("hours") or 0) >= 3 else "low"
    why = (f"{names} side by side for {r.get('hours') or '?'} hours" + (f", {round(far)} km from shore" if far is not None else "")
           + "; a meeting can be catch, cargo or fuel handed over")
    return {"id": f"meet:{r['id']}", "watch": "meet", "group": "Ships", "mark_kind": "meet", "mark_id": r["id"],
            "title": "Two ships met at sea" + (f": {a.get('type') or 'ship'} and {b.get('type') or 'ship'}" if a.get("type") or b.get("type") else ""),
            "confidence": conf, "why": why, "check": None, "check_words": None, "lon": r["lon"], "lat": r["lat"],
            "size": r.get("hours") or 0, "sea": True, "open": f"/spotting?tab=meetings&lon={r['lon']}&lat={r['lat']}",
            "open_label": "Meetings here", "when": r.get("end") or r.get("start"), "when_kind": "reports",
            "sector": "oil" if tanker and any((v.get("type") or "").lower() == "tanker" for v in (a, b)) else
            "fish" if any((v.get("type") or "").lower() == "fishing" for v in (a, b)) else None,
            "flags": [v.get("flag") for v in (a, b) if v.get("flag")]}


# Where ships most often hand over oil or catch at sea, watched besides New Zealand and your places.
STS_SPOTS: dict[str, list[float]] = {
    "Gulf of Oman (off Fujairah and Khor Fakkan)": [55.5, 24.5, 57.5, 26.0],
    "Off eastern Malaysia (Johor and Tanjung Pelepas)": [104.0, 1.0, 105.0, 2.0],
    "Laconian Gulf (Greece)": [22.4, 36.3, 23.0, 36.8],
    "Off Ceuta and Gibraltar": [-5.6, 35.8, -5.0, 36.3],
    "Bab-el-Mandeb and the southern Red Sea": [42.5, 12.0, 44.5, 14.5],
}
NZ_SEA = [[165.0, -48.0, 179.9, -33.0]]
MEET_DAYS = 14


def meeting_boxes(settings: dict) -> list[list[float]]:
    """The boxes meetings are read for: New Zealand's waters, your places, the transfer spots."""
    places = [b for b in (settings.get("sat_places") or {}).values() if isinstance(b, list) and len(b) == 4]
    return [list(b) for b in NZ_SEA] + [list(b) for b in places] + [list(b) for b in STS_SPOTS.values()]


def meeting_finds(boxes: list[list[float]], days: int = MEET_DAYS, post: Post | None = None, fetch: bool = False) -> list[dict]:
    """Meetings in the last `days` days inside the boxes, from what was kept (fetch=False, as the
    Briefing and Satellite page do) or asking GFW."""
    out, seen = [], set()
    if not darkships.token():
        return out
    for b in boxes:
        got = events_kept("encounter", days=days, box=b, post=post, fetch=fetch)
        for r in got.get("rows") or []:
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            out.append(meeting_find(r))
    return out


def waiting_near(lon: float, lat: float, km: float = 40, days: int = 14, post: Post | None = None, fetch: bool = True) -> dict | None:
    """Ships loitering within km of a port in the last `days` days, against the `days` before: a queue."""
    if not darkships.token():
        return None
    d = km / 111.32
    box = [round(lon - d * 1.5, 3), round(lat - d, 3), round(lon + d * 1.5, 3), round(lat + d, 3)]
    got = events_kept("loitering", days=days * 2, box=box, post=post, fetch=fetch)
    if got.get("error") or got.get("missing"):
        return None
    cut = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    now_n = sum(1 for r in got["rows"] if r["start"] >= cut)
    return {"now": now_n, "before": len(got["rows"]) - now_n, "days": days}


# ----------------------------------------------------------------------------- twice a day
_BUSY = threading.Lock()


def refresh(settings: dict, post: Post | None = None) -> int:
    """Reads the meetings for every box (each kept KEEP_HOURS, so most calls cost nothing)."""
    n = 0
    for b in meeting_boxes(settings):
        got = events_kept("encounter", days=MEET_DAYS, box=b, post=post)
        n += len(got.get("rows") or [])
    return n


def start(settings: Callable[[], dict], first_wait: float = 1200, every: float = KEEP_HOURS * 3600) -> None:
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "ships meeting at sea", "idle")  # waits for a quiet moment (quiet.py)
            s = settings()
            if s.get("watch_meetings", True) and darkships.token() and _BUSY.acquire(blocking=False):
                try:
                    refresh(s)
                except Exception as exc:  # noqa: BLE001 - tried again later
                    log.warning("gfwevents: %s", exc)
                finally:
                    _BUSY.release()
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="gfwevents").start()
