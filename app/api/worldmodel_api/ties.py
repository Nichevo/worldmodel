"""Ties from a country, for the map's "Ties from a country" layer: lines from the country to the others
it fights, is allied with, is at odds with, buys from and sells to, and to its bases abroad, and a
ring for how far its longest-range missile reaches.

* fighting: the current wars (contract conflicts.yaml) it is a side in, backs, or has on its land;
* allies: fellow members of the defence, intelligence and security groups it is in today (groups.yaml kinds);
* rivals: the other side in wars it is a side in, and the countries whose people and firms it lists
  under sanctions (or that list its own), from OpenSanctions;
* buys / sells: goods imported and exported by partner (CEPII BACI, the latest year);
* bases: its bases in other countries (contract foreign_bases.yaml), and other countries' bases on its land;
* missiles: its longest-range missile's reach (contract missile_reach.yaml), and which of the others reach it.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Callable

from worldmodel_contract import catalogue, osint

from worldmodel_api import conflicts, flows

Rows = Callable[..., list[dict]]

KINDS: dict[str, dict] = {
    "fighting": {"name": "Fighting", "about": "Wars it is a side in, backs a side of, or has on its land", "source": "The app's list of current wars"},
    "allies": {"name": "Allies", "about": "Fellow members of its defence, intelligence and security groups today",
               "source": "The app's group memberships"},
    "rivals": {"name": "Rivals", "about": "The other side in its wars, and the countries it lists under sanctions or that list it",
               "source": "The app's list of current wars; OpenSanctions"},
    "buys": {"name": "Buys from", "about": "Goods imported, by partner", "source": "CEPII BACI goods trade", "unit": "US$"},
    "sells": {"name": "Sells to", "about": "Goods exported, by partner", "source": "CEPII BACI goods trade", "unit": "US$"},
    "bases": {"name": "Bases abroad", "about": "Its military bases in other countries, and other countries' bases on its land",
              "source": "The app's list of well-known overseas bases"},
    "missiles": {"name": "Missile reach", "about": "How far its longest-range missile reaches, and whose reach it",
                 "source": "CSIS Missile Threat and the Federation of American Scientists (public estimates)"},
}
ALLY_KINDS = ("defence", "intelligence", "security")
SANCTION_FLOOR = 25  # listings before a sanctions tie is drawn
TOP = 12


def _safe(rows: Rows, sql: str, params: list | None = None) -> list[dict]:
    try:
        return rows(sql, params or [])
    except Exception:  # noqa: BLE001 - warehouses without these tables
        return []


def km_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance in km between two (lon, lat) points."""
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


def _groups_now(rows: Rows, entity: str, today: date) -> list[dict]:
    """The ally groups the country is in today, with their other members."""
    facts = catalogue.groups()["groups"]
    ids = [g for g, f in facts.items() if f.get("kind") in ALLY_KINDS]
    got = _safe(rows, """SELECT m.group_id, m.member_id FROM memberships m
        WHERE m.group_id IN (SELECT unnest(?)) AND (m.valid_from IS NULL OR m.valid_from <= ?) AND (m.valid_to IS NULL OR m.valid_to >= ?)""",
                [ids, today, today])
    by: dict[str, list[str]] = {}
    for r in got:
        by.setdefault(r["group_id"], []).append(r["member_id"])
    return [{"group": g, "kind": facts[g]["kind"], "members": [m for m in ms if m != entity]} for g, ms in by.items() if entity in ms]


def _sanctions(rows: Rows, entity: str) -> dict[str, tuple[int, str]]:
    out: dict[str, tuple[int, str]] = {}
    for r in _safe(rows, "SELECT target AS p, sum(listed) AS n FROM sanction_counts WHERE authority = ? GROUP BY 1", [entity]):
        if r["p"] and r["p"] != entity and (r["n"] or 0) >= SANCTION_FLOOR:
            out[r["p"]] = (int(r["n"]), f"{int(r['n']):,} of its people and firms listed by {{me}}")
    for r in _safe(rows, "SELECT authority AS p, sum(listed) AS n FROM sanction_counts WHERE target = ? GROUP BY 1", [entity]):
        if r["p"] and len(r["p"]) == 3 and r["p"].isupper() and r["p"] != entity and (r["n"] or 0) >= SANCTION_FLOOR:
            n, was = out.get(r["p"], (0, ""))
            words = f"lists {int(r['n']):,} people and firms linked to {{me}}"
            out[r["p"]] = (n + int(r["n"]), f"{was}; {words}" if was else words)
    return out


