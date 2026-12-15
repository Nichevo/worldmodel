"""Sharper free pictures for Then and now beyond LINZ (see worldmodel_contract.aerials): which national aerial
photos and NAIP years cover a place, and their tiles (read through tiles.py's "airphoto" and "naip" sets).

    years     the Netherlands, Switzerland and Spain list their years in a capabilities document, read once a
              month (in the background) and kept in <data folder>/basemap/aerial_years.json; until then, and if
              a service cannot be read, the built-in list in the contract is used.
    NAIP      Planetary Computer's list of NAIP pictures over a point, one per year, newest first (kept a day).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import date
from pathlib import Path

import httpx

from worldmodel_contract import local
from worldmodel_contract.aerials import (AERIALS, BY_ID, CAPS_DAYS, NAIP_ITEM, NAIP_MAXZOOM, NAIP_TILE, Aerial, Layer, covering,
                                         in_naip, layer_ok, parse_caps)

log = logging.getLogger(__name__)
PC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
UA = {"User-Agent": "worldmodel (personal research tool)"}

_lock = threading.Lock()
_years: dict = {"layers": None, "state": "idle", "tried": 0.0}


def _file() -> Path:
    return local.home() / "basemap" / "aerial_years.json"


def _http() -> httpx.Client:
    from worldmodel_api import tiles
    return tiles._http()


def _read_caps(get=None) -> dict[str, list[dict]]:
    get = get or (lambda u: _http().get(u, timeout=60))
    out: dict[str, list[dict]] = {}
    for a in AERIALS:
        if not a.caps:
            continue
        try:
            r = get(a.caps)
            if r.status_code != 200:
                raise RuntimeError(f"answered {r.status_code}")
            rows = parse_caps(a.id, r.text)
            out[a.id] = [vars(x) for x in rows]
        except Exception as exc:  # noqa: BLE001 - the built-in list is used
            log.info("aerials: could not read %s's list of years: %s", a.country, exc)
    return out


def _work() -> None:
    try:
        got = _read_caps()
        old = (_read_json(_file()) or {}).get("layers") or {}
        merged = {**old, **{k: v for k, v in got.items() if v}}
        p = _file()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"read": date.today().isoformat(), "layers": merged}), encoding="utf-8")
        with _lock:
            _years.update(layers=merged, state="done", read=date.today().isoformat())
    except Exception as exc:  # noqa: BLE001
        log.warning("aerials: %s", exc)
        with _lock:
            _years.update(state="error")


def _read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def listed() -> dict[str, list[dict]]:
    """Each service's years as last read (empty until read), reading again in the background after 30 days."""
    with _lock:
        if _years["layers"] is None:
            saved = _read_json(_file()) or {}
            _years["layers"] = saved.get("layers") or {}
            _years["read"] = saved.get("read")
        stale = not _years.get("read") or (date.today() - date.fromisoformat(_years["read"])).days > CAPS_DAYS
        if stale and _years["state"] != "running" and time.time() - _years["tried"] > 3600:
            _years.update(state="running", tried=time.time())
            threading.Thread(target=_work, daemon=True, name="aerial-years").start()
        return _years["layers"]


def layers_of(a: Aerial) -> list[Layer]:
    """A service's layers: the built-in ones, then the years its own list gives (no repeats)."""
    out = list(a.layers)
    have = {x.id for x in out}
    for row in listed().get(a.id) or []:
        if row.get("id") not in have and layer_ok(row.get("id", "")):
            out.append(Layer(**{k: row.get(k) for k in ("id", "label", "year", "metres", "tms", "fmt") if k in row}))
            have.add(row["id"])
    return out


def find_layer(aid: str, layer: str) -> tuple[Aerial, Layer] | None:
    a = BY_ID.get(aid)
    if not a or not layer_ok(layer):
        return None
    lay = next((x for x in layers_of(a) if x.id == layer), None)
    return (a, lay) if lay else None


def maxzoom(a: Aerial, lay: Layer) -> int:
    m = re.search(r"_(\d+)$", lay.tms or "")
    return min(a.maxzoom, int(m.group(1))) if m else a.maxzoom


def available(lon: float, lat: float, on: bool = True) -> list[dict]:
    """The national aerial photos covering a point: {id, country, who, label, year, metres, maxzoom, attribution, note}."""
    if not on:
        return []
    this_year = date.today().year
    out = []
    for a in covering(lon, lat):
        for lay in layers_of(a):
            out.append({"id": f"air:{a.id}:{lay.id}", "country": a.country, "who": a.who, "label": lay.label,
                        "year": this_year if lay.year >= 9999 else lay.year, "now": lay.year >= 9999, "metres": lay.metres,
                        "maxzoom": maxzoom(a, lay), "attribution": a.attribution, "licence": a.licence, "note": a.note, "page": a.page})
    return out


# ----------------------------------------------------------------------------- tiles
def upstream(aid: str, layer: str, z: int, x: int, y: int) -> str | None:
    """The address of one tile of a national aerial photo layer (None for a layer not on the list)."""
    got = find_layer(aid, layer)
    if not got:
        return None
    a, lay = got
    if z > maxzoom(a, lay):
        return None
    if a.more.get("wms") and lay.id not in {x.id for x in a.layers}:
        from worldmodel_api.tiles import merc_box
        bbox = ",".join(f"{v:.2f}" for v in merc_box(z, x, y))
        return a.more["wms"].format(layer=lay.id, bbox=bbox)
    m = re.match(r"PM_(\d+)_", lay.tms or "")
    if m and z < int(m.group(1)):
        return None
    return a.url.format(layer=lay.id, z=z, x=x, y=y, tms=lay.tms, fmt=lay.fmt.replace("/", "%2F"))


def naip_upstream(item: str, z: int, x: int, y: int) -> str | None:
    if not re.match(NAIP_ITEM, item or "") or z > NAIP_MAXZOOM:
        return None
    return NAIP_TILE.format(z=z, x=x, y=y, item=item)


# ----------------------------------------------------------------------------- NAIP years
_naip_kept: dict[tuple, tuple[float, list[dict]]] = {}


def naip(lon: float, lat: float, post=None, on: bool = True) -> list[dict]:
    """NAIP pictures over a point, one per year, newest first: {id, item, day, year, metres}."""
    if not on or not in_naip(lon, lat):
        return []
    key = (round(lon, 3), round(lat, 3))
    hit = _naip_kept.get(key)
    if hit and time.time() - hit[0] < 86400 and post is None:
        return hit[1]
    body = {"collections": ["naip"], "intersects": {"type": "Point", "coordinates": [lon, lat]}, "limit": 60,
            "sortby": [{"field": "datetime", "direction": "desc"}]}
    r = (post or (lambda u, j: _http().post(u, json=j, timeout=60)))(PC_STAC, body)
    if r.status_code != 200:
        raise RuntimeError(f"Planetary Computer's search answered {r.status_code}")
    out, years = [], set()
    for f in r.json().get("features") or []:
        p = f.get("properties") or {}
        fid, day = f.get("id") or "", str(p.get("datetime") or "")[:10]
        if not re.match(NAIP_ITEM, fid) or not day[:4].isdigit() or day[:4] in years:
            continue
        years.add(day[:4])
        gsd = p.get("gsd")
        out.append({"id": f"naip:{fid}", "item": fid, "day": day, "year": int(day[:4]),
                    "metres": round(float(gsd), 2) if isinstance(gsd, (int, float)) else None})
    out.sort(key=lambda x: x["day"], reverse=True)
    if post is None:
        _naip_kept[key] = (time.time(), out)
    return out
