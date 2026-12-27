"""Projects being built (Satellite > Things I watch > Projects being built): big projects under
construction picked a few at a time from the 'projects_building' map layer (the data side merges
GEM, EIA-860M, UK REPD, Te Waihanga, Wikidata and OpenStreetMap into it), each checked from
Sentinel-2 pictures on its own timetable, the way My zones are (zonewatch.check_zone does the
looking), with a stage ladder, a start picture and an end picture.

How the list grows: a slow start (RAMP_FIRST in the first week, then RAMP_WEEKLY a week for
RAMP_WEEKS weeks, a few each day), then the monthly rate (setting projects_per_month, also a
little each day); New Zealand first, then the other first countries, then the rest of the world biggest first. Nothing is ever deleted: a
finished project gets a review period (projects_review_checks more checks, then an end note) and is
then kept as history, with no more picture checks. Its end picture keeps being looked for in the
picture catalogues (no downloads) for END_SEARCH_MONTHS.

Kept in var/projects: projects.json (every project, its stage and life), log.jsonl (what was done
when, for the collection log), and a folder per project with its checks (as a zone's: pictures,
shares, changes, report) plus start.jpg and end.jpg.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import shutil
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from worldmodel_contract import local
from worldmodel_contract import projects as spec

from worldmodel_api import quiet
from worldmodel_api import zonewatch

log = logging.getLogger(__name__)

PER_RUN_CHECKS = 2       # picture checks in one 15-minute look
TYPED_PER_RUN = 4  # hand-typed plants added a look (their first checks follow, two a look)
PER_RUN_ADDS = 3         # projects added in one look (the day's adds are spread out)
SECTION_KM = 2.0         # a road or rail line is watched as boxes this wide along it
MOST_SECTIONS = 12
MAX_BOX_KM = 40.0
WORKED_UP = 0.05         # bare-or-built share up this much from the start: ground broken
SETTLE = 0.02            # worked share moving less than this between clear checks: settling
STRUCT_UP = 0.05         # built-looking share up this much: structures up
SEASON_DAYS = 25         # a check is held against a picture from before the work, within this many days of the same date
SNOW_MOST = 0.5          # with less than this of the box clear of snow and cloud, a picture is not measured
CLOUDY_DAYS = 7          # a cloudy check is tried again after this many days, not at the next monthly one
FAILED_DAYS = 2          # and a failed one after this many
NO_DAYS = 180            # a stage you said no to is not reached again from the pictures for this long
JUDGED = 2               # bumped when the way stages are judged changes: kept checks are judged again
REJUDGE_PER_RUN = 6      # projects judged again in one look
DISK_STOP = 0.95         # checks wait while the drive is this full
_ID = re.compile(r"^[0-9a-f]{10}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_lock = threading.RLock()
_BUSY = threading.Lock()
_STATE: dict = {"working": None}
_SIZE: dict = {"at": 0.0, "bytes": 0}
_COUNTRY: dict[tuple[float, float], str | None] = {}
_SEA: dict[tuple[float, float], bool] = {}

Rows = Callable[[str, list], list[dict]]


# ============================================================================= where things are kept
def root() -> Path:
    d = local.home() / "projects"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _file() -> Path:
    return root() / "projects.json"


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def registry() -> dict:
    with _lock:
        d = _read_json(_file(), None) or {}
        d.setdefault("projects", {})
        d.setdefault("removed", [])
        return d


def _save(d: dict) -> None:
    with _lock:
        local.save_json(_file(), d, indent=1)


def log_event(what: str, p: dict | None = None, note: str = "", when: datetime | None = None) -> None:
    row = {"t": (when or datetime.now(UTC)).isoformat(timespec="seconds"), "what": what}
    if p:
        row.update(id=p["id"], name=p.get("name"))
    if note:
        row["note"] = note[:300]
    with _lock:
        with open(root() / "log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_log(days: int = 30, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(UTC)
    since = (now - timedelta(days=days)).isoformat()
    out = []
    try:
        with open(root() / "log.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("t", "") >= since:
                    out.append(r)
    except OSError:
        pass
    return out


def hid(src_id: str) -> str:
    return hashlib.sha1(src_id.encode("utf-8")).hexdigest()[:10]


def valid_id(pid: str) -> bool:
    return bool(_ID.match(pid or ""))


def project_dir(p: dict) -> Path:
    for d in root().glob(f"*-{p['id']}"):
        if d.is_dir():
            return d
    d = root() / f"{zonewatch.slug(p.get('name') or 'project')}-{p['id']}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def kept_bytes(fresh: bool = False) -> int:
    """Bytes kept under var/projects (worked out at most every ten minutes)."""
    if fresh or time.time() - _SIZE["at"] > 600:
        total = 0
        for f in root().rglob("*"):
            try:
                if f.is_file():
                    total += f.stat().st_size
            except OSError:
                continue
        _SIZE.update(at=time.time(), bytes=total)
    return _SIZE["bytes"]


# ============================================================================= the watched shape
def _square(lon: float, lat: float, km: float) -> list[float]:
    dy = km / 2 / 110.574
    dx = km / 2 / (111.32 * max(0.1, math.cos(math.radians(lat))))
    return [round(lon - dx, 5), round(lat - dy, 5), round(lon + dx, 5), round(lat + dy, 5)]


def _line_points(shape: dict) -> list[list[list[float]]]:
    t, c = shape.get("type"), shape.get("coordinates") or []
    if t == "LineString":
        return [c]
    if t == "MultiLineString":
        return list(c)
    return []


def _seg_km(a, b) -> float:
    k = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((b[0] - a[0]) * 111.32 * k, (b[1] - a[1]) * 110.574)


def sections(shape: dict, every_km: float = SECTION_KM, most: int = MOST_SECTIONS) -> list[dict]:
    """Boxes along a line (a road or rail line being built): one every `every_km`, at most `most`
    spread evenly. Each {n, lon, lat, box, km} (km = how far along)."""
    pts: list[tuple[float, float, float]] = []  # lon, lat, km along
    along = 0.0
    for line in _line_points(shape):
        for i, p in enumerate(line):
            if i:
                along += _seg_km(line[i - 1], p)
            pts.append((p[0], p[1], along))
    if not pts:
        return []
    total = pts[-1][2]
    n = max(1, min(most, int(total // every_km) + 1))
    marks = [total * (i + 0.5) / n for i in range(n)] if n > 1 else [total / 2]
    out, j = [], 0
    for i, m in enumerate(marks):
        while j < len(pts) - 1 and pts[j + 1][2] < m:
            j += 1
        lon, lat, _ = pts[j]
        out.append({"n": i + 1, "lon": round(lon, 5), "lat": round(lat, 5), "km": round(m, 1), "box": _square(lon, lat, every_km)})
    return out


def _box_of(shape: dict) -> list[float] | None:
    xs, ys = [], []

    def walk(c):
        if c and isinstance(c[0], (int, float)):
            xs.append(c[0])
            ys.append(c[1])
        else:
            for x in c or []:
                walk(x)
    walk(shape.get("coordinates"))
    if not xs:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


def watched_geometry(p: dict) -> tuple[dict, list[dict]]:
    """(the geometry checked, the sections along a line). A point gets a square sized for its kind;
    an outline its own box widened a little; a line a chain of boxes along it."""
    shape = p.get("shape")
    if isinstance(shape, str):
        try:
            shape = json.loads(shape)
        except ValueError:
            shape = None
    if shape and shape.get("type") in ("LineString", "MultiLineString"):
        secs = sections(shape)
        if secs:
            return {"type": "MultiPolygon", "coordinates": [zonewatch.box_shape(s["box"])["coordinates"] for s in secs]}, secs
    if shape and shape.get("type") in ("Polygon", "MultiPolygon"):
        b = _box_of(shape)
        if b:
            pw, ph = (b[2] - b[0]) * 0.15, (b[3] - b[1]) * 0.15
            b = [b[0] - pw, b[1] - ph, b[2] + pw, b[3] + ph]
            wk, hk = zonewatch.box_km(b)
            if max(wk, hk) > MAX_BOX_KM:  # very big outline: a box round its middle
                b = _square((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, MAX_BOX_KM)
            return zonewatch.box_shape([round(v, 5) for v in b]), []
    try:
        km = float(p.get("box_km") or 0) or spec.box_km(p["kind"], p.get("size"), p.get("sub"))
    except (TypeError, ValueError):
        km = spec.box_km(p["kind"], p.get("size"), p.get("sub"))
    return zonewatch.box_shape(_square(p["lon"], p["lat"], km)), []


# ============================================================================= what can be picked
def _country(lon: float, lat: float) -> str | None:
    k = (round(lon, 3), round(lat, 3))
    if k not in _COUNTRY:
        try:
            from worldmodel_api import spotting

            got = spotting.country_at(lon, lat)
            _COUNTRY[k] = got[0] if got else None
        except Exception:  # noqa: BLE001 - shapes not loaded: no country
            _COUNTRY[k] = None
    return _COUNTRY[k]


def candidates(q: Rows) -> list[dict]:
    """The layer's projects being built, as dicts (shape kept as given)."""
    from worldmodel_api import sectors

    out = []
    for f in sectors._layer_features(q, spec.LAYER_ID):
        p = dict(f.get("properties") or {})
        c = (f.get("geometry") or {}).get("coordinates") or []
        if len(c) < 2 or not p.get("id") or p.get("kind") not in spec.KINDS:
            continue
        p["lon"], p["lat"] = float(c[0]), float(c[1])
        out.append(p)
    return out


