"""Map layers that follow a month: borders of the time (CShapes), alliances and blocs (members
on the month, from memberships.csv and blocs.yaml), the sea ice outline of the month (NSIDC)
with the 1981-2010 middle edge, and the Arctic sea routes.
Each function takes `q`, the API's rows(sql, params) helper, where it reads the warehouse."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Callable

from worldmodel_contract import catalogue

from worldmodel_api.transport import _has, simplified

Q = Callable[[str, list], list[dict]]
MONTH = re.compile(r"^(\d{4})-(\d{2})$")
NEUTRAL = "#8A8F98"


def month_span(month: str | None) -> tuple[date, date]:
    """The first and last day of a YYYY-MM month (this month when blank or odd)."""
    m = MONTH.match(month or "")
    today = date.today()
    y, mm = (int(m.group(1)), int(m.group(2))) if m and 1 <= int(m.group(2)) <= 12 else (today.year, today.month)
    y = min(max(y, 1800), 2200)
    last = date(y + 1, 1, 1) if mm == 12 else date(y, mm + 1, 1)
    return date(y, mm, 1), date.fromordinal(last.toordinal() - 1)


# ----------------------------------------------------------------------------- borders of the time
_BORDERS: dict[str, list[dict]] = {}
_SHAPES: dict[tuple, dict] = {}


def _border_rows(q: Q, key: str) -> list[dict]:
    if key not in _BORDERS:
        _BORDERS.clear()
        _SHAPES.clear()
        got = q("SELECT feature_id, name, props, geojson FROM geo_features WHERE layer_id = 'borders_then'", []) \
            if _has(q, "geo_features") else []
        _BORDERS[key] = [{"id": r["feature_id"], "name": r["name"], "props": json.loads(r["props"] or "{}"),
                          "geojson": r["geojson"]} for r in got]
    return _BORDERS[key]


def _label_point(r: dict) -> list[float] | None:
    if "label" not in r:
        from shapely.geometry import shape
        try:
            g = shape(json.loads(r["geojson"]))
            big = max(getattr(g, "geoms", [g]), key=lambda x: x.area)
            pt = big.representative_point()
            r["label"] = [round(pt.x, 3), round(pt.y, 3)]
        except Exception:  # noqa: BLE001 - a broken shape gets no name
            r["label"] = None
    return r["label"]


def borders(q: Q, key: str, month: str | None, zoom: float = 2) -> dict:
    """Every state's outline as it was in the month (CShapes 2.0; shapes still in use at its end in
    2019 carry on), with the entity of the time where we keep one."""
    first, last = month_span(month)
    tol = 0.08 if zoom < 2.5 else 0.04 if zoom < 4 else 0
    feats = []
    for r in _border_rows(q, key):
        p = r["props"]
        if p.get("from", "9999") > last.isoformat() or (p.get("to") and p["to"] < first.isoformat()):
            continue
        sk = (r["id"], tol)
        if sk not in _SHAPES:
            _SHAPES[sk] = simplified(json.loads(r["geojson"]), tol)
        props = {"id": r["id"], "name": r["name"], "entity": p.get("entity") or "", "from": p.get("from"),
                 "to": p.get("to") or "", "cap": p.get("cap") or "", "layer": "borders_then"}
        feats.append({"type": "Feature", "geometry": _SHAPES[sk], "properties": props})
        if (pt := _label_point(r)) is not None:  # one name per state, in its biggest piece
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": pt}, "properties": {**props, "kind": "label"}})
    out: dict = {"type": "FeatureCollection", "features": feats, "month": first.isoformat()[:7]}
    if not _border_rows(q, key):
        out.update(loaded=False, note="none loaded yet: a refresh downloads CShapes 2.0 (about 26 MB; Settings > Maps: Borders of the time)")
    elif first.year > 2019:
        out["note"] = "CShapes ends in 2019: borders since then are drawn as they were at the end of 2019."
    elif first.year < 1886:
        out["note"] = "CShapes starts in 1886."
    return out


# ----------------------------------------------------------------------------- alliances and blocs
def _s(v) -> str:
    return str(v) if v else ""


def _on(row: dict, day: date) -> bool:
    f, t = _s(row.get("valid_from")), _s(row.get("valid_to"))
    return (not f or f <= day.isoformat()) and (not t or t > day.isoformat())


def bloc_list() -> list[dict]:
    """The groups the map offers first (blocs.yaml), with their colours and names."""
    ents = catalogue.entities()
    out = []
    for b in catalogue.blocs().get("blocs") or []:
        e = ents.get(b["id"])
        if e:
            out.append({"id": b["id"], "name": e.short_name or e.name, "colour": b.get("colour") or NEUTRAL,
                        "from": _s(e.valid_from), "to": _s(e.valid_to)})
    return out


def blocs(groups: list[str], month: str | None) -> dict:
    """The members of each group on the month's middle day: in, suspended (with why) or, for
    groups with two tiers, the stronger tier. Any group with members can be asked for."""
    first, last = month_span(month)
    day = date.fromordinal((first.toordinal() + last.toordinal()) // 2)
    ents = catalogue.entities()
    look = {b["id"]: b for b in catalogue.blocs().get("blocs") or []}
    rows = catalogue.memberships()
    out = []
    for g in groups[:8]:
        e = ents.get(g)
        if not e:
            continue
        b = look.get(g, {})
        members: dict[str, dict] = {}
        for r in rows:
            if r["group_id"] == g and _on(r, day) and r["member_id"] in ents:
                m = ents[r["member_id"]]
                if m.type not in ("country", "historical_country"):
                    continue
                members[r["member_id"]] = {"id": r["member_id"], "name": m.short_name or m.name, "status": "in"}
        for s in b.get("suspended") or []:
            sid = s.get("member")
            if sid in members and str(s.get("from") or "") <= day.isoformat() and (not s.get("to") or str(s["to"]) > day.isoformat()):
                members[sid].update(status="suspended", note=s.get("note") or "")
        for sid, since in (b.get("stronger") or {}).items():
            if sid in members and members[sid]["status"] == "in" and str(since) <= day.isoformat():
                members[sid]["status"] = "stronger"
        out.append({"id": g, "name": e.short_name or e.name, "colour": b.get("colour") or NEUTRAL,
                    "stronger_label": b.get("stronger_label") or "", "members": sorted(members.values(), key=lambda m: m["name"]),
                    "exists": _s(e.valid_from) <= day.isoformat() and (not e.valid_to or _s(e.valid_to) >= day.isoformat()),
                    "from": _s(e.valid_from), "to": _s(e.valid_to)})
    return {"month": first.isoformat()[:7], "day": day.isoformat(), "blocs": out, "offered": bloc_list(),
            "checked_until": str(catalogue.blocs().get("checked_until") or "")}


# ----------------------------------------------------------------------------- sea ice of the month
def sea_ice(q: Q, month: str | None) -> dict:
    """Each hemisphere's sea ice outline for the month (or the newest month before it, within three),
    with the 1981-2010 middle ice edge for the same month of the year."""
    first, _ = month_span(month)
    if not _has(q, "geo_features") or not q("SELECT 1 FROM geo_features WHERE layer_id = 'sea_ice' LIMIT 1", []):
        return {"type": "FeatureCollection", "features": [], "loaded": False, "month": first.isoformat()[:7],
                "note": "none loaded yet: a refresh downloads NSIDC's monthly sea ice outlines (Settings > Climate: Sea ice on the map)"}
    feats, shown = [], {}
    for h in ("N", "S"):
        lo = first.year * 12 + first.month - 1 - 3
        ids = [f"{h}-{(m // 12):04d}{(m % 12) + 1:02d}" for m in range(first.year * 12 + first.month - 1, lo - 1, -1)]
        got = q(f"""SELECT feature_id, name, props, geojson FROM geo_features WHERE layer_id = 'sea_ice'
                    AND feature_id IN ({', '.join('?' * len(ids))})""", ids)
        best = sorted(got, key=lambda r: r["feature_id"], reverse=True)[:1]
        for r in best:
            p = json.loads(r["props"] or "{}")
            shown[h] = p.get("month")
            feats.append({"type": "Feature", "geometry": json.loads(r["geojson"]),
                          "properties": {"id": r["feature_id"], "name": r["name"], "hemi": h, "month": p.get("month"),
                                         "kind": "ice", "layer": "sea_ice"}})
        for r in q("SELECT feature_id, name, geojson FROM geo_features WHERE layer_id = 'sea_ice_median' AND feature_id = ?",
                   [f"{h}-{first.month:02d}"]):
            feats.append({"type": "Feature", "geometry": json.loads(r["geojson"]),
                          "properties": {"id": r["feature_id"], "name": r["name"], "hemi": h, "kind": "median",
                                         "layer": "sea_ice"}})
    newest = q("SELECT max(json_extract_string(props, '$.month')) AS m FROM geo_features WHERE layer_id = 'sea_ice'", [])
    return {"type": "FeatureCollection", "features": feats, "month": first.isoformat()[:7], "shown": shown,
            "newest": newest[0]["m"] if newest else None, "first": "1978-11"}


# ----------------------------------------------------------------------------- Arctic sea routes
def arctic_routes() -> dict:
    feats = []
    for r in catalogue.transport().get("arctic_routes") or []:
        feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": r["coords"]},
                      "properties": {"id": r["id"], "name": r["name"], "open": r.get("open") or "",
                                     "note": r.get("note") or "", "compare": r.get("compare") or "",
                                     "layer": "arctic_routes"}})
    return {"type": "FeatureCollection", "features": feats}