def ties(rows: Rows, entity: str, kind: str, today: date | None = None) -> dict:
    """One country's ties of one kind: lines to partners (or places), rings, and a few lines of words."""
    if kind not in KINDS:
        raise ValueError(f"kind is one of {', '.join(KINDS)}")
    today = today or date.today()
    items: list[dict] = []  # {to, value, label, at?, color?, dash?}
    rings: list[dict] = []
    notes: list[str] = []
    year = None
    if kind == "fighting":
        for c in osint.conflicts():
            mine = next((i for i, s in enumerate(c["sides"]) if s.get("entity") == entity), None)
            backs = [(i, b) for i, s in enumerate(c["sides"]) for b in s.get("backers") or [] if b["who"] == entity]
            if mine is None and not backs and entity not in c["countries"]:
                continue
            others = set(c["countries"])
            for i, s in enumerate(c["sides"]):
                if s.get("entity") and i != mine:
                    others.add(s["entity"])
            for i, b in backs:
                if c["sides"][i].get("entity"):
                    others.add(c["sides"][i]["entity"])
            role = next((r["role"] for r in conflicts.of_country(rows, entity) if r["id"] == c["id"]), "")
            for o in sorted(others - {entity}):
                items.append({"to": o, "value": 3 if mine is not None else 1, "label": f"{c['name']}: {role}", "war": c["id"],
                              "color": "#c92a2a" if mine is not None else "#e8590c", "dash": mine is None})
            if others == {entity} or entity in c["countries"]:
                notes.append(f"{c['name']}: {role}.")
    elif kind == "allies":
        names = {g: catalogue.entities()[g].short_name if g in catalogue.entities() else g for g in catalogue.groups()["groups"]}
        shared: dict[str, list[str]] = {}
        defence: set[str] = set()
        for g in _groups_now(rows, entity, today):
            for m in g["members"]:
                shared.setdefault(m, []).append(names.get(g["group"], g["group"]))
                if g["kind"] == "defence":
                    defence.add(m)
        for m, gs in shared.items():
            items.append({"to": m, "value": len(gs), "label": ", ".join(gs), "color": "#1c7ed6" if m in defence else "#74c0fc",
                          "dash": m not in defence})
        if shared:
            notes.append("Solid: a defence alliance (an attack on one binds the others); dashed: intelligence or security partners only.")
    elif kind == "rivals":
        for c in osint.conflicts():
            mine = next((i for i, s in enumerate(c["sides"]) if s.get("entity") == entity), None)
            if mine is None:
                continue
            for i, s in enumerate(c["sides"]):
                if i != mine and s.get("entity") and s["entity"] != entity:
                    items.append({"to": s["entity"], "value": 1000, "label": f"At war: {c['name']}", "color": "#c92a2a"})
                for b in (s.get("backers") or []) if i != mine else []:
                    if len(b["who"]) == 3 and b["who"].isupper() and "troops" in (b.get("how") or []):
                        items.append({"to": b["who"], "value": 300, "label": f"Backs the other side with troops: {c['name']}", "color": "#e8590c"})
        at_war = {i["to"] for i in items}
        for p, (n, words) in _sanctions(rows, entity).items():
            if p not in at_war:
                items.append({"to": p, "value": n, "label": f"Sanctions: {words}", "color": "#ae3ec9", "dash": True})
        if items:
            notes.append("Red: at war; orange: sends troops to the other side; purple dashed: sanctions (25 or more listings either way).")
    elif kind in ("buys", "sells"):
        prefix = "tgm_" if kind == "buys" else "tgx_"
        got = _safe(rows, """SELECT substr(breakdown, 9) AS p, sum(value) AS v, year(period_start) AS y FROM series
            WHERE entity_id = ? AND indicator_id LIKE ? AND breakdown LIKE 'partner=%' AND freq = 'A'
              AND period_start = (SELECT max(period_start) FROM series WHERE entity_id = ? AND indicator_id LIKE ? AND breakdown LIKE 'partner=%')
            GROUP BY 1, 3 ORDER BY 2 DESC LIMIT ?""", [entity, f"{prefix}%", entity, f"{prefix}%", TOP])
        year = got[0]["y"] if got else None
        for r in got:
            items.append({"to": r["p"], "value": float(r["v"] or 0), "label": "", "color": "#2b8a3e" if kind == "sells" else "#1971c2"})
    elif kind == "bases":
        for b in osint.foreign_bases():
            if b["owner"] == entity:
                note = f". {b['note']}" if b.get("note") else ""
                items.append({"to": b["host"], "at": [b["lon"], b["lat"]], "value": 1, "label": f"{b['name']} ({b['kind']}){note}",
                              "color": "#5f3dc4", "place": b["name"]})
            elif b["host"] == entity:
                items.append({"to": b["owner"], "from_at": [b["lon"], b["lat"]], "value": 1, "label": f"{b['name']}: a base of {{to}} here",
                              "color": "#f08c00", "dash": True, "place": b["name"]})
        if items:
            notes.append("Purple: its bases abroad; orange dashed: other countries' bases on its land (from the base to that country).")
    elif kind == "missiles":
        here = flows.points(rows, [entity]).get(entity)
        reach = osint.missile_reach()
        mine = next((r for r in reach if r["entity"] == entity), None)
        if mine and here:
            rings.append({"at": list(here), "km": mine["range_km"], "label": f"{mine['missile']}: about {mine['range_km']:,} km"
                          f"{' (claimed)' if mine.get('claimed') else ''}{', can carry nuclear warheads' if mine.get('nuclear') else ''}",
                          "color": "#c92a2a" if mine.get("nuclear") else "#e8590c", "sea": mine["kind"] == "slbm"})
        elif not mine:
            notes.append("No long-range missiles in the app's list for this country.")
        others = flows.points(rows, [r["entity"] for r in reach if r["entity"] != entity])
        if here:
            for r in reach:
                at = others.get(r["entity"])
                if r["entity"] == entity or not at:
                    continue
                d = km_between(at, here)
                if d <= r["range_km"] or r["kind"] == "slbm":
                    items.append({"to": r["entity"], "value": r["range_km"], "label": f"{{to}}'s {r['missile']} ({r['range_km']:,} km) reaches it"
                                  f"{' from the sea' if r['kind'] == 'slbm' and d > r['range_km'] else f' ({round(d):,} km away)'}",
                                  "color": "#c92a2a" if r.get("nuclear") else "#e8590c", "dash": True})
            if items:
                notes.append("Dashed lines: other countries whose longest-range missile reaches its capital (red: can carry nuclear warheads). "
                             "Rings are drawn from capitals; missiles at sea reach from anywhere they sail.")
    # Merge repeated partners (a country in two wars), keep the biggest first, and add places and names.
    merged: dict[str, dict] = {}
    for it in items:
        key = f"{it['to']}|{it.get('place', '')}"
        if key in merged:
            merged[key]["label"] += f"; {it['label']}"
            merged[key]["value"] = max(merged[key]["value"], it["value"])
        else:
            merged[key] = dict(it)
    pick = sorted(merged.values(), key=lambda i: -i["value"])[: 60 if kind in ("allies", "bases") else TOP * 2]
    ids = sorted({entity} | {i["to"] for i in pick})
    pts = flows.points(rows, ids)
    names = {r["entity_id"]: r["n"] for r in _safe(rows, """SELECT entity_id, coalesce(short_name, name) AS n FROM entities
        WHERE entity_id IN (SELECT unnest(?))""", [ids])}
    me = names.get(entity, entity)
    out = []
    for i in pick:
        to = names.get(i["to"], i["to"])
        start = i.pop("from_at", None) or (list(pts[entity]) if entity in pts else None)
        end = i.pop("at", None) or (list(pts[i["to"]]) if i["to"] in pts else None)
        if start is None or end is None:
            continue
        out.append({**i, "name": to, "from": start, "to_at": end, "label": i["label"].replace("{me}", me).replace("{to}", to)})
    k = KINDS[kind]
    return {"entity": entity, "name": me, "kind": kind, "title": k["about"], "source": k["source"], "unit": k.get("unit"), "year": year,
            "at": list(pts[entity]) if entity in pts else None, "items": out, "rings": rings, "notes": notes}