def _first_order(settings: dict) -> list[str]:
    return [c.strip().upper() for c in str(settings.get("projects_first") or "").split(",") if c.strip()]


def pick_order(cands: list[dict], settings: dict, have: set[str], removed: set[str], near: list[tuple[str, float, float]],
               watched: list[dict] | None = None) -> list[dict]:
    """Candidates that may be added, in the order they would be: the hand-typed big plants, then the
    first countries in their order, then the rest of the world, biggest (over its size rule) first;
    building sites with no name last. Fields at sea and parts of a project already here are left out."""
    first = _first_order(settings)
    kinds = settings.get("projects_kinds") or {}
    rules = settings.get("projects_rules") or {}
    out = []
    for p in cands:
        if p.get("status") != "building" or kinds.get(p["kind"]) is False or _at_sea(p):
            continue
        if p["id"] in have or p["id"] in removed:
            continue
        if any(k == p["kind"] and abs(lo - p["lon"]) < 0.005 and abs(la - p["lat"]) < 0.005 for k, lo, la in near):
            continue  # already watched under another list's name
        country = p.get("country") or _country(p["lon"], p["lat"])
        p["country"] = country
        if not spec.passes(p["kind"], p.get("size"), country, rules):
            continue
        out.append(p)
    out.sort(key=lambda p: (not p.get("first"), spec.nameless(p["name"]), first.index(p["country"]) if p.get("country") in first else len(first),
                            -spec.bigness(p["kind"], p.get("size"), p.get("country"), rules), p["name"]))
    return _one_each(out, watched or [])


def _one_each(order: list[dict], watched: list[dict]) -> list[dict]:
    """The queue without parts of a road, rail line or development that is watched or stands before them."""
    seen: dict[str, list[dict]] = {}  # by each telling word of the name, so 4,000 names need no all-against-all

    def match(p: dict) -> bool:
        return any(spec.same_work(p, x) for w in spec.name_words(p["name"]) for x in seen.get(w, ()))

    def add(p: dict) -> None:
        for w in spec.name_words(p.get("name") or ""):
            seen.setdefault(w, []).append(p)
    for p in watched:
        if p["kind"] in spec.PARTS_OF:
            add(p)
    out = []
    for p in order:
        if p["kind"] in spec.PARTS_OF:
            if match(p):
                continue
            add(p)
        out.append(p)
    return out


def _at_sea(p: dict) -> bool:
    """An oil or gas field out at sea, where satellite pictures show only water."""
    if p.get("kind") != "oil_gas":
        return False
    k = (round(p["lon"], 3), round(p["lat"], 3))
    if k not in _SEA:
        try:
            from shapely.geometry import Point

            from worldmodel_api import spotting

            _, tree = spotting._country_shapes()
            _SEA[k] = tree is not None and not len(tree.query(Point(*k).buffer(0.05), predicate="intersects"))  # 5 km: outlines are rough
        except Exception:  # noqa: BLE001 - shapes not loaded: taken as land
            return False
    return _SEA[k]


def _quota(per_month: int, days: int) -> int:
    """How many may have been added in all by this day: RAMP_FIRST on the first day, then the slow
    start's RAMP_WEEKLY x RAMP_WEEKS spread evenly over its five weeks, then the monthly rate, each
    handed out a little every day so something is added most days rather than a week's worth at once."""
    ramp_end = 7 * (spec.RAMP_WEEKS + 1)
    quota = spec.RAMP_FIRST + spec.RAMP_WEEKLY * spec.RAMP_WEEKS * min(days, ramp_end) // ramp_end
    if days >= ramp_end:
        quota += per_month * (days - ramp_end + 1) // 30
    return quota


def allowed(settings: dict, started: str | None, added_auto: int, now: datetime) -> int:
    """How many more may be added now under the slow start and the monthly rate."""
    if settings.get("projects_paused") or not settings.get("projects_on", True):
        return 0
    per_month = int(settings.get("projects_per_month", 40) or 0)
    if per_month <= 0:
        return 0
    days = 0 if not started else max(0, (now - datetime.fromisoformat(started)).days)
    return max(0, _quota(per_month, days) - added_auto)


def next_add(settings: dict, started: str | None, added_auto: int, now: datetime) -> str | None:
    """When the next project may be added: now when one may be now, None when adding is stopped."""
    if not started or allowed(settings, started, added_auto, now) > 0:
        return now.isoformat(timespec="minutes")
    t0 = datetime.fromisoformat(started)
    for d in range(max(0, (now - t0).days) + 1, 400):
        if allowed(settings, started, added_auto, t0 + timedelta(days=d)) > 0:
            return (t0 + timedelta(days=d)).isoformat(timespec="minutes")
    return None


def _new_record(c: dict, by: str, now: datetime) -> dict:
    p = {k: c.get(k) for k in ("name", "kind", "size", "unit", "country", "lon", "lat", "sources", "url", "owner", "sub", "expected",
                               "begun", "opened", "osm", "on", "what", "approx", "box_km") if c.get(k) not in (None, "", [])}
    p.update(id=hid(c["id"]), src=c["id"], added=now.isoformat(timespec="seconds"), by=by, life="building", stage="listed",
             stages=[{"stage": "listed", "day": now.date().isoformat(), "why": f"On {', '.join(c.get('sources') or [c.get('source') or 'a list'])} as being built"}],
             checks=0, list_status=c.get("status") or "building")
    if c.get("shape"):
        p["shape"] = c["shape"] if isinstance(c["shape"], dict) else json.loads(c["shape"])
    geom, secs = watched_geometry(p)
    p["geometry"] = geom
    if secs:
        p["sections"] = secs
    p["box"] = [round(v, 5) for v in zonewatch.bbox(geom)]
    return p


