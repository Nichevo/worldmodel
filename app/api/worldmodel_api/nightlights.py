"""Night lights from space: NASA Black Marble (VIIRS day/night band), brighter or darker than usual.

Two watches, both reading NASA's Black Marble tiles from LAADS DAAC (Collection 2, 10 x 10 degree
tiles of 2400 x 2400 squares about 500 m across, HDF5) with the free EARTHDATA_TOKEN:

* places, monthly (VNP46A3, moonlight and snow removed): the mean light in New Zealand's main
  cities and the places you watch, this month against the same month a year before. Lights track
  people and work: a town growing, a plant or mine opening or shutting, a region in trouble.
* events, nightly (VNP46A2): the light in a disaster's area for the 7 nights before against the
  nights since. A big drop is power out, or people gone; clouds hide nights, so only clear nights
  (NASA's quality flag 0 or 1) count.

Each tile is read once for every box inside it and thrown away; only the sums are kept
(spotting/night_lights.json in the user folder). Reading starts only with a token.
"""

from __future__ import annotations

import json
import logging
import math
import os
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from worldmodel_api import quiet
from worldmodel_contract import local

log = logging.getLogger(__name__)

LAADS = "https://ladsweb.modaps.eosdis.nasa.gov"
DETAILS = LAADS + "/api/v2/content/details"
COLLECTION = "5200"
GRID = "HDFEOS/GRIDS/VIIRS_Grid_DNB_2d/Data Fields"
VAR = {"VNP46A3": "NearNadir_Composite_Snow_Free", "VNP46A2": "DNB_BRDF-Corrected_NTL"}
QUALITY = {"VNP46A3": "NearNadir_Composite_Snow_Free_Quality", "VNP46A2": "Mandatory_Quality_Flag"}
FILL = 65535
SIZE = 2400          # squares per tile side
LIT = 5.0            # nW/cm2/sr: a square brighter than this counts as lit
MIN_SQUARES = 30     # fewer clear squares than this: no reading
CHANGE = 0.2         # a fifth brighter or darker than a year before is a find
OUT_DROP = 0.3       # an event's area a third darker than before is a find
EVENT_NIGHTS = 7
ATTRIBUTION = "Night lights: NASA Black Marble (VIIRS, VNP46A2 and VNP46A3), from LAADS DAAC"
NZ_PLACES: dict[str, list[float]] = {
    "Auckland": [174.6, -37.05, 175.0, -36.75], "Hamilton": [175.2, -37.84, 175.36, -37.71], "Tauranga": [176.05, -37.76, 176.35, -37.6],
    "Wellington": [174.7, -41.35, 175.0, -41.1], "Christchurch": [172.5, -43.62, 172.78, -43.42], "Dunedin": [170.42, -45.92, 170.56, -45.84],
}
GetJson = Callable[[str, dict], dict]
Download = Callable[[str, Path], None]


def token() -> str:
    return (os.environ.get("EARTHDATA_TOKEN") or "").strip()


def _file() -> Path:
    d = local.user_dir() / "spotting"
    d.mkdir(parents=True, exist_ok=True)
    return d / "night_lights.json"


def kept() -> dict:
    """{"months": {"YYYY-MM": {place: reading}}, "events": {event id: {...}}}"""
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("months", {})
    d.setdefault("events", {})
    return d


def _save(d: dict) -> None:
    p = _file()  # whole or not at all: a reader meeting a half-written file took it as empty, and the next save kept that
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


# ----------------------------------------------------------------------------- tiles
def tiles_for(box: list[float]) -> list[str]:
    """The Black Marble tiles (h00v00 at 180W 90N, 10 degrees each) a box touches."""
    w, s, e, n = box
    hs = range(max(0, math.floor((w + 180) / 10)), min(35, math.floor((min(e, 179.999) + 180) / 10)) + 1)
    vs = range(max(0, math.floor((90 - n) / 10)), min(17, math.floor((90 - max(s, -89.999)) / 10)) + 1)
    return [f"h{h:02d}v{v:02d}" for h in hs for v in vs]


def window(tile: str, box: list[float]) -> tuple[int, int, int, int] | None:
    """(row0, row1, col0, col1) of the box inside a tile, or None when it misses."""
    h, v = int(tile[1:3]), int(tile[4:6])
    west, north = h * 10 - 180, 90 - v * 10
    at = lambda x: round(x / 10 * SIZE, 6)  # noqa: E731 - rounded so 1104.0000001 stays 1104
    c0 = max(0, math.floor(at(box[0] - west)))
    c1 = min(SIZE, math.ceil(at(box[2] - west)))
    r0 = max(0, math.floor(at(north - box[3])))
    r1 = min(SIZE, math.ceil(at(north - box[1])))
    return (r0, r1, c0, c1) if r0 < r1 and c0 < c1 else None


