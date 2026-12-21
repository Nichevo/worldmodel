"""Worth a look: every satellite watch's finds in one pool, and the best few for the Briefing page.

Finds come only from what the watches already worked out and kept (nothing is fetched here), so
the Briefing opens at once. Your Looks right / Wrong marks decide how loud each watch is:

* fewer than 5 marks on a watch: medium and high finds come through;
* right under half the time at medium: only high comes through;
* right under half the time at high too: the watch goes quiet (the card says so);
* right 80% or more at low (5 marks or more): low comes through too.

Each watch can be set by hand instead (Settings > Satellite or the Checks table). The list takes at
most two finds from one watch, sorts by confidence, then by whether the find differs from the
official figures, then by place (New Zealand first, then the key countries) and size. "Not now"
hides a find for a month; it comes back sooner only if it grows by half.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from worldmodel_contract import local
from worldmodel_contract.thennow import in_nz

from worldmodel_api import busy, darkships, fieldwatch, offload, regionwatch

log = logging.getLogger(__name__)

# watch -> (label, mark kinds that count for it, what it is about)
WATCHES: dict[str, tuple[str, tuple[str, ...], str]] = {
    "field": ("Your fields", ("field",), "Fields"),
    "region": ("Region signals", ("region",), "Fields"),
    "official": ("Against official figures", ("official",), "Land"),
    "built": ("New built-up", ("built",), "Land"),
    "gone": ("Built-up gone", ("gone",), "Land"),
    "bare": ("New bare ground", ("bare",), "Land"),
    "radar": ("Radar ship spots", ("radar",), "Ships"),
    "dark": ("Ships gone silent", ("dark",), "Ships"),
    "slick": ("Oil slicks", ("slick",), "Sea"),
    "event": ("Disasters and events", ("event",), "Event"),
    "meet": ("Ships meeting at sea", ("meet",), "Ships"),
    "heat": ("Plants gone quiet or newly hot", ("heat",), "Plants"),
    "lights": ("Night lights", ("lights",), "Lights"),
    "crop": ("Crop health by province", ("crop",), "Fields"),
    "mine": ("Mines growing or shrinking", ("mine",), "Land"),
    "zone": ("My zones", ("zone",), "Zones"),
    "project": ("Projects being built", ("project",), "Projects"),
    "yard": ("Shipyard launches and deliveries", ("yard",), "Shipyards"),
}
LEVELS = ("auto", "all", "medium", "high", "off")
RANK = {"high": 3, "medium": 2, "low": 1, None: 0}
KEY_COUNTRIES = {"AUS", "GBR", "USA"}
NOT_NOW_DAYS = 30
WEEK = 7
PER_WATCH = 2
NZ_BOXES_SEA = [(160.0, -53.0, 180.0, -28.0), (-180.0, -53.0, -170.0, -28.0)]


def _dir() -> Path:
    d = local.user_dir() / "spotting"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


_STATE_LOCK = threading.Lock()


def _write(p: Path, data) -> None:
    tmp = p.with_suffix(p.suffix + ".tmp")  # whole or not at all: a half-written file would lose every mark
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(p)


def _state_file() -> Path:
    return _dir() / "worth_a_look.json"


def state() -> dict:
    """{"seen": {find id: first seen ISO}, "hidden": {find id: {"until": ISO, "size": n}}, "visits": [ISO, ...], "levels": {watch: level}}"""
    s = _read(_state_file(), {})
    for k in ("seen", "hidden", "levels"):
        s.setdefault(k, {})
    s.setdefault("visits", [])
    return s


# ----------------------------------------------------------------------------- how loud each watch is
def rules(rates: list[dict] | None = None, levels: dict | None = None) -> list[dict]:
    """Per watch: your marks, hit rates per confidence, and the lowest confidence that comes through."""
    rates = rates if rates is not None else darkships.hit_rates()
    levels = levels if levels is not None else state()["levels"]
    out = []
    for w, (label, kinds, group) in WATCHES.items():
        by = {c: {"yes": 0, "no": 0} for c in ("high", "medium", "low")}
        for r in rates:
            if r["kind"] in kinds and r.get("confidence") in by:
                by[r["confidence"]]["yes"] += r["yes"]
                by[r["confidence"]]["no"] += r["no"]
        n = sum(v["yes"] + v["no"] for v in by.values())

        def pct(c: str) -> int | None:
            t = by[c]["yes"] + by[c]["no"]
            return round(by[c]["yes"] / t * 100) if t else None

        def enough(c: str, k: int = 3) -> bool:
            return by[c]["yes"] + by[c]["no"] >= k

        if n < 5:
            auto, why = "medium", "fewer than 5 checks yet, so medium and high come through"
        elif enough("high") and pct("high") < 50 and (not enough("medium") or pct("medium") < 50):
            auto, why = "off", f"right only {pct('high')}% of the time even at high, so the watch is quiet"
        elif enough("medium") and pct("medium") < 50:
            auto, why = "high", f"right only {pct('medium')}% of the time at medium, so only high comes through"
        elif enough("low", 5) and pct("low") >= 80:
            auto, why = "all", f"right {pct('low')}% of the time even at low, so low comes through too"
        else:
            auto, why = "medium", "medium and high come through"
        set_ = levels.get(w, "auto") if levels.get(w, "auto") in LEVELS else "auto"
        out.append({"watch": w, "label": label, "group": group, "checks": n, "right_high": pct("high"), "right_medium": pct("medium"),
                    "right_low": pct("low"), "auto": auto, "why": why, "set": set_, "lets": auto if set_ == "auto" else set_})
    return out


def set_level(watch: str, level: str) -> dict:
    if watch not in WATCHES or level not in LEVELS:
        raise ValueError(f"watch must be one of {', '.join(WATCHES)} and level one of {', '.join(LEVELS)}")
    with _STATE_LOCK:
        s = state()
        if level == "auto":
            s["levels"].pop(watch, None)
        else:
            s["levels"][watch] = level
        _write(_state_file(), s)
    return next(r for r in rules(levels=s["levels"]) if r["watch"] == watch)


def lets_through(level: str, confidence: str | None) -> bool:
    need = {"all": 1, "medium": 2, "high": 3, "off": 99}.get(level, 2)
    return RANK.get(confidence, 0) >= need


# ----------------------------------------------------------------------------- the pool of finds
def _place(lon: float | None, lat: float | None, country: str | None = None) -> int:
    """2 New Zealand, 1 a key country, 0 the rest."""
    if country == "NZL" or (lon is not None and lat is not None and in_nz(lon, lat)):
        return 2
    return 1 if country in KEY_COUNTRIES else 0


def _field_finds(today: date) -> list[dict]:
    out = []
    try:
        ov = fieldwatch.overview(today)
    except Exception as exc:  # noqa: BLE001
        log.warning("worthwatch: fields: %s", exc)
        return out
    for f in ov["fields"]:
        ring = (f.get("geometry") or {}).get("coordinates", [[]])[0]
        lon = sum(p[0] for p in ring) / len(ring) if ring else None
        lat = sum(p[1] for p in ring) / len(ring) if ring else None
        for fl in f.get("flags") or []:
            check = check_words = None
            if fl["flag"] == "drop":
                check, check_words = _usual_drop(f["id"], today)
            out.append({"id": f"field:{f['id']}:{fl['flag']}", "watch": "field", "group": "Fields", "title": f"Your field \"{f['name']}\": {fl['label'][0].lower()}{fl['label'][1:]}",
                        "confidence": fl["confidence"], "why": fl["reasons"], "check": check, "check_words": check_words,
                        "lon": lon, "lat": lat, "size": f.get("ha") or 0, "place": _place(lon, lat),
                        "open": f"/spotting?tab=fields&field={f['id']}", "open_label": "Field line",
                        "mark_kind": "field", "mark_id": f"{f['id']}:{fl['flag']}",
                        "when": (f.get("latest") or {}).get("day"), "when_kind": "picture"})
    return out


def _usual_drop(fid: str, today: date) -> tuple[str | None, str | None]:
    """Whether a sudden drop also happened near this date in past years (harvest or cutting)."""
    rows = sorted((r for r in fieldwatch.readings(fid).get("rows", {}).values() if r.get("ndvi") is not None), key=lambda r: r["day"])
    cut = (today - timedelta(days=365)).isoformat()
    past = [r for r in rows if r["day"] < cut]
    d0 = today.timetuple().tm_yday
    years = set()
    for a, b in zip(past, past[1:]):
        gap = (date.fromisoformat(b["day"]) - date.fromisoformat(a["day"])).days
        dd = date.fromisoformat(b["day"]).timetuple().tm_yday
        if a["ndvi"] - b["ndvi"] >= 0.25 and gap <= 30 and min(abs(dd - d0), 365 - abs(dd - d0)) <= 30:
            years.add(b["day"][:4])
    if years:
        return "usual", f"Likely harvest or cutting: the same kind of drop happened near this date in {', '.join(sorted(years))}."
    return None, None


def _region_finds(today: date) -> list[dict]:
    out = []
    for r in regionwatch.REGIONS:
        try:
            sig = regionwatch.signal(r["id"], today)
            w = regionwatch.weather_check(r["id"])
        except Exception as exc:  # noqa: BLE001
            log.warning("worthwatch: region %s: %s", r["id"], exc)
            continue
        chk = regionwatch.judge_against_rain(sig, w)
        if sig.get("verdict") in ("browner", "greener"):
            lon, lat = r["point"]
            out.append({"id": f"region:{r['id']}:{sig['verdict']}:{today:%Y-%m}", "watch": "region", "group": "Fields",
                        "title": f"{r['name']}: fields {sig['verdict']} than usual for the date", "confidence": sig["confidence"],
                        "why": f"{sig['below'] if sig['verdict'] == 'browner' else sig['above']} of {sig['fields_read']} sample fields at least "
                               f"{regionwatch.OFF_DIFF} off their usual greenness (typical field {sig['diff']:+.2f}), from {sig['pictures']} clear pictures "
                               f"in the last {regionwatch.RECENT_DAYS} days",
                        "check": chk["check"], "check_words": chk["check_words"], "lon": lon, "lat": lat,
                        "size": abs(sig["diff"] or 0), "place": _place(lon, lat, r["country"]),
                        "open": f"/spotting?tab=regions&region={r['id']}", "open_label": "Region line",
                        "region": r["id"], "country": r["country"], "when": None, "when_kind": "recent", "days": regionwatch.RECENT_DAYS})
        elif sig.get("verdict") == "usual" and chk.get("check") == "differs":
            lon, lat = r["point"]
            out.append({"id": f"region:{r['id']}:dry-but-usual:{today:%Y-%m}", "watch": "region", "group": "Fields",
                        "title": f"{r['name']}: fields look usual in a dry spell", "confidence": "low",
                        "why": f"sample fields {sig['diff']:+.2f} against usual", "check": "differs", "check_words": chk["check_words"],
                        "lon": lon, "lat": lat, "size": 0, "place": _place(lon, lat, r["country"]),
                        "open": f"/spotting?tab=regions&region={r['id']}", "open_label": "Region line",
                        "region": r["id"], "country": r["country"], "when": None, "when_kind": "recent", "days": regionwatch.RECENT_DAYS})
    return out


def _official_finds() -> list[dict]:
    out = []
    try:
        rows = regionwatch.consents_check()["rows"]
    except Exception as exc:  # noqa: BLE001
        log.warning("worthwatch: consents: %s", exc)
        return out
    for r in rows:
        if r.get("check") != "differs":
            continue
        far = r["m2_per_home"] > regionwatch.HOME_M2[1] * 2 or r["m2_per_home"] < regionwatch.HOME_M2[0] / 2
        conf = "medium" if far and abs(r["built_added_ha"]) >= 10 else "low"
        lon, lat = (r["box"][0] + r["box"][2]) / 2, (r["box"][1] + r["box"][3]) / 2
        out.append({"id": f"official:consents:{r['district']}:{r['built_to']}", "watch": "official", "group": "Land",
                    "title": f"{r['area']}: {r['built_added_ha']:,} ha newly built-up, {r['homes']:,} homes consented",
                    "confidence": conf, "why": f"built-up land in the {r['built_from']} and {r['built_to']} yearly maps; homes consented in {r['district']} "
                                               f"{r['homes_from']} to {r['homes_to']}", "check": "differs", "check_words": "Differs: " + r["words"],
                    "lon": lon, "lat": lat, "size": abs(r["built_added_ha"]), "place": 2,
                    "open": f"/spotting?tab=regions&view=official", "open_label": "Both figures",
                    "country": "NZL", "district": r["district"], "when": str(r["built_to"]), "when_kind": "yearly map"})
    return out


def _land_finds() -> list[dict]:
    from worldmodel_api import landwatch

    out, seen = [], set()
    last = landwatch._years()[-1]
    d = local.home() / "live" / "landwatch"
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.json")):
        if f.name.startswith("linz"):
            continue
        body = _read(f, {})
        for p in body.get("patches") or []:
            if p["id"] in seen or p.get("year", 0) < last - 1:
                continue
            seen.add(p["id"])
            out.append({"id": f"land:{p['id']}", "watch": p["kind"], "group": "Land", "mark_kind": p["kind"], "mark_id": p["id"],
                        "title": f"{p['label']}: {p['ha']:.1f} ha" + (f", was {p['was']}" if p.get("was") else ""),
                        "confidence": p["confidence"], "why": f"first seen in the {p['year']} map; {p['reasons']}", "check": None, "check_words": None,
                        "lon": p["lon"], "lat": p["lat"], "size": p["ha"], "place": _place(p["lon"], p["lat"]),
                        "open": f"/spotting?tab=land&lon={p['lon']}&lat={p['lat']}", "open_label": "Then and now",
                        "when": str(p["year"]), "when_kind": "yearly map"})
    return out


def _radar_finds(now: float) -> list[dict]:
    out, seen = [], set()
    d = darkships._dir()
    for f in sorted(d.glob("spots-*.json")):
        if now - f.stat().st_mtime > WEEK * 86400:
            continue
        for feat in (_read(f, {}).get("features") or []):
            p = feat.get("properties") or {}
            if p.get("matched"):
                continue
            lon, lat = feat["geometry"]["coordinates"]
            key = f"radar:{p.get('id') or f'{round(lon, 3)}:{round(lat, 3)}'}"
            if key in seen:
                continue
            seen.add(key)
            L = p.get("length_m")
            out.append({"id": key, "watch": "radar", "group": "Ships", "mark_kind": "radar", "mark_id": p.get("id") or key,
                        "title": f"Possible ship without AIS" + (f", about {round(L)} m" if L else ""), "confidence": p.get("confidence"),
                        "why": p.get("reasons") or "", "check": None, "check_words": None, "lon": lon, "lat": lat, "size": L or 0,
                        "place": _place(lon, lat), "open": f"/?at={lon},{lat},9&show=radar_ships", "open_label": "Radar spot on the map",
                        "sea": True, "when": p.get("when"), "when_kind": "picture"})
    return out


def _dark_finds(now: float) -> list[dict]:
    """Ships gone silent in New Zealand waters (from the ships this app saved)."""
    try:
        from worldmodel_api import live

        store = live._store()
        s = local.load_settings()
        if not s.get("watch_dark_ships", True):
            return []
    except Exception:  # noqa: BLE001 - no ship store here
        return []
    out = []
    for box in NZ_BOXES_SEA:
        try:
            got = darkships.went_dark(store, *box, days=WEEK, hours=float(s.get("watch_dark_hours", 12) or 12),
                                      port_km=float(s.get("watch_dark_port_km", 20) or 20),
                                      port_near=lambda lon, lat, km: live.SHIPS.port_near(lon, lat, within_km=km), now=now, strict=True)
        except Exception as exc:  # noqa: BLE001
            log.warning("worthwatch: went dark: %s", exc)
            continue
        for feat in got.get("features") or []:
            p = feat["properties"]
            lon, lat = feat["geometry"]["coordinates"]
            out.append({"id": f"dark:{p['id']}", "watch": "dark", "group": "Ships", "mark_kind": "dark", "mark_id": p["id"],
                        "title": f"{p.get('name') or 'A ship'} went silent at sea for {p['silent_hours']:.0f} hours", "confidence": p["confidence"],
                        "why": p["reasons"], "check": None, "check_words": None, "lon": lon, "lat": lat, "size": p["silent_hours"],
                        "place": 2, "open": f"/?at={lon},{lat},8&show=went_dark", "open_label": "Where it went quiet",
                        "sea": True, "when": p.get("last_heard"), "when_kind": "reports",
                        "ship": {"mmsi": p["mmsi"], "name": p.get("name"), "hours": p["silent_hours"], "again_lon": p.get("again_lon"),
                                 "again_lat": p.get("again_lat"), "jump_km": p.get("jump_km"), "others": p.get("others_near")}})
    return out


def _slick_finds(now: float) -> list[dict]:
    from worldmodel_api import disasters

    out, seen = [], set()
    for f in sorted(disasters._dir().glob("slicks-*.json")):
        if now - f.stat().st_mtime > WEEK * 86400:
            continue
        for feat in (_read(f, {}).get("features") or []):
            p = feat.get("properties") or {}
            if p.get("id") in seen or not p.get("when") or p["when"] < datetime.fromtimestamp(now - 14 * 86400, UTC).strftime("%Y-%m-%d"):
                continue
            seen.add(p.get("id"))
            pt = _first_point(feat.get("geometry"))
            if not pt:
                continue
            out.append({"id": f"slick:{p['id']}", "watch": "slick", "group": "Sea", "mark_kind": "slick", "mark_id": p["id"],
                        "title": f"Possible oil slick, {p.get('length_km', 0)} km long", "confidence": p.get("confidence"),
                        "why": f"seen {p['when'][:10]} in a radar picture; " + _words(p.get("reasons")),
                        "check": None, "check_words": None, "lon": pt[0], "lat": pt[1], "size": p.get("area_km2") or 0,
                        "place": _place(*pt), "open": f"/?at={pt[0]},{pt[1]},8&show=oil_slicks", "open_label": "Radar picture",
                        "sea": True, "when": p.get("when"), "when_kind": "picture"})
    return out


def _words(v) -> str:
    return "; ".join(str(x) for x in v) if isinstance(v, list) else str(v or "")


def _first_point(g: dict | None) -> tuple[float, float] | None:
    c = (g or {}).get("coordinates")
    while isinstance(c, list) and c and isinstance(c[0], list):
        c = c[0]
    return (float(c[0]), float(c[1])) if isinstance(c, list) and len(c) >= 2 else None


def _event_finds(now: float) -> list[dict]:
    from worldmodel_api import disasters

    out, seen = [], set()
    since = datetime.fromtimestamp(now - 14 * 86400, UTC).strftime("%Y-%m-%d")
    for f in sorted(disasters._dir().glob("gdacs-*.json")) + sorted(disasters._dir().glob("ems-list-*.json")):
        if now - f.stat().st_mtime > 3 * 86400:
            continue
        for r in _read(f, {}).get("rows") or []:
            if r.get("id") in seen or (r.get("when") or "") < since or r.get("lon") is None:
                continue
            seen.add(r.get("id"))
            if r["source"] == "gdacs":
                conf = "high" if r.get("alert") == "red" else "medium"
                title = f"{disasters.GDACS_KIND.get(r['kind'], r['kind'])}: {r.get('name') or r.get('country') or ''}".strip()
                why = f"GDACS {r.get('alert')} alert from {r['when'][:10]}" + (f"; {r['severity']}" if r.get("severity") else "")
                iso = r.get("iso3")
            else:
                conf = "high"
                title = f"Mapped by Copernicus EMS: {r.get('name')}"
                why = f"activation {r.get('code')} on {r['when'][:10]}; {r.get('products') or 0} maps so far"
                iso = None
            out.append({"id": f"event:{r['source']}:{r['id']}", "watch": "event", "group": "Event", "title": title, "confidence": conf,
                        "mark_kind": "event", "mark_id": r["id"],
                        "why": why, "check": None, "check_words": None, "lon": r["lon"], "lat": r["lat"], "size": 1,
                        "place": _place(r["lon"], r["lat"], iso), "open": f"/spotting?tab=events&event={r['id']}", "open_label": "Pictures",
                        "country": iso, "when": r.get("when"), "when_kind": "alert", "kind": r.get("kind"),
                        "ems": r.get("code") if r["source"] == "ems" else None})
    return out


def _meet_finds(s: dict) -> list[dict]:
    """Ships meeting at sea, from what the twice-a-day read kept (nothing is asked of GFW here)."""
    from worldmodel_api import gfwevents

    out = gfwevents.meeting_finds(gfwevents.meeting_boxes(s), fetch=False)
    for f in out:
        f["place"] = _place(f["lon"], f["lat"])
    return out


def _heat_finds(today: date) -> list[dict]:
    from worldmodel_api import plantheat
    from worldmodel_api.core import rows

    out = plantheat.finds(rows, today)
    for f in out:
        f["place"] = _place(f["lon"], f["lat"], f.get("country"))
    return out


def _lights_finds(s: dict) -> list[dict]:
    from worldmodel_api import nightlights

    out = nightlights.finds(s)
    for f in out:
        f["place"] = _place(f["lon"], f["lat"], f.get("country"))
    return out


def _mine_finds(s: dict) -> list[dict]:
    from worldmodel_api import minewatch
    from worldmodel_api.core import rows

    out = minewatch.finds(rows, s.get("sat_places") or {})
    for f in out:
        f["place"] = _place(f["lon"], f["lat"], f.get("country"))
    return out


def _zone_finds() -> list[dict]:
    from worldmodel_api import zonewatch

    out = zonewatch.finds()
    for f in out:
        f["place"] = _place(f["lon"], f["lat"])
    return out


def _project_finds() -> list[dict]:
    from worldmodel_api import projectwatch

    out = projectwatch.finds()
    for f in out:
        f["place"] = _place(f["lon"], f["lat"], f.get("country"))
    return out


def _yard_finds() -> list[dict]:
    from worldmodel_api import yardwatch

    out = yardwatch.finds()
    for f in out:
        f["place"] = _place(f["lon"], f["lat"])
    return out


def _crop_finds() -> list[dict]:
    from worldmodel_api import crophealth

    out = crophealth.finds()
    for f in out:
        f["place"] = _place(None, None, f.get("country"))
    return out


POOL_KEEP = 3600  # seconds: the longest the Briefing and the Spotting menu share one look at the watches
# One look at a time, on a thread of its own (busy.Kept), worked out in the helper program beside the API (offload.py)
# so it never holds up the pages. A look is worked out again when a watch round has found something new (forget()),
# a mark is made, or after POOL_KEEP; calls that arrive meanwhile get the last look at once. It used to be worked out
# from scratch every 10 minutes inside the API, and on the full data one look took from one to 25 minutes.
_POOL = busy.Kept("the watches' finds", stale_ok=lambda old, new: old is not None and old[0] == new[0])
_gen = [0]


def pool(today: date | None = None, now: float | None = None) -> list[dict]:
    today = today or date.today()
    now = now or time.time()
    key = (str(local.home()), today.isoformat(), _gen[0], int(now // POOL_KEEP))
    return _POOL.get(key, lambda: offload.run(pool_in_helper, today, now))


def pool_in_helper(today: date, now: float) -> list[dict]:
    """_pool, in the helper program: it has none of the API's start-up, so the ships' port finder is set here."""
    try:
        from worldmodel_api import journeys, live
        from worldmodel_api.core import rows

        if live.SHIPS.ports_fn is None:
            live.SHIPS.ports_fn = lambda: journeys.ports(rows)
    except Exception:  # noqa: BLE001 - the went-dark watch then skips the port check
        pass
    return _pool(today, now)


def forget() -> None:
    """Drops the kept look at the watches (after a mark or a new round): the next call works out a new one."""
    _gen[0] += 1


def forget_all() -> None:
    """Also drops the last look (tests)."""
    _gen[0] += 1
    _POOL.clear()


def _pool(today: date, now: float) -> list[dict]:
    s = local.load_settings()
    out: list[dict] = []
    parts = [("watch_fields", lambda: _field_finds(today)), ("watch_regions", lambda: _region_finds(today)),
             ("watch_consents", _official_finds), ("watch_buildings", _land_finds), ("watch_dark_ships", lambda: _radar_finds(now)),
             ("watch_dark_ships", lambda: _dark_finds(now)), ("watch_slicks", lambda: _slick_finds(now)),
             ("watch_disasters", lambda: _event_finds(now)), ("watch_meetings", lambda: _meet_finds(s)),
             ("watch_plant_heat", lambda: _heat_finds(today)), ("watch_night_lights", lambda: _lights_finds(s)),
             ("watch_crop_health", _crop_finds), ("watch_mines", lambda: _mine_finds(s)),
             ("zones_on", _zone_finds), ("projects_on", _project_finds),
             ("shipyards_watch", _yard_finds)]
    for switch, fn in parts:
        if not s.get(switch, True):
            continue
        busy.step(switch)  # a part that takes over 10 s is logged, so a slow look says which watch
        try:
            out += fn()
        except Exception as exc:  # noqa: BLE001 - one watch failing leaves the rest
            log.warning("worthwatch: %s: %s", switch, exc)
    busy.step("done")
    return out


# ----------------------------------------------------------------------------- the short list
def sort_key(f: dict) -> tuple:
    return (-RANK.get(f.get("confidence"), 0), 0 if f.get("check") == "differs" else 1 if f.get("check") is None else 2,
            -f.get("place", 0), -(f.get("size") or 0))


def pick(finds: list[dict], st: dict, levels: dict[str, str], count: int, now: datetime) -> dict:
    """The short list and the counts behind it. Updates st["seen"] with finds seen for the first time."""
    seen, hidden = st["seen"], st["hidden"]
    iso = now.isoformat(timespec="seconds")
    for f in finds:
        seen.setdefault(f["id"], iso)
    visits = sorted(st.get("visits") or [])
    since = min((now - timedelta(days=WEEK)).isoformat(), visits[-1] if visits else iso)
    marks = darkships.marks()
    fresh, quiet_count = [], 0
    for f in finds:
        h = hidden.get(f["id"])
        if h and h.get("until", "") > iso and not ((f.get("size") or 0) >= (h.get("size") or 0) * 1.5 and (f.get("size") or 0) > 0):
            continue
        if f"{f.get('mark_kind') or f['watch']}|{f.get('mark_id') or f['id']}" in marks:
            continue
        if seen.get(f["id"], iso) < since:
            continue
        if not lets_through(levels.get(f["watch"], "medium"), f.get("confidence")):
            quiet_count += 1
            continue
        fresh.append(f)
    fresh.sort(key=sort_key)
    chosen, per = [], {}
    for f in fresh:
        if len(chosen) >= count:
            break
        if per.get(f["watch"], 0) >= PER_WATCH:
            continue
        per[f["watch"]] = per.get(f["watch"], 0) + 1
        chosen.append(f)
    return {"items": chosen, "new": len(fresh), "held_back": quiet_count}


def worth_a_look(count: int | None = None, visit: bool = False, today: date | None = None, now: datetime | None = None) -> dict:
    """The Briefing card: the best few new finds, with the counts behind them."""
    s = local.load_settings()
    count = int(s.get("worth_a_look_count", 5) if count is None else count)
    now = now or datetime.now(UTC)
    if count <= 0:
        return {"items": [], "off": True, "note": "Worth a look is switched off (Settings > Satellite)."}
    st = state()
    rl = rules(levels=st["levels"])
    levels = {r["watch"]: r["lets"] for r in rl}
    finds = pool(today, now.timestamp())
    got = pick(finds, st, levels, count, now)
    quiet = [r["label"] for r in rl if r["lets"] == "off"]
    with _STATE_LOCK:  # read again under the lock: a "not now" made meanwhile is kept
        st2 = state()
        before = json.dumps(st2, sort_keys=True)
        st2["seen"].update({k: v for k, v in st["seen"].items() if k not in st2["seen"]})
        if visit:
            st2["visits"] = (st2.get("visits") or [])[-19:] + [now.isoformat(timespec="seconds")]
        week_ago = (now - timedelta(days=60)).isoformat()
        ids = {f["id"] for f in finds}
        st2["seen"] = {k: v for k, v in st2["seen"].items() if v >= week_ago or k in ids}
        st2["hidden"] = {k: v for k, v in st2["hidden"].items() if v.get("until", "") > now.isoformat()}
        if json.dumps(st2, sort_keys=True) != before:  # the Spotting menu's count asks often and mostly changes nothing
            _write(_state_file(), st2)
    notes = []
    if quiet:
        notes.append(f"Quiet because your checks found them often wrong: {', '.join(quiet)}.")
    if got["held_back"]:
        notes.append(f"{got['held_back']} lower-confidence finds held back by the quiet rules.")
    return {"items": got["items"], "shown": len(got["items"]), "new": got["new"], "total": len(finds), "notes": notes,
            "rules": rl, "count": count}


def not_now(fid: str, size: float | None = None, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    with _STATE_LOCK:
        st = state()
        st["hidden"][fid] = {"until": (now + timedelta(days=NOT_NOW_DAYS)).isoformat(timespec="seconds"), "size": size or 0}
        _write(_state_file(), st)
    return st["hidden"][fid]


def week_count() -> int:
    """New finds this week that pass the quiet rules (the small number on the Spotting menu item)."""
    try:
        got = worth_a_look(count=99)
        return int(got.get("new") or 0)
    except Exception:  # noqa: BLE001
        return 0