def add_some(q: Rows, settings: dict, now: datetime | None = None, most: int = PER_RUN_ADDS) -> list[dict]:
    """Adds the next few projects the slow start and the monthly rate allow. Returns them."""
    now = now or datetime.now(UTC)
    with _lock:
        d = registry()
        d.setdefault("started", now.isoformat(timespec="seconds"))
        auto = sum(1 for p in d["projects"].values() if p.get("by") == "auto")
        n = min(most, allowed(settings, d["started"], auto, now))
        stopped = settings.get("projects_paused") or not settings.get("projects_on", True)
        have = {p["src"] for p in d["projects"].values()}
        near = [(p["kind"], p["lon"], p["lat"]) for p in d["projects"].values()]
        cands = candidates(q) if (n > 0 or not stopped) else []
        _tidy(d, cands, now)
        order = pick_order(cands, settings, have, set(d["removed"]), near, _live(d))
        # the hand-typed big plants (catalogues/big_factories.yaml) come in at once, outside the slow start
        typed = [] if stopped else [c for c in order if c.get("first")][:TYPED_PER_RUN]
        pick = typed + [c for c in order if not c.get("first")][:max(0, n)]
        if not pick:
            if order:
                d["waiting"] = len(order)
            _save(d)
            return []
        got = []
        for c in pick:
            p = _new_record(c, "you" if c.get("first") else "auto", now)
            d["projects"][p["id"]] = p
            got.append(p)
        d["last_add"] = now.isoformat(timespec="seconds")
        d["waiting"] = max(0, len(order) - len(got))
        _save(d)
    for p in got:
        log_event("added", p, f"{spec.KINDS[p['kind']]['one']}" + (f", {p['size']:g} {p.get('unit') or ''}" if p.get("size") else ""), now)
    return got


def _live(d: dict) -> list[dict]:
    return [p for p in d["projects"].values() if p.get("end") not in ("same", "unseen")]


def _tidy(d: dict, cands: list[dict], now: datetime) -> None:
    """Puts right what earlier rules let in, on the registry given (the caller saves it): sizes follow their
    list; fields at sea and parts of another project watched here become history. What you added at a
    place yourself is left alone."""
    by_src = {c["id"]: c for c in cands}
    day = now.date().isoformat()

    def close(p: dict, end: str, words: str) -> None:
        p.update(life="history", end=end, ended=day)
        p.pop("question", None)
        log_event("life", p, words, now)

    mine = [p for p in d["projects"].values() if not str(p.get("src") or "").startswith("you:")]
    for p in mine:
        c = by_src.get(p.get("src"))
        if c and c.get("size") and (c["size"] != p.get("size") or c.get("unit") != p.get("unit")):
            p["size"], p["unit"] = c["size"], c.get("unit")
        if p.get("life") != "history" and not p.get("again") and _at_sea(p):
            close(p, "unseen", "at sea, where pictures show only water: kept as history")
    parts = [p for p in mine if p.get("life") == "building" and p.get("kind") in spec.PARTS_OF and not p.get("again")]
    parts.sort(key=lambda p: (spec.PARTS_OF.index(p["kind"]), -(p.get("size") or 0), p["id"]))
    kept: list[dict] = []
    for p in parts:
        whole = next((k for k in kept if spec.same_work(p, k)), None)
        if whole:
            close(p, "same", f"part of {whole['name']}: kept as history")
        else:
            kept.append(p)


def add_by_hand(req: dict, now: datetime | None = None) -> dict:
    """Watch as a project: {name, kind, lon, lat, size?, geometry? (a line or outline), country?}."""
    now = now or datetime.now(UTC)
    kind = req.get("kind")
    if kind not in spec.KINDS:
        raise ValueError(f"kind must be one of {', '.join(spec.KINDS)}")
    name = " ".join(str(req.get("name") or "").split())[:120]
    if not name:
        raise ValueError("a name is needed")
    lon, lat = float(req["lon"]), float(req["lat"])
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("lon and lat are out of range")
    c = {"id": f"you:{name}:{round(lon, 4)}:{round(lat, 4)}", "name": name, "kind": kind, "lon": lon, "lat": lat,
         "size": float(req["size"]) if req.get("size") not in (None, "") else None, "unit": spec.KINDS[kind]["unit"],
         "country": req.get("country") or _country(lon, lat), "sources": ["Added by you"], "status": "building",
         "begun": req.get("begun"), "expected": req.get("expected"), "url": req.get("url")}
    g = req.get("geometry")
    if isinstance(g, dict) and g.get("type") in ("LineString", "MultiLineString", "Polygon", "MultiPolygon"):
        c["shape"] = g
    p = _new_record(c, "you", now)
    with _lock:
        d = registry()
        d["projects"][p["id"]] = p
        if p["src"] in d["removed"]:
            d["removed"].remove(p["src"])
        _save(d)
    log_event("added", p, "added by you", now)
    return p


# ============================================================================= checks
def due(p: dict, settings: dict, now: datetime) -> bool:
    if p.get("life") == "history":
        return False
    last = p.get("last_check")
    if not last:
        return True
    return datetime.fromisoformat(last) + timedelta(days=_every(p, settings)) <= now


def _every(p: dict, settings: dict) -> int:
    """Days to the next check: the timetable's, or sooner after a cloudy or failed one."""
    every = spec.EVERY_DAYS.get(settings.get("projects_every") or "monthly", 30)
    if p.get("error"):
        return min(every, FAILED_DAYS)
    cloudy = p["cloudy"] if "cloudy" in p else bool(p.get("checks")) and not p.get("last_clear_day")
    return min(every, CLOUDY_DAYS) if cloudy else every


def next_due(p: dict, settings: dict) -> str | None:
    if p.get("life") == "history":
        return None
    last = p.get("last_check")
    if not last:
        return datetime.now(UTC).isoformat(timespec="minutes")
    return (datetime.fromisoformat(last) + timedelta(days=_every(p, settings))).isoformat(timespec="minutes")


def _zone_of(p: dict) -> dict:
    return {"id": p["id"], "name": p["name"], "group": "Projects being built", "geometry": p["geometry"], "every": "monthly",
            "checks": {"pictures": True, "shares": True, "patches": True, "finds": False, "linz": True, "maxar": True, "radar": True, "ai": False},
            "dir": str(project_dir(p)), "usual_years": 1}


def measures(day_dir: Path, p: dict, name: str = "grid.npz") -> dict | None:
    """From a check's grid: the worked (bare or built) share, the built-looking share and, along a
    line, each section's worked share. Snow looks like bare ground, so it is left out; under a lot of
    it nothing is measured ({"worked": None, "snow": True})."""
    import numpy as np

    g = day_dir / name
    if not g.is_file():
        return None
    try:
        with np.load(g) as f:
            nd, nw, nb, scl, data = (f["nd"].astype(np.float64), f["nw"].astype(np.float64), f["nb"].astype(np.float64),
                                     f["scl"].astype(int), f["data"] > 0)
    except Exception:  # noqa: BLE001
        return None
    b = p["box"]
    size = (nd.shape[1], nd.shape[0])
    mask = zonewatch.zone_mask(p["geometry"], b, size)
    snow = (scl == 11) & data & mask
    ok = np.isin(scl, zonewatch.CLEAR) & data & mask & ~snow
    if snow.any() and int(ok.sum()) < SNOW_MOST * max(1, int(mask.sum())):
        return {"worked": None, "built": None, "snow": True}

    def share(m):
        n = int((ok & m).sum())
        if not n:
            return None, None
        land = ok & m & (nw <= 0)
        worked = land & (nd < 0.2)
        built = worked & (nb > 0.05)
        return round(float(worked.sum()) / n, 4), round(float(built.sum()) / n, 4)
    w, bt = share(np.ones_like(mask))
    out = {"worked": w, "built": bt}
    if p.get("sections"):
        secs = []
        for s in p["sections"]:
            sw, _ = share(zonewatch.zone_mask(zonewatch.box_shape(s["box"]), b, size))
            secs.append(sw)
        out["sections"] = secs
    return out


