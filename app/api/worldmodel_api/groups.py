"""Groups of countries (alliances, unions, blocs): what each is (contract groups.yaml), who belongs today
(memberships, as the warehouse holds them), its observers, partners, candidates and suspended members
(group_roles.csv), and its share of the world's people and economy, from the group's own added-up
figures (the build adds up population and GDP for every group with members)."""

from __future__ import annotations

from datetime import date
from typing import Callable

from worldmodel_contract import catalogue

Rows = Callable[..., list[dict]]
SHARES = (("pop_total", "people"), ("gdp_usd", "economy"))


def _safe(rows: Rows, sql: str, params: list | None = None) -> list[dict]:
    try:
        return rows(sql, params or [])
    except Exception:  # noqa: BLE001
        return []


def _members(rows: Rows, today: date) -> dict[str, list[str]]:
    got = _safe(rows, """SELECT group_id, member_id FROM memberships WHERE (valid_from IS NULL OR valid_from <= ?)
        AND (valid_to IS NULL OR valid_to >= ?)""", [today, today])
    out: dict[str, list[str]] = {}
    for r in got:
        out.setdefault(r["group_id"], []).append(r["member_id"])
    return out


def _shares(rows: Rows, ids: list[str]) -> dict[str, dict]:
    """Each group's share of the world's people and economy, the latest year both are there."""
    got = _safe(rows, """SELECT entity_id, indicator_id, year(period_start) AS y, value FROM series
        WHERE indicator_id IN ('pop_total', 'gdp_usd') AND breakdown = '' AND variant = 'central' AND freq = 'A'
          AND entity_id IN (SELECT unnest(?)) AND period_start <= current_date""", [ids + ["world"]])
    vals: dict[tuple[str, str], dict[int, float]] = {}
    for r in got:
        if r["value"] is not None:
            vals.setdefault((r["entity_id"], r["indicator_id"]), {})[r["y"]] = float(r["value"])
    out: dict[str, dict] = {}
    for g in ids:
        row: dict = {}
        for ind, word in SHARES:
            mine, world = vals.get((g, ind), {}), vals.get(("world", ind), {})
            years = sorted(set(mine) & set(world))
            if years and world[years[-1]]:
                y = years[-1]
                row[word] = {"share": mine[y] / world[y], "value": mine[y], "year": y}
        out[g] = row
    return out


def _roles(group: str | None = None) -> list[dict]:
    """Roles in force today: group_roles.csv, and the suspensions the Alliances layer draws hatched (blocs.yaml)."""
    today = date.today().isoformat()
    out = [r for r in catalogue.group_roles() if (group is None or r["group_id"] == group)
           and (not r["valid_to"] or r["valid_to"] >= today)]
    for b in catalogue.blocs().get("blocs") or []:
        for sp in b.get("suspended") or []:
            if (group is None or b["id"] == group) and not sp.get("to"):
                out.append({"group_id": b["id"], "entity_id": sp["member"], "role": "suspended", "valid_from": str(sp.get("from") or "") or None,
                            "valid_to": None, "note": sp.get("note"), "source": None})
    return out


def listing(rows: Rows) -> dict:
    """Every group with members: its kind, members today, other roles and its shares of the world."""
    facts = catalogue.groups()
    members = _members(rows, date.today())
    ents = catalogue.entities()
    ids = [g for g in members if g in ents]
    shares = _shares(rows, ids)
    roles = _roles()
    out = []
    for g in ids:
        e, f = ents[g], facts["groups"].get(g, {})
        out.append({"id": g, "name": e.name, "short_name": e.short_name, "type": e.type, "kind": f.get("kind"),
                    "kind_label": facts["kinds"].get(f.get("kind"), None), "members": len(members[g]),
                    "roles": {k: sum(1 for r in roles if r["group_id"] == g and r["role"] == k) for k in {r["role"] for r in roles if r["group_id"] == g}},
                    "founded": f.get("founded"), "shares": shares.get(g, {})})
    out.sort(key=lambda r: (r["kind"] is None, -(r["shares"].get("people", {}).get("share") or 0)))
    return {"groups": out, "kinds": facts["kinds"], "checked_until": facts["checked_until"]}


def card(rows: Rows, group: str) -> dict | None:
    """One group's card: what it is, its members today (with names), its other roles and its shares of the world."""
    ents = catalogue.entities()
    e = ents.get(group)
    if e is None or not e.is_group:
        return None
    facts = catalogue.groups()
    f = facts["groups"].get(group, {})
    members = _members(rows, date.today()).get(group, [])
    roles = _roles(group)
    ids = sorted(set(members) | {r["entity_id"] for r in roles})
    names = {r["entity_id"]: r["n"] for r in _safe(rows, """SELECT entity_id, coalesce(short_name, name) AS n FROM entities
        WHERE entity_id IN (SELECT unnest(?))""", [ids])}
    for i in ids:
        names.setdefault(i, ents[i].short_name if i in ents else i)
    return {"id": group, "name": e.name, "short_name": e.short_name, "description": e.description, "kind": f.get("kind"),
            "kind_label": facts["kinds"].get(f.get("kind")), **{k: f.get(k) for k in ("founded", "hq", "defence", "decides", "leads", "site")},
            "members": sorted(({"entity_id": m, "name": names.get(m, m)} for m in members), key=lambda r: r["name"]),
            "roles": [{"entity_id": r["entity_id"], "name": names.get(r["entity_id"], r["entity_id"]), "role": r["role"],
                       "since": r["valid_from"], "note": r["note"], "source": r["source"]} for r in roles],
            "shares": _shares(rows, [group]).get(group, {}), "checked_until": facts["checked_until"]}