def sums(data, quality, win: tuple[int, int, int, int], product: str, scale: float = 1.0, offset: float = 0.0) -> dict:
    """Light summed over the clear squares of one window: {"squares", "light", "lit"}."""
    import numpy as np

    r0, r1, c0, c1 = win
    a = np.asarray(data[r0:r1, c0:c1], dtype="float64")
    ok = a != FILL
    if quality is not None:
        q = np.asarray(quality[r0:r1, c0:c1])
        ok &= (q <= 1) if product == "VNP46A2" else (q != 255)
    vals = a[ok] * scale + offset
    return {"squares": int(vals.size), "light": float(vals.sum()), "lit": int((vals > LIT).sum())}


def read_tile(path: Path, product: str, boxes: dict[str, list[float]]) -> dict[str, dict]:
    """Sums for every box in one tile file."""
    import h5py

    out = {}
    with h5py.File(path, "r") as f:
        tile = f"h{int(f.attrs['HorizontalTileNumber']):02d}v{int(f.attrs['VerticalTileNumber']):02d}"
        fields = f[GRID]
        ds = fields[VAR[product]]
        q = fields[QUALITY[product]] if QUALITY[product] in fields else None
        scale = float(ds.attrs.get("scale_factor", 1.0))
        offset = float(ds.attrs.get("add_offset", ds.attrs.get("offset", 0.0)))
        for name, b in boxes.items():
            win = window(tile, b)
            if win:
                out[name] = sums(ds, q, win, product, scale, offset)
    return out


def _add(a: dict | None, b: dict) -> dict:
    if not a:
        return dict(b)
    return {k: a.get(k, 0) + b.get(k, 0) for k in ("squares", "light", "lit")}


def reading(s: dict | None) -> dict | None:
    """Mean light and lit share from sums, or None when too few clear squares."""
    if not s or s.get("squares", 0) < MIN_SQUARES:
        return None
    return {"mean": round(s["light"] / s["squares"], 2), "lit_share": round(s["lit"] / s["squares"], 3), "squares": s["squares"]}


# ----------------------------------------------------------------------------- asking LAADS
def _get_json(url: str, params: dict) -> dict:
    import httpx

    r = httpx.get(url, params=params, timeout=90, headers={"Authorization": f"Bearer {token()}"})
    if r.status_code in (401, 403):
        raise PermissionError("NASA Earthdata refused the token (check EARTHDATA_TOKEN under Data status > Keys).")
    r.raise_for_status()
    return r.json()


def _download(url: str, to: Path) -> None:
    import httpx

    with httpx.stream("GET", url if url.startswith("http") else LAADS + url, timeout=httpx.Timeout(30, read=300),
                      headers={"Authorization": f"Bearer {token()}"}, follow_redirects=True) as r:
        if r.status_code in (401, 403) or "text/html" in r.headers.get("content-type", ""):
            raise PermissionError("NASA Earthdata refused the token (check EARTHDATA_TOKEN under Data status > Keys).")
        r.raise_for_status()
        with open(to, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)


def files(product: str, start: date, end: date, boxes: list[list[float]], get_json: GetJson | None = None) -> list[dict]:
    """The tile files covering the boxes between two days: [{name, tile, day, link}]."""
    get_json = get_json or _get_json
    seen, out = set(), []
    for b in boxes:
        page, pages = 1, 1
        while page <= pages:
            body = get_json(DETAILS, {"products": product, "archiveSet": COLLECTION, "temporalRanges": f"{start}..{end}",
                                      "regions": f"[BBOX]W{b[0]:.2f} N{b[3]:.2f} E{b[2]:.2f} S{b[1]:.2f}", "page": page})
            pages = int(body.get("n_pages") or 1)
            for c in body.get("content") or []:
                name = c.get("name") or ""
                if name in seen or not name.endswith(".h5"):
                    continue
                seen.add(name)
                bits = name.split(".")
                day = str(c.get("start") or "")[:10]
                if not day and len(bits) > 1 and bits[1].startswith("A"):
                    day = (datetime.strptime(bits[1][1:], "%Y%j")).date().isoformat()
                out.append({"name": name, "tile": bits[2] if len(bits) > 2 else "", "day": day, "link": c.get("downloadsLink") or c.get("fileURL") or ""})
            page += 1
    return out