def esri_years(box: list[float], fetch=None) -> dict:
    """Bare and built hectares inside the box for each year of Esri's 10 m land cover (2017 on)."""
    import numpy as np

    from worldmodel_api import landwatch, spotting, tiles
    from worldmodel_contract.spotting import KINDS

    bare, built = KINDS.index("bare"), KINDS.index("built")
    years = landwatch._years()
    z = landwatch.ZOOM
    while z > 10 and tiles.count(tuple(box), z, z) > 16:
        z -= 1
    tb = np.zeros(len(years))
    tu = np.zeros(len(years))
    read = 0
    w, s, e, n = box
    for x, y in tiles.tiles_in(tuple(box), z):
        st = landwatch.year_stack(z, x, y, fetch)
        if st is None:
            continue
        sz = st.shape[-1]
        lons, lats = spotting._pixel_lonlat(z, x, y, sz)
        inside = (lons >= w) & (lons <= e) & (lats >= s) & (lats <= n)
        if not inside.any():
            continue
        ha = spotting._ha(z, sz, lats)
        for i in range(min(len(years), st.shape[0])):
            tb[i] += float((ha * ((st[i] == bare) & inside)).sum())
            tu[i] += float((ha * ((st[i] == built) & inside)).sum())
        read += 1
    if not read:
        return {"error": "no land cover pictures could be had"}
    return {"years": {str(yr): {"bare": round(float(b_), 1), "built": round(float(u_), 1)} for yr, b_, u_ in zip(years, tb, tu)}}


def _said_no(p: dict, stage: str, day: str) -> bool:
    return any(u.get("stage") == stage and (date.fromisoformat(day) - date.fromisoformat(u["undone"])).days < NO_DAYS
               for u in p.get("undone") or [] if u.get("undone"))


def _move(p: dict, stage: str, day: str, why: str) -> bool:
    """Moves the stage forward (never back, and not to one you said no to lately). True when it moved."""
    if spec.STAGE_IDS.index(stage) <= spec.STAGE_IDS.index(p.get("stage") or "listed"):
        return False
    if _said_no(p, stage, day):
        return False
    p["stage"] = stage
    p.setdefault("stages", []).append({"stage": stage, "day": day, "why": why})
    p["moved"] = day
    return True


def judge(p: dict, series: list[dict], esri: dict | None, day: str, list_finished: bool = False) -> list[str]:
    """Moves the stage from what the pictures and lists show. Returns the stages moved to. Each check counts
    by how far it is above the same weeks before the work began (season_base): bare ground in a dry March or a
    leafless December says nothing by itself."""
    moved = []
    clear = [{**r, "over": r["worked"] - r["base"]} for r in series if r.get("worked") is not None and r.get("base") is not None]
    yrs = (esri or {}).get("years") or {}
    ys = sorted(yrs)
    start_year = int(str(p.get("begun"))[:4]) - 1 if str(p.get("begun") or "")[:4].isdigit() else None
    e0 = yrs.get(str(start_year)) if start_year and str(start_year) in yrs else (yrs[ys[0]] if ys else None)
    e1 = yrs[ys[-1]] if ys else None
    if e0 and e1:
        area = max(1.0, (p["box"][2] - p["box"][0]) * (p["box"][3] - p["box"][1]) * 111.32 * 110.574 * 100
                   * math.cos(math.radians((p["box"][1] + p["box"][3]) / 2)))
        if (e1["bare"] + e1["built"]) - (e0["bare"] + e0["built"]) >= WORKED_UP * area and _move(p, "ground", day, "Esri's yearly land cover shows bare or built ground spreading since the start"):
            moved.append("ground")
        if e1["built"] - e0["built"] >= STRUCT_UP * area and _move(p, "structures", day, "Esri's yearly land cover shows more built-up land"):
            moved.append("structures")
    if clear:
        now = clear[-1]
        if now["over"] >= WORKED_UP and _move(p, "ground", day, f"Bare or built share {now['worked']:.0%}, against {now['base']:.0%} in the same weeks before the work"):
            moved.append("ground")
        last3 = [r["over"] for r in clear[-3:]]
        if p["stage"] in ("ground",) and len(last3) == 3 and last3[2] > last3[1] > last3[0] and _move(p, "spreading", day, "The worked ground grew at each of the last three clear checks"):
            moved.append("spreading")
        if now.get("base_built") is not None and now.get("built") is not None and now["built"] - now["base_built"] >= STRUCT_UP and \
                spec.STAGE_IDS.index(p["stage"]) >= spec.STAGE_IDS.index("ground") and _move(p, "structures", day, "Built-looking share up on the same weeks before the work"):
            moved.append("structures")
        if spec.STAGE_IDS.index(p["stage"]) >= spec.STAGE_IDS.index("ground") and len(clear) >= 4:
            last4 = [r["over"] for r in clear[-4:]]
            if max(last4) - min(last4) < SETTLE and _move(p, "settling", day, "The ground has stopped changing over the last clear checks"):
                moved.append("settling")
        p["settled_run"] = (p.get("settled_run", 0) + 1) if len(clear) >= 2 and abs(clear[-1]["over"] - clear[-2]["over"]) < SETTLE else 0
    if list_finished and _move(p, "working", day, "A list says it is now running or open"):
        moved.append("working")
    elif p["stage"] == "settling" and p.get("settled_run", 0) >= spec.SETTLED_CHECKS and _move(p, "working", day, "Settled for months: looks finished"):
        moved.append("working")
    return moved


def life_after(p: dict, settings: dict, day: str, now: datetime) -> str | None:
    """Moves the project's life on. Returns what happened, if anything."""
    if p.get("life") == "building":
        if p.get("stage") == "working":
            p["life"] = "review"
            p["review_left"] = int(settings.get("projects_review_checks", 6) or 6)
            p["looks_done"] = day
            return "review"
        last_move = p.get("moved") or p["added"][:10]
        if p.get("checks", 0) >= 6 and (now.date() - date.fromisoformat(last_move[:10])).days > spec.STALL_MONTHS * 30:
            p.update(life="history", end="stalled", ended=day)
            return "stalled"
    elif p.get("life") == "review" and not p.get("cloudy"):
        p["review_left"] = max(0, int(p.get("review_left", 1)) - 1)
        if p["review_left"] <= 0:
            p.update(life="history", end="finished", ended=day)
            p["end_note"] = end_note(p)
            return "finished"
    return None


def end_note(p: dict) -> str:
    st = p.get("stages") or []
    first = next((s["day"] for s in st if s["stage"] == "ground"), None)
    last = next((s["day"] for s in reversed(st) if s["stage"] in ("working", "settling")), None)
    bits = [f"Watched from {p['added'][:10]} to {p.get('ended') or date.today().isoformat()} ({p.get('checks', 0)} checks)."]
    if first and last:
        months = max(1, round((date.fromisoformat(last) - date.fromisoformat(first)).days / 30))
        bits.append(f"Ground broken by {first}; looked finished by {last} (about {months} months).")
    s = p.get("series_last") or {}
    if s.get("worked") is not None:
        bits.append(f"Bare or built share at the end: {s['worked']:.0%}.")
    if p.get("expected"):
        bits.append(f"The lists expected it in {p['expected']}.")
    return " ".join(bits)


# ----------------------------------------------------------------------------- start and end pictures
def _sharp_before(p: dict, before: str) -> dict | None:
    """The sharpest picture dated before `before` (YYYY-MM-DD), as Then and now names it."""
    lon, lat = p["lon"], p["lat"]
    cands: list[dict] = []
    try:
        from worldmodel_api import thennow

        for s in thennow.surveys_at(lon, lat):
            y = s.get("year_to") or s.get("year_from")
            if y and f"{y}-12-31" < before and s.get("kind") != "satellite":
                cands.append({"src": f"linz:{s['layer']}", "date": str(y), "label": f"LINZ aerial {y} ({s['title']})", "metres": s.get("gsd"), "rank": 0})
    except Exception:  # noqa: BLE001
        pass
    try:
        from worldmodel_api import aerials

        for a in aerials.available(lon, lat):
            if not a.get("now") and f"{a['year']}-12-31" < before:
                cands.append({"src": a["id"], "date": str(a["year"]), "label": f"{a['country']} aerial {a['label']} ({a['who']})", "metres": a.get("metres"), "rank": 1})
    except Exception:  # noqa: BLE001
        pass
    try:
        from worldmodel_api import thennow

        for w in thennow.wayback_changes(lon, lat, most=30):
            if w["date"] < before:
                cands.append({"src": f"wayback:{w['date']}", "release": w["release"], "date": w["date"], "label": f"Esri version of {w['date']} (looking only)", "rank": 2})
                break  # the newest before the start is enough
    except Exception:  # noqa: BLE001
        pass
    if not cands:
        return None
    return max(cands, key=lambda c: (c["date"][:4], -c["rank"]))


def _sharp_after(p: dict, after: str) -> dict | None:
    """The sharpest picture dated on or after `after`: national aerials, Maxar, Esri's newest version."""
    lon, lat = p["lon"], p["lat"]
    cands: list[dict] = []
    try:
        from worldmodel_api import thennow

        for s in thennow.surveys_at(lon, lat):
            y = s.get("year_from") or s.get("year_to")
            if y and str(y) >= after[:4] and s.get("kind") != "satellite":
                cands.append({"src": f"linz:{s['layer']}", "date": str(s.get("year_to") or y), "label": f"LINZ aerial {y} ({s['title']})", "metres": s.get("gsd"), "rank": 0})
    except Exception:  # noqa: BLE001
        pass
    try:
        from worldmodel_api import aerials

        for a in aerials.available(lon, lat):
            if not a.get("now") and str(a["year"]) >= after[:4]:
                cands.append({"src": a["id"], "date": str(a["year"]), "label": f"{a['country']} aerial {a['label']} ({a['who']})", "metres": a.get("metres"), "rank": 1})
    except Exception:  # noqa: BLE001
        pass
    try:
        from worldmodel_api import maxar

        b = p["box"]
        for m in maxar.in_box(b[0], b[1], b[2], b[3]):
            if m["when"] >= after and not m.get("radar"):
                cands.append({"src": m["id"], "date": m["when"], "label": f"{m.get('who') or 'Maxar'} {m['sat']} {m['when']}", "metres": m.get("metres"), "rank": 0})
    except Exception:  # noqa: BLE001
        pass
    try:
        from worldmodel_api import thennow

        ws = thennow.wayback_changes(lon, lat, most=1)
        if ws and ws[0]["date"] >= after:
            cands.append({"src": f"wayback:{ws[0]['date']}", "release": ws[0]["release"], "date": ws[0]["date"], "label": f"Esri version of {ws[0]['date']} (looking only)", "rank": 2})
    except Exception:  # noqa: BLE001
        pass
    if not cands:
        return None
    return max(cands, key=lambda c: (c["date"], -c["rank"]))


def _s2_picture_of_year(p: dict, year: int, dest: Path, get=None, post=None) -> str | None:
    """A clear Sentinel-2 picture of the box from the given year's clearest months, saved as dest. Its day."""
    b = p["box"]
    year = max(2017, year)
    summer = (f"{year}-11-01", f"{year + 1}-03-31") if p["lat"] < 0 else (f"{year}-05-01", f"{year}-09-30")
    try:
        cands = zonewatch.search("sentinel-2-l2a", b, date.fromisoformat(summer[0]), date.fromisoformat(summer[1]),
                                 post or zonewatch._http_post, max_cloud=30, limit=20)
        sc, _, clear, _ = zonewatch.pick_scene(cands, b, lambda sz: zonewatch.zone_mask(p["geometry"], b, sz), get or zonewatch._http_get, tries=3)
        if not sc or clear < zonewatch.NEED_CLEAR:
            return None
        size, _ = zonewatch.picture_size(b, zonewatch.FULL_KM_DEFAULT)
        zonewatch.picture(sc["id"], b, size, zonewatch.TRUE_COLOUR, get or zonewatch._http_get).save(dest, "JPEG", quality=85)
        try:  # its measures too, so the stage is judged against before the work and not the first check
            import numpy as np

            g = zonewatch.read_grid(sc["id"], b, zonewatch.grid_size(b, zonewatch.GRID), zonewatch._offset(sc.get("baseline")), get or zonewatch._http_get)
            np.savez_compressed(dest.parent / "start-grid.npz", nd=g[0].astype(np.float16), nw=g[1].astype(np.float16),
                                nb=g[2].astype(np.float16), scl=g[3].astype(np.uint8), data=(g[4] > 0).astype(np.uint8) * 255)
        except Exception as exc:  # noqa: BLE001
            log.info("projects: start grid of %s: %s", p["name"], exc)
        return sc["day"]
    except Exception as exc:  # noqa: BLE001 - tried again at the next check
        log.info("projects: start picture of %s: %s", p["name"], exc)
        return None


def _before_year(p: dict, now: datetime) -> int:
    """The year before the work began, else two years before the project was added."""
    begun = str(p.get("begun") or "")[:4]
    return max(2017, int(begun) - 1 if begun.isdigit() else int(str(p.get("added") or now.year)[:4]) - 2)


def season_base(p: dict, picture_day: str, now: datetime, get=None, post=None) -> dict | None:
    """The box's measures in the same weeks of the year before the work began: {worked, built, day}. Asked for
    once a calendar month and kept with the project; None when that year had no clear picture then."""
    kept = p.setdefault("season_base", {})
    month = picture_day[5:7]
    if month in kept:
        return kept[month] or None
    y, d0 = _before_year(p, now), date.fromisoformat(picture_day)
    mid = date(y, d0.month, min(d0.day, 28))
    b, d = p["box"], project_dir(p)
    get, post = get or zonewatch._http_get, post or zonewatch._http_post
    cands = zonewatch.search("sentinel-2-l2a", b, mid - timedelta(days=SEASON_DAYS), mid + timedelta(days=SEASON_DAYS), post, max_cloud=60, limit=20)
    sc, _, clear, _ = zonewatch.pick_scene(cands, b, lambda sz: zonewatch.zone_mask(p["geometry"], b, sz), get, tries=3)
    m = None
    if sc and clear >= zonewatch.NEED_CLEAR:
        import numpy as np

        g = zonewatch.read_grid(sc["id"], b, zonewatch.grid_size(b, zonewatch.GRID), zonewatch._offset(sc.get("baseline")), get)
        name = f"base-{month}.npz"
        np.savez_compressed(d / name, nd=g[0].astype(np.float16), nw=g[1].astype(np.float16), nb=g[2].astype(np.float16),
                            scl=g[3].astype(np.uint8), data=(g[4] > 0).astype(np.uint8) * 255)
        m = measures(d, p, name)
    kept[month] = {**m, "day": sc["day"]} if m and m.get("worked") is not None else {}
    return kept[month] or None


def _with_base(p: dict, row: dict, now: datetime, get=None, post=None) -> dict:
    """A check's row with the same weeks before the work beside it, when they can be had."""
    if row.get("worked") is None:
        return row
    try:
        base = season_base(p, row.get("picture_day") or row["day"], now, get, post)
    except Exception as exc:  # noqa: BLE001 - asked again at the next check
        log.info("projects: the same weeks before the work, %s: %s", p["name"], exc)
        return row
    return {**row, "base": base["worked"], "base_built": base.get("built"), "base_day": base["day"]} if base else row