def measure(product: str, fl: list[dict], boxes: dict[str, list[float]], download: Download | None = None) -> dict[str, dict[str, dict]]:
    """{day: {box name: sums}}, reading each tile file once and throwing it away."""
    download = download or _download
    out: dict[str, dict[str, dict]] = {}
    with tempfile.TemporaryDirectory(prefix="blackmarble-") as tmp:
        for f in fl:
            mine = {n: b for n, b in boxes.items() if f["tile"] in tiles_for(b)}
            if not mine:
                continue
            p = Path(tmp) / f["name"]
            download(f["link"], p)
            try:
                got = read_tile(p, product, mine)
            finally:
                p.unlink(missing_ok=True)
            day = out.setdefault(f["day"], {})
            for n, sm in got.items():
                day[n] = _add(day.get(n), sm)
    return out


# ----------------------------------------------------------------------------- places, monthly
def places(settings: dict) -> dict[str, list[float]]:
    out = dict(NZ_PLACES)
    for n, b in (settings.get("sat_places") or {}).items():
        if isinstance(b, list) and len(b) == 4 and (b[2] - b[0]) * (b[3] - b[1]) <= 25:
            out[n] = [float(x) for x in b]
    return out


def _month(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def read_months(settings: dict, today: date | None = None, get_json: GetJson | None = None, download: Download | None = None) -> dict:
    """The latest month NASA has out (it is a few weeks behind) and the same month a year before,
    for every place not read yet."""
    today = today or datetime.now(UTC).date()
    pl = places(settings)
    d = kept()
    start = (today.replace(day=1) - timedelta(days=100)).replace(day=1)
    fl = files("VNP46A3", start, today, list(pl.values()), get_json)
    if not fl:
        return {"read": 0, "note": "NASA has no monthly night lights for these months yet"}
    latest = max(f["day"] for f in fl)[:7]
    y, m = int(latest[:4]), int(latest[5:7])
    before = f"{y - 1}-{m:02d}"
    done = 0
    for month in (latest, before):
        need = {n: b for n, b in pl.items() if n not in (d["months"].get(month) or {})}
        if not need:
            continue
        first = date(int(month[:4]), int(month[5:7]), 1)
        mf = [f for f in (fl if month == latest else files("VNP46A3", first, first + timedelta(days=27), list(need.values()), get_json))
              if f["day"][:7] == month]
        got = measure("VNP46A3", mf, need, download)
        sums_ = {}
        for day in got.values():
            for n, sm in day.items():
                sums_[n] = _add(sums_.get(n), sm)
        d = kept()
        mo = d["months"].setdefault(month, {})
        for n in need:
            mo[n] = reading(sums_.get(n)) or {"mean": None}
        d["latest"] = latest
        _save(d)
        done += len(need)
    return {"read": done, "latest": latest}


def place_table(settings: dict | None = None) -> list[dict]:
    d = kept()
    latest = d.get("latest")
    if not latest:
        return []
    before = f"{int(latest[:4]) - 1}-{latest[5:7]}"
    now_, was = d["months"].get(latest) or {}, d["months"].get(before) or {}
    out = []
    for n, b in places(settings or local.load_settings()).items():
        a, z = (now_.get(n) or {}).get("mean"), (was.get(n) or {}).get("mean")
        ch = round(a / z - 1, 3) if a is not None and z else None
        out.append({"place": n, "box": b, "month": latest, "mean": a, "year_before": z, "change": ch,
                    "lit_share": (now_.get(n) or {}).get("lit_share")})
    return sorted(out, key=lambda r: -abs(r["change"] or 0))


# ----------------------------------------------------------------------------- events, nightly
def event_boxes(now: float | None = None) -> dict[str, dict]:
    """Recent red and orange events (14 days) and the box round each."""
    from worldmodel_api import disasters, inside

    now = now or time.time()
    since = datetime.fromtimestamp(now - 14 * 86400, UTC).strftime("%Y-%m-%d")
    out = {}
    for f in sorted(disasters._dir().glob("gdacs-*.json")):
        try:
            rows = json.loads(f.read_text(encoding="utf-8")).get("rows") or []
        except (OSError, ValueError):
            continue
        for r in rows:
            if (r.get("when") or "") < since or r.get("lon") is None or r.get("kind") == "DR":
                continue
            box, _ = inside.area_of(r)
            out[r["id"]] = {"id": r["id"], "name": r.get("name") or r.get("country") or r["id"], "kind": r.get("kind"), "when": r["when"][:10],
                            "lon": r["lon"], "lat": r["lat"], "country": r.get("iso3"), "box": box}
    return out


def read_event(ev: dict, today: date | None = None, get_json: GetJson | None = None, download: Download | None = None) -> dict:
    """Clear-night light in the event's box, each night from a week before to now."""
    today = today or datetime.now(UTC).date()
    day0 = date.fromisoformat(ev["when"])
    fl = files("VNP46A2", day0 - timedelta(days=EVENT_NIGHTS), min(today, day0 + timedelta(days=14)), [ev["box"]], get_json)
    got = measure("VNP46A2", fl, {"e": ev["box"]}, download)
    nights = {day: reading(v.get("e")) for day, v in got.items()}
    nights = {k: v for k, v in sorted(nights.items()) if v}
    res = {**ev, "nights": nights, "read": today.isoformat(), **judge_event(nights, ev["when"])}
    d = kept()
    d["events"][ev["id"]] = res
    _save(d)
    return res


def judge_event(nights: dict[str, dict], when: str) -> dict:
    before = [v["mean"] for k, v in nights.items() if k < when]
    after = [v["mean"] for k, v in nights.items() if k > when]
    if len(before) < 2 or len(after) < 2:
        return {"before": None, "after": None, "drop": None}
    b, a = sum(before) / len(before), sum(after) / len(after)
    return {"before": round(b, 2), "after": round(a, 2), "drop": round(1 - a / b, 3) if b else None,
            "clear_before": len(before), "clear_after": len(after)}


# ----------------------------------------------------------------------------- finds
def finds(settings: dict | None = None) -> list[dict]:
    out = []
    for r in place_table(settings):
        ch = r["change"]
        if ch is None or abs(ch) < CHANGE:
            continue
        b = r["box"]
        word = "brighter" if ch > 0 else "darker"
        out.append({"id": f"lights:{r['place']}:{r['month']}", "watch": "lights", "group": "Lights", "mark_kind": "lights",
                    "mark_id": f"{r['place']}:{r['month']}", "title": f"{r['place']}: {round(abs(ch) * 100)}% {word} at night than a year before",
                    "confidence": "medium" if abs(ch) >= 0.35 else "low",
                    "why": f"mean night light {r['mean']} against {r['year_before']} nW/cm²/sr in {r['month'][:4]} and a year before, moonlight and snow removed",
                    "check": None, "check_words": None, "lon": (b[0] + b[2]) / 2, "lat": (b[1] + b[3]) / 2, "size": abs(ch) * 100,
                    "open": f"/?at={(b[0] + b[2]) / 2},{(b[1] + b[3]) / 2},9", "open_label": "On the map",
                    "when": f"{r['month']}-15", "when_kind": "month"})
    for ev in kept()["events"].values():
        drop = ev.get("drop")
        if drop is None or drop < OUT_DROP:
            continue
        out.append({"id": f"lights:event:{ev['id']}", "watch": "lights", "group": "Lights", "mark_kind": "lights", "mark_id": f"event:{ev['id']}",
                    "title": f"{ev['name']}: lights {round(drop * 100)}% down since the event",
                    "confidence": "high" if drop >= 0.5 and ev.get("clear_after", 0) >= 3 else "medium",
                    "why": f"{ev.get('clear_after')} clear nights since {ev['when']} against {ev.get('clear_before')} before; power out, or people gone",
                    "check": None, "check_words": None, "lon": ev["lon"], "lat": ev["lat"], "size": drop * 100, "country": ev.get("country"),
                    "open": f"/spotting?tab=events&event={ev['id']}", "open_label": "The event",
                    "when": max(ev.get("nights") or {"": 0}) or ev["when"], "when_kind": "picture"})
    return out


# ----------------------------------------------------------------------------- in the background
_BUSY = threading.Lock()


def round_(settings: dict, today: date | None = None) -> dict:
    today = today or datetime.now(UTC).date()
    out = {"places": read_months(settings, today)}
    d = kept()
    done = 0
    for eid, ev in event_boxes().items():
        old = d["events"].get(eid)
        if old and (old.get("read") == today.isoformat() or (today - date.fromisoformat(ev["when"])).days > 14 and old):
            continue
        read_event(ev, today)
        done += 1
        if done >= 3:
            break
    out["events"] = done
    return out


def start(settings: Callable[[], dict], first_wait: float = 1800, every: float = 12 * 3600) -> None:
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "night lights", "idle")  # waits for a quiet moment (quiet.py)
            s = settings()
            if s.get("watch_night_lights", True) and token() and _BUSY.acquire(blocking=False):
                try:
                    round_(s)
                except Exception as exc:  # noqa: BLE001 - tried again later
                    log.warning("nightlights: %s", exc)
                finally:
                    _BUSY.release()
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="nightlights").start()