def rejudge(p: dict, now: datetime, get=None, post=None) -> list[str]:
    """Works a project's stage out again from its kept checks, after the way of judging changed. Stages you said
    yes to stay. Returns the stages it had and no longer has."""
    d = project_dir(p)
    series = []
    for row in _read_json(d / "series.json", []):
        if not row.get("cloudy"):
            m = measures(d / row["day"], p)
            if m:
                row = {**{k: v for k, v in row.items() if k not in ("worked", "built", "sections", "snow")}, **m}
                row = _with_base(p, row, now, get, post)
        series.append(row)
    local.save_json(d / "series.json", series, indent=1)
    had = [s["stage"] for s in p.get("stages") or []]
    yes = max((spec.STAGE_IDS.index(a["stage"]) for a in p.get("answers") or [] if a.get("said") == "yes" and a.get("stage") in spec.STAGE_IDS), default=0)
    p["stages"] = [s for s in p.get("stages") or [] if spec.STAGE_IDS.index(s["stage"]) <= yes]
    p["stage"] = p["stages"][-1]["stage"] if p["stages"] else "listed"
    p.pop("moved", None)
    p.pop("settled_run", None)
    if len(p["stages"]) > 1:
        p["moved"] = p["stages"][-1]["day"]
    p.pop("question", None)
    judge(p, series, _read_json(d / "esri.json", None), now.date().isoformat(), p.get("list_status") == "finished")
    clear = [r for r in series if r.get("worked") is not None]
    if clear:
        p["series_last"] = clear[-1]
    else:
        p.pop("series_last", None)
    if p["stage"] != "listed":
        p["question"] = question(p)
    p["judged"] = JUDGED
    return [s for s in had if s not in {x["stage"] for x in p["stages"]}]


def start_pictures(p: dict, now: datetime, get=None, post=None) -> None:
    """The start: a Sentinel-2 picture from before work began (the year before it began, else the
    year before it was added) and the sharpest picture from before then."""
    d = project_dir(p)
    year = _before_year(p, now)
    if not (d / "start.jpg").is_file() and not p.get("start_s2_tried"):
        day = _s2_picture_of_year(p, year, d / "start.jpg", get, post)
        p["start_s2"] = day
        p["start_s2_tried"] = now.date().isoformat()
        m = measures(d, p, "start-grid.npz") if day else None
        if m and m.get("worked") is not None:
            p["start_measure"] = {**m, "day": day}
    if not p.get("start_pic"):
        got = _sharp_before(p, f"{year + 1}-01-01")
        if got:
            p["start_pic"] = got


def end_pictures(p: dict, now: datetime) -> None:
    """The end: the latest clear check's picture as end.jpg, and the sharpest picture from after it
    looked finished, looked for until END_SEARCH_MONTHS after."""
    d = project_dir(p)
    last = p.get("last_clear_day")
    if last and (d / last / "after.jpg").is_file() and p.get("end_s2") != last:
        shutil.copyfile(d / last / "after.jpg", d / "end.jpg")
        p["end_s2"] = last
    since = p.get("looks_done") or p.get("ended")
    if not since:
        return
    if (now.date() - date.fromisoformat(since)).days > spec.END_SEARCH_MONTHS * 30:
        return
    got = _sharp_after(p, since)
    if got and (not p.get("end_pic") or got["date"] > p["end_pic"].get("date", "")):
        p["end_pic"] = got
        log_event("end picture", p, got["label"], now)


def check_project(p: dict, settings: dict, now: datetime | None = None, get=None, post=None) -> dict:
    """One check of one project: pictures and shares (as a zone's), the stage and life moved on."""
    now = now or datetime.now(UTC)
    day = now.date().isoformat()
    z = _zone_of(p)
    c = zonewatch.check_zone(z, get=get, post=post, now=now, settings={**settings, "zones_full_km": zonewatch.FULL_KM_DEFAULT})
    p["checks"] = p.get("checks", 0) + 1
    p["last_check"] = now.isoformat(timespec="seconds")
    m = None if c.get("cloudy") else measures(project_dir(p) / day, p)
    row = {"day": day, "picture_day": (c.get("picture") or {}).get("day"), "cloudy": bool(c.get("cloudy"))}
    p["cloudy"] = bool(c.get("cloudy"))
    if p["checks"] == 1:
        p["judged"] = JUDGED
    if m:
        row.update(m)
        if not m.get("snow"):
            p["last_clear_day"] = day
        row = _with_base(p, row, now, get, post)
        if row.get("worked") is not None:
            p["series_last"] = row
    if c.get("radar", {}).get("day"):
        row["radar"] = True
    series_p = project_dir(p) / "series.json"
    series = _read_json(series_p, [])
    series = [r for r in series if r.get("day") != day] + [row]
    local.save_json(series_p, series, indent=1)
    esri_p = project_dir(p) / "esri.json"
    esri = _read_json(esri_p, None)
    if esri is None or (esri.get("read", "")[:4] < str(now.year) and now.month >= 3):  # Esri's new year comes out early in the year
        try:
            esri = {**esri_years(p["box"]), "read": day}
            local.save_json(esri_p, esri, indent=1)
        except Exception as exc:  # noqa: BLE001
            esri = esri or {"error": str(exc)[:200]}
    start_pictures(p, now, get, post)
    list_finished = p.get("list_status") == "finished"
    moved = judge(p, series, esri, day, list_finished)
    if p.get("life") in ("review",) or p.get("stage") in ("settling", "working"):
        end_pictures(p, now)
    life = life_after(p, settings, day, now)
    for s in moved:
        log_event("stage", p, dict((k, v) for k, v, _ in spec.STAGES)[s], now)
    if life:
        log_event("life", p, {"review": "in review", "finished": "finished: kept as history", "stalled": "stalled: kept as history"}[life], now)
    log_event("cloudy" if c.get("cloudy") else "checked", p, c.get("summary") or "", now)
    if moved:
        p["question"] = question(p)
    return c


def question(p: dict) -> dict:
    """The one thing to look at and answer, for the latest stage move."""
    s = p.get("stage")
    q = {"ground": "Is there cleared ground in the newest picture that is not in the start picture?",
         "spreading": "Has the cleared ground grown since the last picture?",
         "structures": "Can you see roofs, concrete or new roads in the newest picture?",
         "settling": "Does the site look about the same as last month?",
         "working": "Does it look finished (built, roofed, surfaced, lit)?"}.get(s or "", "Does the newest picture show building work?")
    return {"stage": s, "ask": q, "day": (p.get("stages") or [{}])[-1].get("day")}


def answer(pid: str, said: str, now: datetime | None = None) -> dict:
    """Your answer to the project's question: yes keeps the stage; no puts it back one; can't tell keeps it."""
    if said not in ("yes", "no", "unsure"):
        raise ValueError("answer yes, no or unsure")
    now = now or datetime.now(UTC)
    with _lock:
        d = registry()
        p = d["projects"].get(pid)
        if not p:
            raise KeyError(pid)
        q = p.get("question") or question(p)
        p.setdefault("answers", []).append({"day": now.date().isoformat(), "stage": q.get("stage"), "said": said})
        if said == "no" and len(p.get("stages") or []) > 1 and p["stages"][-1]["stage"] == q.get("stage"):
            gone = p["stages"].pop()
            p["stage"] = p["stages"][-1]["stage"]
            p.setdefault("undone", []).append({**gone, "undone": now.date().isoformat()})
            if p.get("life") == "review" and gone["stage"] == "working":
                p["life"] = "building"
                p.pop("review_left", None)
        p.pop("question", None)
        _save(d)
    log_event("answer", p, f"{q.get('ask')} {said}", now)
    return p


def action(pid: str, what: str, now: datetime | None = None) -> dict | None:
    """stop (keep as history now), again (watch again), remove (stop and never add it again; its
    pictures stay in its folder), check (check at the next look)."""
    now = now or datetime.now(UTC)
    with _lock:
        d = registry()
        p = d["projects"].get(pid)
        if not p:
            raise KeyError(pid)
        if what == "stop":
            p.update(life="history", end="stopped", ended=now.date().isoformat())
        elif what == "again":
            p.update(life="building", again=True)  # your word: not put away again as at sea or part of another
            for k in ("end", "ended", "review_left", "end_note"):
                p.pop(k, None)
        elif what == "check":
            p.pop("last_check", None)
        elif what == "remove":
            d["removed"].append(p["src"])
            del d["projects"][pid]
        else:
            raise ValueError("action must be stop, again, check or remove")
        _save(d)
    log_event(what, p, "", now)
    return None if what == "remove" else p


# ============================================================================= the background look
def disk_full() -> bool:
    try:
        u = shutil.disk_usage(root())
        return u.used / u.total >= DISK_STOP
    except OSError:
        return False


def run_once(q: Rows, settings: dict, now: datetime | None = None, check=None) -> dict:
    """One look: add what the growth plan allows, then check up to PER_RUN_CHECKS due projects
    (waiting while My zones is checking or the drive is nearly full)."""
    now = now or datetime.now(UTC)
    done = {"added": 0, "checked": 0, "failed": 0, "waited": None}
    if not settings.get("projects_on", True):
        return done
    try:
        done["added"] = len(add_some(q, settings, now))
    except Exception as exc:  # noqa: BLE001 - tried again next look
        log.warning("projects: adding: %s", exc)
    if zonewatch._BUSY.locked():
        done["waited"] = "My zones are being checked"
    elif disk_full():
        done["waited"] = "the drive is nearly full"
    if done["waited"]:
        d = registry()
        if any(due(p, settings, now) for p in d["projects"].values()):
            log_event("waited", None, done["waited"], now)
        return done
    _rejudge_some(now)
    d = registry()
    todo = sorted((p for p in d["projects"].values() if due(p, settings, now)), key=lambda p: p.get("last_check") or "")
    for p in todo[:PER_RUN_CHECKS]:
        _STATE["working"] = p["name"]
        try:
            (check or check_project)(p, settings, now)
            done["checked"] += 1
        except Exception as exc:  # noqa: BLE001 - noted; tried again at the next due time
            p["last_check"] = now.isoformat(timespec="seconds")
            p["error"] = str(exc)[:300]
            done["failed"] += 1
            log_event("failed", p, str(exc), now)
        else:
            p.pop("error", None)
        finally:
            _STATE["working"] = None
        with _lock:
            d2 = registry()
            if p["id"] in d2["projects"]:  # removed meanwhile: left out
                d2["projects"][p["id"]] = p
                _save(d2)
    # finished projects: their end picture still looked for in the catalogues (no picture downloads)
    for p in d["projects"].values():
        if p.get("life") == "history" and p.get("end") == "finished" and (p.get("end_search") or "") < now.date().isoformat()[:7]:
            try:
                end_pictures(p, now)
            except Exception:  # noqa: BLE001
                pass
            p["end_search"] = now.date().isoformat()[:7]
            with _lock:
                d2 = registry()
                if p["id"] in d2["projects"]:
                    d2["projects"][p["id"]] = p
                    _save(d2)
            break  # one a look
    if done["checked"]:
        try:
            from worldmodel_api import worthwatch

            worthwatch.forget()
        except Exception:  # noqa: BLE001
            pass
    return done


def _rejudge_some(now: datetime) -> None:
    """Projects judged under older rules, a few a look, before anything new is checked."""
    old = [p for p in registry()["projects"].values() if p.get("checks") and p.get("life") == "building" and p.get("judged", 1) < JUDGED]
    for p in old[:REJUDGE_PER_RUN]:
        _STATE["working"] = p["name"]
        try:
            was = p.get("stage")
            rejudge(p, now)
            if p.get("stage") != was:
                words = dict((a, b) for a, b, _ in spec.STAGES)
                log_event("judged again", p, f"{words[was or 'listed']} to {words[p['stage']]}, against the same season before the work", now)
        except Exception as exc:  # noqa: BLE001 - tried again at the next look
            log.warning("projects: judging %s again: %s", p["name"], exc)
            continue
        finally:
            _STATE["working"] = None
        with _lock:
            d = registry()
            if p["id"] in d["projects"]:
                d["projects"][p["id"]] = p
                _save(d)


def start(settings: Callable[[], dict], q: Rows, first_wait: float = 420, every: float = 900) -> None:
    """Looks every 15 minutes while the app runs."""
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "projects being built", "night")  # waits for a quiet moment in quiet hours (quiet.py)
            s = settings()
            if s.get("projects_on", True) and _BUSY.acquire(blocking=False):
                try:
                    run_once(q, s)
                except Exception as exc:  # noqa: BLE001
                    log.warning("projects: %s", exc)
                finally:
                    _BUSY.release()
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="projectwatch").start()


ADD_NOW_MOST = 50


def add_now(q: Rows, settings: dict, n: int = 10, now: datetime | None = None, check: bool = True) -> dict:
    """The 'Add projects now' button: the next n in the queue are added straight away, outside the slow
    start and the monthly rate (marked as added by you, so the plan's own adds go on as before), and
    their first checks start at once in the background, without waiting for the quiet hours."""
    now = now or datetime.now(UTC)
    n = max(1, min(int(n or 10), ADD_NOW_MOST))
    with _lock:
        d = registry()
        d.setdefault("started", now.isoformat(timespec="seconds"))
        have = {p["src"] for p in d["projects"].values()}
        near = [(p["kind"], p["lon"], p["lat"]) for p in d["projects"].values()]
        order = pick_order(candidates(q), settings, have, set(d["removed"]), near, _live(d))
        got = []
        for c in order[:n]:
            p = _new_record(c, "you", now)
            d["projects"][p["id"]] = p
            got.append(p)
        d["last_add"] = now.isoformat(timespec="seconds")
        d["waiting"] = max(0, len(order) - len(got))
        _save(d)
    for p in got:
        log_event("added", p, "added now with the button", now)
    started = bool(got) and check and check_these([p["id"] for p in got])
    return {"added": [{"id": p["id"], "name": p["name"], "kind": p["kind"], "country": p.get("country")} for p in got],
            "waiting": d["waiting"], "checking": started,
            "note": None if got else ("Nothing is waiting: the lists have no more projects that pass your size rules and kinds. "
                                      "Run refresh.bat to read the lists again.")}


def check_these(ids: list[str]) -> bool:
    """First checks of the given projects, one after another in the background, now (not in the
    quiet hours). False when a round is already running (they are then checked in the next one)."""
    if _BUSY.locked():
        return False

    def go():
        with _BUSY:
            s = local.load_settings()
            for pid in ids:
                with _lock:
                    p = registry()["projects"].get(pid)
                if not p:
                    continue
                if disk_full():
                    log_event("waited", None, "the drive is nearly full")
                    return
                _STATE["working"] = p["name"]
                try:
                    check_project(p, s)
                    p.pop("error", None)
                except Exception as exc:  # noqa: BLE001 - noted; tried again at the next due time
                    p["error"] = str(exc)[:300]
                    p["last_check"] = datetime.now(UTC).isoformat(timespec="seconds")
                    log_event("failed", p, str(exc))
                finally:
                    _STATE["working"] = None
                with _lock:
                    d = registry()
                    if pid in d["projects"]:
                        d["projects"][pid] = p
                        _save(d)
    threading.Thread(target=go, daemon=True, name="projectwatch-add-now").start()
    return True


def check_now(pid: str, q: Rows) -> bool:
    if _BUSY.locked():
        return False

    def go():
        with _BUSY:
            s = local.load_settings()
            with _lock:
                d = registry()
                p = d["projects"].get(pid)
            if not p:
                return
            try:
                check_project(p, s)
            except Exception as exc:  # noqa: BLE001
                p["error"] = str(exc)[:300]
                p["last_check"] = datetime.now(UTC).isoformat(timespec="seconds")
                log_event("failed", p, str(exc))
            with _lock:
                d = registry()
                if pid in d["projects"]:
                    d["projects"][pid] = p
                    _save(d)
    threading.Thread(target=go, daemon=True, name="projectwatch-now").start()
    return True


# ============================================================================= what the app shows
LIST_KEYS = ("id", "name", "kind", "size", "unit", "country", "lon", "lat", "sources", "added", "by", "life", "stage", "moved", "checks",
             "last_check", "begun", "expected", "end", "ended", "url", "error")


def overview(settings: dict | None = None, q: Rows | None = None) -> dict:
    s = settings if settings is not None else local.load_settings()
    d = registry()
    rows = []
    for p in d["projects"].values():
        r = {k: p.get(k) for k in LIST_KEYS if p.get(k) not in (None, "", [])}
        r["next"] = next_due(p, s)
        r["start_sharp"] = bool(p.get("start_pic"))
        r["end_sharp"] = bool(p.get("end_pic"))
        r["question"] = bool(p.get("question"))
        if p.get("series_last"):
            r["worked"] = p["series_last"].get("worked")
        rows.append(r)
    rows.sort(key=lambda r: r.get("added") or "", reverse=True)
    out = {"projects": rows, "working": _STATE["working"], "folder": str(root()), "started": d.get("started"),
           "waiting": d.get("waiting"), "kinds": {k: {x: v[x] for x in ("label", "one", "unit", "colour")} for k, v in spec.KINDS.items()},
           "stages": [{"id": a, "label": b, "what": c} for a, b, c in spec.STAGES], "lives": spec.LIVES, "ends": spec.ENDS,
           "attribution": zonewatch.ATTRIBUTION}
    return out


def detail(pid: str) -> dict:
    d = registry()
    p = d["projects"].get(pid)
    if not p:
        raise KeyError(pid)
    pd = project_dir(p)
    out = {**p, "series": _read_json(pd / "series.json", []), "esri": _read_json(pd / "esri.json", None),
           "files": {k: f"{k}.jpg" for k in ("start", "end") if (pd / f"{k}.jpg").is_file()},
           "checks_kept": zonewatch.checks(_zone_of(p))[:36], "folder": str(pd), "next": next_due(p, local.load_settings())}
    if not out.get("question") and p.get("stage") not in ("listed",) and p.get("life") != "history":
        out["question"] = question(p)
    return out


def file_of(pid: str, day: str | None, name: str) -> Path:
    d = registry()
    p = d["projects"].get(pid)
    if not p:
        raise KeyError(pid)
    if day:
        return zonewatch.check_file(_zone_of(p), day, name)
    if name not in ("start.jpg", "end.jpg"):
        raise KeyError(name)
    f = project_dir(p) / name
    if not f.is_file():
        raise KeyError(name)
    return f


def growth(now: datetime | None = None) -> dict:
    """Watched projects by month (added, finished), and life counts now."""
    now = now or datetime.now(UTC)
    d = registry()
    months: dict[str, dict] = {}
    for p in d["projects"].values():
        m = p["added"][:7]
        months.setdefault(m, {"month": m, "added": 0, "finished": 0})["added"] += 1
        if p.get("ended"):
            e = p["ended"][:7]
            months.setdefault(e, {"month": e, "added": 0, "finished": 0})["finished"] += 1
    if months:  # every month from the first, so quiet months show as gaps
        y, m = map(int, min(months)[:7].split("-"))
        last = max(max(months), now.date().isoformat()[:7])
        while f"{y:04d}-{m:02d}" <= last:
            months.setdefault(f"{y:04d}-{m:02d}", {"month": f"{y:04d}-{m:02d}", "added": 0, "finished": 0})
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    rows = sorted(months.values(), key=lambda r: r["month"])
    total = 0
    for r in rows:
        total += r["added"]
        r["total"] = total
    lives = {k: 0 for k in spec.LIVES}
    for p in d["projects"].values():
        lives[p.get("life", "building")] = lives.get(p.get("life", "building"), 0) + 1
    last = sorted(d["projects"].values(), key=lambda p: p["added"], reverse=True)[:50]
    return {"months": rows, "lives": lives, "bytes": kept_bytes(), "removed": len(d["removed"]),
            "last_added": [{k: p.get(k) for k in ("id", "name", "kind", "country", "added", "by", "size", "unit")} for p in last]}


def collection_log(settings: dict | None = None, now: datetime | None = None, days: int = 30) -> dict:
    """The last 30 days: checks a day (clear, cloudy, failed), adds a day, the last and next things
    done, and what is waiting."""
    now = now or datetime.now(UTC)
    s = settings if settings is not None else local.load_settings()
    rows = read_log(days, now)
    by_day: dict[str, dict] = {}
    for i in range(days):
        dd = (now.date() - timedelta(days=days - 1 - i)).isoformat()
        by_day[dd] = {"day": dd, "clear": 0, "cloudy": 0, "failed": 0, "added": 0}
    for r in rows:
        dd = r["t"][:10]
        if dd not in by_day:
            continue
        k = {"checked": "clear", "cloudy": "cloudy", "failed": "failed", "added": "added"}.get(r["what"])
        if k:
            by_day[dd][k] += 1
    d = registry()
    due_now = [p for p in d["projects"].values() if due(p, s, now)]
    nexts = sorted(n for n in (next_due(p, s) for p in d["projects"].values()) if n)
    auto = sum(1 for p in d["projects"].values() if p.get("by") == "auto")
    ramp_end = None
    if d.get("started"):
        ramp_end = (datetime.fromisoformat(d["started"]) + timedelta(days=7 * (spec.RAMP_WEEKS + 1))).date().isoformat()
    return {"days": list(by_day.values()), "recent": rows[-60:][::-1], "due_now": len(due_now), "next": nexts[0] if nexts else None,
            "working": _STATE["working"], "started": d.get("started"), "ramp_end": ramp_end,
            "may_add_now": allowed(s, d.get("started"), auto, now) if d.get("started") else spec.RAMP_FIRST,
            "next_add": next_add(s, d.get("started"), auto, now),
            "waiting_to_add": d.get("waiting"), "paused": bool(s.get("projects_paused")), "on": bool(s.get("projects_on", True)),
            "round": quiet.round_words(s, "projects being built"),
            "disk_full": disk_full(), "bytes": kept_bytes(), "warn_gb": s.get("projects_warn_gb", 10)}


def geojson(settings: dict | None = None) -> dict:
    """Every watched project as a dot (map layer 'Projects being built'), coloured by stage."""
    d = registry()
    feats = []
    for p in d["projects"].values():
        props = {k: p.get(k) for k in ("id", "name", "kind", "size", "unit", "country", "life", "stage", "end", "added") if p.get(k) not in (None, "")}
        props["stage_n"] = spec.STAGE_IDS.index(p.get("stage") or "listed")
        props["colour"] = spec.KINDS[p["kind"]]["colour"]
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [p["lon"], p["lat"]]}, "properties": props})
    return {"type": "FeatureCollection", "features": feats}


def finds() -> list[dict]:
    """Projects whose stage moved at their latest check, for Worth a look."""
    out = []
    for p in registry()["projects"].values():
        st = p.get("stages") or []
        if len(st) < 2 or not p.get("moved") or p.get("last_check", "")[:10] != p["moved"]:
            continue
        s = st[-1]
        label = dict((a, b) for a, b, _ in spec.STAGES)[s["stage"]]
        out.append({"id": f"project:{p['id']}:{s['stage']}", "watch": "project", "group": "Projects",
                    "title": f"{p['name']}: {label}", "confidence": "high" if s["stage"] == "working" and p.get("list_status") == "finished" else "medium",
                    "why": s["why"], "lon": p["lon"], "lat": p["lat"], "size": p.get("size"), "country": p.get("country"),
                    "open": f"/spotting?tab=projects&project={p['id']}", "open_label": "Project",
                    "mark_kind": "project", "mark_id": f"{p['id']}:{s['stage']}", "when": s["day"], "when_kind": "picture"})
    return out
